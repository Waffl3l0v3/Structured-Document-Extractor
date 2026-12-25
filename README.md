# Structured Document Extractor

A FastAPI + Gemini multimodal extraction service that converts PDFs and images (**invoices**, **resumes**, and **reports**) into strictly validated Pydantic JSON, with built-in self-correcting retries, rate-limit backoff, single-pair scoring, and A/B prompt evaluation (`v1` vs. `v2`).

---

## Features

- **Multimodal Extraction**: Accepts `application/pdf`, `image/png`, `image/jpeg`, and `image/webp` directly via `google-genai` (`gemini-3.1-flash-lite`) — no separate OCR pipeline required.
- **Strict Pydantic v2 Contracts**: Strongly typed nested schemas for `InvoiceSchema`, `ResumeSchema`, and `ReportSchema` ([schemas.py](./schemas.py)) with targeted `Field(description=...)` extraction hints.
- **Self-Correcting Validation Loop**: On Pydantic `ValidationError`, feeds the malformed JSON and exact error trace back into Gemini for targeted repair (configurable `max_retries`).
- **Production Resilience**: 60-second HTTP request timeout (`HttpOptions`), automatic `429` RPM wait-and-retry (`30s`, fast-failing on `PerDay` limits), concise 1-line stage logs, and non-blocking `run_in_threadpool` execution.
- **Prompt A/B Evaluation & Performance Metrics**: Compares baseline zero-shot (`v1`) vs. rule-guided anti-hallucination (`v2`) prompts on accuracy (`score_field`, `evaluate_dataset`, `compare_prompts`) **plus** per-prompt elapsed time, token usage, retry attempts, and raw outputs.
- **Flexible Benchmarking**: Score a single document pair (`POST /score-pair`), benchmark all seeded fixtures (`mode=all`), or upload a custom set (`mode=custom`) with configurable `max_retries` (e.g., `max_retries=0` for first-pass prompt evaluation).
- **Offline Deterministic Testing**: 6 mocked `pytest` suites ([tests/test_core.py](./tests/test_core.py)) + 18 labeled fixtures & 9 edge-case scenarios ([seed_testset.py](./seed_testset.py)) + 27 ready-to-upload files in [demos/](./demos).

---

## How It Works

### System Overview

![System Overview Architecture](diagrams/system_overview.png)

1. **Upload / Load**: [app.py](./app.py) validates MIME type, non-empty bytes, and ground-truth `doc_type` consistency (or loads labeled `(file_bytes, mime_type, truth_dict)` pairs from `test_set/{doc_type}/`).
2. **Extract & Self-Correct**: [extractor.py](./extractor.py) packages raw bytes via `types.Part.from_bytes(...)`, resolves the Pydantic schema ([schemas.py](./schemas.py)) and prompt template ([prompts.py](./prompts.py)), calls Gemini at `temperature=0.0` with `response_schema`, handles `429` rate limits, tracks elapsed time and token usage, and validates the response via `model_validate_json()` (retrying with error feedback if invalid).
3. **Score & Compare**: [evaluator.py](./evaluator.py) scores each field on `[0.0, 1.0]` (`score_field`), aggregates per-field & overall percentages (`evaluate_dataset`), and selects an A/B winner with per-field deltas (`compare_prompts`).

### Extraction & Self-Correction Flow

![Extractor End-to-End Flow](diagrams/extractor_flow.png)

### Evaluation Pipeline

![Evaluator Three-Stage Pipeline](diagrams/evaluator_pipeline.png)

> Deep-dive architecture docs with additional sequence and decision-tree diagrams:
> [extractor.md](./extractor.md) · [evaluator.md](./evaluator.md) · [app.md](./app.md) · [test.md](./test.md)

---

## Project Structure

```text
2. Structured Document Extractor/
├── app.py                # FastAPI server (/extract, /score-pair, /compare-prompts)
├── extractor.py          # Gemini multimodal client, 429 backoff, Pydantic self-correction
├── schemas.py            # InvoiceSchema, ResumeSchema, ReportSchema + get_schema()
├── prompts.py            # v1 (baseline) & v2 (refined) prompt templates + get_prompt()
├── evaluator.py          # score_field(), evaluate_dataset(), compare_prompts()
├── seed_testset.py       # Synthetic PDF/image generator for test_set/
├── requirements.txt      # Pinned Python dependencies
├── tests/
│   └── test_core.py      # 6 offline mocked pytest suites (0 API tokens)
├── test_set/             # 18 labeled benchmark pairs + edge_cases/
├── demos/                # 27 ready-to-upload PDF/PNG/JPG/WEBP/DOCX + JSON samples
└── diagrams/             # Rendered PNG architecture diagrams
```

---

## How to Run

### 1. Environment & Dependencies (Windows PowerShell)

```powershell
# Create and activate virtual environment (if not already created)
python -m venv venv
.\venv\Scripts\Activate.ps1

# Install pinned dependencies
.\venv\Scripts\pip.exe install -r requirements.txt
```

Create a `.env` file in the project root with your Gemini API key (`genai.Client()` reads either variable automatically):

```env
GEMINI_API_KEY=your_api_key_here
```

### 2. Generate Test Fixtures & Run Offline Tests (0 API Tokens)

```powershell
# Generate / refresh the 18 labeled benchmark pairs + 10 edge-case files
.\venv\Scripts\python.exe seed_testset.py

# Run all 6 offline pytest suites
.\venv\Scripts\pytest.exe -v tests\test_core.py
```

### 3. Start the FastAPI Server

```powershell
.\venv\Scripts\python.exe app.py
```

Open interactive Swagger UI in your browser: **`http://127.0.0.1:8000/docs`**

---

## API Endpoints & `curl.exe` Commands

> **Windows PowerShell tip**: Use `curl.exe` (not `curl`, which PowerShell aliases to `Invoke-WebRequest`).

| Endpoint | Method | Purpose | Status Codes |
|---|---|---|---|
| `/extract` | `POST` | Extract structured JSON from a single uploaded PDF/image (`doc_type`, `prompt_version`, `file`) | `200`, `400`, `422`, `429`/`502` |
| `/score-pair` | `POST` | Extract a single uploaded file and score it field-by-field against an uploaded ground-truth `.json` (`file`, `truth_file`) | `200`, `400`, `422`, `429`/`502` |
| `/compare-prompts` | `POST` | A/B compare `prompt_a` vs. `prompt_b` (`mode=all` or `mode=custom`, `max_retries=0..5`) with accuracy, time, token counts, and outputs | `200`, `400`, `429`/`502` |

### 1. `POST /extract` — Extract a Single Document

```powershell
# Invoice (PDF)
curl.exe -X POST "http://127.0.0.1:8000/extract" `
  -F "doc_type=invoice" `
  -F "prompt_version=v2" `
  -F "file=@demos/invoice.pdf;type=application/pdf"

# Resume (PNG)
curl.exe -X POST "http://127.0.0.1:8000/extract" `
  -F "doc_type=resume" `
  -F "prompt_version=v2" `
  -F "file=@demos/resume_grad.png;type=image/png"

# Clinical Blood Report (WEBP)
curl.exe -X POST "http://127.0.0.1:8000/extract" `
  -F "doc_type=report" `
  -F "prompt_version=v2" `
  -F "file=@demos/report_blood_lab.webp;type=image/webp"

# Negative test: Unsupported .docx -> HTTP 400
curl.exe -X POST "http://127.0.0.1:8000/extract" `
  -F "doc_type=invoice" `
  -F "prompt_version=v2" `
  -F "file=@demos/invoice_sample.docx;type=application/vnd.openxmlformats-officedocument.wordprocessingml.document"
```

### 2. `POST /score-pair` — Score One Document Against Ground Truth (1 API Call)

```powershell
curl.exe -X POST "http://127.0.0.1:8000/score-pair" `
  -F "doc_type=invoice" `
  -F "prompt_version=v2" `
  -F "file=@demos/invoice.pdf;type=application/pdf" `
  -F "truth_file=@demos/invoice.json;type=application/json"
```

### 3. `POST /compare-prompts` — A/B Compare `v1` vs. `v2`

```powershell
# Mode A: Compare across ALL labeled files in test_set/invoice/
curl.exe -X POST "http://127.0.0.1:8000/compare-prompts?doc_type=invoice&prompt_a=v1&prompt_b=v2&mode=all"

# Mode B: Compare on a CUSTOM uploaded set with max_retries=0 (first-pass eval)
curl.exe -X POST "http://127.0.0.1:8000/compare-prompts?doc_type=invoice&prompt_a=v1&prompt_b=v2&mode=custom&max_retries=0" `
  -F "files=@demos/invoice.pdf;type=application/pdf" `
  -F "files=@demos/invoice_saas.png;type=image/png" `
  -F "truth_files=@demos/invoice.json;type=application/json" `
  -F "truth_files=@demos/invoice_saas.json;type=application/json"
```

### Direct Python CLI Extraction (No Server Needed)

```powershell
.\venv\Scripts\python.exe -c "import json; from pathlib import Path; from extractor import extract_document; res = extract_document(Path('demos/invoice.pdf').read_bytes(), 'application/pdf', 'invoice', 'v2'); print(json.dumps(res, indent=2, default=str))"
```

---

## Core Modules & Functions Reference

| Module | Key Functions / Classes | Responsibility |
|---|---|---|
| [schemas.py](./schemas.py) | `InvoiceSchema`, `ResumeSchema`, `ReportSchema`, `get_schema(doc_type)` | Pydantic v2 output schemas, nested helper models, and `doc_type` lookup (raises `ValueError` if invalid) |
| [prompts.py](./prompts.py) | `PROMPTS`, `get_prompt(version, doc_type)` | Zero-shot `v1` baseline and strict rule-guided `v2` extraction prompts |
| [extractor.py](./extractor.py) | `get_client()`, `_call_gemini()`, `extract_document_with_metrics()`, `extract_document()` | Gemini multimodal call, 60s timeout, 30s `429` RPM retry, token/time tracking, and Pydantic self-correction |
| [evaluator.py](./evaluator.py) | `score_field(pred, truth)`, `evaluate_dataset(pairs)`, `compare_prompts(results_a, results_b, name_a, name_b)` | Type-dispatched scoring (`0.0–1.0`), per-field/overall percentage aggregation, and A/B winner + regression deltas |
| [app.py](./app.py) | `_load_test_items()`, `_load_custom_items()`, `_safe_extract()`, `extract_endpoint()`, `score_pair_endpoint()`, `compare_prompts_endpoint()` | FastAPI routes, upload/MIME/JSON/`doc_type` validation, threadpool execution, and HTTP error mapping |
| [seed_testset.py](./seed_testset.py) | `seed_invoices()`, `seed_resumes()`, `seed_reports()`, `seed_edge_cases()` | Generates synthetic PDFs, images, noisy scans, and Pydantic-validated JSON ground truth |
| [tests/test_core.py](./tests/test_core.py) | `test_schema_validation`, `test_score_field_logic`, `test_retry_on_bad_json`, `test_compare_prompts`, `test_extract_endpoint_mocked`, `test_load_test_items_and_edge_cases` | Fast, deterministic offline `pytest` verification with mocked Gemini responses |

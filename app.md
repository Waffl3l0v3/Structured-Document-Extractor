# API & Orchestration Architecture (`app.py`)

This document explains the architecture, request lifecycles, concurrency model, error-handling contracts, and design decisions behind [app.py](./app.py).

---

## 1. Role in the System

`app.py` is the **FastAPI web and orchestration layer** of the Structured Document Extractor. It connects `schemas.py`, `prompts.py`, `extractor.py`, `evaluator.py`, and `test_set/` into three endpoints accessible from any HTTP client, CLI (`curl.exe`), or Swagger UI (`/docs`):

1. **`POST /extract`** — Single-document real-time extraction (file upload → validated JSON).
2. **`POST /score-pair`** — Single-document extraction + field-by-field accuracy against an uploaded ground-truth `.json`.
3. **`POST /compare-prompts`** — A/B prompt benchmarking across either all `test_set/{doc_type}/` pairs (`mode=all`) or uploaded custom pairs (`mode=custom`), with configurable `max_retries`, timing, token counts, and raw outputs.

![App FastAPI Architecture](diagrams/app_architecture.png)

---

## 2. Shared Helpers & Validation (`L37-L148`)

To keep endpoints clean and consistent, shared logic lives in small single-purpose helpers:

- **`_api_error_to_http(err)` (`L38-L40`)**: Converts `google.genai.errors.APIError` into a clean JSON `HTTPException` (`e.code` for 4xx/5xx or `502`).
- **`_load_test_items(doc_type)` (`L43-L68`)**: Scans `sorted(test_set/{doc_type}/*.json)` and pairs each label with its sibling document sharing the same filename stem, resolving MIME via `EXT_TO_MIME.get(ext) or mimetypes.guess_type(name)[0]`. Raises `FileNotFoundError` loudly on missing folders or orphaned `.json` files.
- **`_read_doc_upload(file)` (`L71-L80`)**: Enforces `ALLOWED_MIME_TYPES` (`pdf`, `png`, `jpeg`, `webp`) and rejects 0-byte uploads (`HTTP 400`).
- **`_read_json_upload(truth_file, expected_doc_type)` (`L83-L100`)**: Parses uploaded ground-truth JSON, verifies it is a JSON object, and checks that `truth["doc_type"]` (when present) matches the requested `doc_type` — preventing silent schema-mismatch scoring (`HTTP 400`).
- **`_load_custom_items(files, truth_files, doc_type)` (`L103-L130`)**: Validates equal file counts; pairs 1-to-1 directly when a single pair is uploaded, or matches by filename stem for multi-file uploads.
- **`_safe_extract(...)` (`L133-L148`)**: Runs `extract_document` off the event loop via `await run_in_threadpool(...)` and maps exceptions consistently (`ValidationError` → `422` caught **before** `ValueError` → `400`, since Pydantic v2's `ValidationError` subclasses `ValueError`; `APIError` → `_api_error_to_http`).

---

## 3. Endpoints

### A. `POST /extract` (`L152-L160`)
Accepts multipart form fields `doc_type`, `prompt_version` (default `"v2"`), and `file` (`UploadFile`). Calls `_read_doc_upload` → `_safe_extract` and returns the validated structured JSON dict (`200`), or `400` / `422` / upstream `APIError` status.

### B. `POST /score-pair` (`L163-L183`)
Accepts multipart form fields `doc_type`, `prompt_version` (default `"v2"`), `file`, and `truth_file` (`.json`). Extracts the document in 1 API call, scores it via `evaluate_dataset([(pred_dict, truth_dict)])`, and returns:

```json
{
  "doc_type": "invoice",
  "prompt_version": "v2",
  "overall_accuracy_pct": 100.0,
  "field_accuracy": { "inv_no": 100.0, "total_amount": 100.0 },
  "predicted": { "...": "..." },
  "truth": { "...": "..." }
}
```

### C. `POST /compare-prompts` (`L186-L288`)
Compares `prompt_a` (default `"v1"`) vs. `prompt_b` (default `"v2"`) with query parameters `doc_type`, `mode` (`"all"` or `"custom"`), and `max_retries` (`0–5`, default `2`), plus optional multipart `files` and `truth_files` when `mode="custom"`.

![POST /compare-prompts Execution Sequence](diagrams/compare_prompts_sequence.png)

**Key design decisions:**
1. **Upfront validation (`L196-L206`)**: Calls `get_schema(doc_type)` and validates both prompt versions exist in `PROMPTS` before loading files or calling Gemini.
2. **Per-document fault isolation (`L219-L253`)**: Inside `_run_batch()`, a single document's `ValidationError` or `ValueError` records `pred_dict = {}` (scoring `0.0` on non-null fields) and increments `failed_documents` rather than aborting the whole benchmark.
3. **Clean separation of metrics (`L267-L288`)**:
   - **`performance`**: `total_time_s`, `avg_time_s`, `input_tokens`, `output_tokens`, `total_tokens`, `total_attempts` per prompt + `time_delta_s` and `token_delta`.
   - **`details`**: `overall_accuracy_pct`, `field_accuracy`, `num_documents`, `total_fields_evaluated`, and `failed_documents` per prompt.
   - **`outputs`**: Full extracted dicts for both `prompt_a` and `prompt_b` for side-by-side inspection.

### Sample `/compare-prompts` Response

```json
{
  "doc_type": "invoice",
  "mode": "custom",
  "max_retries": 0,
  "winner": "v2",
  "v1": 85.0,
  "v2": 100.0,
  "overall_delta_pct": 15.0,
  "field_deltas": { "inv_date": 100.0, "inv_no": 0.0 },
  "improved_fields": ["inv_date"],
  "regressed_fields": [],
  "unchanged_fields": ["inv_no"],
  "performance": {
    "v1": { "total_time_s": 1.2, "avg_time_s": 1.2, "input_tokens": 400, "output_tokens": 150, "total_tokens": 550, "total_attempts": 1 },
    "v2": { "total_time_s": 1.5, "avg_time_s": 1.5, "input_tokens": 600, "output_tokens": 150, "total_tokens": 750, "total_attempts": 1 },
    "time_delta_s": 0.3,
    "token_delta": 200
  },
  "details": {
    "v1": { "overall_accuracy_pct": 85.0, "field_accuracy": { "...": 100.0 }, "num_documents": 1, "total_fields_evaluated": 13, "failed_documents": 0 },
    "v2": { "overall_accuracy_pct": 100.0, "field_accuracy": { "...": 100.0 }, "num_documents": 1, "total_fields_evaluated": 13, "failed_documents": 0 }
  },
  "outputs": { "v1": [{}], "v2": [{}] }
}
```

---

## 4. Running the Server

```powershell
.\venv\Scripts\pip.exe install -r requirements.txt
.\venv\Scripts\python.exe app.py
```

Open Swagger UI at `http://127.0.0.1:8000/docs`, or test via PowerShell (`curl.exe`):

```powershell
# Single extraction
curl.exe -X POST "http://127.0.0.1:8000/extract" `
  -F "doc_type=invoice" -F "prompt_version=v2" `
  -F "file=@demos/invoice.pdf;type=application/pdf"

# Score one pair
curl.exe -X POST "http://127.0.0.1:8000/score-pair" `
  -F "doc_type=invoice" -F "prompt_version=v2" `
  -F "file=@demos/invoice.pdf;type=application/pdf" `
  -F "truth_file=@demos/invoice.json;type=application/json"

# Compare prompts (custom set, first-pass max_retries=0)
curl.exe -X POST "http://127.0.0.1:8000/compare-prompts?doc_type=invoice&prompt_a=v1&prompt_b=v2&mode=custom&max_retries=0" `
  -F "files=@demos/invoice.pdf;type=application/pdf" `
  -F "truth_files=@demos/invoice.json;type=application/json"
```

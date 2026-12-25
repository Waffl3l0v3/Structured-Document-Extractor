# Extractor Architecture & Logic (`extractor.py`)

This document explains the architecture, execution flow, timeout/rate-limit handling, timing/token metrics, and self-correcting retry logic behind [extractor.py](./extractor.py).

---

## 1. Role in the System

`extractor.py` is the **core LLM extraction engine** of the Structured Document Extractor. It bridges raw uploaded/test documents with Gemini's multimodal structured-output API and guarantees that every returned dictionary conforms strictly to the target Pydantic schema from [schemas.py](./schemas.py).

- **Inputs**: Raw `file_bytes`, `mime_type`, `doc_type` (`"invoice"`, `"resume"`, `"report"`), `prompt_version` (`"v1"` or `"v2"`), and `max_retries`.
- **Public functions**:
  - `extract_document_with_metrics(...) -> tuple[dict, dict]` — Returns `(validated_dict, metrics_dict)` with `elapsed_s`, `input_tokens`, `output_tokens`, `total_tokens`, and `attempts` (used by `POST /compare-prompts`).
  - `extract_document(...) -> dict` — Thin wrapper returning only `validated_dict` (used by `POST /extract`, `POST /score-pair`, and direct CLI calls).
- **Collaborators**:
  - [schemas.py](./schemas.py) (`get_schema`) — resolves the Pydantic schema class (raises `ValueError` on unknown `doc_type`).
  - [prompts.py](./prompts.py) (`get_prompt`) — resolves `v1` or `v2` prompt text (raises `ValueError` on unknown version).
  - [app.py](./app.py) — calls `extract_document()` and `extract_document_with_metrics()` via `run_in_threadpool`.

---

## 2. End-to-End Architecture Flow

![Extractor End-to-End Flow](diagrams/extractor_flow.png)

---

## 3. Step-by-Step Component & Logic Breakdown

### A. Configuration & Client Factory (`L12-L21`)

- **`MODEL_NAME = "gemini-3.1-flash-lite"`** — Fast multimodal Gemini Flash-Lite model.
- **`REQUEST_TIMEOUT_MS = 60_000`** — Hard **60-second** HTTP timeout via `types.HttpOptions(timeout=REQUEST_TIMEOUT_MS)` so stalled network connections fail cleanly instead of hanging indefinitely.
- **`RATE_LIMIT_WAIT_SECONDS = 30`** & **`MAX_RATE_LIMIT_RETRIES = 3`** — Simple, predictable rate-limit retry settings.
- **`load_dotenv(override=True)`**: Loads `.env` values cleanly on module import.
- **`get_client() -> genai.Client`**: Automatically reads `GOOGLE_API_KEY` or `GEMINI_API_KEY` from the environment. Keeping creation inside a function makes unit-test mocking trivial.

### B. Rate-Limit Retry Wrapper (`_call_gemini`, `L24-L40`)

Batch benchmarks (`POST /compare-prompts`) run multiple documents back-to-back and can hit Gemini Free Tier per-minute limits. `_call_gemini()` handles this simply:

1. Catches `google.genai.errors.APIError` when `e.code == 429`.
2. **Daily quota fast-fail**: Checks `"PerDay" not in str(e)` — if daily quota is exhausted, re-raises immediately instead of sleeping pointlessly.
3. **Wait & retry**: Prints a 1-line status message, sleeps `RATE_LIMIT_WAIT_SECONDS` (`30s`), and retries up to `MAX_RATE_LIMIT_RETRIES` (`3`) times without consuming any Pydantic validation retries.

### C. Fail-Fast Input Resolution & Packaging (`L50-L67`)

1. `schema_cls = get_schema(doc_type)` and `prompt = get_prompt(prompt_version, doc_type)` both raise `ValueError` immediately on invalid inputs (mapped to HTTP `400` in [app.py](./app.py)).
2. Wraps raw bytes in `file_part = types.Part.from_bytes(data=file_bytes, mime_type=mime_type)` and builds `contents = [file_part, prompt]` **before** the loop so retries keep the original document and instructions while appending error feedback.

### D. Constrained Generation, Timing & Token Tracking (`L69-L90`)

- Runs `for attempt in range(max_retries + 1)` (e.g., `max_retries=2` → up to 3 total attempts; `max_retries=0` → strict single-pass extraction).
- Sends `GenerateContentConfig(response_mime_type="application/json", response_schema=schema_cls, temperature=0.0)` for deterministic schema-constrained JSON output.
- Accumulates `total_time_s` (`time.perf_counter()`), `input_tokens`, and `output_tokens` from `response.usage_metadata` across attempts.
- Prints concise 1-line `flush=True` stage logs (never dumps raw JSON payloads to the terminal):
  ```text
  [extract] start doc_type=invoice prompt=v2 mime=application/pdf size=2840B model=gemini-3.1-flash-lite
  [extract] attempt 1/3 -> calling gemini-3.1-flash-lite...
  [extract] attempt 1/3 <- 742 chars in 2.15s (in=580, out=184 tokens)
  [extract] attempt 1/3 -> validation passed
  ```

### E. Empty Response Guard & Pydantic Self-Correction (`L92-L119`)

- **Empty response guard**: If `response.text` is empty/`None`, appends a recovery nudge and retries (or raises `ValueError` on the final attempt).
- **Hard validation gate**: Calls `schema_cls.model_validate_json(response.text)`. On success, returns `(validated.model_dump(), metrics)`.

![Extractor Self-Correcting Retry Sequence](diagrams/extractor_retry_sequence.png)

- **Targeted self-repair**: On `ValidationError`, appends both `response.text` and the exact Pydantic error trace `e` to `contents` so the model fixes only invalid fields on the next attempt.
- **Bounded failure**: Re-raises `ValidationError` if the final attempt fails (`POST /extract` and `POST /score-pair` return HTTP `422`; `POST /compare-prompts` records `{}` and increments `failed_documents`).

---

## 4. Practical Notes

- **`model_dump()` vs. `model_dump(mode="json")`**: `validated.model_dump()` keeps Python `datetime.date` objects (FastAPI serializes them automatically to ISO strings in HTTP responses, and [evaluator.py](./evaluator.py) normalizes `date` via `.isoformat()`).
- **Retry token budget**: Keeping `max_retries` small (`0–2`) bounds latency and token spend; set `max_retries=0` on `POST /compare-prompts` to measure pure first-pass prompt performance.

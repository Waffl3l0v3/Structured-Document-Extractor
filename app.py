import json
import mimetypes
from pathlib import Path
import time
from typing import Literal

from fastapi import FastAPI, File, Form, HTTPException, Query, UploadFile
from fastapi.concurrency import run_in_threadpool
from google.genai.errors import APIError
from pydantic import ValidationError

from evaluator import compare_prompts, evaluate_dataset
from extractor import extract_document, extract_document_with_metrics
from prompts import PROMPTS
from schemas import get_schema

ALLOWED_MIME_TYPES = {
    "application/pdf",
    "image/png",
    "image/jpeg",
    "image/webp",
}

EXT_TO_MIME = {
    ".pdf": "application/pdf",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
}

TEST_SET_DIR = Path(__file__).resolve().parent / "test_set"

app = FastAPI(title="Structured Document Extractor")


# ------------ HELPERS ---------------
def _api_error_to_http(err: APIError) -> HTTPException:
    status = err.code if isinstance(err.code, int) and 400 <= err.code < 600 else 502
    return HTTPException(status_code=status, detail=f"Gemini API error: {err.message or err}")


def _load_test_items(doc_type: str) -> list[tuple[bytes, str, dict]]:
    """Load (file_bytes, mime_type, truth_dict) tuples from test_set/{doc_type}/."""
    doc_dir = TEST_SET_DIR / doc_type
    if not doc_dir.is_dir():
        raise FileNotFoundError(f"Test set directory not found: {doc_dir}")

    items: list[tuple[bytes, str, dict]] = []
    for json_path in sorted(doc_dir.glob("*.json")):
        match_doc: Path | None = None
        match_mime: str | None = None

        for candidate in sorted(doc_dir.glob(f"{json_path.stem}.*")):
            if candidate.suffix.lower() == ".json":
                continue
            mime = EXT_TO_MIME.get(candidate.suffix.lower()) or mimetypes.guess_type(candidate.name)[0]
            if mime in ALLOWED_MIME_TYPES:
                match_doc = candidate
                match_mime = mime
                break

        if match_doc is None or match_mime is None:
            raise FileNotFoundError(f"No supported document file matching '{json_path.stem}' in {doc_dir}")

        truth_dict = json.loads(json_path.read_text(encoding="utf-8"))
        items.append((match_doc.read_bytes(), match_mime, truth_dict))

    return items


async def _read_doc_upload(file: UploadFile) -> tuple[bytes, str]:
    if file.content_type not in ALLOWED_MIME_TYPES:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported file content_type: {file.content_type!r}. Allowed: {sorted(ALLOWED_MIME_TYPES)}",
        )
    file_bytes = await file.read()
    if not file_bytes:
        raise HTTPException(status_code=400, detail=f"Uploaded file '{file.filename}' is empty.")
    return file_bytes, file.content_type


async def _read_json_upload(truth_file: UploadFile) -> dict:
    raw = await truth_file.read()
    if not raw:
        raise HTTPException(status_code=400, detail=f"Ground-truth file '{truth_file.filename}' is empty.")
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as e:
        raise HTTPException(status_code=400, detail=f"Invalid JSON in '{truth_file.filename}': {e}")
    if not isinstance(data, dict):
        raise HTTPException(status_code=400, detail=f"Ground-truth JSON '{truth_file.filename}' must be an object.")
    return data


async def _load_custom_items(
    files: list[UploadFile] | None,
    truth_files: list[UploadFile] | None,
) -> list[tuple[bytes, str, dict]]:
    if not files or not truth_files:
        raise HTTPException(status_code=400, detail="mode='custom' requires uploading both 'files' and 'truth_files'.")
    if len(files) != len(truth_files):
        raise HTTPException(
            status_code=400,
            detail=f"Mismatch: uploaded {len(files)} document(s) but {len(truth_files)} truth JSON file(s).",
        )

    if len(files) == 1:
        doc_bytes, mime = await _read_doc_upload(files[0])
        truth = await _read_json_upload(truth_files[0])
        return [(doc_bytes, mime, truth)]

    truth_by_stem = {
        Path(tf.filename or "").stem: await _read_json_upload(tf)
        for tf in truth_files
    }
    items: list[tuple[bytes, str, dict]] = []
    for doc_file in files:
        stem = Path(doc_file.filename or "").stem
        if stem not in truth_by_stem:
            raise HTTPException(status_code=400, detail=f"No ground-truth JSON matching filename '{stem}'.")
        doc_bytes, mime = await _read_doc_upload(doc_file)
        items.append((doc_bytes, mime, truth_by_stem[stem]))
    return items


async def _safe_extract(file_bytes: bytes, mime_type: str, doc_type: str, prompt_version: str) -> dict:
    """Run extract_document in a background thread and convert errors into HTTP responses."""
    try:
        return await run_in_threadpool(
            extract_document,
            file_bytes=file_bytes,
            mime_type=mime_type,
            doc_type=doc_type,
            prompt_version=prompt_version,
        )
    except ValidationError as e:
        raise HTTPException(status_code=422, detail=e.errors())
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except APIError as e:
        raise _api_error_to_http(e)


# ------------ ENDPOINTS ---------------
@app.post("/extract")
async def extract_endpoint(
    doc_type: str = Form(...),
    prompt_version: str = Form("v2"),
    file: UploadFile = File(...),
) -> dict:
    """Extract structured JSON from a single uploaded PDF or image."""
    file_bytes, mime_type = await _read_doc_upload(file)
    return await _safe_extract(file_bytes, mime_type, doc_type, prompt_version)


@app.post("/score-pair")
async def score_pair_endpoint(
    doc_type: str = Form(...),
    prompt_version: str = Form("v2"),
    file: UploadFile = File(...),
    truth_file: UploadFile = File(...),
) -> dict:
    """Extract one document and score it field-by-field against an uploaded ground-truth JSON."""
    file_bytes, mime_type = await _read_doc_upload(file)
    truth_dict = await _read_json_upload(truth_file)
    pred_dict = await _safe_extract(file_bytes, mime_type, doc_type, prompt_version)

    score = evaluate_dataset([(pred_dict, truth_dict)])
    return {
        "doc_type": doc_type,
        "prompt_version": prompt_version,
        "overall_accuracy_pct": score["overall_accuracy_pct"],
        "field_accuracy": score["field_accuracy"],
        "predicted": pred_dict,
        "truth": truth_dict,
    }


@app.post("/compare-prompts")
async def compare_prompts_endpoint(
    doc_type: str,
    prompt_a: str = "v1",
    prompt_b: str = "v2",
    mode: Literal["all", "custom"] = "all",
    max_retries: int = Query(default=2, ge=0, le=5),
    files: list[UploadFile] | None = File(default=None),
    truth_files: list[UploadFile] | None = File(default=None),
) -> dict:
    """Compare two prompts on test_set/{doc_type}/ (mode='all') or uploaded custom pairs (mode='custom')."""
    try:
        get_schema(doc_type)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    for version in (prompt_a, prompt_b):
        if version not in PROMPTS:
            raise HTTPException(
                status_code=400,
                detail=f"Unknown prompt version: {version!r}. Expected one of {list(PROMPTS)}.",
            )

    if mode == "custom":
        test_items = await _load_custom_items(files, truth_files)
    else:
        try:
            test_items = _load_test_items(doc_type)
        except (FileNotFoundError, ValueError, json.JSONDecodeError) as e:
            raise HTTPException(status_code=400, detail=str(e))
        if not test_items:
            raise HTTPException(status_code=400, detail=f"No labeled test files found in test_set/{doc_type}/.")

    def _run_batch(prompt_version: str) -> tuple[list[tuple[dict, dict]], int, dict]:
        pairs: list[tuple[dict, dict]] = []
        failures = 0
        total_time_s = 0.0
        input_tokens = 0
        output_tokens = 0
        total_attempts = 0

        for file_bytes, mime_type, truth_dict in test_items:
            start = time.perf_counter()
            try:
                pred_dict, metrics = extract_document_with_metrics(
                    file_bytes=file_bytes,
                    mime_type=mime_type,
                    doc_type=doc_type,
                    prompt_version=prompt_version,
                    max_retries=max_retries,
                )
                total_time_s += metrics.get("elapsed_s", time.perf_counter() - start)
                input_tokens += metrics.get("input_tokens", 0)
                output_tokens += metrics.get("output_tokens", 0)
                total_attempts += metrics.get("attempts", 1)
            except (ValidationError, ValueError):
                total_time_s += time.perf_counter() - start
                pred_dict = {}
                failures += 1
            pairs.append((pred_dict, truth_dict))

        perf = {
            "total_time_s": round(total_time_s, 2),
            "avg_time_s": round(total_time_s / len(test_items), 2),
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "total_tokens": input_tokens + output_tokens,
            "total_attempts": total_attempts,
        }
        return pairs, failures, perf

    try:
        pairs_a, failures_a, perf_a = await run_in_threadpool(_run_batch, prompt_a)
        pairs_b, failures_b, perf_b = await run_in_threadpool(_run_batch, prompt_b)
    except APIError as e:
        raise _api_error_to_http(e)

    results_a = evaluate_dataset(pairs_a)
    results_b = evaluate_dataset(pairs_b)
    comparison = compare_prompts(results_a, results_b, name_a=prompt_a, name_b=prompt_b)

    return {
        "doc_type": doc_type,
        "mode": mode,
        "max_retries": max_retries,
        **comparison,
        "performance": {
            prompt_a: perf_a,
            prompt_b: perf_b,
            "time_delta_s": round(perf_b["total_time_s"] - perf_a["total_time_s"], 2),
            "token_delta": perf_b["total_tokens"] - perf_a["total_tokens"],
        },
        "details": {
            prompt_a: {**results_a, "failed_documents": failures_a},
            prompt_b: {**results_b, "failed_documents": failures_b},
        },
        "outputs": {
            prompt_a: [pred for pred, _ in pairs_a],
            prompt_b: [pred for pred, _ in pairs_b],
        },
    }


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("app:app", host="127.0.0.1", port=8000, reload=True)

import time

from dotenv import load_dotenv
from google import genai
from google.genai import types
from google.genai.errors import APIError
from pydantic import ValidationError

from prompts import get_prompt
from schemas import get_schema

MODEL_NAME = "gemini-3.1-flash-lite"
REQUEST_TIMEOUT_MS = 60_000  # 60s HTTP timeout
RATE_LIMIT_WAIT_SECONDS = 30
MAX_RATE_LIMIT_RETRIES = 3

load_dotenv(override=True)


def get_client() -> genai.Client:
    return genai.Client(http_options=types.HttpOptions(timeout=REQUEST_TIMEOUT_MS))


def _call_gemini(client: genai.Client, contents: list, config: types.GenerateContentConfig):
    """Call Gemini and wait/retry automatically on per-minute (429) rate limits."""
    for retry in range(MAX_RATE_LIMIT_RETRIES + 1):
        try:
            return client.models.generate_content(
                model=MODEL_NAME,
                contents=contents,
                config=config,
            )
        except APIError as e:
            is_rpm_limit = e.code == 429 and "PerDay" not in str(e)
            if not is_rpm_limit or retry == MAX_RATE_LIMIT_RETRIES:
                raise
            print(
                f"[extract] rate limited (429) — waiting {RATE_LIMIT_WAIT_SECONDS}s "
                f"(retry {retry + 1}/{MAX_RATE_LIMIT_RETRIES})...",
                flush=True,
            )
            time.sleep(RATE_LIMIT_WAIT_SECONDS)


def extract_document_with_metrics(
    file_bytes: bytes,
    mime_type: str,
    doc_type: str,
    prompt_version: str = "v2",
    max_retries: int = 2,
) -> tuple[dict, dict]:
    """Extract structured JSON from a file and return (data_dict, metrics_dict)."""
    schema_cls = get_schema(doc_type)
    prompt = get_prompt(prompt_version, doc_type)

    print(
        f"[extract] start doc_type={doc_type} prompt={prompt_version} "
        f"mime={mime_type} size={len(file_bytes)}B model={MODEL_NAME}",
        flush=True,
    )

    client = get_client()
    file_part = types.Part.from_bytes(data=file_bytes, mime_type=mime_type)
    contents: list = [file_part, prompt]
    config = types.GenerateContentConfig(
        response_mime_type="application/json",
        response_schema=schema_cls,
        temperature=0.0,
    )

    total_attempts = max_retries + 1
    total_time_s = 0.0
    input_tokens = 0
    output_tokens = 0

    for attempt in range(total_attempts):
        print(f"[extract] attempt {attempt + 1}/{total_attempts} -> calling {MODEL_NAME}...", flush=True)
        start = time.perf_counter()
        response = _call_gemini(client, contents, config)
        elapsed = time.perf_counter() - start
        total_time_s += elapsed

        usage = getattr(response, "usage_metadata", None)
        if usage is not None:
            input_tokens += getattr(usage, "prompt_token_count", 0) or 0
            output_tokens += getattr(usage, "candidates_token_count", 0) or 0

        print(
            f"[extract] attempt {attempt + 1}/{total_attempts} <- "
            f"{len(response.text or '')} chars in {elapsed:.2f}s "
            f"(in={input_tokens}, out={output_tokens} tokens)",
            flush=True,
        )

        if not response.text:
            if attempt == max_retries:
                raise ValueError("Model returned an empty response.")
            contents.append("Your previous response was empty. Return valid JSON matching the schema.")
            continue

        try:
            validated = schema_cls.model_validate_json(response.text)
            print(f"[extract] attempt {attempt + 1}/{total_attempts} -> validation passed", flush=True)
            metrics = {
                "elapsed_s": round(total_time_s, 3),
                "input_tokens": input_tokens,
                "output_tokens": output_tokens,
                "total_tokens": input_tokens + output_tokens,
                "attempts": attempt + 1,
            }
            return validated.model_dump(), metrics
        except ValidationError as e:
            print(f"[extract] validation error (attempt {attempt + 1}/{total_attempts}): {e}", flush=True)
            if attempt == max_retries:
                raise
            contents.append(
                f"Your previous JSON output failed validation:\n{response.text}\n\n"
                f"Validation errors:\n{e}\n\n"
                "Fix only the invalid fields and return corrected JSON matching the schema."
            )


def extract_document(
    file_bytes: bytes,
    mime_type: str,
    doc_type: str,
    prompt_version: str = "v2",
    max_retries: int = 2,
) -> dict:
    """Extract structured JSON from a file and return the validated dict."""
    data, _ = extract_document_with_metrics(
        file_bytes=file_bytes,
        mime_type=mime_type,
        doc_type=doc_type,
        prompt_version=prompt_version,
        max_retries=max_retries,
    )
    return data

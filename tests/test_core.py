import json
import sys
import tempfile
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient
from google.genai.errors import APIError
from pydantic import ValidationError

# Ensure project root is importable regardless of where pytest is run from
ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import app as app_module
from evaluator import compare_prompts, evaluate_dataset, score_field
import extractor
from schemas import InvoiceSchema, ReportSchema, ResumeSchema, get_schema

client = TestClient(app_module.app)

VALID_INVOICE = {
    "doc_type": "invoice",
    "inv_no": "INV-2026-001",
    "inv_date": "2026-01-15",
    "due_date": "2026-02-14",
    "currency": "INR",
    "seller": {
        "name": "Acme Tech Pvt Ltd",
        "address": "Bengaluru, KA",
        "gstin": "29ABCDE1234F1Z5",
        "email": "billing@acmetech.in",
    },
    "buyer": {
        "name": "Globex Corp",
        "address": "Mumbai, MH",
        "gstin": None,
        "email": "ap@globex.com",
    },
    "items": [
        {
            "description": "Consulting Hours",
            "quantity": 2.5,
            "unit_price": 1000.0,
            "tax_rate": 18.0,
            "amount": 2500.0,
        }
    ],
    "subtotal": 2500.0,
    "discount_amount": None,
    "shipping_amount": None,
    "tax_amount": 450.0,
    "total_amount": 2950.0,
    "payment_status": "Unpaid",
}


def test_schema_validation() -> None:
    inv = InvoiceSchema.model_validate_json(json.dumps(VALID_INVOICE))
    assert inv.inv_no == "INV-2026-001"
    assert inv.inv_date == date(2026, 1, 15)
    assert inv.items is not None and inv.items[0].quantity == 2.5

    res = ResumeSchema.model_validate({"doc_type": "resume", "candidate_name": "Asha Rao", "skills": ["Python"]})
    assert res.candidate_name == "Asha Rao"

    rep = ReportSchema.model_validate({"doc_type": "report", "report_title": "Q4 Benchmark", "creation_date": "2026-01-10"})
    assert rep.creation_date == date(2026, 1, 10)

    # Bad types / invalid literals raise ValidationError
    bad_payloads = [
        {**VALID_INVOICE, "inv_date": "15/01/2026"},
        {**VALID_INVOICE, "total_amount": "two thousand"},
        {**VALID_INVOICE, "doc_type": "receipt"},
        {**VALID_INVOICE, "payment_status": "Maybe"},
    ]
    for payload in bad_payloads:
        with pytest.raises(ValidationError):
            InvoiceSchema.model_validate_json(json.dumps(payload))

    with pytest.raises(ValueError):
        get_schema("unknown")


def test_score_field_logic() -> None:
    # Nulls
    assert score_field(None, None) == 1.0
    assert score_field(None, "value") == 0.0
    assert score_field("value", None) == 0.0

    # Booleans vs numbers
    assert score_field(True, True) == 1.0
    assert score_field(True, False) == 0.0
    assert score_field(True, 1) == 0.0

    # Numbers (+/- 0.01 tolerance)
    assert score_field(100.005, 100.0) == 1.0
    assert score_field(100.01, 100.0) == 1.0
    assert score_field(100.02, 100.0) == 0.0

    # Strings & dates
    assert score_field("  Acme Corp ", "acme corp") == 1.0
    assert 0.85 < score_field("Acme Corp.", "Acme Corp") < 1.0
    assert score_field(date(2026, 1, 15), "2026-01-15") == 1.0

    # Lists (Jaccard) & nested dicts
    assert score_field([], []) == 1.0
    assert score_field(["Python", "SQL"], ["sql", "python"]) == 1.0
    assert score_field(["Python", "SQL"], ["sql", "python", "Docker"]) == 2 / 3
    assert score_field([{"a": 1, "b": 2}], [{"b": 2, "a": 1}]) == 1.0
    assert score_field({"name": "Acme", "gstin": None}, {"name": "ACME", "gstin": None}) == 1.0
    assert score_field("100", 100.0) == 0.0


def test_retry_on_bad_json() -> None:
    bad_json = json.dumps({**VALID_INVOICE, "inv_date": "15/01/2026"})
    good_json = json.dumps(VALID_INVOICE)

    # Recovers on attempt 2 after appending validation feedback
    mock_client = MagicMock()
    mock_client.models.generate_content.side_effect = [
        SimpleNamespace(text=bad_json),
        SimpleNamespace(text=good_json),
    ]
    with patch.object(extractor, "get_client", return_value=mock_client):
        result = extractor.extract_document(b"%PDF-1.4", "application/pdf", "invoice", "v2", max_retries=2)

    assert result["inv_no"] == "INV-2026-001"
    assert mock_client.models.generate_content.call_count == 2
    last_contents = mock_client.models.generate_content.call_args.kwargs["contents"]
    assert len(last_contents) == 3 and "failed validation" in last_contents[-1]

    # Exhausting retries re-raises ValidationError
    mock_fail = MagicMock()
    mock_fail.models.generate_content.side_effect = [SimpleNamespace(text=bad_json), SimpleNamespace(text=bad_json)]
    with patch.object(extractor, "get_client", return_value=mock_fail):
        with pytest.raises(ValidationError):
            extractor.extract_document(b"%PDF-1.4", "application/pdf", "invoice", "v2", max_retries=1)

    # 429 rate-limit waits and retries automatically
    rate_limit_err = APIError(429, {"error": {"code": 429, "message": "Quota exceeded."}})
    mock_rl = MagicMock()
    mock_rl.models.generate_content.side_effect = [rate_limit_err, SimpleNamespace(text=good_json)]
    with (
        patch.object(extractor, "get_client", return_value=mock_rl),
        patch.object(extractor.time, "sleep") as mock_sleep,
    ):
        rl_result = extractor.extract_document(b"%PDF-1.4", "application/pdf", "invoice", "v2")
    assert rl_result["inv_no"] == "INV-2026-001"
    mock_sleep.assert_called_once_with(extractor.RATE_LIMIT_WAIT_SECONDS)


def test_compare_prompts() -> None:
    t1 = {"doc_type": "invoice", "inv_no": "INV-1", "inv_date": "2026-01-15", "total_amount": 100.0}
    t2 = {"doc_type": "invoice", "inv_no": "INV-2", "inv_date": "2026-01-20", "total_amount": 200.0}

    v1_pairs = [
        ({"doc_type": "invoice", "inv_no": "INV-1", "inv_date": None, "total_amount": 100.0}, t1),
        ({"doc_type": "invoice", "inv_no": "INV-2", "inv_date": "2026-01-20", "total_amount": 150.0}, t2),
    ]
    v2_pairs = [
        ({"doc_type": "invoice", "inv_no": "INV-1", "inv_date": "2026-01-15", "total_amount": 100.0}, t1),
        ({"doc_type": "invoice", "inv_no": "INV-2", "inv_date": "2026-01-20", "total_amount": 200.0}, t2),
    ]

    res_v1 = evaluate_dataset(v1_pairs)
    res_v2 = evaluate_dataset(v2_pairs)
    assert "doc_type" not in res_v1["field_accuracy"]
    assert res_v1["overall_accuracy_pct"] == 66.67
    assert res_v2["overall_accuracy_pct"] == 100.0

    report = compare_prompts(res_v1, res_v2, "v1", "v2")
    assert report["winner"] == "v2"
    assert report["overall_delta_pct"] == 33.33
    assert report["field_deltas"] == {"inv_date": 50.0, "inv_no": 0.0, "total_amount": 50.0}
    assert report["improved_fields"] == ["inv_date", "total_amount"]
    assert compare_prompts(res_v2, res_v2)["winner"] == "tie"


def test_extract_endpoint_mocked() -> None:
    # 200 OK
    with patch.object(app_module, "extract_document", return_value=VALID_INVOICE) as mock_ext:
        resp = client.post(
            "/extract",
            data={"doc_type": "invoice", "prompt_version": "v2"},
            files={"file": ("invoice_01.pdf", b"%PDF-1.4 sample", "application/pdf")},
        )
    assert resp.status_code == 200
    assert resp.json()["inv_no"] == "INV-2026-001"
    mock_ext.assert_called_once()

    # 400 on bad MIME & empty file
    resp_mime = client.post(
        "/extract",
        data={"doc_type": "invoice", "prompt_version": "v2"},
        files={"file": ("notes.txt", b"plain text", "text/plain")},
    )
    assert resp_mime.status_code == 400

    resp_empty = client.post(
        "/extract",
        data={"doc_type": "invoice", "prompt_version": "v2"},
        files={"file": ("empty.pdf", b"", "application/pdf")},
    )
    assert resp_empty.status_code == 400

    # 400 on ValueError, 422 on ValidationError
    with patch.object(app_module, "extract_document", side_effect=ValueError("Unknown doc_type")):
        assert client.post(
            "/extract",
            data={"doc_type": "unknown", "prompt_version": "v2"},
            files={"file": ("doc.pdf", b"%PDF-1.4", "application/pdf")},
        ).status_code == 400

    with pytest.raises(ValidationError) as exc_info:
        InvoiceSchema.model_validate({"doc_type": "invoice"})
    with patch.object(app_module, "extract_document", side_effect=exc_info.value):
        assert client.post(
            "/extract",
            data={"doc_type": "invoice", "prompt_version": "v2"},
            files={"file": ("doc.pdf", b"%PDF-1.4", "application/pdf")},
        ).status_code == 422


def test_load_test_items_and_edge_cases() -> None:
    # All 3 benchmark categories have 6 valid pairs covering all 4 MIME types (18 total)
    expected_mimes = {"application/pdf", "image/png", "image/jpeg", "image/webp"}
    for category in ("invoice", "resume", "report"):
        items = app_module._load_test_items(category)
        assert len(items) == 6
        assert {mime for _, mime, _ in items} == expected_mimes
        schema_cls = get_schema(category)
        for file_bytes, _, truth in items:
            assert len(file_bytes) > 0
            schema_cls.model_validate(truth)

    # Not-found, empty, orphaned, corrupted JSON, and unknown extension
    with pytest.raises(FileNotFoundError):
        app_module._load_test_items("does_not_exist")

    edge_root = app_module.TEST_SET_DIR / "edge_cases"
    with patch.object(app_module, "TEST_SET_DIR", edge_root):
        assert app_module._load_test_items("empty_category") == []
        with pytest.raises(FileNotFoundError):
            app_module._load_test_items("orphaned_no_doc")
        with pytest.raises(json.JSONDecodeError):
            app_module._load_test_items("invalid_json_dir")
        with pytest.raises(FileNotFoundError):
            app_module._load_test_items("unknown_mime_dir")

    # mimetypes.guess_type fallback
    with tempfile.TemporaryDirectory() as tmp_dir:
        tmp_root = Path(tmp_dir)
        cat_dir = tmp_root / "invoice"
        cat_dir.mkdir()
        (cat_dir / "guess_01.customimg").write_bytes(b"\x89PNGmock")
        (cat_dir / "guess_01.json").write_text(json.dumps(VALID_INVOICE), encoding="utf-8")
        with (
            patch.object(app_module, "TEST_SET_DIR", tmp_root),
            patch("app.mimetypes.guess_type", return_value=("image/png", None)),
        ):
            loaded = app_module._load_test_items("invoice")
        assert len(loaded) == 1 and loaded[0][1] == "image/png"

    # Out-of-domain blood report uploaded as invoice -> 422
    blood_bytes = (edge_root / "blood_report_cbc.pdf").read_bytes()
    mock_client = MagicMock()
    mock_client.models.generate_content.return_value = SimpleNamespace(text='{"doc_type": "invoice", "inv_no": null}')
    with patch.object(extractor, "get_client", return_value=mock_client):
        resp_blood = client.post(
            "/extract",
            data={"doc_type": "invoice", "prompt_version": "v2"},
            files={"file": ("blood_report_cbc.pdf", blood_bytes, "application/pdf")},
        )
    assert resp_blood.status_code == 422

    # POST /score-pair (200 OK + 400 on invalid JSON)
    truth_bytes = json.dumps(VALID_INVOICE).encode("utf-8")
    with patch.object(app_module, "extract_document", return_value=VALID_INVOICE):
        resp_score = client.post(
            "/score-pair",
            data={"doc_type": "invoice", "prompt_version": "v2"},
            files=[
                ("file", ("sample.pdf", b"%PDF-1.4", "application/pdf")),
                ("truth_file", ("sample.json", truth_bytes, "application/json")),
            ],
        )
    assert resp_score.status_code == 200 and resp_score.json()["overall_accuracy_pct"] == 100.0

    resp_bad_json = client.post(
        "/score-pair",
        data={"doc_type": "invoice", "prompt_version": "v2"},
        files=[
            ("file", ("sample.pdf", b"%PDF-1.4", "application/pdf")),
            ("truth_file", ("bad.json", b"{not valid json", "application/json")),
        ],
    )
    assert resp_bad_json.status_code == 400

    # POST /compare-prompts (custom + all + max_retries + performance metrics)
    seen_retries: list[int] = []

    def _fake_extract(file_bytes, mime_type, doc_type, prompt_version="v2", max_retries=2):
        seen_retries.append(max_retries)
        if prompt_version == "v1":
            return {**VALID_INVOICE, "inv_date": None}, {"elapsed_s": 1.2, "input_tokens": 400, "output_tokens": 150, "total_tokens": 550, "attempts": 1}
        return VALID_INVOICE, {"elapsed_s": 1.5, "input_tokens": 600, "output_tokens": 150, "total_tokens": 750, "attempts": 1}

    with patch.object(app_module, "extract_document_with_metrics", side_effect=_fake_extract):
        resp_custom = client.post(
            "/compare-prompts?doc_type=invoice&prompt_a=v1&prompt_b=v2&mode=custom&max_retries=0",
            files=[
                ("files", ("my_inv.pdf", b"%PDF-1.4", "application/pdf")),
                ("truth_files", ("my_inv.json", truth_bytes, "application/json")),
            ],
        )
        resp_all = client.post("/compare-prompts?doc_type=invoice&prompt_a=v1&prompt_b=v2&mode=all")

    assert resp_custom.status_code == 200
    body = resp_custom.json()
    assert body["mode"] == "custom" and body["max_retries"] == 0 and seen_retries[:2] == [0, 0]
    assert body["winner"] == "v2" and body["performance"]["token_delta"] == 200
    assert resp_all.status_code == 200 and resp_all.json()["details"]["v2"]["num_documents"] == 6

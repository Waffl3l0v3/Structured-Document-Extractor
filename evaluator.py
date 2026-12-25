from collections import defaultdict
from datetime import date
from difflib import SequenceMatcher
import json
from typing import Any


def _to_set_item(item: Any) -> str:
    """Convert any list item (including dicts/dates) into a lowercase string for set comparison."""
    if isinstance(item, dict):
        return json.dumps(item, sort_keys=True, default=str).strip().lower()
    if isinstance(item, date):
        return item.isoformat()
    return str(item).strip().lower()


def score_field(pred: Any, truth: Any) -> float:
    """Score a single extracted value against ground truth on a 0.0 to 1.0 scale."""
    # 1. Nulls
    if pred is None and truth is None:
        return 1.0
    if pred is None or truth is None:
        return 0.0

    # Convert date objects to ISO strings so date and "YYYY-MM-DD" compare cleanly
    if isinstance(pred, date):
        pred = pred.isoformat()
    if isinstance(truth, date):
        truth = truth.isoformat()

    # Check booleans before numbers (in Python, bool is a subclass of int)
    if isinstance(pred, bool) or isinstance(truth, bool):
        return 1.0 if type(pred) is bool and type(truth) is bool and pred == truth else 0.0

    # 2. Numbers (allow +/- 0.01 rounding tolerance)
    if isinstance(pred, (int, float)) and isinstance(truth, (int, float)):
        return 1.0 if abs(pred - truth) <= 0.01 + 1e-9 else 0.0

    # 3. Strings (case/whitespace insensitive similarity)
    if isinstance(pred, str) and isinstance(truth, str):
        p, t = pred.strip().lower(), truth.strip().lower()
        return 1.0 if not p and not t else SequenceMatcher(None, p, t).ratio()

    # 4. Lists (order-independent Jaccard similarity)
    if isinstance(pred, list) and isinstance(truth, list):
        set_a = {_to_set_item(x) for x in pred}
        set_b = {_to_set_item(x) for x in truth}
        if not set_a and not set_b:
            return 1.0
        return len(set_a & set_b) / len(set_a | set_b)

    # 5. Nested dicts (e.g., seller, buyer)
    if isinstance(pred, dict) and isinstance(truth, dict):
        keys = pred.keys() | truth.keys()
        if not keys:
            return 1.0
        return sum(score_field(pred.get(k), truth.get(k)) for k in keys) / len(keys)

    return 0.0


def evaluate_dataset(pairs: list[tuple[dict, dict]]) -> dict:
    """Aggregate field-level and overall extraction accuracy across a dataset.

    Example input (`pairs` is a list of `(pred_dict, truth_dict)` tuples, one per document):
        pairs = [
            (
                # Document 1: predicted output from extract_document(...)
                {"doc_type": "invoice", "inv_no": "INV-001", "total_amount": 500.0},
                # Document 1: ground-truth JSON from test_set/
                {"doc_type": "invoice", "inv_no": "INV-001", "total_amount": 500.0},
            ),
            (
                # Document 2: predicted output
                {"doc_type": "invoice", "inv_no": "INV-002", "total_amount": 250.0},
                # Document 2: ground-truth JSON
                {"doc_type": "invoice", "inv_no": "INV-002", "total_amount": 300.0},
            ),
        ]

    Intermediate grouping (`scores_by_field`):
        {"inv_no": [1.0, 1.0], "total_amount": [1.0, 0.0]}

    Example return value:
        {
            "overall_accuracy_pct": 75.0,
            "field_accuracy": {"inv_no": 100.0, "total_amount": 50.0},
            "num_documents": 2,
            "total_fields_evaluated": 4,
        }
    """
    scores_by_field: dict[str, list[float]] = defaultdict(list)
    all_scores: list[float] = []

    for pred, truth in pairs:
        for field, truth_val in truth.items():
            if field == "doc_type":
                continue
            score = score_field(pred.get(field), truth_val)
            scores_by_field[field].append(score)
            all_scores.append(score)

    field_accuracy = {
        field: round((sum(scores) / len(scores)) * 100, 2)
        for field, scores in scores_by_field.items()
    }
    overall_accuracy_pct = (
        round((sum(all_scores) / len(all_scores)) * 100, 2) if all_scores else 0.0
    )

    return {
        "overall_accuracy_pct": overall_accuracy_pct,
        "field_accuracy": field_accuracy,
        "num_documents": len(pairs),
        "total_fields_evaluated": len(all_scores),
    }


def compare_prompts(
    results_a: dict,
    results_b: dict,
    name_a: str = "v1",
    name_b: str = "v2",
) -> dict:
    """Compare two evaluate_dataset() results and return the winner and per-field deltas."""
    overall_a = results_a["overall_accuracy_pct"]
    overall_b = results_b["overall_accuracy_pct"]

    if overall_b > overall_a:
        winner = name_b
    elif overall_a > overall_b:
        winner = name_a
    else:
        winner = "tie"

    fields_a = results_a.get("field_accuracy", {})
    fields_b = results_b.get("field_accuracy", {})
    all_fields = sorted(fields_a.keys() | fields_b.keys())

    field_deltas = {
        field: round(fields_b.get(field, 0.0) - fields_a.get(field, 0.0), 2)
        for field in all_fields
    }

    return {
        "winner": winner,
        name_a: overall_a,
        name_b: overall_b,
        "overall_delta_pct": round(overall_b - overall_a, 2),
        "field_deltas": field_deltas,
        "improved_fields": [f for f, d in field_deltas.items() if d > 0],
        "regressed_fields": [f for f, d in field_deltas.items() if d < 0],
        "unchanged_fields": [f for f, d in field_deltas.items() if d == 0],
    }

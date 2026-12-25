# Evaluator Architecture & Logic (`evaluator.py`)

This document explains the end-to-end architecture, data flow, design decisions, and edge-case handling behind [evaluator.py](./evaluator.py).
---

## 1. Role in the System

In the Structured Document Extractor pipeline, `evaluator.py` is the **measurement layer** that turns raw LLM extractions into objective accuracy metrics so you can compare prompt versions (e.g., `v1` baseline vs. `v2` refined) across your test set (`invoice`, `resume`, `report` documents).

![Evaluator Three-Stage Pipeline](diagrams/evaluator_pipeline.png)

The module is organized into **three layered algorithms**, each building directly on the previous one:

1. **Field level** — `score_field(pred, truth)` scores a single extracted value on `[0.0, 1.0]`.
2. **Dataset level** — `evaluate_dataset(pairs)` aggregates field scores across all documents into per-field and overall percentages (`0.0–100.0`).
3. **Experiment level** — `compare_prompts(results_a, results_b)` compares two dataset evaluations to pick an A/B winner and expose per-field gains/regressions.

---

## 2. Stage 1 — `score_field(pred, truth) -> float`

Different fields in [schemas.py](./schemas.py) have different semantics: an invoice `total_amount` shouldn't be judged like a `professional_summary`, and an unordered `skills` list shouldn't fail just because two items swapped positions. `score_field` therefore uses **type-dispatched scoring** in a strict priority order.

### Dispatch Flow

![score_field Type-Dispatched Decision Tree](diagrams/score_field_dispatch.png)

### Why Each Rule & Ordering Matters

1. **Nulls**
   - `None` vs `None` → **`1.0`**: Rewards the model for *not* hallucinating an absent optional field (like a missing buyer `gstin` or `payment_status`).
   - `None` vs non-`None` → **`0.0`**: Penalizes both **hallucinations** (model invented a value when truth is `None`) and **omissions** (model returned `None` when truth has a value).

2. **Date Normalization**
   - `InvoiceSchema.inv_date`, `due_date`, and `ReportSchema.creation_date` are `datetime.date` objects when coming from `model_dump()`, whereas ground-truth files loaded via `json.load()` store them as `"YYYY-MM-DD"` strings.
   - Converting any `date` via `.isoformat()` ensures `date(2026, 1, 15)` and `"2026-01-15"` compare on equal footing instead of falling into the type-mismatch `0.0` fallback.

3. **Booleans Before Numbers**
   - **Python gotcha:** `bool` is a subclass of `int`, so `isinstance(True, int)` is `True` and `abs(True - 1) == 0`.
   - Checking `bool` *before* `(int, float)` ensures fields like `WorkExperience.is_current` require an actual boolean match (`True` vs `1` returns `0.0`).

4. **Numbers: `int` / `float`**
   - Returns `1.0` if $|pred - truth| \le 0.01 + 10^{-9}$, else `0.0` (the tiny `1e-9` epsilon guards against IEEE 754 float drift at the exact `0.01` boundary, e.g., `100.01 - 100.0`).
   - Tolerates minor 1-cent rounding differences while strictly rejecting meaningful numerical errors (e.g., misreading `1250.00` as `125.00`).

5. **Strings**
   - Both strings are stripped and lowercased, then scored with `difflib.SequenceMatcher(None, p, t).ratio()` (`0.0–1.0`).
   - Gives proportional partial credit for minor OCR/punctuation differences (e.g., `"Acme Corp."` vs `"Acme Corp"` scores ~`0.95` rather than `0.0`).
   - Explicitly handles `""` vs `""` → `1.0`.

6. **Lists & `_to_set_item`**
   - Converts each element into a lowercase hashable string to build sets `A` and `B`, returns `1.0` if both are empty (preventing `0 / 0`), and otherwise computes Jaccard similarity:
     $$J(A, B) = \frac{|A \cap B|}{|A \cup B|}$$
   - **Why sets?** Extracted lists like `skills`, `certifications`, and `authors` may appear in any order; set-based Jaccard is order-invariant and penalizes both missing items and extra hallucinated items.
   - **Why `_to_set_item`?** Several schema fields are **lists of dicts** (`items`, `education`, `work_experience`, `projects`, `sections`). Raw Python `dict` objects are unhashable and would crash `set(...)` with `TypeError: unhashable type: 'dict'`. Serializing dicts with `json.dumps(item, sort_keys=True, default=str).strip().lower()` makes them canonical (key-order independent) and hashable.

7. **Nested Dicts**
   - Handles nested Pydantic objects like `seller: SellerDetails` and `buyer: BuyerDetails`.
   - Recursively calls `score_field(pred.get(k), truth.get(k))` across the union of keys (`pred.keys() | truth.keys()`) and returns the average. This preserves partial credit (e.g., 3 out of 4 seller subfields right = `0.75`).

8. **Fallback**
   - Any remaining type mismatch (e.g., model returned `"100"` as a string when ground truth is `100.0` as a number) returns `0.0`. This directly measures formatting improvements between `v1` and `v2`.

---

## 3. Stage 2 — `evaluate_dataset(pairs) -> dict`

`evaluate_dataset` aggregates single-field scores across an entire test set of `(pred_dict, truth_dict)` pairs.

### Input Shape

```python
pairs = [
    (pred_doc_1, truth_doc_1),
    (pred_doc_2, truth_doc_2),
]
```

### Step-by-Step Logic

1. **Iterate over documents and ground-truth fields**:
   - Outer loop unpacks `(pred, truth)` for each document.
   - Inner loop iterates `for k, truth_val in truth.items():`.
   - Uses `pred.get(k)` so if a prediction dictionary is missing key `k`, it safely passes `None` into `score_field` instead of raising `KeyError`.
2. **Skip `"doc_type"`**:
   - `doc_type` (`"invoice"`, `"resume"`, `"report"`) is a fixed input discriminator passed to `extract_document`, not a field the model had to extract. Excluding it prevents artificially inflating accuracy.
3. **Dual accumulation**:
   - `scores_by_field[k].append(score)` groups scores by field name so you can diagnose which specific fields struggle (e.g., `inv_date` vs `total_amount`).
   - `all_scores.append(score)` collects every individual `(document, field)` evaluation into one flat list.
4. **Percentage aggregation**:
   - **Per-field accuracy**: `round((sum(scores) / len(scores)) * 100, 2)` for each field `k`.
   - **Overall accuracy (`overall_accuracy_pct`)**: `round((sum(all_scores) / len(all_scores)) * 100, 2)` — a micro-average weighting every evaluated field instance equally across the dataset (returns `0.0` if `pairs` is empty to avoid `ZeroDivisionError`).

### Output Shape

```python
{
    "overall_accuracy_pct": 75.0,
    "field_accuracy": {
        "inv_no": 100.0,
        "total_amount": 50.0,
    },
    "num_documents": 2,
    "total_fields_evaluated": 4,
}
```

---

## 4. Stage 3 — `compare_prompts(results_a, results_b, name_a="v1", name_b="v2") -> dict`

`compare_prompts` takes two outputs from `evaluate_dataset` (typically baseline `v1` as `results_a` and refined `v2` as `results_b`) and determines whether the refined prompt actually improved extraction quality.

### Step-by-Step Logic

1. **Overall comparison & winner selection**:
   - Computes `overall_delta_pct = round(overall_b - overall_a, 2)`.
   - Assigns `winner`:
     - `name_b` (`"v2"`) if `overall_b > overall_a`
     - `name_a` (`"v1"`) if `overall_a > overall_b`
     - `"tie"` if equal
2. **Per-field delta calculation**:
   - Takes the sorted union of field names across both result dicts (`sorted(fields_a.keys() | fields_b.keys())`), defaulting any absent field to `0.0`.
   - Computes `delta = round(score_b - score_a, 2)` for each field:
     - **Positive (`> 0`)** → appended to `improved_fields`
     - **Negative (`< 0`)** → appended to `regressed_fields`
     - **Zero (`== 0`)** → appended to `unchanged_fields`

### Why Track Regressions Separately?

An overall score jump (e.g., `+10.0%`) can hide a regression on a critical field (e.g., `v2` fixed `inv_date` by `+50%` while hurting `total_amount` by `-20%`). Returning `field_deltas` alongside `improved_fields` and `regressed_fields` lets you spot and fix trade-offs immediately.

---

## 5. End-to-End Worked Example

Suppose we evaluate **2 invoices** under `v1` and `v2`:

| Field | Doc 1 `v1` | Doc 2 `v1` | **`v1` Avg** | Doc 1 `v2` | Doc 2 `v2` | **`v2` Avg** | **Delta (`v2 - v1`)** |
|---|---:|---:|---:|---:|---:|---:|---:|
| `inv_no` | `1.0` | `1.0` | `100.0%` | `1.0` | `1.0` | `100.0%` | `0.0` (unchanged) |
| `inv_date` | `0.0` | `1.0` | `50.0%` | `1.0` | `1.0` | `100.0%` | `+50.0` (improved) |
| `total_amount` | `1.0` | `1.0` | `100.0%` | `1.0` | `0.0` | `50.0%` | `-50.0` (regressed) |
| `seller` | `0.5` | `0.5` | `50.0%` | `1.0` | `1.0` | `100.0%` | `+50.0` (improved) |
| **Overall** | — | — | **`75.0%`** | — | — | **`87.5%`** | **`+12.5%` → Winner: `v2`** |

`compare_prompts(results_v1, results_v2)` returns:

```python
{
    "winner": "v2",
    "v1": 75.0,
    "v2": 87.5,
    "overall_delta_pct": 12.5,
    "field_deltas": {
        "inv_date": 50.0,
        "inv_no": 0.0,
        "seller": 50.0,
        "total_amount": -50.0,
    },
    "improved_fields": ["inv_date", "seller"],
    "regressed_fields": ["total_amount"],
    "unchanged_fields": ["inv_no"],
}
```

---

## 6. Known Trade-offs & Potential Extensions

- **Lists of dicts (`items`, `work_experience`, `sections`)**: `_to_set_item` serializes each dict to canonical JSON for Jaccard set matching. This is fast and order-independent, but strict: a 1-character typo inside an `InvoiceItem.description` causes that whole item dict to miss in `set_a & set_b`. If you want partial credit inside list elements later, replace set Jaccard for `list[dict]` with greedy or Hungarian best-pair matching using recursive `score_field`.
- **Date fuzzy credit**: Because `date` objects are normalized to ISO strings and fall through to `SequenceMatcher`, two different dates like `"2026-01-15"` and `"2026-01-16"` score `0.9` rather than `0.0`. If you want strict exact-date scoring, check ISO date equality (`==`) before the general `SequenceMatcher` branch.
- **Duplicate values in lists**: Converting lists to sets deduplicates repeated items (appropriate for `skills`/`authors`, slightly forgiving if an invoice lists two identical line items).

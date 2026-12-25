from textwrap import dedent

PROMPTS: dict[str, str] = {
    "v1": dedent("""
        Extract all visible fields from the attached {doc_type} document
        according to the provided schema. If a field is not present in the
        document, return null for it.
    """).strip(),
    "v2": dedent("""
        You are a precision structured document extraction engine. Extract data
        from the attached {doc_type} document strictly following the provided schema.

        RULES:
        1. Strict Anti-Hallucination:
           - Extract ONLY values explicitly visible in the document. Never guess, infer,
             or fabricate missing fields (such as GSTIN, due_date, email, or payment_status).
           - If a field, section, or list is absent or illegible, return null.
           - Copy printed numbers verbatim; do not recalculate or silently correct math errors
             so downstream validation can detect them.

        2. Dates:
           - Format invoice and report date fields (inv_date, due_date, creation_date) strictly
             as ISO 8601 YYYY-MM-DD. Return null if a full date cannot be determined.
           - For resume timeline strings (education and work_experience start_date/end_date),
             preserve the written granularity (e.g., 'Aug 2020', '2024', 'Present').

        3. Monetary, Numeric & Currency Values:
           - Return all monetary amounts and quantities as plain JSON numbers with no currency
             symbols ($, ₹, €, £), commas, or unit text (e.g., 1250.50, not '$1,250.50').
           - Normalize currency to its 3-letter ISO 4217 code (e.g., '₹'/'Rs.' -> 'INR', '$' -> 'USD').
           - Express tax_rate as a percentage number (e.g., 18.0 for 18%, not 0.18).

        4. Fidelity & Structure:
           - Set payment_status only if a status label or stamp is explicitly shown; otherwise null.
           - Preserve line items, experience entries, projects, and report sections/subsections
             in document order without merging separate entries.
    """).strip(),
}


def get_prompt(version: str, doc_type: str) -> str:
    if version not in PROMPTS:
        raise ValueError(f"Unknown prompt version: {version!r}. Expected one of {list(PROMPTS)}.")
    #.format(doc_type=doc_type): Replaces any {doc_type} placeholder inside that prompt string with the actual value of your doc_type variable.
    return PROMPTS[version].format(doc_type=doc_type)

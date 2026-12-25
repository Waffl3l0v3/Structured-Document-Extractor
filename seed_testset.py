"""Generate synthetic labeled test fixtures in test_set/ for offline benchmarking & edge-case testing.

Creates:
- test_set/invoice/    (6 labeled pairs: PDF, PNG, JPG, WEBP, noisy tilted PNG, math-error, missing optionals)
- test_set/resume/     (6 labeled pairs: PDF, PNG, JPG, WEBP, noisy PNG, missing optionals, 'Present' dates)
- test_set/report/     (6 labeled pairs: 2-page PDF, PNG, JPG, WEBP, partial-date null, clinical blood report)
- test_set/edge_cases/ (negative/stress fixtures: out-of-domain blood report, missing required fields,
                        empty PDF, unsupported .txt, orphaned .json, invalid .json, unknown MIME, empty dir)
"""

from __future__ import annotations

import json
import random
import textwrap
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas as pdf_canvas

from schemas import InvoiceSchema, ReportSchema, ResumeSchema

ROOT_DIR = Path(__file__).resolve().parent
TEST_SET_DIR = ROOT_DIR / "test_set"

FONT_REG_PATH = r"C:\Windows\Fonts\segoeui.ttf"
FONT_BOLD_PATH = r"C:\Windows\Fonts\segoeuib.ttf"


def _load_font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    path = FONT_BOLD_PATH if bold else FONT_REG_PATH
    try:
        return ImageFont.truetype(path, size)
    except OSError:
        return ImageFont.load_default()


# ---------------------------------------------------------------------------
# Document Rendering Helpers (ReportLab PDF + Pillow PNG/JPG/WEBP)
# ---------------------------------------------------------------------------
def render_pdf(path: Path, pages: list[list[tuple[str, str]]], stamp: str | None = None) -> None:
    """Render one or more pages of styled (role, text) lines to a real PDF."""
    path.parent.mkdir(parents=True, exist_ok=True)
    c = pdf_canvas.Canvas(str(path), pagesize=A4)
    width, height = A4

    for page_idx, lines in enumerate(pages):
        if page_idx > 0:
            c.showPage()

        # Clean top accent bar
        c.setFillColor(colors.HexColor("#1E3A8A"))
        c.rect(0, height - 22, width, 22, fill=1, stroke=0)

        y = height - 60
        for role, text in lines:
            if y < 60:
                c.showPage()
                y = height - 60

            if role == "title":
                c.setFont("Helvetica-Bold", 17)
                c.setFillColor(colors.HexColor("#0F172A"))
                for chunk in textwrap.wrap(text, width=52) or [""]:
                    c.drawString(50, y, chunk)
                    y -= 24
            elif role == "heading":
                y -= 8
                c.setFont("Helvetica-Bold", 12)
                c.setFillColor(colors.HexColor("#1E40AF"))
                c.drawString(50, y, text)
                c.setStrokeColor(colors.HexColor("#CBD5E1"))
                c.line(50, y - 4, width - 50, y - 4)
                y -= 20
            elif role == "subheading":
                c.setFont("Helvetica-Bold", 10.5)
                c.setFillColor(colors.HexColor("#334155"))
                for chunk in textwrap.wrap(text, width=82) or [""]:
                    c.drawString(58, y, chunk)
                    y -= 16
            elif role == "mono":
                c.setFont("Courier", 8.2)
                c.setFillColor(colors.HexColor("#0F172A"))
                for chunk in textwrap.wrap(text, width=96) or [""]:
                    c.drawString(52, y, chunk)
                    y -= 14
            elif role == "spacer":
                y -= 10
            else:
                c.setFont("Helvetica", 10)
                c.setFillColor(colors.HexColor("#1E293B"))
                for chunk in textwrap.wrap(text, width=88) or [""]:
                    c.drawString(54, y, chunk)
                    y -= 15

        if stamp and page_idx == 0:
            c.saveState()
            c.translate(width - 150, height - 120)
            c.rotate(18)
            c.setStrokeColor(colors.HexColor("#DC2626"))
            c.setFillColor(colors.HexColor("#DC2626"))
            c.setLineWidth(2)
            c.rect(-10, -8, 110, 32, stroke=1, fill=0)
            c.setFont("Helvetica-Bold", 16)
            c.drawString(8, 2, stamp)
            c.restoreState()

        # Footer page number
        c.setFont("Helvetica", 8)
        c.setFillColor(colors.HexColor("#64748B"))
        c.drawRightString(width - 50, 28, f"Page {page_idx + 1} of {len(pages)}")

    c.save()


def render_image(
    path: Path,
    lines: list[tuple[str, str]],
    stamp: str | None = None,
    noisy_scan: bool = False,
) -> None:
    """Render styled document lines to PNG, JPG, or WEBP (optionally simulating a noisy scan)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    w = 960
    wrapped_lines: list[tuple[str, str]] = []
    for role, text in lines:
        if role == "title":
            for chunk in textwrap.wrap(text, width=42) or [""]:
                wrapped_lines.append((role, chunk))
        elif role in {"heading", "spacer"}:
            wrapped_lines.append((role, text))
        else:
            for chunk in textwrap.wrap(text, width=88) or [""]:
                wrapped_lines.append((role, chunk))

    h = max(1120, 180 + len(wrapped_lines) * 32)
    img = Image.new("RGB", (w, h), "#FFFFFF")
    draw = ImageDraw.Draw(img)

    # Top banner
    draw.rectangle([0, 0, w, 24], fill="#1E3A8A")
    y = 52
    f_title = _load_font(26, bold=True)
    f_head = _load_font(18, bold=True)
    f_sub = _load_font(15, bold=True)
    f_body = _load_font(15, bold=False)

    for role, text in wrapped_lines:
        if role == "title":
            draw.text((48, y), text, font=f_title, fill="#0F172A")
            y += 38
        elif role == "heading":
            y += 10
            draw.text((48, y), text, font=f_head, fill="#1E40AF")
            draw.line([(48, y + 26), (w - 48, y + 26)], fill="#CBD5E1", width=2)
            y += 36
        elif role == "subheading":
            draw.text((56, y), text, font=f_sub, fill="#334155")
            y += 24
        elif role == "spacer":
            y += 14
        else:
            draw.text((56, y), text, font=f_body, fill="#1E293B")
            y += 24

    if stamp:
        sx0, sy0, sx1, sy1 = w - 250, 62, w - 52, 118
        draw.rectangle([sx0, sy0, sx1, sy1], outline="#DC2626", width=4)
        draw.text((sx0 + 18, sy0 + 12), stamp, font=_load_font(24, bold=True), fill="#DC2626")

    if noisy_scan:
        # Simulate slight paper tilt and light monochrome scanner speckles
        rng = random.Random(42)
        pixels = img.load()
        for _ in range(3500):
            px = rng.randint(0, w - 1)
            py = rng.randint(0, h - 1)
            shade = rng.randint(185, 235)
            pixels[px, py] = (shade, shade, shade)
        img = img.rotate(1.6, resample=Image.Resampling.BICUBIC, fillcolor="#F1F5F9")

    ext = path.suffix.lower()
    if ext in {".jpg", ".jpeg"}:
        img.save(path, format="JPEG", quality=92)
    elif ext == ".webp":
        img.save(path, format="WEBP", quality=90)
    else:
        img.save(path, format="PNG")


def _write_labeled_pair(
    doc_type: str,
    filename: str,
    truth_dict: dict,
    lines_or_pages: list,
    schema_cls,
    stamp: str | None = None,
    noisy_scan: bool = False,
) -> None:
    """Validate ground truth against schema_cls, then write document + matching .json."""
    validated = schema_cls.model_validate(truth_dict)
    out_dir = TEST_SET_DIR / doc_type
    doc_path = out_dir / filename
    json_path = doc_path.with_suffix(".json")

    if doc_path.suffix.lower() == ".pdf":
        pages = lines_or_pages if isinstance(lines_or_pages[0], list) else [lines_or_pages]
        render_pdf(doc_path, pages, stamp=stamp)
    else:
        render_image(doc_path, lines_or_pages, stamp=stamp, noisy_scan=noisy_scan)

    json_path.write_text(
        json.dumps(validated.model_dump(mode="json"), indent=2) + "\n",
        encoding="utf-8",
    )


# ---------------------------------------------------------------------------
# 1. Invoices (6 labeled pairs covering PDF, PNG, JPG, WEBP, noisy PNG)
# ---------------------------------------------------------------------------
def seed_invoices() -> None:
    # 01: Full Indian GST B2B PDF (Rs./₹ symbols, DD/MM/YYYY date, fractional qty, PAID stamp)
    _write_labeled_pair(
        "invoice",
        "invoice_01.pdf",
        {
            "doc_type": "invoice",
            "inv_no": "INV-2026-101",
            "inv_date": "2026-01-15",
            "due_date": "2026-02-14",
            "currency": "INR",
            "seller": {
                "name": "Apex Cloud Systems Pvt Ltd",
                "address": "42 MG Road, Bengaluru, KA 560001",
                "gstin": "29AABCA1234F1Z5",
                "email": "billing@apexcloud.in",
            },
            "buyer": {
                "name": "Horizon Retail India Ltd",
                "address": "18 BKC, Mumbai, MH 400051",
                "gstin": "27AABCH5678K1Z2",
                "email": "accounts@horizonretail.in",
            },
            "items": [
                {
                    "description": "Cloud Architecture Consulting",
                    "quantity": 12.5,
                    "unit_price": 4000.0,
                    "tax_rate": 18.0,
                    "amount": 50000.0,
                },
                {
                    "description": "Managed Cluster Hosting",
                    "quantity": 1.0,
                    "unit_price": 15000.0,
                    "tax_rate": 18.0,
                    "amount": 15000.0,
                },
            ],
            "subtotal": 65000.0,
            "discount_amount": None,
            "shipping_amount": None,
            "tax_amount": 11700.0,
            "total_amount": 76700.0,
            "payment_status": "Paid",
        },
        [
            ("title", "TAX INVOICE"),
            ("body", "Invoice No: INV-2026-101    |    Invoice Date: 15/01/2026    |    Due Date: 14/02/2026"),
            ("body", "Currency: Rs. (INR)         |    Payment Status: Paid"),
            ("heading", "Seller Details"),
            ("body", "Apex Cloud Systems Pvt Ltd"),
            ("body", "42 MG Road, Bengaluru, KA 560001"),
            ("body", "GSTIN: 29AABCA1234F1Z5   |   Email: billing@apexcloud.in"),
            ("heading", "Buyer Details"),
            ("body", "Horizon Retail India Ltd"),
            ("body", "18 BKC, Mumbai, MH 400051"),
            ("body", "GSTIN: 27AABCH5678K1Z2   |   Email: accounts@horizonretail.in"),
            ("heading", "Line Items"),
            ("mono", "1. Cloud Architecture Consulting | Qty: 12.5 hrs | Unit: Rs. 4,000.00 | GST: 18% | Amt: Rs. 50,000.00"),
            ("mono", "2. Managed Cluster Hosting       | Qty: 1        | Unit: Rs. 15,000.00| GST: 18% | Amt: Rs. 15,000.00"),
            ("heading", "Summary"),
            ("body", "Subtotal:     Rs. 65,000.00"),
            ("body", "Tax (18%):    Rs. 11,700.00"),
            ("subheading", "Total Payable: Rs. 76,700.00"),
        ],
        InvoiceSchema,
        stamp="PAID",
    )

    # 02: US SaaS PNG ($ symbols + commas, discount + shipping, no GSTINs -> null)
    _write_labeled_pair(
        "invoice",
        "invoice_02.png",
        {
            "doc_type": "invoice",
            "inv_no": "US-8842",
            "inv_date": "2026-02-03",
            "due_date": "2026-03-05",
            "currency": "USD",
            "seller": {
                "name": "Northstar Hardware & SaaS Inc.",
                "address": "500 Market St, San Francisco, CA 94105",
                "gstin": None,
                "email": "ar@northstar.io",
            },
            "buyer": {
                "name": "BluePeak Analytics LLC",
                "address": "210 Congress Ave, Austin, TX 78701",
                "gstin": None,
                "email": "finance@bluepeak.co",
            },
            "items": [
                {
                    "description": "Edge Gateway Device",
                    "quantity": 3.0,
                    "unit_price": 400.0,
                    "tax_rate": 8.25,
                    "amount": 1200.0,
                },
                {
                    "description": "Annual Telemetry License",
                    "quantity": 1.0,
                    "unit_price": 250.5,
                    "tax_rate": 0.0,
                    "amount": 250.5,
                },
            ],
            "subtotal": 1450.5,
            "discount_amount": 100.0,
            "shipping_amount": 35.0,
            "tax_amount": 99.0,
            "total_amount": 1484.5,
            "payment_status": "Unpaid",
        },
        [
            ("title", "INVOICE #US-8842"),
            ("body", "Issue Date: Feb 3, 2026    |    Due Date: Mar 5, 2026    |    Status: Unpaid"),
            ("heading", "From (Seller)"),
            ("body", "Northstar Hardware & SaaS Inc."),
            ("body", "500 Market St, San Francisco, CA 94105 | ar@northstar.io"),
            ("heading", "Bill To (Buyer)"),
            ("body", "BluePeak Analytics LLC"),
            ("body", "210 Congress Ave, Austin, TX 78701 | finance@bluepeak.co"),
            ("heading", "Items"),
            ("body", "- Edge Gateway Device | Qty: 3 | Unit Price: $400.00 | Tax: 8.25% | Amount: $1,200.00"),
            ("body", "- Annual Telemetry License | Qty: 1 | Unit Price: $250.50 | Tax: 0% | Amount: $250.50"),
            ("heading", "Totals"),
            ("body", "Subtotal: $1,450.50"),
            ("body", "Discount: -$100.00"),
            ("body", "Shipping: $35.00"),
            ("body", "Sales Tax: $99.00"),
            ("subheading", "Total Due: $1,484.50"),
        ],
        InvoiceSchema,
    )

    # 03: Minimal B2C JPG — many optional fields absent (tests anti-hallucination!)
    _write_labeled_pair(
        "invoice",
        "invoice_03.jpg",
        {
            "doc_type": "invoice",
            "inv_no": "RCPT-449",
            "inv_date": "2026-03-10",
            "due_date": None,
            "currency": "INR",
            "seller": {
                "name": "GreenLeaf Bookshop",
                "address": "12 Church Street, Bengaluru",
                "gstin": None,
                "email": None,
            },
            "buyer": {
                "name": "Rohan Verma",
                "address": None,
                "gstin": None,
                "email": None,
            },
            "items": [
                {
                    "description": "Designing Data-Intensive Applications",
                    "quantity": 1.0,
                    "unit_price": 1850.0,
                    "tax_rate": None,
                    "amount": 1850.0,
                }
            ],
            "subtotal": 1850.0,
            "discount_amount": None,
            "shipping_amount": None,
            "tax_amount": None,
            "total_amount": 1850.0,
            "payment_status": None,
        },
        [
            ("title", "CASH MEMO / INVOICE"),
            ("body", "Invoice No: RCPT-449   |   Date: 2026-03-10"),
            ("heading", "Seller"),
            ("body", "GreenLeaf Bookshop, 12 Church Street, Bengaluru"),
            ("heading", "Customer"),
            ("body", "Rohan Verma"),
            ("heading", "Purchased Item"),
            ("body", "1x Designing Data-Intensive Applications @ Rs. 1,850.00 = Rs. 1,850.00"),
            ("heading", "Amount"),
            ("body", "Subtotal: Rs. 1,850.00"),
            ("subheading", "Grand Total: Rs. 1,850.00"),
        ],
        InvoiceSchema,
    )

    # 04: WEBP with intentional printed arithmetic error (1000 + 180 = 1180, printed 1200!)
    _write_labeled_pair(
        "invoice",
        "invoice_04.webp",
        {
            "doc_type": "invoice",
            "inv_no": "ERR-MATH-04",
            "inv_date": "2026-04-01",
            "due_date": "2026-04-15",
            "currency": "USD",
            "seller": {
                "name": "QuickFix IT Services",
                "address": "77 Pine Rd, Seattle, WA",
                "gstin": None,
                "email": "help@quickfixit.example",
            },
            "buyer": {
                "name": "Cedar Studio",
                "address": "90 Oak Ln, Portland, OR",
                "gstin": None,
                "email": None,
            },
            "items": [
                {
                    "description": "Server Migration Support",
                    "quantity": 10.0,
                    "unit_price": 100.0,
                    "tax_rate": 18.0,
                    "amount": 1000.0,
                }
            ],
            "subtotal": 1000.0,
            "discount_amount": None,
            "shipping_amount": None,
            "tax_amount": 180.0,
            "total_amount": 1200.0,  # Intentionally printed as 1200.0 (not 1180.0)
            "payment_status": "Unpaid",
        },
        [
            ("title", "SERVICE INVOICE"),
            ("body", "Invoice Number: ERR-MATH-04   |   Date: 2026-04-01   |   Due: 2026-04-15"),
            ("body", "Payment Status: Unpaid"),
            ("heading", "Seller"),
            ("body", "QuickFix IT Services, 77 Pine Rd, Seattle, WA | help@quickfixit.example"),
            ("heading", "Buyer"),
            ("body", "Cedar Studio, 90 Oak Ln, Portland, OR"),
            ("heading", "Details"),
            ("body", "Server Migration Support | Qty: 10 | Unit Price: $100.00 | Tax: 18% | Line Amount: $1,000.00"),
            ("heading", "Invoice Totals"),
            ("body", "Subtotal: $1,000.00"),
            ("body", "Tax: $180.00"),
            ("subheading", "Total Amount: $1,200.00"),
        ],
        InvoiceSchema,
    )

    # 05: European EUR PDF with Partially Paid status & fractional kg quantity
    _write_labeled_pair(
        "invoice",
        "invoice_05.pdf",
        {
            "doc_type": "invoice",
            "inv_no": "EU-2026-77",
            "inv_date": "2026-05-12",
            "due_date": "2026-06-11",
            "currency": "EUR",
            "seller": {
                "name": "Alpen Roasters GmbH",
                "address": "Bahnhofstrasse 14, Munich, Germany",
                "gstin": "DE298765432",
                "email": "invoices@alpenroasters.de",
            },
            "buyer": {
                "name": "Cafe Lumiere SAS",
                "address": "11 Rue de Rivoli, Paris, France",
                "gstin": "FR44123456789",
                "email": "orders@cafelumiere.fr",
            },
            "items": [
                {
                    "description": "Single-Origin Espresso Beans",
                    "quantity": 12.5,
                    "unit_price": 40.0,
                    "tax_rate": 7.0,
                    "amount": 500.0,
                },
                {
                    "description": "Ceramic Dripper Set",
                    "quantity": 4.0,
                    "unit_price": 60.0,
                    "tax_rate": 19.0,
                    "amount": 240.0,
                },
            ],
            "subtotal": 740.0,
            "discount_amount": 40.0,
            "shipping_amount": 25.0,
            "tax_amount": 80.6,
            "total_amount": 805.6,
            "payment_status": "Partially Paid",
        },
        [
            ("title", "COMMERCIAL INVOICE — EU-2026-77"),
            ("body", "Date: 12-May-2026   |   Due Date: 11-Jun-2026   |   Currency: EUR"),
            ("body", "Payment Status: Partially Paid"),
            ("heading", "Seller"),
            ("body", "Alpen Roasters GmbH, Bahnhofstrasse 14, Munich, Germany"),
            ("body", "VAT/Tax ID: DE298765432   |   Email: invoices@alpenroasters.de"),
            ("heading", "Buyer"),
            ("body", "Cafe Lumiere SAS, 11 Rue de Rivoli, Paris, France"),
            ("body", "VAT/Tax ID: FR44123456789 |   Email: orders@cafelumiere.fr"),
            ("heading", "Items"),
            ("mono", "1. Single-Origin Espresso Beans | Qty: 12.5 kg | EUR 40.00 | Tax: 7%  | EUR 500.00"),
            ("mono", "2. Ceramic Dripper Set          | Qty: 4       | EUR 60.00 | Tax: 19% | EUR 240.00"),
            ("heading", "Totals"),
            ("body", "Subtotal: EUR 740.00  |  Discount: EUR 40.00  |  Shipping: EUR 25.00  |  Tax: EUR 80.60"),
            ("subheading", "Final Total: EUR 805.60"),
        ],
        InvoiceSchema,
    )

    # 06: Noisy tilted uppercase .PNG scan — missing inv_date & summary-only (items=None), OVERDUE stamp
    _write_labeled_pair(
        "invoice",
        "invoice_06.PNG",
        {
            "doc_type": "invoice",
            "inv_no": "SCAN-901",
            "inv_date": None,
            "due_date": "2026-01-31",
            "currency": "USD",
            "seller": {
                "name": "Metro Logistics Co",
                "address": "88 Harbor Way, Boston, MA",
                "gstin": None,
                "email": None,
            },
            "buyer": {
                "name": "Delta Imports",
                "address": "14 Commerce Blvd, Newark, NJ",
                "gstin": None,
                "email": None,
            },
            "items": None,
            "subtotal": 3200.0,
            "discount_amount": None,
            "shipping_amount": 150.0,
            "tax_amount": 0.0,
            "total_amount": 3350.0,
            "payment_status": "Overdue",
        },
        [
            ("title", "SUMMARY INVOICE #SCAN-901"),
            ("body", "Due Date: 2026-01-31   |   Status: Overdue"),
            ("heading", "Vendor"),
            ("body", "Metro Logistics Co, 88 Harbor Way, Boston, MA"),
            ("heading", "Customer"),
            ("body", "Delta Imports, 14 Commerce Blvd, Newark, NJ"),
            ("heading", "Summary Charges (No Itemized Breakdown)"),
            ("body", "Freight Subtotal: $3,200.00"),
            ("body", "Handling / Shipping: $150.00"),
            ("body", "Tax: $0.00"),
            ("subheading", "Total Payable: $3,350.00"),
        ],
        InvoiceSchema,
        stamp="OVERDUE",
        noisy_scan=True,
    )


# ---------------------------------------------------------------------------
# 2. Resumes (6 labeled pairs)
# ---------------------------------------------------------------------------
def seed_resumes() -> None:
    # 01: Complete senior engineer PDF
    _write_labeled_pair(
        "resume",
        "resume_01.pdf",
        {
            "doc_type": "resume",
            "candidate_name": "Asha Rao",
            "email": "asha.rao@example.com",
            "phone": "+91-9876543210",
            "links": ["https://github.com/asharao", "https://linkedin.com/in/asharao"],
            "professional_summary": "Senior ML engineer with 6 years building document AI and backend APIs.",
            "skills": ["Python", "FastAPI", "PyTorch", "PostgreSQL", "Docker"],
            "education": [
                {
                    "institution": "Indian Institute of Technology Madras",
                    "degree": "B.Tech",
                    "field_of_study": "Computer Science",
                    "start_date": "2016",
                    "end_date": "2020",
                }
            ],
            "work_experience": [
                {
                    "company_name": "VectorScale AI",
                    "job_title": "Senior Machine Learning Engineer",
                    "start_date": "Jan 2023",
                    "end_date": "Present",
                    "location": "Bengaluru, India",
                    "is_current": True,
                    "description": "Architected structured document extraction pipelines processing 2M PDFs monthly.",
                },
                {
                    "company_name": "FinPulse Labs",
                    "job_title": "Backend Engineer",
                    "start_date": "Jul 2020",
                    "end_date": "Dec 2022",
                    "location": "Hyderabad, India",
                    "is_current": False,
                    "description": "Built FastAPI microservices for invoice reconciliation.",
                },
            ],
            "projects": [
                {
                    "project_name": "DocBench",
                    "description": "Open-source benchmark suite for structured OCR and LLM extraction.",
                    "technologies": ["Python", "Pydantic", "FastAPI"],
                    "project_url": "https://github.com/asharao/docbench",
                }
            ],
            "certifications": ["AWS Certified Machine Learning Specialty"],
        },
        [
            ("title", "ASHA RAO"),
            ("body", "Email: asha.rao@example.com | Phone: +91-9876543210"),
            ("body", "Links: https://github.com/asharao | https://linkedin.com/in/asharao"),
            ("heading", "Professional Summary"),
            ("body", "Senior ML engineer with 6 years building document AI and backend APIs."),
            ("heading", "Skills"),
            ("body", "Python, FastAPI, PyTorch, PostgreSQL, Docker"),
            ("heading", "Work Experience"),
            ("subheading", "Senior Machine Learning Engineer — VectorScale AI (Jan 2023 - Present | Bengaluru, India)"),
            ("body", "Architected structured document extraction pipelines processing 2M PDFs monthly."),
            ("subheading", "Backend Engineer — FinPulse Labs (Jul 2020 - Dec 2022 | Hyderabad, India)"),
            ("body", "Built FastAPI microservices for invoice reconciliation."),
            ("heading", "Education"),
            ("body", "Indian Institute of Technology Madras — B.Tech in Computer Science (2016 - 2020)"),
            ("heading", "Projects"),
            ("subheading", "DocBench — https://github.com/asharao/docbench"),
            ("body", "Open-source benchmark suite for structured OCR and LLM extraction. Tech: Python, Pydantic, FastAPI."),
            ("heading", "Certifications"),
            ("body", "- AWS Certified Machine Learning Specialty"),
        ],
        ResumeSchema,
    )

    # 02: Fresh grad PNG — missing work_experience, certifications, summary, phone
    _write_labeled_pair(
        "resume",
        "resume_02.png",
        {
            "doc_type": "resume",
            "candidate_name": "Kabir Mehta",
            "email": "kabir.mehta@uni.edu",
            "phone": None,
            "links": ["https://github.com/kabirmehta"],
            "professional_summary": None,
            "skills": ["Java", "Spring Boot", "SQL", "Git"],
            "education": [
                {
                    "institution": "NIT Surathkal",
                    "degree": "B.Tech",
                    "field_of_study": "Information Technology",
                    "start_date": "2022",
                    "end_date": "Expected 2026",
                }
            ],
            "work_experience": None,
            "projects": [
                {
                    "project_name": "Campus Transit Tracker",
                    "description": "Real-time shuttle tracking app for university students.",
                    "technologies": ["Java", "SQL"],
                    "project_url": None,
                }
            ],
            "certifications": None,
        },
        [
            ("title", "KABIR MEHTA"),
            ("body", "Email: kabir.mehta@uni.edu | GitHub: https://github.com/kabirmehta"),
            ("heading", "Education"),
            ("body", "NIT Surathkal — B.Tech, Information Technology (2022 - Expected 2026)"),
            ("heading", "Skills"),
            ("body", "Java, Spring Boot, SQL, Git"),
            ("heading", "Projects"),
            ("subheading", "Campus Transit Tracker"),
            ("body", "Real-time shuttle tracking app for university students. Technologies: Java, SQL."),
        ],
        ResumeSchema,
    )

    # 03: Remote specialist JPG — no projects or links
    _write_labeled_pair(
        "resume",
        "resume_03.jpg",
        {
            "doc_type": "resume",
            "candidate_name": "Elena Martinez",
            "email": "elena.m@cloudops.org",
            "phone": "+1-415-555-0192",
            "links": None,
            "professional_summary": "Cloud security engineer focused on Kubernetes hardening and SOC2 automation.",
            "skills": ["Kubernetes", "Terraform", "Go", "AWS", "Linux"],
            "education": [
                {
                    "institution": "University of Texas at Austin",
                    "degree": "B.S.",
                    "field_of_study": "Electrical Engineering",
                    "start_date": "2015",
                    "end_date": "2019",
                }
            ],
            "work_experience": [
                {
                    "company_name": "ShieldStack",
                    "job_title": "Staff Security Engineer",
                    "start_date": "Mar 2021",
                    "end_date": "Present",
                    "location": "Remote",
                    "is_current": True,
                    "description": "Led zero-trust cluster migration across 40 production accounts.",
                }
            ],
            "projects": None,
            "certifications": ["CKS - Certified Kubernetes Security Specialist", "CISSP"],
        },
        [
            ("title", "ELENA MARTINEZ"),
            ("body", "elena.m@cloudops.org  |  +1-415-555-0192"),
            ("heading", "Summary"),
            ("body", "Cloud security engineer focused on Kubernetes hardening and SOC2 automation."),
            ("heading", "Experience"),
            ("subheading", "Staff Security Engineer — ShieldStack (Mar 2021 - Present, Remote)"),
            ("body", "Led zero-trust cluster migration across 40 production accounts."),
            ("heading", "Education"),
            ("body", "University of Texas at Austin — B.S. Electrical Engineering (2015 - 2019)"),
            ("heading", "Skills"),
            ("body", "Kubernetes, Terraform, Go, AWS, Linux"),
            ("heading", "Certifications"),
            ("body", "CKS - Certified Kubernetes Security Specialist | CISSP"),
        ],
        ResumeSchema,
    )

    # 04: Minimalist WEBP — missing email (null)
    _write_labeled_pair(
        "resume",
        "resume_04.webp",
        {
            "doc_type": "resume",
            "candidate_name": "Liam Chen",
            "email": None,
            "phone": "+44-7700-900123",
            "links": ["https://liamchen.design"],
            "professional_summary": None,
            "skills": ["Figma", "Design Systems", "Prototyping"],
            "education": [
                {
                    "institution": "Royal College of Art",
                    "degree": "M.A.",
                    "field_of_study": "Interaction Design",
                    "start_date": "2019",
                    "end_date": "2021",
                }
            ],
            "work_experience": [
                {
                    "company_name": "Studio Forma",
                    "job_title": "Product Designer",
                    "start_date": "Jun 2021",
                    "end_date": "Dec 2025",
                    "location": "London, UK",
                    "is_current": False,
                    "description": "Designed mobile checkout flows and component tokens.",
                }
            ],
            "projects": None,
            "certifications": None,
        },
        [
            ("title", "LIAM CHEN"),
            ("body", "Phone: +44-7700-900123  |  Portfolio: https://liamchen.design"),
            ("heading", "Experience"),
            ("subheading", "Product Designer — Studio Forma (Jun 2021 - Dec 2025 | London, UK)"),
            ("body", "Designed mobile checkout flows and component tokens."),
            ("heading", "Education"),
            ("body", "Royal College of Art — M.A. Interaction Design (2019 - 2021)"),
            ("heading", "Skills"),
            ("body", "Figma, Design Systems, Prototyping"),
        ],
        ResumeSchema,
    )

    # 05: Academic researcher PDF — 2 degrees, 2 projects
    _write_labeled_pair(
        "resume",
        "resume_05.pdf",
        {
            "doc_type": "resume",
            "candidate_name": "Dr. Priya Nair",
            "email": "priya.nair@research.edu",
            "phone": None,
            "links": ["https://scholar.google.com/priyanair"],
            "professional_summary": "NLP researcher specializing in multilingual table understanding.",
            "skills": ["Python", "Transformers", "LaTeX", "PyTorch"],
            "education": [
                {
                    "institution": "IISc Bengaluru",
                    "degree": "Ph.D.",
                    "field_of_study": "Natural Language Processing",
                    "start_date": "Aug 2020",
                    "end_date": "May 2025",
                },
                {
                    "institution": "COEP Pune",
                    "degree": "B.Tech",
                    "field_of_study": "Computer Engineering",
                    "start_date": "2016",
                    "end_date": "2020",
                },
            ],
            "work_experience": None,
            "projects": [
                {
                    "project_name": "IndicTableQA",
                    "description": "Dataset of 50k financial tables across 8 Indian languages.",
                    "technologies": ["Python", "PyTorch"],
                    "project_url": "https://github.com/priyanair/indictableqa",
                }
            ],
            "certifications": None,
        },
        [
            ("title", "DR. PRIYA NAIR"),
            ("body", "priya.nair@research.edu | https://scholar.google.com/priyanair"),
            ("heading", "Research Summary"),
            ("body", "NLP researcher specializing in multilingual table understanding."),
            ("heading", "Education"),
            ("body", "IISc Bengaluru — Ph.D., Natural Language Processing (Aug 2020 - May 2025)"),
            ("body", "COEP Pune — B.Tech, Computer Engineering (2016 - 2020)"),
            ("heading", "Skills"),
            ("body", "Python, Transformers, LaTeX, PyTorch"),
            ("heading", "Selected Project"),
            ("subheading", "IndicTableQA (https://github.com/priyanair/indictableqa)"),
            ("body", "Dataset of 50k financial tables across 8 Indian languages. Built with Python, PyTorch."),
        ],
        ResumeSchema,
    )

    # 06: Noisy tilted uppercase .PNG resume scan
    _write_labeled_pair(
        "resume",
        "resume_06.PNG",
        {
            "doc_type": "resume",
            "candidate_name": "Arjun Deshmukh",
            "email": "arjun.d@dataworks.in",
            "phone": "+91-9123456789",
            "links": None,
            "professional_summary": "Data analyst skilled in SQL dashboards and ETL pipelines.",
            "skills": ["SQL", "Python", "Power BI", "Excel"],
            "education": [
                {
                    "institution": "University of Mumbai",
                    "degree": "B.Sc.",
                    "field_of_study": "Statistics",
                    "start_date": "2018",
                    "end_date": "2021",
                }
            ],
            "work_experience": [
                {
                    "company_name": "MetricBridge",
                    "job_title": "Data Analyst",
                    "start_date": "Feb 2022",
                    "end_date": "Present",
                    "location": "Pune, India",
                    "is_current": True,
                    "description": "Automated weekly KPI reporting for retail operations.",
                }
            ],
            "projects": None,
            "certifications": None,
        },
        [
            ("title", "ARJUN DESHMUKH"),
            ("body", "Email: arjun.d@dataworks.in   |   Phone: +91-9123456789"),
            ("heading", "Summary"),
            ("body", "Data analyst skilled in SQL dashboards and ETL pipelines."),
            ("heading", "Work Experience"),
            ("subheading", "Data Analyst — MetricBridge (Feb 2022 - Present | Pune, India)"),
            ("body", "Automated weekly KPI reporting for retail operations."),
            ("heading", "Education"),
            ("body", "University of Mumbai — B.Sc. in Statistics (2018 - 2021)"),
            ("heading", "Skills"),
            ("body", "SQL, Python, Power BI, Excel"),
        ],
        ResumeSchema,
        noisy_scan=True,
    )


# ---------------------------------------------------------------------------
# 3. Reports (6 labeled pairs, including 2-page PDF + clinical blood report)
# ---------------------------------------------------------------------------
def seed_reports() -> None:
    # 01: Full 2-page technical benchmark PDF with nested subsections
    _write_labeled_pair(
        "report",
        "report_01.pdf",
        {
            "doc_type": "report",
            "report_title": "Q1 Structured Document Extraction Benchmark",
            "authors": ["Asha Rao", "Dev Kulkarni"],
            "organization": "VectorScale AI Research",
            "creation_date": "2026-03-31",
            "executive_summary": "Refined prompt v2 improved overall extraction accuracy from 78.4% to 94.1%.",
            "introduction": "This study evaluates zero-shot vs rule-guided extraction across invoices, resumes, and reports.",
            "objectives": [
                "Measure field-level accuracy across PDF and image inputs.",
                "Quantify hallucination reduction on missing optional fields.",
            ],
            "sections": [
                {
                    "heading": "Methodology",
                    "content": "We evaluated 18 labeled documents at temperature 0.0 with up to 2 self-correction retries.",
                    "subsections": [
                        {
                            "heading": "Scoring Metrics",
                            "content": "Numbers use 0.01 tolerance; strings use SequenceMatcher; lists use Jaccard similarity.",
                        }
                    ],
                },
                {
                    "heading": "Results",
                    "content": "Prompt v2 eliminated currency-symbol parsing failures and reduced null hallucinations by 82%.",
                    "subsections": None,
                },
            ],
            "findings": [
                "ISO date formatting rules increased date accuracy by 35%.",
                "Anti-hallucination rules prevented fabricated GSTIN values.",
            ],
            "recommendations": [
                "Adopt prompt v2 as the default production template.",
                "Add automated math cross-checks for invoice totals.",
            ],
            "conclusion": "Explicit schema descriptors combined with rule-based prompts deliver reliable production accuracy.",
            "references": ["Pydantic v2 Documentation (2026)", "Google GenAI Structured Outputs Guide"],
        },
        [
            [
                ("title", "Q1 Structured Document Extraction Benchmark"),
                ("body", "Authors: Asha Rao, Dev Kulkarni  |  Organization: VectorScale AI Research"),
                ("body", "Date: 31/03/2026"),
                ("heading", "Executive Summary"),
                ("body", "Refined prompt v2 improved overall extraction accuracy from 78.4% to 94.1%."),
                ("heading", "Introduction"),
                ("body", "This study evaluates zero-shot vs rule-guided extraction across invoices, resumes, and reports."),
                ("heading", "Objectives"),
                ("body", "1. Measure field-level accuracy across PDF and image inputs."),
                ("body", "2. Quantify hallucination reduction on missing optional fields."),
                ("heading", "1. Methodology"),
                ("body", "We evaluated 18 labeled documents at temperature 0.0 with up to 2 self-correction retries."),
                ("subheading", "1.1 Scoring Metrics"),
                ("body", "Numbers use 0.01 tolerance; strings use SequenceMatcher; lists use Jaccard similarity."),
            ],
            [
                ("heading", "2. Results"),
                ("body", "Prompt v2 eliminated currency-symbol parsing failures and reduced null hallucinations by 82%."),
                ("heading", "Key Findings"),
                ("body", "- ISO date formatting rules increased date accuracy by 35%."),
                ("body", "- Anti-hallucination rules prevented fabricated GSTIN values."),
                ("heading", "Recommendations"),
                ("body", "- Adopt prompt v2 as the default production template."),
                ("body", "- Add automated math cross-checks for invoice totals."),
                ("heading", "Conclusion"),
                ("body", "Explicit schema descriptors combined with rule-based prompts deliver reliable production accuracy."),
                ("heading", "References"),
                ("body", "[1] Pydantic v2 Documentation (2026)"),
                ("body", "[2] Google GenAI Structured Outputs Guide"),
            ],
        ],
        ReportSchema,
    )

    # 02: Minimal executive brief PNG — several optional sections missing
    _write_labeled_pair(
        "report",
        "report_02.png",
        {
            "doc_type": "report",
            "report_title": "Q2 Cloud Cost Snapshot",
            "authors": None,
            "organization": "FinOps Team",
            "creation_date": "2026-06-15",
            "executive_summary": "Monthly cloud spend fell 14% after rightsizing idle GPU nodes.",
            "introduction": None,
            "objectives": None,
            "sections": [
                {
                    "heading": "Compute Spend",
                    "content": "GPU cluster costs dropped from $42,000 to $34,500 per month.",
                    "subsections": None,
                }
            ],
            "findings": ["Idle dev clusters accounted for 22% of wasted spend."],
            "recommendations": ["Enable auto-shutdown policies at 8 PM local time."],
            "conclusion": None,
            "references": None,
        },
        [
            ("title", "Q2 Cloud Cost Snapshot"),
            ("body", "Organization: FinOps Team  |  Date: June 15, 2026"),
            ("heading", "Executive Summary"),
            ("body", "Monthly cloud spend fell 14% after rightsizing idle GPU nodes."),
            ("heading", "Compute Spend"),
            ("body", "GPU cluster costs dropped from $42,000 to $34,500 per month."),
            ("heading", "Findings"),
            ("body", "- Idle dev clusters accounted for 22% of wasted spend."),
            ("heading", "Recommendations"),
            ("body", "- Enable auto-shutdown policies at 8 PM local time."),
        ],
        ReportSchema,
    )

    # 03: Incident postmortem JPG
    _write_labeled_pair(
        "report",
        "report_03.jpg",
        {
            "doc_type": "report",
            "report_title": "API Gateway Latency Postmortem",
            "authors": ["Elena Martinez"],
            "organization": "Platform Reliability",
            "creation_date": "2026-03-14",
            "executive_summary": None,
            "introduction": "On March 13, 2026, p99 API latency spiked to 4.2s for 18 minutes.",
            "objectives": None,
            "sections": [
                {
                    "heading": "Root Cause",
                    "content": "An unindexed lookup query saturated database connections during peak traffic.",
                    "subsections": None,
                }
            ],
            "findings": ["Connection pool reached 100% utilization within 90 seconds."],
            "recommendations": [
                "Add composite index on tenant_id and created_at.",
                "Enforce query timeout of 2 seconds in staging CI.",
            ],
            "conclusion": "Service fully recovered after rolling back the migration.",
            "references": None,
        },
        [
            ("title", "API Gateway Latency Postmortem"),
            ("body", "Author: Elena Martinez | Team: Platform Reliability | Date: 14-Mar-2026"),
            ("heading", "Introduction"),
            ("body", "On March 13, 2026, p99 API latency spiked to 4.2s for 18 minutes."),
            ("heading", "Root Cause"),
            ("body", "An unindexed lookup query saturated database connections during peak traffic."),
            ("heading", "Findings"),
            ("body", "- Connection pool reached 100% utilization within 90 seconds."),
            ("heading", "Recommendations"),
            ("body", "- Add composite index on tenant_id and created_at."),
            ("body", "- Enforce query timeout of 2 seconds in staging CI."),
            ("heading", "Conclusion"),
            ("body", "Service fully recovered after rolling back the migration."),
        ],
        ReportSchema,
    )

    # 04: Partial date ("Spring 2026") WEBP -> creation_date MUST be null!
    _write_labeled_pair(
        "report",
        "report_04.webp",
        {
            "doc_type": "report",
            "report_title": "Urban Air Quality Field Study",
            "authors": ["Dr. Maya Lin", "Suresh Patel", "Hannah Berg"],
            "organization": "Civic Environmental Institute",
            "creation_date": None,  # Only 'Spring 2026' written -> full YYYY-MM-DD cannot be determined
            "executive_summary": "Low-cost PM2.5 sensors tracked rush-hour pollution spikes across 12 intersections.",
            "introduction": None,
            "objectives": ["Validate sensor calibration against reference stations."],
            "sections": None,
            "findings": ["PM2.5 levels peaked 40% higher near arterial bus corridors."],
            "recommendations": ["Expand electric bus deployment on Corridor B."],
            "conclusion": "Distributed sensor grids provide actionable neighborhood-level telemetry.",
            "references": ["WHO Global Air Quality Guidelines (2021)"],
        },
        [
            ("title", "Urban Air Quality Field Study"),
            ("body", "Authors: Dr. Maya Lin, Suresh Patel, Hannah Berg"),
            ("body", "Organization: Civic Environmental Institute  |  Published: Spring 2026"),
            ("heading", "Executive Summary"),
            ("body", "Low-cost PM2.5 sensors tracked rush-hour pollution spikes across 12 intersections."),
            ("heading", "Objectives"),
            ("body", "- Validate sensor calibration against reference stations."),
            ("heading", "Findings"),
            ("body", "- PM2.5 levels peaked 40% higher near arterial bus corridors."),
            ("heading", "Recommendations"),
            ("body", "- Expand electric bus deployment on Corridor B."),
            ("heading", "Conclusion"),
            ("body", "Distributed sensor grids provide actionable neighborhood-level telemetry."),
            ("heading", "References"),
            ("body", "- WHO Global Air Quality Guidelines (2021)"),
        ],
        ReportSchema,
    )

    # 05: Audit PDF with nested subsections
    _write_labeled_pair(
        "report",
        "report_05.pdf",
        {
            "doc_type": "report",
            "report_title": "Annual Data Privacy Readiness Audit",
            "authors": ["Meera Krishnan"],
            "organization": "Trust & Compliance Office",
            "creation_date": "2026-04-20",
            "executive_summary": "All core storage buckets passed encryption and retention checks.",
            "introduction": "Annual audit reviewing PII handling across ingestion and archival pipelines.",
            "objectives": ["Verify encryption at rest.", "Audit 90-day log retention compliance."],
            "sections": [
                {
                    "heading": "Storage Controls",
                    "content": "AES-256 encryption is active across all primary databases.",
                    "subsections": [
                        {
                            "heading": "Key Rotation",
                            "content": "KMS keys rotate automatically every 90 days.",
                        }
                    ],
                }
            ],
            "findings": ["One legacy staging bucket lacked lifecycle expiry rules."],
            "recommendations": ["Apply 30-day lifecycle deletion policy to staging buckets."],
            "conclusion": "Organization meets readiness criteria pending one minor staging fix.",
            "references": None,
        },
        [
            ("title", "Annual Data Privacy Readiness Audit"),
            ("body", "Author: Meera Krishnan  |  Trust & Compliance Office  |  Date: 2026-04-20"),
            ("heading", "Executive Summary"),
            ("body", "All core storage buckets passed encryption and retention checks."),
            ("heading", "Introduction"),
            ("body", "Annual audit reviewing PII handling across ingestion and archival pipelines."),
            ("heading", "Objectives"),
            ("body", "1. Verify encryption at rest."),
            ("body", "2. Audit 90-day log retention compliance."),
            ("heading", "Storage Controls"),
            ("body", "AES-256 encryption is active across all primary databases."),
            ("subheading", "Key Rotation"),
            ("body", "KMS keys rotate automatically every 90 days."),
            ("heading", "Findings"),
            ("body", "- One legacy staging bucket lacked lifecycle expiry rules."),
            ("heading", "Recommendations"),
            ("body", "- Apply 30-day lifecycle deletion policy to staging buckets."),
            ("heading", "Conclusion"),
            ("body", "Organization meets readiness criteria pending one minor staging fix."),
        ],
        ReportSchema,
    )

    # 06: Clinical Blood Report (CBC & Lipid Panel) as noisy uppercase .PNG — cross-domain report test!
    _write_labeled_pair(
        "report",
        "report_06.PNG",
        {
            "doc_type": "report",
            "report_title": "Comprehensive Blood Diagnostic Report (CBC & Lipid Panel)",
            "authors": ["Dr. Vikram Joshi, MD (Pathology)"],
            "organization": "CityCare Diagnostics Lab",
            "creation_date": "2026-05-08",
            "executive_summary": "Hemoglobin and WBC are normal; LDL cholesterol is mildly elevated.",
            "introduction": "Routine fasting venous blood analysis for patient ID PT-44821.",
            "objectives": None,
            "sections": [
                {
                    "heading": "Complete Blood Count (CBC)",
                    "content": "Hemoglobin: 14.2 g/dL (Normal 13.5-17.5); WBC: 6,800 /uL; Platelets: 245,000 /uL.",
                    "subsections": None,
                },
                {
                    "heading": "Lipid Profile",
                    "content": "Total Cholesterol: 218 mg/dL; LDL: 142 mg/dL (Borderline High); HDL: 52 mg/dL; Triglycerides: 120 mg/dL.",
                    "subsections": None,
                },
            ],
            "findings": [
                "CBC parameters are within normal reference intervals.",
                "LDL cholesterol (142 mg/dL) is above the optimal threshold of 100 mg/dL.",
            ],
            "recommendations": [
                "Increase dietary fiber and regular aerobic exercise.",
                "Repeat fasting lipid panel in 6 months.",
            ],
            "conclusion": "Overall hematologic health is normal with mild dyslipidemia requiring lifestyle follow-up.",
            "references": None,
        },
        [
            ("title", "Comprehensive Blood Diagnostic Report (CBC & Lipid Panel)"),
            ("body", "Lab: CityCare Diagnostics Lab  |  Reported Date: 08/05/2026"),
            ("body", "Authorized By: Dr. Vikram Joshi, MD (Pathology)"),
            ("heading", "Executive Summary"),
            ("body", "Hemoglobin and WBC are normal; LDL cholesterol is mildly elevated."),
            ("heading", "Introduction"),
            ("body", "Routine fasting venous blood analysis for patient ID PT-44821."),
            ("heading", "Complete Blood Count (CBC)"),
            ("body", "Hemoglobin: 14.2 g/dL (Normal 13.5-17.5); WBC: 6,800 /uL; Platelets: 245,000 /uL."),
            ("heading", "Lipid Profile"),
            ("body", "Total Cholesterol: 218 mg/dL; LDL: 142 mg/dL (Borderline High); HDL: 52 mg/dL; Triglycerides: 120 mg/dL."),
            ("heading", "Key Findings"),
            ("body", "- CBC parameters are within normal reference intervals."),
            ("body", "- LDL cholesterol (142 mg/dL) is above the optimal threshold of 100 mg/dL."),
            ("heading", "Recommendations"),
            ("body", "- Increase dietary fiber and regular aerobic exercise."),
            ("body", "- Repeat fasting lipid panel in 6 months."),
            ("heading", "Conclusion"),
            ("body", "Overall hematologic health is normal with mild dyslipidemia requiring lifestyle follow-up."),
        ],
        ReportSchema,
        noisy_scan=True,
    )


# ---------------------------------------------------------------------------
# 4. Negative & Edge-Case Fixtures (test_set/edge_cases/)
# ---------------------------------------------------------------------------
def seed_edge_cases() -> None:
    edge_dir = TEST_SET_DIR / "edge_cases"
    edge_dir.mkdir(parents=True, exist_ok=True)

    # 1. Standalone Blood Report (out-of-domain doc when uploaded as doc_type="invoice")
    render_pdf(
        edge_dir / "blood_report_cbc.pdf",
        [
            [
                ("title", "CLINICAL PATHOLOGY — BLOOD TEST REPORT"),
                ("body", "Lab: MedCore Diagnostics  |  Sample Date: 2026-06-02  |  Patient: Neha Sharma (34F)"),
                ("heading", "Hematology (CBC)"),
                ("mono", "Hemoglobin (Hb)      : 12.8 g/dL   [Ref: 12.0 - 15.5]"),
                ("mono", "RBC Count            : 4.5 M/uL    [Ref: 4.1 - 5.1]"),
                ("mono", "WBC Count            : 7,200 /uL   [Ref: 4,000 - 11,000]"),
                ("mono", "Platelet Count       : 260,000 /uL [Ref: 150,000 - 450,000]"),
                ("heading", "Metabolic & Glycemic Panel"),
                ("mono", "Fasting Blood Glucose: 94 mg/dL    [Ref: 70 - 99]"),
                ("mono", "HbA1c                : 5.4 %       [Ref: < 5.7%]"),
                ("mono", "Serum Creatinine     : 0.8 mg/dL   [Ref: 0.6 - 1.1]"),
                ("heading", "Clinical Remarks"),
                ("body", "All values within normal physiological limits. Correlate clinically."),
            ]
        ],
    )

    # 2. Invoice missing REQUIRED fields (no inv_no, currency, buyer, subtotal, total_amount)
    render_pdf(
        edge_dir / "invoice_missing_required.pdf",
        [
            [
                ("title", "INCOMPLETE INVOICE DRAFT"),
                ("body", "Date: 2026-06-10"),
                ("heading", "Seller"),
                ("body", "DraftWorks Studio"),
                ("heading", "Notes"),
                ("body", "Pricing, buyer details, invoice number, and totals are pending approval."),
            ]
        ],
    )

    # 3. Resume missing REQUIRED candidate_name (redacted/blind resume)
    render_image(
        edge_dir / "resume_missing_required.png",
        [
            ("title", "[REDACTED CANDIDATE HEADER]"),
            ("heading", "Skills"),
            ("body", "Python, Docker, Kubernetes"),
            ("heading", "Experience"),
            ("body", "Software Engineer (2022 - Present) — Built internal developer tooling."),
        ],
    )

    # 4. Empty 0-byte PDF (triggers HTTP 400 'Uploaded file is empty.')
    (edge_dir / "corrupted_empty.pdf").write_bytes(b"")

    # 5. Unsupported plain-text file (triggers HTTP 400 unsupported content_type)
    (edge_dir / "unsupported_notes.txt").write_text(
        "This is a plain text note, not a PDF or image.\n",
        encoding="utf-8",
    )

    # 6. Orphaned JSON directory (label exists, matching document does NOT exist -> FileNotFoundError)
    orphan_dir = edge_dir / "orphaned_no_doc"
    orphan_dir.mkdir(parents=True, exist_ok=True)
    (orphan_dir / "orphan_01.json").write_text(
        json.dumps({"doc_type": "invoice", "inv_no": "MISSING-DOC"}, indent=2) + "\n",
        encoding="utf-8",
    )

    # 7. Empty category directory (0 JSON files -> _load_test_items returns [])
    (edge_dir / "empty_category").mkdir(parents=True, exist_ok=True)

    # 8. Corrupted JSON ground truth (triggers json.JSONDecodeError -> HTTP 400)
    bad_json_dir = edge_dir / "invalid_json_dir"
    bad_json_dir.mkdir(parents=True, exist_ok=True)
    render_pdf(bad_json_dir / "bad_01.pdf", [[("title", "Valid PDF With Broken Label JSON")]])
    (bad_json_dir / "bad_01.json").write_text("{broken json: [1, 2,", encoding="utf-8")

    # 9. Unsupported extension matching stem (tests mimetypes.guess_type fallback rejection -> FileNotFoundError)
    weird_dir = edge_dir / "unknown_mime_dir"
    weird_dir.mkdir(parents=True, exist_ok=True)
    (weird_dir / "weird_01.xyz").write_bytes(b"unknown binary format")
    (weird_dir / "weird_01.json").write_text(
        json.dumps({"doc_type": "report", "report_title": "Unknown Format"}, indent=2) + "\n",
        encoding="utf-8",
    )


def main() -> None:
    seed_invoices()
    seed_resumes()
    seed_reports()
    seed_edge_cases()

    for category in ("invoice", "resume", "report"):
        count = len(list((TEST_SET_DIR / category).glob("*.json")))
        print(f"Seeded {count} labeled pairs in test_set/{category}/")
    edge_files = sorted(p.relative_to(TEST_SET_DIR) for p in (TEST_SET_DIR / "edge_cases").rglob("*") if p.is_file())
    print(f"Seeded {len(edge_files)} negative/edge-case files in test_set/edge_cases/")


if __name__ == "__main__":
    main()

from datetime import date
from typing import Literal

from pydantic import BaseModel, Field

# Optional lists use `list[T] | None = None` so missing sections stay distinct from empty lists.
# Alternatively, `list[T] = Field(default_factory=list)` can be used to always default to `[]`.

DocType = Literal["invoice", "resume", "report"]


# ------------ HELPERS ---------------
class SellerDetails(BaseModel):
    name: str
    address: str | None = None
    gstin: str | None = Field(default=None, description="GSTIN or tax ID, if present.")
    email: str | None = None


class BuyerDetails(BaseModel):
    name: str
    address: str | None = None
    gstin: str | None = Field(default=None, description="GSTIN or tax ID, if present.")
    email: str | None = None


class InvoiceItem(BaseModel):
    description: str
    quantity: float = Field(description="Quantity billed; may be fractional (e.g., hours or weight).")
    unit_price: float = Field(description="Price per unit before tax.")
    tax_rate: float | None = Field(default=None, description="Tax rate as a percentage (e.g., 18.0 for 18%).")
    amount: float = Field(description="Line total for this item.")


class Education(BaseModel):
    institution: str
    degree: str | None = None
    field_of_study: str | None = None
    start_date: str | None = Field(default=None, description="Start date as written (e.g., '2020', 'Aug 2020').")
    end_date: str | None = Field(default=None, description="End date, expected graduation, or 'Present'.")


class WorkExperience(BaseModel):
    company_name: str
    job_title: str
    start_date: str | None = Field(default=None, description="Start date as written (e.g., 'Jan 2022').")
    end_date: str | None = Field(default=None, description="End date as written, or 'Present' if current.")
    location: str | None = None
    is_current: bool | None = Field(default=None, description="True if the candidate currently holds this role.")
    description: str | None = None


class Project(BaseModel):
    project_name: str
    description: str | None = None
    technologies: list[str] | None = None
    project_url: str | None = None


class ReportSubsection(BaseModel):
    heading: str
    content: str


class ReportSection(BaseModel):
    heading: str
    content: str
    subsections: list[ReportSubsection] | None = None


# ------------ DOCUMENT SCHEMAS ---------------
class InvoiceSchema(BaseModel):
    doc_type: Literal["invoice"]
    inv_no: str
    inv_date: date | None = Field(default=None, description="Invoice issue date (YYYY-MM-DD).")
    due_date: date | None = Field(default=None, description="Payment due date (YYYY-MM-DD).")
    currency: str = Field(description="3-letter ISO 4217 currency code (e.g., 'INR', 'USD').")
    seller: SellerDetails
    buyer: BuyerDetails
    items: list[InvoiceItem] | None = None
    subtotal: float = Field(description="Total before tax, discounts, and shipping.")
    discount_amount: float | None = None
    shipping_amount: float | None = None
    tax_amount: float | None = None
    total_amount: float = Field(description="Final payable invoice total.")
    payment_status: Literal["Paid", "Unpaid", "Partially Paid", "Overdue", "Cancelled"] | None = Field(
        default=None,
        description="Status only if explicitly stated on the invoice; otherwise null.",
    )


class ResumeSchema(BaseModel):
    doc_type: Literal["resume"]
    candidate_name: str
    email: str | None = None
    phone: str | None = None
    links: list[str] | None = Field(default=None, description="Profile or portfolio URLs (e.g., LinkedIn, GitHub).")
    professional_summary: str | None = None
    skills: list[str] | None = None
    education: list[Education] | None = None
    work_experience: list[WorkExperience] | None = None
    projects: list[Project] | None = None
    certifications: list[str] | None = None


class ReportSchema(BaseModel):
    doc_type: Literal["report"]
    report_title: str
    authors: list[str] | None = None
    organization: str | None = None
    creation_date: date | None = Field(default=None, description="Creation or publication date (YYYY-MM-DD).")
    executive_summary: str | None = None
    introduction: str | None = None
    objectives: list[str] | None = None
    sections: list[ReportSection] | None = None
    findings: list[str] | None = None
    recommendations: list[str] | None = None
    conclusion: str | None = None
    references: list[str] | None = None


SCHEMA_MAP: dict[str, type[BaseModel]] = {
    "invoice": InvoiceSchema,
    "resume": ResumeSchema,
    "report": ReportSchema,
}


def get_schema(doc_type: str) -> type[BaseModel]:
    if doc_type not in SCHEMA_MAP:
        raise ValueError(f"Unknown doc_type: {doc_type!r}. Expected one of {list(SCHEMA_MAP)}.")
    return SCHEMA_MAP[doc_type]

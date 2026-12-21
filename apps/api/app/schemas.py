from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .money import money


class EvidenceRef(BaseModel):
    source_file_id: str
    page: int
    section: str
    raw_text_hash: str
    bbox: list[float] | None = None


class ParsedField(BaseModel):
    value: Any
    raw_text: str | None = None
    confidence: float = Field(default=1.0, ge=0, le=1)
    review_state: Literal["auto", "needs_review", "confirmed", "edited"] = "auto"
    evidence: list[EvidenceRef] = Field(default_factory=list)


class ReviewSummary(BaseModel):
    model_config = ConfigDict(extra="allow")

    customer_name: str = "待确认客户"
    report_date: str | None = None
    policy_count: int | None = Field(default=None, ge=0, strict=True)
    applicant_only: int | None = Field(default=None, ge=0, strict=True)
    insured_only: int | None = Field(default=None, ge=0, strict=True)
    applicant_and_insured: int | None = Field(default=None, ge=0, strict=True)
    total_paid: float | None = None
    cash_value: float | None = None
    account_value: float | None = None
    dividends: float | None = None
    next_year_premium: float | None = None
    reported_next_year_premium: float | None = None
    calculated_next_year_premium: float | None = None
    premium_reconciliation: dict[str, Any] = Field(default_factory=dict)
    future_ten_year_premium: float | None = None
    future_total_premium: float | None = None
    annual_premiums: list[dict[str, Any]] = Field(default_factory=list)
    coverage: dict[str, Any] = Field(default_factory=dict)
    household_members: list[str] = Field(default_factory=list, max_length=20)
    family_roster_confirmed: bool = False

    @field_validator("household_members")
    @classmethod
    def validate_household(cls, members):
        clean = list(dict.fromkeys(member.strip() for member in members if member.strip()))
        if any(len(member) > 40 for member in clean):
            raise ValueError("家庭成员称谓不超过 40 字")
        return clean

    @field_validator(
        "total_paid",
        "cash_value",
        "account_value",
        "dividends",
        "next_year_premium",
        "reported_next_year_premium",
        "calculated_next_year_premium",
        "future_ten_year_premium",
        "future_total_premium",
        mode="before",
    )
    @classmethod
    def validate_money(cls, value):
        return money(value)


class PolicyRecord(BaseModel):
    model_config = ConfigDict(extra="allow")

    policy_number: str
    insurer: str | None = None
    product_name: str | None = None
    main_or_rider: str | None = None
    category: str | None = None
    applicant: str | None = None
    insured: str | None = None
    effective_date: str | None = None
    expiry_date: str | None = None
    payment_frequency: str | None = None
    payment_period: str | None = None
    coverage_details: str | None = Field(default=None, max_length=4000)
    total_paid: float | None = None
    cash_value: float | None = None
    account_value: float | None = None
    beneficiary_type: Literal["法定", "指定"] | None = None
    riders: list[dict[str, Any]] = Field(default_factory=list)
    source_pages: list[int] = Field(default_factory=list)
    confidence: float = 0.9
    review_state: Literal["auto", "needs_review", "confirmed", "edited"] = "auto"

    @field_validator("total_paid", "cash_value", "account_value", mode="before")
    @classmethod
    def validate_money(cls, value):
        return money(value)


class ReviewJobCreated(BaseModel):
    id: str
    status: str
    files: list[dict[str, Any]]


class UnlockRequest(BaseModel):
    passwords: dict[str, str]


class ReviewJobResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    status: str
    progress: int
    message: str
    files_json: list[dict[str, Any]]
    review_id: str | None = None
    error: str | None = None
    created_at: datetime
    expires_at: datetime


class CustomerCreate(BaseModel):
    name: str
    masked_phone: str | None = None
    birth_date: date | None = None


class CustomerResponse(CustomerCreate):
    model_config = ConfigDict(from_attributes=True)

    id: str
    source_system: str
    external_customer_id: str | None = None
    created_at: datetime


class ReviewResponse(BaseModel):
    id: str
    customer_id: str
    customer_name: str
    status: str
    summary: dict[str, Any]
    policies: list[dict[str, Any]]
    schedules: list[dict[str, Any]]
    issues: list[dict[str, Any]]
    view: dict[str, Any]
    source_count: int
    parser_version: str
    schema_version: int = 1
    revision: int = 1
    snapshot_id: str | None
    external_review_id: str | None
    created_at: datetime
    updated_at: datetime


class PremiumLineItem(BaseModel):
    model_config = ConfigDict(extra="allow")

    policy_number: str = Field(default="", max_length=64)
    amount: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    insurer: str | None = Field(default=None, max_length=200)
    product_name: str | None = Field(default=None, max_length=500)
    source_page: int | None = Field(default=None, ge=1)
    source: Literal["parser", "manual"] = "parser"


class ReviewSchedule(BaseModel):
    model_config = ConfigDict(extra="allow")

    month: str = Field(min_length=1, max_length=32)
    amount: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    policy_numbers: list[str] = Field(default_factory=list)
    line_items: list[PremiumLineItem] = Field(default_factory=list)
    line_items_complete: bool = False
    calculated_amount: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    difference: float | None = Field(default=None, allow_inf_nan=False)
    source_pages: list[int] = Field(default_factory=list)
    review_state: Literal["auto", "edited"] = "auto"


class PremiumReconciliationDecision(BaseModel):
    selected_basis: Literal["reported", "schedule", "no_upcoming"]
    confirmation_note: str = Field(min_length=1, max_length=1000)

    @model_validator(mode="after")
    def require_meaningful_note(self):
        self.confirmation_note = self.confirmation_note.strip()
        if not self.confirmation_note:
            raise ValueError("缴费差异核对说明不能为空")
        return self


class ReviewIssue(BaseModel):
    model_config = ConfigDict(extra="allow")

    code: str = Field(min_length=1, max_length=80)
    severity: Literal["info", "attention", "important"]
    message: str = Field(min_length=1, max_length=2000)
    resolved: bool = False
    resolved_by: str | None = Field(default=None, max_length=120)


class ReviewPatch(BaseModel):
    schema_version: int = Field(default=1, ge=1)
    revision: int | None = Field(default=None, ge=1)
    customer_name: str | None = None
    summary: ReviewSummary | None = None
    policies: list[PolicyRecord] | None = None
    schedules: list[ReviewSchedule] | None = None
    issues: list[ReviewIssue] | None = None
    premium_reconciliation: PremiumReconciliationDecision | None = None


class AIMessageCreate(BaseModel):
    question: str = Field(min_length=1, max_length=2000)


class AIClaim(BaseModel):
    title: str = Field(min_length=1, max_length=120)
    content: str = Field(min_length=1, max_length=1200)
    severity: Literal["info", "attention", "important"]
    field_refs: list[str] = Field(default_factory=list)
    page_refs: list[int] = Field(default_factory=list)
    uncertainty: str | None = Field(default=None, max_length=500)

    @model_validator(mode="after")
    def require_evidence(self):
        if not self.field_refs and not self.page_refs:
            raise ValueError("每项 AI 结论必须引用结构化字段或 PDF 页码")
        return self


class AIAnswer(BaseModel):
    summary: str = Field(min_length=1, max_length=3000)
    claims: list[AIClaim] = Field(min_length=1, max_length=8)
    disclaimer: str = Field(min_length=1, max_length=1000)


class AILicenseActivate(BaseModel):
    license_key: str = Field(min_length=32, max_length=4096)
    current_password: str = Field(min_length=1, max_length=256)


class AIAnalysisResponse(BaseModel):
    id: str
    review_id: str
    snapshot_id: str | None
    model: str
    reasoning_effort: str
    approved: bool
    approved_by: str | None = None
    approved_at: datetime | None = None
    draft: AIAnswer
    created_at: datetime
    updated_at: datetime


class ExportRequest(BaseModel):
    format: Literal["pdf", "png", "summary_png", "html"]
    password: str | None = Field(default=None, min_length=8, max_length=128)


class LoginRequest(BaseModel):
    username: str = Field(min_length=3, max_length=40)
    password: str = Field(min_length=1, max_length=256)
    totp: str | None = None
    return_token: bool = False


class RegistrationRequest(BaseModel):
    invitation_code: str = Field(min_length=32, max_length=256)
    username: str = Field(
        min_length=3,
        max_length=40,
        pattern=r"^[A-Za-z0-9_.-]+$",
    )
    display_name: str = Field(min_length=1, max_length=120)
    password: str = Field(min_length=12, max_length=128)
    return_token: bool = False


class SelfSignupRequest(BaseModel):
    username: str = Field(
        min_length=3,
        max_length=40,
        pattern=r"^[A-Za-z0-9_.-]+$",
    )
    display_name: str = Field(min_length=1, max_length=120)
    password: str = Field(min_length=12, max_length=128)
    agreed_to_terms: Literal[True]
    return_token: bool = True


class AppleSignInRequest(BaseModel):
    identity_token: str = Field(min_length=32, max_length=8192)
    nonce: str | None = Field(default=None, min_length=8, max_length=256)
    display_name: str | None = Field(default=None, max_length=120)
    return_token: bool = True


class InvitationCreate(BaseModel):
    label: str | None = Field(default=None, max_length=120)
    expires_in_days: int = Field(default=7, ge=1, le=30)


class AccountUpdate(BaseModel):
    is_active: bool


class HermesConnectorAssignment(BaseModel):
    connector_key: str | None = Field(default=None, max_length=80)


class PasswordChange(BaseModel):
    current_password: str = Field(min_length=1, max_length=256)
    new_password: str = Field(min_length=12, max_length=128)


class PasswordReset(BaseModel):
    reset_code: str = Field(min_length=32, max_length=256)
    recovery_key: str = Field(min_length=32, max_length=256)
    new_password: str = Field(min_length=12, max_length=128)


class AgentProfileUpdate(BaseModel):
    display_name: str = Field(min_length=1, max_length=120)
    phone: str | None = Field(default=None, max_length=40)
    wechat: str | None = Field(default=None, max_length=80)
    qr_data_url: str | None = Field(default=None, max_length=2_000_000)


class CustomerCandidate(BaseModel):
    external_customer_id: str
    display_name: str
    phone_suffix: str | None = None
    birth_date: str | None = None
    id_suffix: str | None = None


class CustomerLinkCreate(BaseModel):
    customer_id: str = Field(min_length=1, max_length=64)
    external_customer_id: str = Field(
        min_length=1, max_length=128, pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$"
    )
    source_system: str = "hermes"


class CustomerCandidateQuery(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    phone_suffix: str | None = Field(default=None, min_length=4, max_length=4)
    birth_date: str | None = Field(default=None, max_length=32)
    id_suffix: str | None = Field(default=None, min_length=4, max_length=4)


class CustomerMatchEvidence(BaseModel):
    rule: str
    score: int
    allow_auto_link: bool
    field_results: dict[str, bool]


class CustomerCandidateMatch(BaseModel):
    candidate: CustomerCandidate
    evidence: CustomerMatchEvidence


class SyncStatusResponse(BaseModel):
    review_id: str
    idempotency_key: str
    status: Literal["pending", "syncing", "synced", "needs_attention", "withdrawn"]
    external_review_id: str | None = None
    retries: int = 0
    error_code: str | None = None
    file_status: str = "pending"
    memory_status: str = "pending"
    withdrawal_status: str = "not_requested"


class DeletionJobResponse(BaseModel):
    id: str
    customer_id: str
    status: Literal["pending", "syncing", "needs_attention", "completed"]
    retries: int = 0
    error_code: str | None = None
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None = None

"""卡审台（V9.2 10）出入参：规则库 K、预检、送审单 Q（camelCase）。"""

from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import Field

from core.schema import CamelModel, UtcDateTime

RiskLevel = Literal["high", "medium", "low"]
RuleMatchType = Literal["literal", "variant", "regex"]
RuleField = Literal["voiceover", "subtitle", "title", "visual_prompt"]
DEFAULT_RULE_FIELDS: tuple[RuleField, ...] = ("voiceover", "subtitle", "title")
RuleStatus = Literal["active", "inactive"]
CardStatus = Literal["pending_submit", "submitted", "approved", "rejected"]
CardResult = Literal["approved", "rejected"]


class ComplianceRuleIn(CamelModel):
    violation_type: str = Field(min_length=1, max_length=80)
    risk_level: RiskLevel = "medium"
    match_type: RuleMatchType = "literal"
    terms: list[str] = Field(min_length=1, max_length=100)
    field_scope: list[RuleField] = Field(
        default_factory=lambda: list(DEFAULT_RULE_FIELDS),
        min_length=1,
        max_length=4,
    )
    platforms: list[str] = Field(default_factory=list, max_length=20)
    industries: list[str] = Field(default_factory=list, max_length=20)
    basis_case: str = Field(default="", max_length=2000)
    safe_replacement: str = Field(default="", max_length=500)
    effective_from: date | None = None
    effective_to: date | None = None
    status: RuleStatus = "active"
    source_channel: str = Field(default="manual", max_length=32)
    source_ref: str = Field(default="", max_length=120)


class ComplianceRuleUpdateIn(CamelModel):
    violation_type: str | None = Field(default=None, min_length=1, max_length=80)
    risk_level: RiskLevel | None = None
    match_type: RuleMatchType | None = None
    terms: list[str] | None = Field(default=None, max_length=100)
    field_scope: list[RuleField] | None = Field(default=None, max_length=4)
    platforms: list[str] | None = Field(default=None, max_length=20)
    industries: list[str] | None = Field(default=None, max_length=20)
    basis_case: str | None = Field(default=None, max_length=2000)
    safe_replacement: str | None = Field(default=None, max_length=500)
    effective_from: date | None = None
    effective_to: date | None = None
    status: RuleStatus | None = None


class ComplianceRuleOut(CamelModel):
    id: str
    code: str
    violation_type: str = ""
    risk_level: str = "medium"
    match_type: str = "literal"
    terms: list[str] = Field(default_factory=list)
    field_scope: list[str] = Field(default_factory=list)
    platforms: list[str] = Field(default_factory=list)
    industries: list[str] = Field(default_factory=list)
    basis_case: str = ""
    safe_replacement: str = ""
    effective_from: date | None = None
    effective_to: date | None = None
    status: str = "active"
    source_channel: str = "manual"
    source_ref: str = ""
    history_hits: int = 0
    maintainer_id: str = ""
    created_at: UtcDateTime
    updated_at: UtcDateTime


class ComplianceRuleSummaryOut(CamelModel):
    total: int = 0
    active: int = 0
    high: int = 0
    visual: int = 0


class ComplianceRuleListOut(CamelModel):
    items: list[ComplianceRuleOut] = Field(default_factory=list)
    total: int = 0
    page: int = 1
    page_size: int = 20
    summary: ComplianceRuleSummaryOut = Field(default_factory=ComplianceRuleSummaryOut)


class ComplianceRuleImportOut(CamelModel):
    created: int = 0
    codes: list[str] = Field(default_factory=list)


class PrecheckSegmentIn(CamelModel):
    key: str = Field(default="", max_length=8)
    content: str = Field(default="", max_length=8000)
    subtitle: str = Field(default="", max_length=4000)
    visual: str = Field(default="", max_length=4000)


class ComplianceCheckIn(CamelModel):
    version_id: str = Field(default="", max_length=32)
    title: str = Field(default="", max_length=160)
    segments: list[PrecheckSegmentIn] | None = Field(default=None, max_length=30)
    text: str = Field(default="", max_length=8000)
    persist: bool = False


class ComplianceHitOut(CamelModel):
    id: str = ""
    rule_id: str = ""
    rule_code: str = ""
    violation_type: str = ""
    risk_level: str = "medium"
    segment_key: str = ""
    field: str = ""
    matched_text: str = ""
    quote: str = ""
    suggestion: str = ""
    status: str = "open"


class ComplianceCheckOut(CamelModel):
    id: str = ""
    script_id: str = ""
    version_id: str = ""
    trigger: str = "realtime"
    passed: bool = False
    high: int = 0
    medium: int = 0
    low: int = 0
    rule_count: int = 0
    hits: list[ComplianceHitOut] = Field(default_factory=list)
    created_by: str = ""
    created_at: UtcDateTime


class ComplianceCheckSummaryOut(CamelModel):
    id: str
    script_id: str = ""
    version_id: str = ""
    trigger: str = "formal"
    passed: bool = False
    high: int = 0
    medium: int = 0
    low: int = 0
    rule_count: int = 0
    created_by: str = ""
    created_at: UtcDateTime


class ComplianceCheckListOut(CamelModel):
    items: list[ComplianceCheckSummaryOut] = Field(default_factory=list)
    total: int = 0


class CardSubmissionCreateIn(CamelModel):
    version_id: str = Field(min_length=1, max_length=32)
    platform: str = Field(min_length=1, max_length=60)
    account: str = Field(default="", max_length=60)


class CardSubmissionResultIn(CamelModel):
    result: CardResult
    reject_text: str = Field(default="", max_length=2000)
    reject_attachments: list[str] = Field(default_factory=list, max_length=10)


class CardSubmissionOut(CamelModel):
    id: str
    code: str
    script_id: str
    script_title: str = ""
    version_id: str
    version_no: int = 0
    platform: str = ""
    account: str = ""
    precheck_id: str = ""
    status: str = "submitted"
    submitted_by: str = ""
    submitted_by_name: str = ""
    submitted_at: UtcDateTime | None = None
    result_by: str = ""
    result_by_name: str = ""
    result_at: UtcDateTime | None = None
    reject_text: str = ""
    reject_attachments: list[str] = Field(default_factory=list)
    created_at: UtcDateTime
    updated_at: UtcDateTime


class CardSubmissionCountsOut(CamelModel):
    total: int = 0
    pending_submit: int = 0
    submitted: int = 0
    approved: int = 0
    rejected: int = 0


class CardSubmissionListOut(CamelModel):
    items: list[CardSubmissionOut] = Field(default_factory=list)
    total: int = 0
    page: int = 1
    page_size: int = 20
    counts: CardSubmissionCountsOut = Field(default_factory=CardSubmissionCountsOut)

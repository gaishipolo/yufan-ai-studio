"""审稿台（V9.2 11）出入参：审稿单 P、三关/检查单、批注、结论（camelCase）。"""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from core.schema import CamelModel, UtcDateTime
from modules.teardown.content_script_schema import ContentScriptVersionOut

ReviewStatus = Literal["pending", "in_review", "returned", "recheck", "approved"]
ReviewOnly = Literal["all", "pending", "recheck"]
CommentField = Literal["voiceover", "visual", "subtitle", "case", "framework"]
ReviewDecision = Literal["approved", "returned"]


class ReviewGatesOut(CamelModel):
    case_video: bool = False
    framework: bool = False
    script: bool = False


class ReviewGatesPatchIn(CamelModel):
    case_video: bool | None = None
    framework: bool | None = None
    script: bool | None = None


class ReviewChecklistOut(CamelModel):
    case_valid: bool = False
    original_ok: bool = False
    framework_match: bool = False
    audience_match: bool = False
    hook_3s: bool = False
    cta_product: bool = False


class ReviewChecklistPatchIn(CamelModel):
    case_valid: bool | None = None
    original_ok: bool | None = None
    framework_match: bool | None = None
    audience_match: bool | None = None
    hook_3s: bool | None = None
    cta_product: bool | None = None


class ReviewOrderGatesUpdateIn(CamelModel):
    gates: ReviewGatesPatchIn | None = None
    checklist: ReviewChecklistPatchIn | None = None


class ReviewCommentIn(CamelModel):
    segment_key: str = Field(default="", max_length=8)
    field: CommentField
    issue: str = Field(min_length=1, max_length=1000)
    suggestion: str = Field(default="", max_length=1000)


class ReviewCommentOut(CamelModel):
    id: str
    review_id: str = ""
    version_id: str = ""
    segment_key: str = ""
    field: str = ""
    issue: str = ""
    suggestion: str = ""
    author_id: str = ""
    author_name: str = ""
    created_at: UtcDateTime


class ReviewDecisionIn(CamelModel):
    decision: ReviewDecision
    summary_note: str = Field(default="", max_length=1000)


class ReviewOrderSummaryOut(CamelModel):
    id: str
    code: str
    script_id: str
    script_title: str = ""
    version_id: str
    version_no: int = 0
    q_id: str = ""
    q_code: str = ""
    framework_code: str = ""
    round_no: int = 1
    status: str = "pending"
    assignee_id: str = ""
    assignee_name: str = ""
    submitted_by: str = ""
    submitted_by_name: str = ""
    submitted_at: UtcDateTime | None = None
    first_opened_at: UtcDateTime | None = None
    finished_at: UtcDateTime | None = None
    summary_note: str = ""
    comment_count: int = 0
    created_at: UtcDateTime
    updated_at: UtcDateTime


class ReviewOrderCountsOut(CamelModel):
    total: int = 0
    pending: int = 0
    recheck: int = 0
    returned: int = 0
    approved: int = 0


class ReviewOrderListOut(CamelModel):
    items: list[ReviewOrderSummaryOut] = Field(default_factory=list)
    total: int = 0
    page: int = 1
    page_size: int = 20
    counts: ReviewOrderCountsOut = Field(default_factory=ReviewOrderCountsOut)


class ReviewOrderDetailOut(ReviewOrderSummaryOut):
    gates: ReviewGatesOut = Field(default_factory=ReviewGatesOut)
    checklist: ReviewChecklistOut = Field(default_factory=ReviewChecklistOut)
    version: ContentScriptVersionOut | None = None
    comments: list[ReviewCommentOut] = Field(default_factory=list)
    history: list[ReviewOrderSummaryOut] = Field(default_factory=list)

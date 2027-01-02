"""成片（V9.2 06）出入参：成片回填、文件上传与谱系（camelCase）。"""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from core.schema import CamelModel, UtcDateTime
from modules.teardown.content_script_schema import (
    ContentScriptBenchmarkOut,
    ContentScriptSegmentOut,
)
from modules.teardown.review_order_schema import ReviewCommentOut

ActualMethod = Literal["mixcut", "live", "aigc", "other"]


class DeliverableCreateIn(CamelModel):
    work_order_id: str = Field(min_length=1, max_length=32)
    link_url: str = Field(default="", max_length=1000)
    storage_key: str = Field(default="", max_length=300)
    file_name: str = Field(default="", max_length=200)
    actual_method: ActualMethod
    duration_sec: float | None = Field(default=None, ge=0, le=36000)
    note: str = Field(default="", max_length=500)


class DeliverableUpdateIn(CamelModel):
    link_url: str | None = Field(default=None, max_length=1000)
    storage_key: str | None = Field(default=None, max_length=300)
    file_name: str | None = Field(default=None, max_length=200)
    actual_method: ActualMethod | None = None
    duration_sec: float | None = Field(default=None, ge=0, le=36000)
    note: str | None = Field(default=None, max_length=500)


class DeliverableUploadOut(CamelModel):
    storage_key: str
    file_name: str = ""
    size_bytes: int = 0


class DeliverableOut(CamelModel):
    id: str
    code: str
    work_order_id: str
    work_order_code: str = ""
    script_id: str = ""
    script_title: str = ""
    version_id: str = ""
    version_no: int = 0
    framework_code: str = ""
    link_url: str = ""
    storage_key: str = ""
    file_name: str = ""
    actual_method: str = ""
    duration_sec: float | None = None
    delivered_by: str = ""
    delivered_by_name: str = ""
    delivered_at: UtcDateTime | None = None
    note: str = ""
    recheck_status: str | None = None
    created_at: UtcDateTime
    updated_at: UtcDateTime


class DeliverableListOut(CamelModel):
    items: list[DeliverableOut] = Field(default_factory=list)
    total: int = 0
    page: int = 1
    page_size: int = 20


class LineageWorkOrderSegmentOut(CamelModel):
    segment_key: str = ""
    seq: int = 0
    title: str = ""
    method: str = ""
    assignee_id: str = ""
    status: str = "pending"
    library_asset_id: str = ""
    note: str = ""


class LineageWorkOrderOut(CamelModel):
    id: str
    code: str
    status: str = "pending_dispatch"
    owner_id: str = ""
    owner_name: str = ""
    due_at: str = ""
    note: str = ""
    segments: list[LineageWorkOrderSegmentOut] = Field(default_factory=list)


class LineageReviewOut(CamelModel):
    id: str
    code: str
    round_no: int = 1
    status: str = "approved"
    assignee_id: str = ""
    assignee_name: str = ""
    finished_at: UtcDateTime | None = None
    summary_note: str = ""
    comments: list[ReviewCommentOut] = Field(default_factory=list)


class LineageSubmissionOut(CamelModel):
    id: str
    code: str
    status: str = "approved"
    platform: str = ""
    account: str = ""
    submitted_at: UtcDateTime | None = None
    result_at: UtcDateTime | None = None
    reject_text: str = ""


class LineageScriptOut(CamelModel):
    id: str
    title: str = ""
    category: str = ""
    owner_id: str = ""
    owner_name: str = ""


class LineageVersionOut(CamelModel):
    id: str
    version_no: int = 0
    framework_code: str = ""
    segments: list[ContentScriptSegmentOut] = Field(default_factory=list)


class DeliverableLineageOut(CamelModel):
    work_order: LineageWorkOrderOut | None = None
    review_order: LineageReviewOut | None = None
    submission: LineageSubmissionOut | None = None
    script: LineageScriptOut | None = None
    version: LineageVersionOut | None = None
    references: list[ContentScriptBenchmarkOut] = Field(default_factory=list)


class DeliverableDetailOut(DeliverableOut):
    lineage: DeliverableLineageOut = Field(default_factory=DeliverableLineageOut)

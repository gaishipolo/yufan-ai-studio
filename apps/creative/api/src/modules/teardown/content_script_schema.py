"""创意脚本（V9.2 04）出入参：按段脚本 + 版本快照（camelCase）。"""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from core.schema import CamelModel, UtcDateTime

SegmentKey = Literal["A", "B", "C", "D"]
AssignMode = Literal["", "aigc", "live", "edit", "existing"]


class ContentScriptBenchmarkIn(CamelModel):
    """对标出处：拆解报告的段落 / 镜头 + 时间码 + 原话摘录。"""

    report_id: str = Field(default="", max_length=64)
    item_id: str = Field(default="", max_length=64)
    segment_index: int = Field(default=0, ge=0, le=9999)
    shot_id: str = Field(default="", max_length=64)
    label: str = Field(default="", max_length=80)
    item_title: str = Field(default="", max_length=160)
    start_sec: float = Field(default=0.0, ge=0, le=36000)
    end_sec: float = Field(default=0.0, ge=0, le=36000)
    excerpt: str = Field(default="", max_length=1000)


class ContentScriptAssignIn(CamelModel):
    mode: AssignMode = ""
    assignee_id: str | None = Field(default=None, max_length=32)


class ContentScriptSegmentIn(CamelModel):
    key: SegmentKey
    benchmark: list[ContentScriptBenchmarkIn] = Field(default_factory=list, max_length=10)
    content: str = Field(default="", max_length=4000)
    visual: str = Field(default="", max_length=2000)
    subtitle: str = Field(default="", max_length=2000)
    assign: ContentScriptAssignIn = Field(default_factory=ContentScriptAssignIn)


class ContentScriptSourceRefIn(CamelModel):
    kind: Literal["F", "D", "V", "N", "E"]
    id: str = Field(default="", max_length=64)
    note: str = Field(default="", max_length=200)


class ContentScriptCreateIn(CamelModel):
    title: str = Field(min_length=1, max_length=160)
    category: str = Field(default="", max_length=40)
    segments: list[ContentScriptSegmentIn] = Field(default_factory=list, max_length=20)
    references: list[ContentScriptBenchmarkIn] = Field(default_factory=list, max_length=100)
    source_refs: list[ContentScriptSourceRefIn] = Field(default_factory=list, max_length=50)


class ContentScriptVersionCreateIn(CamelModel):
    segments: list[ContentScriptSegmentIn] = Field(default_factory=list, max_length=20)
    references: list[ContentScriptBenchmarkIn] = Field(default_factory=list, max_length=100)
    source_refs: list[ContentScriptSourceRefIn] = Field(default_factory=list, max_length=50)


class ContentScriptBenchmarkOut(CamelModel):
    report_id: str = ""
    item_id: str = ""
    segment_index: int = 0
    shot_id: str = ""
    label: str = ""
    item_title: str = ""
    start_sec: float = 0.0
    end_sec: float = 0.0
    excerpt: str = ""


class ContentScriptAssignOut(CamelModel):
    mode: str = ""
    assignee_id: str | None = None


class ContentScriptSegmentOut(CamelModel):
    key: str
    benchmark: list[ContentScriptBenchmarkOut] = Field(default_factory=list)
    content: str = ""
    visual: str = ""
    subtitle: str = ""
    assign: ContentScriptAssignOut = Field(default_factory=ContentScriptAssignOut)


class ContentScriptSourceRefOut(CamelModel):
    kind: str
    id: str = ""
    note: str = ""


class ContentScriptVersionMetaOut(CamelModel):
    id: str
    version_no: int
    created_by: str = ""
    created_at: UtcDateTime


class ContentScriptVersionOut(CamelModel):
    id: str
    script_id: str
    version_no: int
    segments: list[ContentScriptSegmentOut] = Field(default_factory=list)
    references: list[ContentScriptBenchmarkOut] = Field(default_factory=list)
    source_refs: list[ContentScriptSourceRefOut] = Field(default_factory=list)
    created_by: str = ""
    created_at: UtcDateTime


class ContentScriptOut(CamelModel):
    id: str
    title: str
    category: str = ""
    owner_id: str = ""
    owner_name: str = ""
    framework_code: str = ""
    current_version_id: str = ""
    current_version_no: int = 0
    status: str = "draft"
    created_at: UtcDateTime
    updated_at: UtcDateTime


class ContentScriptDetailOut(ContentScriptOut):
    versions: list[ContentScriptVersionMetaOut] = Field(default_factory=list)
    current_version: ContentScriptVersionOut | None = None


class ContentScriptListOut(CamelModel):
    items: list[ContentScriptOut] = Field(default_factory=list)
    total: int = 0
    page: int = 1
    page_size: int = 20

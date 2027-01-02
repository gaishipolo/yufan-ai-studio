"""制作单（V9.2 05）出入参：可下单版本、制作单 W、段位派发（camelCase）。"""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from core.schema import CamelModel, UtcDateTime

WorkOrderStatus = Literal[
    "pending_dispatch",
    "preparing",
    "waiting_material",
    "rework",
    "delivered",
    "cancelled",
]
WorkOrderStatusFilter = Literal[
    "all",
    "pending_dispatch",
    "preparing",
    "waiting_material",
    "rework",
    "delivered",
    "cancelled",
]
SegmentMethod = Literal["", "aigc", "live", "edit", "existing"]
SegmentStatus = Literal["pending", "in_progress", "delivered", "accepted"]


class WorkOrderEligibleVersionOut(CamelModel):
    script_id: str
    script_title: str = ""
    version_id: str
    version_no: int = 0
    category: str = ""
    framework_code: str = ""
    q_id: str = ""
    q_code: str = ""
    p_id: str = ""
    p_code: str = ""
    owner_id: str = ""
    owner_name: str = ""
    p_finished_at: UtcDateTime | None = None
    segment_keys: list[str] = Field(default_factory=list)


class WorkOrderSegmentOut(CamelModel):
    id: str
    work_order_id: str = ""
    segment_key: str = ""
    seq: int = 0
    title: str = ""
    content: str = ""
    visual: str = ""
    subtitle: str = ""
    method: str = ""
    assignee_id: str = ""
    due_at: str = ""
    #: 生效交期：段交期为空时沿用整单交期
    effective_due_at: str = ""
    status: str = "pending"
    library_asset_id: str = ""
    material_id: str = ""
    note: str = ""


class WorkOrderProgressOut(CamelModel):
    total: int = 0
    pending: int = 0
    in_progress: int = 0
    delivered: int = 0
    accepted: int = 0


class WorkOrderSummaryOut(CamelModel):
    id: str
    code: str
    script_id: str
    script_title: str = ""
    version_id: str
    version_no: int = 0
    framework_code: str = ""
    q_code: str = ""
    p_code: str = ""
    owner_id: str = ""
    owner_name: str = ""
    due_at: str = ""
    note: str = ""
    status: str = "pending_dispatch"
    progress: WorkOrderProgressOut = Field(default_factory=WorkOrderProgressOut)
    created_at: UtcDateTime
    updated_at: UtcDateTime


class WorkOrderOut(WorkOrderSummaryOut):
    q_id: str = ""
    p_id: str = ""
    segments: list[WorkOrderSegmentOut] = Field(default_factory=list)


class WorkOrderCreateIn(CamelModel):
    version_id: str = Field(min_length=1, max_length=32)
    due_at: str = Field(default="", max_length=10)
    note: str = Field(default="", max_length=500)


class WorkOrderUpdateIn(CamelModel):
    status: WorkOrderStatus | None = None
    due_at: str | None = Field(default=None, max_length=10)
    note: str | None = Field(default=None, max_length=500)


class WorkOrderSegmentPatchIn(CamelModel):
    id: str = Field(min_length=1, max_length=32)
    method: SegmentMethod | None = None
    assignee_id: str | None = Field(default=None, max_length=80)
    due_at: str | None = Field(default=None, max_length=10)
    status: SegmentStatus | None = None
    library_asset_id: str | None = Field(default=None, max_length=32)
    note: str | None = Field(default=None, max_length=500)


class WorkOrderSegmentsUpdateIn(CamelModel):
    segments: list[WorkOrderSegmentPatchIn] = Field(min_length=1, max_length=30)


class WorkOrderCountsOut(CamelModel):
    total: int = 0
    pending_dispatch: int = 0
    preparing: int = 0
    waiting_material: int = 0
    rework: int = 0
    delivered: int = 0
    cancelled: int = 0


class WorkOrderListOut(CamelModel):
    items: list[WorkOrderSummaryOut] = Field(default_factory=list)
    total: int = 0
    page: int = 1
    page_size: int = 20
    counts: WorkOrderCountsOut = Field(default_factory=WorkOrderCountsOut)

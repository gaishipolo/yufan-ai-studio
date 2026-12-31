"""任务单模块出入参（camelCase 自动转换）。"""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from core.schema import CamelModel, UtcDateTime

TaskOrderStatus = Literal["open", "completed", "cancelled"]
TaskOrderPriority = Literal["low", "normal", "high"]
TaskOrderStepStatus = Literal[
    "pending", "in_progress", "waiting_review", "done", "cancelled"
]


class TaskOrderStepIn(CamelModel):
    name: str = Field(
        min_length=1,
        max_length=64,
        description="步骤名（自由填写，如 写脚本 / 审核 / 剪辑）",
    )
    assignee_id: str | None = Field(default=None, max_length=32, description="执行人用户 ID")
    reviewer_id: str | None = Field(
        default=None, max_length=32, description="审核人用户 ID；不填则提交即完成该步骤"
    )


class TaskOrderCreateIn(CamelModel):
    title: str = Field(min_length=1, max_length=200, description="任务单标题")
    description: str = Field(default="", max_length=4000, description="说明")
    priority: TaskOrderPriority = Field(default="normal", description="优先级")
    due_at: UtcDateTime | None = Field(default=None, description="截止时间（UTC）")
    steps: list[TaskOrderStepIn] = Field(
        min_length=1, max_length=30, description="步骤列表（按顺序执行）"
    )


class TaskOrderUpdateIn(CamelModel):
    title: str | None = Field(default=None, min_length=1, max_length=200, description="标题")
    description: str | None = Field(default=None, max_length=4000, description="说明")
    priority: TaskOrderPriority | None = Field(default=None, description="优先级")
    due_at: UtcDateTime | None = Field(
        default=None, description="截止时间；显式传 null 清空，不传不改"
    )


class TaskOrderStepUpdateIn(CamelModel):
    name: str | None = Field(default=None, min_length=1, max_length=64, description="步骤名")
    assignee_id: str | None = Field(
        default=None, max_length=32, description="执行人；显式传 null 清空，不传不改"
    )
    reviewer_id: str | None = Field(
        default=None, max_length=32, description="审核人；显式传 null 清空，不传不改"
    )


class TaskOrderReviewIn(CamelModel):
    approve: bool = Field(description="true 通过 / false 驳回（退回执行人修改）")
    note: str = Field(default="", max_length=500, description="审核意见")


class TaskOrderStepOut(CamelModel):
    id: str = Field(description="步骤 ID")
    seq: int = Field(description="步骤序号（从 1 开始）")
    name: str = Field(description="步骤名")
    assignee_id: str | None = Field(default=None, description="执行人用户 ID")
    reviewer_id: str | None = Field(default=None, description="审核人用户 ID")
    status: TaskOrderStepStatus = Field(default="pending", description="步骤状态")
    review_note: str = Field(default="", description="最近一次审核意见")
    submitted_at: UtcDateTime | None = Field(default=None, description="提交审核时间")
    completed_at: UtcDateTime | None = Field(default=None, description="完成时间")


class TaskOrderOut(CamelModel):
    id: str = Field(description="任务单 ID")
    title: str = Field(description="标题")
    description: str = Field(default="", description="说明")
    status: TaskOrderStatus = Field(default="open", description="状态")
    priority: TaskOrderPriority = Field(default="normal", description="优先级")
    creator_id: str = Field(description="发起人用户 ID")
    assignee_id: str | None = Field(default=None, description="当前步骤执行人用户 ID")
    reviewer_id: str | None = Field(default=None, description="当前待审核人用户 ID")
    due_at: UtcDateTime | None = Field(default=None, description="截止时间")
    created_at: UtcDateTime = Field(description="创建时间（UTC）")
    updated_at: UtcDateTime = Field(description="更新时间（UTC）")
    steps: list[TaskOrderStepOut] = Field(default_factory=list, description="步骤列表")

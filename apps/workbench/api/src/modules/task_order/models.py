"""任务单模型：任务单 + 有序步骤（流程不写死，步骤名自由填写）。

- `task_orders`：任务单主表（发起人、当前执行人、当前审核人、状态、优先级、截止时间）。
- `task_order_steps`：按 seq 顺序执行的步骤，每步可有执行人与审核人。
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from db.base import Base, TimestampMixin, UUIDMixin


class TaskOrder(Base, UUIDMixin, TimestampMixin):
    """通用任务单。`status`：open 进行中 / completed 已完成 / cancelled 已取消。"""

    __tablename__ = "task_orders"

    title: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    status: Mapped[str] = mapped_column(
        String(16), default="open", nullable=False, index=True
    )
    priority: Mapped[str] = mapped_column(String(8), default="normal", nullable=False)
    creator_id: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    assignee_id: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    reviewer_id: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class TaskOrderStep(Base, UUIDMixin, TimestampMixin):
    """任务单步骤。`status`：pending / in_progress / waiting_review / done / cancelled。"""

    __tablename__ = "task_order_steps"

    task_order_id: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    assignee_id: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    reviewer_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="pending", nullable=False)
    review_note: Mapped[str] = mapped_column(String(500), default="", nullable=False)
    submitted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    __table_args__ = (
        UniqueConstraint("task_order_id", "seq", name="uq_task_order_steps_order_seq"),
    )

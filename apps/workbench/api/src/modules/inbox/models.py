"""站内信模型：消息正文 + 每人一份收件记录。

- 主库只在云端 RDS（工作台产品组合加载本模块）；创意服经远端代理读写云端，
  本地不落数据（迁移在创意服产品组合下跳过建表）。
- `inbox_messages` 一行 = 一条消息；`inbox_receipts` 一行 = 一个收件人的收件状态
  （`read_at` 为空 = 未读）。同一 message_id + recipient_id 唯一。
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, Index, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from db.base import Base, TimestampMixin, UUIDMixin


class InboxMessage(Base, UUIDMixin, TimestampMixin):
    """站内信正文。"""

    __tablename__ = "inbox_messages"

    kind: Mapped[str] = mapped_column(String(16), default="system", nullable=False)
    sender_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    sender_name: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    body: Mapped[str] = mapped_column(Text, default="", nullable=False)
    source: Mapped[str] = mapped_column(String(32), default="", nullable=False)
    link_url: Mapped[str | None] = mapped_column(String(512), nullable=True)


class InboxReceipt(Base, UUIDMixin, TimestampMixin):
    """收件记录：每个收件人一行，已读时间记在这里。"""

    __tablename__ = "inbox_receipts"

    message_id: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    recipient_id: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    read_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    __table_args__ = (
        UniqueConstraint(
            "message_id",
            "recipient_id",
            name="uq_inbox_receipts_message_recipient",
        ),
    )


class InboxTodo(Base, UUIDMixin, TimestampMixin):
    """待办：任务单等业务指派给某个用户的待处理事项。

    `status`：`pending` 待处理 / `done` 已完成 / `cancelled` 已取消（流程关闭或撤销）。
    `task_order_id` / `step_id` 指向来源任务单与步骤；`link_url` 是点击跳转的站内路径。
    `ref_key` 是跨端业务事件（如创意拆解 Q/P/W）的幂等与关闭键：
    `source + ref_key + user_id` 相同即同一条待办；任务单旧数据为 null，语义不变。
    """

    __tablename__ = "inbox_todos"

    user_id: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    body: Mapped[str] = mapped_column(Text, default="", nullable=False)
    link_url: Mapped[str | None] = mapped_column(String(512), nullable=True)
    source: Mapped[str] = mapped_column(String(32), default="", nullable=False)
    ref_key: Mapped[str | None] = mapped_column(String(80), nullable=True)
    task_order_id: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    step_id: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    status: Mapped[str] = mapped_column(
        String(16), default="pending", nullable=False, index=True
    )
    done_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    __table_args__ = (
        Index("ix_inbox_todos_source_ref_key", "source", "ref_key"),
    )

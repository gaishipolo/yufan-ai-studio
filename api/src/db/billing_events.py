"""生成花费事件表（框架层表，不属于任何业务模块）。

只追加：估 / 结 / 退 / 修各一条，净额在读时聚合。
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from sqlalchemy import BigInteger, DateTime, Index, Numeric, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from db.base import Base, UUIDMixin, utcnow


class GenerationChargeEvent(UUIDMixin, Base):
    __tablename__ = "generation_charge_events"
    __table_args__ = (
        UniqueConstraint("idempotency_key", name="uq_generation_charge_events_idempotency"),
        Index("ix_generation_charge_events_task", "task_id", "source"),
        Index("ix_generation_charge_events_owner_time", "owner_id", "occurred_at"),
        Index(
            "ix_generation_charge_events_template_time",
            "template_key",
            "template_version",
            "occurred_at",
        ),
    )

    source: Mapped[str] = mapped_column(String(16), nullable=False)
    task_id: Mapped[str] = mapped_column(String(64), nullable=False)
    owner_id: Mapped[str] = mapped_column(String(64), nullable=False)
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    model: Mapped[str | None] = mapped_column(String(64), default=None)
    template_key: Mapped[str | None] = mapped_column(String(64), default=None)
    template_version: Mapped[str | None] = mapped_column(String(32), default=None)
    template_name: Mapped[str | None] = mapped_column(String(200), default=None)
    billing_mode: Mapped[str | None] = mapped_column(String(16), default=None)
    #: 写入这条事件时任务的状态（`succeeded` / `failed` / `running`…）。模板预估只认 succeeded。
    task_state: Mapped[str | None] = mapped_column(String(24), default=None)
    kind: Mapped[str] = mapped_column(String(8), nullable=False)
    stage: Mapped[str] = mapped_column(String(16), nullable=False)
    raw_value: Mapped[Decimal] = mapped_column(Numeric(20, 6), nullable=False)
    raw_unit: Mapped[str] = mapped_column(String(16), nullable=False)
    rate_snapshot: Mapped[Decimal | None] = mapped_column(Numeric(20, 8), default=None)
    amount_fen: Mapped[int | None] = mapped_column(BigInteger, default=None)
    currency: Mapped[str] = mapped_column(String(8), default="CNY", nullable=False)
    external_ref: Mapped[str | None] = mapped_column(String(128), default=None)
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )
    idempotency_key: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )

    def __repr__(self) -> str:  # pragma: no cover
        return f"<GenerationChargeEvent {self.task_id} {self.stage} {self.amount_fen}>"

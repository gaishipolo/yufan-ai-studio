"""事件表模型：列、唯一幂等键与索引。"""

from __future__ import annotations

from db.billing_events import GenerationChargeEvent


def test_columns_and_constraints() -> None:
    table = GenerationChargeEvent.__table__
    names = {column.name for column in table.columns}
    assert {
        "id",
        "source",
        "task_id",
        "owner_id",
        "provider",
        "model",
        "template_key",
        "template_version",
        "template_name",
        "billing_mode",
        "task_state",
        "kind",
        "stage",
        "raw_value",
        "raw_unit",
        "rate_snapshot",
        "amount_fen",
        "currency",
        "external_ref",
        "occurred_at",
        "idempotency_key",
        "created_at",
    } <= names
    unique = {
        tuple(c.name for c in item.columns)
        for item in table.constraints
        if item.__class__.__name__ == "UniqueConstraint"
    }
    assert ("idempotency_key",) in unique
    indexed = {tuple(c.name for c in item.columns) for item in table.indexes}
    assert ("task_id", "source") in indexed
    assert ("owner_id", "occurred_at") in indexed
    assert ("template_key", "template_version", "occurred_at") in indexed

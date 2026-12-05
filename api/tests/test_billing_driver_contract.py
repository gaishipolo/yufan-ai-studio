"""驱动侧契约：进度可带计费样本；生成记录带模板快照。"""

from __future__ import annotations

from decimal import Decimal

from core.ports.billing import BillingSample
from generation.spec import GenerationRecord
from infra.ai.base import (
    CreditBillingDeclared,
    GenerationProgress,
    GenerationState,
    MutableBillingDeclared,
    SettledBillingCapable,
)


def test_progress_carries_billing_sample() -> None:
    sample = BillingSample("credits", Decimal("8"), "credit", "settled", "ext-1")
    progress = GenerationProgress(
        external_id="ext-1", state=GenerationState.SUCCEEDED, billing=sample
    )
    assert progress.billing is sample
    assert GenerationProgress(external_id="x", state=GenerationState.RUNNING).billing is None


def test_optional_capability_protocols() -> None:
    class _Driver:
        billing_mutable = True

        async def fetch_settled_billing(
            self, *, task_id: str, external_ref: str
        ) -> BillingSample | None:
            return None

    assert isinstance(_Driver(), SettledBillingCapable)
    assert isinstance(_Driver(), MutableBillingDeclared)

    class _CreditDriver:
        billing_credits = True

    assert isinstance(_CreditDriver(), CreditBillingDeclared)


def test_record_has_template_snapshot() -> None:
    record = GenerationRecord(
        id="t1",
        kind="video",
        model="libtv-x",
        prompt="",
        status="running",
        owner_id="u1",
        template_key="6036",
        template_version="2",
        template_name="6036 黑",
    )
    assert record.template_key == "6036"
    assert record.template_version == "2"
    assert record.template_name == "6036 黑"
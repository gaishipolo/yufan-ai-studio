"""驱动侧契约：进度可带计费样本；生成记录带模板快照。"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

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


def test_real_drivers_match_their_billing_declarations() -> None:
    """真实驱动必须满足它**自己声明**的那套协议 —— stub 满足不算数。

    为什么这条要紧：`modules/model_driver/maintenance.py` 按 `billing_mutable`
    挑出「账务会被供应商事后修正」的驱动，再去问它要真实结算值。驱动一旦声明了
    `billing_mutable = True` 却没有实现 `fetch_settled_billing`，这条链路就
    **静默地什么都拿不到** —— 不报错、不告警，只是对账永远补不上差额，
    而账单差额是要到月底对账时才发现的。

    原来这条契约只对着测试里现造的 stub 断言，真实驱动一条都没验过。
    """
    from infra import get_model_router
    from modules.model_driver.registry import (
        _EXAMPLE_PROVIDER_NAMES,
        ensure_drivers_registered,
    )

    ensure_drivers_registered()
    router = get_model_router()
    example_names = set(_EXAMPLE_PROVIDER_NAMES.values())

    providers: dict[str, Any] = {}
    for spec in router.models():
        try:
            provider = router.provider_for(spec.id, allow_fallback=False)
        except Exception:  # noqa: BLE001 - 解析不了的模型不参与这条断言
            continue
        providers.setdefault(spec.provider, provider)

    real = {name: item for name, item in providers.items() if name not in example_names}
    assert real, "真实驱动一个都没装配上，这条用例会 vacuous 通过"

    for name, provider in real.items():
        if getattr(provider, "billing_mutable", False):
            assert isinstance(provider, MutableBillingDeclared), name
            assert isinstance(provider, SettledBillingCapable), (
                f"{name} 声明账务会被事后修正，却没有 fetch_settled_billing —— "
                "对账链路会静默地什么都补不到"
            )
        if getattr(provider, "billing_credits", False):
            assert isinstance(provider, CreditBillingDeclared), name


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
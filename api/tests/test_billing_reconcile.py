"""对账：有预估无结算的任务补拉；账务可变的驱动复查已结算值。

两条链路刻意分开：

1. **补拉**：只落了 `estimate` 的任务，供应商可能在终端报出了真实消耗
   （`fetch_settled_billing`），补一条 `settled`；
2. **复查**：已结算但驱动声明 `billing_mutable`（供应商会事后修正账单，
   例如 LibTV 的积分），再拉一次看有没有差额。

对账回合记的样本**不带任务状态**（`task_state=None`）：它只补账务事实，
不改写历史事件，也不假装任务「成功过」。
"""

from __future__ import annotations

import asyncio
import logging
from decimal import Decimal
from typing import Any

import pytest

from core.ports.billing import (
    BillingSample,
    PendingSettlement,
    SettledCandidate,
    billing,
    register_billing,
    reset_billing,
)


def _pending(task_id: str = "t1") -> PendingSettlement:
    return PendingSettlement(
        source="video",
        task_id=task_id,
        owner_id="u1",
        provider="libtv",
        model="libtv-x",
        external_ref=f"ext-{task_id}",
        kind="credits",
        template_key=None,
        template_version=None,
        template_name=None,
        billing_mode="credits",
    )


def _settled(
    task_id: str = "t2", *, provider: str = "libtv", model: str = "libtv-x"
) -> SettledCandidate:
    return SettledCandidate(
        source="video",
        task_id=task_id,
        owner_id="u1",
        provider=provider,
        model=model,
        external_ref=f"ext-{task_id}",
        kind="credits",
        template_key=None,
        template_version=None,
        template_name=None,
        billing_mode="credits",
    )


class _Port:
    def __init__(
        self,
        *,
        pending: tuple[PendingSettlement, ...] = (),
        settled: tuple[SettledCandidate, ...] = (),
    ) -> None:
        self.recorded: list[dict[str, Any]] = []
        self.pending = pending
        self.settled = settled
        #: 每次复查问到的供应商名单（用来钉住「只问账务可变的驱动」）。
        self.settled_queries: list[tuple[str, ...]] = []

    async def record_sample(self, **kwargs: Any) -> None:
        self.recorded.append(kwargs)

    async def task_costs(self, **_: Any) -> dict[str, Any]:
        return {}

    async def template_estimate(self, **_: Any) -> Any:
        return None

    async def usage_cost(self, query: Any) -> Any:
        return None

    async def pending_settlements(self, **_: Any) -> tuple[PendingSettlement, ...]:
        return self.pending

    async def recent_settled(
        self, *, providers: Any, lookback_hours: int = 24, limit: int = 200
    ) -> tuple[SettledCandidate, ...]:
        self.settled_queries.append(tuple(providers))
        # 与真实端口同一份契约：只返回被点名的供应商
        return tuple(item for item in self.settled if item.provider in providers)


class _Driver:
    name = "libtv"
    billing_mutable = True

    async def fetch_settled_billing(self, *, task_id: str, external_ref: str) -> BillingSample:
        return BillingSample("credits", Decimal("37"), "credit", "settled", external_ref)


class _Spec:
    """路由里的模型条目：`provider_for_model_by_name` 只读 `id` / `provider`。"""

    def __init__(self, *, id: str, provider: str) -> None:
        self.id = id
        self.provider = provider


class _Router:
    """按名字建一张最小路由表（不碰进程单例，避免测试之间互相污染）。"""

    def __init__(self, providers: dict[str, object], models: dict[str, str]) -> None:
        self._providers = providers
        self._models = {
            model_id: _Spec(id=model_id, provider=provider) for model_id, provider in models.items()
        }

    def provider_names(self) -> list[str]:
        return sorted(self._providers)

    def models(self) -> tuple[_Spec, ...]:
        return tuple(self._models.values())

    def provider_for(self, model: str, *, allow_fallback: bool = True) -> object:
        spec = self._models.get(model)
        if spec is None:
            raise LookupError(f"未注册模型 {model!r}")
        return self._providers[spec.provider]


class _RecordingRouter:
    """记下每次 `provider_for` 的实参，用来钉住 `allow_fallback=False`。

    兜底一旦打开，模型下线/改名后的对账会打到**另一家**供应商的接口上。
    """

    def __init__(self, providers: dict[str, object], models: dict[str, str]) -> None:
        self._providers = providers
        self._models = models
        self.calls: list[dict[str, Any]] = []

    def provider_for(self, model: str, /, *args: Any, **kwargs: Any) -> object:
        self.calls.append({"model": model, "args": args, **kwargs})
        provider_name = self._models.get(model)
        if provider_name is None:
            raise LookupError(f"未注册模型 {model!r}")
        return self._providers[provider_name]


class _EmptyRouter:
    """解析不到就返回 `None`（而不是抛错）的路由：两条失败路径都要能跳过。"""

    def __init__(self) -> None:
        self.called_with: list[str] = []

    def provider_for(self, model: str, /, *args: Any, **kwargs: Any) -> None:
        self.called_with.append(model)
        return None


@pytest.fixture()
def port() -> _Port:
    reset_billing()
    impl = _Port()
    register_billing(impl)
    yield impl
    reset_billing()


def test_reconcile_pulls_missing_settlement(port: _Port, monkeypatch: pytest.MonkeyPatch) -> None:
    from modules.model_driver import maintenance

    port.pending = (_pending(),)
    monkeypatch.setattr(maintenance, "provider_for_model", lambda model: _Driver())
    # 复查名单不读真实驱动目录：本用例只测补拉，调用次数与名单都不该取决于装配。
    monkeypatch.setattr(maintenance, "mutable_provider_names", lambda: ())
    asyncio.run(maintenance.run_billing_reconcile())
    assert len(port.recorded) == 1
    assert port.recorded[0]["task_id"] == "t1"
    assert port.recorded[0]["sample"].value == Decimal("37")
    assert port.settled_queries == []


def test_reconcile_skips_driver_without_capability(
    port: _Port, monkeypatch: pytest.MonkeyPatch
) -> None:
    from modules.model_driver import maintenance

    port.pending = (_pending(),)

    class _Plain:
        name = "agnes"

    monkeypatch.setattr(maintenance, "provider_for_model", lambda model: _Plain())
    monkeypatch.setattr(maintenance, "mutable_provider_names", lambda: ())
    asyncio.run(maintenance.run_billing_reconcile())
    assert port.recorded == []
    assert port.settled_queries == []


def test_reconcile_records_sample_without_task_state(
    port: _Port, monkeypatch: pytest.MonkeyPatch
) -> None:
    """补拉的样本不带任务状态：只补账务事实，不冒认「这条任务成功过」。"""
    from modules.model_driver import maintenance

    port.pending = (_pending(),)
    monkeypatch.setattr(maintenance, "provider_for_model", lambda model: _Driver())
    monkeypatch.setattr(maintenance, "mutable_provider_names", lambda: ())
    asyncio.run(maintenance.run_billing_reconcile())
    recorded = port.recorded[0]
    assert recorded["task_state"] is None
    assert recorded["source"] == "video"
    assert recorded["owner_id"] == "u1"
    assert recorded["provider"] == "libtv"
    assert recorded["model"] == "libtv-x"
    assert recorded["billing_mode"] == "credits"
    assert port.settled_queries == []


def test_reconcile_rechecks_only_mutable_drivers(
    port: _Port, monkeypatch: pytest.MonkeyPatch
) -> None:
    """复查只问声明账务可变的驱动；不问的驱动不会出现在名单里。"""
    from modules.model_driver import maintenance

    class _Fixed:
        name = "agnes"
        billing_mutable = False

        async def fetch_settled_billing(
            self, *, task_id: str, external_ref: str
        ) -> BillingSample:
            raise AssertionError("账务不可变的驱动不该被复查")

    port.settled = (
        _settled(),
        _settled("t3", provider="agnes", model="agnes-x"),
    )
    router = _Router(
        {"libtv": _Driver(), "agnes": _Fixed()},
        {"libtv-x": "libtv", "agnes-x": "agnes"},
    )
    monkeypatch.setattr(maintenance, "get_model_router", lambda: router)
    asyncio.run(maintenance.run_billing_reconcile())
    assert port.settled_queries == [("libtv",)]
    assert [item["task_id"] for item in port.recorded] == ["t2"]
    assert port.recorded[0]["task_state"] is None


def test_reconcile_continues_after_one_driver_fails(
    port: _Port, monkeypatch: pytest.MonkeyPatch
) -> None:
    """一条补拉失败只记日志，不影响同一轮里的其它任务。"""
    from modules.model_driver import maintenance

    class _Flaky:
        name = "libtv"

        async def fetch_settled_billing(
            self, *, task_id: str, external_ref: str
        ) -> BillingSample:
            if task_id == "t1":
                raise RuntimeError("供应商 502")
            return BillingSample("credits", Decimal("37"), "credit", "settled", external_ref)

    port.pending = (_pending("t1"), _pending("t2"))
    monkeypatch.setattr(maintenance, "provider_for_model", lambda model: _Flaky())
    monkeypatch.setattr(maintenance, "mutable_provider_names", lambda: ())
    asyncio.run(maintenance.run_billing_reconcile())
    assert [item["task_id"] for item in port.recorded] == ["t2"]
    assert port.settled_queries == []


def test_reconcile_continues_after_one_write_fails(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """一条写事件失败（非重复键）只记警告，不动摇同一轮里剩下的候选。"""
    from modules.model_driver import maintenance

    class _FlakyWrite(_Port):
        async def record_sample(self, **kwargs: Any) -> None:
            if kwargs["task_id"] == "t1":
                raise RuntimeError("写事件失败")
            await super().record_sample(**kwargs)

    reset_billing()
    impl = _FlakyWrite(pending=(_pending("t1"), _pending("t2")))
    register_billing(impl)
    try:
        monkeypatch.setattr(maintenance, "provider_for_model", lambda model: _Driver())
        monkeypatch.setattr(maintenance, "mutable_provider_names", lambda: ())
        with caplog.at_level(logging.WARNING, logger="modules.model_driver.maintenance"):
            asyncio.run(maintenance.run_billing_reconcile())
    finally:
        reset_billing()

    # 整轮跑完，第二条照常落账
    assert [item["task_id"] for item in impl.recorded] == ["t2"]
    # 失败不是重新抛出来的，而是一条带 task id 的警告
    assert any(
        "t1" in record.getMessage() and record.levelno == logging.WARNING
        for record in caplog.records
    )


def test_reconcile_is_noop_without_billing_port() -> None:
    """没接上计费端口时对账静默跳过，不报错。"""
    from modules.model_driver import maintenance

    reset_billing()
    # 「静默跳过」要有依据：端口确实没接上，才轮不到它
    assert billing() is None
    asyncio.run(maintenance.run_billing_reconcile())


def test_provider_for_model_never_falls_back(monkeypatch: pytest.MonkeyPatch) -> None:
    """解析走严格模式：不打开「只有一个供应商就兜底」。

    兜底是给本地 echo 联调用的；对账是拿**历史记录**里的模型名去要账单，
    兜底一旦生效，模型下线/改名后这笔账会打到另一家供应商的接口上。
    """
    from modules.model_driver import maintenance

    driver = _Driver()
    router = _RecordingRouter({"libtv": driver}, {"libtv-x": "libtv"})
    monkeypatch.setattr(maintenance, "get_model_router", lambda: router)

    assert maintenance.provider_for_model("libtv-x") is driver

    assert len(router.calls) == 1
    call = router.calls[0]
    assert call["model"] == "libtv-x"
    # 关键字传参与位置传参都算，只断言生效值
    effective = call["args"][0] if call["args"] else call.get("allow_fallback")
    assert effective is False


def test_reconcile_skips_candidate_with_unresolved_model(
    port: _Port, monkeypatch: pytest.MonkeyPatch
) -> None:
    """模型解析不出来（路由抛错）就跳过这一条，不落账也不猜供应商。"""
    from modules.model_driver import maintenance

    port.pending = (_pending("t1"),)
    router = _RecordingRouter({"libtv": _Driver()}, {"other-model": "libtv"})
    monkeypatch.setattr(maintenance, "get_model_router", lambda: router)
    monkeypatch.setattr(maintenance, "mutable_provider_names", lambda: ())

    asyncio.run(maintenance.run_billing_reconcile())

    assert port.recorded == []
    # 确实拿事件里的模型去解析过：跳过是因为解析失败，不是候选没进来
    assert [call["model"] for call in router.calls] == ["libtv-x"]


def test_reconcile_skips_candidate_when_router_returns_no_provider(
    port: _Port, monkeypatch: pytest.MonkeyPatch
) -> None:
    """路由不抛错但返回 `None` 时同样跳过（不 `.fetch_settled_billing`）。"""
    from modules.model_driver import maintenance

    port.pending = (_pending("t1"),)
    router = _EmptyRouter()
    monkeypatch.setattr(maintenance, "get_model_router", lambda: router)
    monkeypatch.setattr(maintenance, "mutable_provider_names", lambda: ())

    asyncio.run(maintenance.run_billing_reconcile())

    assert port.recorded == []
    assert router.called_with == ["libtv-x"]


def test_reconcile_skips_unsettled_sample_and_continues(
    port: _Port, monkeypatch: pytest.MonkeyPatch
) -> None:
    """驱动返回 `None`（供应商还没定稿）不落账，同一轮的下一条照常补拉。"""
    from modules.model_driver import maintenance

    class _LateDriver:
        name = "libtv"
        billing_mutable = True

        async def fetch_settled_billing(
            self, *, task_id: str, external_ref: str
        ) -> BillingSample | None:
            if task_id == "t1":
                return None
            return BillingSample("credits", Decimal("37"), "credit", "settled", external_ref)

    port.pending = (_pending("t1"), _pending("t2"))
    monkeypatch.setattr(maintenance, "provider_for_model", lambda model: _LateDriver())
    monkeypatch.setattr(maintenance, "mutable_provider_names", lambda: ())

    asyncio.run(maintenance.run_billing_reconcile())

    assert [item["task_id"] for item in port.recorded] == ["t2"]

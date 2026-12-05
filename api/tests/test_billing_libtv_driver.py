"""LibTV：轮询带结算积分；终态补拉走消费明细。"""

from __future__ import annotations

import asyncio
from decimal import Decimal
from pathlib import Path

import pytest

from core.ports.billing import BillingSample
from infra.ai.base import GenerationState
from modules.model_driver.libtv import account as libtv_account
from modules.model_driver.libtv import executor as libtv_executor
from modules.model_driver.libtv.account import ConsumptionItem, ConsumptionPage, QueueItem
from modules.model_driver.libtv.state import ExecutorResult, LibTVState

#: 框架侧的 run id（32 位小写 hex，`executor_output_url` 也按这个形状认）。
RUN_ID = "a" * 32
#: 上游任务号：消费明细的 `originalBizNo`、`poll()` 样本的 `external_ref`。
UPSTREAM_TASK_ID = "456"
#: `submit()` 返回、runner 落进 `record.external_id` 的形状。
EXTERNAL_ID = f"{RUN_ID}:{UPSTREAM_TASK_ID}"


def test_fetch_settled_billing_reads_consumption(monkeypatch: pytest.MonkeyPatch) -> None:
    from modules.model_driver.drivers.libtv import Driver

    async def _consumption(
        page: int = 1, page_size: int = 20, account: str = ""
    ) -> ConsumptionPage:
        items = [
            ConsumptionItem(
                amount=37,
                seconds=1,
                source_name="",
                task_id="ext-1",
                project_name="",
                model_name="",
                summary="",
            )
        ]
        return ConsumptionPage(total=1, page=1, page_size=20, items=items)

    monkeypatch.setattr(libtv_account, "consumption", _consumption)
    driver = Driver()
    sample = asyncio.run(driver.fetch_settled_billing(task_id="t1", external_ref="ext-1"))
    assert sample == BillingSample("credits", Decimal("37"), "credit", "settled", "ext-1")


def test_fetch_settled_billing_matches_bare_id_behind_run_prefix(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """runner 传的是 `run_id:task_id`；消费明细按裸上游号记账，剥前缀后才命中。"""
    from modules.model_driver.drivers.libtv import Driver

    async def _consumption(
        page: int = 1, page_size: int = 20, account: str = ""
    ) -> ConsumptionPage:
        items = [
            ConsumptionItem(
                amount=9,
                seconds=1,
                source_name="",
                task_id=UPSTREAM_TASK_ID,
                project_name="",
                model_name="",
                summary="",
            )
        ]
        return ConsumptionPage(total=1, page=1, page_size=20, items=items)

    monkeypatch.setattr(libtv_account, "consumption", _consumption)
    sample = asyncio.run(
        Driver().fetch_settled_billing(task_id="t1", external_ref="run123:456")
    )
    # 样本里的 `external_ref` 也是裸上游号，与 `poll()` 落的样本同键。
    assert sample == BillingSample("credits", Decimal("9"), "credit", "settled", "456")


def test_fetch_settled_billing_missing_task_returns_none(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from modules.model_driver.drivers.libtv import Driver

    async def _consumption(
        page: int = 1, page_size: int = 20, account: str = ""
    ) -> ConsumptionPage:
        return ConsumptionPage(total=0, page=1, page_size=20, items=[])

    monkeypatch.setattr(libtv_account, "consumption", _consumption)
    assert asyncio.run(Driver().fetch_settled_billing(task_id="t1", external_ref="nope")) is None


def test_fetch_settled_billing_empty_ref_never_queries_upstream(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from modules.model_driver.drivers.libtv import Driver

    async def _never(page: int = 1, page_size: int = 20, account: str = "") -> ConsumptionPage:
        raise AssertionError("空引用不该去翻消费明细")

    monkeypatch.setattr(libtv_account, "consumption", _never)
    assert asyncio.run(Driver().fetch_settled_billing(task_id="t1", external_ref="")) is None


def test_driver_declares_mutable_billing() -> None:
    from modules.model_driver.drivers.libtv import Driver

    assert Driver.billing_mutable is True


# --------------------------------------------------------------------------- #
# `poll()` 挂样本：真实调用 `poll()`，只把执行器与账号接口替掉（无网络、无子进程）
# --------------------------------------------------------------------------- #
def _settled_queue_item(power: int) -> QueueItem:
    """上游终态（status=2=成功）的一条进度 `power` 就是已结算积分。"""
    return QueueItem(
        task_id=UPSTREAM_TASK_ID,
        status=2,
        percent=100,
        queue_reason="",
        queue_position=0,
        queue_total=0,
        queue_limit=10,
        power=power,
        benefit_tag="",
    )


def _settled_expectation(value: str) -> BillingSample:
    """`poll()` 应当挂上的那个样本：结算态、积分、裸上游号、无事件序号。"""
    return BillingSample("credits", Decimal(value), "credit", "settled", UPSTREAM_TASK_ID)


def _assert_billing(progress_billing: BillingSample | None, value: str) -> None:
    assert progress_billing == _settled_expectation(value)
    # `settled` 不拼 `event_seq`（那是退款消歧用的），必须保持 None。
    assert progress_billing is not None
    assert progress_billing.event_seq is None


async def test_poll_billing_prefers_live_power_over_persisted_credits(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """进度里的 `power` 是最近一次结算值，优先于档案里更旧的 `credits`。"""
    from modules.model_driver.drivers.libtv import Driver

    monkeypatch.setattr(libtv_executor, "run_path", lambda _: tmp_path)
    monkeypatch.setattr(libtv_executor, "browser_for", lambda _: "http://127.0.0.1:9411")
    # 第一跳读到在途档案（于是会查一次轻量进度），落盘回执后重新读终态档案。
    states = iter(
        [
            LibTVState(id=RUN_ID, task_id=UPSTREAM_TASK_ID, status="queued", credits=11.0),
            LibTVState(id=RUN_ID, task_id=UPSTREAM_TASK_ID, status="success", credits=11.0),
        ]
    )
    monkeypatch.setattr(libtv_executor, "state", lambda _: next(states))

    async def live_progress(task_ids: list[str], account: str) -> list[QueueItem]:
        return [_settled_queue_item(power=42)]

    async def settled(*args: object) -> ExecutorResult:
        return ExecutorResult(code="OK", stage="poll")

    monkeypatch.setattr(libtv_account, "progress", live_progress)
    monkeypatch.setattr(libtv_executor, "execute_stage", settled)

    progress = await Driver().poll(EXTERNAL_ID)
    assert progress.state == GenerationState.SUCCEEDED
    _assert_billing(progress.billing, "42")


async def test_poll_billing_falls_back_to_persisted_credits(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """档案本身就是终态（不查上游）时，退回提交回执落盘的 `credits`。"""
    from modules.model_driver.drivers.libtv import Driver

    monkeypatch.setattr(libtv_executor, "run_path", lambda _: tmp_path)
    monkeypatch.setattr(
        libtv_executor,
        "state",
        lambda _: LibTVState(
            id=RUN_ID, task_id=UPSTREAM_TASK_ID, status="success", credits=37.5
        ),
    )

    progress = await Driver().poll(EXTERNAL_ID)
    assert progress.state == GenerationState.SUCCEEDED
    _assert_billing(progress.billing, "37.5")


@pytest.mark.parametrize("credits", [None, 0.0])
async def test_poll_billing_is_none_without_any_settled_credits(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, credits: float | None
) -> None:
    """免费队列 / 尚未结算：不造 0 分样本（`credits == 0 → 无样本`）。"""
    from modules.model_driver.drivers.libtv import Driver

    monkeypatch.setattr(libtv_executor, "run_path", lambda _: tmp_path)
    monkeypatch.setattr(
        libtv_executor,
        "state",
        lambda _: LibTVState(
            id=RUN_ID, task_id=UPSTREAM_TASK_ID, status="success", credits=credits
        ),
    )

    progress = await Driver().poll(EXTERNAL_ID)
    assert progress.state == GenerationState.SUCCEEDED
    assert progress.billing is None


async def test_poll_does_not_emit_billing_while_running(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """running 阶段不能落 settled 样本。

    否则账本的第一条事件会把 `task_state` 冻在 `running`；成功时同值样本被幂等
    去重，模板预估永远看不到「成功结算」那一行 —— 任务中心有花费、模板预估
    却一直说样本不足（2026-12-05 生产实测 19 条）。
    """
    from core.exceptions import UpstreamError
    from modules.model_driver.drivers.libtv import Driver

    monkeypatch.setattr(libtv_executor, "run_path", lambda _: tmp_path)
    monkeypatch.setattr(libtv_executor, "browser_for", lambda _: "http://127.0.0.1:9411")
    # 轻量进度查询失败 → 走 Node 兜底；档案仍是在途，但提交回执里已有积分。
    states = iter(
        [
            LibTVState(id=RUN_ID, task_id=UPSTREAM_TASK_ID, status="queued", credits=11.0),
            LibTVState(id=RUN_ID, task_id=UPSTREAM_TASK_ID, status="queued", credits=11.0),
        ]
    )
    monkeypatch.setattr(libtv_executor, "state", lambda _: next(states))

    async def live_fail(task_ids: list[str], account: str) -> list[QueueItem]:
        raise UpstreamError("progress unavailable")

    async def polled(*args: object) -> ExecutorResult:
        return ExecutorResult(code="OK", stage="poll")

    monkeypatch.setattr(libtv_account, "progress", live_fail)
    monkeypatch.setattr(libtv_executor, "execute_stage", polled)

    progress = await Driver().poll(EXTERNAL_ID)
    assert progress.state == GenerationState.RUNNING
    assert progress.billing is None

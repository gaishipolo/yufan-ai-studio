"""多实例下拆解启动恢复不能误杀别的实例正在跑的任务（2026-12-27 审查 P1-1）。

旧实现：任一 worker 实例启动（`recover_interrupted` 作为模块 startup 执行）就把
全集群 `status=running` 的拆解/对比/脚本/洞察行和 `playback_status=processing`
的条目一律置 failed；但 `QUEUE_DRIVER=db` 时队列里还有活跃 job（pending/running）
说明有实例在跑，或者租约引擎会接手，不能按「本机重启」判死。

修复后持久队列下只回收 `queued_jobs` 里已经没有活跃记录的行；另有周期补扫
`teardown.recover` 在队列把任务转死信后收尾。内存队列（单实例）维持原行为。
"""

from __future__ import annotations

import asyncio
from datetime import timedelta
from typing import Any

import pytest

from core.config import get_settings
from db.base import utcnow
from db.session import get_session_factory


async def _add_rows(*, active: bool, age_sec: float = 0) -> dict[str, Any]:
    """造一套五类任务行；active=True 时配活跃排队 job，否则没有活跃 job。

    age_sec > 0 时把 updated_at 往前拨：持久队列下恢复有宽限期，已运行超过宽限期
    的行才会被回收。
    """
    stamp = utcnow() - timedelta(seconds=age_sec) if age_sec else None
    stamp_kw: dict[str, Any] = {"updated_at": stamp} if stamp is not None else {}
    from db.jobs import JOB_DEAD, JOB_PENDING, JOB_RUNNING, QueuedJob
    from modules.teardown.models import (
        TeardownAgentMessage,
        TeardownAgentThread,
        TeardownComparison,
        TeardownItem,
        TeardownReport,
        TeardownScript,
    )

    tag = "a" if active else "o"
    ids = {
        "item": f"rec_{tag}_item0001",
        "report": f"rec_{tag}_report01",
        "compare": f"rec_{tag}_compare1",
        "script": f"rec_{tag}_script01",
        "thread": f"rec_{tag}_thread01",
        "message": f"rec_{tag}_message1",
    }
    async with get_session_factory()() as session:
        session.add(
            TeardownItem(
                id=ids["item"],
                title="恢复测试",
                playback_status="processing",
                **stamp_kw,
            )
        )
        session.add(
            TeardownReport(
                id=ids["report"],
                item_id=ids["item"],
                template_id="builtin",
                template_snapshot={},
                status="running",
                **stamp_kw,
            )
        )
        session.add(
            TeardownComparison(
                id=ids["compare"],
                left_report_id=ids["report"],
                right_report_id=ids["report"],
                status="running",
                **stamp_kw,
            )
        )
        session.add(
            TeardownScript(
                id=ids["script"],
                report_id=ids["report"],
                item_id=ids["item"],
                brief={},
                script={},
                status="running",
                **stamp_kw,
            )
        )
        session.add(TeardownAgentThread(id=ids["thread"], **stamp_kw))
        session.add(
            TeardownAgentMessage(
                id=ids["message"],
                thread_id=ids["thread"],
                turn_index=1,
                question="恢复测试",
                status="running",
                **stamp_kw,
            )
        )
        jobs: list[tuple[str, str, str]] = []
        if active:
            jobs = [
                ("teardown.analyze", JOB_RUNNING, f"teardown.analyze:{ids['report']}"),
                ("teardown.compare", JOB_PENDING, f"teardown.compare:{ids['compare']}"),
                (
                    "teardown.script",
                    JOB_RUNNING,
                    f"teardown.script:{ids['script']}:retry:abcd1234",
                ),
                (
                    "teardown.insight_agent",
                    JOB_RUNNING,
                    f"teardown.insight_agent:{ids['message']}",
                ),
                ("teardown.transcode", JOB_PENDING, f"teardown.transcode:{ids['item']}"),
            ]
        else:
            # 死信不占幂等键：队列已经判定没人再跑它，恢复应当收尾
            jobs = [("teardown.analyze", JOB_DEAD, "")]
        job_ids: list[str] = []
        for name, status, key in jobs:
            job = QueuedJob(
                name=name,
                payload="{}",
                status=status,
                idempotency_key=key or None,
                max_attempts=1,
            )
            session.add(job)
            await session.flush()
            job_ids.append(job.id)
        await session.commit()
    return {**ids, "jobs": job_ids}


async def _cleanup(ids: dict[str, Any]) -> None:
    from sqlalchemy import delete

    from db.jobs import QueuedJob
    from modules.teardown.models import (
        TeardownAgentMessage,
        TeardownAgentThread,
        TeardownComparison,
        TeardownItem,
        TeardownReport,
        TeardownScript,
    )

    async with get_session_factory()() as session:
        if ids["jobs"]:
            await session.execute(delete(QueuedJob).where(QueuedJob.id.in_(ids["jobs"])))
        await session.execute(
            delete(TeardownAgentMessage).where(TeardownAgentMessage.id == ids["message"])
        )
        await session.execute(
            delete(TeardownAgentThread).where(TeardownAgentThread.id == ids["thread"])
        )
        await session.execute(
            delete(TeardownScript).where(TeardownScript.id == ids["script"])
        )
        await session.execute(
            delete(TeardownComparison).where(TeardownComparison.id == ids["compare"])
        )
        await session.execute(
            delete(TeardownReport).where(TeardownReport.id == ids["report"])
        )
        await session.execute(delete(TeardownItem).where(TeardownItem.id == ids["item"]))
        await session.commit()


async def _statuses(ids: dict[str, Any]) -> dict[str, str]:
    from modules.teardown.models import (
        TeardownAgentMessage,
        TeardownComparison,
        TeardownItem,
        TeardownReport,
        TeardownScript,
    )

    async with get_session_factory()() as session:
        report = await session.get(TeardownReport, ids["report"])
        compare = await session.get(TeardownComparison, ids["compare"])
        script = await session.get(TeardownScript, ids["script"])
        message = await session.get(TeardownAgentMessage, ids["message"])
        item = await session.get(TeardownItem, ids["item"])
        assert report and compare and script and message and item
        return {
            "report": report.status,
            "compare": compare.status,
            "script": script.status,
            "message": message.status,
            "playback": item.playback_status,
        }


def test_db_queue_recovery_keeps_rows_with_active_jobs(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """实例 B 启动跑 recover_interrupted 时，A 正在跑（队列里还有活跃 job）的行不能动。"""
    from modules.teardown import worker

    monkeypatch.setattr(get_settings(), "queue_driver", "db")

    async def scenario() -> None:
        active = await _add_rows(active=True, age_sec=600)
        orphan = await _add_rows(active=False, age_sec=600)
        try:
            await worker.recover_interrupted()

            kept = await _statuses(active)
            assert kept == {
                "report": "running",
                "compare": "running",
                "script": "running",
                "message": "running",
                "playback": "processing",
            }, f"别的实例还在跑的任务被启动恢复判死了：{kept}"

            recovered = await _statuses(orphan)
            assert recovered == {
                "report": "failed",
                "compare": "failed",
                "script": "failed",
                "message": "failed",
                "playback": "failed",
            }, f"队列已无活跃 job 的中断行没有被收尾：{recovered}"
        finally:
            await _cleanup(active)
            await _cleanup(orphan)

    asyncio.run(scenario())


def test_periodic_sweep_recovers_after_job_dies(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """队列把 job 转死信后，周期补扫要能收尾；内存队列模式下补扫不误伤。"""
    from modules.teardown import module, worker

    assert "teardown.recover" in module.periodic, "周期补扫没有在 ModuleSpec 声明"
    assert hasattr(worker, "sweep_interrupted"), "缺少周期补扫入口 sweep_interrupted"

    settings = get_settings()
    monkeypatch.setattr(settings, "queue_driver", "db")

    async def scenario_db() -> None:
        orphan = await _add_rows(active=False, age_sec=600)
        try:
            await worker.sweep_interrupted()
            recovered = await _statuses(orphan)
            assert recovered == {
                "report": "failed",
                "compare": "failed",
                "script": "failed",
                "message": "failed",
                "playback": "failed",
            }, recovered
        finally:
            await _cleanup(orphan)

    asyncio.run(scenario_db())

    monkeypatch.setattr(settings, "queue_driver", "memory")

    async def scenario_memory() -> None:
        orphan = await _add_rows(active=False)
        try:
            await worker.sweep_interrupted()
            untouched = await _statuses(orphan)
            assert untouched == {
                "report": "running",
                "compare": "running",
                "script": "running",
                "message": "running",
                "playback": "processing",
            }, f"内存队列下周期补扫不该运行（启动恢复负责）：{untouched}"
        finally:
            await _cleanup(orphan)

    asyncio.run(scenario_memory())


async def _backdate(ids: dict[str, Any], seconds: float) -> None:
    """把一套任务行的 updated_at 拨到过去（模拟已经运行超过宽限期）。"""
    from sqlalchemy import update

    from modules.teardown.models import (
        TeardownAgentMessage,
        TeardownComparison,
        TeardownItem,
        TeardownReport,
        TeardownScript,
    )

    old = utcnow() - timedelta(seconds=seconds)
    async with get_session_factory()() as session:
        for model, key in (
            (TeardownReport, "report"),
            (TeardownComparison, "compare"),
            (TeardownScript, "script"),
            (TeardownAgentMessage, "message"),
            (TeardownItem, "item"),
        ):
            await session.execute(
                update(model).where(model.id == ids[key]).values(updated_at=old)
            )
        await session.commit()


def test_db_queue_sweep_waits_grace_for_just_created_rows(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """对比 / 洞察对话先以 running 落库、提交后才入队：刚创建的行不能被补扫判死。

    队列里暂时还没有对应 job，宽限期（RECOVER_GRACE_SEC）之内必须保持原状态；
    超过宽限期仍没有 job，才按中断残留回收。
    """
    from modules.teardown import worker

    monkeypatch.setattr(get_settings(), "queue_driver", "db")

    async def scenario() -> None:
        fresh = await _add_rows(active=False)
        try:
            await worker.sweep_interrupted()
            still_running = await _statuses(fresh)
            assert still_running == {
                "report": "running",
                "compare": "running",
                "script": "running",
                "message": "running",
                "playback": "processing",
            }, f"刚创建、job 还没入队的行被补扫误杀了：{still_running}"

            await _backdate(fresh, 600)
            await worker.sweep_interrupted()
            recovered = await _statuses(fresh)
            assert recovered == {
                "report": "failed",
                "compare": "failed",
                "script": "failed",
                "message": "failed",
                "playback": "failed",
            }, f"超过宽限期仍无活跃 job 的行没有被回收：{recovered}"
        finally:
            await _cleanup(fresh)

    asyncio.run(scenario())

"""命令行入口的冷启动行为。

**为什么要用子进程测**：这里出过的问题恰恰是「导入顺序」——`core.permissions.catalog`
是模块声明时填的，而 CLI 不走 `create_app()`。在同一个测试进程里，前面的用例早就
把模块发现跑过了，catalog 是满的，`sync-roles --prune-snapshot` 看起来完全正常；
换成一个干净的 CLI 进程，catalog 是空集，那条命令会把整张快照抹成 `[]`，
下一次启动于是把管理员手工移除的权限全部当「新增」补回来。

同一个判断在进程内永远测不出来，只能起一个真进程。
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

API_ROOT = Path(__file__).resolve().parents[1]


def _run(
    *args: str, extra_env: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    env = {**os.environ, "PYTHONIOENCODING": "utf-8", **(extra_env or {})}
    return subprocess.run(
        [sys.executable, "-m", "cli", *args],
        cwd=API_ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
        timeout=180,
        check=False,
    )


def test_prune_snapshot_in_a_cold_process_keeps_the_catalog() -> None:
    """`--prune-snapshot --dry-run` 在干净进程里不得报出「移除 N 个权限点」。

    用 dry-run 是因为：这条用例要验的是**读到的目录对不对**，不是写库；
    真跑一次会在测试库上与父进程抢写锁，收益还不大。
    """
    result = _run("sync-roles", "--prune-snapshot", "--dry-run")

    assert result.returncode == 0, result.stderr
    assert "Traceback" not in result.stderr, result.stderr
    assert "快照移除" not in result.stdout, (
        "CLI 里权限目录是空的：`sync-roles` 忘了先 `discover_modules()`，"
        "`--prune-snapshot` 会把整张快照抹掉。输出：\n" + result.stdout + result.stderr
    )
    # 目录真被读到了才会有这句（或者有「+权限点」）
    assert "内置角色已是最新" in result.stdout or "快照补入" in result.stdout


def test_meta_command_lists_keys() -> None:
    """`app meta` 是 `app_meta` 的读入口，至少得能读到权限目录快照。"""
    result = _run("meta")

    assert result.returncode == 0, result.stderr
    assert "permissions.catalog" in result.stdout
    assert "v" in result.stdout, "没有打印版本号"


def test_meta_command_shows_history_for_a_key() -> None:
    """传键时打轨迹：谁、第几版、一句话摘要。"""
    result = _run("meta", "permissions.catalog")

    assert result.returncode == 0, result.stderr
    assert "permissions.catalog" in result.stdout
    assert "最近写入" in result.stdout or "不存在" in result.stdout

# --------------------------------------------------------------------------- #
# app jobs：队列的可读入口（死信看得到、能重投、删不掉不该删的）
# --------------------------------------------------------------------------- #
async def _seed_job(status: str, name: str) -> str:
    """按指定状态塞一行队列记录。字段走 ORM 默认值，免得手写一长串列。"""
    from db.base import utcnow
    from db.jobs import QueuedJob
    from db.session import get_session_factory

    job_id = f"cli-{status}-{name}"
    async with get_session_factory()() as session:
        session.add(
            QueuedJob(
                id=job_id,
                name=name,
                payload="{}",
                status=status,
                run_at=utcnow(),
                attempts=3,
                max_attempts=3,
                last_error="重试次数用尽" if status == "dead" else "",
            )
        )
        await session.commit()
    return job_id


async def _forget_job(job_id: str) -> None:
    from sqlalchemy import delete

    from db.jobs import QueuedJob
    from db.session import get_session_factory

    async with get_session_factory()() as session:
        await session.execute(delete(QueuedJob).where(QueuedJob.id == job_id))
        await session.commit()


def test_jobs_lists_and_redrives_a_dead_letter() -> None:
    """死信原来只能看一个数字，要处理只能自己写 SQL——这条命令替掉那次手写。"""
    import asyncio

    job_id = asyncio.run(_seed_job("dead", "cli.dead"))
    try:
        listed = _run("jobs", "--state", "dead", "--json", extra_env={"QUEUE_DRIVER": "db"})
        assert listed.returncode == 0, listed.stderr
        assert job_id in listed.stdout, "死信没出现在列表里：" + listed.stdout
        assert "重试次数用尽" in listed.stdout, "死信没带出错原因"

        done = _run("jobs", "--redrive", job_id, extra_env={"QUEUE_DRIVER": "db"})
        assert done.returncode == 0, done.stderr
        assert "attempts 归零" in done.stdout

        still_dead = _run("jobs", "--state", "dead", "--json", extra_env={"QUEUE_DRIVER": "db"})
        assert job_id not in still_dead.stdout
        pending = _run("jobs", "--state", "pending", "--json", extra_env={"QUEUE_DRIVER": "db"})
        assert job_id in pending.stdout, "重投后没回到 pending"
    finally:
        asyncio.run(_forget_job(job_id))


# --------------------------------------------------------------------------- #
# migrate-storage 的「剥旧地址」：只碰候选行、分批提交
# --------------------------------------------------------------------------- #
@pytest.fixture()
def isolated_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """一个**独立**的库。

    剥地址是**改数据**的命令，跑在共享的测试库上会把别的用例的种子数据改掉
    （那些用例断言的还是老地址）——所以这里换成自己的库。
    """
    import asyncio

    from core.config import reload_settings
    from db import session as db_session

    db_file = tmp_path / "app.db"
    monkeypatch.setenv("DB_URL", f"sqlite+aiosqlite:///{db_file.as_posix()}")
    reload_settings()
    db_session.reset_state_for_tests()
    try:
        yield db_file
    finally:
        asyncio.run(db_session.dispose_engine())
        reload_settings()
        db_session.reset_state_for_tests()


class _LocalLikeStorage:
    """只提供 `url_for`：剥地址只用到它。"""

    def url_for(self, key: str) -> str:
        return "/static/"


def test_strip_legacy_urls_only_reads_candidate_rows(isolated_db: Path) -> None:
    """迁移只该碰「带本服务前缀」的行，而且要分批。

    早先的写法是整表 `select(table)` 读进内存再逐行改：大库上内存随行数线性涨，
    每行一次往返。这里插一批**不带前缀**的用户当尺子 —— 扫过的行数必须等于
    候选行数，而不是整表行数。
    """
    import asyncio
    import uuid

    from sqlalchemy import func, select

    from cli import _strip_legacy_urls
    from db import session as db_session
    from modules.identity.models import User

    async def scenario() -> tuple[int, int, list[str | None], int]:
        await db_session.init_db()
        async with db_session.get_session_factory()() as session:
            for _ in range(40):
                session.add(User(username=f"bulk-{uuid.uuid4().hex}", password_hash="x"))
            session.add(
                User(
                    username="legacy-1",
                    password_hash="x",
                    avatar_url="/static/avatars/a.png",
                )
            )
            session.add(
                User(
                    username="legacy-2",
                    password_hash="x",
                    avatar_url="/static/avatars/b.png",
                )
            )
            await session.commit()

        # batch_size=1：两行候选 → 两批，每批一次事务
        rewritten, scanned = await _strip_legacy_urls(_LocalLikeStorage(), batch_size=1)

        async with db_session.get_session_factory()() as session:
            rows = (
                await session.execute(
                    select(User).where(User.username.in_(["legacy-1", "legacy-2"]))
                )
            ).scalars().all()
            bulk = int(
                await session.scalar(
                    select(func.count()).select_from(User).where(User.username.like("bulk-%"))
                )
                or 0
            )
            return rewritten, scanned, sorted(row.avatar_url or "" for row in rows), bulk

    rewritten, scanned, avatars, bulk = asyncio.run(scenario())

    assert avatars == ["avatars/a.png", "avatars/b.png"], avatars
    assert scanned == 2, f"只该扫候选行（2 行），不该把整表读进来：{scanned}"
    assert rewritten == 2
    assert bulk == 40, "不带前缀的行不该被改动"


def test_strip_legacy_urls_is_idempotent(isolated_db: Path) -> None:
    """重跑是安全的：已剥掉的地址不再匹配前缀，不会被二次处理。"""
    import asyncio
    import uuid

    from cli import _strip_legacy_urls
    from db import session as db_session
    from modules.identity.models import User

    async def scenario() -> tuple[int, int, int]:
        await db_session.init_db()
        async with db_session.get_session_factory()() as session:
            session.add(
                User(
                    username=f"legacy-{uuid.uuid4().hex}",
                    password_hash="x",
                    avatar_url="/static/avatars/a.png",
                )
            )
            await session.commit()

        first = await _strip_legacy_urls(_LocalLikeStorage())
        second = await _strip_legacy_urls(_LocalLikeStorage())
        return first[0], first[1], second[0]

    first_rewritten, first_scanned, second_rewritten = asyncio.run(scenario())

    assert first_rewritten == 1 and first_scanned == 1
    assert second_rewritten == 0, "重跑又改了一遍"


# --------------------------------------------------------------------------- #
# 命令注册：撞名必须硬失败
# --------------------------------------------------------------------------- #
def _conflicting_spec() -> object:
    """一个会顶掉框架命令的假模块。"""

    class _Spec:
        name = "demo"

        @staticmethod
        def cli(sub: object) -> None:
            import argparse

            # 顶掉框架命令（`backup` 是「出事时才跑」的那类）
            sub.choices["backup"] = argparse.ArgumentParser(prog="backup")  # type: ignore[attr-defined]

    return _Spec()


def test_colliding_command_name_fails_loudly(monkeypatch: object) -> None:
    """模块的命令名撞上框架命令 → 必须抛错，不能静默吞掉。

    之前撞名检查与「注册失败」共用一个 `except Exception`：框架命令被还原（对），
    但模块那条命令静默消失、退出码还是 0 —— CI 不会红，
    而被顶掉的 `backup` / `restore` 只有出事时才会有人用到。
    """
    import argparse

    import pytest

    import cli as cli_mod
    from core.exceptions import RegistryError

    monkeypatch.setattr("api.discovery.active_modules", lambda: [_conflicting_spec()])  # type: ignore[attr-defined]

    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers()
    original = sub.add_parser("backup")

    with pytest.raises(RegistryError):
        cli_mod._register_module_commands(sub)

    assert sub.choices["backup"] is original, "被顶掉的框架命令必须还原"


def test_main_exits_non_zero_on_command_name_collision(monkeypatch: object) -> None:
    """撞名时 CLI 要以非零退出码结束（能被 CI 看见），而不是打印一行然后当成功。"""

    import cli as cli_mod

    monkeypatch.setattr("api.discovery.active_modules", lambda: [_conflicting_spec()])  # type: ignore[attr-defined]

    assert cli_mod.main(["meta"]) == 2


def test_jobs_refuses_to_redrive_an_inflight_job() -> None:
    """在途任务不能被「重投」：那等于人手伸进 worker 的状态机，让它被执行两遍。"""
    import asyncio

    job_id = asyncio.run(_seed_job("pending", "cli.pending"))
    try:
        result = _run("jobs", "--redrive", job_id, extra_env={"QUEUE_DRIVER": "db"})
        assert result.returncode == 1
        assert "不需要重投" in result.stdout
    finally:
        asyncio.run(_forget_job(job_id))


def test_jobs_refuses_to_drop_a_running_job() -> None:
    """`running` 可能是别的实例正在干的活，删了那个 worker 不会知道。"""
    import asyncio

    job_id = asyncio.run(_seed_job("running", "cli.running"))
    try:
        no_force = _run("jobs", "--drop", job_id, extra_env={"QUEUE_DRIVER": "db"})
        assert no_force.returncode == 1
        assert "--force" in no_force.stdout

        forced = _run("jobs", "--drop", job_id, "--force", extra_env={"QUEUE_DRIVER": "db"})
        assert forced.returncode == 1, "running 行被删掉了：" + forced.stdout
        assert "拒绝删除" in forced.stdout
    finally:
        asyncio.run(_forget_job(job_id))


async def test_drop_job_does_not_delete_a_job_claimed_after_the_check() -> None:
    """查状态与删除之间被领取为 running 的队列行，--drop 不能再删掉它（审查 P2-6）。"""
    from sqlalchemy import update

    import cli as cli_mod
    from db.jobs import JOB_PENDING, JOB_RUNNING, QueuedJob
    from db.session import get_session_factory

    job_id = await _seed_job(JOB_PENDING, "cli.race")
    try:

        class _ClaimRaceSession:
            def __init__(self, inner: Any) -> None:
                self.inner = inner
                self.claimed = False

            async def get(self, model: Any, ident: Any) -> Any:
                row = await self.inner.get(model, ident)
                if ident == job_id and not self.claimed:
                    self.claimed = True
                    async with get_session_factory()() as other:
                        await other.execute(
                            update(QueuedJob)
                            .where(QueuedJob.id == job_id)
                            .values(status=JOB_RUNNING, lease_token="claimed")
                        )
                        await other.commit()
                return row

            def __getattr__(self, name: str) -> Any:
                return getattr(self.inner, name)

        async with get_session_factory()() as session:
            with pytest.raises(SystemExit) as stopped:
                await cli_mod._drop_job(_ClaimRaceSession(session), job_id, force=True)
            assert stopped.value.code == 1
        async with get_session_factory()() as check:
            row = await check.get(QueuedJob, job_id)
            assert row is not None, "竞态窗口里刚被领取为 running 的队列行被删了"
            assert row.status == JOB_RUNNING
    finally:
        await _forget_job(job_id)


async def test_redrive_does_not_reset_a_job_claimed_after_the_check() -> None:
    """查状态与重投之间被领取为 running 的队列行，--redrive 不能重置为 pending（审查 P2-14）。"""
    from sqlalchemy import update

    import cli as cli_mod
    from db.jobs import JOB_DEAD, JOB_RUNNING, QueuedJob
    from db.session import get_session_factory

    job_id = await _seed_job(JOB_DEAD, "cli.redrive-race")
    try:

        class _RaceSession:
            def __init__(self, inner: Any) -> None:
                self.inner = inner
                self.claimed = False

            async def get(self, model: Any, ident: Any) -> Any:
                row = await self.inner.get(model, ident)
                if ident == job_id and not self.claimed:
                    self.claimed = True
                    async with get_session_factory()() as other:
                        await other.execute(
                            update(QueuedJob)
                            .where(QueuedJob.id == job_id)
                            .values(status=JOB_RUNNING, lease_token="worker-lease", attempts=1)
                        )
                        await other.commit()
                return row

            def __getattr__(self, name: str) -> Any:
                return getattr(self.inner, name)

        async with get_session_factory()() as session:
            with pytest.raises(SystemExit) as stopped:
                await cli_mod._redrive_job(_RaceSession(session), job_id)
            assert stopped.value.code == 1
        async with get_session_factory()() as check:
            row = await check.get(QueuedJob, job_id)
            assert row is not None
            assert row.status == JOB_RUNNING, "正在跑的队列行被重投重置成 pending 了"
            assert row.lease_token == "worker-lease"
            assert row.attempts == 1
    finally:
        await _forget_job(job_id)


def test_jobs_explains_the_memory_driver() -> None:
    """内存驱动没有可查的队列——要说清楚「为什么查不到」，而不是打印一张空表。"""
    result = _run("jobs", extra_env={"QUEUE_DRIVER": "memory"})
    assert result.returncode == 2
    assert "内存" in result.stdout

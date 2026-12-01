"""数据库会话与引擎管理。

- 引擎按需惰性创建，测试可注入内存库
- `get_session` 作为 FastAPI 依赖，异常自动回滚
- 开发环境自动建表；生产请用 Alembic 迁移
"""

from __future__ import annotations

import os
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import NullPool

from core.config import get_settings
from core.logging import get_logger
from db.base import Base

logger = get_logger(__name__)

_engine: AsyncEngine | None = None
_session_factory: async_sessionmaker[AsyncSession] | None = None


def _is_memory_sqlite(url: str) -> bool:
    """内存库用的是 `StaticPool`（一个连接、永不归还），传池参数会直接 TypeError。

    文件库不是：SQLAlchemy 2.0 的 aiosqlite 文件库默认就是 `AsyncAdaptedQueuePool`。
    早先这里按「sqlite 一律不支持连接池参数」处理，于是开发库悄悄用了
    `pool_size=5 / pool_timeout=30` 的默认值，和线上的池行为完全不是一回事——
    池耗尽这种故障因此只能在线上第一次遇到。
    """
    return ":memory:" in url or url.rstrip("/") == "sqlite+aiosqlite:"


def _engine_kwargs() -> dict[str, Any]:
    settings = get_settings()
    kwargs: dict[str, Any] = {"echo": settings.db_echo, "future": True}
    if settings.is_sqlite:
        kwargs["connect_args"] = {
            "check_same_thread": False,
            "timeout": settings.db_sqlite_busy_timeout_sec,
        }
        if not _is_memory_sqlite(settings.db_url) and ":///" in settings.db_url:
            rel = settings.db_url.split("///", 1)[1]
            db_path = Path(rel)
            if not db_path.is_absolute():
                db_path = Path.cwd() / db_path
            db_path.parent.mkdir(parents=True, exist_ok=True)
    if settings.db_null_pool:
        # 测试会在 TestClient 与多个 asyncio.run 之间来回切事件循环；
        # asyncpg 连接不能跨循环复用，用 NullPool 让每次取连接都新建。
        kwargs["poolclass"] = NullPool
    elif not (settings.is_sqlite and _is_memory_sqlite(settings.db_url)):
        # 池参数对所有 QueuePool 都成立，不分方言：sqlite 文件库同样会因为
        # 「一个慢请求占着连接」把后续请求一起拖住。
        kwargs["pool_size"] = settings.db_pool_size
        kwargs["max_overflow"] = settings.db_max_overflow
        kwargs["pool_timeout"] = settings.db_pool_timeout
        kwargs["pool_recycle"] = settings.db_pool_recycle
        kwargs["pool_pre_ping"] = True
    if not settings.is_sqlite and settings.db_statement_timeout_ms > 0:
        # 服务端超时只能在连接建立时下发，所以走 `server_settings`（PG 的启动参数）。
        # 客户端侧没有等价物：`asyncio.wait_for` 不取消已在服务端执行的语句，
        # 那条连接照样被占着——这正是我们要防的。
        kwargs["connect_args"] = {
            "server_settings": {
                "statement_timeout": str(settings.db_statement_timeout_ms),
            }
        }
    return kwargs


def get_engine() -> AsyncEngine:
    global _engine
    if _engine is None:
        settings = get_settings()
        _engine = create_async_engine(settings.db_url, **_engine_kwargs())
        # 用 SQLAlchemy 自己的渲染，而不是 `split("///")[0]`：后者只对 sqlite
        # （`scheme:///path`）有效，PG 的 `scheme://user:pass@host` 没有三个斜杠，
        # split 找不到分隔符就返回原串 —— 启动日志里就是含密码的完整 DSN。
        logger.info(
            "数据库引擎已创建: %s",
            make_url(settings.db_url).render_as_string(hide_password=True),
        )
    return _engine


def get_session_factory() -> async_sessionmaker[AsyncSession]:
    global _session_factory
    if _session_factory is None:
        _session_factory = async_sessionmaker(
            bind=get_engine(),
            class_=AsyncSession,
            expire_on_commit=False,
            autoflush=False,
        )
    return _session_factory


async def get_session() -> AsyncIterator[AsyncSession]:
    """FastAPI 依赖：一次请求一个 session。

    提交由 service 层显式控制（避免隐式事务边界），异常时依赖负责回滚。
    """
    factory = get_session_factory()
    async with factory() as session:
        try:
            yield session
        except Exception:
            await session.rollback()
            raise


async def init_db(*, drop: bool = False, force: bool = False) -> None:
    """按 ORM 元数据建表。**只在没被迁移管过的库上做。**

    历史上这里无条件 `create_all`，于是同一个库被两条建表路径同时管：
    ORM 抢先建出迁移链里还没有的表 → `alembic_version` 落后 → 之后
    `alembic upgrade head` 在 `create_table` 处撞 `DuplicateTableError`，
    整条迁移链卡死，而卡住的位置离「当初是谁建的这张表」十万八千里。

    现在按 `db.migrations.plan_schema_bootstrap()` 的判据分流：

    - 库里有 `alembic_version` → 归 Alembic 管，**不建表**。这时正确的动作
      是跑迁移（由调用方决定），而不是让 ORM 建表——那正是把偏差造出来的动作。
    - 库里没有 `alembic_version` → 从未被迁移管过（测试库、一次性开发库），
      按 ORM 建表。

    `force=True` 跳过判据（`app init-db` 这条显式命令用）——用户明确要求
    「按 ORM 建表」时不该被静默跳过；但跳过之后这个库就归 ORM 管了，
    混着来的后果由调用方自己负责。

    `drop=True` 同样无视判据：删表是不可逆操作，调用方既然点名了就照做。
    """
    from db import registry
    from db.migrations import SchemaAction, plan_schema_bootstrap

    registry.load_all_models()

    engine = get_engine()
    if not force and not drop:
        plan = await plan_schema_bootstrap(engine)
        if plan.action != SchemaAction.CREATE_ALL:
            logger.info("跳过 ORM 建表：%s", plan.reason)
            return

    async with engine.begin() as conn:
        if drop:
            await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    logger.info("数据表已就绪（%d 张）", len(Base.metadata.tables))


async def dispose_engine() -> None:
    global _engine, _session_factory
    if _engine is not None:
        await _engine.dispose()
        _engine = None
        _session_factory = None


def reset_state_for_tests() -> None:
    """仅测试使用：清空全局单例，便于切换数据库 URL。"""
    global _engine, _session_factory
    _engine = None
    _session_factory = None
    os.environ.pop("SQL_ECHO", None)

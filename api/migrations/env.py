"""Alembic 环境配置。

数据库地址与模型元数据全部从应用配置读取，避免 alembic.ini 与 .env 两处维护。
"""

from __future__ import annotations

import asyncio
from logging.config import fileConfig

from alembic import context
from sqlalchemy import pool
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import async_engine_from_config

from core.config import get_settings
from db import registry
from db.base import Base

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name, disable_existing_loggers=False)

settings = get_settings()
# configparser 会把 % 当插值语法：URL 编码后的密码（%40、%2B…）必须先转义成 %%
config.set_main_option("sqlalchemy.url", settings.db_url.replace("%", "%%"))

# 自动扫描所有模块的 ORM 实体，新增模块无需修改迁移配置
registry.load_all_models()
target_metadata = Base.metadata


#: 只在 PG 且 pg_trgm 可用时按条件创建的表达式索引：没写进 ORM 元数据，
#: 否则 PG 上的 `alembic check` 会把它当成多余索引要求删除。
_CONDITIONAL_INDEXES = {"ix_teardown_items_search_trgm"}


def _include_object(
    object_: object, name: str | None, type_: str, reflected: bool, compare_to: object
) -> bool:
    return not (type_ == "index" and reflected and name in _CONDITIONAL_INDEXES)


def run_migrations_offline() -> None:
    context.configure(
        url=settings.db_url,
        target_metadata=target_metadata,
        literal_binds=True,
        compare_type=True,
        include_object=_include_object,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection: Connection) -> None:
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        compare_type=True,
        include_object=_include_object,
        render_as_batch=settings.is_sqlite,  # sqlite 缺 ALTER TABLE，需批量重建
    )
    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    connectable = async_engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    async with connectable.connect() as connection:
        await connection.run_sync(do_run_migrations)
    await connectable.dispose()


def run_migrations_online() -> None:
    asyncio.run(run_async_migrations())


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()

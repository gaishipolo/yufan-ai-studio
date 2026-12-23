"""内置词表与默认模板的幂等写入。

`bootstrap` 在应用启动期（任何实例）执行；`seed_defaults` 供 `app seed` 复位后重灌。
两处都只补缺失的行，不覆盖已有行的改名/排序/启停；唯一例外：内置模板是只读的，
代码模板的 revision 比库里新时，按 revision 原地升级 spec（只影响之后新建的报告，
历史报告继续使用各自保存的 template_snapshot）。
"""

from __future__ import annotations

import copy
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from db.session import get_session_factory
from modules.teardown.builtin import TAG_GROUPS, TAGS, TEMPLATES
from modules.teardown.models import TeardownTag, TeardownTagGroup, TeardownTemplate


async def ensure_builtin(session: AsyncSession) -> int:
    added = 0

    existing_groups = set(await session.scalars(select(TeardownTagGroup.id)))
    for row in TAG_GROUPS:
        if row["id"] in existing_groups:
            continue
        session.add(TeardownTagGroup(**row))
        added += 1
    existing_tags = set(await session.scalars(select(TeardownTag.id)))
    for row in TAGS:
        if row["id"] in existing_tags:
            continue
        session.add(TeardownTag(**row))
        added += 1
    existing_templates = {
        row.id: row for row in await session.scalars(select(TeardownTemplate))
    }
    for row in TEMPLATES:
        current = existing_templates.get(row["id"])
        if current is None:
            payload = copy.deepcopy(row)
            session.add(TeardownTemplate(**payload))
            added += 1
            continue
        if (
            current.built_in
            and row.get("built_in")
            and int(current.revision or 0) < int(row.get("revision") or 1)
        ):
            current.name = row["name"]
            current.description = row["description"]
            current.spec = copy.deepcopy(row["spec"])
            current.revision = int(row["revision"])
    return added


async def bootstrap() -> None:
    async with get_session_factory()() as session:
        await ensure_builtin(session)
        await session.commit()


async def seed_defaults(session: AsyncSession, _context: object) -> int:
    added = await ensure_builtin(session)
    await session.commit()
    return added


def builtin_spec_copy(spec: dict[str, Any]) -> dict[str, Any]:
    return copy.deepcopy(spec)

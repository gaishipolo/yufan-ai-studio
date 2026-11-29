"""`template-catalog` 端口实现：任务受理期校验模板 key 与版本。"""

from __future__ import annotations

from sqlalchemy import select

from core.ports.template_catalog import TemplateInfo
from db.session import get_session_factory
from modules.template_pack.models import TemplateSpec as SpecRow


class SpecTemplateCatalog:
    async def resolve(self, key: str, version: int | None) -> TemplateInfo | None:
        async with get_session_factory()() as session:
            row = await session.scalar(
                select(SpecRow).where(
                    SpecRow.spec_key == key,
                    SpecRow.deleted_at.is_(None),
                )
            )
            if row is None or row.current_version <= 0:
                return None
            chosen = row.current_version if version is None else version
            if chosen <= 0 or chosen > row.current_version:
                return None
            return TemplateInfo(version=chosen, name=row.name)


TEMPLATE_CATALOG = SpecTemplateCatalog()

"""`template-directory` 端口实现：按首次公开发布时间查模板规格（含作者名）。"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import select

from core.ports.org_directory import user_names
from core.ports.template_directory import PublishedTemplate
from db.session import get_session_factory
from modules.template_pack.models import TemplateSpec as SpecRow


class SpecTemplateDirectory:
    """看板「封装」页签的只读目录。

    只返回看板展示需要的元数据（key / 名称 / 作者 / 状态 / 版本 / 首发时间），
    不返回草稿正文与提示词——管理员看的是统计，不是别人的草稿内容。

    没配组织目录（identity 模块未加载）时作者名退化为空串，作者 id 仍可用。
    """

    async def published_between(
        self, start: datetime, end: datetime
    ) -> list[PublishedTemplate]:
        async with get_session_factory()() as session:
            rows = list(
                (
                    await session.scalars(
                        select(SpecRow)
                        .where(
                            SpecRow.deleted_at.is_(None),
                            SpecRow.first_published_at.is_not(None),
                            SpecRow.first_published_at >= start,
                            SpecRow.first_published_at <= end,
                        )
                        .order_by(SpecRow.first_published_at.asc(), SpecRow.spec_key.asc())
                    )
                ).all()
            )
            names = await user_names(session, [row.owner_id for row in rows])
        return [
            PublishedTemplate(
                template_key=row.spec_key,
                name=row.name,
                owner_id=row.owner_id,
                owner_name=names.get(row.owner_id, ""),
                status=row.status,
                current_version=row.current_version,
                first_published_at=row.first_published_at,
            )
            for row in rows
            if row.first_published_at is not None
        ]


TEMPLATE_DIRECTORY = SpecTemplateDirectory()

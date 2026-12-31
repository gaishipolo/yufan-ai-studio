"""飞书通讯录查询与用户飞书绑定端口实现。

- `list_departments` / `search_directory`：给「用户与权限」页的飞书账号选择器用
  （部门树 + 关键字搜索）；数据来自 `infra.feishu.directory_snapshot` 的进程内缓存。
- `IdentityUserFeishuDirectory`：`core.ports.user_feishu` 的实现
  （inbox 加急通道按 user_id 查 open_id）。
"""

from __future__ import annotations

from collections.abc import Sequence

from sqlalchemy import select

from core.exceptions import UpstreamError
from core.logging import get_logger
from core.response import Page, PageParams
from infra import feishu
from infra.feishu import FeishuContact, FeishuDirectory
from modules.identity.schema import (
    FeishuDepartmentOut,
    FeishuDepartmentsOut,
    FeishuUserOut,
)

logger = get_logger(__name__)


class IdentityUserFeishuDirectory:
    """`core.ports.user_feishu.UserFeishuDirectory` 的身份模块实现。"""

    async def open_ids_for(self, user_ids: Sequence[str]) -> dict[str, str]:
        ids = [uid for uid in dict.fromkeys(user_ids) if uid]
        if not ids:
            return {}
        # 局部 import：与 account_status 同款，避免包初始化期循环
        from db.session import get_session_factory
        from modules.identity.models import User

        async with get_session_factory()() as session:
            rows = (
                await session.execute(
                    select(User.id, User.feishu_open_id).where(
                        User.id.in_(ids), User.feishu_open_id.is_not(None)
                    )
                )
            ).all()
        return {str(user_id): str(open_id) for user_id, open_id in rows if open_id}


async def _snapshot(*, refresh: bool) -> FeishuDirectory:
    try:
        return await feishu.directory_snapshot(force=refresh)
    except feishu.FeishuError as exc:
        logger.warning("飞书通讯录获取失败：%s", exc)
        raise UpstreamError(str(exc)) from exc
    except Exception as exc:  # noqa: BLE001 - 网络/解析错误同样收敛成 502
        logger.warning("飞书通讯录请求失败：%s", exc)
        raise UpstreamError("飞书通讯录接口暂不可用，请稍后再试") from exc


async def list_departments(*, refresh: bool = False) -> FeishuDepartmentsOut:
    snapshot = await _snapshot(refresh=refresh)
    return FeishuDepartmentsOut(
        items=[
            FeishuDepartmentOut(
                department_id=item.department_id,
                name=item.name,
                parent_id=item.parent_id,
            )
            for item in snapshot.departments
        ]
    )


def _descendant_ids(departments: Sequence[FeishuDepartmentOut], root_id: str) -> set[str]:
    children: dict[str | None, list[str]] = {}
    for dept in departments:
        children.setdefault(dept.parent_id, []).append(dept.department_id)
    seen = {root_id}
    stack = [root_id]
    while stack:
        current = stack.pop()
        for child in children.get(current, ()):
            if child not in seen:
                seen.add(child)
                stack.append(child)
    return seen


def _matches(contact: FeishuContact, keyword: str) -> bool:
    needle = keyword.strip().lower()
    if not needle:
        return True
    haystack = " ".join(
        part
        for part in (
            contact.name,
            contact.email or "",
            contact.mobile or "",
            contact.open_id,
        )
        if part
    ).lower()
    return needle in haystack


async def search_directory(
    *,
    keyword: str = "",
    department_id: str | None = None,
    page: PageParams,
    refresh: bool = False,
) -> Page[FeishuUserOut]:
    snapshot = await _snapshot(refresh=refresh)
    allowed: set[str] | None = None
    if department_id:
        departments = [
            FeishuDepartmentOut(
                department_id=item.department_id,
                name=item.name,
                parent_id=item.parent_id,
            )
            for item in snapshot.departments
        ]
        allowed = _descendant_ids(departments, department_id)
    matched = [
        contact
        for contact in snapshot.users
        if _matches(contact, keyword)
        and (allowed is None or bool(allowed.intersection(contact.department_ids)))
    ]
    matched.sort(key=lambda item: (item.name, item.open_id))
    total = len(matched)
    start = page.offset
    items = [
        FeishuUserOut(
            open_id=item.open_id,
            name=item.name,
            email=item.email,
            mobile=item.mobile,
            department_ids=list(item.department_ids),
        )
        for item in matched[start : start + page.limit]
    ]
    return Page.create(items, total, page)

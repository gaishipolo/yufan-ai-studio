"""脚本库（编导成稿）服务：列表筛选排序、增改、复制改写（ADR-0030）。

与翻拍片单的 `teardown_scripts` 分开：那是「报告镜头 ≤15 秒复刻」；这里是编导
自己写的整条脚本，带审核状态、批注（03）、派发（05）与脚本级效果（02）。
"""

from __future__ import annotations

from typing import Any, Literal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from core.context import CurrentUser
from core.exceptions import BadRequest, Forbidden, NotFound
from core.ports.org_directory import user_names
from db.base import utcnow
from modules.teardown.models import TeardownCreativeScript, TeardownScriptVideo
from modules.teardown.script_library_schema import (
    CreativeScriptBodyIn,
    CreativeScriptCreateIn,
    CreativeScriptListOut,
    CreativeScriptOut,
    CreativeScriptUpdateIn,
)

STATUSES: tuple[str, ...] = ("draft", "pending_review", "changes_requested", "approved")
SORTS: tuple[str, ...] = ("fix", "time")
DEFAULT_TITLE = "未命名脚本"


def _body_json(body: CreativeScriptBodyIn) -> dict[str, Any]:
    """落库用 camelCase JSON（与前端契约同形），不拆列。"""
    return {"shots": [shot.model_dump(by_alias=True) for shot in body.shots]}


def _clean_title(value: str | None) -> str:
    return (value or "").strip()[:160] or DEFAULT_TITLE


async def _video_counts(session: AsyncSession, script_ids: list[str]) -> dict[str, int]:
    if not script_ids:
        return {}
    rows = await session.execute(
        select(TeardownScriptVideo.script_id, func.count())
        .where(TeardownScriptVideo.script_id.in_(script_ids))
        .group_by(TeardownScriptVideo.script_id)
    )
    return {str(sid): int(count) for sid, count in rows.all()}


def _matches(row: TeardownCreativeScript, keyword: str) -> bool:
    """搜索命中：标题或任一分镜的段落 / 说话人 / 台词 / 画面。"""
    if keyword in (row.title or "").lower():
        return True
    shots = (row.body or {}).get("shots", []) if isinstance(row.body, dict) else []
    for shot in shots:
        if not isinstance(shot, dict):
            continue
        text = " ".join(
            str(shot.get(key) or "")
            for key in ("segment", "speaker", "voiceover", "visualPrompt")
        )
        if keyword in text.lower():
            return True
    return False


async def _out(session: AsyncSession, row: TeardownCreativeScript) -> CreativeScriptOut:
    names = await user_names(session, [row.owner_id]) if row.owner_id else {}
    counts = await _video_counts(session, [row.id])
    return CreativeScriptOut(
        id=row.id,
        owner_id=row.owner_id,
        owner_name=names.get(row.owner_id, ""),
        title=row.title,
        category=row.category,
        body=CreativeScriptBodyIn.model_validate(row.body or {}),
        status=row.status,  # type: ignore[arg-type]
        references=row.references or [],
        video_count=counts.get(row.id, 0),
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


async def list_scripts(
    session: AsyncSession,
    actor: CurrentUser,
    *,
    status: str = "",
    scope: Literal["all", "mine"] = "all",
    has_videos: bool | None = None,
    q: str = "",
    sort: str = "fix",
    page: int = 1,
    page_size: int = 20,
) -> CreativeScriptListOut:
    """列表：默认「需改优先」，其次最近更新；支持状态 / 我的 / 有无结果 / 搜标题或台词。"""
    if status and status not in STATUSES:
        raise BadRequest(f"未知的脚本状态：{status}")
    if sort not in SORTS:
        raise BadRequest(f"不支持的排序：{sort}")
    stmt = select(TeardownCreativeScript)
    if status:
        stmt = stmt.where(TeardownCreativeScript.status == status)
    if scope == "mine":
        stmt = stmt.where(TeardownCreativeScript.owner_id == actor.id)
    if has_videos is not None:
        exists = (
            select(TeardownScriptVideo.script_id)
            .where(TeardownScriptVideo.script_id == TeardownCreativeScript.id)
            .exists()
        )
        stmt = stmt.where(exists if has_videos else ~exists)
    if sort == "fix":
        stmt = stmt.order_by(
            (TeardownCreativeScript.status == "changes_requested").desc(),
            TeardownCreativeScript.updated_at.desc(),
            TeardownCreativeScript.id.desc(),
        )
    else:
        stmt = stmt.order_by(
            TeardownCreativeScript.updated_at.desc(), TeardownCreativeScript.id.desc()
        )
    rows = list(await session.scalars(stmt))
    # 搜标题或台词：body 是 JSON 列，SQLite 里中文按 \uXXXX 转义存，SQL ILIKE 搜不到；
    # 统一在 Python 里按标题 + 分镜文本过滤（脚本库量级小，可接受）。
    keyword = q.strip().lower()
    if keyword:
        rows = [r for r in rows if _matches(r, keyword)]
    total = len(rows)
    page = max(1, page)
    page_size = min(max(1, page_size), 100)
    rows = rows[(page - 1) * page_size : page * page_size]
    names = await user_names(session, [r.owner_id for r in rows]) if rows else {}
    counts = await _video_counts(session, [r.id for r in rows])
    items = [
        CreativeScriptOut(
            id=r.id,
            owner_id=r.owner_id,
            owner_name=names.get(r.owner_id, ""),
            title=r.title,
            category=r.category,
            body=CreativeScriptBodyIn.model_validate(r.body or {}),
            status=r.status,  # type: ignore[arg-type]
            references=r.references or [],
            video_count=counts.get(r.id, 0),
            created_at=r.created_at,
            updated_at=r.updated_at,
        )
        for r in rows
    ]
    return CreativeScriptListOut(items=items, total=total)


async def get_script(session: AsyncSession, actor: CurrentUser, script_id: str) -> CreativeScriptOut:
    row = await session.get(TeardownCreativeScript, script_id)
    if row is None:
        raise NotFound(f"脚本不存在：{script_id}")
    return await _out(session, row)


async def create_script(
    session: AsyncSession, actor: CurrentUser, payload: CreativeScriptCreateIn
) -> CreativeScriptOut:
    row = TeardownCreativeScript(
        owner_id=actor.id,
        title=_clean_title(payload.title),
        category=(payload.category or "").strip()[:40],
        body=_body_json(payload.body),
        status="draft",
        references=[ref.model_dump(by_alias=True) for ref in payload.references],
    )
    session.add(row)
    await session.flush()
    out = await _out(session, row)
    await session.commit()
    return out


async def update_script(
    session: AsyncSession, actor: CurrentUser, script_id: str, payload: CreativeScriptUpdateIn
) -> CreativeScriptOut:
    row = await session.get(TeardownCreativeScript, script_id)
    if row is None:
        raise NotFound(f"脚本不存在：{script_id}")
    if row.owner_id != actor.id:
        raise Forbidden("只能编辑自己的脚本")
    fields = payload.model_fields_set
    if "title" in fields and payload.title is not None:
        row.title = _clean_title(payload.title)
    if "category" in fields and payload.category is not None:
        row.category = payload.category.strip()[:40]
    if "body" in fields and payload.body is not None:
        row.body = _body_json(payload.body)
    if "references" in fields and payload.references is not None:
        row.references = [ref.model_dump(by_alias=True) for ref in payload.references]
    row.updated_at = utcnow()
    await session.flush()
    out = await _out(session, row)
    await session.commit()
    return out


async def copy_script(
    session: AsyncSession,
    actor: CurrentUser,
    script_id: str,
    *,
    title: str | None = None,
) -> CreativeScriptOut:
    """复制改写：拿一份新草稿（归当前用户），正文与引用原样带去，状态回落草稿。"""
    src = await session.get(TeardownCreativeScript, script_id)
    if src is None:
        raise NotFound(f"脚本不存在：{script_id}")
    row = TeardownCreativeScript(
        owner_id=actor.id,
        title=(title.strip()[:160] if title and title.strip() else f"{src.title} · 改写"[:160]),
        category=src.category,
        body=dict(src.body or {}),
        status="draft",
        references=list(src.references or []),
    )
    session.add(row)
    await session.flush()
    out = await _out(session, row)
    await session.commit()
    return out

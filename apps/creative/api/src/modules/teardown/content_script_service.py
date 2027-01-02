"""创意脚本（V9.2 04）服务：按段脚本 + 版本快照（保存即生成新版本，旧版本只读）。"""

from __future__ import annotations

from typing import Any, Literal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from core.context import CurrentUser
from core.exceptions import BadRequest, Forbidden, NotFound
from core.ports.org_directory import user_names
from db.base import utcnow
from modules.teardown.content_script_schema import (
    ContentScriptAssignOut,
    ContentScriptBenchmarkOut,
    ContentScriptCreateIn,
    ContentScriptDetailOut,
    ContentScriptListOut,
    ContentScriptOut,
    ContentScriptSegmentIn,
    ContentScriptSegmentOut,
    ContentScriptSourceRefOut,
    ContentScriptVersionCreateIn,
    ContentScriptVersionMetaOut,
    ContentScriptVersionOut,
)
from modules.teardown.models import TeardownContentScript, TeardownContentScriptVersion
from modules.teardown.search import escape_like

STATUS_DRAFT = "draft"


def _clean_title(value: str) -> str:
    title = (value or "").strip()
    if not title:
        raise BadRequest("脚本标题不能为空")
    return title[:160]


def _benchmark_dict(item: Any) -> dict[str, Any]:
    return {
        "reportId": str(getattr(item, "report_id", "") or "").strip(),
        "itemId": str(getattr(item, "item_id", "") or "").strip(),
        "segmentIndex": int(getattr(item, "segment_index", 0) or 0),
        "shotId": str(getattr(item, "shot_id", "") or "").strip(),
        "label": str(getattr(item, "label", "") or "").strip(),
        "itemTitle": str(getattr(item, "item_title", "") or "").strip(),
        "startSec": float(getattr(item, "start_sec", 0.0) or 0.0),
        "endSec": float(getattr(item, "end_sec", 0.0) or 0.0),
        "excerpt": str(getattr(item, "excerpt", "") or "").strip(),
    }


def _clean_benchmarks(items: list[Any]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for item in items:
        data = _benchmark_dict(item)
        if data["reportId"] or data["itemId"] or data["shotId"] or data["excerpt"]:
            out.append(data)
    return out


def _segment_dict(seg: ContentScriptSegmentIn) -> dict[str, Any]:
    return {
        "key": seg.key,
        "benchmark": _clean_benchmarks(list(seg.benchmark)),
        "content": (seg.content or "").strip(),
        "visual": (seg.visual or "").strip(),
        "subtitle": (seg.subtitle or "").strip(),
        "assign": {
            "mode": seg.assign.mode or "",
            "assigneeId": (seg.assign.assignee_id or None),
        },
    }


def _segments_json(segments: list[ContentScriptSegmentIn]) -> list[dict[str, Any]]:
    keys = [str(seg.key) for seg in segments]
    if len(keys) != len(set(keys)):
        duplicated = sorted({key for key in keys if keys.count(key) > 1})
        raise BadRequest(f"段位不能重复：{'、'.join(duplicated)}")
    return [_segment_dict(seg) for seg in segments]


def framework_code_of(raw: Any) -> str:
    """由段位快照派生框架码（A+C+D），供锁定版本的单据展示使用。"""
    if not isinstance(raw, list):
        return ""
    keys = [
        str(item.get("key") or "")
        for item in raw
        if isinstance(item, dict) and str(item.get("key") or "").strip()
    ]
    return "+".join(keys)[:40]


def _segments_out(raw: Any) -> list[ContentScriptSegmentOut]:
    if not isinstance(raw, list):
        return []
    out: list[ContentScriptSegmentOut] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        benchmark = [
            ContentScriptBenchmarkOut.model_validate(b)
            for b in (item.get("benchmark") or [])
            if isinstance(b, dict)
        ]
        assign_value = item.get("assign")
        assign_raw: dict[str, Any] = assign_value if isinstance(assign_value, dict) else {}
        out.append(
            ContentScriptSegmentOut(
                key=str(item.get("key") or "A"),
                benchmark=benchmark,
                content=str(item.get("content") or ""),
                visual=str(item.get("visual") or ""),
                subtitle=str(item.get("subtitle") or ""),
                assign=ContentScriptAssignOut(
                    mode=str(assign_raw.get("mode") or ""),
                    assignee_id=assign_raw.get("assigneeId"),
                ),
            )
        )
    return out


def version_out(row: TeardownContentScriptVersion) -> ContentScriptVersionOut:
    return ContentScriptVersionOut(
        id=row.id,
        script_id=row.script_id,
        version_no=int(row.version_no or 0),
        segments=_segments_out(row.segments),
        references=[
            ContentScriptBenchmarkOut.model_validate(item)
            for item in (row.references or [])
            if isinstance(item, dict)
        ],
        source_refs=[
            ContentScriptSourceRefOut.model_validate(item)
            for item in (row.source_refs or [])
            if isinstance(item, dict)
        ],
        created_by=row.created_by or "",
        created_at=row.created_at,
    )


def _script_out(row: TeardownContentScript, owner_name: str = "") -> ContentScriptOut:
    return ContentScriptOut(
        id=row.id,
        title=row.title or "",
        category=row.category or "",
        owner_id=row.owner_id or "",
        owner_name=owner_name,
        framework_code=row.framework_code or "",
        current_version_id=row.current_version_id or "",
        current_version_no=int(row.current_version_no or 0),
        status=row.status or STATUS_DRAFT,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


async def list_scripts(
    session: AsyncSession,
    actor: CurrentUser,
    *,
    scope: Literal["all", "mine"] = "all",
    q: str = "",
    page: int = 1,
    page_size: int = 20,
) -> ContentScriptListOut:
    conditions = []
    if scope == "mine":
        conditions.append(TeardownContentScript.owner_id == actor.id)
    keyword = (q or "").strip()
    if keyword:
        pattern = "%" + escape_like(keyword) + "%"
        conditions.append(TeardownContentScript.title.ilike(pattern, escape="\\"))
    total = int(
        await session.scalar(
            select(func.count(TeardownContentScript.id)).where(*conditions)
        )
        or 0
    )
    page = max(1, page)
    page_size = min(max(1, page_size), 100)
    rows = list(
        await session.scalars(
            select(TeardownContentScript)
            .where(*conditions)
            .order_by(TeardownContentScript.updated_at.desc(), TeardownContentScript.id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    )
    names = await user_names(session, [row.owner_id for row in rows]) if rows else {}
    return ContentScriptListOut(
        items=[_script_out(row, names.get(row.owner_id, "")) for row in rows],
        total=total,
        page=page,
        page_size=page_size,
    )


async def get_script_detail(
    session: AsyncSession, script_id: str
) -> ContentScriptDetailOut:
    row = await session.get(TeardownContentScript, script_id)
    if row is None:
        raise NotFound("脚本不存在")
    versions = list(
        await session.scalars(
            select(TeardownContentScriptVersion)
            .where(TeardownContentScriptVersion.script_id == row.id)
            .order_by(TeardownContentScriptVersion.version_no.desc())
        )
    )
    current = next((v for v in versions if v.id == row.current_version_id), None)
    if current is None and versions:
        current = versions[0]
    names = await user_names(session, [row.owner_id])
    base = _script_out(row, names.get(row.owner_id, ""))
    return ContentScriptDetailOut(
        **base.model_dump(),
        versions=[
            ContentScriptVersionMetaOut(
                id=v.id,
                version_no=int(v.version_no or 0),
                created_by=v.created_by or "",
                created_at=v.created_at,
            )
            for v in versions
        ],
        current_version=version_out(current) if current is not None else None,
    )


async def get_script_version(
    session: AsyncSession, script_id: str, version_id: str
) -> ContentScriptVersionOut:
    row = await session.get(TeardownContentScriptVersion, version_id)
    if row is None or row.script_id != script_id:
        raise NotFound("脚本版本不存在")
    return version_out(row)


async def create_script(
    session: AsyncSession, actor: CurrentUser, payload: ContentScriptCreateIn
) -> ContentScriptDetailOut:
    title = _clean_title(payload.title)
    category = (payload.category or "").strip()[:40]
    segments = _segments_json(list(payload.segments))
    row = TeardownContentScript(
        owner_id=actor.id,
        title=title,
        category=category,
        framework_code=framework_code_of(segments),
        status=STATUS_DRAFT,
    )
    session.add(row)
    await session.flush()
    version = TeardownContentScriptVersion(
        script_id=row.id,
        version_no=1,
        segments=segments,
        references=_clean_benchmarks(list(payload.references)),
        source_refs=[
            ref.model_dump(by_alias=True) for ref in payload.source_refs
        ],
        created_by=actor.id,
    )
    session.add(version)
    await session.flush()
    row.current_version_id = version.id
    row.current_version_no = 1
    await session.commit()
    return await get_script_detail(session, row.id)


async def save_script_version(
    session: AsyncSession,
    actor: CurrentUser,
    script_id: str,
    payload: ContentScriptVersionCreateIn,
) -> ContentScriptDetailOut:
    row = await session.get(TeardownContentScript, script_id)
    if row is None:
        raise NotFound("脚本不存在")
    if row.owner_id != actor.id:
        raise Forbidden("只能编辑自己的脚本")
    segments = _segments_json(list(payload.segments))
    latest_no = int(
        await session.scalar(
            select(func.max(TeardownContentScriptVersion.version_no)).where(
                TeardownContentScriptVersion.script_id == row.id
            )
        )
        or 0
    )
    version = TeardownContentScriptVersion(
        script_id=row.id,
        version_no=latest_no + 1,
        segments=segments,
        references=_clean_benchmarks(list(payload.references)),
        source_refs=[
            ref.model_dump(by_alias=True) for ref in payload.source_refs
        ],
        created_by=actor.id,
    )
    session.add(version)
    await session.flush()
    row.current_version_id = version.id
    row.current_version_no = version.version_no
    row.framework_code = framework_code_of(segments)
    row.updated_at = utcnow()
    await session.commit()
    return await get_script_detail(session, row.id)

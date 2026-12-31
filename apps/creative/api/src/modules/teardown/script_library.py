"""脚本库（编导成稿）服务：列表筛选排序、增改、复制改写、关联成片与脚本级效果（ADR-0030）。

脚本级效果 = 关联成片在区间内的聚合（不落指标列，读时经 yyt 注入口批量聚合）：
- 可加项求和；播放率按播放量加权；ROI = 成交 ÷ 消耗（只展示，不参与排序）；
- 达标用 `performance_math.pass_of` + 默认底线（与表现分析同口径）；
- 没匹配到投放数据的成片只列名单、不计入聚合（matchedCount < videoCount 时界面要标注）。
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import date, timedelta
from typing import Any, Literal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from core.context import CurrentUser
from core.exceptions import BadRequest, Conflict, Forbidden, NotFound
from core.ports.org_directory import user_names
from core.ports.yyt_metrics import (
    YytVideoMetrics,
    get_yyt_metrics_source,
    has_yyt_metrics_source,
)
from db.base import utcnow
from modules.teardown.models import (
    TeardownCreativeScript,
    TeardownItem,
    TeardownReport,
    TeardownScriptComment,
    TeardownScriptStatusLog,
    TeardownScriptTask,
    TeardownScriptTaskLog,
    TeardownScriptVideo,
)
from modules.teardown.performance import DEFAULT_THRESHOLD
from modules.teardown.performance_math import pass_of
from modules.teardown.review_math import validate_range
from modules.teardown.script_library_schema import (
    CreativeScriptBodyIn,
    CreativeScriptCreateIn,
    CreativeScriptDetailOut,
    CreativeScriptEffectOut,
    CreativeScriptListOut,
    CreativeScriptOut,
    CreativeScriptReferenceOut,
    CreativeScriptUpdateIn,
    CreativeScriptVideoOut,
    ScriptCommentOut,
    ScriptReviewIn,
    ScriptStatusLogOut,
    ScriptTaskCreateIn,
    ScriptTaskLogOut,
    ScriptTaskOut,
    ScriptTaskUpdateIn,
)

STATUSES: tuple[str, ...] = ("draft", "pending_review", "changes_requested", "approved")
EFFECT_SORTS: tuple[str, ...] = ("cost", "rate3s", "rate5s", "rate10s")
SORTS: tuple[str, ...] = ("fix", "time", *EFFECT_SORTS)
DEFAULT_TITLE = "未命名脚本"
TASK_STATUSES: tuple[str, ...] = ("queued", "in_progress", "submitted", "cancelled")
#: 执行方只有两个固定环节：拍摄 = AI 生成，剪辑 = 混剪工作台（创意库没有 AI 生成权限，不按人派发）
TASK_KINDS: tuple[str, ...] = ("shoot", "edit")
_SORT_ATTR = {
    "cost": "cost",
    "rate3s": "rate_3s",
    "rate5s": "rate_5s",
    "rate10s": "rate_10s",
}


def default_range() -> tuple[str, str]:
    """默认统计区间：最近 30 天、结束日 = 昨天（播放数据 T-1 回填，与复盘页默认一致）。"""
    end = date.today() - timedelta(days=1)
    return (end - timedelta(days=29)).isoformat(), end.isoformat()


def _resolve_range(start_date: str | None, end_date: str | None) -> tuple[str, str]:
    if start_date or end_date:
        start, end = start_date or "", end_date or ""
    else:
        start, end = default_range()
    validate_range(start, end)
    return start, end


def _body_json(body: CreativeScriptBodyIn) -> dict[str, Any]:
    """落库用 camelCase JSON（与前端契约同形），不拆列。"""
    return {
        "shots": [shot.model_dump(by_alias=True, exclude_none=True) for shot in body.shots]
    }


def _clean_title(value: str | None) -> str:
    return (value or "").strip()[:160] or DEFAULT_TITLE


def _matches(row: TeardownCreativeScript, keyword: str) -> bool:
    """搜索命中：标题或任一分镜的段落 / 说话人 / 台词 / 画面。"""
    if keyword in (row.title or "").lower():
        return True
    shots = (row.body or {}).get("shots", []) if isinstance(row.body, dict) else []
    for shot in shots:
        if not isinstance(shot, dict):
            continue
        text = " ".join(
            str(shot.get(key) or "") for key in ("segment", "speaker", "voiceover", "visualPrompt")
        )
        if keyword in text.lower():
            return True
    return False


def _weighted_rate(metrics: Sequence[YytVideoMetrics], attr: str) -> float | None:
    num = 0.0
    den = 0
    for m in metrics:
        value = getattr(m, attr)
        if value is not None and m.plays > 0:
            num += float(value) * m.plays
            den += m.plays
    return round(num / den, 4) if den > 0 else None


def _verdict(m: YytVideoMetrics) -> bool | None:
    return pass_of({"cost": m.cost, "pay": m.pay}, DEFAULT_THRESHOLD)


def _effect(
    video_ids: Sequence[str],
    metrics: Mapping[str, YytVideoMetrics],
    *,
    start_date: str,
    end_date: str,
) -> CreativeScriptEffectOut:
    matched = [metrics[vid] for vid in video_ids if vid in metrics]
    cost = round(sum(m.cost for m in matched), 2)
    pay = round(sum(m.pay for m in matched), 2)
    passed = 0
    base = 0
    for m in matched:
        verdict = _verdict(m)
        if verdict is None:
            continue
        base += 1
        if verdict:
            passed += 1
    return CreativeScriptEffectOut(
        video_count=len(video_ids),
        matched_count=len(matched),
        cost=cost,
        pay=pay,
        roi=round(pay / cost, 4) if cost > 0 else None,
        plays=sum(m.plays for m in matched),
        rate_3s=_weighted_rate(matched, "rate_3s"),
        rate_5s=_weighted_rate(matched, "rate_5s"),
        rate_10s=_weighted_rate(matched, "rate_10s"),
        passed=passed,
        pass_base=base,
        start_date=start_date,
        end_date=end_date,
    )


async def _aggregate(
    video_ids: Sequence[str], start_date: str, end_date: str
) -> dict[str, YytVideoMetrics]:
    """经 yyt 注入口按区间聚合；未装配 / 没 ID 时返回空（列表照样能打开）。"""
    ids = [vid for vid in video_ids if vid]
    if not ids or not has_yyt_metrics_source():
        return {}
    source = get_yyt_metrics_source()
    result = await source.aggregate_videos(video_ids=ids, start_date=start_date, end_date=end_date)
    return dict(result)


async def _script_video_ids(
    session: AsyncSession, script_ids: Sequence[str]
) -> dict[str, list[str]]:
    if not script_ids:
        return {}
    rows = await session.execute(
        select(TeardownScriptVideo.script_id, TeardownScriptVideo.video_id)
        .where(TeardownScriptVideo.script_id.in_(list(script_ids)))
        .order_by(TeardownScriptVideo.created_at, TeardownScriptVideo.video_id)
    )
    out: dict[str, list[str]] = {}
    for script_id, video_id in rows.all():
        out.setdefault(str(script_id), []).append(str(video_id))
    return out


async def _references_out(
    session: AsyncSession, row: TeardownCreativeScript
) -> list[CreativeScriptReferenceOut]:
    """引用出参：补来源视频标题；报告重拆后对不上的标 stale（界面提示重新选）。"""
    refs = [CreativeScriptReferenceOut.model_validate(item) for item in (row.references or [])]
    if not refs:
        return []
    report_ids = {ref.report_id for ref in refs if ref.report_id}
    item_ids = {ref.item_id for ref in refs if ref.item_id}
    reports = (
        {
            rep.id: rep
            for rep in await session.scalars(
                select(TeardownReport).where(TeardownReport.id.in_(list(report_ids)))
            )
        }
        if report_ids
        else {}
    )
    titles = (
        {
            it.id: it.title
            for it in await session.scalars(
                select(TeardownItem).where(TeardownItem.id.in_(list(item_ids)))
            )
        }
        if item_ids
        else {}
    )
    out: list[CreativeScriptReferenceOut] = []
    for ref in refs:
        stale = False
        if ref.report_id:
            report = reports.get(ref.report_id)
            result = getattr(report, "result", None)
            if report is None or report.status != "succeeded" or not isinstance(result, dict):
                stale = True
            elif ref.kind == "segment":
                segs = result.get("structure_segments") or []
                stale = not (0 <= ref.segment_index < len(segs))
            else:
                shots = result.get("shots") or []
                if ref.shot_id:
                    stale = not any(
                        isinstance(s, dict) and s.get("shot_id") == ref.shot_id for s in shots
                    )
                else:
                    stale = not any(
                        isinstance(s, dict) and int(s.get("index") or 0) == ref.segment_index
                        for s in shots
                    )
        out.append(
            ref.model_copy(
                update={"stale": stale, "item_title": titles.get(ref.item_id, "")}
            )
        )
    return out


def _build_out(
    row: TeardownCreativeScript,
    *,
    owner_name: str,
    video_count: int,
    effect: CreativeScriptEffectOut,
) -> CreativeScriptOut:
    return CreativeScriptOut(
        id=row.id,
        owner_id=row.owner_id,
        owner_name=owner_name,
        title=row.title,
        category=row.category,
        body=CreativeScriptBodyIn.model_validate(row.body or {}),
        status=row.status,  # type: ignore[arg-type]
        references=row.references or [],
        video_count=video_count,
        effect=effect,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


async def _out(session: AsyncSession, row: TeardownCreativeScript) -> CreativeScriptOut:
    names = await user_names(session, [row.owner_id]) if row.owner_id else {}
    vids = (await _script_video_ids(session, [row.id])).get(row.id, [])
    start, end = default_range()
    metrics = await _aggregate(vids, start, end)
    return _build_out(
        row,
        owner_name=names.get(row.owner_id, ""),
        video_count=len(vids),
        effect=_effect(vids, metrics, start_date=start, end_date=end),
    )


async def _detail(
    session: AsyncSession,
    row: TeardownCreativeScript,
    *,
    start_date: str | None = None,
    end_date: str | None = None,
) -> CreativeScriptDetailOut:
    start, end = _resolve_range(start_date, end_date)
    vids = (await _script_video_ids(session, [row.id])).get(row.id, [])
    names = await user_names(session, [row.owner_id]) if row.owner_id else {}
    metrics = await _aggregate(vids, start, end)
    effect = _effect(vids, metrics, start_date=start, end_date=end)
    profiles: Mapping[str, Any] = {}
    if vids and has_yyt_metrics_source():
        profiles = await get_yyt_metrics_source().get_profiles(video_ids=vids)
    videos: list[CreativeScriptVideoOut] = []
    for vid in vids:
        m = metrics.get(vid)
        profile = profiles.get(vid)
        videos.append(
            CreativeScriptVideoOut(
                video_id=vid,
                file_name=str(getattr(profile, "file_name", "") or ""),
                author_name=str(getattr(profile, "author_name", "") or ""),
                launch_status_text=str(getattr(profile, "launch_status_text", "") or ""),
                cost=round(m.cost, 2) if m else 0.0,
                pay=round(m.pay, 2) if m else 0.0,
                roi=round(m.pay / m.cost, 4) if m and m.cost > 0 else None,
                rate_3s=m.rate_3s if m else None,
                passed=_verdict(m) if m else None,
                matched=m is not None,
            )
        )
    base = _build_out(
        row,
        owner_name=names.get(row.owner_id, ""),
        video_count=len(vids),
        effect=effect,
    )
    comment_rows = list(
        await session.scalars(
            select(TeardownScriptComment)
            .where(TeardownScriptComment.script_id == row.id)
            .order_by(TeardownScriptComment.created_at, TeardownScriptComment.id)
        )
    )
    log_rows = list(
        await session.scalars(
            select(TeardownScriptStatusLog)
            .where(TeardownScriptStatusLog.script_id == row.id)
            .order_by(TeardownScriptStatusLog.created_at, TeardownScriptStatusLog.id)
        )
    )
    people = (
        await user_names(
            session,
            list({c.author_id for c in comment_rows} | {lg.actor_id for lg in log_rows}),
        )
        if (comment_rows or log_rows)
        else {}
    )
    comments = [
        ScriptCommentOut(
            id=c.id,
            shot_index=c.shot_index,
            text=c.text,
            author_id=c.author_id,
            author_name=people.get(c.author_id, ""),
            created_at=c.created_at,
        )
        for c in comment_rows
    ]
    logs = [
        ScriptStatusLogOut(
            id=lg.id,
            from_status=lg.from_status,
            to_status=lg.to_status,
            actor_id=lg.actor_id,
            actor_name=people.get(lg.actor_id, ""),
            note=lg.note,
            created_at=lg.created_at,
        )
        for lg in log_rows
    ]
    refs = await _references_out(session, row)
    tasks = await _tasks_out(session, row.id)
    base_dict = base.model_dump()
    base_dict["references"] = refs
    return CreativeScriptDetailOut(
        **base_dict, videos=videos, comments=comments, status_logs=logs, tasks=tasks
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
    start_date: str | None = None,
    end_date: str | None = None,
    page: int = 1,
    page_size: int = 20,
) -> CreativeScriptListOut:
    """列表：默认「需改优先」，其次最近更新；效果排序只认消耗 / 前链路播放率（ROI 不排）。"""
    if status and status not in STATUSES:
        raise BadRequest(f"未知的脚本状态：{status}")
    if sort not in SORTS:
        raise BadRequest(f"不支持的排序：{sort}")
    start, end = _resolve_range(start_date, end_date)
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

    videos_map = await _script_video_ids(session, [r.id for r in rows])
    metrics = await _aggregate(
        [vid for vids in videos_map.values() for vid in vids], start, end
    )
    effects = {
        r.id: _effect(videos_map.get(r.id, []), metrics, start_date=start, end_date=end)
        for r in rows
    }
    if sort in EFFECT_SORTS:
        attr = _SORT_ATTR[sort]

        def _sort_key(r: TeardownCreativeScript) -> tuple[int, float]:
            value = getattr(effects[r.id], attr)
            if value is None:
                return (1, 0.0)
            return (0, -float(value))

        # Python 的 sort 是稳定的：同值保持 SQL 已排好的「最近更新在前」
        rows.sort(key=_sort_key)

    page = max(1, page)
    page_size = min(max(1, page_size), 100)
    rows = rows[(page - 1) * page_size : page * page_size]
    names = await user_names(session, [r.owner_id for r in rows]) if rows else {}
    items = [
        _build_out(
            r,
            owner_name=names.get(r.owner_id, ""),
            video_count=len(videos_map.get(r.id, [])),
            effect=effects[r.id],
        )
        for r in rows
    ]
    return CreativeScriptListOut(items=items, total=total)


async def get_script(
    session: AsyncSession,
    actor: CurrentUser,
    script_id: str,
    *,
    start_date: str | None = None,
    end_date: str | None = None,
) -> CreativeScriptDetailOut:
    row = await session.get(TeardownCreativeScript, script_id)
    if row is None:
        raise NotFound(f"脚本不存在：{script_id}")
    return await _detail(session, row, start_date=start_date, end_date=end_date)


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
    body_changed = False
    if "body" in fields and payload.body is not None:
        next_body = _body_json(payload.body)
        body_changed = next_body != (row.body or {})
        row.body = next_body
    if "references" in fields and payload.references is not None:
        row.references = [ref.model_dump(by_alias=True) for ref in payload.references]
    row.updated_at = utcnow()
    # 通过之后再改正文：自动退回待审（审核意见针对的是旧文本，必须重新过一遍）。
    # 只改标题 / 分类 / 追加引用不算改正文，不该推翻已通过的审核状态。
    if row.status == "approved" and body_changed:
        row.status = "pending_review"
        session.add(
            TeardownScriptStatusLog(
                script_id=row.id,
                from_status="approved",
                to_status="pending_review",
                actor_id=actor.id,
                note="通过后改了正文，自动退回待审",
            )
        )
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


async def link_videos(
    session: AsyncSession,
    actor: CurrentUser,
    script_id: str,
    video_ids: Sequence[str],
) -> CreativeScriptDetailOut:
    """人工关联成片（成片 ID 是柚柚兔的 videoId，需在成片档案里存在）。"""
    row = await session.get(TeardownCreativeScript, script_id)
    if row is None:
        raise NotFound(f"脚本不存在：{script_id}")
    wanted = list(dict.fromkeys(vid.strip() for vid in video_ids if vid and vid.strip()))
    if not wanted:
        raise BadRequest("请提供要关联的成片 ID")
    source = get_yyt_metrics_source()
    profiles = await source.get_profiles(video_ids=wanted)
    missing = [vid for vid in wanted if vid not in profiles]
    if missing:
        raise BadRequest("找不到成片：" + "、".join(missing[:5]))
    existing = set(
        await session.scalars(
            select(TeardownScriptVideo.video_id).where(TeardownScriptVideo.script_id == script_id)
        )
    )
    for vid in wanted:
        if vid in existing:
            continue
        session.add(TeardownScriptVideo(script_id=script_id, video_id=vid, created_by=actor.id))
    await session.commit()
    return await _detail(session, row)


async def unlink_video(
    session: AsyncSession, actor: CurrentUser, script_id: str, video_id: str
) -> CreativeScriptDetailOut:
    row = await session.get(TeardownCreativeScript, script_id)
    if row is None:
        raise NotFound(f"脚本不存在：{script_id}")
    link = await session.get(TeardownScriptVideo, (script_id, video_id))
    if link is None:
        raise NotFound("该成片没有关联到这条脚本")
    await session.delete(link)
    await session.commit()
    return await _detail(session, row)

async def _tasks_out(session: AsyncSession, script_id: str) -> list[ScriptTaskOut]:
    rows = list(
        await session.scalars(
            select(TeardownScriptTask)
            .where(TeardownScriptTask.script_id == script_id)
            .order_by(TeardownScriptTask.created_at, TeardownScriptTask.id)
        )
    )
    if not rows:
        return []
    task_ids = [t.id for t in rows]
    log_rows = list(
        await session.scalars(
            select(TeardownScriptTaskLog)
            .where(TeardownScriptTaskLog.task_id.in_(task_ids))
            .order_by(TeardownScriptTaskLog.created_at, TeardownScriptTaskLog.id)
        )
    )
    logs_by_task: dict[str, list[TeardownScriptTaskLog]] = {}
    people: set[str] = {t.created_by for t in rows}
    for lg in log_rows:
        logs_by_task.setdefault(lg.task_id, []).append(lg)
        people.add(lg.actor_id)
    names = await user_names(session, list(people)) if people else {}
    return [
        ScriptTaskOut(
            id=t.id,
            script_id=t.script_id,
            kind=t.kind,  # type: ignore[arg-type]
            due_date=t.due_date,
            status=t.status,  # type: ignore[arg-type]
            note=t.note,
            created_by=t.created_by,
            created_at=t.created_at,
            updated_at=t.updated_at,
            logs=[
                ScriptTaskLogOut(
                    id=lg.id,
                    from_status=lg.from_status,
                    to_status=lg.to_status,
                    actor_id=lg.actor_id,
                    actor_name=names.get(lg.actor_id, ""),
                    note=lg.note,
                    created_at=lg.created_at,
                )
                for lg in logs_by_task.get(t.id, [])
            ],
        )
        for t in rows
    ]


def _clean_date(value: str | None) -> str:
    text = (value or "").strip()
    if not text:
        return ""
    try:
        date.fromisoformat(text)
    except ValueError as exc:
        raise BadRequest("dueDate 需要 YYYY-MM-DD 格式") from exc
    return text


async def create_task(
    session: AsyncSession, actor: CurrentUser, script_id: str, payload: ScriptTaskCreateIn
) -> CreativeScriptDetailOut:
    """派发任务：只有审核通过的脚本可以派发；执行方固定为拍摄（AI 生成）或剪辑（混剪工作台）。"""
    row = await session.get(TeardownCreativeScript, script_id)
    if row is None:
        raise NotFound(f"脚本不存在：{script_id}")
    if row.status != "approved":
        raise Conflict("只有审核通过的脚本可以派发")
    if payload.kind not in TASK_KINDS:
        raise BadRequest(f"未知的执行方：{payload.kind}")
    due = _clean_date(payload.due_date)
    note = payload.note.strip()[:200]
    task = TeardownScriptTask(
        script_id=script_id,
        kind=payload.kind,
        due_date=due,
        status="queued",
        note=note,
        created_by=actor.id,
    )
    session.add(task)
    await session.flush()
    session.add(
        TeardownScriptTaskLog(
            task_id=task.id,
            script_id=script_id,
            from_status="",
            to_status="queued",
            actor_id=actor.id,
            note=note or "派发任务",
        )
    )
    await session.commit()
    return await _detail(session, row)


async def update_task(
    session: AsyncSession,
    actor: CurrentUser,
    script_id: str,
    task_id: str,
    payload: ScriptTaskUpdateIn,
) -> CreativeScriptDetailOut:
    row = await session.get(TeardownCreativeScript, script_id)
    if row is None:
        raise NotFound(f"脚本不存在：{script_id}")
    task = await session.get(TeardownScriptTask, task_id)
    if task is None or task.script_id != script_id:
        raise NotFound(f"任务不存在：{task_id}")
    fields = payload.model_fields_set
    if "status" in fields and payload.status is not None and payload.status != task.status:
        if payload.status not in TASK_STATUSES:
            raise BadRequest(f"未知的任务状态：{payload.status}")
        prev = task.status
        task.status = payload.status
        note = payload.note.strip()[:200] if "note" in fields and payload.note else ""
        session.add(
            TeardownScriptTaskLog(
                task_id=task.id,
                script_id=script_id,
                from_status=prev,
                to_status=payload.status,
                actor_id=actor.id,
                note=note,
            )
        )
    if "due_date" in fields and payload.due_date is not None:
        task.due_date = _clean_date(payload.due_date)
    if "note" in fields and payload.note is not None:
        task.note = payload.note.strip()[:200]
    task.updated_at = utcnow()
    await session.flush()
    await session.commit()
    return await _detail(session, row)


async def submit_script(
    session: AsyncSession, actor: CurrentUser, script_id: str
) -> CreativeScriptDetailOut:
    """作者提交审核：草稿 / 需改 → 待审。"""
    row = await session.get(TeardownCreativeScript, script_id)
    if row is None:
        raise NotFound(f"脚本不存在：{script_id}")
    if row.owner_id != actor.id:
        raise Forbidden("只能提交自己的脚本")
    if row.status not in ("draft", "changes_requested"):
        raise Conflict(f"当前状态不能提交审核：{row.status}")
    prev = row.status
    row.status = "pending_review"
    row.updated_at = utcnow()
    session.add(
        TeardownScriptStatusLog(
            script_id=row.id,
            from_status=prev,
            to_status="pending_review",
            actor_id=actor.id,
            note="提交审核",
        )
    )
    await session.flush()
    await session.commit()
    return await _detail(session, row)


async def review_script(
    session: AsyncSession, actor: CurrentUser, script_id: str, payload: ScriptReviewIn
) -> CreativeScriptDetailOut:
    """审核：待审 → 通过 / 需改；批注落到具体分镜行（1 起，0 = 整条）。"""
    row = await session.get(TeardownCreativeScript, script_id)
    if row is None:
        raise NotFound(f"脚本不存在：{script_id}")
    if row.status != "pending_review":
        raise Conflict(f"当前状态不能审核：{row.status}")
    target = "approved" if payload.action == "approve" else "changes_requested"
    for item in payload.comments:
        text = item.text.strip()
        if not text:
            continue
        session.add(
            TeardownScriptComment(
                script_id=row.id,
                shot_index=item.shot_index,
                text=text,
                author_id=actor.id,
            )
        )
    default_note = "审核通过" if target == "approved" else "退回修改"
    row.status = target
    row.updated_at = utcnow()
    session.add(
        TeardownScriptStatusLog(
            script_id=row.id,
            from_status="pending_review",
            to_status=target,
            actor_id=actor.id,
            note=payload.note.strip()[:200] or default_note,
        )
    )
    await session.flush()
    await session.commit()
    return await _detail(session, row)


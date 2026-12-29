"""柚柚兔投放日明细采集：每日定时按单日窗口拉取全量成片指标并落库。

流程：
1. `yyt.daily.sync` 周期任务（每 600 秒、leader_only）判断是否到了采集时刻（北京时间 07:30）
   且今天还没成功跑过；到点未跑就入队后台作业 `yyt.sync`。
2. 作业按日期逐天调用 `POST /p/l/user/qcProduce/getProduceVideo`（单日窗口、全量成片、
   pageSize=100 翻完所有页），校验条数等于接口 total 后，在一个事务里「删除该日切片 +
   写入新行 + 更新成片档案 + 记运行结果」。
3. 首次没有数据时自动回补近 30 天；此后每天滚动重拉最近 7 天，吸收归因/退款重算。

只读边界不变：只调用 `api-preflight` + `api`，不写柚柚兔任何数据。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from core.config import get_settings
from core.exceptions import BadRequest
from core.logging import get_logger
from core.scheduler import periodic
from db.app_meta import get_json, set_json
from db.base import utcnow
from db.session import get_session_factory
from infra import get_queue
from infra.queue.base import Job
from modules.yyt import models as m
from modules.yyt import schema as s
from modules.yyt import service
from workers import register_handler

logger = get_logger(__name__)

JOB_NAME = "yyt.sync"
PERIODIC_NAME = "yyt.daily.sync"
STATE_KEY = "yyt.sync.state"

#: 北京时间（柚柚兔统计日口径），用固定偏移避免 Windows 缺 tzdata。
CST = timezone(timedelta(hours=8))
SCHEDULE_HOUR = 7
SCHEDULE_MINUTE = 30
#: 每天重拉最近 N 天，吸收归因、退款、结算等后续重算。
REROLL_DAYS = 7
#: 首次没有数据时回补的天数（近 30 天）。
BOOTSTRAP_DAYS = 30
#: 手动补采单次最多天数。
MAX_MANUAL_DAYS = 31
PAGE_SIZE = 100
MAX_PAGES = 200
#: 后台作业超时（秒）：30 天全量回补约 20–30 分钟，留足余量。
SYNC_JOB_TIMEOUT_SEC = 7200.0
DAILY_SYNC_EVERY_SEC = 600

PRODUCE_VIDEO_PATH = "/p/l/user/qcProduce/getProduceVideo"
TRIGGER_SCHEDULE = "schedule"
TRIGGER_MANUAL = "manual"
TRIGGER_BACKFILL = "backfill"


def now_cst() -> datetime:
    return datetime.now(tz=CST)


@dataclass(frozen=True, slots=True)
class SyncDayResult:
    stat_date: str
    ok: bool
    rows: int = 0
    error: str = ""


@dataclass(frozen=True, slots=True)
class ScheduledPlan:
    dates: list[str]
    trigger: str


def _parse_ymd(value: str, field: str) -> date:
    try:
        return date.fromisoformat(value)
    except (TypeError, ValueError) as exc:
        raise BadRequest(f"{field} 需为 YYYY-MM-DD 格式") from exc


def _dates_between(start: date, end: date) -> list[str]:
    days = (end - start).days
    if days < 0:
        return []
    return [(start + timedelta(days=offset)).isoformat() for offset in range(days + 1)]


def _text(value: Any) -> str:
    if value is None:
        return ""
    return str(value).strip()


def _dec(value: Any) -> Decimal | None:
    if value is None or value == "":
        return None
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None


def _dec0(value: Any) -> Decimal:
    parsed = _dec(value)
    return parsed if parsed is not None else Decimal("0")


def _int(value: Any) -> int:
    parsed = _dec(value)
    return int(parsed) if parsed is not None else 0


def _parse_tags(info: dict[str, Any]) -> tuple[list[dict[str, str]], str]:
    labels = info.get("public_labels")
    tags: list[dict[str, str]] = []
    ids: list[str] = []
    if isinstance(labels, list):
        for label in labels:
            if not isinstance(label, dict):
                continue
            tag_id = _text(label.get("id"))
            if not tag_id:
                continue
            tags.append(
                {
                    "id": tag_id,
                    "name": _text(label.get("tag_title") or label.get("name")),
                    "groupId": _text(label.get("parent_id")),
                    "groupName": _text(label.get("parent_name")),
                }
            )
            ids.append(tag_id)
    tag_ids = f",{','.join(ids)}," if ids else ""
    return tags, tag_ids


def _video_info(row: dict[str, Any]) -> dict[str, Any]:
    info = row.get("video_info")
    return info if isinstance(info, dict) else {}


def _video_id(row: dict[str, Any]) -> str:
    return _text(row.get("video_id") or _video_info(row).get("id"))


def parse_dim(row: dict[str, Any]) -> dict[str, Any] | None:
    """从一行素材数据抽出成片档案字段（不含 first/last seen）。"""
    video_id = _video_id(row)
    if not video_id:
        return None
    info = _video_info(row)
    tags, tag_ids = _parse_tags(info)
    audit_raw = info.get("latest_audit_reason")
    if isinstance(audit_raw, list):
        audit_reason = "；".join(str(part) for part in audit_raw if part)
    else:
        audit_reason = _text(audit_raw)
    return {
        "video_id": video_id,
        "file_name": _text(info.get("file_name")) or f"成片 {video_id}",
        "cover_path": _text(info.get("cover_url")),
        "video_path": _text(info.get("trans_file_url") or info.get("file_url")),
        "link_url": _text(info.get("link_url")),
        "cate1": _text(info.get("cate_1_name")),
        "cate2": _text(info.get("cate_2_name")),
        "cate3": _text(info.get("cate_3_name")),
        "tags": tags,
        "tag_ids": tag_ids,
        "launch_status": _int(info.get("latest_launch_status")),
        "launch_status_text": _text(info.get("latest_launch_status_text")),
        "audit_reason": audit_reason[:500],
        "team_id": _text(row.get("team_id")),
        "team_name": _text(row.get("team_name")),
        "group_id": _text(row.get("group_id")),
        "group_name": _text(row.get("group_name")),
        "author_id": _text(row.get("user_id") or info.get("user_id")),
        "author_name": _text(row.get("real_name")),
        "create_time": _text(info.get("create_time"))[:32],
        "material_ids": _text(row.get("material_ids"))[:500],
    }


def parse_daily(
    row: dict[str, Any], stat_date: str, run_id: str, fetched_at: datetime
) -> dict[str, Any] | None:
    """把上游一行素材数据转成 YytVideoDaily 的列字典。"""
    dim = parse_dim(row)
    if dim is None:
        return None
    video_id = str(dim["video_id"])
    return {
        "stat_date": stat_date,
        "video_id": video_id,
        "video_name": dim["file_name"],
        "team_id": dim["team_id"],
        "team_name": dim["team_name"],
        "group_id": dim["group_id"],
        "group_name": dim["group_name"],
        "author_id": dim["author_id"],
        "author_name": dim["author_name"],
        "cate1": dim["cate1"],
        "cate2": dim["cate2"],
        "cate3": dim["cate3"],
        "tags": dim["tags"],
        "tag_ids": dim["tag_ids"],
        "launch_status": dim["launch_status"],
        "launch_status_text": dim["launch_status_text"],
        "link_url": dim["link_url"],
        "cover_path": dim["cover_path"],
        "video_path": dim["video_path"],
        "material_ids": dim["material_ids"],
        "stat_cost": _dec0(row.get("stat_cost")),
        "pay_order_amount": _dec0(row.get("pay_order_amount")),
        "pay_order_count": _int(row.get("pay_order_count")),
        "show_cnt": _int(row.get("show_cnt")),
        "click_cnt": _int(row.get("click_cnt")),
        "convert_cnt": _int(row.get("convert_cnt")),
        "create_order_count": _int(row.get("create_order_count")),
        "total_play": _int(row.get("total_play")),
        "play_over": _int(row.get("play_over")),
        "dy_like": _int(row.get("dy_like")),
        "dy_comment": _int(row.get("dy_comment")),
        "video_follow_count_for_roi2": _int(row.get("video_follow_count_for_roi2")),
        "pay_order_coupon_amount": _dec0(row.get("pay_order_coupon_amount")),
        "real_pay_order_amount_for_roi2": _dec0(row.get("real_pay_order_amount_for_roi2")),
        "total_pay_order_gmv_for_roi2": _dec0(row.get("total_pay_order_gmv_for_roi2")),
        "total_order_settle_amount_for_roi2_1h": _dec0(
            row.get("total_order_settle_amount_for_roi2_1h")
        ),
        "total_order_settle_count_for_roi2_1h": _int(
            row.get("total_order_settle_count_for_roi2_1h")
        ),
        "total_order_settle_amount_for_roi2_14d": _dec0(
            row.get("total_order_settle_amount_for_roi2_14d")
        ),
        "total_order_settle_count_for_roi2_14d": _int(
            row.get("total_order_settle_count_for_roi2_14d")
        ),
        "total_refund_order_gmv_for_roi2_1h_all": _dec0(
            row.get("total_refund_order_gmv_for_roi2_1h_all")
        ),
        "total_refund_order_count_for_roi2_1h": _int(
            row.get("total_refund_order_count_for_roi2_1h")
        ),
        "roi": _dec(row.get("roi")),
        "click_rate": _dec(row.get("click_rate")),
        "convert_rate": _dec(row.get("convert_rate")),
        "convert_cost": _dec(row.get("convert_cost")),
        "pay_order_cost": _dec(row.get("pay_order_cost")),
        "play_over_rate": _dec(row.get("play_over_rate")),
        "play_duration_2s_rate": _dec(row.get("play_duration_2s_rate")),
        "play_duration_3s_rate": _dec(row.get("play_duration_3s_rate")),
        "play_duration_5s_rate": _dec(row.get("play_duration_5s_rate")),
        "play_duration_10s_rate": _dec(row.get("play_duration_10s_rate")),
        "total_ecpm_for_roi2": _dec(row.get("total_ecpm_for_roi2")),
        "total_order_settle_amount_roi": _dec(row.get("total_order_settle_amount_roi")),
        "total_order_settle_count_for_roi2_14d_rate": _dec(
            row.get("total_order_settle_count_for_roi2_14d_rate")
        ),
        "total_refund_order_gmv_for_roi2_1h_rate": _dec(
            row.get("total_refund_order_gmv_for_roi2_1h_rate")
        ),
        "raw": row,
        "run_id": run_id,
        "fetched_at": fetched_at,
    }


async def fetch_day_rows(stat_date: str) -> tuple[list[dict[str, Any]], int]:
    """按单日窗口翻完所有页；条数不足 total 视为失败（不落半截数据）。"""
    rows: list[dict[str, Any]] = []
    fetched = 0
    total = 0
    page = 1
    while page <= MAX_PAGES:
        body: dict[str, Any] = {
            "dataType": 1,
            "authorIds": [],
            "startStatDate": stat_date,
            "endStatDate": stat_date,
            "page": page,
            "pageSize": PAGE_SIZE,
            "orderByField": "stat_cost",
            "sort": "desc",
        }
        data = await service._query(PRODUCE_VIDEO_PATH, "POST", body=body, refresh=True)
        if not isinstance(data, dict):
            raise ValueError(f"柚柚兔返回结构异常（{stat_date} 第 {page} 页）")
        items = data.get("list")
        items = items if isinstance(items, list) else []
        total = service._to_int(data.get("total"))
        fetched += len(items)
        rows.extend(item for item in items if isinstance(item, dict))
        if not items or fetched >= total:
            break
        page += 1
    else:
        raise ValueError(f"页数超过上限 {MAX_PAGES}（{stat_date}）")
    if fetched < total:
        raise ValueError(f"抓取不完整（{stat_date}）：已取 {fetched} 条 < total {total}")
    return rows, min(page, MAX_PAGES)


async def _upsert_dims(
    session: AsyncSession, dims: dict[str, dict[str, Any]], stat_date: str
) -> None:
    ids = list(dims)
    existing: dict[str, m.YytVideoDim] = {}
    for start in range(0, len(ids), 300):
        chunk = ids[start : start + 300]
        result = await session.execute(
            select(m.YytVideoDim).where(m.YytVideoDim.video_id.in_(chunk))
        )
        for obj in result.scalars():
            existing[obj.video_id] = obj
    for video_id, fields in dims.items():
        dim = existing.get(video_id)
        if dim is None:
            dim = m.YytVideoDim(video_id=video_id, first_seen_date=stat_date)
            session.add(dim)
            existing[video_id] = dim
        elif not dim.first_seen_date or stat_date < dim.first_seen_date:
            dim.first_seen_date = stat_date
        dim.last_seen_date = stat_date
        dim.file_name = fields["file_name"]
        dim.cover_path = fields["cover_path"]
        dim.video_path = fields["video_path"]
        dim.link_url = fields["link_url"]
        dim.cate1 = fields["cate1"]
        dim.cate2 = fields["cate2"]
        dim.cate3 = fields["cate3"]
        dim.tags = fields["tags"]
        dim.tag_ids = fields["tag_ids"]
        dim.launch_status = fields["launch_status"]
        dim.launch_status_text = fields["launch_status_text"]
        dim.audit_reason = fields["audit_reason"]
        dim.team_id = fields["team_id"]
        dim.team_name = fields["team_name"]
        dim.group_id = fields["group_id"]
        dim.group_name = fields["group_name"]
        dim.author_id = fields["author_id"]
        dim.author_name = fields["author_name"]
        dim.create_time = fields["create_time"]
        dim.material_ids = fields["material_ids"]


async def collect_day(stat_date: str, trigger: str) -> int:
    """采集并落库某一天的成片明细；返回写入条数。失败写失败运行记录后原样抛出。"""
    _parse_ymd(stat_date, "统计日期")
    factory = get_session_factory()
    run_id = ""
    async with factory() as session:
        run = m.YytSyncRun(
            stat_date=stat_date, trigger=trigger, status="running", started_at=utcnow()
        )
        session.add(run)
        await session.commit()
        run_id = run.id
    try:
        raw_rows, pages = await fetch_day_rows(stat_date)
        fetched_at = utcnow()
        parsed: dict[str, dict[str, Any]] = {}
        dims: dict[str, dict[str, Any]] = {}
        for raw in raw_rows:
            daily = parse_daily(raw, stat_date, run_id, fetched_at)
            if daily is None:
                continue
            parsed[str(daily["video_id"])] = daily
            dim = parse_dim(raw)
            if dim is not None:
                dims[str(daily["video_id"])] = dim
        async with factory() as session:
            await session.execute(
                delete(m.YytVideoDaily).where(m.YytVideoDaily.stat_date == stat_date)
            )
            session.add_all([m.YytVideoDaily(**row) for row in parsed.values()])
            await _upsert_dims(session, dims, stat_date)
            run_obj = await session.get(m.YytSyncRun, run_id)
            if run_obj is not None:
                run_obj.status = "succeeded"
                run_obj.rows = len(parsed)
                run_obj.pages = pages
                run_obj.finished_at = utcnow()
            await session.commit()
        logger.info("柚柚兔日明细采集完成 date=%s rows=%s pages=%s", stat_date, len(parsed), pages)
        return len(parsed)
    except Exception as exc:  # noqa: BLE001 - 记失败运行记录后原样抛出，由作业层决定重试/告警
        logger.warning("柚柚兔日明细采集失败 date=%s err=%s", stat_date, exc, exc_info=True)
        async with factory() as session:
            run_obj = await session.get(m.YytSyncRun, run_id)
            if run_obj is not None:
                run_obj.status = "failed"
                run_obj.error = str(exc)[:490]
                run_obj.finished_at = utcnow()
                await session.commit()
        raise


async def _read_state(session: AsyncSession) -> dict[str, Any]:
    state = await get_json(session, STATE_KEY)
    return state if isinstance(state, dict) else {}


def scheduled_plan(now: datetime, state: dict[str, Any], has_data: bool) -> ScheduledPlan:
    """决定这一轮周期任务要采哪些日期：首次全量回补 30 天，之后每天滚动 7 天。"""
    today = now.astimezone(CST).date()
    # 只看 bootstrapDone：回补作业中途失败/崩溃时库里可能已有部分日期，不能因此退回 7 天窗口，
    # 否则近 30 天里较早的日期永远不会被补齐。
    del has_data
    if not state.get("bootstrapDone"):
        start = today - timedelta(days=BOOTSTRAP_DAYS)
        return ScheduledPlan(
            dates=_dates_between(start, today - timedelta(days=1)), trigger=TRIGGER_BACKFILL
        )
    if state.get("lastCycleDate") == today.isoformat():
        return ScheduledPlan(dates=[], trigger=TRIGGER_SCHEDULE)
    start = today - timedelta(days=REROLL_DAYS)
    return ScheduledPlan(
        dates=_dates_between(start, today - timedelta(days=1)), trigger=TRIGGER_SCHEDULE
    )


@periodic(PERIODIC_NAME, every=DAILY_SYNC_EVERY_SEC, leader_only=True)
async def enqueue_daily_sync() -> None:
    """每个周期检查一次：到点（北京时间 07:30 之后）且今天还没成功跑过就入队。"""
    if not get_settings().scheduler_enabled:
        return
    now = now_cst()
    if (now.hour, now.minute) < (SCHEDULE_HOUR, SCHEDULE_MINUTE):
        return
    async with get_session_factory()() as session:
        state = await _read_state(session)
        has_data = (
            await session.execute(select(m.YytVideoDaily.video_id).limit(1))
        ).first() is not None
    plan = scheduled_plan(now, state, has_data)
    if not plan.dates:
        return
    cycle_date = now.date().isoformat()
    await get_queue().enqueue(
        Job(
            name=JOB_NAME,
            payload={"dates": plan.dates, "trigger": plan.trigger, "cycleDate": cycle_date},
            idempotency_key=f"{JOB_NAME}:{cycle_date}:{plan.trigger}",
            max_attempts=1,
            timeout_sec=SYNC_JOB_TIMEOUT_SEC,
        )
    )


@register_handler(JOB_NAME)
async def handle_sync_job(job: Job) -> None:
    """后台作业：逐日采集；全部成功后才推进周期状态，任何一天失败都抛出让作业标死信。"""
    raw_dates = job.payload.get("dates")
    dates = [str(item) for item in raw_dates] if isinstance(raw_dates, list) else []
    trigger = str(job.payload.get("trigger") or TRIGGER_SCHEDULE)
    cycle_date = str(job.payload.get("cycleDate") or "")
    if not dates:
        return
    failures: list[str] = []
    for stat_date in dates:
        try:
            await collect_day(stat_date, trigger)
        except Exception as exc:  # noqa: BLE001 - 单日失败不拖垮其余日期，最后统一报告
            failures.append(f"{stat_date}: {exc}")
    if failures:
        raise RuntimeError("柚柚兔日明细采集失败：" + "；".join(failures[:5]))
    if cycle_date:
        async with get_session_factory()() as session:
            state = await _read_state(session)
            state["lastCycleDate"] = cycle_date
            if trigger == TRIGGER_BACKFILL:
                state["bootstrapDone"] = True
            await set_json(session, STATE_KEY, state, detail="柚柚兔日明细采集进度")
            await session.commit()


async def enqueue_manual_sync(start_date: str, end_date: str) -> int:
    """手动补采指定日期区间（最多 31 天），入队后台作业；返回入队天数。"""
    start = _parse_ymd(start_date, "开始日期")
    end = _parse_ymd(end_date, "结束日期")
    if end < start:
        raise BadRequest("结束日期不能早于开始日期")
    days = (end - start).days + 1
    if days > MAX_MANUAL_DAYS:
        raise BadRequest(f"手动补采一次最多 {MAX_MANUAL_DAYS} 天")
    if end > now_cst().date():
        raise BadRequest("结束日期不能晚于今天")
    dates = _dates_between(start, end)
    await get_queue().enqueue(
        Job(
            name=JOB_NAME,
            payload={"dates": dates, "trigger": TRIGGER_MANUAL},
            idempotency_key=f"{JOB_NAME}:manual:{start_date}:{end_date}",
            max_attempts=1,
            timeout_sec=SYNC_JOB_TIMEOUT_SEC,
        )
    )
    return len(dates)


def _run_out(run: m.YytSyncRun) -> s.YytSyncRunOut:
    return s.YytSyncRunOut(
        id=run.id,
        stat_date=run.stat_date,
        trigger=run.trigger,
        status=run.status,
        rows=run.rows,
        pages=run.pages,
        error=run.error,
        started_at=run.started_at,
        finished_at=run.finished_at,
    )


async def get_sync_status(session: AsyncSession) -> s.YytSyncStatusOut:
    """同步状态：数据覆盖范围、最近运行与最近若干条运行记录。"""
    daily = m.YytVideoDaily
    bounds = (
        await session.execute(
            select(
                func.min(daily.stat_date),
                func.max(daily.stat_date),
                func.count(func.distinct(daily.stat_date)),
                func.count(func.distinct(daily.video_id)),
            )
        )
    ).one()
    runs = (
        (
            await session.execute(
                select(m.YytSyncRun).order_by(m.YytSyncRun.started_at.desc()).limit(10)
            )
        )
        .scalars()
        .all()
    )
    last_run = _run_out(runs[0]) if runs else None
    return s.YytSyncStatusOut(
        data_start_date=bounds[0] or None,
        data_end_date=bounds[1] or None,
        day_count=int(bounds[2] or 0),
        video_count=int(bounds[3] or 0),
        last_run=last_run,
        recent_runs=[_run_out(run) for run in runs],
        schedule_hour=SCHEDULE_HOUR,
        schedule_minute=SCHEDULE_MINUTE,
        reroll_days=REROLL_DAYS,
        bootstrap_days=BOOTSTRAP_DAYS,
    )

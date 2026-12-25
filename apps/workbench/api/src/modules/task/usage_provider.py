"""视频任务 → 用量看板的只读来源。

注册到 `core.ports.usage_metrics`，看板不认识 `video_tasks` 这张表。

与任务中心的来源（`core.ports.generation_feed`）分开注册：那两个注入口回答的
是「任务中心里显示什么」，这里回答的是「这段时间里生成了多少」。口径不同，
混在一起会让「列表要显示失败任务」和「用量只算已产出」互相打架。
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import UTC, date, datetime, time
from typing import Any

from sqlalchemy import Text, case, cast, func, select

from core.config import settings
from core.exceptions import BadRequest
from core.ports.org_directory import user_names
from core.ports.usage_metrics import (
    UsageAggregate,
    UsageQuery,
    UsageRecord,
    UsageRecordPage,
    UsageRow,
    aggregate_rows,
)
from db.session import get_session_factory
from modules.task.models import VideoTask

#: 来源标识，会出现在看板的 `sources` 里。
SOURCE = "video"

#: 「没带模板」的记录在模板维度里的展示名 —— **由来源方自己声明**，
#: 端口不写死（写死就得每接一种生成能力都改 core 一次，而那份清单迟早对不上）。
DIRECT_TEMPLATE_LABEL = "生成工作台"

#: 生成方式（`kind` 维度）的取值。
#:
#: 由「有没有参考图」推导：视频任务没有单独的生成方式列，但参考图是图生视频
#: 的唯一硬证据 —— 有参考图就是图生视频，没有就是文生视频。
_KIND_TEXT = "文生视频"
_KIND_IMAGE = "图生视频"


def _conditions(query: UsageQuery) -> list[Any]:
    """区间 + 数据范围。统计与列表共用同一套 where，避免两个数字。"""
    conditions: list[Any] = [
        VideoTask.created_at >= query.start,
        VideoTask.created_at <= query.end,
        # 派生任务（去字幕版）复用同一张表、拷贝父任务时长；不排掉就会
        # 让「已产出时长」精确翻倍。
        VideoTask.derived_from_task_id.is_(None),
    ]
    # 数据范围只在来源方自己有跨用户开关时生效。没有 `usage:read:all` 的人
    # 即便被看板传了 scope=all，也只能看自己的任务。
    # `cross_actor`：看板按模板整体统计时不受发起人限制（封装页签看的是
    # 模板被所有人使用的总量，不是当前账号自己发起的量）。
    if not query.cross_actor and not (query.can_read_all and query.scope != "mine"):
        conditions.append(VideoTask.author_id == query.actor_id)
    return conditions


def _kind_of(reference_ids: list[str] | None) -> str:
    return _KIND_IMAGE if reference_ids else _KIND_TEXT


MAX_AGGREGATE_ROWS = 50_000


#: 日桶表达式：sqlite 用 strftime，PG 用 date_trunc；两者都返回可直接归一的时间。
def _day_expr(column: Any) -> Any:
    if settings.is_sqlite:
        return func.strftime("%Y-%m-%d", column)
    return func.date_trunc("day", column)


def _as_datetime(value: Any) -> datetime:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=UTC)
    if isinstance(value, date):
        return datetime.combine(value, time.min, tzinfo=UTC)
    text = str(value)
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        parsed = datetime.fromisoformat(text[:10])
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def _has_refs(column: Any) -> Any:
    """JSON 数组是否非空：cast 成文本后长度 > 2（`[]` 正好是 2）。"""
    return case(
        (func.length(func.coalesce(cast(column, Text), "[]")) > 2, 1),
        else_=0,
    )


async def aggregate_usage(query: UsageQuery) -> UsageAggregate:
    """把区间内的视频任务算成汇总 / 趋势 / 构成（SQL 先分组，Python 只合并组）。"""
    day = _day_expr(VideoTask.created_at)
    has_refs = _has_refs(VideoTask.reference_library_ids)
    async with get_session_factory()() as session:
        rows = (
            await session.execute(
                select(
                    day.label("day"),
                    VideoTask.status,
                    VideoTask.model,
                    VideoTask.model_id,
                    has_refs.label("has_refs"),
                    VideoTask.author_id,
                    # 只用快照做「账号已删」时的兜底；分组只按 author_id，
                    # 否则同一个人改了昵称会裂成两行。
                    func.max(VideoTask.author_name).label("author_name"),
                    VideoTask.template_key,
                    VideoTask.template_name,
                    VideoTask.template_version,
                    func.count().label("attempts"),
                    func.coalesce(func.sum(VideoTask.duration_sec), 0).label("duration_sec"),
                )
                .where(*_conditions(query))
                .group_by(
                    day,
                    VideoTask.status,
                    VideoTask.model,
                    VideoTask.model_id,
                    has_refs,
                    VideoTask.author_id,
                    VideoTask.template_key,
                    VideoTask.template_name,
                    VideoTask.template_version,
                )
                .order_by(day, VideoTask.author_id, VideoTask.model_id)
                .limit(MAX_AGGREGATE_ROWS + 1)
            )
        ).all()
        if len(rows) > MAX_AGGREGATE_ROWS:
            raise BadRequest("区间数据量过大，请缩小时间范围后再看")
        # `author_name` 是建任务时的快照，改名不回填；看板要的是「现在这个人
        # 用了多少」，所以按 author_id 实时查用户表，快照只兜底已删账号。
        names = await user_names(session, [str(row.author_id) for row in rows])

    normalized = [
        UsageRow(
            created_at=_as_datetime(day_value),
            attempts=int(attempts),
            status=status,
            model_id=model_id or "",
            model_name=model or "",
            # 视频每条尝试产出一条；成功组的 quantity 等于尝试数。
            quantity=int(attempts),
            duration_sec=int(duration or 0),
            owner_id=author_id,
            owner_name=names.get(str(author_id)) or (author_name or ""),
            kind=_KIND_IMAGE if has_refs_value else _KIND_TEXT,
            template_key=template_key or "",
            template_name=template_name or "",
            template_version=template_version,
        )
        for (
            day_value,
            status,
            model,
            model_id,
            has_refs_value,
            author_id,
            author_name,
            template_key,
            template_name,
            template_version,
            attempts,
            duration,
        ) in rows
    ]
    return aggregate_rows(
        SOURCE, normalized, query.granularity, direct_template_label=DIRECT_TEMPLATE_LABEL
    )


async def read_usage_records(query: UsageQuery) -> UsageRecordPage:
    """取视频任务的明细。

    返回前 `offset + limit` 条（从第 0 条起）：看板把各来源的结果合并排序后
    才切页，实现方自己按 offset 翻页会让合并后的页码对不上。
    """
    fetch = query.offset + query.limit if query.limit > 0 else 0
    if fetch <= 0:
        return UsageRecordPage(items=[], total=0)

    async with get_session_factory()() as session:
        conditions = _conditions(query)
        total = int(
            (
                await session.execute(
                    select(func.count()).select_from(VideoTask).where(*conditions)
                )
            ).scalar_one()
        )
        rows = (
            await session.execute(
                select(
                    VideoTask.id,
                    VideoTask.title,
                    VideoTask.status,
                    VideoTask.model,
                    VideoTask.model_id,
                    VideoTask.duration_sec,
                    VideoTask.created_at,
                    VideoTask.author_id,
                    VideoTask.author_name,
                    VideoTask.template_key,
                    VideoTask.template_name,
                )
                .where(*conditions)
                .order_by(VideoTask.created_at.desc(), VideoTask.id.desc())
                .limit(fetch)
            )
        ).all()
        # 与汇总同一口径：名字按 author_id 实时补齐，快照只兜底已删账号。
        names = await user_names(session, [str(row.author_id) for row in rows])

    items = [
        UsageRecord(
            id=record_id,
            source=SOURCE,
            title=title,
            status=status,
            model_id=model_id or "",
            model_name=model or "",
            quantity=1,
            duration_sec=duration_sec or 0,
            created_at=created_at,
            owner_id=author_id,
            owner_name=names.get(str(author_id)) or (author_name or ""),
            detail_url=f"/tasks?source=video&keyword={record_id}",
            template_key=template_key,
            template_name=template_name,
        )
        for (
            record_id,
            title,
            status,
            model,
            model_id,
            duration_sec,
            created_at,
            author_id,
            author_name,
            template_key,
            template_name,
        ) in rows
    ]
    return UsageRecordPage(items=items, total=total)


async def read_template_counts(template_keys: Sequence[str]) -> Mapping[str, int]:
    """模板累计使用次数：按 key 计尝试数（含失败/进行中）。"""
    wanted = list(dict.fromkeys(template_keys))
    if not wanted:
        return {}
    async with get_session_factory()() as session:
        rows = await session.execute(
            select(VideoTask.template_key, func.count())
            .where(VideoTask.template_key.in_(wanted))
            .group_by(VideoTask.template_key)
        )
        return {
            template_key: int(count)
            for template_key, count in rows.all()
            if template_key
        }


class VideoUsageProvider:
    """视频 → 用量看板的读取器（注册到 `core.ports.usage_metrics`）。

    契约是 Protocol 的两个方法，实现写成模块级函数是为了让 SQL 那部分好单独测；
    这里只做一层薄适配。
    """

    async def template_counts(
        self, template_keys: Sequence[str]
    ) -> Mapping[str, int]:
        return await read_template_counts(template_keys)

    async def aggregate(self, query: UsageQuery) -> UsageAggregate:
        return await aggregate_usage(query)

    async def records(self, query: UsageQuery) -> UsageRecordPage:
        return await read_usage_records(query)


__all__ = [
    "VideoUsageProvider",
    "SOURCE",
    "aggregate_usage",
    "read_template_counts",
    "read_usage_records",
]

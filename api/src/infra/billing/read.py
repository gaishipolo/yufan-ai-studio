"""净额 / 模板预估 / 看板聚合 / 对账候选。全部按事件聚合，不读业务表。

净额 = `Σ amount_fen WHERE stage IN (settled, refund, correction)`，`estimate` 只留审计。
`amount_fen` 为 NULL 表示「未知」（积分没配比例）：**任一条**净额事件未知时整个任务的
金额就是未知 —— 绝不把它当 0 求和，也不拿其余事件做部分求和，那会给出一个看起来
合理、实则错的数字。`money` 与 `credits` 同时结算时只算 `money`（避免重复计费）。
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta, timezone, tzinfo
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import select

from core.ports.billing import (
    BillingKind,
    CostAggregate,
    CostBucket,
    CostGroup,
    CostQuery,
    CostState,
    EstimateScope,
    ModelEstimateScope,
    ModelTemplateEstimate,
    PendingSettlement,
    SettledCandidate,
    TaskCost,
    TemplateEstimate,
)
from core.ports.org_directory import user_names
from db.billing_events import GenerationChargeEvent
from db.session import get_session_factory

try:
    # 归日口径是运维看到的中国日历。Linux（生产 / CI）有系统时区库；
    # Windows 开发机没有，不装 `tzdata` 时退到固定 +08:00 —— 中国自 1991 年起
    # 没有夏令时，两者对任何本系统日期都等价。
    _TZ: tzinfo = ZoneInfo("Asia/Shanghai")
except ZoneInfoNotFoundError:
    _TZ = timezone(timedelta(hours=8), "Asia/Shanghai")

#: 进净额的阶段。`estimate` 刻意不在里面。
_NET_STAGES = ("settled", "refund", "correction")
#: 模板预估只认成功任务的结算值。`GenerationState` 的枚举值由落事件的一侧写入；
#: 万一它不是小写 `succeeded`，口径只改这一行。
_SUCCEEDED = "succeeded"
#: 没有任何模板快照的事件归到这一组。
_UNTEMPLATED = "untemplated"
#: 有模板快照但既无名字也无 key 时的兜底文案。
_UNTEMPLATED_LABEL = "未使用模板"
#: 时间能表示的最晚瞬间。`end = date.max` 时没有「次日 00:00」可表示，
#: 窗口右端退到这里：它仍是开区间，只是「区间外」本来就没有任何数据。
_END_OF_TIME = datetime.max.replace(tzinfo=UTC)


def _effective_kind(events: Sequence[GenerationChargeEvent]) -> list[GenerationChargeEvent]:
    """有效 kind：一个任务同时有 `money` 与 `credits` 结算时，净额只算 `money`。"""
    money = [item for item in events if item.kind == "money"]
    return money or list(events)


def _kind_of(item: GenerationChargeEvent | None) -> BillingKind | None:
    """事件表的 `kind` 是字符串，收窄到契约的两个取值；其它一律按未知。

    写入口（`infra.billing.store`）已有白名单，所以「其它」不会出现；真出现了也
    不能硬塞进 `TaskCost.kind`，那会让展示层按一个不认识的 kind 去解释金额。
    """
    if item is None:
        return None
    if item.kind == "money":
        return "money"
    if item.kind == "credits":
        return "credits"
    return None


def _net_amount(events: Sequence[GenerationChargeEvent]) -> int | None:
    """净额。没有事件或任一条金额未知都是 `None` —— `None` 不是 0。"""
    if not events:
        return None
    total = 0
    for item in events:
        if item.amount_fen is None:
            return None
        total += item.amount_fen
    return total


def _ordered(events: Sequence[GenerationChargeEvent]) -> list[GenerationChargeEvent]:
    """按发生时间定序：读模型取的「第一条 / 最后一条」不能依赖 SQL 的行返回顺序。"""
    return sorted(events, key=lambda item: (item.occurred_at, item.idempotency_key))


def _as_utc(moment: datetime) -> datetime:
    """库里的 naive 值按 UTC 解释（sqlite 不存时区，PostgreSQL 的 `timestamptz` 是 aware）。"""
    return moment.replace(tzinfo=UTC) if moment.tzinfo is None else moment


def _bucket(occurred_at: datetime, granularity: str) -> str:
    """归日 / 归周（周一为一周首日）都在 `Asia/Shanghai` 做，与运维看到的日历一致。"""
    local = _as_utc(occurred_at).astimezone(_TZ)
    if granularity == "week":
        return (local - timedelta(days=local.weekday())).date().isoformat()
    return local.date().isoformat()


def _last_shanghai_day(end_at: datetime) -> date:
    """开区间右端 `end_at` 之前最后一个瞬间所在的上海日。

    右端可能是 `_END_OF_TIME`（`end = date.max` 的退路）：把 `datetime.max`
    换算到上海已越过 `date.max`（+08:00 加 8 小时），此时「最后一个上海日」
    就是 `date.max` 本身，而不是溢出。
    """
    moment = _as_utc(end_at) - timedelta(microseconds=1)
    try:
        return moment.astimezone(_TZ).date()
    except OverflowError:
        return date.max


def bucket_keys(start_at: datetime, end_at: datetime, granularity: str) -> list[str]:
    """`[start_at, end_at)` 在 `Asia/Shanghai` 日历上覆盖到的全部桶键。

    与 `_bucket` **同一套规则**（日 / 周一为一周首日，上海时区）：两边各用一套
    日历，区间边界上就会多出一个请求区间之外的桶，或者把一笔钱放到轴外。

    右端是**开**区间，所以「最后一天」取窗口内最后一个瞬间（`end_at - 1µs`）所在
    的上海日：`shanghai_day_window` 给的右端正好是某天 00:00（上海），这样轴不会
    多出一列；而旧的「`end_at` 当天 23:59:59 UTC」口径仍落在上海次日 07:59，
    与之前一致。`end_at` 是 `_END_OF_TIME` 时最后一天就是 `date.max`。
    """
    first = _as_utc(start_at).astimezone(_TZ)
    last_day = _last_shanghai_day(end_at)
    if last_day < first.date():
        return []
    if granularity == "week":
        cursor = (first - timedelta(days=first.weekday())).date()
        step = timedelta(days=7)
    else:
        cursor = first.date()
        step = timedelta(days=1)
    keys: list[str] = []
    while cursor <= last_day:
        keys.append(cursor.isoformat())
        if date.max - cursor < step:
            # 已经到时间能表示的最后一刻：`cursor + step` 会 OverflowError。
            # 桶到 `date.max` 为止，不存在更晚的日期。
            break
        cursor += step
    return keys


def shanghai_today(now: datetime | None = None) -> date:
    """上海日历上的「今天」。

    花费的默认区间右端必须用它：`datetime.now(UTC).date()` 在 UTC 16:00–24:00
    （上海次日 00:00–08:00）还停在昨天，默认窗口会把上海「今天」整段漏掉 ——
    而归日用的正是这张日历。

    `now` 只给测试钉住时刻用；生产路径不传，取当前时间。
    """
    moment = datetime.now(tz=UTC) if now is None else now
    return _as_utc(moment).astimezone(_TZ).date()


def shanghai_day_window(start: date, end: date) -> tuple[datetime, datetime]:
    """`start` 到 `end`（含）这段上海日历日 → 供查询的 UTC 半开区间。

    花费按「实际扣费时间的上海日历日」归日（`_bucket`），所以**取数窗口**也必须
    按上海日切。用 UTC 日边界会让两端各偏 8 小时：首日上海 00:00–08:00 的钱读不到
    （UTC 还是前一天），末日之后上海那半天（UTC 还是末日）却被算进来。

    右端是 `end` 的次日 00:00（开区间）：`end` 当天 23:59:59 仍在窗口内，与
    `usage_cost` 的 `occurred_at < end_at` 正好对上。

    `end = date.max` 时「次日 00:00」不存在（`date.max + 1 天` 直接
    OverflowError），右端退到 `_END_OF_TIME` —— 语义没变：更晚的数据本来就没有，
    末日整段仍在窗口内，接口也不会因为入参而 500。
    """
    first = datetime.combine(start, time.min, tzinfo=_TZ)
    if end >= date.max:
        return first.astimezone(UTC), _END_OF_TIME
    last = datetime.combine(end + timedelta(days=1), time.min, tzinfo=_TZ)
    return first.astimezone(UTC), last.astimezone(UTC)


@dataclass
class _Tally:
    """聚合途中的累加器：金额拆成实付 / 折算两栏，另计任务数。"""

    label: str = ""
    amount_fen: int = 0
    actual_fen: int = 0
    converted_fen: int = 0
    tasks: int = 0

    def add(self, amount_fen: int, *, converted: bool) -> None:
        self.amount_fen += amount_fen
        self.tasks += 1
        if converted:
            self.converted_fen += amount_fen
        else:
            self.actual_fen += amount_fen


async def task_costs(*, source: str, task_ids: Sequence[str]) -> dict[str, TaskCost]:
    ids = [item for item in dict.fromkeys(task_ids) if item]
    if not ids:
        return {}
    async with get_session_factory()() as session:
        rows = list(
            (
                await session.scalars(
                    select(GenerationChargeEvent).where(
                        GenerationChargeEvent.source == source,
                        GenerationChargeEvent.task_id.in_(ids),
                    )
                )
            ).all()
        )
    by_task: dict[str, list[GenerationChargeEvent]] = {}
    for row in rows:
        by_task.setdefault(row.task_id, []).append(row)

    result: dict[str, TaskCost] = {}
    for task_id in ids:
        events = by_task.get(task_id, [])
        if not events:
            # 一条事件都没有：不是 0 元，也不是「只有预估」，前端显示「—」。
            result[task_id] = TaskCost(None, "unknown", None, False, 0, None)
            continue
        net = [item for item in events if item.stage in _NET_STAGES]
        effective = _effective_kind(net)
        amount = _net_amount(effective)
        refunded = 0
        for item in effective:
            if item.stage == "refund" and item.amount_fen is not None:
                # 退款事件本身存负值，展示口径是正数。
                refunded -= item.amount_fen
        settled_at = max(
            (item.occurred_at for item in effective if item.stage == "settled"),
            default=None,
        )
        if amount is not None:
            state: CostState = "settled"
        elif net:
            state = "unknown"
        else:
            state = "estimate"
        kind = _kind_of(effective[0] if effective else None)
        result[task_id] = TaskCost(
            amount_fen=amount,
            state=state,
            kind=kind,
            converted=kind == "credits",
            refunded_fen=refunded,
            occurred_at=settled_at,
        )
    return result


async def _template_samples(
    *,
    key: str,
    version: str | None,
    model: str | None,
    since: datetime,
) -> tuple[int, int, int]:
    """按模板 / 版本 / 模型筛事件，返回 (成功任务数, 净额合计, 积分样本数)。

    事件先按任务归组再判定「成功」：对账写入的 settled 与事后修正都带
    `task_state=None`（runner 不传）。逐行过滤会丢掉修正（按旧结算值计价），
    也会让只靠对账兜底的结算任务永远进不了均值。
    """
    async with get_session_factory()() as session:
        stmt = select(GenerationChargeEvent).where(
            GenerationChargeEvent.template_key == key,
            GenerationChargeEvent.stage.in_(_NET_STAGES),
            GenerationChargeEvent.occurred_at >= since,
        )
        if version is not None:
            stmt = stmt.where(GenerationChargeEvent.template_version == version)
        if model is not None:
            stmt = stmt.where(GenerationChargeEvent.model == model)
        rows = list((await session.scalars(stmt)).all())
    per_task: dict[tuple[str, str], list[GenerationChargeEvent]] = {}
    for row in rows:
        per_task.setdefault((row.source, row.task_id), []).append(row)
    totals: list[int] = []
    converted = 0
    for events in per_task.values():
        if not any(
            item.stage == "settled" and item.task_state == _SUCCEEDED for item in events
        ):
            # 没有任何「成功」结算行（例如只有对账补写的结算）：保守排除。
            continue
        effective = _effective_kind(events)
        amount = _net_amount(effective)
        if amount is None:
            # 金额未知不能进均值：把它当 0 会把预估拉低成「看起来很便宜」。
            continue
        totals.append(amount)
        converted += 1 if effective[0].kind == "credits" else 0
    return len(totals), sum(totals), converted


def _estimate_from(
    samples: int,
    total: int,
    converted: int,
    scope: EstimateScope,
    min_samples: int,
) -> TemplateEstimate | None:
    if samples < min_samples:
        return None
    return TemplateEstimate(
        amount_fen=total // samples,
        samples=samples,
        scope=scope,
        converted_share=converted / samples,
    )


async def template_estimate(
    *,
    key: str,
    version: str | None,
    model: str | None = None,
    window_days: int = 30,
    min_samples: int = 3,
) -> TemplateEstimate:
    since = datetime.now(tz=UTC) - timedelta(days=window_days)

    # 回退顺序：**模型比版本更重要**。不同模型的单价差异通常远大于同模板的
    # 版本差异，所以先保住「当前模型」，再放宽版本，最后才退到跨模型。
    # 每个口径至少要有 `min_samples` 个成功任务，否则继续放宽。
    last_samples = 0

    async def _attempt(
        where_version: str | None,
        where_model: str | None,
        scope: EstimateScope,
    ) -> TemplateEstimate | None:
        nonlocal last_samples
        samples, total, converted = await _template_samples(
            key=key, version=where_version, model=where_model, since=since
        )
        last_samples = samples
        return _estimate_from(samples, total, converted, scope, min_samples)

    if model is not None:
        # 当前模型：先当前版本，再同模型跨版本。
        if version is not None:
            found = await _attempt(version, model, "model")
            if found is not None:
                return found
        found = await _attempt(None, model, "model_key")
        if found is not None:
            return found
    if version is not None:
        # 当前版本、跨模型；再退到整个模板。
        found = await _attempt(version, None, "version")
        if found is not None:
            return found
    found = await _attempt(None, None, "key")
    if found is not None:
        return found
    return TemplateEstimate(None, last_samples, "insufficient", 0.0)


async def template_model_estimates(
    *,
    key: str,
    version: str | None,
    models: Sequence[str],
    window_days: int = 30,
    min_samples: int = 3,
) -> tuple[ModelTemplateEstimate, ...]:
    """多模型模板：**每个模型各算一份**，不回退到别的模型。

    这里的数用于展示「各模型区间」，所以不能像单模型预估那样跨模型回退 ——
    那会把别的模型的价格混进来，区间也就不再是模型之间的差异。每个模型只允许
    「当前模型当前版本 → 当前模型跨版本」两档，仍不足就标记 `insufficient`，
    由调用方决定区间覆盖了几个模型。
    """
    since = datetime.now(tz=UTC) - timedelta(days=window_days)
    estimates: list[ModelTemplateEstimate] = []
    seen: set[str] = set()
    for raw in models:
        name = (raw or "").strip()
        if not name or name in seen:
            continue
        seen.add(name)
        scope: ModelEstimateScope = "model" if version is not None else "model_key"
        samples, total, converted = await _template_samples(
            key=key, version=version, model=name, since=since
        )
        if samples < min_samples and version is not None:
            samples, total, converted = await _template_samples(
                key=key, version=None, model=name, since=since
            )
            scope = "model_key"
        found = _estimate_from(samples, total, converted, scope, min_samples)
        estimates.append(
            ModelTemplateEstimate(
                model=name,
                amount_fen=found.amount_fen if found is not None else None,
                samples=samples,
                scope=scope if found is not None else "insufficient",
                converted_share=found.converted_share if found is not None else 0.0,
            )
        )
    return tuple(estimates)


async def usage_cost(query: CostQuery) -> CostAggregate:
    async with get_session_factory()() as session:
        stmt = select(GenerationChargeEvent).where(
            GenerationChargeEvent.occurred_at >= query.start_at,
            GenerationChargeEvent.occurred_at < query.end_at,
        )
        if query.owner_id is not None:
            stmt = stmt.where(GenerationChargeEvent.owner_id == query.owner_id)
        rows = list((await session.scalars(stmt)).all())
        names = await user_names(session, sorted({row.owner_id for row in rows}))

    # 任务身份是 (source, task_id)：两个来源的同名 id 不是同一个任务，金额不能合并。
    per_task: dict[tuple[str, str], list[GenerationChargeEvent]] = {}
    for row in rows:
        per_task.setdefault((row.source, row.task_id), []).append(row)

    trend: dict[str, _Tally] = {}
    by_user: dict[str, _Tally] = {}
    by_template: dict[str, _Tally] = {}
    total = actual = converted = 0
    covered = uncovered = 0

    for events in per_task.values():
        ordered = _ordered(events)
        net = [item for item in ordered if item.stage in _NET_STAGES]
        effective = _effective_kind(net)
        amount = _net_amount(effective)
        # 覆盖 = 有净额事件且金额全都已知。只有预估 / 金额未知的任务算「未覆盖」，
        # 一条事件都没有的任务两个数都不计（前端显示「—」）。
        is_covered = amount is not None
        covered += 1 if is_covered else 0
        uncovered += 0 if is_covered else 1
        # 未知金额对总额的贡献是「没有」，不是 0 元。
        value = 0 if amount is None else amount
        is_converted = bool(effective) and effective[0].kind == "credits"
        total += value
        if is_converted:
            converted += value
        else:
            actual += value

        moment = (effective or ordered)[-1].occurred_at
        trend.setdefault(_bucket(moment, query.granularity), _Tally()).add(
            value, converted=is_converted
        )

        owner_id = ordered[0].owner_id
        by_user.setdefault(owner_id, _Tally(names.get(owner_id, owner_id))).add(
            value, converted=is_converted
        )

        template_key = ordered[0].template_key or _UNTEMPLATED
        template_label = ordered[0].template_name or ordered[0].template_key or _UNTEMPLATED_LABEL
        by_template.setdefault(template_key, _Tally(template_label)).add(
            value, converted=is_converted
        )

    return CostAggregate(
        total_fen=total,
        actual_fen=actual,
        converted_fen=converted,
        covered_tasks=covered,
        uncovered_tasks=uncovered,
        trend=tuple(
            CostBucket(key, tally.amount_fen, tally.actual_fen, tally.converted_fen)
            for key, tally in sorted(trend.items())
        ),
        by_user=tuple(
            CostGroup(
                key,
                tally.label,
                tally.amount_fen,
                tally.actual_fen,
                tally.converted_fen,
                tally.tasks,
            )
            for key, tally in sorted(by_user.items(), key=lambda pair: -pair[1].amount_fen)
        ),
        by_template=tuple(
            CostGroup(
                key,
                tally.label,
                tally.amount_fen,
                tally.actual_fen,
                tally.converted_fen,
                tally.tasks,
            )
            for key, tally in sorted(by_template.items(), key=lambda pair: -pair[1].amount_fen)
        ),
    )


async def pending_settlements(
    *, lookback_hours: int = 24, limit: int = 200
) -> tuple[PendingSettlement, ...]:
    since = datetime.now(tz=UTC) - timedelta(hours=lookback_hours)
    async with get_session_factory()() as session:
        estimated = list(
            (
                await session.scalars(
                    select(GenerationChargeEvent)
                    .where(
                        GenerationChargeEvent.stage == "estimate",
                        GenerationChargeEvent.occurred_at >= since,
                    )
                    .order_by(GenerationChargeEvent.occurred_at.desc())
                )
            ).all()
        )
        settled_rows = (
            await session.execute(
                select(GenerationChargeEvent.source, GenerationChargeEvent.task_id).where(
                    GenerationChargeEvent.stage.in_(_NET_STAGES),
                    GenerationChargeEvent.occurred_at >= since,
                )
            )
        ).all()
    settled_tasks = {(source, task_id) for source, task_id in settled_rows}
    seen: set[tuple[str, str]] = set()
    items: list[PendingSettlement] = []
    for row in estimated:
        identity = (row.source, row.task_id)
        if identity in settled_tasks or identity in seen:
            continue
        seen.add(identity)
        items.append(
            PendingSettlement(
                source=row.source,
                task_id=row.task_id,
                owner_id=row.owner_id,
                provider=row.provider,
                model=row.model,
                external_ref=row.external_ref,
                kind=row.kind,  # type: ignore[arg-type]
                template_key=row.template_key,
                template_version=row.template_version,
                template_name=row.template_name,
                billing_mode=row.billing_mode,
            )
        )
    return tuple(items[:limit])


async def recent_settled(
    *, providers: Sequence[str], lookback_hours: int = 24, limit: int = 200
) -> tuple[SettledCandidate, ...]:
    names = [item for item in dict.fromkeys(providers) if item]
    if not names:
        return ()
    since = datetime.now(tz=UTC) - timedelta(hours=lookback_hours)
    async with get_session_factory()() as session:
        rows = list(
            (
                await session.scalars(
                    select(GenerationChargeEvent)
                    .where(
                        GenerationChargeEvent.provider.in_(names),
                        GenerationChargeEvent.stage == "settled",
                        GenerationChargeEvent.occurred_at >= since,
                    )
                    .order_by(GenerationChargeEvent.occurred_at.desc())
                    .limit(limit)
                )
            ).all()
        )
    return tuple(
        SettledCandidate(
            source=row.source,
            task_id=row.task_id,
            owner_id=row.owner_id,
            provider=row.provider,
            model=row.model,
            external_ref=row.external_ref,
            kind=row.kind,  # type: ignore[arg-type]
            template_key=row.template_key,
            template_version=row.template_version,
            template_name=row.template_name,
            billing_mode=row.billing_mode,
        )
        for row in rows
    )


__all__ = [
    "bucket_keys",
    "pending_settlements",
    "recent_settled",
    "shanghai_day_window",
    "shanghai_today",
    "task_costs",
    "template_estimate",
    "template_model_estimates",
    "usage_cost",
]
"""用量看板的聚合服务。

它**不认识**任何一张业务表：视频、生图、将来的音频，各自实现一份
`core.ports.usage_metrics` 的读取器并注册进来，这里只负责把各来源的结果合并。

## 合并的三条规则

1. **数相加，标签取可读的那个**。同一个模型可能被视频和生图两边都用，
   按 `(维度, 键)` 合并成一行；标签优先保留「可读名」而不是退化成 ID。
2. **趋势补零**。来源方只报「有数据的桶」，空的那天由这里补一个 0 ——
   否则折线会跳过没做生成的那天，看起来像「那天没生成过」而不是「那天是 0」。
3. **越权降级而不是 403**。详见 `_resolve_scope` 的注释。

## 花费是次要数据源

花费来自 `core.ports.billing`，未接上或读失败时一律按**未知**处理（`amountFen`
为 null、状态 `unknown`），看板本身照常出数 —— 计费表缺失 / 迁移没跑 /
数据库抖动都不该让统计页 500。
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, date, datetime, time, timedelta

from core.context import CurrentUser
from core.exceptions import BadRequest
from core.logging import get_logger
from core.ports.billing import CostBucket, CostGroup, CostQuery, TaskCost, billing
from core.ports.host import SourceFailure, call_sources
from core.ports.template_directory import published_templates_between
from core.ports.usage_metrics import (
    TemplateUsageStat,
    UsageBreakdownItem,
    UsageQuery,
    UsageRecord,
    as_utc,
    usage_metrics_providers,
)
from core.response import Page, PageParams
from infra.billing.read import bucket_keys, shanghai_day_window, shanghai_today
from modules.usage.permissions import READ_ALL
from modules.usage.schema import (
    UsageBreakdownItemOut,
    UsageCostGroupOut,
    UsageCostItemOut,
    UsageCostOut,
    UsageCostSummaryOut,
    UsageCostTrendPointOut,
    UsageGranularity,
    UsageOverviewOut,
    UsageRecordOut,
    UsageScope,
    UsageSourceOut,
    UsageSummaryOut,
    UsageTemplateAuthorOut,
    UsageTemplateAuthorsOut,
    UsageTemplateItemOut,
    UsageTemplateSourceOut,
    UsageTemplateUserOut,
    UsageTrendPointOut,
)

logger = get_logger(__name__)

#: 默认区间（天）。看板默认看最近一个月 —— 再短看不出趋势，再长没人等。
DEFAULT_RANGE_DAYS = 30

#: 明细只支持前 N 条：各来源要按 `offset+limit` 全量取回再合并，
#: 页码无上界时一个请求就能把几千万行拉进进程。
MAX_RECORD_OFFSET = 10_000

#: 单次查询允许的最大区间（天）。看板是给人看的统计，不是数据仓库；
#: 一年以上的区间几乎没人看，却会把整张表扫一遍。
MAX_RANGE_DAYS = 366


def _utc_today() -> date:
    """UTC 日历的「今天」：用量来源按 `created_at`（UTC）归日，默认区间跟它走。"""
    return datetime.now(UTC).date()


def _clamp_days(
    start: date | None, end: date | None, *, default_end: date
) -> tuple[date, date, bool]:
    """把一对「日期」收敛成有序、未超长的区间（`end` 含）。

    默认右端由调用方给：计数侧是 UTC 的今天，花费侧是上海的今天 —— 两边各自
    与自己归日用的那张日历对齐，其余的收敛规则（写反互换、超长截断）只有一份。
    """
    resolved_end = end or default_end
    resolved_start = start or (resolved_end - timedelta(days=DEFAULT_RANGE_DAYS - 1))
    if resolved_start > resolved_end:
        # 区间写反了：当作反过来读，比报错更省事（两个日期都是用户自己填的）
        resolved_start, resolved_end = resolved_end, resolved_start
    earliest = resolved_end - timedelta(days=MAX_RANGE_DAYS - 1)
    clamped = resolved_start < earliest
    if clamped:
        resolved_start = earliest
    return resolved_start, resolved_end, clamped


class UsageService:
    """用量看板的聚合层。"""

    def __init__(self, actor: CurrentUser) -> None:
        self._actor = actor

    # ------------------------------------------------------------------ #
    # 区间与范围
    # ------------------------------------------------------------------ #
    def _resolve_scope(self, scope: UsageScope) -> UsageScope:
        """越权请求降级为「只看自己」，而不是 403。

        为什么不是 403：前端只在持有 `usage:read:all` 时才显示「全部成员」这个
        选项，正常操作路径不会越权。但如果有人直接改了 URL 参数，403 会让整页
        报错 —— 而他本来想看的那部分数据（自己的）**是能看**的。降级之后把实际
        生效的 scope 如实写回响应，页面据此提示「当前只看自己」。
        """
        if scope == UsageScope.ALL and not self._actor.has(READ_ALL):
            return UsageScope.MINE
        return scope

    def _resolve_days(
        self, start: date | None, end: date | None
    ) -> tuple[date, date, bool]:
        """把「日期」口径的入参收敛成一对有序、未超长的日期（`end` 含）。

        默认右端是 **UTC** 的今天：用量来源按 `created_at`（UTC）归日。
        """
        return _clamp_days(start, end, default_end=_utc_today())

    def _resolve_cost_days(
        self, start: date | None, end: date | None
    ) -> tuple[date, date, bool]:
        """花费的日期区间：同一套收敛规则，但默认右端是 **上海日历** 的今天。

        计数侧（`_resolve_days`）不动：用量按 UTC 归日，改它的默认值会让总览的
        区间跟着变。花费按上海归日，所以「今天」也只能是上海今天，否则 UTC
        16:00–24:00（上海次日 00:00–08:00）这段的扣费整段落在默认区间外。
        """
        return _clamp_days(start, end, default_end=shanghai_today())

    def _resolve_range(
        self, start: date | None, end: date | None
    ) -> tuple[datetime, datetime, bool]:
        """把「日期」口径的区间收敛成 UTC 的闭区间。

        `end` 是**含**的：传 `2026-11-22` 表示含 11-22 当天。用量来源按 UTC 归日
        （`created_at` 本身就是 UTC），所以这里保持 UTC 日边界。
        """
        resolved_start, resolved_end, clamped = self._resolve_days(start, end)
        return (
            datetime.combine(resolved_start, time.min, tzinfo=UTC),
            datetime.combine(resolved_end, time.max, tzinfo=UTC),
            clamped,
        )

    def _resolve_cost_range(
        self, start: date | None, end: date | None
    ) -> tuple[datetime, datetime]:
        """花费的取数窗口：同一套日期口径，整段按 **上海日历日** 切（半开区间）。

        花费按实际扣费时间的上海日归日（`infra.billing.read._bucket`），取数窗口
        必须用同一张日历，**「今天」也不例外**。沿用 UTC 日边界会让两端各偏 8 小时
        —— 首日上海 00:00–08:00 的扣费读不到（UTC 还是前一天），而末日之后上海
        那半天（UTC 还是末日）却被算成末日；不传 `end` 时同理：UTC 16:00–24:00
        （上海次日 00:00–08:00）按 UTC 的今天收口，上海「今天」整段不在区间里。
        日期本身（写反、超长）的收敛规则与用量侧共用 `_clamp_days`，只有默认
        右端的「今天」各按各的日历（`_resolve_cost_days` / `_resolve_days`）。
        """
        resolved_start, resolved_end, _clamped = self._resolve_cost_days(start, end)
        return shanghai_day_window(resolved_start, resolved_end)

    def _query(
        self,
        scope: UsageScope,
        start_at: datetime,
        end_at: datetime,
        granularity: UsageGranularity,
        *,
        limit: int = 0,
        offset: int = 0,
    ) -> UsageQuery:
        return UsageQuery(
            actor_id=self._actor.id,
            can_read_all=scope == UsageScope.ALL,
            scope=scope.value,
            start=start_at,
            end=end_at,
            granularity=granularity.value,
            limit=limit,
            offset=offset,
        )

    # ------------------------------------------------------------------ #
    # 总览
    # ------------------------------------------------------------------ #
    async def overview(
        self,
        *,
        start: date | None = None,
        end: date | None = None,
        granularity: UsageGranularity = UsageGranularity.DAY,
        scope: UsageScope = UsageScope.MINE,
    ) -> UsageOverviewOut:
        """一次拿齐汇总 / 趋势 / 构成。

        合成一个接口而不是拆成 summary / trend / breakdown 三个：这三个问题
        问的是同一个区间、同一个范围，拆开就要跑三遍聚合，还可能出现
        「三份数据来自三个不同时刻」的自相矛盾。
        """
        effective_scope = self._resolve_scope(scope)
        start_at, end_at, clamped = self._resolve_range(start, end)
        query = self._query(effective_scope, start_at, end_at, granularity)

        # 各来源并发取数：串行会把首屏延迟相加；每个 provider 自己开 session，
        # 结果仍各自是同一时刻的快照（跨来源不保证同一快照，见 L7）。
        # **一个来源失败不影响其余来源**（`call_sources`）—— 否则视频那一路
        # 挂了就整个看板 500，而生图那一路的数据是好的。
        ok, failures = await call_sources(
            usage_metrics_providers(),
            lambda provider: provider.aggregate(query),
        )
        aggregates = [aggregate for _key, aggregate in ok]

        summary = self._merge_summary(
            aggregates,
            start_at,
            end_at,
            granularity,
            effective_scope,
            clamped=clamped,
            failures=failures,
        )
        trend = self._merge_trend(aggregates, start_at, end_at, granularity)
        breakdown = self._merge_breakdown(aggregates, summary.total)
        return UsageOverviewOut(
            summary=summary,
            trend=trend,
            breakdown=breakdown,
            template_users=self._merge_template_users(aggregates),
            # 取数失败的来源也要列出来：少了它，用户看到的是「这一路本来就是 0」
            # —— 把故障伪装成没有数据，比报错更难查。
            sources=sorted(
                [agg.source for agg in aggregates] + [item.source for item in failures]
            ),
        )

    def _merge_summary(
        self,
        aggregates: list,
        start_at: datetime,
        end_at: datetime,
        granularity: UsageGranularity,
        scope: UsageScope,
        clamped: bool = False,
        failures: Sequence[SourceFailure] = (),
    ) -> UsageSummaryOut:
        total = succeeded = failed = pending = quantity = duration_sec = 0
        sources: list[UsageSourceOut] = []
        for agg in aggregates:
            item = agg.summary
            total += item.total
            succeeded += item.succeeded
            failed += item.failed
            pending += item.pending
            quantity += item.quantity
            duration_sec += item.duration_sec
            sources.append(
                UsageSourceOut(
                    source=agg.source,
                    total=item.total,
                    succeeded=item.succeeded,
                    failed=item.failed,
                    pending=item.pending,
                    quantity=item.quantity,
                    duration_sec=item.duration_sec,
                )
            )
        # 取数失败的来源也进分项：数字全 0，但带 error —— 前端据此显示
        # 「这一路没取到」，而不是让用户以为这段时间真的没有用量。
        for item in failures:
            sources.append(
                UsageSourceOut(
                    source=item.source,
                    total=0,
                    succeeded=0,
                    failed=0,
                    pending=0,
                    quantity=0,
                    duration_sec=0,
                    error=item.error,
                )
            )
        video_succeeded = next(
            (item.succeeded for item in sources if item.source == "video"), 0
        )
        return UsageSummaryOut(
            start=start_at,
            end=end_at,
            granularity=granularity,
            scope=scope,
            total=total,
            succeeded=succeeded,
            failed=failed,
            pending=pending,
            success_rate=(succeeded / total) if total else 0.0,
            quantity=quantity,
            duration_sec=duration_sec,
            # 平均单条视频时长：分母只算视频来源的成功数，生图成功会把均值稀释。
            avg_duration_sec=(duration_sec / video_succeeded) if video_succeeded else 0.0,
            sources=sources,
            clamped=clamped,
        )

    def _merge_trend(
        self,
        aggregates: list,
        start_at: datetime,
        end_at: datetime,
        granularity: UsageGranularity,
    ) -> list[UsageTrendPointOut]:
        merged: dict[str, UsageTrendPointOut] = {}
        for agg in aggregates:
            for point in agg.trend:
                current = merged.get(point.bucket)
                if current is None:
                    merged[point.bucket] = UsageTrendPointOut(
                        bucket=point.bucket,
                        total=point.total,
                        succeeded=point.succeeded,
                        failed=point.failed,
                        pending=point.pending,
                        quantity=point.quantity,
                        duration_sec=point.duration_sec,
                    )
                    continue
                current.total += point.total
                current.succeeded += point.succeeded
                current.failed += point.failed
                current.pending += point.pending
                current.quantity += point.quantity
                current.duration_sec += point.duration_sec
        # 补零：来源方只报有数据的桶，空的天由这里补，否则折线会「跳过」那天
        for bucket in _bucket_keys(start_at, end_at, granularity):
            merged.setdefault(bucket, _zero_point(bucket))
        return [merged[key] for key in sorted(merged)]

    def _merge_breakdown(self, aggregates: list, total: int) -> list[UsageBreakdownItemOut]:
        merged: dict[tuple[str, str], UsageBreakdownItem] = {}
        for agg in aggregates:
            for item in agg.breakdown:
                key = (item.dimension, item.key)
                current = merged.get(key)
                if current is None:
                    merged[key] = UsageBreakdownItem(
                        dimension=item.dimension,
                        key=item.key,
                        label=item.label,
                        source=item.source,
                        total=item.total,
                        quantity=item.quantity,
                        duration_sec=item.duration_sec,
                    )
                    continue
                current.total += item.total
                current.quantity += item.quantity
                current.duration_sec += item.duration_sec
                current.label = _pick_label(current.label, current.key, item.label)
        result = [
            UsageBreakdownItemOut(
                dimension=item.dimension,
                key=item.key,
                label=item.label,
                total=item.total,
                quantity=item.quantity,
                duration_sec=item.duration_sec,
                share=(item.total / total) if total else 0.0,
            )
            for item in merged.values()
        ]
        result.sort(key=lambda row: (row.dimension, -row.total, row.label))
        return result

    def _merge_template_users(self, aggregates: list) -> list[UsageTemplateUserOut]:
        """跨来源合并「模板 × 使用人」；同一格只保留一份数字。"""
        merged: dict[tuple[str, str], UsageTemplateUserOut] = {}
        for agg in aggregates:
            for item in agg.template_users:
                key = (item.template_key, item.owner_id)
                current = merged.get(key)
                if current is None:
                    merged[key] = UsageTemplateUserOut(
                        template_key=item.template_key,
                        template_name=item.template_name,
                        owner_id=item.owner_id,
                        owner_name=item.owner_name,
                        total=item.total,
                        succeeded=item.succeeded,
                        quantity=item.quantity,
                    )
                    continue
                current.total += item.total
                current.succeeded += item.succeeded
                current.quantity += item.quantity
                current.template_name = _pick_label(
                    current.template_name,
                    current.template_key,
                    item.template_name,
                )
                current.owner_name = _pick_label(
                    current.owner_name,
                    current.owner_id,
                    item.owner_name,
                )
        return sorted(
            merged.values(),
            key=lambda item: (-item.total, item.template_key, item.owner_id),
        )

    # ------------------------------------------------------------------ #
    # 封装（模板）用量
    # ------------------------------------------------------------------ #
    async def template_authors(
        self,
        *,
        start: date | None = None,
        end: date | None = None,
        scope: UsageScope = UsageScope.MINE,
    ) -> UsageTemplateAuthorsOut:
        """区间内首次公开发布的封装（模板规格）：按作者汇总 + 每张模板的区间用量。

        口径：
        - 模板清单按首次公开发布时间落在 UTC 闭区间筛选（目录端口保证：
          已软删除、从未发布的草稿/测试中不计入；曾首发后下架的仍计入）；
        - 每张模板的尝试 / 成功 / 失败 / 进行中 / 成功率是该模板在区间内**被所有人
          生成**的合计（`cross_actor=True`），不是当前账号发起的量——作者看的是
          自己模板的整体使用情况，管理员看的是每个作者模板的整体使用情况；
        - `scope=mine` 只看自己的封装；`scope=all` 需要 `usage:read:all`，否则降级；
        - 零使用的模板也列出（使用数据补 0）。
        """
        effective_scope = self._resolve_scope(scope)
        start_at, end_at, clamped = self._resolve_range(start, end)

        templates = await published_templates_between(start_at, end_at)
        if effective_scope == UsageScope.MINE:
            templates = [item for item in templates if item.owner_id == self._actor.id]

        # 使用数据跨发起人统计：只取各来源 aggregate 的 template_stats（按模板），
        # 与 overview 的 scope 语义分开，避免作者的模板只统计到「作者自己发起的任务」。
        query = UsageQuery(
            actor_id=self._actor.id,
            can_read_all=False,
            scope="mine",
            cross_actor=True,
            start=start_at,
            end=end_at,
            granularity="day",
        )
        ok, failures = await call_sources(
            usage_metrics_providers(),
            lambda provider: provider.aggregate(query),
        )
        by_key: dict[str, dict[str, TemplateUsageStat]] = {}
        for source, aggregate in ok:
            for stat in aggregate.template_stats:
                by_key.setdefault(stat.template_key, {})[source] = stat

        grouped: dict[str, list[UsageTemplateItemOut]] = {}
        owner_names: dict[str, str] = {}
        for item in templates:
            if item.owner_name:
                owner_names.setdefault(item.owner_id, item.owner_name)
            source_out = [
                UsageTemplateSourceOut(
                    source=source,
                    total=stat.total,
                    succeeded=stat.succeeded,
                    failed=stat.failed,
                    pending=stat.pending,
                    success_rate=(stat.succeeded / stat.total) if stat.total else 0.0,
                    quantity=stat.quantity,
                    duration_sec=stat.duration_sec,
                )
                for source, stat in sorted(by_key.get(item.template_key, {}).items())
            ]
            total = sum(row.total for row in source_out)
            succeeded = sum(row.succeeded for row in source_out)
            grouped.setdefault(item.owner_id, []).append(
                UsageTemplateItemOut(
                    template_key=item.template_key,
                    template_name=item.name,
                    status=item.status,
                    current_version=item.current_version,
                    first_published_at=as_utc(item.first_published_at),
                    total=total,
                    succeeded=succeeded,
                    failed=sum(row.failed for row in source_out),
                    pending=sum(row.pending for row in source_out),
                    success_rate=(succeeded / total) if total else 0.0,
                    sources=source_out,
                )
            )

        authors: list[UsageTemplateAuthorOut] = []
        for owner_id, items in grouped.items():
            items.sort(
                key=lambda item: (
                    -item.total,
                    -item.succeeded,
                    item.first_published_at,
                    item.template_key,
                )
            )
            authors.append(
                UsageTemplateAuthorOut(
                    owner_id=owner_id,
                    owner_name=owner_names.get(owner_id, ""),
                    template_count=len(items),
                    templates=items,
                )
            )
        authors.sort(
            key=lambda author: (
                -author.template_count,
                -sum(item.total for item in author.templates),
                author.owner_id,
            )
        )

        all_items = [item for author in authors for item in author.templates]
        total = sum(item.total for item in all_items)
        succeeded = sum(item.succeeded for item in all_items)
        return UsageTemplateAuthorsOut(
            start=start_at,
            end=end_at,
            scope=effective_scope,
            clamped=clamped,
            template_count=len(all_items),
            author_count=len(authors),
            total=total,
            succeeded=succeeded,
            failed=sum(item.failed for item in all_items),
            pending=sum(item.pending for item in all_items),
            success_rate=(succeeded / total) if total else 0.0,
            authors=authors,
            # 取数失败的来源也要列出来（同 overview）：少了它会被读成「这一路本来就是 0」。
            sources=sorted(
                [aggregate.source for _key, aggregate in ok]
                + [failure.source for failure in failures]
            ),
        )

    # ------------------------------------------------------------------ #
    # 花费
    # ------------------------------------------------------------------ #
    async def cost(
        self,
        *,
        start: date | None = None,
        end: date | None = None,
        granularity: UsageGranularity = UsageGranularity.DAY,
        scope: UsageScope = UsageScope.MINE,
    ) -> UsageCostOut:
        """区间花费：汇总 + 趋势 + 按人 + 按模板。

        与 `overview` 的入参口径相同（含越权降级），但窗口按**上海日历日**切
        （`_resolve_cost_range`）：计费事件按实际扣费时间的上海日归日，不传
        `end` 时「今天」也是上海日历的今天。数据来自计费端口而不是业务表；
        端口未接上或读失败时返回中性值：看板照常能看用量，只是花费那一块
        显示「暂无数据」。趋势**始终**按区间补零 —— 空数组会让折线没有轴，
        前端只能退化成「这个区间不存在」。
        """
        start_at, end_at = self._resolve_cost_range(start, end)
        effective_scope = self._resolve_scope(scope)
        port = billing()
        if port is None:
            return _neutral_cost(start_at, end_at, granularity)
        try:
            aggregate = await port.usage_cost(
                CostQuery(
                    start_at=start_at,
                    end_at=end_at,
                    granularity="week" if granularity == UsageGranularity.WEEK else "day",
                    owner_id=self._actor.id if effective_scope == UsageScope.MINE else None,
                )
            )
        except Exception:  # noqa: BLE001 - 次要数据源不可用只能降级，不能让看板跟着挂
            logger.warning("读取用量花费失败，按未知处理", exc_info=True)
            return _neutral_cost(start_at, end_at, granularity)
        return UsageCostOut(
            summary=UsageCostSummaryOut(
                total_fen=aggregate.total_fen,
                actual_fen=aggregate.actual_fen,
                converted_fen=aggregate.converted_fen,
                covered_tasks=aggregate.covered_tasks,
                uncovered_tasks=aggregate.uncovered_tasks,
            ),
            trend=_merge_cost_trend(aggregate.trend, start_at, end_at, granularity),
            by_user=[_cost_group(item) for item in aggregate.by_user],
            by_template=[_cost_group(item) for item in aggregate.by_template],
        )

    # ------------------------------------------------------------------ #
    # 明细
    # ------------------------------------------------------------------ #
    async def records(
        self,
        *,
        start: date | None = None,
        end: date | None = None,
        scope: UsageScope = UsageScope.MINE,
        params: PageParams | None = None,
    ) -> Page[UsageRecordOut]:
        """用量明细（跨来源合并后分页）。"""
        page_params = params or PageParams()
        if page_params.offset > MAX_RECORD_OFFSET:
            raise BadRequest(
                f"用量明细最多翻到第 {MAX_RECORD_OFFSET // page_params.page_size + 1} 页；"
                "更早的数据请缩小时间范围后导出"
            )
        effective_scope = self._resolve_scope(scope)
        start_at, end_at, _ = self._resolve_range(start, end)
        query = self._query(
            effective_scope,
            start_at,
            end_at,
            UsageGranularity.DAY,
            limit=page_params.limit,
            offset=page_params.offset,
        )

        # 同样逐来源隔离：一路取数失败不该让整个明细接口 500。
        ok, _failures = await call_sources(
            usage_metrics_providers(),
            lambda provider: provider.records(query),
        )
        collected: list[UsageRecord] = []
        total = 0
        for _key, page in ok:
            total += page.total
            collected.extend(page.items)

        # 各来源各自排序，合并后必须再排一次，否则跨来源的页码会乱
        # （视频按时间排完，生图排在后面 —— 但全局顺序应该是按时间的）。
        collected.sort(key=lambda record: (as_utc(record.created_at), record.id), reverse=True)
        window = collected[page_params.offset : page_params.offset + page_params.limit]
        costs = await _load_costs(window)
        items = [
            UsageRecordOut(
                id=record.id,
                source=record.source,
                title=record.title,
                status=record.status,
                model_id=record.model_id,
                model_name=record.model_name,
                quantity=record.quantity,
                duration_sec=record.duration_sec,
                created_at=record.created_at,
                owner_id=record.owner_id,
                owner_name=record.owner_name,
                detail_url=record.detail_url,
                template_key=record.template_key,
                template_name=record.template_name,
                cost=_cost_item(costs.get(record.source, {}).get(record.id)),
            )
            for record in window
        ]
        return Page.create(items, total, page_params)


def _zero_point(bucket: str) -> UsageTrendPointOut:
    """一个没有数据的桶。

    出参契约里所有字段都是必填（没有默认值），所以补零必须**显式**给全
    0 —— 少给一个字段就是构造失败，而不是「缺一个数」。
    """
    return UsageTrendPointOut(
        bucket=bucket,
        total=0,
        succeeded=0,
        failed=0,
        pending=0,
        quantity=0,
        duration_sec=0,
    )


def _zero_cost_point(bucket: str) -> UsageCostTrendPointOut:
    """一个没花钱的桶（口径同 `_zero_point`：显式给全 0）。"""
    return UsageCostTrendPointOut(
        bucket=bucket,
        amount_fen=0,
        actual_fen=0,
        converted_fen=0,
    )


def _merge_cost_trend(
    trend: tuple[CostBucket, ...],
    start_at: datetime,
    end_at: datetime,
    granularity: UsageGranularity,
) -> list[UsageCostTrendPointOut]:
    """花费趋势补零。

    计费读模型只报「有事件的桶」；空的那天由这里补 0 —— 与用量趋势同一个
    理由：折线跳过一天会被读成「那天没花钱」，而不是「那天花了 0」。

    轴的唯一来源是 `infra.billing.read.bucket_keys`（`Asia/Shanghai`，周取
    周一）：它与读模型给事件归日用的是同一套规则，与取数窗口也是同一张日历，
    所以轴上恰好是请求的那几天（含两端），不多一列也不少一列。
    """
    axis = bucket_keys(
        start_at,
        end_at,
        "week" if granularity == UsageGranularity.WEEK else "day",
    )
    merged = {bucket: _zero_cost_point(bucket) for bucket in axis}
    for item in trend:
        point = merged.get(item.bucket)
        if point is None:
            # 同一口径下不会发生：轴覆盖了区间里事件可能落到的每一个桶。
            # 真出现说明端口与轴不是一套日历，多画一列会把区间外的钱算进来。
            logger.warning("用量花费的桶不在请求区间内，已忽略 bucket=%s", item.bucket)
            continue
        point.amount_fen = item.amount_fen
        point.actual_fen = item.actual_fen
        point.converted_fen = item.converted_fen
    return [merged[bucket] for bucket in axis]


def _cost_group(item: CostGroup) -> UsageCostGroupOut:
    """端口的一组（按人 / 按模板）→ 出参。两处共用一份映射，口径不会漂。"""
    return UsageCostGroupOut(
        key=item.key,
        label=item.label,
        amount_fen=item.amount_fen,
        actual_fen=item.actual_fen,
        converted_fen=item.converted_fen,
        tasks=item.tasks,
    )


def _neutral_cost(
    start_at: datetime,
    end_at: datetime,
    granularity: UsageGranularity,
) -> UsageCostOut:
    """没有计费数据时的中性值：全零汇总、补零趋势与空分解。

    `amount_fen` 为 null 说的是「不知道这一条花了多少」；这里已经是聚合，
    没有可 null 的单条金额 —— 全 0 表示「读不出任何花费」，前端据空列表
    显示「暂无数据」。中性的是**数字**，不是趋势的形状：轴照样按区间补齐，
    否则折线没有可画的东西。
    """
    return UsageCostOut(
        summary=UsageCostSummaryOut(
            total_fen=0,
            actual_fen=0,
            converted_fen=0,
            covered_tasks=0,
            uncovered_tasks=0,
        ),
        trend=_merge_cost_trend((), start_at, end_at, granularity),
        by_user=[],
        by_template=[],
    )


def _cost_item(cost: TaskCost | None) -> UsageCostItemOut:
    """端口结果 → 明细里的花费。没有记录就是 `unknown`，不是 0。

    明细不按 `billing_mode` 做「免费队列」覆盖：生图作业没有这个字段。供应商
    明确上报 0 元时照抄 `settled + 0`（前端显示 ¥0.00），不改成 `free`。
    """
    if cost is None:
        return UsageCostItemOut()
    return UsageCostItemOut(
        amount_fen=cost.amount_fen,
        state=cost.state,
        kind=cost.kind,
        converted=cost.converted,
        refunded_fen=cost.refunded_fen,
        occurred_at=cost.occurred_at,
    )


async def _load_costs(records: list[UsageRecord]) -> dict[str, dict[str, TaskCost]]:
    """按来源批量取一页记录的花费：`{source: {task_id: cost}}`。

    计费是**次要数据源**：端口没接上、或读失败时返回空表，调用方按「没有计费
    数据」处理 —— 事件表缺列 / 迁移没跑 / 数据库抖动都不该让明细页 500。

    一次来源一次查询（不是逐条）：一页最多几十条，逐条查会把延迟按条数相加。
    `asyncio.CancelledError` 继承自 `BaseException`，下面的 `except Exception`
    捕不到它，取消语义不受影响。
    """
    port = billing()
    if port is None or not records:
        return {}
    by_source: dict[str, list[str]] = {}
    for record in records:
        by_source.setdefault(record.source, []).append(record.id)
    costs: dict[str, dict[str, TaskCost]] = {}
    for source in sorted(by_source):
        try:
            costs[source] = await port.task_costs(
                source=source, task_ids=by_source[source]
            )
        except Exception:  # noqa: BLE001 - 次要数据源不可用只能降级，不能让明细页跟着挂
            logger.warning(
                "读取用量明细花费失败，按未知处理 source=%s count=%d",
                source,
                len(by_source[source]),
                exc_info=True,
            )
            costs[source] = {}
    return costs


def _bucket_keys(
    start_at: datetime,
    end_at: datetime,
    granularity: UsageGranularity,
) -> list[str]:
    """区间内应有的全部时间桶（**用量**趋势补零用）。

    口径必须跟来源的桶一致：`core.ports.usage_metrics.bucket_key` 把
    `created_at`（UTC）按 **UTC 日历**归日，所以补零轴也按 UTC 走。换成上海
    日历会让「来源给的桶」和「补零的轴」各用一套日历 —— 那是这次花费侧修掉
    的同一个毛病，不能搬到用量上。

    花费趋势的轴在 `infra.billing.read.bucket_keys`（`Asia/Shanghai`），因为
    计费事件本来就按上海归日。两边各自与自己的事件口径对齐。
    """
    keys: list[str] = []
    cursor = start_at
    step = timedelta(days=7 if granularity == UsageGranularity.WEEK else 1)
    if granularity == UsageGranularity.WEEK:
        cursor = cursor - timedelta(days=cursor.weekday())
    while cursor <= end_at:
        keys.append(cursor.strftime("%Y-%m-%d"))
        cursor += step
    return keys


def _pick_label(current: str, key: str, candidate: str) -> str:
    """合并标签时优先保留「可读名」，不要退化成 ID。

    生图记录没有使用人可读名（`image_jobs` 只存了 `owner_id`），视频记录有。
    两个来源合并时如果先到的是生图那侧，标签就会是 ID —— 这里把有名字的那侧补上。
    """
    if current and current != key:
        return current
    if candidate and candidate != key:
        return candidate
    return current or candidate


__all__ = ["DEFAULT_RANGE_DAYS", "MAX_RANGE_DAYS", "UsageService"]

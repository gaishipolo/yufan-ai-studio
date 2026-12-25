"""用量看板的出入参契约。

## 口径（前端拿到的每个数字是什么意思）

- **尝试次数 `total`**：区间内发起过的生成任务数。失败与进行中也算。
- **已产出 `quantity`**：真正拿到手的数量（视频条数 / 图片张数）。失败的不算。
- **已产出时长 `durationSec`**：成功视频的时长之和（秒）。失败的不算。
- **成功率 `successRate`**：`succeeded / total`；`total` 为 0 时是 0。

这套口径与 `core.ports.usage_metrics` 里的约定一致，来源方（视频 / 生图）
各自按同一套规则算，看板只做相加。

## 为什么分成 `summary` / `trend` / `breakdown` 三块

三块回答的是三个不同的问题，粒度和维度都不一样，硬塞进一张表会逼着前端
在后端已经算好的数据里重新聚合 —— 那样后端的统计逻辑就会有两份实现。

## 所有字段都是必填

这里的数字**永远**有一个值（没有数据就是 0，不是 null）。所以 schema 里刻意
不给默认值 —— 有默认值会让 openapi 生成器把它们标成可选，前端就得到处写
`?? 0`，而那些 `?? 0` 里总有一天会漏掉一个，那一格就会显示 `undefined`。
"""

from __future__ import annotations

from enum import StrEnum
from typing import Literal

from pydantic import Field

from core.schema import CamelModel, UtcDateTime


class UsageScope(StrEnum):
    """数据范围。"""

    MINE = "mine"
    ALL = "all"


class UsageGranularity(StrEnum):
    """时间桶粒度。"""

    DAY = "day"
    WEEK = "week"


class UsageDimension(StrEnum):
    """构成维度。"""

    MODEL = "model"
    KIND = "kind"
    OWNER = "owner"
    STATUS = "status"
    TEMPLATE = "template"


class UsageSourceOut(CamelModel):
    """一个来源（视频 / 生图 / 将来接上的音频…）的分项。"""

    source: str = Field(description="来源标识")
    total: int = Field(description="尝试次数")
    succeeded: int = Field(description="已产出次数")
    failed: int = Field(description="失败次数")
    pending: int = Field(description="排队 / 进行中")
    quantity: int = Field(description="已产出数量")
    duration_sec: int = Field(description="已产出视频总时长（秒）")
    error: str | None = Field(
        default=None,
        description="该来源取数失败时的原因；正常时为 null",
    )


class UsageSummaryOut(CamelModel):
    """区间汇总。"""

    start: UtcDateTime = Field(description="区间起点（含）")
    end: UtcDateTime = Field(description="区间终点（含）")
    granularity: UsageGranularity = Field(description="实际使用的时间桶粒度")
    scope: UsageScope = Field(description="**实际生效**的数据范围（越权请求会被降级为 mine）")
    total: int = Field(description="尝试次数")
    succeeded: int = Field(description="已产出次数")
    failed: int = Field(description="失败次数")
    pending: int = Field(description="排队 / 进行中")
    success_rate: float = Field(description="成功率，0-1")
    quantity: int = Field(description="已产出数量合计")
    duration_sec: int = Field(description="已产出视频总时长（秒）")
    avg_duration_sec: float = Field(description="平均单条视频时长（秒）")
    sources: list[UsageSourceOut] = Field(description="各来源分项")
    clamped: bool = Field(
        default=False,
        description="请求区间超过上限（365 天）被服务端截断；前端据此提示而不是画一段空白",
    )


class UsageTrendPointOut(CamelModel):
    """趋势上的一个点（区间内没有数据的那天也会补一个 0）。"""

    bucket: str = Field(description="时间桶键：day=YYYY-MM-DD，week=该周周一")
    total: int = Field(description="尝试次数")
    succeeded: int = Field(description="已产出次数")
    failed: int = Field(description="失败次数")
    pending: int = Field(description="排队 / 进行中")
    quantity: int = Field(description="已产出数量")
    duration_sec: int = Field(description="已产出视频总时长（秒）")


class UsageBreakdownItemOut(CamelModel):
    """构成表的一行。"""

    dimension: UsageDimension = Field(description="维度")
    key: str = Field(description="维度内的稳定键")
    label: str = Field(description="展示名")
    total: int = Field(description="尝试次数")
    quantity: int = Field(description="已产出数量")
    duration_sec: int = Field(description="已产出视频总时长（秒）")
    share: float = Field(description="占全部尝试次数的比例，0-1")


class UsageTemplateUserOut(CamelModel):
    """模板 × 使用人的一格。"""

    template_key: str = Field(description="模板 key")
    template_name: str = Field(description="模板名（提交时快照）")
    owner_id: str = Field(description="使用人 ID")
    owner_name: str = Field(description="使用人可读名；目录不可用时为空")
    total: int = Field(description="尝试次数")
    succeeded: int = Field(description="已产出次数")
    quantity: int = Field(description="已产出数量")


class UsageOverviewOut(CamelModel):
    """看板总览：一次请求拿齐汇总 / 趋势 / 构成 / 模板×使用人。"""

    summary: UsageSummaryOut = Field(description="区间汇总")
    trend: list[UsageTrendPointOut] = Field(description="时间趋势")
    breakdown: list[UsageBreakdownItemOut] = Field(description="构成行")
    template_users: list[UsageTemplateUserOut] = Field(
        description="模板 × 使用人（只含有模板来源的记录）"
    )
    sources: list[str] = Field(description="实际接上的数据来源标识")


# --------------------------------------------------------------------------- #
# 花费
# --------------------------------------------------------------------------- #
# 金额一律整数「分」；`amount_fen` 为 `None` 表示未知，**不是 0**。


class UsageCostItemOut(CamelModel):
    """一条记录的花费。

    形状与任务中心的 `TaskCostOut` 一致（模块之间不互相 import，所以在这里
    定义同形状的一份）。看板明细不做「免费队列」覆盖：生图作业没有
    `billing_mode`，免费与否只有任务侧知道，明细照抄端口的状态。
    """

    amount_fen: int | None = Field(
        default=None, description="净花费（整数分）；null = 未知，不是 0"
    )
    state: Literal["settled", "estimate", "unknown", "free"] = Field(
        default="unknown",
        description="settled 已结算 / estimate 仅预估 / unknown 无数据 / free 免费队列",
    )
    kind: Literal["money", "credits"] | None = Field(
        default=None, description="计费单位：money 现金 / credits 积分；未知为 null"
    )
    converted: bool = Field(
        default=False, description="金额是否由积分按比例换算得出（换算过就有误差）"
    )
    refunded_fen: int = Field(default=0, description="已退回的积分/金额（整数分），无退款为 0")
    occurred_at: UtcDateTime | None = Field(
        default=None, description="花费发生的时刻（UTC）；未知为 null"
    )


class UsageCostSummaryOut(CamelModel):
    """区间花费汇总。

    `coveredTasks` / `uncoveredTasks` 的口径见读模型：有净额事件且金额已知的
    任务算「覆盖」，只有预估 / 金额未知算「未覆盖」，一条事件都没有的任务
    两个数都不计（前端显示「—」）。所以两数之和可能小于区间任务数。
    """

    total_fen: int = Field(description="净花费合计（整数分）")
    actual_fen: int = Field(description="其中实付（非折算）的金额（整数分）")
    converted_fen: int = Field(description="其中由积分按比例折算的金额（整数分）")
    covered_tasks: int = Field(description="金额已知的任务数")
    uncovered_tasks: int = Field(description="只有预估 / 金额未知的任务数")


class UsageCostTrendPointOut(CamelModel):
    """花费趋势上的一个点（区间内没花钱的那天也会补一个 0）。"""

    bucket: str = Field(description="时间桶键：day=YYYY-MM-DD，week=该周周一")
    amount_fen: int = Field(description="净花费（整数分）")
    actual_fen: int = Field(description="实付金额（整数分）")
    converted_fen: int = Field(description="折算金额（整数分）")


class UsageCostGroupOut(CamelModel):
    """花费分解的一行（按用户 / 按模板）。"""

    key: str = Field(description="维度内的稳定键：用户 ID / 模板 key")
    label: str = Field(description="展示名")
    amount_fen: int = Field(description="净花费（整数分）")
    actual_fen: int = Field(description="实付金额（整数分）")
    converted_fen: int = Field(description="折算金额（整数分）")
    tasks: int = Field(description="这一组里的任务数")


class UsageCostOut(CamelModel):
    """用量花费：汇总 + 趋势 + 按人 + 按模板（一次请求拿齐）。"""

    summary: UsageCostSummaryOut = Field(description="区间汇总")
    trend: list[UsageCostTrendPointOut] = Field(description="时间趋势（区间内补零）")
    by_user: list[UsageCostGroupOut] = Field(
        description="按使用人分解；没有 `usage:read:all` 时只有本人"
    )
    by_template: list[UsageCostGroupOut] = Field(
        description="按模板分解；直接生成的任务归到「未使用模板」"
    )


class UsageRecordOut(CamelModel):
    """一条用量明细。"""

    id: str = Field(description="记录 ID")
    source: str = Field(description="来源标识")
    title: str = Field(description="展示标题")
    status: str = Field(description="原始状态")
    model_id: str = Field(description="模型目录 id")
    model_name: str = Field(description="模型可读名")
    quantity: int = Field(description="本次产出数量")
    duration_sec: int = Field(description="视频时长（秒）")
    created_at: UtcDateTime = Field(description="创建时间（UTC）")
    owner_id: str = Field(description="使用人 ID")
    owner_name: str = Field(description="使用人可读名")
    detail_url: str = Field(description="详情页深链接")
    # 与 `summary` 的其它字段同一个理由：出参里一定有这个键（值是 null 表示没有
    # 模板），不给默认值 —— 让契约上「有没有这个字段」不再是一个可选项。
    template_key: str | None = Field(
        description="模板 key（提交时快照）；直接生成时为 null"
    )
    template_name: str | None = Field(
        description="模板名（提交时快照）；直接生成时为 null"
    )
    cost: UsageCostItemOut = Field(
        description="这一条的花费；没有计费数据时 `state` 为 unknown，不要当 0 显示"
    )


# --------------------------------------------------------------------------- #
# 封装（模板）用量
# --------------------------------------------------------------------------- #
# 口径：模板清单按首次公开发布时间（`first_published_at`）落在区间筛选；
# 使用数据是模板在区间内被所有人使用的总量（不按任务发起人过滤）。


class UsageTemplateSourceOut(CamelModel):
    """一张模板在某一路来源（视频 / 生图）上的区间用量。"""

    source: str = Field(description="来源标识")
    total: int = Field(description="尝试次数")
    succeeded: int = Field(description="成功次数")
    failed: int = Field(description="失败次数")
    pending: int = Field(description="排队 / 进行中")
    success_rate: float = Field(description="成功率，0-1")
    quantity: int = Field(description="已产出数量（视频条数 / 图片张数）")
    duration_sec: int = Field(description="已产出视频总时长（秒）")


class UsageTemplateItemOut(CamelModel):
    """区间内首次公开发布的一张模板（封装）及其区间使用数据。"""

    template_key: str = Field(description="模板 key")
    template_name: str = Field(description="模板当前名称")
    status: str = Field(description="模板当前状态：published / testing / disabled")
    current_version: int = Field(description="当前已发布版本号；0 = 从未发布")
    first_published_at: UtcDateTime = Field(description="首次公开发布时间（UTC）")
    total: int = Field(description="尝试次数（所有来源合计）")
    succeeded: int = Field(description="成功次数")
    failed: int = Field(description="失败次数")
    pending: int = Field(description="排队 / 进行中")
    success_rate: float = Field(description="成功率，0-1")
    sources: list[UsageTemplateSourceOut] = Field(
        description="按来源拆分的用量（只含有数据的来源）"
    )


class UsageTemplateAuthorOut(CamelModel):
    """一个封装作者在区间内的首发模板及用量。"""

    owner_id: str = Field(description="作者账号 ID")
    owner_name: str = Field(description="作者可读名；目录不可用时为空")
    template_count: int = Field(description="区间内首次公开发布的模板数")
    templates: list[UsageTemplateItemOut] = Field(description="模板清单（含零使用）")


class UsageTemplateAuthorsOut(CamelModel):
    """封装（模板）用量看板：区间汇总 + 按作者分组。"""

    start: UtcDateTime = Field(description="区间起点（UTC，含当日）")
    end: UtcDateTime = Field(description="区间终点（UTC，含当日）")
    scope: UsageScope = Field(description="**实际生效**的作者范围（越权会被降级为 mine）")
    clamped: bool = Field(description="请求区间超过上限被截断；前端据此提示")
    template_count: int = Field(description="区间内首次公开发布的模板数")
    author_count: int = Field(description="区间内有首次公开发布模板的作者数")
    total: int = Field(description="尝试次数合计")
    succeeded: int = Field(description="成功次数合计")
    failed: int = Field(description="失败次数合计")
    pending: int = Field(description="排队 / 进行中合计")
    success_rate: float = Field(description="成功率，0-1")
    authors: list[UsageTemplateAuthorOut] = Field(description="按作者分组；mine 时只有本人")
    sources: list[str] = Field(description="实际接上的数据来源标识（含取数失败的来源）")


__all__ = [
    "UsageBreakdownItemOut",
    "UsageCostGroupOut",
    "UsageCostItemOut",
    "UsageCostOut",
    "UsageCostSummaryOut",
    "UsageCostTrendPointOut",
    "UsageDimension",
    "UsageGranularity",
    "UsageOverviewOut",
    "UsageRecordOut",
    "UsageScope",
    "UsageSourceOut",
    "UsageSummaryOut",
    "UsageTemplateAuthorOut",
    "UsageTemplateAuthorsOut",
    "UsageTemplateItemOut",
    "UsageTemplateSourceOut",
    "UsageTemplateUserOut",
    "UsageTrendPointOut",
]

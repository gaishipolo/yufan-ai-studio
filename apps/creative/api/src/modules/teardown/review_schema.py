"""内容复盘出入参。字段名与前端 entities/teardown/model/types.ts 一一对应（camelCase）。"""

from __future__ import annotations

from pydantic import Field

from core.schema import CamelModel, UtcDateTime


class ReviewPoolOut(CamelModel):
    """复盘池基线：区间、门槛、样本量与各指标加权值。"""

    start_date: str
    end_date: str
    min_cost: float
    n: int = 0
    cost: float = 0.0
    metrics: dict[str, float | None] = Field(default_factory=dict)


class ReviewItemRefOut(CamelModel):
    """成片引用：id 用于调单片诊断，name 是可读的成片名（内容人认得出）。"""

    id: str
    name: str


class ReviewTermOut(CamelModel):
    """某个维度取值在一个指标上的表现。"""

    term: str
    #: 维度与指标标识：概览的结论列表里每条都要自带，否则前端不知道这条讲的是谁
    dimension: str = ""
    dimension_name: str = ""
    metric: str = ""
    metric_name: str = ""
    n: int = 0
    cost: float = 0.0
    value: float | None = None
    base: float | None = None
    lift: float | None = None
    ci_low: float | None = None
    ci_high: float | None = None
    significant: bool = False
    #: 分周一致性：同向周数 / 有效周数。全同向才允许出「可放大」。
    consistent_slices: int = 0
    total_slices: int = 0
    weekly_lift: list[float] = Field(default_factory=list)
    items: list[ReviewItemRefOut] = Field(default_factory=list)


class ReviewDimensionOut(CamelModel):
    """一个维度 × 一个指标的全部取值。"""

    dimension: str
    dimension_name: str
    metric: str
    metric_name: str
    start_date: str
    end_date: str
    min_cost: float
    pool_n: int = 0
    pool_cost: float = 0.0
    base: float | None = None
    terms: list[ReviewTermOut] = Field(default_factory=list)


class ReviewAlignOptionOut(CamelModel):
    """一个可选的指标：键（调 /dimension 用）与展示名。"""

    key: str
    label: str


class ReviewAlignmentOut(CamelModel):
    """一个维度 + 它允许对齐的指标。

    必须带**指标键**：像「手法·中段」的指标从不进 findings，前端只能从这里拿到
    `metric` 参数，否则拼不出 /review/dimension 的请求。
    """

    key: str
    name: str
    metrics: list[ReviewAlignOptionOut] = Field(default_factory=list)


class ReviewOverviewOut(CamelModel):
    """概览：池基线 + 显著结论（只含置信区间不含 1.0 的）。"""

    pool: ReviewPoolOut
    findings: list[ReviewTermOut] = Field(default_factory=list)
    finding_dimensions: list[str] = Field(default_factory=list)
    #: 可选的「维度 × 指标」组合（键 + 展示名），前端据此渲染选择器
    alignment: list[ReviewAlignmentOut] = Field(default_factory=list)
    notices: list[str] = Field(default_factory=list)


class ReviewFunnelStepOut(CamelModel):
    """漏斗一环：绝对量 + 相对上一环的留存。"""

    key: str
    label: str
    value: float = 0.0
    keep_rate: float | None = None


class ReviewSegmentOut(CamelModel):
    """段落时间轴一段。"""

    label: str
    stage: str = ""
    start_sec: float = 0.0
    end_sec: float = 0.0


class ReviewDailyPointOut(CamelModel):
    """单片逐日：消耗与前 3 秒留存。"""

    stat_date: str
    cost: float = 0.0
    pay: float = 0.0
    roi: float | None = None
    plays: float = 0.0
    rate_3s: float | None = None


class ReviewItemOut(CamelModel):
    """单片诊断：漏斗 + 段落时间轴 + 逐日 + 内容特征。"""

    item_id: str
    yyt_video_id: str = ""
    video_name: str = ""
    report_id: str = ""
    template_revision: int = 0
    duration_sec: float = 0.0
    team_name: str = ""
    group_name: str = ""
    author_name: str = ""
    cate2: str = ""
    cate3: str = ""
    launch_status_text: str = ""
    tags: list[list[str]] = Field(default_factory=list)
    form_tags: list[str] = Field(default_factory=list)
    open_tags: list[str] = Field(default_factory=list)
    mid_tags: list[str] = Field(default_factory=list)
    end_tags: list[str] = Field(default_factory=list)
    content_direction: str = ""
    hook_5s: str = ""
    shot_count: int = 0
    first3_shot_count: int = 0
    avg_shot_sec: float = 0.0
    cost: float = 0.0
    pay: float = 0.0
    roi: float | None = None
    funnel: list[ReviewFunnelStepOut] = Field(default_factory=list)
    segments: list[ReviewSegmentOut] = Field(default_factory=list)
    daily: list[ReviewDailyPointOut] = Field(default_factory=list)


class ReviewExperimentItemOut(CamelModel):
    """实验关联的成片引用。"""

    id: str
    name: str


class ReviewExperimentResultOut(CamelModel):
    """关联成片在日期区间内的聚合表现（口径与复盘一致）。"""

    n: int = 0
    cost: float = 0.0
    metrics: dict[str, float | None] = Field(default_factory=dict)


class ReviewExperimentOut(CamelModel):
    """内容实验台账一条：建议 → 采纳 → 结果。"""

    id: str
    title: str
    hypothesis: str = ""
    status: str
    owner: str = ""
    source_dimension: str = ""
    source_dimension_name: str = ""
    source_term: str = ""
    source_metric: str = ""
    source_metric_name: str = ""
    source_lift: float | None = None
    adopted_at: UtcDateTime | None = None
    result_note: str = ""
    created_by: str = ""
    created_at: UtcDateTime
    updated_at: UtcDateTime
    items: list[ReviewExperimentItemOut] = Field(default_factory=list)
    result: ReviewExperimentResultOut = Field(default_factory=ReviewExperimentResultOut)


class ReviewExperimentCreateIn(CamelModel):
    """新建一条实验建议。"""

    title: str = Field(min_length=1, max_length=120)
    hypothesis: str = Field(default="", max_length=2000)
    source_dimension: str = Field(default="", max_length=32)
    source_term: str = Field(default="", max_length=120)
    source_metric: str = Field(default="", max_length=32)
    source_lift: float | None = None
    owner: str = Field(default="", max_length=60)
    item_ids: list[str] = Field(default_factory=list)


class ReviewExperimentUpdateIn(CamelModel):
    """修改实验：只传要改的字段（itemIds 传了就整体替换关联成片）。"""

    title: str | None = Field(default=None, min_length=1, max_length=120)
    hypothesis: str | None = Field(default=None, max_length=2000)
    status: str | None = None
    owner: str | None = Field(default=None, max_length=60)
    result_note: str | None = Field(default=None, max_length=2000)
    item_ids: list[str] | None = None


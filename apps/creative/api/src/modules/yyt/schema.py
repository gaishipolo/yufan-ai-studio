"""柚柚兔数据接口出参（只读视图）。"""

from __future__ import annotations

from pydantic import Field

from core.schema import CamelModel, UtcDateTime


class PlatformOut(CamelModel):
    id: str
    label: str
    account_count: int = 0
    report_supported: bool = False
    ok: bool = True


class AccountOut(CamelModel):
    id: str
    name: str


class AccountsOut(CamelModel):
    items: list[AccountOut] = Field(default_factory=list)
    total: int = 0
    page: int = 1
    page_size: int = 20


class InvestmentMetricOut(CamelModel):
    key: str
    label: str
    unit: str
    now: float | None = None
    last_week: float | None = None
    rate: float | None = None


class TrendPointOut(CamelModel):
    date: str
    stat_cost: float = 0.0
    pay_order_amount: float = 0.0
    pay_order_count: float = 0.0
    roi: float | None = None


class InvestmentOverviewOut(CamelModel):
    platform: str
    platform_label: str
    advertiser_id: str | None = None
    advertiser_name: str | None = None
    start_date: str
    end_date: str
    metrics: list[InvestmentMetricOut] = Field(default_factory=list)
    trend: list[TrendPointOut] = Field(default_factory=list)
    latest_time: str | None = None
    has_data: bool = False


class TaskRowOut(CamelModel):
    id: str
    name: str
    task_num: int = 0
    order_num: int = 0
    out_num: int = 0
    pending_num: int = 0
    finish_num: int = 0


class TaskTotalsOut(CamelModel):
    task_num: int = 0
    order_num: int = 0
    out_num: int = 0
    pending_num: int = 0
    finish_num: int = 0
    dimension_count: int = 0


class TaskTrendPointOut(CamelModel):
    date: str
    task_num: int = 0
    order_num: int = 0
    out_num: int = 0
    pending_num: int = 0
    finish_num: int = 0


class TaskReportOut(CamelModel):
    req_type: int
    type: int
    date_type: int
    start_date: str
    end_date: str
    totals: TaskTotalsOut = Field(default_factory=TaskTotalsOut)
    rows: list[TaskRowOut] = Field(default_factory=list)
    trend: list[TaskTrendPointOut] = Field(default_factory=list)
    has_data: bool = False


class TaskStateOut(CamelModel):
    state_title: str
    video_num: int = 0
    percentage: float | None = None
    background_color: str | None = None
    font_color: str | None = None


class TaskStatesOut(CamelModel):
    items: list[TaskStateOut] = Field(default_factory=list)


class OrgOptionOut(CamelModel):
    id: str
    name: str


class OrgOptionsOut(CamelModel):
    teams: list[OrgOptionOut] = Field(default_factory=list)
    groups: list[OrgOptionOut] = Field(default_factory=list)
    users: list[OrgOptionOut] = Field(default_factory=list)


class TagOptionOut(CamelModel):
    id: str
    name: str


class TagGroupOut(CamelModel):
    id: str
    name: str
    tags: list[TagOptionOut] = Field(default_factory=list)


class MaterialRowOut(CamelModel):
    video_id: str
    file_name: str
    cover_path: str = ""
    video_path: str = ""
    link_url: str | None = None
    category: str = ""
    tags: list[str] = Field(default_factory=list)
    team_name: str = ""
    group_name: str = ""
    author_name: str = ""
    material_ids: list[str] = Field(default_factory=list)
    stat_cost: float = 0.0
    pay_order_amount: float = 0.0
    pay_order_count: int = 0
    roi: float | None = None
    show_count: int = 0
    click_count: int = 0
    click_rate: float | None = None
    convert_count: int = 0
    convert_rate: float | None = None
    convert_cost: float | None = None
    pay_order_cost: float | None = None
    total_play: int = 0
    play_over_rate: float | None = None
    like_count: int = 0
    comment_count: int = 0
    launch_status: int | None = None
    launch_status_text: str = ""
    audit_reason: str = ""
    create_time: str = ""


class MaterialsOut(CamelModel):
    start_date: str
    end_date: str
    author_type: int
    author_id: str
    sort: str
    page: int = 1
    page_size: int = 20
    total: int = 0
    total_pages: int = 0
    rows: list[MaterialRowOut] = Field(default_factory=list)
    has_data: bool = False


# ---- 柚柚兔投放日明细（落库后复盘分析） ----


class AnalyticsAxisOut(CamelModel):
    key: str
    label: str


class AnalyticsTagOut(CamelModel):
    id: str
    name: str
    group_id: str = ""
    group_name: str = ""


class AnalyticsPivotCellOut(CamelModel):
    column_key: str
    metrics: dict[str, float | int | None] = Field(default_factory=dict)


class AnalyticsPivotRowOut(CamelModel):
    key: str
    label: str
    metrics: dict[str, float | int | None] = Field(default_factory=dict)
    cells: list[AnalyticsPivotCellOut] = Field(default_factory=list)


class AnalyticsPivotOut(CamelModel):
    start_date: str
    end_date: str
    row_dim: str
    col_dim: str = ""
    metrics: list[str] = Field(default_factory=list)
    columns: list[AnalyticsAxisOut] = Field(default_factory=list)
    rows: list[AnalyticsPivotRowOut] = Field(default_factory=list)
    grand_total: dict[str, float | int | None] = Field(default_factory=dict)
    column_totals: list[AnalyticsPivotCellOut] = Field(default_factory=list)
    has_data: bool = False


class AnalyticsDetailRowOut(CamelModel):
    stat_date: str
    video_id: str
    video_name: str
    cover_path: str = ""
    video_path: str = ""
    link_url: str = ""
    team_name: str = ""
    group_name: str = ""
    author_name: str = ""
    cate1: str = ""
    cate2: str = ""
    cate3: str = ""
    tags: list[AnalyticsTagOut] = Field(default_factory=list)
    launch_status_text: str = ""
    material_ids: list[str] = Field(default_factory=list)
    #: 成片视频/封面是否已缓存到本系统对象存储（源路径与缓存一致才算命中）
    video_cached: bool = False
    cover_cached: bool = False
    #: 拆解侧按 yyt_video_id 关联到的拆解条目与最新报告（空 = 未拆解）
    teardown_item_id: str = ""
    teardown_report_id: str = ""
    teardown_report_status: str = ""
    metrics: dict[str, float | int | None] = Field(default_factory=dict)


class AnalyticsDetailOut(CamelModel):
    start_date: str
    end_date: str
    page: int = 1
    page_size: int = 20
    total: int = 0
    items: list[AnalyticsDetailRowOut] = Field(default_factory=list)


class AnalyticsTrendPointOut(CamelModel):
    stat_date: str
    metrics: dict[str, float | int | None] = Field(default_factory=dict)


class AnalyticsVideoTrendOut(CamelModel):
    video_id: str
    start_date: str
    end_date: str
    points: list[AnalyticsTrendPointOut] = Field(default_factory=list)


class AnalyticsFacetsOut(CamelModel):
    teams: list[AnalyticsAxisOut] = Field(default_factory=list)
    groups: list[AnalyticsAxisOut] = Field(default_factory=list)
    authors: list[AnalyticsAxisOut] = Field(default_factory=list)
    cate1: list[str] = Field(default_factory=list)
    cate2: list[str] = Field(default_factory=list)
    cate3: list[str] = Field(default_factory=list)
    statuses: list[str] = Field(default_factory=list)
    tags: list[AnalyticsTagOut] = Field(default_factory=list)
    data_start_date: str | None = None
    data_end_date: str | None = None


class YytSyncRunOut(CamelModel):
    id: str
    stat_date: str
    trigger: str
    status: str
    rows: int = 0
    pages: int = 0
    error: str = ""
    started_at: UtcDateTime
    finished_at: UtcDateTime | None = None


class YytSyncStatusOut(CamelModel):
    data_start_date: str | None = None
    data_end_date: str | None = None
    day_count: int = 0
    video_count: int = 0
    last_run: YytSyncRunOut | None = None
    recent_runs: list[YytSyncRunOut] = Field(default_factory=list)
    schedule_hour: int = 0
    schedule_minute: int = 0
    reroll_days: int = 0
    bootstrap_days: int = 0


class YytSyncTriggerIn(CamelModel):
    start_date: str
    end_date: str


class YytSyncTriggerOut(CamelModel):
    queued: bool = True
    days: int = 0
    message: str = ""

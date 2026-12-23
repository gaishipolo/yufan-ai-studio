"""柚柚兔数据接口出参（只读视图）。"""

from __future__ import annotations

from pydantic import Field

from core.schema import CamelModel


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

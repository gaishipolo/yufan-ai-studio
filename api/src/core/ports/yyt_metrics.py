"""柚柚兔成片投放指标与档案只读注入口。

拆解模块的内容复盘要按「内容特征 × 投放表现」做跨成片聚合，而投放数据在
`modules/yyt` 的 `yyt_video_daily` / `yyt_video_dims` 里，业务模块之间禁止互相
import（`test_modules_do_not_import_each_other`）。数据属于 yyt 模块、不该下移到
`db/`（那会让 yyt 的表结构变化波及所有模块），所以走注入口 —— 与既有的
`core.ports.yyt_materials`（拆解读柚柚兔素材明细）同一形态。

未注册时 fail-closed：抛 503。复盘分析没有投放数据就是「算不出结论」，返回空映射
会让用户以为「这批片子真的没投放」—— 比报错更难查。
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Protocol

from core.exceptions import Unavailable
from core.ports.host import Port

__all__ = [
    "YytDailyPoint",
    "YytMetricsSource",
    "YytVideoMetrics",
    "YytVideoProfile",
    "get_yyt_metrics_source",
    "has_yyt_metrics_source",
    "register_yyt_metrics_source",
    "reset_yyt_metrics_source",
]


@dataclass(frozen=True, slots=True)
class YytVideoMetrics:
    """一个成片在区间内的聚合投放与内容指标。

    可加项已求和；2s/3s/5s/10s 播放率按播放量加权（分母是 `total_play`），
    不是各日比率的算术平均。金额单位元，分析用，不用于记账。
    """

    video_id: str
    days: int
    cost: float
    pay: float
    orders: int
    shows: int
    clicks: int
    converts: int
    plays: int
    play_over: int
    likes: int
    comments: int
    follows: int
    rate_2s: float | None
    rate_3s: float | None
    rate_5s: float | None
    rate_10s: float | None


@dataclass(frozen=True, slots=True)
class YytVideoProfile:
    """成片当前档案：账号 / 产品 / 主播等分层维度（来自最近一次采集）。"""

    video_id: str
    file_name: str
    team_id: str
    team_name: str
    group_id: str
    group_name: str
    author_id: str
    author_name: str
    cate1: str
    cate2: str
    cate3: str
    launch_status_text: str
    first_seen_date: str
    last_seen_date: str
    #: (标签组名, 标签名)，如 ("口播", "丁慧")；主播就在这一组里
    tags: tuple[tuple[str, str], ...]


@dataclass(frozen=True, slots=True)
class YytDailyPoint:
    """成片某一天的指标（单片诊断与生命周期分层用）。"""

    stat_date: str
    cost: float
    pay: float
    shows: int
    clicks: int
    converts: int
    plays: int
    play_over: int
    rate_2s: float | None
    rate_3s: float | None
    rate_5s: float | None
    rate_10s: float | None


class YytMetricsSource(Protocol):
    async def aggregate_videos(
        self, *, video_ids: Sequence[str], start_date: str, end_date: str
    ) -> Mapping[str, YytVideoMetrics]:
        """按成片聚合区间内的日明细；没有投放记录的成片不出现在结果里。"""
        ...

    async def get_profiles(
        self, *, video_ids: Sequence[str]
    ) -> Mapping[str, YytVideoProfile]:
        """读成片当前档案；档案里没有的成片不出现在结果里。"""
        ...

    async def get_daily_series(
        self, *, video_ids: Sequence[str], start_date: str, end_date: str
    ) -> Mapping[str, Sequence[YytDailyPoint]]:
        """按成片取区间内逐日序列（按日期升序）；用于单片诊断与生命周期分层。"""
        ...


_source: Port[YytMetricsSource] = Port("yyt-metrics", multi=False)


def register_yyt_metrics_source(impl: YytMetricsSource) -> None:
    _source.provide(impl, owner="modules.yyt")


def reset_yyt_metrics_source() -> None:
    """仅测试使用：验证「没有实现时 fail-closed」。"""
    _source.reset()


def has_yyt_metrics_source() -> bool:
    return _source.has()


def get_yyt_metrics_source() -> YytMetricsSource:
    impl = _source.single()
    if impl is None:
        raise Unavailable("柚柚兔数据未装配，暂时无法读取成片投放指标")
    return impl

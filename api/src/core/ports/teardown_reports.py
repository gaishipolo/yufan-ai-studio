"""拆解报告按柚柚兔视频编号反查（只读注入口）。

复盘分析（`modules/yyt`）要在成片明细侧栏里给出「查看拆解报告」的关联入口，但业务模块
之间禁止互相 import；这里由拆解模块（`modules/teardown`）在 import 期注册实现，
yyt 模块只认「按 yyt_video_id 批量查最新报告」这一件事。

未注册（例如单产品部署没装拆解模块）时返回空映射——「没有关联拆解」是安全的中性值，
不因缺少可选模块让复盘分析报错。
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Protocol

from core.ports.host import Port

__all__ = [
    "TeardownReportRef",
    "TeardownReportsSource",
    "register_teardown_reports_source",
    "reset_teardown_reports_source",
    "has_teardown_reports_source",
    "get_teardown_reports_source",
    "lookup_teardown_reports",
]


@dataclass(frozen=True, slots=True)
class TeardownReportRef:
    """某个柚柚兔视频对应的最新拆解条目与报告。"""

    video_id: str
    item_id: str
    title: str = ""
    report_id: str = ""
    status: str = ""
    #: 拆解条目已入库的原片 / 浏览器可播放副本的存储 key（可直接复用，不必再拉上游）
    storage_key: str = ""
    playback_key: str = ""
    #: 拆解条目已入库的封面 key（若对象存在可直接复用，不必再拉上游或另存一份）
    cover_key: str = ""


class TeardownReportsSource(Protocol):
    async def latest_reports_by_video_ids(
        self, video_ids: Sequence[str]
    ) -> Mapping[str, TeardownReportRef]: ...


_source: Port[TeardownReportsSource] = Port("teardown-reports", multi=False)


def register_teardown_reports_source(impl: TeardownReportsSource) -> None:
    _source.provide(impl, owner="modules.teardown")


def reset_teardown_reports_source() -> None:
    """仅测试使用：验证「没有实现时返回空映射」。"""
    _source.reset()


def has_teardown_reports_source() -> bool:
    return _source.has()


def get_teardown_reports_source() -> TeardownReportsSource | None:
    return _source.single()


async def lookup_teardown_reports(
    video_ids: Sequence[str],
) -> dict[str, TeardownReportRef]:
    """按柚柚兔视频编号查拆解报告；注入口未装配时返回空映射（中性值）。"""
    source = get_teardown_reports_source()
    if source is None or not video_ids:
        return {}
    found = await source.latest_reports_by_video_ids(video_ids)
    return {str(key): value for key, value in found.items()}

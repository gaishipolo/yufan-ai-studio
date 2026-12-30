"""成片级内容特征：从报告 `result` 抽决策要用的字段并落表。

只做两件事：**从报告抽**（纯函数，可单测）与**落表**（幂等 upsert）。
口径与 `teardown_item_features` 表结构一致；不改报告正文。
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from modules.teardown.models import TeardownItem, TeardownItemFeature, TeardownReport

#: 整条标签组名 → 落表列名。组名是模板内置词表里的固定值。
TAG_GROUP_COLUMNS: dict[str, str] = {
    "创意形式": "form_tags",
    "手法·开头": "open_tags",
    "手法·中段": "mid_tags",
    "手法·结尾": "end_tags",
}

#: 整条字段 key → 落表列名（文本类）
TEXT_FIELD_COLUMNS: dict[str, str] = {
    "content_direction": "content_direction",
    "hook_5s": "hook_5s",
    "pain_points": "pain_points",
    "trust_evidence": "trust_evidence",
    "price_mechanism": "price_mechanism",
    "ending_guide": "ending_guide",
    "audience": "audience",
    "viral_attribution": "viral_attribution",
}

#: 整条字段 key → 落表列名（列表类）
LIST_FIELD_COLUMNS: dict[str, str] = {
    "core_selling_points": "core_selling_points",
    "mid_selling_points": "mid_selling_points",
}

#: 开头时间窗（秒）：起点落在这个窗口内的镜头算「前 3 秒」
OPENING_WINDOW_SEC = 3.0


def _as_float(value: Any) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def _as_text(value: Any) -> str:
    if isinstance(value, str):
        return value.strip()
    if value is None:
        return ""
    return str(value).strip()


def _as_str_list(value: Any) -> list[str]:
    if not isinstance(value, (list, tuple)):
        return []
    out: list[str] = []
    for item in value:
        text = _as_text(item)
        if text and text not in out:
            out.append(text)
    return out


def build_item_feature(
    *,
    item_id: str,
    yyt_video_id: str,
    report_id: str,
    template_revision: int,
    duration_sec: float,
    result: Mapping[str, Any] | None,
) -> dict[str, Any]:
    """把一份报告的 `result` 抽成一行特征。result 为空时返回全空行（不臆造）。"""
    payload: dict[str, Any] = {
        "item_id": item_id,
        "yyt_video_id": yyt_video_id or "",
        "report_id": report_id,
        "template_revision": int(template_revision or 0),
        "duration_sec": float(duration_sec or 0.0),
    }
    for column in TAG_GROUP_COLUMNS.values():
        payload[column] = []
    for column in TEXT_FIELD_COLUMNS.values():
        payload[column] = ""
    for column in LIST_FIELD_COLUMNS.values():
        payload[column] = []
    payload.update(
        segment_seq=[],
        segment_labels=[],
        shot_count=0,
        first3_shot_count=0,
        avg_shot_sec=0.0,
    )
    if not isinstance(result, Mapping):
        return payload

    for group in result.get("video_tags") or []:
        if not isinstance(group, Mapping):
            continue
        tag_column = TAG_GROUP_COLUMNS.get(_as_text(group.get("group_name")))
        if tag_column is None:
            continue
        names = [
            _as_text(tag.get("name"))
            for tag in (group.get("tags") or [])
            if isinstance(tag, Mapping)
        ]
        payload[tag_column] = _as_str_list(names)

    for field in result.get("video_fields") or []:
        if not isinstance(field, Mapping):
            continue
        key = _as_text(field.get("key"))
        value = field.get("value")
        if key in TEXT_FIELD_COLUMNS:
            payload[TEXT_FIELD_COLUMNS[key]] = _as_text(value)
        elif key in LIST_FIELD_COLUMNS:
            payload[LIST_FIELD_COLUMNS[key]] = _as_str_list(value)

    segments: list[dict[str, Any]] = []
    labels: list[str] = []
    for seg in result.get("structure_segments") or []:
        if not isinstance(seg, Mapping):
            continue
        label = _as_text(seg.get("label"))
        segments.append(
            {
                "label": label,
                "stage": _as_text(seg.get("stage")),
                "start_sec": _as_float(seg.get("start_sec")),
                "end_sec": _as_float(seg.get("end_sec")),
            }
        )
        if label and label not in labels:
            labels.append(label)
    payload["segment_seq"] = segments
    payload["segment_labels"] = labels

    spans: list[tuple[float, float]] = []
    first3 = 0
    for shot in result.get("shots") or []:
        if not isinstance(shot, Mapping):
            continue
        start = _as_float(shot.get("start_sec"))
        end = _as_float(shot.get("end_sec"))
        spans.append((start, end))
        if start < OPENING_WINDOW_SEC:
            first3 += 1
    lengths = [end - start for start, end in spans if end > start]
    payload["shot_count"] = len(spans)
    payload["first3_shot_count"] = first3
    payload["avg_shot_sec"] = round(sum(lengths) / len(lengths), 3) if lengths else 0.0
    return payload


async def upsert_item_feature(session: AsyncSession, payload: Mapping[str, Any]) -> None:
    """幂等写入一行特征（存在则整体覆盖）。不 commit，由调用方决定事务边界。"""
    await session.merge(TeardownItemFeature(**payload))
    # merge 出来的新行不立刻落库的话，同一 session 再 upsert 同一 item 会再建一条
    # 待插入对象，flush 时撞 `item_id` 主键。
    await session.flush()


async def sync_item_feature_video_ids(
    session: AsyncSession, mapping: Mapping[str, str]
) -> None:
    """投放关联变化后同步已有特征行的 `yyt_video_id`（没有特征行不新建）。

    复盘池按特征行的 `yyt_video_id` 取投放指标与档案；自动匹配 / 手动关联 / 解绑
    只改 `TeardownItem` 时，这里不跟着改就会继续按旧视频统计。
    """
    for item_id, video_id in mapping.items():
        await session.execute(
            update(TeardownItemFeature)
            .where(TeardownItemFeature.item_id == item_id)
            .values(yyt_video_id=(video_id or "")[:100])
        )


async def refresh_item_feature_for_report(
    session: AsyncSession,
    *,
    item_id: str,
    report_id: str,
    template_revision: int,
    result: Mapping[str, Any] | None,
) -> None:
    """按报告当前 `result` 重建该条目的特征行（重拆 / 补跑 / 人工改报告后调用）。

    与普通成功路径 `worker._succeed` 同一口径：取条目现行的 `yyt_video_id` 与时长。
    """
    item = await session.get(TeardownItem, item_id)
    if item is None:
        return
    payload = build_item_feature(
        item_id=item_id,
        yyt_video_id=item.yyt_video_id or "",
        report_id=report_id,
        template_revision=int(template_revision or 0),
        duration_sec=float(item.duration_sec or 0.0),
        result=result,
    )
    await upsert_item_feature(session, payload)


async def rebuild_all_features(session: AsyncSession) -> int:
    """按「每个条目的最新成功报告」重建全部特征行，返回写入行数。

    与 `performance.py` 的 `latest_report` 口径一致：同一条目多份成功报告只取最新一份，
    且要求 `result.shots` 非空（空报告抽不出结构，写进去只会污染池子）。
    """
    reports = list(
        await session.scalars(
            select(TeardownReport)
            .where(TeardownReport.status == "succeeded")
            .order_by(TeardownReport.created_at.asc(), TeardownReport.id.asc())
        )
    )
    latest: dict[str, TeardownReport] = {}
    for report in reports:
        if isinstance(report.result, dict) and report.result.get("shots"):
            latest[report.item_id] = report
    if not latest:
        return 0

    items = {
        item.id: item
        for item in await session.scalars(
            select(TeardownItem).where(TeardownItem.id.in_(list(latest)))
        )
    }
    written = 0
    for item_id, report in latest.items():
        item = items.get(item_id)
        if item is None:
            continue
        payload = build_item_feature(
            item_id=item_id,
            yyt_video_id=item.yyt_video_id or "",
            report_id=report.id,
            template_revision=int(report.template_revision or 0),
            duration_sec=float(item.duration_sec or 0.0),
            result=report.result if isinstance(report.result, dict) else None,
        )
        await upsert_item_feature(session, payload)
        written += 1
    return written


def feature_column_names() -> Sequence[str]:
    """落表列名（不含主键与审计字段），供聚合层按列取值。"""
    return (
        *TAG_GROUP_COLUMNS.values(),
        *TEXT_FIELD_COLUMNS.values(),
        *LIST_FIELD_COLUMNS.values(),
        "segment_seq",
        "segment_labels",
        "shot_count",
        "duration_sec",
        "first3_shot_count",
        "avg_shot_sec",
    )

"""内容实验台账服务：建议 → 采纳 → 结果。

结果指标不落表：列表/详情的 `result` 都按「关联成片 × 日期区间」实时聚合，
口径复用复盘（`review_math.aggregate_metric`），指标回填后数值跟着更新。
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date, timedelta
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from core.exceptions import BadRequest, NotFound
from core.ports.yyt_metrics import get_yyt_metrics_source
from db.base import utcnow
from modules.teardown.models import (
    TeardownExperiment,
    TeardownExperimentItem,
    TeardownItemFeature,
)
from modules.teardown.review import make_entry
from modules.teardown.review_math import (
    REVIEW_DIMENSIONS,
    REVIEW_METRICS,
    aggregate_metric,
    validate_range,
)

#: 实验状态 → 展示名。suggested → adopted → done；dropped 为放弃。
EXPERIMENT_STATUSES: dict[str, str] = {
    "suggested": "待采纳",
    "adopted": "已采纳",
    "done": "已有结果",
    "dropped": "已放弃",
}

#: 一条实验最多关联多少条成片（防止误把整个池子挂上去）。
MAX_EXPERIMENT_ITEMS = 100


def _default_range() -> tuple[str, str]:
    """未传区间时用「最近 30 天、截止昨天」（播放数据 T-1 才回填完整）。"""
    end = date.today() - timedelta(days=1)
    start = end - timedelta(days=29)
    return start.isoformat(), end.isoformat()


def _clean_item_ids(raw: list[str]) -> list[str]:
    seen: list[str] = []
    for value in raw:
        item_id = str(value or "").strip()
        if item_id and item_id not in seen:
            seen.append(item_id)
    if len(seen) > MAX_EXPERIMENT_ITEMS:
        raise BadRequest(f"一次实验最多关联 {MAX_EXPERIMENT_ITEMS} 条成片")
    return seen


def _check_title(value: str) -> str:
    title = str(value or "").strip()
    if not title:
        raise BadRequest("建议标题不能为空")
    if len(title) > 120:
        raise BadRequest("建议标题不超过 120 字")
    return title


def _check_source(dimension: str, metric: str) -> None:
    if dimension and dimension not in REVIEW_DIMENSIONS:
        raise BadRequest(f"来源维度不存在：{dimension}")
    if metric and metric not in REVIEW_METRICS:
        raise BadRequest(f"来源指标不存在：{metric}")


def _check_status(status: str) -> str:
    if status not in EXPERIMENT_STATUSES:
        raise BadRequest(f"实验状态不支持：{status}")
    return status


class ExperimentService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def list_experiments(
        self, *, start_date: str | None = None, end_date: str | None = None
    ) -> list[dict[str, Any]]:
        if bool(start_date) != bool(end_date):
            raise BadRequest("startDate 与 endDate 必须同时提供")
        if start_date and end_date:
            validate_range(start_date, end_date)
            start, end = start_date, end_date
        else:
            start, end = _default_range()
        rows = list(
            await self.session.scalars(
                select(TeardownExperiment).order_by(
                    TeardownExperiment.created_at.desc(), TeardownExperiment.id
                )
            )
        )
        if not rows:
            return []
        links = await self._links_by_experiment([row.id for row in rows])
        return await self._payloads(rows, links, start_date=start, end_date=end)

    async def create(
        self, payload: Mapping[str, Any], *, created_by: str = ""
    ) -> dict[str, Any]:
        title = _check_title(str(payload.get("title") or ""))
        dimension = str(payload.get("source_dimension") or "").strip()
        metric = str(payload.get("source_metric") or "").strip()
        _check_source(dimension, metric)
        item_ids = _clean_item_ids(list(payload.get("item_ids") or []))
        await self._check_items_exist(item_ids)
        row = TeardownExperiment(
            title=title,
            hypothesis=str(payload.get("hypothesis") or ""),
            source_dimension=dimension,
            source_term=str(payload.get("source_term") or "").strip(),
            source_metric=metric,
            source_lift=payload.get("source_lift"),
            status="suggested",
            owner=str(payload.get("owner") or "").strip(),
            result_note="",
            created_by=created_by,
        )
        self.session.add(row)
        await self.session.flush()
        for item_id in item_ids:
            self.session.add(TeardownExperimentItem(experiment_id=row.id, item_id=item_id))
        await self.session.commit()
        return await self._detail(row)

    async def update(
        self, experiment_id: str, payload: Mapping[str, Any]
    ) -> dict[str, Any]:
        row = await self._get_or_404(experiment_id)
        if payload.get("title") is not None:
            row.title = _check_title(str(payload["title"]))
        if payload.get("hypothesis") is not None:
            row.hypothesis = str(payload["hypothesis"])
        if payload.get("owner") is not None:
            row.owner = str(payload["owner"]).strip()
        if payload.get("result_note") is not None:
            row.result_note = str(payload["result_note"])
        status = payload.get("status")
        if status is not None:
            row.status = _check_status(str(status))
            if row.status == "adopted" and row.adopted_at is None:
                row.adopted_at = utcnow()
        if payload.get("item_ids") is not None:
            item_ids = _clean_item_ids(list(payload["item_ids"]))
            await self._check_items_exist(item_ids)
            await self.session.execute(
                delete(TeardownExperimentItem).where(
                    TeardownExperimentItem.experiment_id == row.id
                )
            )
            for item_id in item_ids:
                self.session.add(TeardownExperimentItem(experiment_id=row.id, item_id=item_id))
        row.updated_at = utcnow()
        await self.session.commit()
        return await self._detail(row)

    async def delete(self, experiment_id: str) -> None:
        row = await self._get_or_404(experiment_id)
        await self.session.execute(
            delete(TeardownExperimentItem).where(
                TeardownExperimentItem.experiment_id == row.id
            )
        )
        await self.session.delete(row)
        await self.session.commit()

    async def _get_or_404(self, experiment_id: str) -> TeardownExperiment:
        row = await self.session.get(TeardownExperiment, experiment_id)
        if row is None:
            raise NotFound("实验记录不存在")
        return row

    async def _detail(self, row: TeardownExperiment) -> dict[str, Any]:
        start, end = _default_range()
        links = await self._links_by_experiment([row.id])
        payloads = await self._payloads([row], links, start_date=start, end_date=end)
        return payloads[0]

    async def _links_by_experiment(
        self, experiment_ids: list[str]
    ) -> dict[str, list[str]]:
        out: dict[str, list[str]] = {eid: [] for eid in experiment_ids}
        if not experiment_ids:
            return out
        rows = await self.session.scalars(
            select(TeardownExperimentItem)
            .where(TeardownExperimentItem.experiment_id.in_(experiment_ids))
            .order_by(TeardownExperimentItem.created_at, TeardownExperimentItem.item_id)
        )
        for link in rows:
            out.setdefault(link.experiment_id, []).append(link.item_id)
        return out

    async def _check_items_exist(self, item_ids: list[str]) -> None:
        if not item_ids:
            return
        found = set(
            await self.session.scalars(
                select(TeardownItemFeature.item_id).where(
                    TeardownItemFeature.item_id.in_(item_ids)
                )
            )
        )
        missing = [item_id for item_id in item_ids if item_id not in found]
        if missing:
            raise BadRequest("关联成片不存在或还没有内容特征：" + "、".join(missing[:3]))

    async def _payloads(
        self,
        rows: list[TeardownExperiment],
        links: dict[str, list[str]],
        *,
        start_date: str,
        end_date: str,
    ) -> list[dict[str, Any]]:
        all_items = sorted({iid for ids in links.values() for iid in ids})
        features: dict[str, TeardownItemFeature] = {}
        profiles: dict[str, Any] = {}
        metrics_map: dict[str, Any] = {}
        if all_items:
            found = list(
                await self.session.scalars(
                    select(TeardownItemFeature).where(
                        TeardownItemFeature.item_id.in_(all_items)
                    )
                )
            )
            features = {row.item_id: row for row in found}
            video_ids = [row.yyt_video_id for row in found if row.yyt_video_id]
            if video_ids:
                source = get_yyt_metrics_source()
                metrics_map = dict(
                    await source.aggregate_videos(
                        video_ids=video_ids, start_date=start_date, end_date=end_date
                    )
                )
                profiles = dict(await source.get_profiles(video_ids=video_ids))
        payloads: list[dict[str, Any]] = []
        for row in rows:
            entries = []
            items_payload: list[dict[str, str]] = []
            for item_id in links.get(row.id, []):
                feature = features.get(item_id)
                if feature is None:
                    items_payload.append({"id": item_id, "name": item_id})
                    continue
                profile = profiles.get(feature.yyt_video_id)
                name = (getattr(profile, "file_name", "") if profile else "") or item_id
                items_payload.append({"id": item_id, "name": name})
                metrics = metrics_map.get(feature.yyt_video_id)
                if metrics is None:
                    continue
                entries.append(make_entry(feature, metrics, profile))
            payloads.append(self._serialize(row, items_payload, entries))
        return payloads

    def _serialize(
        self,
        row: TeardownExperiment,
        items_payload: list[dict[str, str]],
        entries: list[Any],
    ) -> dict[str, Any]:
        dimension_name = ""
        if row.source_dimension in REVIEW_DIMENSIONS:
            dimension_name = REVIEW_DIMENSIONS[row.source_dimension][0]
        return {
            "id": row.id,
            "title": row.title,
            "hypothesis": row.hypothesis,
            "status": row.status,
            "owner": row.owner,
            "source_dimension": row.source_dimension,
            "source_dimension_name": dimension_name,
            "source_term": row.source_term,
            "source_metric": row.source_metric,
            "source_metric_name": REVIEW_METRICS.get(row.source_metric, ""),
            "source_lift": row.source_lift,
            "adopted_at": row.adopted_at,
            "result_note": row.result_note,
            "created_by": row.created_by,
            "created_at": row.created_at,
            "updated_at": row.updated_at,
            "items": items_payload,
            "result": {
                "n": len(entries),
                "cost": round(sum(entry.metrics.cost for entry in entries), 2),
                "metrics": {
                    metric: aggregate_metric(entries, metric) for metric in REVIEW_METRICS
                },
            },
        }

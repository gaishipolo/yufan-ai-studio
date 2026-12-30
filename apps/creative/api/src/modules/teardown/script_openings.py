"""开头实验室（任务 13）：开头手法 × 前 3 / 5 秒播放率 lift + 首句样本 + 首镜画面。

口径复用复盘（不重算）：
- 池子 = review.build_pool（区间内消耗 ≥ 500 元的已拆解成片）；
- 维度 = 「手法·开头」（open）；分组 / lift / bootstrap 置信区间 / 显著性判定全部调用
  review_math 的 group_by_dimension / lift_of / bootstrap_lift_ci / is_significant；
- 只返回显著结论（置信区间不含 1.0）；不显著或样本不足的条目不返回，不暗示方向。
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from infra import get_storage
from infra.storage.media_url import browser_media_url
from modules.teardown.models import (
    TeardownItem,
    TeardownItemFeature,
    TeardownReportEvidence,
    TeardownScriptSentence,
)
from modules.teardown.review import DEFAULT_MIN_COST, build_pool
from modules.teardown.review_math import (
    REVIEW_METRICS,
    ReviewEntry,
    aggregate_metric,
    bootstrap_lift_ci,
    group_by_dimension,
    is_significant,
    lift_of,
)
from modules.teardown.script_library import _resolve_range
from modules.teardown.script_reference_schema import (
    OpeningConclusionOut,
    OpeningLabOut,
    OpeningSampleOut,
)

METRICS: tuple[str, ...] = ("rate_3s", "rate_5s")
SAMPLE_LIMIT = 6
_PRESIGN_TTL_SEC = 6 * 3600


async def _presigned(key: str) -> str:
    if not key:
        return ""
    try:
        return await browser_media_url(key, expires_in=_PRESIGN_TTL_SEC, storage=get_storage())
    except Exception:  # noqa: BLE001 - 签名失败降级为空地址，不影响结论文本
        return ""


def _cover_key(item_id: str) -> str:
    return f"teardown/covers/{item_id}.jpg"


def _pct(value: float | None) -> str:
    return f"{value * 100:.1f}%" if value is not None else "—"


def _formula_text(
    *,
    metric_name: str,
    value: float | None,
    base: float | None,
    lift: float,
    ci: tuple[float, float],
    n: int,
    cost: float,
    min_cost: float,
) -> str:
    return (
        f"{metric_name}：组内加权 {_pct(value)} ÷ 池内加权 {_pct(base)} = lift {lift:.2f}；"
        f"95% 置信区间 {ci[0]:.2f}–{ci[1]:.2f}（成片级 bootstrap 1000 次，seed 20261230）；"
        f"样本 {n} 条、合计消耗 {cost:g} 元；池内门槛 消耗 ≥ {min_cost:g} 元"
    )


async def _samples_for(
    session: AsyncSession, entries: Sequence[ReviewEntry]
) -> list[OpeningSampleOut]:
    item_ids = [entry.item_id for entry in entries]
    if not item_ids:
        return []
    titles = dict(
        (
            await session.execute(
                select(TeardownItem.id, TeardownItem.title).where(TeardownItem.id.in_(item_ids))
            )
        ).all()
    )
    report_by_item = dict(
        (
            await session.execute(
                select(TeardownItemFeature.item_id, TeardownItemFeature.report_id).where(
                    TeardownItemFeature.item_id.in_(item_ids)
                )
            )
        ).all()
    )
    report_ids = [str(rid) for rid in report_by_item.values() if rid]
    first_sentence: dict[str, tuple[str, str]] = {}
    strip_by_report: dict[str, str] = {}
    if report_ids:
        sent_rows = (
            await session.execute(
                select(
                    TeardownScriptSentence.report_id,
                    TeardownScriptSentence.text,
                    TeardownScriptSentence.segment_label,
                )
                .where(TeardownScriptSentence.report_id.in_(report_ids))
                .order_by(
                    TeardownScriptSentence.report_id, TeardownScriptSentence.sentence_index
                )
            )
        ).all()
        for report_id, text, label in sent_rows:
            if report_id not in first_sentence:
                first_sentence[str(report_id)] = (str(text or ""), str(label or ""))
        evidence_rows = list(
            await session.scalars(
                select(TeardownReportEvidence).where(
                    TeardownReportEvidence.report_id.in_(report_ids)
                )
            )
        )
        for evidence in evidence_rows:
            payload = evidence.payload if isinstance(evidence.payload, Mapping) else {}
            shots = [
                shot for shot in (payload.get("shots") or []) if isinstance(shot, Mapping)
            ]
            if not shots:
                continue

            def _index(shot: Mapping[str, object]) -> int:
                raw = shot.get("index")
                if not isinstance(raw, (int, float, str)):
                    return 0
                try:
                    return int(raw or 0)
                except (TypeError, ValueError):
                    return 0

            first = min(shots, key=_index)
            frames = first.get("frames")
            key = str(frames.get("stripKey") or "") if isinstance(frames, Mapping) else ""
            if key:
                strip_by_report[str(evidence.report_id)] = key

    out: list[OpeningSampleOut] = []
    for entry in entries:
        report_id = str(report_by_item.get(entry.item_id) or entry.report_id or "")
        sentence, label = first_sentence.get(report_id, ("", ""))
        key = strip_by_report.get(report_id, "") or _cover_key(entry.item_id)
        out.append(
            OpeningSampleOut(
                item_id=entry.item_id,
                report_id=report_id,
                title=str(titles.get(entry.item_id) or entry.video_name or ""),
                first_sentence=sentence,
                first_segment=label,
                shot_image_url=await _presigned(key),
                cost=round(float(entry.metrics.cost), 2),
            )
        )
    return out


async def opening_lab(
    session: AsyncSession,
    *,
    start_date: str | None = None,
    end_date: str | None = None,
    min_cost: float = DEFAULT_MIN_COST,
    sample_limit: int = SAMPLE_LIMIT,
) -> OpeningLabOut:
    start, end = _resolve_range(start_date, end_date)
    pool = await build_pool(session, start_date=start, end_date=end, min_cost=min_cost)
    if not pool:
        return OpeningLabOut(
            start_date=start, end_date=end, min_cost=min_cost, pool_n=0, pool_cost=0.0
        )
    pool_cost = round(sum(entry.metrics.cost for entry in pool), 2)
    conclusions: list[OpeningConclusionOut] = []
    for term, group in group_by_dimension(pool, "open").items():
        members = sorted(group, key=lambda entry: -entry.metrics.cost)
        for metric in METRICS:
            ci = bootstrap_lift_ci(pool, group, metric)
            if not is_significant(ci) or ci is None:
                continue
            lift = lift_of(pool, group, metric)
            if lift is None:
                continue
            value = aggregate_metric(group, metric)
            base = aggregate_metric(pool, metric)
            cost = round(sum(entry.metrics.cost for entry in group), 2)
            metric_name = REVIEW_METRICS[metric]
            conclusions.append(
                OpeningConclusionOut(
                    term=term,
                    metric=metric,
                    metric_name=metric_name,
                    n=len(group),
                    cost=cost,
                    value=round(value, 6) if value is not None else None,
                    base=round(base, 6) if base is not None else None,
                    lift=round(lift, 4),
                    ci_low=round(ci[0], 4),
                    ci_high=round(ci[1], 4),
                    formula=_formula_text(
                        metric_name=metric_name,
                        value=value,
                        base=base,
                        lift=lift,
                        ci=ci,
                        n=len(group),
                        cost=cost,
                        min_cost=min_cost,
                    ),
                    samples=await _samples_for(session, members[:sample_limit]),
                )
            )
    conclusions.sort(key=lambda row: (-(row.lift or 0.0), row.metric, row.term))
    return OpeningLabOut(
        start_date=start,
        end_date=end,
        min_cost=min_cost,
        pool_n=len(pool),
        pool_cost=pool_cost,
        conclusions=conclusions,
    )

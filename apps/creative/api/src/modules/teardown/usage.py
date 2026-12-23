"""拆解报告的 LLM 用量明细：逐次调用、按阶段汇总、费用与多轮（补跑）合并。

纯函数，不碰数据库：pipeline 调用模型时把每次调用（含失败重试）写进 sink，
worker 把一次运行写进报告或追加到已有明细上；出参由 schema 校验。
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from typing import Any

USAGE_VERSION = 1


def usage_now() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


def _round_money(value: float) -> float:
    return round(float(value), 6)


def summarize_calls(calls: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """按阶段（保持首次出现顺序）汇总每次调用；费用未知的调用单独计数。"""
    grouped: dict[str, dict[str, Any]] = {}
    order: list[str] = []
    for call in calls:
        stage = str(call.get("stage") or "")
        item = grouped.get(stage)
        if item is None:
            item = {
                "stage": stage,
                "calls": 0,
                "failed_calls": 0,
                "prompt_tokens": 0,
                "completion_tokens": 0,
                "total_tokens": 0,
                "cost": 0.0,
                "unpriced_calls": 0,
            }
            grouped[stage] = item
            order.append(stage)
        item["calls"] += 1
        if not call.get("ok", True):
            item["failed_calls"] += 1
        item["prompt_tokens"] += int(call.get("prompt_tokens") or 0)
        item["completion_tokens"] += int(call.get("completion_tokens") or 0)
        item["total_tokens"] += int(call.get("total_tokens") or 0)
        cost = call.get("cost")
        if cost is None:
            item["unpriced_calls"] += 1
        else:
            item["cost"] += float(cost)
    stages: list[dict[str, Any]] = []
    for stage in order:
        item = grouped[stage]
        item["cost"] = (
            _round_money(item["cost"]) if item["unpriced_calls"] < item["calls"] else None
        )
        stages.append(item)
    return stages


def _totals(stages: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    priced = [s for s in stages if s.get("cost") is not None]
    cost = _round_money(sum(float(s["cost"]) for s in priced)) if priced else None
    return {
        "total_tokens": sum(int(s.get("total_tokens") or 0) for s in stages),
        "cost": cost,
        "unpriced_calls": sum(int(s.get("unpriced_calls") or 0) for s in stages),
    }


def build_usage_run(
    kind: str, calls: Sequence[Mapping[str, Any]], *, at: str | None = None
) -> dict[str, Any]:
    """一次拆解/补跑运行的用量：逐次调用 + 按阶段汇总 + 合计。"""
    call_list = [dict(call) for call in calls]
    stages = summarize_calls(call_list)
    return {
        "kind": kind,
        "at": at or usage_now(),
        "calls": call_list,
        "stages": stages,
        **_totals(stages),
    }


def build_usage_detail(runs: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """多轮运行合并成报告上的 usage_detail：保留每轮明细，阶段汇总跨轮相加。"""
    run_list = [dict(run) for run in runs]
    merged_calls: list[dict[str, Any]] = []
    for run in run_list:
        raw_calls = run.get("calls")
        if isinstance(raw_calls, list):
            merged_calls.extend(dict(call) for call in raw_calls if isinstance(call, Mapping))
    stages = summarize_calls(merged_calls)
    return {
        "version": USAGE_VERSION,
        "runs": run_list,
        "stages": stages,
        **_totals(stages),
    }


def append_usage_run(existing: Any, run: Mapping[str, Any]) -> dict[str, Any]:
    """在已有明细后追加一轮（补跑），返回重新汇总后的明细。"""
    runs: list[Mapping[str, Any]] = []
    if isinstance(existing, Mapping):
        raw_runs = existing.get("runs")
        if isinstance(raw_runs, list):
            runs = [item for item in raw_runs if isinstance(item, Mapping)]
    return build_usage_detail([*runs, dict(run)])

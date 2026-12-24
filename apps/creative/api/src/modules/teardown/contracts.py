"""数据契约摘要（Phase 6.4）：给报告 / 批次 / 快照记录结构版本摘要。

摘要 = 版本号 + 类型 + 关键字段集合 的 sha256 前 32 位；旧数据缺省为空串，读取端按缺省处理。
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable, Mapping
from typing import Any

DATA_CONTRACT_VERSION = "2026-12-24.1"


def contract_digest(kind: str, keys: Iterable[Any]) -> str:
    view = {
        "v": DATA_CONTRACT_VERSION,
        "kind": kind,
        "keys": sorted({str(k) for k in keys if str(k)}),
    }
    raw = json.dumps(view, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]


def _dict_keys(value: Any) -> list[str]:
    return list(value.keys()) if isinstance(value, Mapping) else []


def _first_keys(value: Any, prefix: str) -> list[str]:
    if isinstance(value, list) and value and isinstance(value[0], Mapping):
        return [f"{prefix}.{k}" for k in value[0]]
    return []


def report_contract_digest(result: Any) -> str:
    if not isinstance(result, Mapping):
        return contract_digest("report", [])
    keys = list(result.keys())
    keys += _first_keys(result.get("shots"), "shots")
    keys += _first_keys(result.get("structure_segments"), "structure_segments")
    keys += _first_keys(result.get("video_fields"), "video_fields")
    keys += _first_keys(result.get("transcript_segments"), "transcript_segments")
    return contract_digest("report", keys)


def batch_contract_digest(plan: Any) -> str:
    keys = ["batch", "source", "status"] + (_dict_keys(plan) if isinstance(plan, Mapping) else [])
    return contract_digest("batch", keys)


def snapshot_contract_digest(source: str, fields: Any, metrics: Any) -> str:
    keys = [f"source={source or ''}"]
    keys += [f"fields.{k}" for k in _dict_keys(fields)]
    keys += [f"metrics.{k}" for k in _dict_keys(metrics)]
    return contract_digest("snapshot", keys)

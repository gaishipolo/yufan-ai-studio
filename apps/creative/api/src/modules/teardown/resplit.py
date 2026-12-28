"""单镜头重新拆解（一分为多，最多 5 个镜头）。

- 只重跑被拆原镜头新拆出的 2–5 个子镜头（视觉 + 逐句台词）并重算整条综合；
- 不重跑 ASR / 翻译，不动其他镜头的编号（shot_id）与人工修订；
- 被拆原镜头的人工修订与原值不继承（新镜头按 AI 新结果）；其他镜头的人工修订、
  说话人与 AI 原值按新顺序号迁移保留；
- 纯流水线逻辑（不碰数据库），落库由 worker 负责。
"""

from __future__ import annotations

import asyncio
import copy
import math
import re
import tempfile
import time
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from modules.teardown.llm_settings import FeatureState, runtime_config, saved_model
from modules.teardown.pipeline import (
    LLM_BUDGET_SEC,
    STRIP_FRAME_WIDTH,
    ModelSelection,
    PipelineError,
    ShotSpan,
    _apply_macro_parsed,
    _call_json_retry,
    _macro_messages,
    _macro_shots_payload,
    _segment_label,
    _transcript_line,
    analyze_visual_shot,
    select_models,
    sync_warnings,
)
from modules.teardown.repair import apply_manual_edits
from modules.teardown.shot_identity import (
    ensure_shot_ids,
    find_shot_by_id,
    new_shot_id,
    shot_id_of,
)
from modules.teardown.usage import build_usage_run

ResplitProgressFn = Callable[[str, int, int | None, int | None, str | None], Awaitable[None]]

#: 单个镜头最多设置的断点数（1 个断点拆 2 段，4 个断点拆 5 段）
MAX_RESPLIT_BREAKPOINTS = 4
#: 断点距镜头边缘 / 断点之间的最小间隔（秒），避免拆出零长度镜头
MIN_RESPLIT_GAP_SEC = 0.1

_VISION_FAILED_WARNING = re.compile(r"^第 \d+ 个镜头视觉分析失败，字段为空$")


def normalize_breakpoints(
    shot: Mapping[str, Any], breakpoints: Sequence[Any]
) -> list[float]:
    """校验并归一化镜头内断点：1–4 个、落在镜头内、间隔至少 0.1 秒。"""
    try:
        start = float(shot.get("start_sec") or 0.0)
        end = float(shot.get("end_sec") or 0.0)
    except (TypeError, ValueError) as exc:
        raise ValueError("镜头时间范围无效") from exc
    if end - start < MIN_RESPLIT_GAP_SEC * 2:
        raise ValueError("镜头太短，无法重新拆解")
    raw: list[float] = []
    for value in breakpoints or ():
        try:
            number = float(value)
        except (TypeError, ValueError) as exc:
            raise ValueError("断点时间无效") from exc
        if not math.isfinite(number):
            raise ValueError("断点时间无效")
        raw.append(round(number, 2))
    if not raw:
        raise ValueError("请至少设置 1 个断点")
    if len(raw) > MAX_RESPLIT_BREAKPOINTS:
        raise ValueError(
            f"最多设置 {MAX_RESPLIT_BREAKPOINTS} 个断点"
            f"（最多拆成 {MAX_RESPLIT_BREAKPOINTS + 1} 个镜头）"
        )
    points = sorted(raw)
    for point in points:
        if point < start + MIN_RESPLIT_GAP_SEC - 1e-9 or point > end - MIN_RESPLIT_GAP_SEC + 1e-9:
            raise ValueError("断点必须在镜头时间范围内")
    for prev, cur in zip(points, points[1:], strict=False):
        if cur - prev < MIN_RESPLIT_GAP_SEC - 1e-9:
            raise ValueError(f"断点之间至少间隔 {MIN_RESPLIT_GAP_SEC:g} 秒")
    return points


def _shot_index(shot: Mapping[str, Any]) -> int:
    try:
        return int(shot.get("index") or 0)
    except (TypeError, ValueError):
        return 0


def _sync_segment_ranges(result: dict[str, Any]) -> None:
    """按镜头实际归属重算各结构段落的起止时间（与报告修订同口径）。"""
    segments = [seg for seg in (result.get("structure_segments") or []) if isinstance(seg, dict)]
    if not segments:
        return
    bounds: dict[int, list[float]] = {}
    for shot in result.get("shots") or []:
        if not isinstance(shot, dict):
            continue
        try:
            index = int(shot.get("segment_index", -1))
            start = float(shot.get("start_sec") or 0.0)
            end = float(shot.get("end_sec") or 0.0)
        except (TypeError, ValueError):
            continue
        pair = bounds.get(index)
        if pair is None:
            bounds[index] = [start, end]
        else:
            pair[0] = min(pair[0], start)
            pair[1] = max(pair[1], end)
    for seg in segments:
        try:
            index = int(seg.get("index", -1))
        except (TypeError, ValueError):
            continue
        pair = bounds.get(index)
        if pair is None:
            continue
        seg["start_sec"] = pair[0]
        seg["end_sec"] = pair[1]


def _new_unique_shot_id(used: set[str]) -> str:
    for _ in range(8):
        sid = new_shot_id()
        if sid not in used:
            return sid
    return new_shot_id()


def _assign_new_shot_transcripts(
    new_shots: Sequence[dict[str, Any]],
    untouched_shots: Sequence[dict[str, Any]],
    raw_segments: Sequence[Mapping[str, Any]],
) -> None:
    """把转写分段按重叠最长归属到新拆出的镜头；未动镜头的台词保持原样。"""
    combined: list[dict[str, Any]] = [*new_shots, *untouched_shots]
    if not combined or not raw_segments:
        return
    bounds = [
        (float(shot.get("start_sec") or 0.0), float(shot.get("end_sec") or 0.0))
        for shot in combined
    ]
    new_ids = {id(shot) for shot in new_shots}
    buckets: dict[int, list[Mapping[str, Any]]] = {id(shot): [] for shot in new_shots}
    ordered = sorted(
        (
            seg
            for seg in raw_segments
            if isinstance(seg, Mapping)
            and (
                str(seg.get("original") or "").strip() or str(seg.get("zh") or "").strip()
            )
        ),
        key=lambda seg: float(seg.get("start_sec") or 0.0),
    )
    for seg in ordered:
        try:
            start = float(seg.get("start_sec") or 0.0)
            end = max(start, float(seg.get("end_sec") or start))
        except (TypeError, ValueError):
            continue
        target: int | None = None
        best = 0.0
        for i, (lo, hi) in enumerate(bounds):
            overlap = min(end, hi) - max(start, lo)
            if overlap > best + 1e-9:
                best = overlap
                target = i
        if target is None:
            mid = (start + end) / 2
            for i, (lo, hi) in enumerate(bounds):
                if lo <= mid < hi:
                    target = i
                    break
        if target is None:
            continue
        shot = combined[target]
        if id(shot) in new_ids:
            buckets[id(shot)].append(seg)
    for shot in new_shots:
        own = buckets.get(id(shot), [])
        shot["transcript_original"] = " ".join(
            str(seg.get("original") or "").strip()
            for seg in own
            if str(seg.get("original") or "").strip()
        )
        shot["transcript_zh"] = " ".join(
            str(seg.get("zh") or "").strip() for seg in own if str(seg.get("zh") or "").strip()
        )
        lines = [
            _transcript_line(seg)
            for seg in own
            if str(seg.get("original") or "").strip() or str(seg.get("zh") or "").strip()
        ]
        if lines:
            shot["transcript_lines"] = lines
        else:
            shot.pop("transcript_lines", None)


def _remap_original_rows(
    rows: Sequence[Mapping[str, Any]],
    *,
    parent_index: int,
    index_map: Mapping[int, int],
) -> list[dict[str, Any]]:
    """把人工修订原值行按新旧顺序号迁移；被拆原镜头的原值删除。"""
    out: list[dict[str, Any]] = []
    shot_key_kinds = {
        "shot_proven",
        "shot_on_screen",
        "shot_segment",
        "shot_function_tags",
    }
    shot_pair_kinds = {"shot_field", "shot_transcript_speaker"}
    for raw in rows:
        if not isinstance(raw, Mapping):
            continue
        kind = str(raw.get("kind") or "")
        key = str(raw.get("target_key") or "")
        value = raw.get("value")
        badge = str(raw.get("badge") or "")
        if kind in shot_pair_kinds:
            head, sep, tail = key.partition(":")
            try:
                old_index = int(head)
            except ValueError:
                continue
            if old_index == parent_index or old_index not in index_map or not sep:
                continue
            out.append(
                {
                    "kind": kind,
                    "target_key": f"{index_map[old_index]}:{tail}",
                    "value": copy.deepcopy(value),
                    "badge": badge,
                }
            )
        elif kind in shot_key_kinds:
            try:
                old_index = int(key)
            except ValueError:
                continue
            if old_index == parent_index or old_index not in index_map:
                continue
            out.append(
                {
                    "kind": kind,
                    "target_key": str(index_map[old_index]),
                    "value": copy.deepcopy(value),
                    "badge": badge,
                }
            )
        else:
            out.append(
                {
                    "kind": kind,
                    "target_key": key,
                    "value": copy.deepcopy(value),
                    "badge": badge,
                }
            )
    return out


def _remap_manual_edits(
    old_result: Mapping[str, Any],
    *,
    parent_index: int,
    index_map: Mapping[int, int],
) -> dict[str, Any] | None:
    raw = old_result.get("manual_edits")
    if not isinstance(raw, Mapping):
        return None
    shots: list[dict[str, Any]] = []
    for entry in raw.get("shots") or []:
        if not isinstance(entry, Mapping):
            continue
        try:
            old_index = int(entry.get("index", -1))
        except (TypeError, ValueError):
            continue
        if old_index == parent_index or old_index not in index_map:
            continue
        copied = copy.deepcopy(dict(entry))
        copied["index"] = index_map[old_index]
        shots.append(copied)
    video_fields = [str(k) for k in raw.get("video_fields") or [] if str(k)]
    if not shots and not video_fields:
        return None
    return {
        "at": str(raw.get("at") or ""),
        "by": str(raw.get("by") or ""),
        "video_fields": video_fields,
        "shots": shots,
    }


@dataclass(frozen=True, slots=True)
class ResplitOutcome:
    result: dict[str, Any]
    models: str
    usage: int
    usage_run: dict[str, Any]
    #: 新镜头 shot_id → 关键帧 / 拼图 / 拼图元信息 / OCR 条目
    keyframes: dict[str, bytes]
    strips: dict[str, bytes]
    strip_meta: dict[str, dict[str, Any]]
    ocr_by_id: dict[str, list[dict[str, Any]]]
    new_shot_ids: tuple[str, ...]
    #: 最终应写入 teardown_report_originals 的全部行（已按新顺序号迁移/删除）
    originals: list[dict[str, Any]]


async def run_resplit_pipeline(
    video_path: Path,
    *,
    existing_result: Mapping[str, Any],
    template_spec: Mapping[str, Any],
    tag_groups: Sequence[Mapping[str, Any]],
    shot_id: str,
    breakpoints: Sequence[Any],
    progress: ResplitProgressFn | None = None,
    llm_settings: Mapping[str, FeatureState] | None = None,
    ownership: str = "",
    coverage_id: str = "shot",
    existing_originals: Sequence[Mapping[str, Any]] = (),
) -> ResplitOutcome:
    """把指定镜头按断点重拆成 2–5 个镜头，只重跑新镜头视觉与整条综合。"""

    async def report(
        stage: str,
        pct: int,
        done: int | None = None,
        total: int | None = None,
        models: str | None = None,
    ) -> None:
        if progress is not None:
            await progress(stage, pct, done, total, models)

    states = llm_settings or {}
    ownership_value = ownership if ownership in ("self", "competitor") else "unknown"
    need_vision_auto = not saved_model(states, "visual")
    need_text_auto = not saved_model(states, "macro")
    if need_vision_auto or need_text_auto:
        auto = select_models(require_image=need_vision_auto)
    else:
        auto = ModelSelection(vision="", text="")
    try:
        visual_cfg = runtime_config("visual", states, auto_model=auto.vision)
        macro_cfg = runtime_config("macro", states, auto_model=auto.text)
    except ValueError as exc:
        raise PipelineError(str(exc)) from exc
    models_label = f"视觉：{visual_cfg.model} · 文本：{macro_cfg.model}"

    old_result = copy.deepcopy(dict(existing_result))
    ensure_shot_ids(old_result)
    old_shots = sorted(
        (s for s in old_result.get("shots") or [] if isinstance(s, dict)),
        key=_shot_index,
    )
    parent = find_shot_by_id(old_result, shot_id)
    if parent is None:
        raise PipelineError("该镜头不存在或已重新拆解，请刷新报告")
    parent_id = shot_id_of(parent)
    parent_index = _shot_index(parent)
    try:
        start_sec = round(float(parent.get("start_sec") or 0.0), 2)
        end_sec = round(float(parent.get("end_sec") or 0.0), 2)
    except (TypeError, ValueError) as exc:
        raise PipelineError("镜头时间范围无效") from exc
    try:
        points = normalize_breakpoints(parent, breakpoints)
    except ValueError as exc:
        raise PipelineError(str(exc)) from exc
    bounds = [start_sec, *points, end_sec]
    sub_spans = [
        (round(a, 2), round(b, 2)) for a, b in zip(bounds, bounds[1:], strict=False) if b - a > 0
    ]
    if len(sub_spans) < 2:
        raise PipelineError("断点无效，无法拆分镜头")
    total = len(sub_spans)

    raw_segments: list[dict[str, Any]] = [
        dict(seg)
        for seg in (old_result.get("transcript_segments") or [])
        if isinstance(seg, Mapping)
    ]
    asr_raw = old_result.get("asr")
    asr_info = asr_raw if isinstance(asr_raw, Mapping) else {}
    transcript_status_value = str(asr_info.get("status") or "") or "unknown"
    language = str(old_result.get("transcript_language") or "")

    def transcript_for(span: ShotSpan) -> str:
        pieces: list[str] = []
        has_label = False
        for seg in raw_segments:
            try:
                mid = (float(seg["start_sec"]) + float(seg["end_sec"])) / 2
            except (KeyError, TypeError, ValueError):
                continue
            if span.start_sec - 0.15 <= mid <= span.end_sec + 0.15:
                text = seg.get("zh") or seg.get("original") or ""
                if text:
                    label = _segment_label(seg)
                    if label:
                        pieces.append(f"[{label}] {text}")
                        has_label = True
                    else:
                        pieces.append(str(text))
        return "\n".join(pieces) if has_label else " ".join(pieces)

    groups_by_id = {str(g["id"]): g for g in tag_groups}
    shot_group = groups_by_id.get(str(template_spec.get("shot_tag_group_id") or ""))
    function_tags = [t for t in (shot_group or {}).get("tags", []) if t.get("active", True)]
    allowed_tags = {t["id"]: t for t in function_tags}

    usage_calls: list[dict[str, Any]] = []
    tag_problems: list[str] = []
    deadline = time.monotonic() + LLM_BUDGET_SEC
    done = 0
    await report("visual", 35, 0, total, None)

    spans = [
        ShotSpan(index=parent_index + offset, start_sec=a, end_sec=b)
        for offset, (a, b) in enumerate(sub_spans)
    ]
    sem = asyncio.Semaphore(max(1, int(visual_cfg.concurrency or 1)))
    results: dict[
        int,
        tuple[
            dict[str, Any],
            bool,
            bytes,
            int,
            bytes,
            tuple[float, ...],
            list[dict[str, Any]],
        ],
    ] = {}
    failed = False

    async def split_one(
        span: ShotSpan, root: Path
    ) -> tuple[
        int,
        dict[str, Any],
        bool,
        bytes,
        int,
        bytes,
        tuple[float, ...],
        list[dict[str, Any]],
    ]:
        async with sem:
            shot, ok, frame, tokens, strip_jpeg, positions, ocr_items = await analyze_visual_shot(
                video_path,
                span,
                root,
                template_spec=template_spec,
                function_tags=function_tags,
                allowed_tags=allowed_tags,
                tag_problems=tag_problems,
                transcript=transcript_for(span),
                transcript_status=transcript_status_value,
                transcript_language=language,
                ownership=ownership_value,
                visual_cfg=visual_cfg,
                deadline=deadline,
                usage_sink=usage_calls,
                coverage_id=coverage_id,
            )
            return span.index, shot, ok, frame, tokens, strip_jpeg, positions, ocr_items

    with tempfile.TemporaryDirectory(prefix="teardown-resplit-") as folder:
        root = Path(folder)
        tasks = [asyncio.create_task(split_one(span, root)) for span in spans]
        try:
            for future in asyncio.as_completed(tasks):
                (
                    temp_index,
                    shot,
                    ok,
                    frame_image,
                    tokens,
                    strip_jpeg,
                    positions,
                    ocr_items,
                ) = await future
                results[temp_index] = (
                    shot,
                    ok,
                    frame_image,
                    tokens,
                    strip_jpeg,
                    positions,
                    ocr_items,
                )
                if not ok:
                    failed = True
                done += 1
                await report(
                    "visual",
                    min(80, 35 + round(45 * done / max(1, total))),
                    done,
                    total,
                    None,
                )
        except BaseException:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            raise
    if failed:
        raise PipelineError("镜头重新拆解失败：视觉分析未成功，请稍后重试")

    old_ids = {shot_id_of(shot) for shot in old_shots}
    used_ids = set(old_ids)
    new_shots: list[dict[str, Any]] = []
    new_ids: list[str] = []
    keyframes: dict[str, bytes] = {}
    strips: dict[str, bytes] = {}
    strip_meta: dict[str, dict[str, Any]] = {}
    ocr_by_id: dict[str, list[dict[str, Any]]] = {}
    for span in spans:
        shot, _ok, frame_image, _tokens, strip_jpeg, positions, ocr_items = results[span.index]
        sid = shot_id_of(shot)
        if not sid or sid in used_ids:
            sid = _new_unique_shot_id(used_ids)
            shot["shot_id"] = sid
        used_ids.add(sid)
        new_ids.append(sid)
        new_shots.append(shot)
        keyframes[sid] = frame_image
        if strip_jpeg:
            strips[sid] = strip_jpeg
            strip_meta[sid] = {
                "positions": [round(float(pos), 4) for pos in positions],
                "frameCount": len(positions),
                "frameWidth": STRIP_FRAME_WIDTH,
            }
        if ocr_items:
            ocr_by_id[sid] = ocr_items

    untouched_shots = [
        copy.deepcopy(shot)
        for shot in old_shots
        if shot_id_of(shot) != parent_id
    ]
    _assign_new_shot_transcripts(new_shots, untouched_shots, raw_segments)

    shots: list[dict[str, Any]] = [*new_shots, *untouched_shots]
    shots.sort(
        key=lambda s: (
            float(s.get("start_sec") or 0.0),
            float(s.get("end_sec") or 0.0),
            shot_id_of(s),
        )
    )
    for position, shot in enumerate(shots, start=1):
        shot["index"] = position
    ensure_shot_ids({"shots": shots})
    for shot in new_shots:
        shot["keyframe_seed"] = f"{coverage_id}-s{shot['index']}"

    old_by_id = {shot_id_of(shot): shot for shot in old_shots}
    new_by_id = {shot_id_of(shot): shot for shot in shots}
    index_map: dict[int, int] = {}
    old_manual = old_result.get("manual_edits")
    old_manual_shots = (
        [e for e in old_manual.get("shots") or [] if isinstance(e, dict)]
        if isinstance(old_manual, Mapping)
        else []
    )
    manual_segment_indices: set[int] = set()
    for entry in old_manual_shots:
        if not entry.get("segment_index"):
            continue
        raw_index = entry.get("index")
        if raw_index is None:
            continue
        try:
            manual_segment_indices.add(int(str(raw_index)))
        except (TypeError, ValueError):
            continue
    for row in existing_originals:
        if not isinstance(row, Mapping) or row.get("kind") != "shot_segment":
            continue
        try:
            manual_segment_indices.add(int(str(row.get("target_key") or "")))
        except ValueError:
            continue
    manual_segment_values: dict[int, int] = {}
    for sid, old_shot in old_by_id.items():
        if sid == parent_id:
            continue
        old_index = _shot_index(old_shot)
        new_shot = new_by_id.get(sid)
        if new_shot is None:
            continue
        index_map[old_index] = _shot_index(new_shot)
        if old_index in manual_segment_indices:
            try:
                manual_segment_values[int(new_shot["index"])] = int(
                    old_shot.get("segment_index", 0)
                )
            except (TypeError, ValueError):
                continue

    duration = max((float(shot.get("end_sec") or 0.0) for shot in shots), default=0.0)
    structure_group = next((g for g in tag_groups if g.get("purpose") == "structure"), None)
    structure_tags = [t for t in (structure_group or {}).get("tags", []) if t.get("active", True)]
    video_group_ids = [str(g) for g in (template_spec.get("video_tag_group_ids") or [])]
    video_groups = [
        {
            **groups_by_id[gid],
            "tags": [t for t in groups_by_id[gid].get("tags", []) if t.get("active", True)],
        }
        for gid in video_group_ids
        if gid in groups_by_id and groups_by_id[gid].get("ai_selectable", True)
    ]
    screen_texts = {
        int(new_by_id[sid]["index"]): [str(item.get("text") or "") for item in items]
        for sid, items in ocr_by_id.items()
        if sid in new_by_id
    }
    await report("macro", 85, total, total, None)
    try:
        parsed, tokens = await _call_json_retry(
            macro_cfg.model,
            _macro_messages(
                duration_sec=duration,
                shots=_macro_shots_payload(shots, screen_texts=screen_texts),
                spec=template_spec,
                structure_tags=structure_tags,
                video_groups=video_groups,
                system_prompt=macro_cfg.system_prompt,
                user_prompt_template=macro_cfg.user_prompt_template,
                transcript_status=transcript_status_value,
                transcript_language=language,
                ownership=ownership_value,
            ),
            max_tokens=macro_cfg.max_tokens,
            deadline=deadline,
            temperature=macro_cfg.temperature,
            retry_hint=(
                "请精简整条字段与段落描述的文字，只输出一个 JSON 对象并确保完整闭合"
                "（上次因输出过长被截断）。"
            ),
            fallback_models=macro_cfg.fallbacks,
            backup_model=macro_cfg.fallback_model,
            stage="macro",
            usage_sink=usage_calls,
        )
    except ValueError as exc:
        raise PipelineError(f"整条综合失败：{exc}") from exc

    segments, video_fields, video_tags = _apply_macro_parsed(
        parsed,
        duration=duration,
        shots=shots,
        template_spec=template_spec,
        tag_groups=tag_groups,
        tag_problems=tag_problems,
    )
    for shot in shots:
        new_index = _shot_index(shot)
        if new_index in manual_segment_values:
            shot["segment_index"] = manual_segment_values[new_index]

    result = copy.deepcopy(old_result)
    result["shots"] = shots
    result["structure_segments"] = segments
    result["video_fields"] = video_fields
    result["video_tags"] = video_tags
    _sync_segment_ranges(result)

    split_records = [
        copy.deepcopy(dict(record))
        for record in (old_result.get("split_shots") or [])
        if isinstance(record, Mapping)
    ]
    split_records.append(
        {
            "parent_shot_id": parent_id,
            "parent_index": parent_index,
            "shot_ids": new_ids,
            "breakpoints": points,
        }
    )
    result["split_shots"] = split_records

    remapped_manual = _remap_manual_edits(
        old_result, parent_index=parent_index, index_map=index_map
    )
    old_for_apply = copy.deepcopy(dict(old_result))
    old_for_apply["manual_edits"] = remapped_manual
    final_originals = _remap_original_rows(
        existing_originals, parent_index=parent_index, index_map=index_map
    )
    video_level_originals = [
        row
        for row in final_originals
        if row["kind"] in ("video_field", "video_tags", "segment")
    ]
    result, updates = apply_manual_edits(
        old_for_apply, result, video_level_originals, repaired_indices=set()
    )
    result["manual_edits"] = copy.deepcopy(remapped_manual) if remapped_manual else None
    if updates:
        for row in final_originals:
            key = (row["kind"], row["target_key"])
            if key in updates:
                new_ai = updates[key]
                row["value"] = copy.deepcopy(new_ai.get("value"))
                if row["kind"] == "video_field":
                    row["badge"] = str(new_ai.get("badge") or "")

    old_warnings = [
        str(w) for w in (old_result.get("warnings") or []) if str(w).strip()
    ]
    warnings = [
        w
        for w in old_warnings
        if not _VISION_FAILED_WARNING.match(w) and not w.startswith("重新拆解失败：")
    ]
    for problem in dict.fromkeys(tag_problems):
        if problem not in warnings:
            warnings.append(problem)
    for shot in shots:
        if shot.get("vision_failed"):
            warnings.append(f"第 {int(shot.get('index') or 0)} 个镜头视觉分析失败，字段为空")
    result["warnings"] = warnings
    sync_warnings(result)

    await report("done", 100, total, total, None)
    usage_total = sum(int(call.get("total_tokens") or 0) for call in usage_calls)
    return ResplitOutcome(
        result=result,
        models=models_label,
        usage=usage_total,
        usage_run=build_usage_run("resplit", usage_calls),
        keyframes=keyframes,
        strips=strips,
        strip_meta=strip_meta,
        ocr_by_id=ocr_by_id,
        new_shot_ids=tuple(new_ids),
        originals=final_originals,
    )


__all__ = [
    "MAX_RESPLIT_BREAKPOINTS",
    "MIN_RESPLIT_GAP_SEC",
    "ResplitOutcome",
    "normalize_breakpoints",
    "run_resplit_pipeline",
]

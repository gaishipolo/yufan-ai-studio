"""失败镜头补跑：对已完成报告里 vision_failed 的镜头只重跑视觉分析，再重算整条综合。

- 不重跑 ASR / 翻译 / 其余镜头；
- 人工修订（原值表 `teardown_report_originals` 里记录过的目标）在重算后回填人工值，
  并把原值表更新为新的 AI 值；
- 纯流水线逻辑（不碰数据库），落库由 worker 负责。
"""

from __future__ import annotations

import asyncio
import copy
import re
import tempfile
import time
from collections.abc import Awaitable, Callable, Collection, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from modules.teardown.llm_settings import FeatureState, runtime_config, saved_model
from modules.teardown.pipeline import (
    LLM_BUDGET_SEC,
    ModelSelection,
    PipelineError,
    ShotSpan,
    _apply_macro_parsed,
    _attach_transcript_lines,
    _call_json_retry,
    _macro_messages,
    _macro_shots_payload,
    _segment_label,
    analyze_visual_shot,
    select_models,
    sync_warnings,
)
from modules.teardown.usage import build_usage_run

RepairProgressFn = Callable[[str, int, int | None, int | None, str | None], Awaitable[None]]

_VISION_FAILED_WARNING = re.compile(r"^第 \d+ 个镜头视觉分析失败，字段为空$")


@dataclass(frozen=True, slots=True)
class RepairOutcome:
    result: dict[str, Any]
    models: str
    usage: int
    usage_run: dict[str, Any]
    repaired_indices: tuple[int, ...]
    remaining_failed: tuple[int, ...]
    #: (kind, target_key) → 新的 AI 原值（写回 teardown_report_originals）
    original_updates: dict[tuple[str, str], dict[str, Any]]


def _is_vision_failed_warning(text: str) -> bool:
    return bool(_VISION_FAILED_WARNING.match(text.strip()))


def _shots_by_index(shots: Any) -> dict[int, dict[str, Any]]:
    out: dict[int, dict[str, Any]] = {}
    if not isinstance(shots, list):
        return out
    for shot in shots:
        if not isinstance(shot, dict):
            continue
        raw_index = shot.get("index")
        if raw_index is None:
            continue
        try:
            index = int(raw_index)
        except (TypeError, ValueError):
            continue
        out[index] = shot
    return out


def apply_manual_edits(
    old_result: Mapping[str, Any],
    new_result: dict[str, Any],
    originals: Sequence[Mapping[str, Any]],
    *,
    repaired_indices: Collection[int] = (),
) -> tuple[dict[str, Any], dict[tuple[str, str], dict[str, Any]]]:
    """补跑重算后保留人工修订，并返回需要写回原值表的新 AI 值。

    `originals` 里出现的目标 = 人工改过且尚未恢复的目标（见 TeardownReportOriginal）：
    把旧结果里的人工值回填到新结果对应位置，原值表改存新 AI 值（这样「恢复 AI 原值」
    恢复的是补跑后的结果）。结构段落的人工标签按旧段落中点映射到新段落。
    镜头级目标只有在对应镜头本次真的重跑过（`repaired_indices`）时才更新原值表：
    未重跑镜头的字段/标签沿用的是旧结果（已经包含人工值），原值表保持不动。
    """
    new = new_result
    updates: dict[tuple[str, str], dict[str, Any]] = {}
    if not originals:
        return new, updates

    old_shots = _shots_by_index(old_result.get("shots"))
    new_shots = _shots_by_index(new.get("shots"))
    old_video_fields: dict[str, dict[str, Any]] = {}
    for item in old_result.get("video_fields") or []:
        if isinstance(item, Mapping) and item.get("key"):
            old_video_fields[str(item["key"])] = dict(item)
    new_video_fields: dict[str, dict[str, Any]] = {}
    for item in new.get("video_fields") or []:
        if isinstance(item, dict) and item.get("key"):
            new_video_fields[str(item["key"])] = item
    old_tags: dict[str, dict[str, Any]] = {}
    for item in old_result.get("video_tags") or []:
        if isinstance(item, Mapping) and item.get("group_id"):
            old_tags[str(item["group_id"])] = dict(item)
    new_tags: dict[str, dict[str, Any]] = {}
    for item in new.get("video_tags") or []:
        if isinstance(item, dict) and item.get("group_id"):
            new_tags[str(item["group_id"])] = item
    old_segments: dict[int, dict[str, Any]] = {}
    for seg in old_result.get("structure_segments") or []:
        if isinstance(seg, Mapping) and seg.get("index") is not None:
            old_segments[int(seg["index"])] = dict(seg)
    new_segments: list[dict[str, Any]] = [
        seg for seg in (new.get("structure_segments") or []) if isinstance(seg, dict)
    ]

    for row in originals:
        kind = str(row.get("kind") or "")
        target_key = str(row.get("target_key") or "")
        if kind == "video_field":
            old_field = old_video_fields.get(target_key)
            new_field = new_video_fields.get(target_key)
            if old_field is None or new_field is None:
                continue
            updates[("video_field", target_key)] = {
                "value": copy.deepcopy(new_field.get("value")),
                "badge": str(new_field.get("badge") or ""),
            }
            new_field["value"] = copy.deepcopy(old_field.get("value"))
            new_field["badge"] = "manual"
        elif kind == "shot_field":
            if ":" not in target_key:
                continue
            raw_index, field_key = target_key.split(":", 1)
            try:
                index = int(raw_index)
            except ValueError:
                continue
            if index not in repaired_indices:
                continue
            old_shot = old_shots.get(index)
            new_shot = new_shots.get(index)
            if old_shot is None or new_shot is None:
                continue
            old_fields = old_shot.get("fields") or {}
            new_fields = new_shot.setdefault("fields", {})
            updates[("shot_field", target_key)] = {
                "value": new_fields.get(field_key, "")
            }
            new_fields[field_key] = old_fields.get(field_key, "")
        elif kind == "shot_proven":
            try:
                index = int(target_key)
            except ValueError:
                continue
            if index not in repaired_indices:
                continue
            old_shot = old_shots.get(index)
            new_shot = new_shots.get(index)
            if old_shot is None or new_shot is None:
                continue
            updates[("shot_proven", target_key)] = {
                "value": str(new_shot.get("proven_selling_points") or "")
            }
            new_shot["proven_selling_points"] = str(
                old_shot.get("proven_selling_points") or ""
            )
        elif kind == "shot_on_screen":
            try:
                index = int(target_key)
            except ValueError:
                continue
            if index not in repaired_indices:
                continue
            old_shot = old_shots.get(index)
            new_shot = new_shots.get(index)
            if old_shot is None or new_shot is None:
                continue
            updates[("shot_on_screen", target_key)] = {
                "value": copy.deepcopy(list(new_shot.get("on_screen_text") or []))
            }
            new_shot["on_screen_text"] = copy.deepcopy(
                list(old_shot.get("on_screen_text") or [])
            )
        elif kind == "shot_function_tags":
            try:
                index = int(target_key)
            except ValueError:
                continue
            if index not in repaired_indices:
                continue
            old_shot = old_shots.get(index)
            new_shot = new_shots.get(index)
            if old_shot is None or new_shot is None:
                continue
            updates[("shot_function_tags", target_key)] = {
                "value": copy.deepcopy(list(new_shot.get("function_tags") or []))
            }
            new_shot["function_tags"] = copy.deepcopy(
                list(old_shot.get("function_tags") or [])
            )
        elif kind == "shot_transcript_speaker":
            if ":" not in target_key:
                continue
            raw_index, raw_line = target_key.split(":", 1)
            try:
                index = int(raw_index)
                line_index = int(raw_line)
            except ValueError:
                continue
            old_shot = old_shots.get(index)
            new_shot = new_shots.get(index)
            if old_shot is None or new_shot is None:
                continue
            old_lines = old_shot.get("transcript_lines")
            new_lines = new_shot.get("transcript_lines")
            if not isinstance(old_lines, list) or not isinstance(new_lines, list):
                continue
            if (
                line_index < 0
                or line_index >= len(old_lines)
                or line_index >= len(new_lines)
                or not isinstance(old_lines[line_index], dict)
                or not isinstance(new_lines[line_index], dict)
            ):
                continue
            old_line = old_lines[line_index]
            new_line = new_lines[line_index]
            if index in repaired_indices:
                updates[("shot_transcript_speaker", target_key)] = {
                    "value": str(
                        new_line.get("speaker_label")
                        or new_line.get("voice")
                        or new_line.get("speaker")
                        or ""
                    )
                }
            new_line["speaker_label"] = str(
                old_line.get("speaker_label")
                or old_line.get("voice")
                or old_line.get("speaker")
                or ""
            )
        elif kind == "video_tags":
            old_group = old_tags.get(target_key)
            new_group = new_tags.get(target_key)
            if old_group is None or new_group is None:
                continue
            updates[("video_tags", target_key)] = {
                "value": copy.deepcopy(list(new_group.get("tags") or []))
            }
            new_group["tags"] = copy.deepcopy(list(old_group.get("tags") or []))
        elif kind == "segment":
            try:
                index = int(target_key)
            except ValueError:
                continue
            old_seg = old_segments.get(index)
            if old_seg is None:
                continue
            try:
                mid = (
                    float(old_seg.get("start_sec") or 0) + float(old_seg.get("end_sec") or 0)
                ) / 2
            except (TypeError, ValueError):
                continue
            target = next(
                (
                    seg
                    for seg in new_segments
                    if float(seg.get("start_sec") or 0) - 0.01
                    <= mid
                    <= float(seg.get("end_sec") or 0) + 0.01
                ),
                None,
            )
            if target is None:
                continue
            updates[("segment", target_key)] = {
                "value": {
                    "tag_id": target.get("tag_id"),
                    "label": str(target.get("label") or ""),
                    "stage": target.get("stage"),
                }
            }
            target["tag_id"] = old_seg.get("tag_id")
            target["label"] = str(old_seg.get("label") or "")
            target["stage"] = old_seg.get("stage")

    if isinstance(old_result.get("manual_edits"), dict):
        new["manual_edits"] = copy.deepcopy(old_result.get("manual_edits"))
    return new, updates


async def run_repair_pipeline(
    video_path: Path,
    *,
    existing_result: Mapping[str, Any],
    template_spec: Mapping[str, Any],
    tag_groups: Sequence[Mapping[str, Any]],
    progress: RepairProgressFn | None = None,
    llm_settings: Mapping[str, FeatureState] | None = None,
    ownership: str = "",
    coverage_id: str = "shot",
    originals: Sequence[Mapping[str, Any]] = (),
) -> RepairOutcome:
    """补跑已完成报告里的失败镜头，并重算整条综合；人工修订在重算后回填。"""

    async def report(
        stage: str, pct: int, done: int | None = None, total: int | None = None,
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

    old_shots_raw = existing_result.get("shots")
    if not isinstance(old_shots_raw, list):
        raise PipelineError("报告里没有可补跑的镜头")
    shots: list[dict[str, Any]] = []
    spans: list[ShotSpan] = []
    for raw in old_shots_raw:
        if not isinstance(raw, Mapping):
            continue
        raw_index = raw.get("index")
        raw_start = raw.get("start_sec")
        raw_end = raw.get("end_sec")
        if raw_index is None or raw_start is None or raw_end is None:
            continue
        try:
            index = int(raw_index)
            start_sec = float(raw_start)
            end_sec = float(raw_end)
        except (TypeError, ValueError):
            continue
        shots.append(copy.deepcopy(dict(raw)))
        spans.append(ShotSpan(index=index, start_sec=start_sec, end_sec=end_sec))
    shots.sort(key=lambda s: int(s.get("index") or 0))
    spans.sort(key=lambda s: s.index)
    failed_indices = {int(s["index"]) for s in shots if s.get("vision_failed")}
    if not failed_indices:
        raise PipelineError("这份报告没有失败的镜头，无需补跑")
    failed_spans = [sp for sp in spans if sp.index in failed_indices]
    total = len(failed_spans)

    language = str(existing_result.get("transcript_language") or "")
    raw_segments: list[dict[str, Any]] = [
        dict(seg)
        for seg in (existing_result.get("transcript_segments") or [])
        if isinstance(seg, Mapping)
    ]
    asr_raw = existing_result.get("asr")
    asr_info = asr_raw if isinstance(asr_raw, Mapping) else {}
    transcript_status_value = str(asr_info.get("status") or "") or "unknown"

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
    repaired: list[int] = []
    remaining: list[int] = []
    deadline = time.monotonic() + LLM_BUDGET_SEC
    done = 0
    await report("visual", 35, 0, total, None)

    shots_by_index = {int(s["index"]): s for s in shots}
    sem = asyncio.Semaphore(max(1, int(visual_cfg.concurrency or 1)))

    async def repair_one(span: ShotSpan, root: Path) -> tuple[int, dict[str, Any], bool]:
        async with sem:
            shot, ok, _frame, _tokens, _strip, _positions, _ocr = await analyze_visual_shot(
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
            return span.index, shot, ok

    with tempfile.TemporaryDirectory(prefix="teardown-repair-") as folder:
        root = Path(folder)
        tasks = [asyncio.create_task(repair_one(span, root)) for span in failed_spans]
        try:
            for future in asyncio.as_completed(tasks):
                index, new_shot, ok = await future
                old_shot = shots_by_index.get(index) or {}
                if ok:
                    seed = str(old_shot.get("keyframe_seed") or "")
                    if seed:
                        new_shot["keyframe_seed"] = seed
                    if old_shot.get("keyframe_key"):
                        new_shot["keyframe_key"] = old_shot["keyframe_key"]
                    new_shot.pop("vision_failed", None)
                    shots_by_index[index] = new_shot
                    repaired.append(index)
                else:
                    remaining.append(index)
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

    shots = [shots_by_index[i] for i in sorted(shots_by_index)]
    if not repaired:
        raise PipelineError(f"失败镜头补跑未成功（{total} 个镜头视觉分析仍然失败）")

    for shot in shots:
        own_o = [
            s.get("original", "")
            for s in raw_segments
            if shot["start_sec"] <= (s["start_sec"] + s["end_sec"]) / 2 <= shot["end_sec"]
        ]
        own_z = [
            s.get("zh", "")
            for s in raw_segments
            if shot["start_sec"] <= (s["start_sec"] + s["end_sec"]) / 2 <= shot["end_sec"]
        ]
        shot["transcript_original"] = " ".join(str(x) for x in own_o if x)
        shot["transcript_zh"] = " ".join(str(x) for x in own_z if x)
    _attach_transcript_lines(shots, raw_segments)

    await report("macro", 85, total, total, None)
    duration = max((float(s.get("end_sec") or 0.0) for s in shots), default=0.0)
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
    try:
        parsed, _tokens = await _call_json_retry(
            macro_cfg.model,
            _macro_messages(
                duration_sec=duration,
                shots=_macro_shots_payload(shots),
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
    except Exception as exc:  # noqa: BLE001 - 综合失败由调用方保留原报告
        raise PipelineError(f"整条综合失败：{exc}") from exc

    segments, video_fields, video_tags = _apply_macro_parsed(
        parsed,
        duration=duration,
        shots=shots,
        template_spec=template_spec,
        tag_groups=tag_groups,
        tag_problems=tag_problems,
    )

    old_warnings = [str(w) for w in (existing_result.get("warnings") or []) if str(w).strip()]
    warnings = [w for w in old_warnings if not _is_vision_failed_warning(w)]
    for idx in sorted(set(remaining)):
        warnings.append(f"第 {idx} 个镜头视觉分析失败，字段为空")
    for problem in dict.fromkeys(tag_problems):
        if problem not in warnings:
            warnings.append(problem)

    old = copy.deepcopy(dict(existing_result))
    result: dict[str, Any] = copy.deepcopy(dict(existing_result))
    result["shots"] = shots
    result["structure_segments"] = segments
    result["video_fields"] = video_fields
    result["video_tags"] = video_tags
    result["warnings"] = warnings
    merged, original_updates = apply_manual_edits(
        old, result, originals, repaired_indices=set(repaired)
    )
    sync_warnings(merged)
    await report("done", 100, total, total, None)
    usage_total = sum(int(call.get("total_tokens") or 0) for call in usage_calls)
    return RepairOutcome(
        result=merged,
        models=models_label,
        usage=usage_total,
        usage_run=build_usage_run("repair", usage_calls),
        repaired_indices=tuple(sorted(repaired)),
        remaining_failed=tuple(sorted(set(remaining))),
        original_updates=original_updates,
    )


__all__ = ["RepairOutcome", "apply_manual_edits", "run_repair_pipeline"]

"""拆解规则参数（Phase 2）：默认值、校验 / 规范化、规则摘要与就绪检查。

参数存在模板 spec 的 `params` 里（snake_case 落库；对外由 TeardownRuleParamsOut 转 camelCase）：
- scene_threshold：ffmpeg scdet 场景阈值（0–100，默认 9，等价于原 detect_boundaries 写死的 9）
- min_seconds / max_seconds：最短镜头（默认 0.8s）/ 单镜头最长时长（默认 15s；超过时按口播
  句子边界拆成多段，无口播时按均分兜底）
- frame_position / frame_positions：抽帧位置（0–1）；frame_positions 为空时用
  frame_position，再为空用默认三帧
- anchors：强制切点（秒，升序去重），优先于最短镜头合并不把锚点边界吃掉
- asr / language：是否做口播转写 / 指定语种（空 = 自动）
- questions：补充关注问题（追加进模板分析指导占位符，供模型填字段时参考）

未配置 params 的旧模板 / 旧报告快照一律按默认值解析，行为与改造前一致。
"""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Mapping
from typing import Any

from core.exceptions import BadRequest

#: 与 pipeline 现有常量保持一致的默认值
#: （见 pipeline.detect_boundaries / build_shots / STRIP_FRAME_POSITIONS）
DEFAULT_SCENE_THRESHOLD = 9.0
DEFAULT_MIN_SECONDS = 0.8
DEFAULT_MAX_SECONDS = 15.0
DEFAULT_FRAME_POSITIONS: tuple[float, ...] = (0.15, 0.5, 0.85)
MAX_FRAME_POSITIONS = 6
MAX_ANCHORS = 20
MAX_QUESTIONS = 10
MAX_QUESTION_CHARS = 200
ANCHOR_MAX_SEC = 600.0


def _number(
    raw: Mapping[str, Any], key: str, default: float, lo: float, hi: float, label: str
) -> float:
    value = raw.get(key)
    if value is None or value == "":
        return default
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise BadRequest(f"规则参数「{label}」必须是数字")
    number = float(value)
    if not math.isfinite(number) or number < lo or number > hi:
        raise BadRequest(f"规则参数「{label}」需在 {lo:g}–{hi:g} 之间")
    return number


def _position(value: Any, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise BadRequest(f"规则参数「{label}」必须是 0–1 之间的数字")
    number = float(value)
    if not math.isfinite(number) or number <= 0 or number >= 1:
        raise BadRequest(f"规则参数「{label}」需大于 0 且小于 1")
    return round(number, 4)


def normalize_rule_params(raw: Mapping[str, Any] | None) -> dict[str, Any]:
    """校验并规范化规则参数，返回完整的 snake_case 字典（非法抛 BadRequest）。"""
    data: Mapping[str, Any] = raw if isinstance(raw, Mapping) else {}
    scene_threshold = _number(
        data, "scene_threshold", DEFAULT_SCENE_THRESHOLD, 0.01, 100.0, "场景阈值 scene_threshold"
    )
    min_seconds = _number(
        data, "min_seconds", DEFAULT_MIN_SECONDS, 0.1, 30.0, "最短镜头 min_seconds"
    )
    max_seconds = _number(
        data, "max_seconds", DEFAULT_MAX_SECONDS, 0.5, 60.0, "最长镜头 max_seconds"
    )
    if min_seconds > max_seconds:
        raise BadRequest("规则参数「最短镜头」不能大于「最长镜头」")

    single_frame: float | None = None
    if data.get("frame_position") not in (None, ""):
        single_frame = _position(data.get("frame_position"), "frame_position")
    raw_positions = data.get("frame_positions")
    positions: list[float] = []
    if raw_positions is not None:
        if not isinstance(raw_positions, (list, tuple)):
            raise BadRequest("规则参数「frame_positions」必须是数组")
        for item in raw_positions:
            pos = _position(item, "frame_positions")
            if pos not in positions:
                positions.append(pos)
        if len(positions) > MAX_FRAME_POSITIONS:
            raise BadRequest(f"抽帧位置最多 {MAX_FRAME_POSITIONS} 个")
    if not positions:
        positions = [single_frame] if single_frame is not None else list(DEFAULT_FRAME_POSITIONS)

    raw_anchors = data.get("anchors")
    anchors: list[float] = []
    if raw_anchors is not None:
        if not isinstance(raw_anchors, (list, tuple)):
            raise BadRequest("规则参数「anchors」必须是数组")
        if len(raw_anchors) > MAX_ANCHORS:
            raise BadRequest(f"强制切点最多 {MAX_ANCHORS} 个")
        for item in raw_anchors:
            if isinstance(item, bool) or not isinstance(item, (int, float)):
                raise BadRequest("规则参数「anchors」必须是秒数")
            second = float(item)
            if not math.isfinite(second) or second <= 0 or second > ANCHOR_MAX_SEC:
                raise BadRequest(f"强制切点需在 0–{ANCHOR_MAX_SEC:g} 秒之间")
            anchors.append(round(second, 2))
        anchors = sorted(set(anchors))

    raw_asr = data.get("asr")
    asr = raw_asr if isinstance(raw_asr, bool) else True

    language = str(data.get("language") or "").strip().lower()
    language_ok = all(ch.isascii() and (ch.isalpha() or ch == "-") for ch in language)
    if len(language) > 16 or (language and not language_ok):
        raise BadRequest("规则参数「language」只能是不超过 16 位的语种代码（如 zh、en）")

    raw_questions = data.get("questions")
    questions: list[str] = []
    if raw_questions is not None:
        if not isinstance(raw_questions, (list, tuple)):
            raise BadRequest("规则参数「questions」必须是数组")
        for item in raw_questions:
            if not isinstance(item, str):
                raise BadRequest("关注问题必须是文字")
            text = item.strip()
            if not text:
                continue
            if len(text) > MAX_QUESTION_CHARS:
                raise BadRequest(f"每条关注问题不超过 {MAX_QUESTION_CHARS} 个字")
            questions.append(text)
        if len(questions) > MAX_QUESTIONS:
            raise BadRequest(f"关注问题最多 {MAX_QUESTIONS} 条")

    adapter = str(data.get("adapter") or "").strip().lower()
    if adapter and (len(adapter) > 32 or not all(ch.isalnum() or ch in "-_" for ch in adapter)):
        raise BadRequest("规则参数「adapter」只能是字母/数字/-/_，且不超过 32 位")

    return {
        "scene_threshold": round(scene_threshold, 3),
        "min_seconds": round(min_seconds, 3),
        "max_seconds": round(max_seconds, 3),
        "frame_position": single_frame,
        "frame_positions": positions,
        "anchors": anchors,
        "asr": asr,
        "language": language,
        "questions": questions,
        "adapter": adapter,
    }


def resolve_rule_params(spec: Mapping[str, Any] | None) -> dict[str, Any]:
    """从模板 / 报告快照解析规则参数；缺省或历史脏数据回落到默认值（不抛错）。"""
    raw = spec.get("params") if isinstance(spec, Mapping) else None
    try:
        return normalize_rule_params(raw if isinstance(raw, Mapping) else None)
    except BadRequest:
        return normalize_rule_params(None)


def spec_analysis_guidance(spec: Mapping[str, Any]) -> str:
    """模板分析指导 + 补充关注问题（供视觉 / 综合提示词占位符 analysis_guidance 使用）。"""
    base = str(spec.get("analysis_guidance") or "").strip()
    questions = resolve_rule_params(spec).get("questions") or []
    if not questions:
        return base
    lines = "\n".join(f"- {q}" for q in questions)
    block = "补充关注问题：\n" + lines
    return f"{base}\n{block}" if base else block


def spec_digest(spec: Mapping[str, Any]) -> str:
    """规则摘要（行为相关部分）：模板名 / 描述不影响结果，不参与；参数用规范化后的值。

    引用适配器时把入口脚本 sha256 也计入摘要：脚本变化后摘要随之变化（旧批次不复用）。
    """
    params = resolve_rule_params(spec)
    adapter_name = str(params.get("adapter") or "")
    adapter_sha = ""
    if adapter_name:
        from modules.teardown.adapters import adapter_digest

        adapter_sha = adapter_digest(adapter_name)
    rule_view = {
        "params": params,
        "adapterDigest": adapter_sha,
        "analysis_guidance": str(spec.get("analysis_guidance") or ""),
        "structure_instruction": str(spec.get("structure_instruction") or ""),
        "shot_fields": list(spec.get("shot_fields") or []),
        "video_fields": list(spec.get("video_fields") or []),
        "video_tag_group_ids": list(spec.get("video_tag_group_ids") or []),
        "shot_tag_group_id": str(spec.get("shot_tag_group_id") or ""),
    }
    payload = json.dumps(rule_view, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def report_reuse_digest(template_digest: str, storage_key: str, ownership_kind: str) -> str:
    """单条拆解「同条件复用」判据：同一条目 + 同一视频文件 + 同一规则摘要 + 同归属。

    归属会进入视觉 / 综合提示词；视频补片后 storage_key 变化，均不能复用旧报告。
    """
    raw = f"{template_digest}\n{storage_key}\n{ownership_kind}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def template_ready(spec: Mapping[str, Any]) -> tuple[bool, str]:
    """模板当前能不能直接跑：视觉 / 文本模型可用；声明要转写时语音转写也可用。

    仅作提示（不阻止创建报告，真正失败仍按流水线报错处理）。
    """
    try:
        from modules.teardown.pipeline import select_models

        select_models(require_image=True)
    except Exception as exc:  # noqa: BLE001 - 就绪检查不抛错
        message = str(exc) or type(exc).__name__
        return False, message[:200]
    params = resolve_rule_params(spec)
    if params.get("asr", True):
        try:
            from infra.asr import get_status

            status = get_status()
            if not getattr(status, "available", False):
                reason = str(getattr(status, "reason", "") or "未配置")
                return False, ("语音转写不可用：" + reason)[:200]
        except Exception as exc:  # noqa: BLE001
            return False, ("语音转写检查失败：" + str(exc))[:200]
    adapter_name = str(params.get("adapter") or "").strip()
    if adapter_name:
        try:
            from modules.teardown.adapters import adapter_ready

            ok, reason = adapter_ready(adapter_name)
            if not ok:
                return False, ("适配器不可用：" + reason)[:200]
        except Exception as exc:  # noqa: BLE001
            return False, ("适配器检查失败：" + str(exc))[:200]
    return True, ""


def stored_template_problems(spec: Any) -> list[str]:
    """启动校验：库里存的模板 spec.params 是否还能被解析（旧模板没有 params 视为正常）。"""
    if not isinstance(spec, Mapping) or "params" not in spec:
        return []
    raw = spec.get("params")
    if raw is None:
        return []
    try:
        normalize_rule_params(raw if isinstance(raw, Mapping) else None)
    except BadRequest as exc:
        return [str(exc)]
    return []

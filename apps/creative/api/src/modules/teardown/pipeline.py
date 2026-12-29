"""真实拆解流水线：镜头切分 → 本地 ASR → 外文翻译 → 逐镜头视觉 → 整条综合。

这里只做「输入原片文件，产出 ReportResult」，不碰数据库、不读任务状态；
进度与落库由 worker 注入的 `progress` 回调负责。这样流水线可以单独测试，
也可以被脚本直接调用验证真实视频。
"""

from __future__ import annotations

import asyncio
import difflib
import json
import math
import re
import subprocess
import tempfile
import time
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from dataclasses import field as dataclass_field
from pathlib import Path
from typing import Any, cast

import imageio_ffmpeg

from core.logging import get_logger
from core.redact import redact_text
from infra.asr import ASR_MODEL_NAME, get_local_transcriber, get_transcriber
from infra.asr.audio import extract_audio
from infra.asr.base import record_audio_cleanup
from infra.llm import LlmImagePart, LlmMessage, LlmRequest, LlmTextPart
from infra.llm import complete as llm_complete
from infra.llm.json_fence import strip_json_fence
from infra.llm.providers.source import (
    CAPABILITY_IMAGE,
    CAPABILITY_TEXT,
    MODEL_CHAIN_KEY,
    discover_provider_names,
    effective,
    load_provider_profile,
    model_call_cost,
    parse_model_chain,
    resolve_model_profile,
)
from infra.media_probe import MediaProbeError, extract_frame
from infra.runtime_settings.resolve import get_resolver
from modules.teardown.audio_features import audio_summary_text, extract_audio_features
from modules.teardown.builtin import G_FORM
from modules.teardown.evidence import build_evidence
from modules.teardown.evidence_refs import normalize_evidence_refs, normalize_field_evidence
from modules.teardown.llm_settings import (
    MACRO_OUTPUT_SHAPE,
    VISUAL_OUTPUT_SHAPE,
    FeatureState,
    defaults_for,
    render_user_prompt,
    runtime_config,
    saved_model,
)
from modules.teardown.ocr import ocr_available, ocr_prompt_text, recognize_strip
from modules.teardown.rules import (
    DEFAULT_SCENE_THRESHOLD,
    resolve_rule_params,
    spec_analysis_guidance,
)
from modules.teardown.shot_identity import ensure_shot_ids, new_shot_id
from modules.teardown.usage import build_usage_run
from modules.teardown.voice_gender import annotate_segment_speakers, f0_frames_from_wav

logger = get_logger(__name__)

#: 兼容旧引用；实际时长上限按 `get_limits().max_duration_sec`（默认 180 秒，可配）
MAX_DURATION_SEC = 180.0
MIN_DURATION_SEC = 1.0


def max_duration_limit() -> float:
    """拆解时长上限（统一配置出口；测试可直接改环境变量）。"""

    from modules.teardown.limits import get_limits

    return float(get_limits().max_duration_sec)


MAX_SHOTS = 24
MIN_SHOT_SEC = 0.8
#: 单个镜头最长时长（秒）：超过的段按口播句子边界拆分（无口播时均分兜底）；默认与复刻 15 秒上限一致
SPLIT_LONG_SHOT_SEC = 15.0
#: 切分前的候选段数保护：超过直接报错，防止极端场景阈值 / 最短镜头把任务拖垮
MAX_RAW_SHOTS = 1000
#: LLM 阶段的墙钟预算（秒）。job 超时 1800s，ASR 最坏 120s 抽音频 + 600s 转写，
#: 这里收在 17 分钟，保证「ASR + LLM」最坏 1740s 仍落在 job 超时内。
LLM_BUDGET_SEC = 17 * 60
#: 模型返回不是合法 JSON 或输出超出 max_tokens 被截断时的最大重试次数（首次调用之外）。
MAX_JSON_RETRIES = 3
#: 因截断重试时自动放大 max_tokens 的上限（推理模型的思考 token 也计入该预算）。
JSON_MAX_TOKENS_CEILING = 8192
#: 视觉输入：镜头多帧横向拼图（每帧 320px 宽）。
#: 模板显式配置了抽帧位置就照用；没配时按镜头时长自适应 3–4 帧（见 strip_positions_for_shot）。
STRIP_FRAME_WIDTH = 320
STRIP_FRAME_POSITIONS = (0.15, 0.5, 0.85)
#: 自适应抽帧位置（镜头内 0–1 相对位置）：短镜头 3 帧、≥3 秒 4 帧
SHORT_SHOT_FRAME_POSITIONS = (0.12, 0.5, 0.88)
LONG_SHOT_FRAME_POSITIONS = (0.1, 0.37, 0.63, 0.9)
ADAPTIVE_FRAME_MIN_SEC = 3.0
#: 单个镜头视觉分析失败（重试后仍失败）时，允许降级为占位镜头的最大失败比例；
#: 全部失败或超过该比例仍判整份报告失败。
MAX_VISION_FAILURE_RATIO = 0.5
#: 标签数量上限：视觉每镜头最多 3 个功能标签；整条标签单选组 1 个、多选组 3 个，创意形式 2 个。
MAX_VISUAL_FUNCTION_TAGS = 3
MAX_CREATIVE_FORM_TAGS = 2
MAX_MULTI_VIDEO_TAGS = 3

_SCD_TIME = re.compile(r"lavfi\.scd\.time=([0-9]+(?:\.[0-9]+)?)")

ProgressFn = Callable[[str, int, int | None, int | None, str | None], Awaitable[None]]


class PipelineError(RuntimeError):
    """流水线执行失败：消息可以直接展示给用户。"""


@dataclass(frozen=True, slots=True)
class VideoMeta:
    duration_sec: float
    width: int
    height: int
    fps: float
    has_audio: bool
    #: 编码信息（判断浏览器能否直接播放；默认空串兼容旧构造）
    vcodec: str = ""
    acodec: str = ""
    pix_fmt: str = ""


@dataclass(frozen=True, slots=True)
class ModelSelection:
    vision: str
    text: str

    @property
    def label(self) -> str:
        return f"视觉：{self.vision} · 文本：{self.text}"


@dataclass(frozen=True, slots=True)
class ShotSpan:
    index: int  # 1-based，与报告一致
    start_sec: float
    end_sec: float


@dataclass(frozen=True, slots=True)
class PipelineOutcome:
    result: dict[str, Any]
    models: str
    usage: int
    #: 逐镜头关键帧 JPEG 原始字节：worker 负责落对象存储并回填 key
    keyframes: dict[int, bytes] = dataclass_field(default_factory=dict)
    #: 本次运行的 LLM 用量明细（逐次调用 + 分阶段汇总），worker 负责落库
    usage_run: dict[str, Any] | None = None
    #: 证据包：逐镜头多帧拼图 JPEG（worker 落对象存储并把 stripKey 回填到 evidence）
    strips: dict[int, bytes] = dataclass_field(default_factory=dict)
    #: 逐镜头抽帧元信息：{index: {"positions": [...], "frameCount": n, "frameWidth": w}}
    strip_meta: dict[int, dict[str, Any]] = dataclass_field(default_factory=dict)
    #: 证据包 v1（见 modules.teardown.evidence）：worker 落 teardown_report_evidence
    evidence: dict[str, Any] | None = None


# --------------------------------------------------------------------------- #
# 模型选择
# --------------------------------------------------------------------------- #
def select_models(*, require_image: bool = True) -> ModelSelection:
    """从现有 LLM 配置里挑「声明了 image 能力」的视觉模型与文本模型。

    顺序：`LLM_MODEL_CHAIN` 优先，其次按供应商/模型表顺序扫描；缺密钥或
    供应商配置坏的项直接跳过。没有任何可用视觉模型时明确报错，不静默降级。
    """
    values = get_resolver().values()
    chain_raw, _ = effective(MODEL_CHAIN_KEY, values)
    try:
        chain = list(parse_model_chain(chain_raw))
    except ValueError:
        chain = []
    candidates: list[str] = list(chain)
    for name in discover_provider_names(values):
        try:
            provider = load_provider_profile(name, values)
        except ValueError:
            continue
        for spec in provider.specs:
            if spec.id not in candidates:
                candidates.append(spec.id)

    vision = ""
    text = ""
    for model_id in candidates:
        try:
            model_profile = resolve_model_profile(model_id, values)
        except ValueError:
            continue
        caps = model_profile.spec.capabilities
        if not vision and CAPABILITY_IMAGE in caps and CAPABILITY_TEXT in caps:
            vision = model_id
        if not text and CAPABILITY_TEXT in caps:
            text = model_id
        if vision and text:
            break
    if require_image and not vision:
        raise PipelineError(
            "LLM 配置中没有声明 image（且含 text）能力的可用模型，"
            "请先在 LLM 配置页为视觉模型勾选图片能力"
        )
    if not text:
        raise PipelineError("LLM 配置中没有可用的文本模型")
    return ModelSelection(vision=vision, text=text)


# --------------------------------------------------------------------------- #
# 探测 / 切分 / 抽帧
# --------------------------------------------------------------------------- #
def probe_video(path: Path) -> VideoMeta:
    import av  # 可选依赖 api[asr]：延迟导入，保证未装 ASR extra 的环境也能装配应用

    try:
        with av.open(str(path)) as container:
            stream = next((s for s in container.streams if s.type == "video"), None)
            if stream is None:
                raise PipelineError("文件中没有视频画面，无法拆解")
            duration = 0.0
            if container.duration:
                duration = float(container.duration) / float(av.time_base)
            if duration <= 0 and stream.duration and stream.time_base:
                duration = float(stream.duration * stream.time_base)
            has_audio = any(s.type == "audio" for s in container.streams)
            audio_stream = next((s for s in container.streams if s.type == "audio"), None)
            audio_codec_context = (
                cast(Any, audio_stream.codec_context) if audio_stream is not None else None
            )
            fps = float(stream.average_rate) if stream.average_rate else 0.0
            codec_context = cast(Any, stream.codec_context)
            return VideoMeta(
                duration_sec=round(duration, 3),
                width=int(codec_context.width or 0),
                height=int(codec_context.height or 0),
                fps=round(fps, 2),
                has_audio=has_audio,
                vcodec=str(getattr(codec_context, "name", "") or ""),
                acodec=(
                    str(getattr(audio_codec_context, "name", "") or "")
                    if audio_codec_context is not None
                    else ""
                ),
                pix_fmt=str(getattr(codec_context, "pix_fmt", "") or ""),
            )
    except PipelineError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise PipelineError(f"视频无法解码：{exc}") from exc
    raise PipelineError("视频无法解码")


def detect_boundaries(
    path: Path, duration_sec: float, *, timeout: float = 60.0, threshold: float | None = None
) -> list[float]:
    """ffmpeg scdet 场景切点；threshold 为空用默认 9；只返回 (0, 结尾) 之间的升序时间点。"""
    level = DEFAULT_SCENE_THRESHOLD if threshold is None else threshold
    command = [
        imageio_ffmpeg.get_ffmpeg_exe(),
        "-hide_banner",
        "-nostdin",
        "-i",
        str(path),
        "-an",
        "-vf",
        f"scdet=threshold={level:g},metadata=print:key=lavfi.scd.time:file=-",
        "-f",
        "null",
        "-",
    ]
    result = subprocess.run(command, capture_output=True, text=True, timeout=timeout)
    if result.returncode != 0:
        tail = (result.stderr or "").strip().splitlines()[-1:] or ["ffmpeg 镜头检测失败"]
        raise PipelineError(tail[0][:300])
    text = f"{result.stdout or ''}\n{result.stderr or ''}"
    edge = 0.2
    values = {
        round(float(raw), 3)
        for raw in _SCD_TIME.findall(text)
        if edge < float(raw) < max(edge + 0.1, duration_sec - edge)
    }
    return sorted(values)


def sentence_boundaries(segments: Sequence[Mapping[str, Any]]) -> list[float]:
    """口播句子边界候选时间点（各分段的起止秒）：给超长镜头挑拆分点用。"""
    marks: set[float] = set()
    for seg in segments:
        if not isinstance(seg, Mapping):
            continue
        raw_start = seg.get("start_sec")
        raw_end = seg.get("end_sec")
        if raw_start is None or raw_end is None:
            continue
        try:
            start = round(float(raw_start), 2)
            end = round(float(raw_end), 2)
        except (TypeError, ValueError):
            continue
        if end > start:
            marks.add(start)
            marks.add(end)
    return sorted(marks)


_CLAUSE_SPLIT_RE = re.compile(r"(?<=[，。！？；：、,.!?;:])")
#: 没有标点的长句按字数再切小段（主 ASR 偶尔整段不带标点，整段挂到一个镜头会让其余镜头没台词）
_MAX_CLAUSE_ALIGN_CHARS = 28
_ALIGN_DIGITS = str.maketrans("0123456789", "零一二三四五六七八九")
_ALIGN_VARIANTS = str.maketrans({"幺": "一", "兩": "两"})
_ALIGN_PUNCT = frozenset("，。！？、；：,.!?;:…—~·-「」\"'“”‘’（）()【】[]<>《》 \t\r\n")


def _align_chars(text: str) -> list[str]:
    """对齐用的归一化字符：繁转简、数字转中文、幺/兩归一、去标点空白。"""
    converted = _to_simplified(str(text or "")).translate(_ALIGN_DIGITS).translate(_ALIGN_VARIANTS)
    return [ch for ch in converted if ch not in _ALIGN_PUNCT and not ch.isspace()]


def _split_long_clause(clause: str, max_chars: int = _MAX_CLAUSE_ALIGN_CHARS) -> list[str]:
    """按对齐字数把超长句再切成小段；切点不丢字符，时间由对齐后的逐字时间决定。"""
    if len(_align_chars(clause)) <= max_chars:
        return [clause]
    pieces: list[str] = []
    buf: list[str] = []
    count = 0
    for ch in clause:
        buf.append(ch)
        if ch not in _ALIGN_PUNCT and not ch.isspace():
            count += 1
        if count >= max_chars:
            piece = "".join(buf).strip()
            if piece:
                pieces.append(piece)
            buf = []
            count = 0
    rest = "".join(buf).strip()
    if rest:
        pieces.append(rest)
    return pieces


def _split_timed_clauses(
    text: str, words: Sequence[Mapping[str, Any]], *, duration: float = 0.0
) -> list[dict[str, Any]]:
    """用本地 whisper 词级时间轴对齐主 ASR 文案：按标点切短句，逐句给起止时间。

    文本保留主 ASR（minimax）原文，时间来自 whisper：字级对齐用 difflib 匹配（数字转中文、
    幺/兩归一、繁转简、去标点），未匹配的字在相邻已匹配时间之间线性插值。对齐失败返回 []。
    """
    parts = _CLAUSE_SPLIT_RE.split(str(text or ""))
    clauses: list[str] = []
    for part in parts:
        clean = part.strip().rstrip("，。！？；：、,.!?;:… ")
        if clean and _align_chars(clean):
            clauses.extend(_split_long_clause(clean))
    if not clauses:
        return []
    hyp_chars: list[str] = []
    hyp_starts: list[float] = []
    hyp_ends: list[float] = []
    for word in words:
        if not isinstance(word, Mapping):
            continue
        char_list = _align_chars(str(word.get("text") or ""))
        if not char_list:
            continue
        raw_start = word.get("start_sec")
        raw_end = word.get("end_sec")
        if raw_start is None or raw_end is None:
            continue
        try:
            start = float(raw_start)
            end = max(start, float(raw_end))
        except (TypeError, ValueError):
            continue
        span = max(0.0, end - start)
        count = len(char_list)
        for index, char in enumerate(char_list):
            hyp_chars.append(char)
            hyp_starts.append(start + span * index / count)
            hyp_ends.append(start + span * (index + 1) / count)
    if not hyp_chars:
        return []
    ref_chars: list[str] = []
    ranges: list[tuple[int, int, str]] = []
    for clause in clauses:
        char_list = _align_chars(clause)
        if not char_list:
            continue
        begin = len(ref_chars)
        ref_chars.extend(char_list)
        ranges.append((begin, len(ref_chars), clause))
    if not ref_chars:
        return []
    ref_len = len(ref_chars)
    starts: list[float | None] = [None] * ref_len
    ends: list[float | None] = [None] * ref_len
    matcher = difflib.SequenceMatcher(None, ref_chars, hyp_chars, autojunk=False)
    for tag, i1, i2, j1, _j2 in matcher.get_opcodes():
        if tag == "equal":
            for k in range(i2 - i1):
                starts[i1 + k] = hyp_starts[j1 + k]
                ends[i1 + k] = hyp_ends[j1 + k]
    tail_end = max(duration if duration > 0 else hyp_ends[-1], hyp_ends[-1])
    index = 0
    while index < ref_len:
        if starts[index] is not None:
            index += 1
            continue
        end_index = index
        while end_index < ref_len and starts[end_index] is None:
            end_index += 1
        previous_end = ends[index - 1] if index > 0 else None
        prev_end = float(previous_end) if previous_end is not None else 0.0
        next_mark = starts[end_index] if end_index < ref_len else None
        next_start = float(next_mark) if next_mark is not None else max(prev_end, tail_end)
        if next_start < prev_end:
            next_start = prev_end
        run = end_index - index
        for k in range(run):
            starts[index + k] = prev_end + (next_start - prev_end) * k / run
            ends[index + k] = prev_end + (next_start - prev_end) * (k + 1) / run
        index = end_index
    segments: list[dict[str, Any]] = []
    for begin, end_idx, clause in ranges:
        first_start = starts[begin]
        last_end = ends[end_idx - 1]
        if first_start is None or last_end is None:
            continue
        start_sec = round(float(first_start), 2)
        end_sec = round(float(last_end), 2)
        if end_sec < start_sec:
            end_sec = start_sec
        segments.append(
            {"start_sec": start_sec, "end_sec": end_sec, "original": clause, "zh": clause}
        )
    return segments


def _split_span_points(
    start: float, end: float, *, limit: float, marks: Sequence[float], min_piece: float
) -> list[float]:
    """把一段按口播句子边界拆成每段 ≤ limit；没有合适边界时按均分目标点兜底。"""
    points = [start]
    cur = start
    while end - cur > limit + 1e-6:
        remaining = end - cur
        count = max(2, math.ceil(remaining / limit))
        target = cur + remaining / count
        lo = cur + min(min_piece, remaining / 2)
        hi = min(cur + limit, end - min_piece)
        feasible = [m for m in marks if lo <= m <= hi]
        cut = min(feasible, key=lambda m: (abs(m - target), m)) if feasible else target
        cut = round(cut, 2)
        if cut <= cur + 0.01 or cut > cur + limit + 1e-6:
            cut = round(target, 2)
        if cut <= cur + 0.01 or cut >= end - 0.01:
            cut = round((cur + end) / 2, 2)
        points.append(cut)
        cur = cut
    points.append(end)
    return points


def split_long_shots(
    spans: Sequence[ShotSpan],
    *,
    max_seconds: float = SPLIT_LONG_SHOT_SEC,
    min_seconds: float = MIN_SHOT_SEC,
    sentence_marks: Sequence[float] = (),
) -> list[ShotSpan]:
    """超过 max_seconds 的镜头按口播句子边界拆成多段（无边界时均分兜底），重排 1..N 编号。"""
    limit = max(0.5, float(max_seconds))
    min_piece = max(0.05, min(float(min_seconds), limit / 2))
    marks = sorted({round(float(m), 2) for m in sentence_marks if math.isfinite(float(m))})
    final: list[tuple[float, float]] = []
    for span in spans:
        if span.end_sec - span.start_sec <= limit + 1e-6:
            final.append((span.start_sec, span.end_sec))
            continue
        points = _split_span_points(
            span.start_sec, span.end_sec, limit=limit, marks=marks, min_piece=min_piece
        )
        final.extend((a, b) for a, b in zip(points, points[1:], strict=False) if b - a > 0.02)
    if final and spans:
        final[0] = (spans[0].start_sec, final[0][1])
        final[-1] = (final[-1][0], spans[-1].end_sec)
    return [
        ShotSpan(index=i + 1, start_sec=round(a, 2), end_sec=round(b, 2))
        for i, (a, b) in enumerate(final)
    ]


def build_shots(
    boundaries: Sequence[float],
    duration_sec: float,
    *,
    min_seconds: float = MIN_SHOT_SEC,
    max_seconds: float = SPLIT_LONG_SHOT_SEC,
    anchors: Sequence[float] = (),
    sentence_marks: Sequence[float] = (),
    split_long: bool = True,
) -> list[ShotSpan]:
    """把切点变成连续、覆盖全片的镜头列表。

    - 切点过滤（与 tang 同款双向间距）：切点距上一个保留切点、距下一个锚点（或区间终点）
      都 ≥ min_seconds 才保留；anchors 是强制切点；
    - 候选段超过 MAX_RAW_SHOTS 直接报错（防止极端参数把任务拖垮）；仍按 MAX_SHOTS 合并最短段；
    - 每个超过 max_seconds 的段按口播句子边界拆成多段 ≤ max_seconds（无句子边界时均分兜底）；
      split_long=False 时先不拆，供流水线在拿到口播句子时间后再调用 split_long_shots。
    """
    anchor_set = {
        0.0,
        round(float(duration_sec), 3),
        *[round(float(a), 3) for a in anchors if 0.01 < float(a) < duration_sec - 0.01],
    }
    anchor_list = sorted(anchor_set)
    cuts = sorted(
        {round(float(b), 3) for b in boundaries if 0.01 < float(b) < duration_sec - 0.01}
    )
    gap = max(0.0, float(min_seconds))
    points: list[float] = [0.0]
    for start, end in zip(anchor_list, anchor_list[1:], strict=False):
        for t in cuts:
            if start < t < end and t - points[-1] >= gap and end - t >= gap:
                points.append(t)
        points.append(end)
    if len(points) - 1 > MAX_RAW_SHOTS:
        raise PipelineError(
            f"检测到的镜头超过 {MAX_RAW_SHOTS} 段，请调高场景阈值或放大最短镜头"
        )
    merged = [(a, b) for a, b in zip(points, points[1:], strict=False) if b - a > 0.02]
    while len(merged) > MAX_SHOTS:
        candidates = [
            i for i in range(len(merged) - 1) if round(merged[i + 1][0], 3) not in anchor_set
        ]
        pool = candidates or list(range(len(merged) - 1))
        best = min(pool, key=lambda i: merged[i + 1][1] - merged[i][0])
        merged[best : best + 2] = [(merged[best][0], merged[best + 1][1])]
    merged[0] = (0.0, merged[0][1])
    merged[-1] = (merged[-1][0], duration_sec)
    spans = [
        ShotSpan(index=i + 1, start_sec=round(a, 2), end_sec=round(b, 2))
        for i, (a, b) in enumerate(merged)
    ]
    if not split_long:
        return spans
    return split_long_shots(
        spans, max_seconds=max_seconds, min_seconds=min_seconds, sentence_marks=sentence_marks
    )


def strip_positions_for_shot(spec: Mapping[str, Any], duration_sec: float) -> tuple[float, ...]:
    """该镜头送视觉模型的抽帧位置。

    模板显式配置了 frame_positions / frame_position 就照用；没配则按镜头时长自适应：
    3 秒以内 3 帧、3 秒及以上 4 帧（增加视觉输入信息量，同时控制 token 增幅）。
    """
    raw = spec.get("params") if isinstance(spec, Mapping) else None
    if isinstance(raw, Mapping):
        configured = raw.get("frame_positions")
        has_positions = isinstance(configured, (list, tuple)) and len(configured) > 0
        if has_positions or raw.get("frame_position") not in (None, ""):
            return tuple(float(p) for p in resolve_rule_params(spec)["frame_positions"])
    duration = float(duration_sec or 0.0)
    if duration < ADAPTIVE_FRAME_MIN_SEC:
        return SHORT_SHOT_FRAME_POSITIONS
    return LONG_SHOT_FRAME_POSITIONS


def extract_keyframe(video: Path, time_sec: float, target: Path) -> bytes:
    """拆解关键帧：薄封装共享 `infra.media_probe.extract_frame`（720 长边）。"""
    try:
        return extract_frame(video, time_sec, target, max_edge=720)
    except MediaProbeError as exc:
        raise PipelineError(str(exc)[:300]) from exc


def extract_shot_strip(
    video: Path,
    start_sec: float,
    end_sec: float,
    target: Path,
    *,
    positions: Sequence[float] = STRIP_FRAME_POSITIONS,
) -> bytes:
    """镜头按 positions 抽帧横向拼图（默认三帧；每帧 STRIP_FRAME_WIDTH 宽）。"""
    pos_list = tuple(positions) or STRIP_FRAME_POSITIONS
    span = max(0.0, end_sec - start_sec)
    times = [max(0.0, min(end_sec - 0.05, start_sec + span * pos)) for pos in pos_list]
    command = [imageio_ffmpeg.get_ffmpeg_exe(), "-hide_banner", "-loglevel", "error", "-y"]
    for t in times:
        command.extend(["-ss", f"{t:.3f}", "-i", str(video)])
    filters = ";".join(f"[{i}:v]scale={STRIP_FRAME_WIDTH}:-2[s{i}]" for i in range(len(times)))
    labels = "".join(f"[s{i}]" for i in range(len(times)))
    label = "三帧" if len(times) == 3 else f"{len(times)}帧"
    command.extend(
        [
            "-filter_complex",
            filters + f";{labels}hstack=inputs={len(times)}[out]",
            "-map",
            "[out]",
            "-frames:v",
            "1",
            "-q:v",
            "4",
            str(target),
        ]
    )
    try:
        result = subprocess.run(command, capture_output=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise PipelineError(f"{label}拼图失败：{exc}") from exc
    if result.returncode != 0 or not target.is_file() or target.stat().st_size == 0:
        stderr = result.stderr.decode("utf-8", errors="replace") if result.stderr else ""
        tail = stderr.strip().splitlines()[-1:] or ["未知错误"]
        raise PipelineError(f"{label}拼图失败：{tail[0][:200]}")
    return target.read_bytes()


# --------------------------------------------------------------------------- #
# LLM 小工具
# --------------------------------------------------------------------------- #
#: 中文口播统一转简体（Whisper 对中文常输出繁体）；opencc 属于可选依赖，缺失时退回原文
_OPENCC: Any = None


def _to_simplified(text: str) -> str:
    global _OPENCC
    if _OPENCC is None:
        try:
            from opencc import OpenCC

            _OPENCC = OpenCC("t2s")
        except Exception:  # noqa: BLE001 - 可选依赖缺失不阻断拆解
            _OPENCC = False
    if not _OPENCC:
        return text
    try:
        return str(_OPENCC.convert(text))
    except Exception:  # noqa: BLE001
        return text


_NON_SPEECH_MARKERS = frozenset({"music", "音乐", "纯音乐", "背景音乐", "instrumental", "♪", "♫"})


def _is_non_speech(text: str) -> bool:
    """过滤 Whisper 对纯音乐/无口播音频常吐出的占位标记（如 Music、♪）。"""
    cleaned = text.strip().strip("[]()（）【】♪♫ ").lower()
    return not cleaned or cleaned in _NON_SPEECH_MARKERS


#: 推理模型会在 JSON 前吐 <think>…</think> 推理段；它不属于输出，解析前先剥掉。
#: 推理段里常有花括号，不剥会让下面的「取最外层花括号」兜底截到推理文本上。
_THINK_BLOCK_RE = re.compile(r"<think>.*?</think>", re.S)


def parse_json_object(text: str) -> dict[str, Any]:
    raw = strip_json_fence(_THINK_BLOCK_RE.sub("", text or ""))
    try:
        parsed = json.loads(raw)
    except ValueError:
        start, end = raw.find("{"), raw.rfind("}")
        if start < 0 or end <= start:
            raise ValueError("模型返回不是合法 JSON") from None
        try:
            parsed = json.loads(raw[start : end + 1])
        except ValueError as exc:
            raise ValueError(f"模型返回不是合法 JSON：{exc}") from None
    if not isinstance(parsed, dict):
        raise ValueError("模型返回不是 JSON 对象")
    return parsed


_KANA_RE = re.compile(r"[\u3040-\u30ff]")
_CJK_RE = re.compile(r"[\u4e00-\u9fff]")


def _guess_transcript_language(text: str) -> str:
    """ASR 不返回语种时按文本兜底判断，避免中文口播被当成外文送去翻译。"""
    if _KANA_RE.search(text):
        return "ja"
    cjk = len(_CJK_RE.findall(text))
    latin = len(re.findall(r"[A-Za-z]", text))
    if cjk >= 2 and cjk >= latin:
        return "zh"
    if latin >= 2 and cjk == 0:
        return "en"
    return ""


def _asr_info(transcript: Any = None, *, status: str, error: str = "") -> dict[str, Any]:
    """整理「实际用了哪个 ASR」的信息（写入检查点与报告结果，供详情页展示）。"""
    provider = str(getattr(transcript, "provider", "") or "")
    if not provider:
        legacy_model = str(getattr(transcript, "model", "") or "")
        if legacy_model:
            provider = "local" if legacy_model == ASR_MODEL_NAME else legacy_model
    return {
        "status": status,
        "provider": provider,
        "model": str(getattr(transcript, "upstream_model", "") or ""),
        "model_version": str(getattr(transcript, "model_version", "") or ""),
        "degraded": bool(getattr(transcript, "degraded", False)),
        "error": redact_text(error, 300) if error else "",
    }


def _messages_have_image(messages: Sequence[LlmMessage]) -> bool:
    for message in messages:
        content = message.content
        if isinstance(content, (list, tuple)) and any(
            isinstance(part, LlmImagePart) for part in content
        ):
            return True
    return False


async def _call_json(
    model: str,
    messages: list[LlmMessage],
    *,
    max_tokens: int,
    deadline: float,
    temperature: float = 0.2,
    fallback_models: Sequence[str] = (),
    stage: str = "",
    shot_index: int | None = None,
    usage_sink: list[dict[str, Any]] | None = None,
    used_fallback: bool = False,
    requested_model: str = "",
) -> tuple[dict[str, Any], int]:
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise PipelineError("拆解超过总时长预算")
    params: dict[str, Any] = {"temperature": temperature, "max_tokens": max_tokens}
    if _messages_have_image(messages):
        # 视觉分析是带图的结构化提取：推理模型（如 MiniMax-M3.1-Flash）默认最高思考档
        # 会把 max_tokens 全花在思考上（finish_reason=length 且正文为空），压低思考强度。
        # 模型映射里关闭了思考时，客户端会改发 enable_thinking=false 并去掉本参数。
        params["reasoning_effort"] = "low"
    request = LlmRequest(
        model=model,
        messages=tuple(messages),
        params=params,
    )
    complete_kwargs: dict[str, Any] = {
        "timeout_sec": min(120.0, remaining),
        "deadline": deadline,
    }
    if fallback_models:
        complete_kwargs["fallback_models"] = fallback_models
    try:
        response = await llm_complete(request, **complete_kwargs)
    except Exception:
        if usage_sink is not None:
            usage_sink.append(
                {
                    "stage": stage,
                    "shot_index": shot_index,
                    "requested_model": requested_model or model,
                    "model": model,
                    "prompt_tokens": 0,
                    "completion_tokens": 0,
                    "total_tokens": 0,
                    "cost": None,
                    "ok": False,
                    "fallback": used_fallback,
                }
            )
        raise
    usage = response.usage
    prompt_tokens = int(getattr(usage, "prompt_tokens", 0) or 0)
    completion_tokens = int(getattr(usage, "completion_tokens", 0) or 0)
    tokens = int(getattr(usage, "total_tokens", 0) or 0)
    actual_model = str(getattr(response, "platform_model", "") or response.model or model)
    try:
        cost_raw = model_call_cost(
            actual_model, prompt_tokens, completion_tokens, get_resolver().values()
        )
    except Exception:  # noqa: BLE001 - 费用查询失败不影响拆解
        cost_raw = None
    record: dict[str, Any] = {
        "stage": stage,
        "shot_index": shot_index,
        "requested_model": requested_model or model,
        "model": actual_model,
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "total_tokens": tokens,
        "cost": round(cost_raw, 6) if cost_raw is not None else None,
        "ok": False,
        "fallback": used_fallback,
    }
    raw = (response.text or "").strip()
    if response.finish_reason == "length":
        # 超出 max_tokens 被截断：即使碰巧还能解析也不可用（内容不完整），交给重试。
        if usage_sink is not None:
            usage_sink.append(record)
        logger.warning(
            "拆解 LLM 输出被截断 model=%s finish=%s len=%s",
            actual_model,
            response.finish_reason,
            len(raw),
        )
        raise ValueError("模型输出超出最大 token 被截断（finish_reason=length）")
    try:
        parsed = parse_json_object(response.text)
    except ValueError as exc:
        if usage_sink is not None:
            usage_sink.append(record)
        logger.warning(
            "拆解 LLM 返回无法解析 model=%s finish=%s len=%s head=%r",
            actual_model,
            response.finish_reason,
            len(raw),
            raw[:120],
        )
        raise ValueError(str(exc)) from exc
    record["ok"] = True
    if usage_sink is not None:
        usage_sink.append(record)
    return parsed, tokens


async def _call_json_retry(
    model: str,
    messages: list[LlmMessage],
    *,
    max_tokens: int,
    deadline: float,
    retry_hint: str | None = None,
    temperature: float = 0.2,
    fallback_models: Sequence[str] = (),
    backup_model: str = "",
    stage: str = "",
    shot_index: int | None = None,
    usage_sink: list[dict[str, Any]] | None = None,
) -> tuple[dict[str, Any], int]:
    """返回不是合法 JSON 或输出超出 max_tokens 被截断时自动重试。

    首次调用 + 最多 ``MAX_JSON_RETRIES`` 次重试（每次重试附一条提醒，提高模型改正的概率）；
    网络/上游错误（非 ValueError）不重试；配置了 ``backup_model`` 且主模型这一轮
    仍失败时，再用备用模型试一轮（显式配置才启用，不改变「固定模型不静默换模型」）。
    每次调用（含失败重试）都会写入 ``usage_sink``，供报告用量明细与费用核算。
    """
    candidates: list[tuple[str, bool]] = [(model, False)]
    if backup_model and backup_model != model:
        candidates.append((backup_model, True))
    tokens = 0
    last_error: BaseException | None = None
    for current_model, used_fallback in candidates:
        current_max_tokens = max_tokens
        phase_error: ValueError | None = None
        for attempt in range(1, MAX_JSON_RETRIES + 2):
            current = list(messages)
            if phase_error is not None:
                truncated = "finish_reason=length" in str(phase_error)
                if truncated:
                    hint = "上次输出超出最大 token 被截断。" + (
                        retry_hint or "请精简各字段文字，只输出一个完整闭合的 JSON 对象。"
                    )
                else:
                    hint = "上次返回不是合法 JSON。" + (
                        retry_hint or "请只输出一个 JSON 对象，不要代码围栏或解释。"
                    )
                current = [*current, LlmMessage(role="user", content=hint)]
                logger.info(
                    "拆解 LLM JSON 调用失败（第 %d 次失败，共 %d 次机会），重试：%s",
                    attempt - 1,
                    MAX_JSON_RETRIES + 1,
                    phase_error,
                )
            try:
                parsed, used = await _call_json(
                    current_model,
                    current,
                    max_tokens=current_max_tokens,
                    deadline=deadline,
                    temperature=temperature,
                    fallback_models=fallback_models,
                    stage=stage,
                    shot_index=shot_index,
                    usage_sink=usage_sink,
                    used_fallback=used_fallback,
                    requested_model=model,
                )
                return parsed, tokens + used
            except ValueError as exc:
                last_error = exc
                phase_error = exc
                if (
                    "finish_reason=length" in str(exc)
                    and current_max_tokens < JSON_MAX_TOKENS_CEILING
                ):
                    current_max_tokens = min(current_max_tokens * 2, JSON_MAX_TOKENS_CEILING)
            except Exception as exc:  # noqa: BLE001 - 供应商错误交给备用模型或原样抛出
                last_error = exc
                break
        if not used_fallback and len(candidates) > 1:
            logger.warning(
                "拆解 LLM 主模型失败，改用备用模型 %s：%s",
                candidates[1][0],
                last_error,
            )
            continue
    assert last_error is not None
    raise last_error


# --------------------------------------------------------------------------- #
# 提示词
# --------------------------------------------------------------------------- #
def _shot_fields_text(spec: Mapping[str, Any]) -> str:
    rows = []
    for field in spec.get("shot_fields") or []:
        rows.append(f"- {field.get('key')}（{field.get('label')}）：{field.get('instruction', '')}")
    return "\n".join(rows) or "- visual（画面）：描述画面内容"


def _visual_messages(
    *,
    shot: ShotSpan,
    image: bytes,
    transcript: str,
    spec: Mapping[str, Any],
    function_tags: Sequence[Mapping[str, Any]],
    system_prompt: str = "",
    user_prompt_template: str = "",
    image_media_type: str = "image/jpeg",
    frame_mode: str = "single",
    frame_count: int = 0,
    screen_text: str = "",
    transcript_status: str = "unknown",
    transcript_language: str = "",
    ownership: str = "unknown",
) -> list[LlmMessage]:
    tag_rows = "、".join(f"{t['id']}={t['name']}" for t in function_tags)
    defaults = defaults_for("visual")
    template = user_prompt_template or defaults.user_prompt_template
    system = system_prompt or defaults.system_prompt
    user_text = render_user_prompt(
        "visual",
        template,
        {
            "shot_index": str(shot.index),
            "start_sec": f"{shot.start_sec:.2f}",
            "end_sec": f"{shot.end_sec:.2f}",
            "analysis_guidance": spec_analysis_guidance(spec),
            "transcript": transcript or "（无）",
            "transcript_status": transcript_status or "unknown",
            "transcript_language": transcript_language or "（未知）",
            "ownership": ownership or "unknown",
            "shot_fields": _shot_fields_text(spec),
            "function_tags": tag_rows or "（无）",
            "output_shape": VISUAL_OUTPUT_SHAPE,
        },
    )
    if frame_mode == "strip":
        count = frame_count or len(resolve_rule_params(spec)["frame_positions"])
        frame_note = f"输入图像：该镜头按时间抽取的 {count} 帧横向拼图（从左到右）。"
    else:
        frame_note = "输入图像：该镜头的一张关键帧。"
    user_text = f"{user_text}\n\n{frame_note}"
    if screen_text.strip():
        user_text = (
            f"{user_text}\n\n画面 OCR 文字（机器识别，可能有个别错字，仅供画面文字参考）："
            f"{screen_text.strip()}"
        )
    return [
        LlmMessage(role="system", content=system),
        LlmMessage(
            role="user",
            content=(
                LlmTextPart(text=user_text),
                LlmImagePart(data=image, media_type=image_media_type),
            ),
        ),
    ]


def _translate_messages(
    lines: Sequence[str], *, system_prompt: str = "", user_prompt_template: str = ""
) -> list[LlmMessage]:
    payload = json.dumps(list(lines), ensure_ascii=False)
    defaults = defaults_for("translate")
    template = user_prompt_template or defaults.user_prompt_template
    return [
        LlmMessage(
            role="system",
            content=system_prompt or defaults.system_prompt,
        ),
        LlmMessage(
            role="user",
            content=render_user_prompt("translate", template, {"lines_json": payload}),
        ),
    ]


def _macro_messages(
    *,
    duration_sec: float,
    shots: Sequence[dict[str, Any]],
    spec: Mapping[str, Any],
    structure_tags: Sequence[dict[str, Any]],
    video_groups: Sequence[dict[str, Any]],
    system_prompt: str = "",
    user_prompt_template: str = "",
    transcript_status: str = "unknown",
    transcript_language: str = "",
    ownership: str = "unknown",
    audio_note: str = "",
) -> list[LlmMessage]:
    structure_rows = "、".join(
        f"{t['id']}={t['name']}（{t.get('stage') or '未标阶段'}）" for t in structure_tags
    )
    group_rows = []
    for group in video_groups:
        tags = "、".join(f"{t['id']}={t['name']}" for t in group.get("tags", []))
        mode = "单选" if group.get("selection_mode") == "single" else "多选"
        group_rows.append(f"- {group['id']}（{group['name']}，{mode}）：{tags}")
    field_rows = []
    for field in spec.get("video_fields") or []:
        kind = "字符串数组" if field.get("type") == "list" else "字符串"
        field_rows.append(
            f"- {field.get('key')}（{field.get('label')}，{kind}）：{field.get('instruction', '')}"
        )
    shots_text = json.dumps(list(shots), ensure_ascii=False)
    defaults = defaults_for("macro")
    template = user_prompt_template or defaults.user_prompt_template
    system = system_prompt or defaults.system_prompt
    user_text = render_user_prompt(
        "macro",
        template,
        {
            "duration_sec": f"{duration_sec:.2f}",
            "shot_count": str(len(shots)),
            "transcript_status": transcript_status or "unknown",
            "transcript_language": transcript_language or "（未知）",
            "ownership": ownership or "unknown",
            "analysis_guidance": spec_analysis_guidance(spec),
            "structure_instruction": str(spec.get("structure_instruction", "") or ""),
            "shots_json": shots_text,
            "structure_tags": structure_rows or "（无）",
            "video_fields": "\n".join(field_rows) or "（无）",
            "video_groups": "\n".join(group_rows) or "（无）",
            "output_shape": MACRO_OUTPUT_SHAPE,
        },
    )
    if audio_note.strip():
        user_text = (
            f"{user_text}\n\n音频信号（ffmpeg 客观统计，不代表内容结论）：{audio_note.strip()}"
        )
    return [
        LlmMessage(role="system", content=system),
        LlmMessage(role="user", content=user_text),
    ]


# --------------------------------------------------------------------------- #
# 结果归一
# --------------------------------------------------------------------------- #
def _as_text(value: Any) -> str:
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, list):
        return "、".join(str(v).strip() for v in value if str(v).strip())
    return ""


def _as_list(value: Any) -> list[str]:
    if isinstance(value, list):
        return [str(v).strip() for v in value if str(v).strip()]
    if isinstance(value, str) and value.strip():
        return [value.strip()]
    return []


def _normalize_structure(
    raw_segments: Any,
    duration_sec: float,
    structure_tags: Sequence[dict[str, Any]],
) -> list[dict[str, Any]]:
    by_id = {t["id"]: t for t in structure_tags}
    cleaned: list[tuple[float, float, str | None]] = []
    if isinstance(raw_segments, list):
        for item in raw_segments:
            if not isinstance(item, dict):
                continue
            start_raw = item.get("startSec")
            end_raw = item.get("endSec")
            if start_raw is None or end_raw is None:
                continue
            try:
                start = float(start_raw)
                end = float(end_raw)
            except (TypeError, ValueError):
                continue
            start = max(0.0, min(duration_sec, start))
            end = max(0.0, min(duration_sec, end))
            if end - start < 0.05:
                continue
            tag_id = item.get("tagId")
            tag = by_id.get(tag_id) if isinstance(tag_id, str) else None
            cleaned.append((start, end, tag["id"] if tag else None))
    cleaned.sort(key=lambda x: x[0])
    # 连续覆盖 0..duration：裁掉重叠、补齐空隙
    tiled: list[tuple[float, float, str | None]] = []
    cursor = 0.0
    for start, end, tag_id in cleaned:
        start = max(cursor, start)
        if end <= start + 0.04:
            continue
        tiled.append((start, end, tag_id))
        cursor = end
    if not tiled:
        tiled = [(0.0, duration_sec, None)]
    elif tiled[0][0] > 0.05:
        tiled.insert(0, (0.0, tiled[0][0], None))
    elif tiled[0][0] > 0:
        tiled[0] = (0.0, tiled[0][1], tiled[0][2])
    if tiled[-1][1] < duration_sec - 0.05:
        tiled.append((tiled[-1][1], duration_sec, None))
    elif tiled[-1][1] < duration_sec:
        last = tiled[-1]
        tiled[-1] = (last[0], duration_sec, last[2])
    segments = []
    for idx, (start, end, tag_id) in enumerate(tiled):
        tag = by_id.get(tag_id) if tag_id else None
        segments.append(
            {
                "index": idx,
                "start_sec": round(start, 2),
                "end_sec": round(end, 2),
                "tag_id": tag["id"] if tag else None,
                "label": tag["name"] if tag else "",
                "stage": tag.get("stage") if tag else None,
            }
        )
    return segments


def _assign_segments(shots: list[dict[str, Any]], segments: list[dict[str, Any]]) -> None:
    for shot in shots:
        mid = (shot["start_sec"] + shot["end_sec"]) / 2
        chosen = segments[0]["index"]
        for seg in segments:
            if seg["start_sec"] - 0.01 <= mid <= seg["end_sec"] + 0.01:
                chosen = seg["index"]
                break
        shot["segment_index"] = chosen


def sync_warnings(result: dict[str, Any]) -> list[str]:
    warnings: list[str] = [w for w in result.get("warnings") or [] if w]
    fixed = [
        w
        for w in warnings
        if not w.startswith("结构段落缺少") and not w.startswith("未配置音频/视频模型")
    ]
    if any(not seg.get("tag_id") for seg in result.get("structure_segments") or []):
        fixed.append("结构段落缺少合适标签，请在「改标签」中补充")
    if any(
        f.get("source") == "audio" and f.get("value") is None
        for f in result.get("video_fields") or []
    ):
        fixed.append("未配置音频/视频模型，音频字段未识别")
    result["warnings"] = fixed
    return fixed


# --------------------------------------------------------------------------- #
# 主流程
# --------------------------------------------------------------------------- #
CheckpointFn = Callable[[dict[str, Any]], Awaitable[None]]
StoreKeyframeFn = Callable[[int, bytes], Awaitable[str]]


_ELEMENT_KEYS: tuple[str, ...] = ("主体", "场景", "动作", "人物细分")


def _elements_from_parsed(parsed: Mapping[str, Any]) -> dict[str, str]:
    """视觉输出里的结构化元素类别（最多 20 字）；旧提示词没给时返回空对象。"""

    raw = parsed.get("elements")
    if not isinstance(raw, dict):
        return {}
    out: dict[str, str] = {}
    for key in _ELEMENT_KEYS:
        value = raw.get(key)
        if isinstance(value, str):
            text = value.strip()[:20]
            if text:
                out[key] = text
    return out


def _shot_from_parsed(
    span: ShotSpan,
    parsed: Mapping[str, Any],
    *,
    template_spec: Mapping[str, Any],
    allowed_tags: Mapping[str, Mapping[str, Any]],
    tag_problems: list[str],
    coverage_id: str,
) -> dict[str, Any]:
    fields_value = parsed.get("fields")
    fields_raw = fields_value if isinstance(fields_value, dict) else {}
    fields = {}
    for field in template_spec.get("shot_fields") or []:
        fields[str(field.get("key"))] = _as_text(fields_raw.get(field.get("key")))
    picked_ids = list(dict.fromkeys(_as_list(parsed.get("functionTags"))))
    for tid in picked_ids:
        if tid not in allowed_tags:
            tag_problems.append(f"功能标签「{tid}」不在词表里，未采用")
    valid_ids = [tid for tid in picked_ids if tid in allowed_tags]
    if len(valid_ids) > MAX_VISUAL_FUNCTION_TAGS:
        tag_problems.append(
            f"功能标签超过 {MAX_VISUAL_FUNCTION_TAGS} 个，只保留前 {MAX_VISUAL_FUNCTION_TAGS} 个"
        )
        valid_ids = valid_ids[:MAX_VISUAL_FUNCTION_TAGS]
    picked = [{"tag_id": tid, "name": allowed_tags[tid]["name"]} for tid in valid_ids]
    return {
        "index": span.index,
        "shot_id": new_shot_id(),
        "start_sec": span.start_sec,
        "end_sec": span.end_sec,
        "segment_index": 0,
        "transcript_original": "",
        "transcript_zh": "",
        "on_screen_text": _as_list(parsed.get("onScreenText"))[:12],
        "proven_selling_points": _as_text(parsed.get("provenSellingPoints")),
        "function_tags": picked,
        "fields": fields,
        "elements": _elements_from_parsed(parsed),
        "evidence_refs": [],
        "keyframe_seed": f"{coverage_id}-s{span.index}",
    }


def _placeholder_shot(
    span: ShotSpan, *, template_spec: Mapping[str, Any], coverage_id: str
) -> dict[str, Any]:
    return {
        "index": span.index,
        "shot_id": new_shot_id(),
        "start_sec": span.start_sec,
        "end_sec": span.end_sec,
        "segment_index": 0,
        "transcript_original": "",
        "transcript_zh": "",
        "on_screen_text": [],
        "proven_selling_points": "",
        "function_tags": [],
        "fields": {str(field.get("key")): "" for field in template_spec.get("shot_fields") or []},
        "elements": {},
        "evidence_refs": [],
        "keyframe_seed": f"{coverage_id}-s{span.index}",
        "vision_failed": True,
    }


async def _local_word_timing(
    video_path: Path, language: str
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """本地 faster-whisper 补时间证据（后台任务）：返回 (词级时间, 句级分段)。

    主 ASR 没返回词级时间时使用；不改写主转写文本。词用于证据包与镜头台词归属，
    句级分段用于超长镜头按口播句子边界拆分。失败返回 ([], [])（调用方按句级兜底）。
    """
    try:
        local_transcriber = get_local_transcriber()
        with tempfile.TemporaryDirectory(prefix="teardown-timing-") as folder:
            wav = Path(folder) / "audio.wav"
            await asyncio.to_thread(extract_audio, video_path, wav, timeout=120.0)
            local_transcript = await asyncio.wait_for(
                asyncio.to_thread(local_transcriber.transcribe, wav, language),
                timeout=240.0,
            )
        words = [
            {
                "start_sec": round(float(w.start), 2),
                "end_sec": round(float(w.end), 2),
                "text": _to_simplified(str(getattr(w, "text", "") or "").strip()),
            }
            for w in getattr(local_transcript, "words", ())
            if str(getattr(w, "text", "") or "").strip()
        ]
        segments = [
            {
                "start_sec": round(float(s.start), 2),
                "end_sec": round(float(s.end), 2),
                "text": _to_simplified(str(getattr(s, "text", "") or "").strip()),
            }
            for s in getattr(local_transcript, "segments", ())
            if str(getattr(s, "text", "") or "").strip()
            and not _is_non_speech(str(getattr(s, "text", "") or ""))
        ]
        return words, segments
    except Exception as exc:  # noqa: BLE001 - 词级时间补齐失败不阻断拆解
        logger.warning("本地 whisper 词级时间补齐失败: %s", redact_text(exc, 200))
        return [], []


async def _recognize_shot_ocr(
    strip_jpeg: bytes, positions: Sequence[float], span: ShotSpan
) -> list[dict[str, Any]]:
    """多帧拼图 → 画面文字 OCR；未装引擎或识别失败返回空列表，不阻断拆解。"""
    if not strip_jpeg or not ocr_available():
        return []
    try:
        return await asyncio.to_thread(
            recognize_strip,
            strip_jpeg,
            frame_count=len(positions),
            frame_width=STRIP_FRAME_WIDTH,
            positions=tuple(positions),
            start_sec=span.start_sec,
            end_sec=span.end_sec,
        )
    except Exception as exc:  # noqa: BLE001 - OCR 失败不影响拆解
        logger.warning("镜头画面文字 OCR 失败 shot=%s: %s", span.index, exc)
        return []


async def analyze_visual_shot(
    video_path: Path,
    span: ShotSpan,
    root: Path,
    *,
    template_spec: Mapping[str, Any],
    function_tags: Sequence[Mapping[str, Any]],
    allowed_tags: Mapping[str, Mapping[str, Any]],
    tag_problems: list[str],
    transcript: str,
    transcript_status: str,
    transcript_language: str,
    ownership: str,
    visual_cfg: Any,
    deadline: float,
    usage_sink: list[dict[str, Any]],
    coverage_id: str,
) -> tuple[
    dict[str, Any], bool, bytes, int, bytes, tuple[float, ...], list[dict[str, Any]]
]:
    """分析一个镜头：多帧拼图（失败回退单帧）→ 视觉模型 → 字段与功能标签。

    返回 (shot, ok, keyframe_jpeg, tokens, strip_jpeg, positions, ocr_items)；模型失败时
    返回占位 shot 与 ok=False，不抛错（整份报告的失败比例阈值由调用方判定）。首次拆解与
    失败镜头补跑共用。拼图字节与 OCR 条目即使模型失败也返回，作为证据包留档。
    """
    frame = root / f"shot-{span.index}.jpg"
    frame_image = await asyncio.to_thread(
        extract_keyframe, video_path, (span.start_sec + span.end_sec) / 2, frame
    )
    positions = strip_positions_for_shot(template_spec, span.end_sec - span.start_sec)
    strip_path = root / f"shot-{span.index}-strip.jpg"

    def _strip() -> bytes:
        return extract_shot_strip(
            video_path, span.start_sec, span.end_sec, strip_path, positions=positions
        )

    try:
        strip = await asyncio.to_thread(_strip)
    except Exception as exc:  # noqa: BLE001 - 拼图失败回退单帧，不阻断拆解
        logger.warning("镜头帧拼图失败，回退单帧 shot=%s: %s", span.index, exc)
        strip = b""
    ocr_items = await _recognize_shot_ocr(strip, positions, span)
    messages = _visual_messages(
        shot=span,
        image=strip or frame_image,
        transcript=transcript,
        transcript_status=transcript_status,
        transcript_language=transcript_language,
        ownership=ownership,
        spec=template_spec,
        function_tags=function_tags,
        system_prompt=visual_cfg.system_prompt,
        user_prompt_template=visual_cfg.user_prompt_template,
        frame_mode="strip" if strip else "single",
        frame_count=len(positions) if strip else 0,
        screen_text=ocr_prompt_text(ocr_items),
    )
    try:
        parsed, tokens = await _call_json_retry(
            visual_cfg.model,
            messages,
            max_tokens=visual_cfg.max_tokens,
            deadline=deadline,
            temperature=visual_cfg.temperature,
            retry_hint="请精简各字段文字，只输出一个 JSON 对象并确保完整闭合。",
            fallback_models=visual_cfg.fallbacks,
            backup_model=visual_cfg.fallback_model,
            stage="visual",
            shot_index=span.index,
            usage_sink=usage_sink,
        )
        shot = _shot_from_parsed(
            span,
            parsed,
            template_spec=template_spec,
            allowed_tags=allowed_tags,
            tag_problems=tag_problems,
            coverage_id=coverage_id,
        )
        evidence_refs, refs_dropped = normalize_evidence_refs(
            parsed.get("evidenceRefs"),
            ocr_texts=[str(item.get("text") or "") for item in ocr_items],
            transcript=transcript,
            frame_count=len(positions),
        )
        shot["evidence_refs"] = evidence_refs
        shot["evidence_refs_dropped"] = refs_dropped
        return shot, True, frame_image, tokens, strip, positions, ocr_items
    except Exception as exc:  # noqa: BLE001 - 单镜头失败降级占位，稍后按阈值判定
        logger.warning("第 %s 个镜头视觉分析失败，写占位继续: %s", span.index, exc)
        return (
            _placeholder_shot(span, template_spec=template_spec, coverage_id=coverage_id),
            False,
            frame_image,
            0,
            strip,
            positions,
            ocr_items,
        )


def _macro_shots_payload(
    shots: Sequence[Mapping[str, Any]],
    *,
    screen_texts: Mapping[int, Sequence[str]] | None = None,
) -> list[dict[str, Any]]:
    """整条综合的逐镜头载荷；ocrText 是画面文字 OCR（机器识别），供综合阶段参考。"""
    out: list[dict[str, Any]] = []
    for s in shots:
        item: dict[str, Any] = {
            "index": s["index"],
            "time": f"{s['start_sec']:.1f}-{s['end_sec']:.1f}s",
            "transcript": s.get("transcript_original", ""),
            "transcriptZh": s.get("transcript_zh", ""),
            "fields": s.get("fields") or {},
            "provenSellingPoints": s.get("proven_selling_points", ""),
            "onScreenText": s.get("on_screen_text") or [],
            "functionTags": [t["name"] for t in s.get("function_tags") or []],
        }
        texts = [
            str(t).strip()
            for t in ((screen_texts or {}).get(int(s["index"]), ()))
            if str(t).strip()
        ]
        if texts:
            item["ocrText"] = " / ".join(texts)
        out.append(item)
    return out


def _apply_macro_parsed(
    parsed: Mapping[str, Any],
    *,
    duration: float,
    shots: list[dict[str, Any]],
    template_spec: Mapping[str, Any],
    tag_groups: Sequence[Mapping[str, Any]],
    tag_problems: list[str],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    """把整条综合的模型输出落成 structure_segments / video_fields / video_tags，并挂回镜头。"""
    groups_by_id = {str(g["id"]): g for g in tag_groups}
    structure_group = next((g for g in tag_groups if g.get("purpose") == "structure"), None)
    structure_tags = [t for t in (structure_group or {}).get("tags", []) if t.get("active", True)]
    video_group_ids = [str(g) for g in (template_spec.get("video_tag_group_ids") or [])]
    segments = _normalize_structure(parsed.get("structureSegments"), duration, structure_tags)
    _assign_segments(shots, segments)

    raw_fields_value = parsed.get("videoFields")
    raw_fields = raw_fields_value if isinstance(raw_fields_value, dict) else {}
    field_evidence = normalize_field_evidence(parsed.get("fieldEvidence"), shot_count=len(shots))
    video_fields: list[dict[str, Any]] = []
    for field in template_spec.get("video_fields") or []:
        key = str(field.get("key"))
        source = field.get("source") or "text"
        kind = field.get("type") or "text"
        if source == "audio":
            val: Any = None
        elif kind == "list":
            val = _as_list(raw_fields.get(key))
        else:
            val = _as_text(raw_fields.get(key))
        video_fields.append(
            {
                "key": key,
                "label": field.get("label", key),
                "type": kind,
                "source": source,
                "badge": field.get("badge", ""),
                "value": val,
                "evidence_shots": field_evidence.get(key, []),
            }
        )

    raw_video_tags_value = parsed.get("videoTags")
    raw_video_tags = raw_video_tags_value if isinstance(raw_video_tags_value, dict) else {}
    for raw_gid in raw_video_tags:
        if raw_gid not in video_group_ids:
            tag_problems.append(f"整条标签组「{raw_gid}」不在模板里，未采用")
    video_tags: list[dict[str, Any]] = []
    for gid in video_group_ids:
        group = groups_by_id.get(gid)
        if group is None:
            continue
        allowed = {t["id"]: t for t in group.get("tags", []) if t.get("active", True)}
        picked_video_tags: list[dict[str, str]] = []
        if group.get("ai_selectable", True):
            unique_ids = list(dict.fromkeys(_as_list(raw_video_tags.get(gid))))
            for tid in unique_ids:
                if tid not in allowed:
                    tag_problems.append(f"整条标签「{tid}」不在组「{group['name']}」词表里，未采用")
            valid_ids = [tid for tid in unique_ids if tid in allowed]
            if group.get("selection_mode") == "single":
                cap = 1
            elif gid == G_FORM:
                cap = MAX_CREATIVE_FORM_TAGS
            else:
                cap = MAX_MULTI_VIDEO_TAGS
            if len(valid_ids) > cap:
                tag_problems.append(f"组「{group['name']}」最多选 {cap} 个，只保留前 {cap} 个")
                valid_ids = valid_ids[:cap]
            picked_video_tags = [{"tag_id": tid, "name": allowed[tid]["name"]} for tid in valid_ids]
        video_tags.append(
            {
                "group_id": group["id"],
                "group_name": group["name"],
                "selection_mode": group.get("selection_mode", "multi"),
                "ai_selectable": bool(group.get("ai_selectable", True)),
                "tags": picked_video_tags,
            }
        )
    return segments, video_fields, video_tags


def _join_transcript_words(words: list[str]) -> str:
    items = [w for w in words if w]
    if not items:
        return ""
    has_latin = any(ch.isascii() and ch.isalpha() for w in items for ch in w)
    return " ".join(items) if has_latin else "".join(items)


def _segment_label(seg: Mapping[str, Any]) -> str:
    return str(
        seg.get("speaker_label") or seg.get("voice") or seg.get("speaker") or ""
    ).strip()


def _transcript_line(seg: Mapping[str, Any]) -> dict[str, Any]:
    line: dict[str, Any] = {
        "start_sec": round(float(seg.get("start_sec") or 0.0), 2),
        "end_sec": round(float(seg.get("end_sec") or 0.0), 2),
        "original": str(seg.get("original") or "").strip(),
        "zh": str(seg.get("zh") or "").strip(),
    }
    for key in ("speaker", "voice", "speaker_label"):
        value = str(seg.get(key) or "").strip()
        if value:
            line[key] = value
    return line


def _store_shot_transcript_lines(
    shot: dict[str, Any], segments: Sequence[Mapping[str, Any]]
) -> None:
    lines = [_transcript_line(seg) for seg in segments if _segment_label(seg)]
    if lines:
        shot["transcript_lines"] = lines
    else:
        shot.pop("transcript_lines", None)


def _attach_transcript_lines(
    shots: list[dict[str, Any]], raw_segments: list[dict[str, Any]]
) -> None:
    """按句中点归属给镜头挂逐句台词行（含说话人/声线标签）；无标签时不写。"""
    for shot in shots:
        start = float(shot.get("start_sec") or 0.0)
        end = float(shot.get("end_sec") or 0.0)
        own = [
            seg
            for seg in raw_segments
            if start <= (float(seg.get("start_sec") or 0.0) + float(seg.get("end_sec") or 0.0)) / 2
            <= end
        ]
        _store_shot_transcript_lines(shot, own)


def _assign_transcripts_to_shots(
    shots: list[dict[str, Any]],
    raw_segments: list[dict[str, Any]],
    raw_words: list[dict[str, Any]],
) -> None:
    """把转写文本挂到镜头：有词级时间戳时原文按词归属；中文台词只在有对应中文时按词填。

    - 中文转写 / 未翻译场景（segment 的 zh 与 original 相同）或所有段都带了中文译文：
      原文与中文台词都可按词级时间分配；译文与原文不同时分段中点归属中文，避免错配。
    - 外文未翻译（zh 缺失）：只按词填 transcript_original，transcript_zh 留空，避免把外文当中文。
    """
    zh_all_same = bool(raw_segments) and all(
        ("zh" in seg) and str(seg.get("zh") or "") == str(seg.get("original") or "")
        for seg in raw_segments
    )
    zh_present_all = bool(raw_segments) and all(
        str(seg.get("zh") or "").strip() for seg in raw_segments
    )
    if raw_words:
        for shot in shots:
            start = float(shot.get("start_sec") or 0.0)
            end = float(shot.get("end_sec") or 0.0)
            own: list[str] = []
            for word in raw_words:
                ws = float(word.get("start_sec") or 0.0)
                we = float(word.get("end_sec", ws))
                mid = (ws + we) / 2
                if start <= mid <= end:
                    own.append(str(word.get("text") or ""))
            text = _join_transcript_words(own)
            shot["transcript_original"] = text
            if zh_all_same:
                shot["transcript_zh"] = text
            elif zh_present_all:
                shot["transcript_zh"] = " ".join(
                    seg.get("zh", "")
                    for seg in raw_segments
                    if (start <= (seg["start_sec"] + seg["end_sec"]) / 2 <= end)
                )
            else:
                shot["transcript_zh"] = ""
        _attach_transcript_lines(shots, raw_segments)
        return
    for shot in shots:
        own_o = [
            s.get("original", "")
            for s in raw_segments
            if (shot["start_sec"] <= (s["start_sec"] + s["end_sec"]) / 2 <= shot["end_sec"])
        ]
        own_z = [
            s.get("zh", "")
            for s in raw_segments
            if (shot["start_sec"] <= (s["start_sec"] + s["end_sec"]) / 2 <= shot["end_sec"])
        ]
        shot["transcript_original"] = " ".join(x for x in own_o if x)
        shot["transcript_zh"] = " ".join(x for x in own_z if x)
    _attach_transcript_lines(shots, raw_segments)


def _assign_transcripts_by_overlap(
    shots: list[dict[str, Any]], segments: Sequence[Mapping[str, Any]]
) -> None:
    """把句级台词挂到镜头：一句话归到与它时间重叠最长的镜头。

    跨切点的句子（如「149」3.94–4.86s 跨过 4.1s 切点）按重叠时长归主所在镜头，避免按句首
    归属时跑到上一镜；重叠相同归较早镜头；零长度 / 无重叠时按句中点所在镜头。中文 zh 同原文。
    """
    if not shots:
        return
    bounds = [
        (float(shot.get("start_sec") or 0.0), float(shot.get("end_sec") or 0.0)) for shot in shots
    ]
    buckets: list[list[Mapping[str, Any]]] = [[] for _ in shots]
    ordered = sorted(
        (
            seg
            for seg in segments
            if isinstance(seg, Mapping) and str(seg.get("original") or "").strip()
        ),
        key=lambda seg: float(seg.get("start_sec") or 0.0),
    )
    for seg in ordered:
        start = float(seg.get("start_sec") or 0.0)
        end = max(start, float(seg.get("end_sec") or start))
        index: int | None = None
        best = 0.0
        for i, (lo, hi) in enumerate(bounds):
            overlap = min(end, hi) - max(start, lo)
            if overlap > best + 1e-9:
                best = overlap
                index = i
        if index is None:
            mid = (start + end) / 2
            for i, (lo, hi) in enumerate(bounds):
                if lo <= mid < hi:
                    index = i
                    break
        if index is None:
            continue
        buckets[index].append(seg)
    for shot, bucket in zip(shots, buckets, strict=False):
        line = " ".join(str(seg.get("original") or "").strip() for seg in bucket)
        shot["transcript_original"] = line
        shot["transcript_zh"] = line
        _store_shot_transcript_lines(shot, bucket)


async def run_pipeline(
    video_path: Path,
    *,
    template_spec: dict[str, Any],
    tag_groups: Sequence[dict[str, Any]],
    progress: ProgressFn | None = None,
    coverage_id: str = "shot",
    llm_settings: Mapping[str, FeatureState] | None = None,
    resume: Mapping[str, Any] | None = None,
    checkpoint: CheckpointFn | None = None,
    store_keyframe: StoreKeyframeFn | None = None,
    ownership: str = "",
) -> PipelineOutcome:
    """对本地视频文件跑完整拆解，返回 result（snake_case 字典）。

    支持从检查点续跑：resume 传入上次保存的检查点（探视频/切镜头/转写/翻译/已完成镜头），
    已完成的阶段与镜头直接复用；checkpoint 在每完成一个镜头后回调保存检查点。
    逐镜头视觉分析按 visual 功能的 concurrency（默认 4）并发调用模型。
    """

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
    need_text_auto = not (saved_model(states, "translate") and saved_model(states, "macro"))
    if need_vision_auto or need_text_auto:
        auto = select_models(require_image=need_vision_auto)
    else:
        auto = ModelSelection(vision="", text="")
    try:
        translate_cfg = runtime_config("translate", states, auto_model=auto.text)
        visual_cfg = runtime_config("visual", states, auto_model=auto.vision)
        macro_cfg = runtime_config("macro", states, auto_model=auto.text)
    except ValueError as exc:
        raise PipelineError(str(exc)) from exc
    text_models = "/".join(dict.fromkeys([translate_cfg.model, macro_cfg.model]))
    models_label = f"视觉：{visual_cfg.model} · 文本：{text_models}"

    saved: Mapping[str, Any] = resume if isinstance(resume, Mapping) else {}

    meta: VideoMeta | None = None
    spans: list[ShotSpan] = []
    asr_done = False
    language = ""
    transcript_error = ""
    asr_info: dict[str, Any] = _asr_info(status="")
    raw_segments: list[dict[str, Any]] = []
    raw_words: list[dict[str, Any]] = []
    f0_frames: list[tuple[float, float]] = []
    #: 主 ASR 无词级时间时，本地 whisper 后台补的词级时间/句级分段（不改写主转写文本）
    timing_task: asyncio.Task[tuple[list[dict[str, Any]], list[dict[str, Any]]]] | None = None
    timing_words: list[dict[str, Any]] = []
    timing_segments: list[dict[str, Any]] = []
    spans_were_resplit = False
    words_source = ""
    translated = False
    try:
        usage = int(saved.get("usage") or 0)
    except (TypeError, ValueError):
        usage = 0
    saved_usage = usage
    usage_calls: list[dict[str, Any]] = []
    shots_by_index: dict[int, dict[str, Any]] = {}
    strips_by_index: dict[int, bytes] = {}
    strip_meta: dict[int, dict[str, Any]] = {}
    ocr_by_index: dict[int, list[dict[str, Any]]] = {}
    #: 本轮已尝试过抽帧的镜头（成功或失败都记）：续跑补抽只处理真正没尝试过的镜头
    strip_attempted: set[int] = set()

    async def flush() -> None:
        if checkpoint is None:
            return
        await checkpoint(
            {
                "version": 1,
                "models": models_label,
                "meta": (
                    {
                        "duration_sec": meta.duration_sec,
                        "width": meta.width,
                        "height": meta.height,
                        "fps": meta.fps,
                        "has_audio": meta.has_audio,
                    }
                    if meta is not None
                    else None
                ),
                "spans": [
                    {"index": s.index, "start_sec": s.start_sec, "end_sec": s.end_sec}
                    for s in spans
                ],
                "asr_done": asr_done,
                "asr": dict(asr_info),
                "language": language,
                "transcript_error": transcript_error,
                "raw_segments": [dict(seg) for seg in raw_segments],
                "words": [dict(w) for w in raw_words],
                "translated": translated,
                "shots": [shots_by_index[i] for i in sorted(shots_by_index)],
                "usage": usage,
            }
        )

    def saved_meta() -> VideoMeta | None:
        raw = saved.get("meta")
        if not isinstance(raw, Mapping):
            return None
        try:
            return VideoMeta(
                duration_sec=float(raw["duration_sec"]),
                width=int(raw["width"]),
                height=int(raw["height"]),
                fps=float(raw["fps"]),
                has_audio=bool(raw["has_audio"]),
            )
        except (KeyError, TypeError, ValueError):
            return None

    def saved_spans() -> list[ShotSpan] | None:
        raw = saved.get("spans")
        if not isinstance(raw, list) or not raw:
            return None
        out: list[ShotSpan] = []
        for item in raw:
            if not isinstance(item, Mapping):
                return None
            try:
                out.append(
                    ShotSpan(
                        index=int(item["index"]),
                        start_sec=float(item["start_sec"]),
                        end_sec=float(item["end_sec"]),
                    )
                )
            except (KeyError, TypeError, ValueError):
                return None
        return out

    def saved_segments() -> list[dict[str, Any]] | None:
        raw = saved.get("raw_segments")
        if not isinstance(raw, list):
            return None
        out: list[dict[str, Any]] = []
        for item in raw:
            if not isinstance(item, Mapping):
                return None
            try:
                seg: dict[str, Any] = {
                    "start_sec": float(item["start_sec"]),
                    "end_sec": float(item["end_sec"]),
                    "original": str(item.get("original") or ""),
                }
            except (KeyError, TypeError, ValueError):
                return None
            if isinstance(item.get("zh"), str):
                seg["zh"] = item["zh"]
            for key in ("speaker", "voice", "speaker_label"):
                value = item.get(key)
                if isinstance(value, str) and value.strip():
                    seg[key] = value.strip()
            out.append(seg)
        return out

    def saved_words() -> list[dict[str, Any]]:
        raw = saved.get("words")
        if not isinstance(raw, list):
            return []
        out: list[dict[str, Any]] = []
        for item in raw:
            if not isinstance(item, Mapping):
                continue
            try:
                out.append(
                    {
                        "start_sec": float(item["start_sec"]),
                        "end_sec": float(item["end_sec"]),
                        "text": str(item.get("text") or ""),
                    }
                )
            except (KeyError, TypeError, ValueError):
                continue
        return out

    def saved_shots() -> dict[int, dict[str, Any]]:
        raw = saved.get("shots")
        out: dict[int, dict[str, Any]] = {}
        if not isinstance(raw, list):
            return out
        for item in raw:
            if not isinstance(item, dict):
                continue
            raw_index = item.get("index")
            if raw_index is None:
                continue
            try:
                idx = int(raw_index)
            except (TypeError, ValueError):
                continue
            if item.get("vision_failed"):
                # 失败占位不算已完成：续跑时重跑该镜头的视觉分析。
                continue
            out[idx] = dict(item)
        return out

    await report("probing", 2, None, None, models_label)
    checkpoint_meta = saved_meta()
    if checkpoint_meta is not None:
        meta = checkpoint_meta
    else:
        meta = await asyncio.to_thread(probe_video, video_path)
    if meta.duration_sec < MIN_DURATION_SEC:
        raise PipelineError("视频时长过短，无法拆解")
    max_duration = max_duration_limit()
    if meta.duration_sec > max_duration:
        raise PipelineError(
            f"视频时长 {meta.duration_sec:.0f} 秒超过当前上限 {max_duration:.0f} 秒"
        )
    duration = meta.duration_sec
    rule = resolve_rule_params(template_spec)

    # 1. 镜头切分（参数来自模板规则；默认值与原行为一致）
    await report("segmenting", 8, None, None, None)
    checkpoint_spans = saved_spans()
    if checkpoint_spans is not None:
        spans = checkpoint_spans
    else:
        scene_threshold = rule["scene_threshold"]
        if scene_threshold == DEFAULT_SCENE_THRESHOLD:
            boundaries = await asyncio.to_thread(detect_boundaries, video_path, duration)
        else:
            boundaries = await asyncio.to_thread(
                detect_boundaries, video_path, duration, threshold=scene_threshold
            )
        spans = build_shots(
            boundaries,
            duration,
            min_seconds=rule["min_seconds"],
            max_seconds=rule["max_seconds"],
            anchors=rule["anchors"],
            split_long=False,  # 等 ASR 拿到口播句子时间后再拆超长镜头
        )
    total = len(spans)
    await report("segmenting", 12, 0, total, None)
    await flush()

    # 2. 语音转写（本地 faster-whisper，自动识别语言）
    await report("transcribing", 15, None, total, None)
    checkpoint_segments = saved_segments()
    if saved.get("asr_done") is True and checkpoint_segments is not None:
        raw_segments = checkpoint_segments
        raw_words = saved_words()
        language = str(saved.get("language") or "")
        transcript_error = str(saved.get("transcript_error") or "")
        saved_asr = saved.get("asr")
        if isinstance(saved_asr, Mapping):
            asr_info = {
                "status": str(saved_asr.get("status") or ""),
                "provider": str(saved_asr.get("provider") or ""),
                "model": str(saved_asr.get("model") or ""),
                "model_version": str(saved_asr.get("model_version") or ""),
                "degraded": bool(saved_asr.get("degraded")),
                "error": str(saved_asr.get("error") or transcript_error),
            }
        asr_done = True
    else:
        raw_segments = []
        raw_words = []
        language = ""
        transcript_error = ""
        asr_info = _asr_info(status="skipped")
        if meta.has_audio and rule["asr"]:
            try:
                audio_dir = tempfile.TemporaryDirectory(prefix="teardown-asr-")
                try:
                    audio_path = Path(audio_dir.name) / "audio.wav"
                    await asyncio.to_thread(extract_audio, video_path, audio_path, timeout=120.0)
                    transcriber = get_transcriber()
                    transcript = await asyncio.wait_for(
                        asyncio.to_thread(transcriber.transcribe, audio_path, rule["language"]),
                        timeout=600.0,
                    )
                finally:
                    try:
                        audio_dir.cleanup()
                    except Exception as cleanup_exc:  # noqa: BLE001 - 清理失败只记账
                        record_audio_cleanup(False, redact_text(cleanup_exc, 200))
                    else:
                        record_audio_cleanup(True)
                asr_info = _asr_info(transcript, status="ok")
                detected = str(getattr(transcript, "language", "") or "").strip().lower()
                raw_words = [
                    {
                        "start_sec": round(float(w.start), 2),
                        "end_sec": round(float(w.end), 2),
                        "text": str(getattr(w, "text", "") or "").strip(),
                    }
                    for w in getattr(transcript, "words", ())
                    if str(getattr(w, "text", "") or "").strip()
                ]
                if raw_words:
                    words_source = "provider"
                raw_segments = [
                    {
                        "start_sec": round(float(s.start), 2),
                        "end_sec": round(float(s.end), 2),
                        "original": str(s.text).strip(),
                        "speaker": str(getattr(s, "speaker", "") or "").strip(),
                    }
                    for s in getattr(transcript, "segments", ())
                    if str(s.text).strip() and not _is_non_speech(str(s.text))
                ]
                if not detected and raw_segments:
                    detected = _guess_transcript_language(
                        " ".join(str(seg.get("original") or "") for seg in raw_segments)
                    )
                if detected.startswith("zh") and raw_segments:
                    for seg in raw_segments:
                        seg["original"] = _to_simplified(seg["original"])
                # 纯音乐/无口播时不保留误判的语种（例如把背景音乐识别成 en）
                language = detected if raw_segments else ""
                if raw_segments:
                    try:
                        f0_frames = await asyncio.to_thread(f0_frames_from_wav, audio_path)
                    except Exception as f0_exc:  # noqa: BLE001 - 声线估计失败不阻断转写
                        logger.warning("声线基频估计失败: %s", redact_text(f0_exc, 160))
            except Exception as exc:  # noqa: BLE001 - ASR 失败降级为「无口播文本」
                transcript_error = "口播转写失败：" + redact_text(exc, 200)
                asr_info = _asr_info(status="failed", error=transcript_error)
        asr_done = True
    if not f0_frames and meta.has_audio and rule["asr"] and raw_segments:
        # 检查点续跑（ASR 未重跑）时音频临时目录已清理：重新抽一次音频补基频帧
        try:
            with tempfile.TemporaryDirectory(prefix="teardown-voice-") as voice_dir:
                voice_wav = Path(voice_dir) / "audio.wav"
                await asyncio.to_thread(extract_audio, video_path, voice_wav, timeout=120.0)
                f0_frames = await asyncio.to_thread(f0_frames_from_wav, voice_wav)
        except Exception as exc:  # noqa: BLE001 - 声线估计失败不阻断拆解
            logger.warning("续跑补声线基频失败: %s", redact_text(exc, 160))
    # 主转写有口播分段但没有词级时间（如 minimax 只给整段文本）：本地 whisper
    # 在后台补一份词级时间证据，与翻译 / 视觉分析并行，避免拖长总耗时；
    # 不改写主转写文本；纯音乐 / 无口播（raw_segments 为空）不补，避免幻听进证据。
    # 放在 ASR 分支之外：续跑时主转写的 words 未存进检查点（只存了 raw_words），
    # 也要重新补词级时间，否则证据包会退化成句级时间、逐镜台词对不齐。
    if meta.has_audio and rule["asr"] and raw_segments and not raw_words:
        timing_task = asyncio.create_task(
            _local_word_timing(video_path, rule["language"])
        )
    await flush()

    # 2.5 本地 whisper 时间轴：中文台词/口播分段沿用主 ASR（minimax）原文，用 whisper 词级时间
    # 对齐切句（消除 whisper 错字）；对不齐时退回 whisper 句级分段。同时用于超长镜头按口播句子
    # 边界拆分。只在需要时才等待本地时间任务，否则留在后台并行。
    display_segments: list[dict[str, Any]] = raw_segments
    use_local_sentences = False
    # 主 ASR 本身已给出多条句级分段时直接用来分句；只有整段 / 粗分段才用 whisper 时间轴对齐。
    primary_fine = (
        language.startswith("zh")
        and len(raw_segments) >= 2
        and all(
            float(seg.get("end_sec") or 0.0) - float(seg.get("start_sec") or 0.0) <= 10.0
            for seg in raw_segments
        )
    )
    need_long_split = any(
        (s.end_sec - s.start_sec) > rule["max_seconds"] + 0.01 for s in spans
    )
    if timing_task is not None and (
        need_long_split or (language.startswith("zh") and not primary_fine)
    ):
        timing_words, timing_segments = await timing_task
        timing_task = None
        if timing_words:
            words_source = "local_whisper"
    if language.startswith("zh"):
        if primary_fine:
            display_segments = raw_segments
            use_local_sentences = True
        else:
            primary_text = "".join(str(seg.get("original") or "") for seg in raw_segments)
            aligned_clauses: list[dict[str, Any]] = []
            if timing_words and primary_text.strip():
                aligned_clauses = _split_timed_clauses(
                    primary_text, timing_words, duration=duration
                )
            if aligned_clauses:
                display_segments = aligned_clauses
                use_local_sentences = True
            elif timing_segments:
                whisper_sentences = [
                    {
                        "start_sec": float(seg["start_sec"]),
                        "end_sec": float(seg["end_sec"]),
                        "original": str(seg.get("text") or "").strip(),
                        "zh": str(seg.get("text") or "").strip(),
                    }
                    for seg in timing_segments
                    if str(seg.get("text") or "").strip()
                ]
                if whisper_sentences:
                    display_segments = whisper_sentences
                    use_local_sentences = True
    if need_long_split:
        marks = sentence_boundaries(timing_segments) + sentence_boundaries(raw_segments)
        before = [(s.start_sec, s.end_sec) for s in spans]
        spans = split_long_shots(
            spans,
            max_seconds=rule["max_seconds"],
            min_seconds=rule["min_seconds"],
            sentence_marks=marks,
        )
        spans_were_resplit = [(s.start_sec, s.end_sec) for s in spans] != before
        if spans_were_resplit:
            total = len(spans)
            await report("transcribing", 15, 0, total, None)
            await flush()

    # 主 ASR 的说话人标签 + 基频声线估计：给逐句台词打上说话人 / 男声 / 女声提示
    if display_segments:
        try:
            annotate_segment_speakers(
                display_segments,
                frames=f0_frames,
                provider_segments=raw_segments if display_segments is not raw_segments else None,
            )
        except Exception as exc:  # noqa: BLE001 - 标注失败不阻断拆解
            logger.warning("逐句说话人标注失败: %s", redact_text(exc, 160))

    # 3. 外文翻译
    deadline = time.monotonic() + LLM_BUDGET_SEC
    await report("translating", 30, None, total, None)
    if bool(saved.get("translated")):
        translated = True
        if raw_segments:
            for seg in raw_segments:
                if "zh" not in seg:
                    seg["zh"] = seg.get("original", "")
    elif raw_segments:
        if language.startswith("zh"):
            for seg in raw_segments:
                seg["zh"] = seg["original"]
            translated = True
        else:
            try:
                parsed, tokens = await _call_json_retry(
                    translate_cfg.model,
                    _translate_messages(
                        [seg["original"] for seg in raw_segments],
                        system_prompt=translate_cfg.system_prompt,
                        user_prompt_template=translate_cfg.user_prompt_template,
                    ),
                    max_tokens=translate_cfg.max_tokens,
                    deadline=deadline,
                    temperature=translate_cfg.temperature,
                    fallback_models=translate_cfg.fallbacks,
                    backup_model=translate_cfg.fallback_model,
                    stage="translate",
                    usage_sink=usage_calls,
                )
                usage += tokens
                values = parsed.get("translations")
                if not isinstance(values, list) or len(values) != len(raw_segments):
                    raise ValueError("翻译结果条数与原文不一致")
                for seg, zh in zip(raw_segments, values, strict=True):
                    seg["zh"] = str(zh or "").strip()
                translated = True
            except Exception as exc:  # noqa: BLE001
                for seg in raw_segments:
                    seg["zh"] = seg["original"]
                translated = False
                transcript_error = (
                    transcript_error + "；" if transcript_error else ""
                ) + f"外文翻译失败：{exc}"
    else:
        translated = True  # 没有口播文本，无需翻译
    await report("translating", 35, None, total, None)
    await flush()

    # 音频特征（音量 / 静音段）：ffmpeg 轻量统计（约 0.06s），失败不阻断拆解
    audio_features = await extract_audio_features(
        video_path, has_audio=meta.has_audio, duration_sec=duration
    )

    # 4. 逐镜头视觉分析（并发调用模型，可续跑）
    transcript_status_value = str(asr_info.get("status") or "") or (
        "failed" if transcript_error else "unknown"
    )
    groups_by_id = {g["id"]: g for g in tag_groups}
    shot_group = groups_by_id.get(str(template_spec.get("shot_tag_group_id") or ""))
    function_tags = [t for t in (shot_group or {}).get("tags", []) if t.get("active", True)]

    def transcript_for(span: ShotSpan) -> str:
        pieces = []
        has_label = False
        for seg in display_segments:
            mid = (seg["start_sec"] + seg["end_sec"]) / 2
            if span.start_sec - 0.15 <= mid <= span.end_sec + 0.15:
                text = seg.get("zh") or seg.get("original") or ""
                if text:
                    label = _segment_label(seg)
                    if label:
                        pieces.append(f"[{label}] {text}")
                        has_label = True
                    else:
                        pieces.append(text)
        return "\n".join(pieces) if has_label else " ".join(pieces)

    valid_indices = {span.index for span in spans}
    shots_by_index = (
        {}
        if spans_were_resplit
        else {idx: shot for idx, shot in saved_shots().items() if idx in valid_indices}
    )
    done = len(shots_by_index)
    base_pct = 35
    span_pct = 45
    keyframes: dict[int, bytes] = {}
    failed_visual: list[int] = []
    tag_problems: list[str] = []

    def visual_pct(done_count: int) -> int:
        if total <= 0:
            return 80
        return min(80, base_pct + round(span_pct * done_count / total))

    await report("visual", visual_pct(done), done, total, None)
    pending_spans = [span for span in spans if span.index not in shots_by_index]
    if pending_spans:
        concurrency = max(1, int(visual_cfg.concurrency or 1))
        sem = asyncio.Semaphore(concurrency)
        allowed_tags = {t["id"]: t for t in function_tags}

        async def analyze_shot(span: ShotSpan, root: Path) -> tuple[int, dict[str, Any], int, bool]:
            async with sem:
                result = await analyze_visual_shot(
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
                shot, ok, frame_image, tokens, strip_jpeg, strip_positions, ocr_items = result
                strip_attempted.add(span.index)
                if not ok:
                    failed_visual.append(span.index)
                if ocr_items:
                    ocr_by_index[span.index] = ocr_items
                if strip_jpeg:
                    strips_by_index[span.index] = strip_jpeg
                    strip_meta[span.index] = {
                        "positions": [round(float(pos), 4) for pos in strip_positions],
                        "frameCount": len(strip_positions),
                        "frameWidth": STRIP_FRAME_WIDTH,
                    }
                if store_keyframe is not None:
                    key = await store_keyframe(span.index, frame_image)
                    if key:
                        shot["keyframe_key"] = key
                else:
                    keyframes[span.index] = frame_image
                return span.index, shot, tokens, ok

        with tempfile.TemporaryDirectory(prefix="teardown-frames-") as folder:
            root = Path(folder)
            tasks = [asyncio.create_task(analyze_shot(span, root)) for span in pending_spans]
            try:
                for future in asyncio.as_completed(tasks):
                    index, shot, tokens, _ok = await future
                    shots_by_index[index] = shot
                    usage += tokens
                    done += 1
                    await report("visual", visual_pct(done), done, total, None)
                    await flush()
            except BaseException:
                for task in tasks:
                    task.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)
                raise

    # 续跑（resume）时已完成的镜头不重跑视觉：只补抽拼图留作证据，不调模型
    missing_strip_spans = [span for span in spans if span.index not in strip_attempted]
    if missing_strip_spans:
        with tempfile.TemporaryDirectory(prefix="teardown-strips-") as folder:
            strip_root = Path(folder)
            for span in missing_strip_spans:
                strip_positions = strip_positions_for_shot(
                    template_spec, span.end_sec - span.start_sec
                )
                strip_target = strip_root / f"shot-{span.index}-strip.jpg"
                try:
                    strip_jpeg = await asyncio.to_thread(
                        extract_shot_strip,
                        video_path,
                        span.start_sec,
                        span.end_sec,
                        strip_target,
                        positions=strip_positions,
                    )
                except Exception as exc:  # noqa: BLE001 - 证据补抽失败不影响拆解
                    logger.warning("续跑镜头拼图补抽失败 shot=%s: %s", span.index, exc)
                    continue
                if strip_jpeg:
                    strips_by_index[span.index] = strip_jpeg
                    strip_meta[span.index] = {
                        "positions": [round(float(pos), 4) for pos in strip_positions],
                        "frameCount": len(strip_positions),
                        "frameWidth": STRIP_FRAME_WIDTH,
                    }
                    ocr_items = await _recognize_shot_ocr(strip_jpeg, strip_positions, span)
                    if ocr_items:
                        ocr_by_index[span.index] = ocr_items

    if failed_visual:
        failed_count = len(set(failed_visual))
        if failed_count == total or failed_count / max(1, total) > MAX_VISION_FAILURE_RATIO:
            raise PipelineError(
                f"逐镜头视觉分析失败过多（{failed_count}/{total} 个镜头），请稍后重试"
            )
    if len(shots_by_index) != total:
        raise PipelineError("逐镜头分析结果不完整，请重试或继续拆解")
    shots = [shots_by_index[i] for i in sorted(shots_by_index)]

    # 把转写文本挂到对应的镜头上：
    # 中文且已对齐出句级台词（或退回 whisper 句级分段）时按重叠时长归属（重叠最长者）；
    # 否则沿用词级时间 / 段中点归属。
    if use_local_sentences:
        _assign_transcripts_by_overlap(shots, display_segments)
    else:
        _assign_transcripts_to_shots(shots, raw_segments, raw_words)

    # 5. 整条综合
    await report("macro", 85, total, total, None)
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
    macro_shots = _macro_shots_payload(
        shots,
        screen_texts={
            idx: [str(item.get("text") or "") for item in items]
            for idx, items in ocr_by_index.items()
        },
    )
    try:
        parsed, tokens = await _call_json_retry(
            macro_cfg.model,
            _macro_messages(
                duration_sec=duration,
                shots=macro_shots,
                spec=template_spec,
                structure_tags=structure_tags,
                video_groups=video_groups,
                system_prompt=macro_cfg.system_prompt,
                user_prompt_template=macro_cfg.user_prompt_template,
                transcript_status=transcript_status_value,
                transcript_language=language,
                ownership=ownership_value,
                audio_note=audio_summary_text(audio_features),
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
    usage += tokens

    segments, video_fields, video_tags = _apply_macro_parsed(
        parsed,
        duration=duration,
        shots=shots,
        template_spec=template_spec,
        tag_groups=tag_groups,
        tag_problems=tag_problems,
    )

    warnings: list[str] = []
    if transcript_error:
        warnings.append(transcript_error)
    if not meta.has_audio:
        warnings.append("视频没有音轨，未做口播转写")
    elif not raw_segments and not transcript_error:
        warnings.append("未识别到口播内容")
    if language and not language.startswith("zh") and not translated:
        warnings.append("外文台词尚未翻译")
    for shot in shots:
        if shot.get("vision_failed"):
            warnings.append(f"第 {int(shot.get('index') or 0)} 个镜头视觉分析失败，字段为空")
    for problem in dict.fromkeys(tag_problems):
        warnings.append(problem)

    if not asr_info.get("status"):
        asr_info["status"] = (
            "failed" if transcript_error else ("skipped" if not meta.has_audio else "ok")
        )
    if transcript_error and not asr_info.get("error"):
        asr_info["error"] = transcript_error

    result: dict[str, Any] = {
        "transcript_language": language,
        "translated": translated,
        "asr": dict(asr_info),
        "transcript_segments": [
            {
                "start_sec": s["start_sec"],
                "end_sec": s["end_sec"],
                "original": s.get("original", ""),
                "zh": s.get("zh", ""),
                **{
                    key: str(s[key])
                    for key in ("speaker", "voice", "speaker_label")
                    if str(s.get(key) or "").strip()
                },
            }
            for s in display_segments
        ],
        "shots": shots,
        "structure_segments": segments,
        "video_fields": video_fields,
        "video_tags": video_tags,
        "warnings": warnings,
    }
    # Phase 6.2：模板引用适配器时，在只读证据目录里运行并校验输出
    adapter_name = str(resolve_rule_params(template_spec).get("adapter") or "").strip()
    if adapter_name:
        from modules.teardown import adapters as adapters_mod

        adapter_shots = [
            {
                "index": shot.get("index"),
                "start_sec": shot.get("start_sec"),
                "end_sec": shot.get("end_sec"),
            }
            for shot in shots
        ]
        adapter_base = {
            "duration_sec": duration,
            "template_name": str(template_spec.get("name") or ""),
            "params": resolve_rule_params(template_spec),
            "anchors": list(rule.get("anchors") or []),
            "frames_per_shot": len(rule.get("frame_positions") or []),
            "shots": adapter_shots,
        }
        adapter_input = {
            "anchors": list(rule.get("anchors") or []),
            "duration_sec": duration,
            "frames_per_shot": len(rule.get("frame_positions") or []),
            "shots": adapter_shots,
        }
        try:
            adapter_result = await adapters_mod.run_adapter(
                adapter_name, base=adapter_base, input_data=adapter_input
            )
        except adapters_mod.AdapterError as exc:
            raise PipelineError(f"适配器执行失败：{exc}") from exc
        result["adapter_outputs"] = {adapter_name: adapter_result}

    ensure_shot_ids(result)
    sync_warnings(result)
    await report("done", 100, total, total, None)
    if timing_task is not None:
        timing_words, timing_segments = await timing_task
        if timing_words:
            words_source = "local_whisper"
        timing_task = None
    recorded_usage = sum(int(call.get("total_tokens") or 0) for call in usage_calls)
    total_usage = saved_usage + (recorded_usage if usage_calls else usage - saved_usage)
    evidence_payload = build_evidence(
        video={
            "duration_sec": duration,
            "width": meta.width,
            "height": meta.height,
            "fps": meta.fps,
            "has_audio": meta.has_audio,
        },
        asr_info=asr_info,
        language=language,
        translated=translated,
        raw_words=timing_words or raw_words,
        raw_segments=display_segments,
        shots=shots,
        strip_meta=strip_meta,
        ocr_by_index=ocr_by_index,
        words_source=words_source,
        audio=audio_features,
    )
    return PipelineOutcome(
        result=result,
        models=models_label,
        usage=total_usage,
        keyframes=keyframes,
        usage_run=build_usage_run("analyze", usage_calls),
        strips=strips_by_index,
        strip_meta=strip_meta,
        evidence=evidence_payload,
    )

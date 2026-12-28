"""拆解「证据包」（拆细地基）：把采集层的原始信号独立存档，与 LLM 结论分开。

存什么（v1，camelCase 键，与前端一致）：
- video：时长、分辨率、帧率、有无音轨；
- asr：转写状态 / 模型 / 语种、时间粒度（词级 / 句级 / 无）、逐条时间、分段原文与译文、
  口播字数 / 语速 / 停顿；ASR 供应商不返回词级时间时退回「句级时间段」并标记 timingLevel；
- audio：音量（平均 / 峰值 dB）、静音段（ffmpeg silencedetect：数量 / 总时长 / 占比 / 区间）、
  continuousAudio（静音占比 ≤ 5% 视为连续有声，不臆测 BGM）、analyzed（是否检测成功）；
- shots：逐镜头起止、抽帧拼图信息（帧数 / 每帧宽 / 位置 / 对象存储 key）、
  该镜头的词级时间（按词中点归属，与报告台词同口径）、字数、语速（字/秒）、停顿、
  画面文字 OCR（屏显字幕 / 贴纸 / 价格大字，带帧号与出现时刻）、
  音频摘要（静音时长 / 占比 / 有声时长 / hasSound）。

为什么单独存：
1. 「拆细」的可验收物就是证据包本身：抽了多少帧、多少词、有没有时间点都能直接看；
2. 后续加 OCR、换模型、改提示词时复用同一份证据，不必重新拆视频；
3. 大模型结论（字段 / 结构 / 标签）只消费证据，不再兼任信息采集。
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from modules.teardown.audio_features import shot_silence_stats

#: 证据包版本：采集口径 / 字段变化时 +1；报告复用门槛要求证据版本等于当前版本
#: v3：逐镜头 ocr（画面文字 OCR）与 asr.wordsSource（词级时间来源）加入
#: v4：audio（音量 / 静音段统计与逐镜头静音占比）加入
#: v5：Phase 3 结论回指（evidenceRefs / fieldEvidence）上线，复用门槛要求旧报告重新分析
#: v6：镜头切分改进（超长镜头按口播句子边界拆分；切点双向间距过滤）与中文台词/口播分段改用
#:     本地 whisper 句级分段；复用门槛要求旧报告重新分析
#: v7：中文逐镜台词改为按句子与镜头重叠时长归属（跨切点句子归重叠更长的一镜）
#: v8：中文口播分段与逐镜台词改为「主 ASR 原文 + 本地 whisper 时间轴对齐」（消除 whisper 错字）
#: v9：ASR 说话人标签（speaker）与基频声线估计（voice / speakerLabel）写入逐句分段
EVIDENCE_VERSION = 9
#: 词间停顿阈值（秒）：相邻两词间隔不小于该值记一次停顿
PAUSE_MIN_SEC = 0.4
_SPEECH_PUNCT = frozenset(" \t\r\n\u3000，。！？、；：,.!?;:\"'“”‘’（）()【】[]…—~·-")


def speech_chars(text: str) -> int:
    """口播字数：去掉空白与常见标点后的字符数。"""
    return sum(1 for ch in text or "" if not ch.isspace() and ch not in _SPEECH_PUNCT)


def _norm_words(words: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for raw in words:
        if not isinstance(raw, Mapping):
            continue
        text = str(raw.get("text") or "").strip()
        if not text:
            continue
        start_raw = raw.get("start_sec", raw.get("startSec", 0.0))
        end_raw = raw.get("end_sec", raw.get("endSec", start_raw))
        try:
            start = round(float(start_raw or 0.0), 2)
            end = round(float(end_raw if end_raw is not None else start), 2)
        except (TypeError, ValueError):
            continue
        if end < start:
            end = start
        out.append({"text": text, "startSec": start, "endSec": end})
    out.sort(key=lambda w: (w["startSec"], w["endSec"]))
    return out


def _pause_stats(words: Sequence[Mapping[str, Any]]) -> tuple[int, float]:
    count = 0
    total = 0.0
    for prev, cur in zip(words, words[1:], strict=False):
        gap = round(float(cur["startSec"]) - float(prev["endSec"]), 2)
        if gap >= PAUSE_MIN_SEC:
            count += 1
            total += gap
    return count, round(total, 2)


def _words_in_shot(
    words: Sequence[Mapping[str, Any]], start: float, end: float
) -> list[dict[str, Any]]:
    """按词中点归属镜头，与 pipeline._assign_transcripts_to_shots 同口径。"""
    own: list[dict[str, Any]] = []
    for word in words:
        mid = (float(word["startSec"]) + float(word["endSec"])) / 2
        if start <= mid <= end:
            own.append(dict(word))
    return own


def build_evidence(
    *,
    video: Mapping[str, Any],
    asr_info: Mapping[str, Any],
    language: str,
    translated: bool,
    raw_words: Sequence[Mapping[str, Any]],
    raw_segments: Sequence[Mapping[str, Any]],
    shots: Sequence[Mapping[str, Any]],
    strip_meta: Mapping[int, Mapping[str, Any]],
    ocr_by_index: Mapping[int, Sequence[Mapping[str, Any]]] | None = None,
    words_source: str = "",
    audio: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """组装证据包。纯函数，不依赖数据库与存储；帧拼图的对象 key 由 worker 回填。

    words_source：词级时间来源（provider / local_whisper / 空）；ocr_by_index：逐镜头 OCR 条目；
    audio：全片音频特征（见 audio_features.build_audio_features），按静音区间算逐镜头摘要。
    """
    duration = float(video.get("duration_sec") or 0.0)
    segments: list[dict[str, Any]] = []
    for seg in raw_segments:
        if not isinstance(seg, Mapping):
            continue
        row: dict[str, Any] = {
            "startSec": round(float(seg.get("start_sec") or 0.0), 2),
            "endSec": round(float(seg.get("end_sec") or 0.0), 2),
            "original": str(seg.get("original") or ""),
            "zh": str(seg.get("zh") or ""),
        }
        for key, out_key in (
            ("speaker", "speaker"),
            ("voice", "voice"),
            ("speaker_label", "speakerLabel"),
        ):
            value = str(seg.get(key) or "").strip()
            if value:
                row[out_key] = value
        segments.append(row)
    words = _norm_words(raw_words)
    if words:
        timing_level = "word"
    elif segments:
        # ASR 供应商只返回分段、没有词级时间时：退回句级时间段作口播证据，不丢时间轴
        words = [
            {
                "text": str(seg.get("original") or seg.get("zh") or "").strip(),
                "startSec": seg["startSec"],
                "endSec": seg["endSec"],
            }
            for seg in segments
            if str(seg.get("original") or seg.get("zh") or "").strip()
        ]
        timing_level = "segment" if words else "none"
    else:
        timing_level = "none"
    total_chars = sum(speech_chars(w["text"]) for w in words)
    pause_count, pause_sec = _pause_stats(words)
    audio_payload: dict[str, Any] = dict(audio) if isinstance(audio, Mapping) else {}
    raw_silences = audio_payload.get("silences")
    audio_silences = raw_silences if isinstance(raw_silences, list) else []
    audio_on = bool(audio_payload.get("hasAudio"))
    shot_rows: list[dict[str, Any]] = []
    for shot in shots:
        if not isinstance(shot, Mapping):
            continue
        index = int(shot.get("index") or 0)
        start = round(float(shot.get("start_sec") or 0.0), 2)
        end = round(float(shot.get("end_sec", start) or start), 2)
        shot_duration = round(max(0.0, end - start), 2)
        own = _words_in_shot(words, start, end)
        chars = sum(speech_chars(w["text"]) for w in own)
        shot_pause_count, shot_pause_sec = _pause_stats(own)
        meta = strip_meta.get(index) if isinstance(strip_meta, Mapping) else None
        meta = meta if isinstance(meta, Mapping) else {}
        positions = [round(float(p), 4) for p in (meta.get("positions") or [])]
        frame_count = int(meta.get("frameCount") or len(positions) or 0)
        frame_width = int(meta.get("frameWidth") or 0)
        ocr_items: list[dict[str, Any]] = []
        raw_ocr = ocr_by_index.get(index) if isinstance(ocr_by_index, Mapping) else None
        if isinstance(raw_ocr, Sequence) and not isinstance(raw_ocr, (str, bytes)):
            for item in raw_ocr:
                if not isinstance(item, Mapping):
                    continue
                ocr_text = str(item.get("text") or "").strip()
                if not ocr_text:
                    continue
                frames_raw = item.get("frameIndexes") or []
                ocr_items.append(
                    {
                        "text": ocr_text,
                        "confidence": round(float(item.get("confidence") or 0.0), 2),
                        "frameIndex": int(item.get("frameIndex") or 0),
                        "timeSec": round(float(item.get("timeSec") or 0.0), 2),
                        "frameIndexes": [
                            int(x) for x in frames_raw if isinstance(x, (int, float))
                        ],
                    }
                )
        shot_rows.append(
            {
                "index": index,
                "startSec": start,
                "endSec": end,
                "durationSec": shot_duration,
                "frames": {
                    "count": frame_count,
                    "width": frame_width,
                    "positions": positions,
                    "stripKey": "",
                },
                "wordCount": len(own),
                "speechChars": chars,
                "speechRate": round(chars / shot_duration, 2) if shot_duration > 0 else 0.0,
                "pauseCount": shot_pause_count,
                "pauseSec": shot_pause_sec,
                "words": own,
                "ocr": ocr_items,
                "audio": shot_silence_stats(start, end, audio_silences)
                if audio_on
                else {"silenceSec": 0.0, "silenceRatio": 0.0, "soundSec": 0.0, "hasSound": False},
            }
        )
    asr_out = {
        "status": str(asr_info.get("status") or ""),
        "provider": str(asr_info.get("provider") or ""),
        "model": str(asr_info.get("model") or ""),
        "modelVersion": str(asr_info.get("model_version") or ""),
        "degraded": bool(asr_info.get("degraded")),
        "error": str(asr_info.get("error") or ""),
        "language": language or "",
        "translated": bool(translated),
        "timingLevel": timing_level,
        "wordsSource": words_source,
        "wordCount": len(words),
        "speechChars": total_chars,
        "speechRate": round(total_chars / duration, 2) if duration > 0 else 0.0,
        "pauseCount": pause_count,
        "pauseSec": pause_sec,
        "words": words,
        "segments": segments,
    }
    return {
        "version": EVIDENCE_VERSION,
        "video": {
            "durationSec": round(duration, 2),
            "width": int(video.get("width") or 0),
            "height": int(video.get("height") or 0),
            "fps": round(float(video.get("fps") or 0.0), 2),
            "hasAudio": bool(video.get("has_audio")),
        },
        "audio": audio_payload,
        "asr": asr_out,
        "shots": shot_rows,
    }


__all__ = [
    "EVIDENCE_VERSION",
    "PAUSE_MIN_SEC",
    "build_evidence",
    "speech_chars",
]

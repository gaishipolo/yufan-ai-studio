"""画面文字 OCR（Phase 2 拆细）：逐镜头多帧拼图 → 屏显文字（字幕 / 贴纸 / 价格大字 / 水印）。

- 引擎：rapidocr-onnxruntime（本地 CPU，惰性导入；未安装时自动跳过，不阻断拆解）；
- 输入：pipeline 抽好的多帧横向拼图（每帧 STRIP_FRAME_WIDTH 宽），整张 bytes 送 OCR；
- 归属：按文字框中心 x 坐标落在第几帧（x // frame_width），映射到该帧相对时刻
  shot_start + (shot_end - shot_start) * positions[i]；
- 合并：同一文本跨多帧重复出现（角标水印 / 固定免责声明）合并为一条，
  保留首次出现帧与最大置信度。

OCR 结果是给大模型与证据包用的原始信号：只进视觉 / 综合提示与证据包，
不在报告主表格单独加一列（用户口径）。
"""

from __future__ import annotations

import threading
from collections.abc import Mapping, Sequence
from typing import Any

#: 低于该置信度的 OCR 结果丢弃（避免把噪点当文字喂给模型）
MIN_OCR_CONFIDENCE = 0.5

_engine_lock = threading.Lock()
_engine: Any = None
_engine_failed = False


def reset_engine_for_tests() -> None:
    """测试用：清掉进程内 OCR 引擎单例与失败标记。"""
    global _engine, _engine_failed
    with _engine_lock:
        _engine = None
        _engine_failed = False


def ocr_available() -> bool:
    """当前环境是否可用 OCR（rapidocr-onnxruntime 已安装且未初始化失败）。"""
    if _engine is not None:
        return True
    if _engine_failed:
        return False
    try:
        import rapidocr_onnxruntime  # noqa: F401
    except Exception:  # noqa: BLE001 - 可选依赖，缺了就是不可用
        return False
    return True


def _get_engine() -> Any:
    global _engine, _engine_failed
    if _engine is not None:
        return _engine
    with _engine_lock:
        if _engine is not None:
            return _engine
        if _engine_failed:
            raise RuntimeError("OCR 引擎不可用")
        try:
            from rapidocr_onnxruntime import RapidOCR

            _engine = RapidOCR()
        except Exception:
            _engine_failed = True
            raise
    return _engine


def recognize_strip(
    image_bytes: bytes,
    *,
    frame_count: int,
    frame_width: int,
    positions: Sequence[float],
    start_sec: float,
    end_sec: float,
    min_confidence: float = MIN_OCR_CONFIDENCE,
    engine: Any | None = None,
) -> list[dict[str, Any]]:
    """识别多帧拼图里的屏显文字。

    返回按出现时间排序的条目：
    [{"text", "confidence", "frameIndex", "timeSec", "frameIndexes"}]
    engine 仅测试注入（假引擎返回 RapidOCR 同形状的 [(box, text, score), ...]）。
    """
    if not image_bytes or frame_count <= 0 or frame_width <= 0 or not positions:
        return []
    runner = engine if engine is not None else _get_engine()
    result, _elapse = runner(image_bytes)
    span = max(0.0, float(end_sec) - float(start_sec))
    merged: dict[str, dict[str, Any]] = {}
    order: list[str] = []
    for row in result or []:
        if not isinstance(row, (list, tuple)) or len(row) < 3:
            continue
        box, raw_text, raw_score = row[0], row[1], row[2]
        text = str(raw_text or "").strip()
        if not text:
            continue
        try:
            score = float(raw_score)
        except (TypeError, ValueError):
            continue
        if score < min_confidence:
            continue
        xs: list[float] = []
        try:
            for point in box:
                xs.append(float(point[0]))
        except (TypeError, ValueError, IndexError):
            xs = []
        if not xs:
            continue
        center_x = sum(xs) / len(xs)
        frame_index = max(0, min(frame_count - 1, int(center_x // frame_width)))
        pos = float(positions[frame_index]) if frame_index < len(positions) else 0.5
        time_sec = round(float(start_sec) + span * pos, 2)
        confidence = round(score, 2)
        if text in merged:
            entry = merged[text]
            entry["confidence"] = max(entry["confidence"], confidence)
            if frame_index not in entry["frameIndexes"]:
                entry["frameIndexes"].append(frame_index)
            continue
        merged[text] = {
            "text": text,
            "confidence": confidence,
            "frameIndex": frame_index,
            "timeSec": time_sec,
            "frameIndexes": [frame_index],
        }
        order.append(text)
    items = [merged[key] for key in order]
    for entry in items:
        entry["frameIndexes"] = sorted(entry["frameIndexes"])
    items.sort(key=lambda item: (item["timeSec"], item["frameIndex"]))
    return items


def ocr_prompt_text(items: Sequence[Mapping[str, Any]]) -> str:
    """把 OCR 条目拼成提示词里的一段文本（去重保序，用分号分隔）。"""
    texts: list[str] = []
    for item in items:
        if not isinstance(item, Mapping):
            continue
        text = str(item.get("text") or "").strip()
        if text and text not in texts:
            texts.append(text)
    return "；".join(texts)


__all__ = [
    "MIN_OCR_CONFIDENCE",
    "ocr_available",
    "ocr_prompt_text",
    "recognize_strip",
    "reset_engine_for_tests",
]

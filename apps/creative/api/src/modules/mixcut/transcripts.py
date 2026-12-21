"""语音转写缓存、句级判重与候选池过滤。

缓存键 = `(library_asset_id, model, model_version, language)`；只有
`succeeded` 可以被选材读取。C1b 的归一化/切句/窗口判重都是纯函数，
便于在同步 `_generate` 里使用；opencc 懒加载，缺失时 fail-closed。
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from difflib import SequenceMatcher
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from core.config import get_settings
from db.base import utcnow
from infra import get_queue
from infra.asr import ASR_MODEL_NAME, AsrUnavailable, Transcript, TranscriptSegment
from infra.queue.base import Job
from modules.mixcut.frameworks import VoiceoverMode
from modules.mixcut.models import MixcutAssetTranscript
from modules.mixcut.pools import PoolAsset, SegmentPool

__all__ = [
    "SentenceUnit",
    "VoiceoverIndex",
    "VoiceoverPolicy",
    "VoiceoverPoolFilter",
    "VOICEOVER_MAX_ATTEMPTS",
    "VOICEOVER_MIN_NORMALIZED_CHARS",
    "VOICEOVER_SIMILARITY_THRESHOLD",
    "VOICEOVER_STANDARD_POLICY",
    "VOICEOVER_STRICT_POLICY",
    "VOICEOVER_WINDOW_SENTENCES",
    "build_voiceover_index",
    "enqueue_transcript",
    "filter_voiceover_pools",
    "normalize_sentence",
    "read_transcript_rows",
    "read_transcript_status",
    "read_transcripts",
    "split_sentences",
    "voiceover_conflict",
    "voiceover_policy",
    "voiceover_similarity",
    "write_transcript",
]

_TERMINAL_STATUSES = {"succeeded", "failed"}

#: C0e 首版冻结阈值（0.85 / 2 句 / 6 字），也是 standard 档的默认值。
#: strict 档改用请求内 policy（0.80 / 5 字），不改这里的全局常量。
VOICEOVER_SIMILARITY_THRESHOLD = 0.85
VOICEOVER_WINDOW_SENTENCES = 2
VOICEOVER_MIN_NORMALIZED_CHARS = 6
VOICEOVER_MAX_ATTEMPTS = 20
VOICEOVER_MAX_SENTENCE_CHARS = 30


@dataclass(frozen=True, slots=True)
class VoiceoverPolicy:
    """一次请求内的判重口径；随请求传递，避免并发请求串档。"""

    threshold: float
    min_chars: int


VOICEOVER_STANDARD_POLICY = VoiceoverPolicy(
    threshold=VOICEOVER_SIMILARITY_THRESHOLD,
    min_chars=VOICEOVER_MIN_NORMALIZED_CHARS,
)
VOICEOVER_STRICT_POLICY = VoiceoverPolicy(threshold=0.80, min_chars=5)


def voiceover_policy(mode: VoiceoverMode) -> VoiceoverPolicy:
    """standard=0.85/6 字、strict=0.80/5 字；off 不应构建策略。"""
    if mode == "standard":
        return VOICEOVER_STANDARD_POLICY
    if mode == "strict":
        return VOICEOVER_STRICT_POLICY
    raise ValueError("voiceover=off 不应构建判重策略")


_OPENCC: Any = None
_SENTENCE_SPLIT = re.compile(r"[。！？!?；;，,]+")


def _t2s(text: str) -> str:
    """懒加载 OpenCC 繁转简；缺失时 fail-closed，不静默退回原文。"""
    global _OPENCC
    if _OPENCC is None:
        try:
            from opencc import OpenCC  # 懒 import：未安装时 import 本模块仍安全
        except ImportError as exc:  # pragma: no cover - 取决于部署环境
            raise AsrUnavailable(
                "opencc 未安装，口播去重不可用；请安装 api[asr]"
            ) from exc
        _OPENCC = OpenCC("t2s")
    return str(_OPENCC.convert(text))


def normalize_sentence(text: str) -> str:
    text = _t2s(text)
    text = unicodedata.normalize("NFKC", text).lower()
    return re.sub(r"[\W_]+", "", text, flags=re.UNICODE)


@dataclass(frozen=True, slots=True)
class SentenceUnit:
    asset_id: str
    start: float
    end: float
    text: str
    norm: str


@dataclass(frozen=True, slots=True)
class VoiceoverIndex:
    units: tuple[SentenceUnit, ...] = ()
    windows: tuple[SentenceUnit, ...] = ()
    #: 构建该索引的请求内阈值；`voiceover_conflict` 用 candidate 的阈值比较。
    threshold: float = VOICEOVER_SIMILARITY_THRESHOLD

    def subset(self, asset_ids: set[str]) -> VoiceoverIndex:
        return VoiceoverIndex(
            units=tuple(unit for unit in self.units if unit.asset_id in asset_ids),
            windows=tuple(
                window for window in self.windows if window.asset_id in asset_ids
            ),
            threshold=self.threshold,
        )

    def merge(self, other: VoiceoverIndex) -> VoiceoverIndex:
        return VoiceoverIndex(
            units=self.units + other.units,
            windows=self.windows + other.windows,
            threshold=self.threshold,
        )


def _sub_units(
    asset_id: str,
    start: float,
    end: float,
    text: str,
    norm: str,
    *,
    min_chars: int,
) -> list[SentenceUnit]:
    if len(norm) <= VOICEOVER_MAX_SENTENCE_CHARS:
        return [SentenceUnit(asset_id, start, end, text, norm)]
    units: list[SentenceUnit] = []
    total = len(norm)
    for offset in range(0, total, VOICEOVER_MAX_SENTENCE_CHARS):
        chunk = norm[offset : offset + VOICEOVER_MAX_SENTENCE_CHARS]
        if len(chunk) < min_chars:
            continue
        chunk_start = start + (end - start) * offset / max(1, total)
        chunk_end = start + (end - start) * min(
            total, offset + VOICEOVER_MAX_SENTENCE_CHARS
        ) / max(1, total)
        units.append(SentenceUnit(asset_id, chunk_start, chunk_end, chunk, chunk))
    return units


def split_sentences(
    transcript: Transcript,
    asset_id: str,
    *,
    min_chars: int = VOICEOVER_MIN_NORMALIZED_CHARS,
) -> list[SentenceUnit]:
    """按标点切句，归一化后 30 字硬切，`<min_chars` 字丢弃；时间按长度分摊。"""
    units: list[SentenceUnit] = []
    for segment in transcript.segments:
        pieces = [piece.strip() for piece in _SENTENCE_SPLIT.split(segment.text)]
        pieces = [piece for piece in pieces if piece]
        if not pieces:
            continue
        norms = [normalize_sentence(piece) for piece in pieces]
        total_norm = sum(len(value) for value in norms)
        if total_norm == 0:
            continue
        consumed = 0
        for piece, norm in zip(pieces, norms, strict=True):
            if not norm:
                continue
            piece_start = segment.start + (
                segment.end - segment.start
            ) * consumed / total_norm
            consumed += len(norm)
            piece_end = segment.start + (
                segment.end - segment.start
            ) * consumed / total_norm
            if len(norm) < min_chars:
                continue
            units.extend(
                _sub_units(
                    asset_id, piece_start, piece_end, piece, norm, min_chars=min_chars
                )
            )
    return units


def build_voiceover_index(
    transcripts: Mapping[str, Transcript],
    *,
    policy: VoiceoverPolicy = VOICEOVER_STANDARD_POLICY,
) -> VoiceoverIndex:
    units: list[SentenceUnit] = []
    windows: list[SentenceUnit] = []
    for asset_id, transcript in transcripts.items():
        asset_units = split_sentences(
            transcript, asset_id=asset_id, min_chars=policy.min_chars
        )
        units.extend(asset_units)
        for left, right in zip(asset_units, asset_units[1:], strict=False):
            norm = left.norm + right.norm
            if len(norm) < policy.min_chars:
                continue
            windows.append(
                SentenceUnit(
                    asset_id=asset_id,
                    start=left.start,
                    end=right.end,
                    text=left.text + right.text,
                    norm=norm,
                )
            )
    return VoiceoverIndex(tuple(units), tuple(windows), policy.threshold)


def voiceover_similarity(left: str, right: str) -> float:
    return SequenceMatcher(None, left, right).ratio()


def _similar(left: SentenceUnit, right: SentenceUnit, threshold: float) -> bool:
    if not left.norm or not right.norm:
        return False
    return voiceover_similarity(left.norm, right.norm) >= threshold


def _conflict_within(units: Sequence[SentenceUnit], threshold: float) -> bool:
    for index, left in enumerate(units):
        for right in units[index + 1 :]:
            if left.asset_id == right.asset_id:
                continue
            if _similar(left, right, threshold):
                return True
    return False


def voiceover_conflict(
    candidate: VoiceoverIndex, prior: VoiceoverIndex
) -> bool:
    """同一 cut 跨素材 + 跨 cut prior 判重；同 asset 自比跳过。

    阈值取 candidate 的：candidate 由请求内的 policy 构建；prior 可能是空索引
    （默认阈值），不能用它决定本请求的档位。
    """
    threshold = candidate.threshold
    if _conflict_within(candidate.units, threshold):
        return True
    if _conflict_within(candidate.windows, threshold):
        return True
    for new in candidate.units:
        for old in prior.units:
            if _similar(new, old, threshold):
                return True
    for new in candidate.windows:
        for old in prior.windows:
            if _similar(new, old, threshold):
                return True
    return False


@dataclass(frozen=True, slots=True)
class VoiceoverPoolFilter:
    pools: dict[str, SegmentPool]
    no_audio: int = 0
    pending: int = 0
    running: int = 0
    failed: int = 0
    missing: int = 0

    @property
    def waiting(self) -> int:
        return self.pending + self.running + self.missing

    @property
    def reason(self) -> str:
        parts: list[str] = []
        if self.waiting:
            parts.append(
                f"语音转写未完成：待转写 {self.waiting} 条；请等待自动转写完成后重试"
            )
        if self.failed:
            parts.append(
                f"语音转写失败：转写失败 {self.failed} 条；请重试，或关闭口播去重/自动字幕后继续"
            )
        return "；".join(parts)


def filter_voiceover_pools(
    pools: Mapping[str, SegmentPool],
    transcripts: Mapping[str, Transcript],
    statuses: Mapping[str, str],
) -> VoiceoverPoolFilter:
    """noAudio 保留；有音轨但缺转写/pending/running/failed 排除。"""
    seen: set[str] = set()
    counts = {"pending": 0, "running": 0, "failed": 0, "missing": 0}
    no_audio = 0
    filtered: dict[str, SegmentPool] = {}
    for key, pool in pools.items():
        kept: list[PoolAsset] = []
        for asset in pool.assets:
            asset_id = asset.library_asset_id
            if not asset.ref.has_audio:
                if asset_id not in seen:
                    seen.add(asset_id)
                    no_audio += 1
                kept.append(asset)
                continue
            status = statuses.get(asset_id)
            usable = status == "succeeded" and asset_id in transcripts
            if not usable and asset_id not in seen:
                seen.add(asset_id)
                if status in counts:
                    counts[status] += 1
                else:
                    counts["missing"] += 1
            if usable:
                if asset_id not in seen:
                    seen.add(asset_id)
                kept.append(asset)
        filtered[key] = SegmentPool(
            segment_key=pool.segment_key,
            category_id=pool.category_id,
            assets=tuple(kept),
        )
    return VoiceoverPoolFilter(
        pools=filtered,
        no_audio=no_audio,
        **counts,
    )


def _segment_dict(segment: TranscriptSegment | dict[str, Any]) -> dict[str, Any]:
    if isinstance(segment, TranscriptSegment):
        return {
            "start": float(segment.start),
            "end": float(segment.end),
            "text": segment.text,
        }
    return {
        "start": float(segment.get("start", 0.0)),
        "end": float(segment.get("end", 0.0)),
        "text": str(segment.get("text", "")),
    }


async def write_transcript(
    session: AsyncSession,
    *,
    asset_id: str,
    model_version: str,
    language: str,
    status: str,
    model: str = ASR_MODEL_NAME,
    text: str = "",
    segments: Sequence[TranscriptSegment | dict[str, Any]] = (),
    error: str = "",
    computed_at: datetime | None = None,
) -> MixcutAssetTranscript:
    """按复合键 upsert；succeeded/failed 默认写 computed_at。"""
    row = await session.get(
        MixcutAssetTranscript, (asset_id, model, model_version, language)
    )
    if row is None:
        row = MixcutAssetTranscript(
            library_asset_id=asset_id,
            model=model,
            model_version=model_version,
            language=language,
            status=status,
            text=text,
            segments=[_segment_dict(segment) for segment in segments],
            error=error[:300],
            computed_at=computed_at,
        )
        session.add(row)
    else:
        row.status = status
        row.text = text
        row.segments = [_segment_dict(segment) for segment in segments]
        row.error = error[:300]
        row.computed_at = computed_at
    if row.computed_at is None and status in _TERMINAL_STATUSES:
        row.computed_at = utcnow()
    await session.flush()
    return row


async def read_transcript_rows(
    session: AsyncSession,
    asset_ids: Sequence[str],
    model_version: str,
    language: str,
    *,
    model: str = ASR_MODEL_NAME,
) -> dict[str, MixcutAssetTranscript]:
    wanted = [asset_id for asset_id in dict.fromkeys(asset_ids) if asset_id]
    if not wanted:
        return {}
    rows = (
        await session.scalars(
            select(MixcutAssetTranscript).where(
                MixcutAssetTranscript.library_asset_id.in_(wanted),
                MixcutAssetTranscript.model == model,
                MixcutAssetTranscript.model_version == model_version,
                MixcutAssetTranscript.language == language,
            )
        )
    ).all()
    return {row.library_asset_id: row for row in rows}


async def read_transcripts(
    session: AsyncSession,
    asset_ids: Sequence[str],
    model_version: str,
    language: str,
    *,
    model: str = ASR_MODEL_NAME,
) -> dict[str, Transcript]:
    rows = await read_transcript_rows(
        session, asset_ids, model_version, language, model=model
    )
    result: dict[str, Transcript] = {}
    for asset_id, row in rows.items():
        if row.status != "succeeded":
            continue
        segments = tuple(
            TranscriptSegment(
                start=float(segment.get("start", 0.0)),
                end=float(segment.get("end", 0.0)),
                text=str(segment.get("text", "")),
            )
            for segment in (row.segments or [])
        )
        result[asset_id] = Transcript(
            text=row.text or "",
            segments=segments,
            language=row.language,
            model=row.model,
            model_version=row.model_version,
        )
    return result


async def read_transcript_status(
    session: AsyncSession,
    asset_ids: Sequence[str],
    model_version: str,
    language: str,
    *,
    model: str = ASR_MODEL_NAME,
) -> dict[str, str]:
    rows = await read_transcript_rows(
        session, asset_ids, model_version, language, model=model
    )
    return {asset_id: row.status for asset_id, row in rows.items()}


async def enqueue_transcript(
    asset_id: str, model_version: str, language: str
) -> bool:
    """入队一条转写；返回是否真的是本次新建（幂等键已存在时 False）。"""
    settings = get_settings()
    job = Job(
        name="mixcut.transcribe",
        payload={
            "assetId": asset_id,
            "modelVersion": model_version,
            "language": language,
        },
        idempotency_key=(
            f"mixcut.transcribe:{asset_id}:{model_version}:{language}"
        ),
        max_attempts=1,
        timeout_sec=settings.asr_timeout_sec + 60,
    )
    job_id = await get_queue().enqueue(job)
    return job_id == job.id
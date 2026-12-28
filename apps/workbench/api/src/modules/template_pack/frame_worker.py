"""模板帧候选批次的队列 worker 与周期任务（reconcile / reclaim）。"""

from __future__ import annotations

import hashlib
import json
import tempfile
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, cast

from sqlalchemy import select, update
from sqlalchemy.engine import CursorResult
from sqlalchemy.ext.asyncio import AsyncSession

from core.config import get_settings
from core.logging import get_logger
from core.ports.frame_image_generation import (
    FrameImageReference,
    FrameImageRequest,
    get_frame_image_generation,
    has_frame_image_generation,
)
from core.scheduler import periodic
from db.base import utcnow
from db.session import get_session_factory
from infra import get_storage
from infra.media_probe import extract_frame, image_size
from infra.queue.base import Job
from infra.storage.base import StorageError
from modules.template_pack.frame_service import (
    ACTIVE_BATCH_STATUSES,
    EXPIRED_BATCH_STATUSES,
    FRAME_BATCH_JOB,
    _candidates_of,
    _input_frames,
    _load_inputs,
    compose_frame_prompt,
)
from modules.template_pack.models import (
    TemplateFrameBatch,
    TemplateFrameCandidate,
)
from workers import register_handler

logger = get_logger(__name__)

#: 候选停在 submitting 超过该时长视为进程中断，交回 pending 重试；
#: 重试沿用同一幂等键，不会重复创建付费生图作业。
SUBMITTING_STALE_SEC = 120


def _as_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def _is_expired(batch: TemplateFrameBatch, now: datetime) -> bool:
    expires = _as_utc(batch.expires_at)
    return expires is not None and expires <= now


def _frame_blob_key(batch: TemplateFrameBatch, frame_slot_key: str) -> str:
    return f"template-frames/{batch.id}/{frame_slot_key}.jpg"


async def _prepare_frame_source(
    batch: TemplateFrameBatch, item: dict[str, Any]
) -> str:
    """抽帧并落到批次自己的对象 key，返回 frameStorageKey（已存在则复用）。"""
    existing = str(item.get("frameStorageKey") or "")
    if existing:
        return existing
    video_key = str(item.get("videoStorageKey") or "")
    if not video_key:
        raise RuntimeError("帧源视频缺少存储键")
    slot_key = str(item.get("frameSlotKey") or "frame")
    target_key = _frame_blob_key(batch, slot_key)
    storage = get_storage()
    video_bytes = await storage.get(video_key)
    with tempfile.TemporaryDirectory(prefix="frame-batch-") as folder:
        source = Path(folder) / "source.mp4"
        source.write_bytes(video_bytes)
        target = Path(folder) / "frame.jpg"
        frame_bytes = await _to_thread_extract(
            source, float(item.get("timeSec") or 0.0), target
        )
    await storage.put(target_key, frame_bytes, "image/jpeg")
    return target_key


async def _to_thread_extract(source: Path, time_sec: float, target: Path) -> bytes:
    import asyncio

    return await asyncio.to_thread(extract_frame, source, time_sec, target)


def _finalize_if_done(
    batch: TemplateFrameBatch,
    inputs: dict[str, Any],
    candidates: list[TemplateFrameCandidate],
) -> bool:
    if any(c.status in ("pending", "submitting", "queued", "running") for c in candidates):
        return False
    frames = inputs.get("frames")
    frame_keys = [
        str(item.get("frameSlotKey") or "")
        for item in (frames if isinstance(frames, list) else [])
        if isinstance(item, dict)
    ]
    if not frame_keys:
        batch.status = "failed"
        batch.error = "候选批次缺少帧信息"
        batch.finished_at = utcnow()
        return True
    results: list[bool] = []
    for frame_key in frame_keys:
        results.append(
            any(
                c.frame_slot_key == frame_key and c.status == "succeeded"
                for c in candidates
            )
        )
    failed = any(c.status == "failed" for c in candidates)
    if all(results):
        batch.status = "partial" if failed else "succeeded"
        batch.error = "部分候选帧生成失败，可重试失败项" if failed else ""
    else:
        batch.status = "failed"
        batch.error = "部分帧没有生成成功，请重试"
    batch.finished_at = utcnow()
    return True


async def _frame_references(
    frame_key: str, slot_key: str, item: dict[str, Any]
) -> tuple[FrameImageReference, ...]:
    """按「原帧 → 目标参考槽顺序」组参考图，并按图片内容去重。

    生图驱动（Agnes）会对参考图数组按内容去重、提示词里的 `{{Mixed N}}` 也按
    去重后的数组编号；这里先按字节去重，Mixed 编号才和实际发出去的图片一一对应。
    老批次（升级前写入的 inputs_json）只有单目标槽的三个字段，回退读它们。
    """
    targets = item.get("targets")
    if not isinstance(targets, list):
        legacy_key = str(item.get("targetSlotKey") or "")
        legacy_storage = str(item.get("targetStorageKey") or "")
        targets = (
            [
                {
                    "slotKey": legacy_key,
                    "storageKey": legacy_storage,
                    "mime": str(item.get("targetMime") or "image/png"),
                }
            ]
            if legacy_storage
            else []
        )
    storage = get_storage()
    seen: set[str] = set()
    refs: list[FrameImageReference] = []

    async def _add(ref_id: str, storage_key: str, mime: str) -> None:
        data = await storage.get(storage_key)
        if not data:
            raise RuntimeError(f"参考图内容为空：{storage_key}")
        digest = hashlib.sha256(data).hexdigest()
        if digest in seen:
            return
        seen.add(digest)
        refs.append(
            FrameImageReference(id=ref_id, storage_key=storage_key, mime_type=mime or "image/png")
        )

    await _add(f"frame:{slot_key}", frame_key, "image/jpeg")
    for index, target in enumerate(targets):
        if not isinstance(target, dict):
            continue
        target_storage = str(target.get("storageKey") or "")
        if not target_storage:
            continue
        target_key = str(target.get("slotKey") or f"target{index + 1}")
        await _add(f"ref:{target_key}", target_storage, str(target.get("mime") or "image/png"))
    return tuple(refs)


async def _fresh_candidates(
    session: AsyncSession, batch_id: str
) -> list[TemplateFrameCandidate]:
    rows = await session.scalars(
        select(TemplateFrameCandidate)
        .where(TemplateFrameCandidate.batch_id == batch_id)
        .order_by(
            TemplateFrameCandidate.frame_index, TemplateFrameCandidate.candidate_index
        )
        .execution_options(populate_existing=True)
    )
    return list(rows)


async def _reset_stale_submitting(
    session: AsyncSession, batch_id: str, now: datetime
) -> None:
    """把长时间停在 submitting 的候选交回 pending（崩溃/中断恢复）。

    条件更新要求 updated_at 早于宽限期：刚被其他实例领走并刷新过 updated_at
    的候选不会被误重置；重试沿用同一幂等键，不会重复创建付费生图作业。
    """
    cutoff = now - timedelta(seconds=SUBMITTING_STALE_SEC)
    result = await session.execute(
        update(TemplateFrameCandidate)
        .where(
            TemplateFrameCandidate.batch_id == batch_id,
            TemplateFrameCandidate.status == "submitting",
            TemplateFrameCandidate.updated_at <= cutoff,
        )
        .values(status="pending", error="", updated_at=now)
        .execution_options(synchronize_session=False)
    )
    if (cast(CursorResult[Any], result).rowcount or 0) > 0:
        await session.commit()


async def _merge_frame_inputs(
    session: AsyncSession,
    batch_id: str,
    slot_key: str,
    *,
    frame_key: str | None = None,
    prompt: str | None = None,
    job_id: str | None = None,
) -> None:
    """把抽帧 key / 包装提示词 / 新提交的作业 id 合并回批次 inputs_json。

    并发 worker 可能各自提交同一批次的不同候选：读改写前锁住批次行，避免
    后提交者拿旧快照覆盖前者的 imageJobIds（费用归属会漏算）。
    """
    locked = await session.get(
        TemplateFrameBatch,
        batch_id,
        with_for_update=True,
        populate_existing=True,
    )
    if locked is None:
        return
    inputs = _load_inputs(locked)
    frames = inputs.get("frames")
    for item in frames if isinstance(frames, list) else []:
        if not isinstance(item, dict) or str(item.get("frameSlotKey") or "") != slot_key:
            continue
        if frame_key:
            item["frameStorageKey"] = frame_key
        if prompt:
            item["prompt"] = prompt
        if job_id:
            job_ids = item.get("imageJobIds")
            if not isinstance(job_ids, list):
                job_ids = []
                item["imageJobIds"] = job_ids
            if job_id not in job_ids:
                job_ids.append(job_id)
        break
    locked.inputs_json = json.dumps(inputs, ensure_ascii=False)
    await session.commit()


async def _claim_candidate(
    session: AsyncSession, candidate_id: str, now: datetime
) -> bool:
    """原子领取候选：只有把 pending 改成 submitting 的那次调用才能提交付费生图。"""
    result = await session.execute(
        update(TemplateFrameCandidate)
        .where(
            TemplateFrameCandidate.id == candidate_id,
            TemplateFrameCandidate.status == "pending",
        )
        .values(status="submitting", updated_at=now)
        .execution_options(synchronize_session=False)
    )
    await session.commit()
    return (cast(CursorResult[Any], result).rowcount or 0) == 1


async def _fail_pending_candidate(
    session: AsyncSession, candidate_id: str, error: str
) -> None:
    """只把仍是 pending 的候选标失败，不覆盖其他 worker 已领走的 submitting/queued。"""
    await session.execute(
        update(TemplateFrameCandidate)
        .where(
            TemplateFrameCandidate.id == candidate_id,
            TemplateFrameCandidate.status == "pending",
        )
        .values(status="failed", error=error[:300], updated_at=utcnow())
        .execution_options(synchronize_session=False)
    )
    await session.commit()


async def _submit_pending(session: AsyncSession, batch: TemplateFrameBatch) -> None:
    """把批次里 pending 的候选提交为内部生图作业（失败逐候选标记）。

    每个候选先原子领取 pending→submitting 才调用付费生图提交，避免周期
    reconcile / 多实例 / 队列 worker 并发进入时同一候选被提交多次
    （2026-12-27 审查 P2-19）。提交请求带候选+轮次幂等键，进程中断重试也
    只会复用同一个内部生图作业。
    """
    inputs = _load_inputs(batch)
    frames = [item for item in (inputs.get("frames") or []) if isinstance(item, dict)]
    if batch.status == "queued":
        batch.status = "running"
        batch.started_at = batch.started_at or utcnow()
    await session.commit()
    await _reset_stale_submitting(session, batch.id, utcnow())
    candidates = await _fresh_candidates(session, batch.id)
    if not has_frame_image_generation():
        for candidate in candidates:
            if candidate.status == "pending":
                candidate.status = "failed"
                candidate.error = "生图能力未装配"
        batch.status = "failed"
        batch.error = "生图能力未装配"
        batch.finished_at = utcnow()
        await session.commit()
        return
    for item in frames:
        slot_key = str(item.get("frameSlotKey") or "")
        pending = [
            c
            for c in candidates
            if c.frame_slot_key == slot_key and c.status == "pending"
        ]
        if not pending:
            continue
        try:
            frame_key = await _prepare_frame_source(batch, item)
        except Exception as exc:  # noqa: BLE001 - 单帧失败只影响该帧候选
            logger.warning("帧候选抽帧失败 batch=%s slot=%s", batch.id, slot_key, exc_info=True)
            for candidate in pending:
                await _fail_pending_candidate(
                    session, candidate.id, f"帧提取失败：{exc}"[:300]
                )
            continue
        if item.get("frameStorageKey") != frame_key:
            item["frameStorageKey"] = frame_key
        try:
            references = await _frame_references(frame_key, slot_key, item)
        except Exception as exc:  # noqa: BLE001 - 参考图读不到只影响该帧候选
            logger.warning(
                "帧候选参考图读取失败 batch=%s slot=%s", batch.id, slot_key, exc_info=True
            )
            for candidate in pending:
                await _fail_pending_candidate(
                    session, candidate.id, f"参考图读取失败：{exc}"[:300]
                )
            continue
        if len(references) < 2:
            for candidate in pending:
                await _fail_pending_candidate(
                    session,
                    candidate.id,
                    "目标参考图与原视频帧内容重复，没有可用的替换参考图",
                )
            continue
        user_prompt = str(item.get("userPrompt") or item.get("prompt") or "")
        prompt = compose_frame_prompt(user_prompt, len(references) - 1)
        # 抽帧 key / 包装提示词先落库：其他并发 worker 读到的是同一份输入。
        await _merge_frame_inputs(
            session, batch.id, slot_key, frame_key=frame_key, prompt=prompt
        )
        for candidate in pending:
            request = FrameImageRequest(
                owner_id=batch.owner_id,
                model=batch.image_model,
                prompt=prompt,
                references=references,
                params=dict(inputs.get("imageParams") or {}),
                name="帧候选",
                idempotency_key=f"frame-candidate:{candidate.id}:{candidate.attempts}",
            )
            if not await _claim_candidate(session, candidate.id, utcnow()):
                # 已被其他 worker 领取/提交；刷新后跳过，绝不重复提交付费生图。
                await session.refresh(candidate)
                continue
            candidate.status = "submitting"
            try:
                job_id = await get_frame_image_generation().submit(request)
            except Exception as exc:  # noqa: BLE001 - 逐候选失败可重试
                logger.warning(
                    "帧候选生图提交失败 batch=%s candidate=%s",
                    batch.id,
                    candidate.id,
                    exc_info=True,
                )
                candidate.status = "failed"
                candidate.error = str(exc)[:300]
                await session.commit()
                continue
            candidate.status = "queued"
            candidate.image_job_id = job_id
            candidate.error = ""
            # 候选行只保留最近一次作业；历次尝试的作业 id 一并记进批次输入，
            # 视频任务合并截帧费用时才能把重试前的花费也算进去。
            await _merge_frame_inputs(session, batch.id, slot_key, job_id=job_id)
    await session.flush()
    candidates = await _fresh_candidates(session, batch.id)
    _finalize_if_done(batch, _load_inputs(batch), candidates)
    await session.commit()


@register_handler(FRAME_BATCH_JOB)
async def run_frame_batch(job: Job) -> None:
    batch_id = str(job.payload.get("id") or "")
    if not batch_id:
        return
    async with get_session_factory()() as session:
        batch = await session.get(TemplateFrameBatch, batch_id)
        if batch is None:
            logger.info("帧候选批次不存在，跳过 id=%s", batch_id)
            return
        if batch.status not in ACTIVE_BATCH_STATUSES:
            return
        await _submit_pending(session, batch)


async def _read_output(key: str) -> bytes | None:
    try:
        return await get_storage().get(key)
    except StorageError:
        return None


@periodic("template_pack.frame_batch.reconcile", every=5)
async def reconcile_frame_batches() -> None:
    settings = get_settings()
    async with get_session_factory()() as session:
        batches = list(
            await session.scalars(
                select(TemplateFrameBatch).where(
                    TemplateFrameBatch.status.in_(ACTIVE_BATCH_STATUSES)
                )
            )
        )
        now = utcnow()
        for batch in batches:
            if _is_expired(batch, now):
                continue
            candidates = await _candidates_of(session, batch.id)
            if batch.status == "queued" or any(
                c.status in ("pending", "submitting") for c in candidates
            ):
                await _submit_pending(session, batch)
                refreshed = await session.get(TemplateFrameBatch, batch.id)
                if refreshed is None:
                    continue
                batch = refreshed
                candidates = await _candidates_of(session, batch.id)
            if batch.status not in ACTIVE_BATCH_STATUSES:
                continue
            inputs = _load_inputs(batch)
            if not has_frame_image_generation():
                for candidate in candidates:
                    if candidate.status in ("pending", "queued", "running"):
                        candidate.status = "failed"
                        candidate.error = "生图能力未装配"
                batch.status = "failed"
                batch.error = "生图能力未装配"
                batch.finished_at = now
                await session.commit()
                continue
            for candidate in candidates:
                if candidate.status not in ("queued", "running"):
                    continue
                status = (
                    await get_frame_image_generation().status(candidate.image_job_id)
                    if candidate.image_job_id
                    else None
                )
                if status is not None and status.status == "succeeded":
                    key = status.output_key or ""
                    data = await _read_output(key) if key else None
                    if not key or data is None:
                        candidate.status = "failed"
                        candidate.error = "候选帧文件丢失"
                        continue
                    candidate.status = "succeeded"
                    candidate.storage_key = key
                    candidate.mime_type = status.mime_type or "image/png"
                    candidate.size_bytes = len(data)
                    try:
                        width, height = image_size(data)
                        candidate.width = width
                        candidate.height = height
                    except Exception:  # noqa: BLE001 - 尺寸只是展示信息
                        candidate.width = 0
                        candidate.height = 0
                    candidate.error = ""
                    continue
                if status is not None and status.status == "failed":
                    candidate.status = "failed"
                    candidate.error = (status.error or "生成失败")[:300]
                    continue
                if status is not None and status.status in ("queued", "running"):
                    candidate.status = status.status
                elif candidate.image_job_id is None:
                    candidate.status = "failed"
                    candidate.error = "生图作业未提交"
                    continue
                updated = _as_utc(candidate.updated_at) or now
                elapsed = (now - updated).total_seconds()
                if elapsed > settings.template_frame_candidate_timeout_sec:
                    candidate.status = "failed"
                    candidate.error = "生成超时"
            await session.flush()
            _finalize_if_done(batch, inputs, candidates)
            await session.commit()


async def _delete_key(key: str) -> None:
    if not key or key.startswith(("http://", "https://")):
        return
    try:
        await get_storage().delete(key)
    except Exception:  # noqa: BLE001 - 清理失败留待下轮/人工
        logger.warning("回收帧候选文件失败 key=%s", key, exc_info=True)


@periodic("template_pack.frame_batch.reclaim", every=900, leader_only=True)
async def reclaim_frame_batches() -> None:
    now = utcnow()
    async with get_session_factory()() as session:
        batches = list(
            await session.scalars(
                select(TemplateFrameBatch).where(
                    TemplateFrameBatch.status.notin_(EXPIRED_BATCH_STATUSES)
                )
            )
        )
        for batch in batches:
            if not _is_expired(batch, now):
                continue
            candidates = await _candidates_of(session, batch.id)
            for candidate in candidates:
                if candidate.storage_key:
                    await _delete_key(candidate.storage_key)
                    candidate.storage_key = ""
                if candidate.image_job_id and has_frame_image_generation():
                    try:
                        await get_frame_image_generation().purge_output(candidate.image_job_id)
                    except Exception:  # noqa: BLE001
                        logger.warning(
                            "回收帧候选生图输出失败 job=%s", candidate.image_job_id
                        )
            for item in _input_frames(batch):
                frame_key = str(item.get("frameStorageKey") or "")
                await _delete_key(frame_key)
            batch.status = "expired"
            batch.finished_at = batch.finished_at or now
            await session.commit()

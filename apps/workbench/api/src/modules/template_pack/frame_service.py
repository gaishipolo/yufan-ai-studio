"""模板帧候选批次服务：创建、读取、选择、重试、丢弃、候选图流、引用解析。"""

from __future__ import annotations

import json
import logging
import uuid
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime, timedelta
from pathlib import PurePosixPath
from typing import Any, cast

from sqlalchemy import func, select, update
from sqlalchemy.engine import CursorResult
from sqlalchemy.ext.asyncio import AsyncSession

from core.config import get_settings
from core.context import CurrentUser
from core.exceptions import (
    BadRequest,
    Conflict,
    Forbidden,
    NotFound,
    RateLimited,
)
from core.ports.frame_candidates import FrameReferenceInfo
from core.ports.frame_image_generation import (
    get_frame_image_generation,
    has_frame_image_generation,
)
from core.ports.library_lookup import (
    LibraryAssetKind,
    LibraryAssetRef,
    LibraryAssetState,
    get_library_lookup,
)
from core.template_spec import TemplateSpec, ordered_slots
from db.base import utcnow
from infra import get_queue, get_storage
from infra.queue.base import Job
from infra.storage.base import StorageError
from modules.template_pack.frame_schema import (
    FrameBatchFrameOut,
    FrameBatchIn,
    FrameBatchOut,
    FrameBatchRetryIn,
    FrameBatchSelectIn,
    FrameCandidateOut,
)
from modules.template_pack.models import (
    TemplateFrameBatch,
    TemplateFrameCandidate,
    TemplateSpecVersion,
)
from modules.template_pack.models import (
    TemplateSpec as SpecRow,
)
from modules.template_pack.spec_catalog import image_model_catalog
from modules.template_pack.spec_service import spec_of_version

logger = logging.getLogger(__name__)

FRAME_BATCH_JOB = "template_pack.frame_batch"
ACTIVE_BATCH_STATUSES = ("queued", "running")
TERMINAL_BATCH_STATUSES = ("succeeded", "partial", "failed")
EXPIRED_BATCH_STATUSES = ("expired", "discarded")

_IMAGE_MIME_BY_SUFFIX = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
}
_ACCEPTED_IMAGE_MIMES = frozenset(_IMAGE_MIME_BY_SUFFIX.values())


def _aware(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def _is_expired(batch: TemplateFrameBatch, now: datetime | None = None) -> bool:
    expires = _aware(batch.expires_at)
    return expires is not None and expires <= (now or utcnow())


def compose_frame_prompt(prompt: str, ref_count: int = 1) -> str:
    """候选生图的固定包装：Mixed 1 = 原视频帧，Mixed 2..N+1 = 用户参考图（按传入顺序）。

    参考图数量必须与最终传给生图模型的图片数一致（去重后）：提示词里的 Mixed N
    按顺序映射到图片数组，数量对不上就会报「引用了不存在的素材」或图号错位。
    """
    count = max(1, int(ref_count))
    if count == 1:
        refs = "{{Mixed 2}} 是替换元素参考图。"
    else:
        numbers = "、".join(f"{{{{Mixed {i}}}}}" for i in range(2, count + 2))
        refs = f"{numbers} 是替换元素参考图（按编号顺序对应）。"
    return (
        "{{Mixed 1}} 是待编辑的原视频画面帧，"
        + refs
        + "保持 {{Mixed 1}} 的构图、风格、光影与其他内容不变，仅按以下要求替换对应元素："
        + prompt
    )


def _parse_ratio(text: str) -> float | None:
    cleaned = str(text).strip().lower().replace("：", ":")
    if ":" in cleaned:
        parts = cleaned.split(":", 1)
    elif "x" in cleaned:
        parts = cleaned.split("x", 1)
    else:
        return None
    try:
        width = float(parts[0])
        height = float(parts[1])
    except (TypeError, ValueError):
        return None
    if width <= 0 or height <= 0:
        return None
    return width / height


def frame_image_params(model: Any, width: int, height: int) -> dict[str, Any]:
    """从生图模型 `param_schema` 里按视频宽高比挑最接近的 aspectRatio / size 选项。"""
    if width <= 0 or height <= 0 or model is None:
        return {}
    schema = dict(getattr(model, "param_schema", {}) or {})
    target = width / height
    for key in ("aspectRatio", "size"):
        field = schema.get(key)
        if not isinstance(field, dict) or field.get("type") != "enum":
            continue
        options = field.get("options") or []
        if not isinstance(options, (list, tuple)):
            continue
        best: tuple[float, str] | None = None
        for option in options:
            ratio = _parse_ratio(str(option))
            if ratio is None or ratio <= 0:
                continue
            score = abs(ratio - target)
            if best is None or score < best[0]:
                best = (score, str(option))
        if best is not None:
            return {key: best[1]}
    return {}


def _target_mime(ref: LibraryAssetRef) -> str:
    declared = (ref.mime_type or "").strip().lower()
    if declared in _ACCEPTED_IMAGE_MIMES:
        return declared
    mime = _IMAGE_MIME_BY_SUFFIX.get(PurePosixPath(ref.storage_key).suffix.lower(), "")
    if not mime:
        raise BadRequest(
            f"参考图 {ref.name or ref.id} 的格式不受支持，请换 png / jpeg / webp 的图"
        )
    return mime


def _load_inputs(batch: TemplateFrameBatch) -> dict[str, Any]:
    try:
        data = json.loads(batch.inputs_json or "{}")
    except (TypeError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _load_selections(batch: TemplateFrameBatch) -> dict[str, str]:
    try:
        data = json.loads(batch.selections_json or "{}")
    except (TypeError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {str(k): str(v) for k, v in data.items() if isinstance(k, str) and isinstance(v, str)}


def _input_frames(batch: TemplateFrameBatch) -> list[dict[str, Any]]:
    inputs = _load_inputs(batch)
    frames = inputs.get("frames")
    if not isinstance(frames, list):
        return []
    return [item for item in frames if isinstance(item, dict)]


def frame_target_slot_keys(item: Mapping[str, Any]) -> list[str]:
    """帧条目里的目标参考图槽列表（新数据 targetSlotKeys，老批次回退单槽 targetSlotKey）。"""
    raw = item.get("targetSlotKeys")
    if isinstance(raw, list):
        return [str(value) for value in raw if str(value)]
    single = str(item.get("targetSlotKey") or "")
    return [single] if single else []


def _candidate_out(candidate: TemplateFrameCandidate) -> FrameCandidateOut:
    return FrameCandidateOut(
        id=candidate.id,
        frame_slot_key=candidate.frame_slot_key,
        frame_index=candidate.frame_index,
        candidate_index=candidate.candidate_index,
        status=candidate.status,
        image_job_id=candidate.image_job_id,
        mime_type=candidate.mime_type or "",
        size_bytes=candidate.size_bytes,
        width=candidate.width,
        height=candidate.height,
        error=candidate.error or "",
        attempts=candidate.attempts,
        created_at=candidate.created_at,
        updated_at=candidate.updated_at,
    )


def _batch_out(
    batch: TemplateFrameBatch, candidates: Sequence[TemplateFrameCandidate]
) -> FrameBatchOut:
    frames_meta = _input_frames(batch)
    by_slot: dict[str, list[TemplateFrameCandidate]] = {}
    for candidate in sorted(candidates, key=lambda c: (c.candidate_index, c.id)):
        by_slot.setdefault(candidate.frame_slot_key, []).append(candidate)
    frames: list[FrameBatchFrameOut] = []
    for item in frames_meta:
        slot_key = str(item.get("frameSlotKey") or "")
        if not slot_key:
            continue
        frames.append(
            FrameBatchFrameOut(
                frame_slot_key=slot_key,
                frame_index=int(item.get("frameIndex") or 0),
                time_sec=float(item.get("timeSec") or 0),
                target_slot_keys=frame_target_slot_keys(item),
                prompt=str(item.get("userPrompt") or item.get("prompt") or ""),
                candidates=[_candidate_out(c) for c in by_slot.get(slot_key, [])],
            )
        )
    return FrameBatchOut(
        id=batch.id,
        spec_key=batch.spec_key,
        spec_version=batch.spec_version,
        status=batch.status,
        image_model=batch.image_model,
        candidate_count=batch.candidate_count,
        owner_id=batch.owner_id,
        error=batch.error or "",
        selections=_load_selections(batch),
        frames=frames,
        created_at=batch.created_at,
        started_at=batch.started_at,
        finished_at=batch.finished_at,
        expires_at=batch.expires_at,
    )


async def _candidates_of(
    session: AsyncSession, batch_id: str
) -> list[TemplateFrameCandidate]:
    rows = await session.scalars(
        select(TemplateFrameCandidate)
        .where(TemplateFrameCandidate.batch_id == batch_id)
        .order_by(TemplateFrameCandidate.frame_index, TemplateFrameCandidate.candidate_index)
    )
    return list(rows)


async def _batch_out_of(session: AsyncSession, batch: TemplateFrameBatch) -> FrameBatchOut:
    return _batch_out(batch, await _candidates_of(session, batch.id))


async def _spec_context(
    session: AsyncSession, actor: CurrentUser, key: str, version: int | None = None
) -> tuple[SpecRow, TemplateSpecVersion, TemplateSpec]:
    head = await session.scalar(
        select(SpecRow).where(SpecRow.spec_key == key, SpecRow.deleted_at.is_(None))
    )
    if head is None:
        raise NotFound(f"配置不存在：{key}")
    if head.status != "published" and head.owner_id != actor.id:
        raise NotFound(f"配置不存在：{key}")
    if head.status == "disabled":
        raise Conflict(f"配置 {key} 已停用，不能生成候选帧")
    version_no = version or head.current_version
    if version_no <= 0:
        raise Conflict(f"配置 {key} 还没有发布版本")
    row = await session.scalar(
        select(TemplateSpecVersion).where(
            TemplateSpecVersion.spec_id == head.id,
            TemplateSpecVersion.version == version_no,
        )
    )
    if row is None:
        raise NotFound(f"配置 {key} 没有第 {version_no} 版")
    spec = await spec_of_version(session, head, row, model=row.model)
    return head, row, spec


async def _owned_batch(
    session: AsyncSession, actor: CurrentUser, key: str, batch_id: str
) -> TemplateFrameBatch:
    batch = await session.get(TemplateFrameBatch, batch_id)
    if batch is None or batch.owner_id != actor.id or batch.spec_key != key:
        raise NotFound("候选批次不存在")
    return batch


async def _count_active_batches(session: AsyncSession, owner_id: str) -> int:
    count = await session.scalar(
        select(func.count())
        .select_from(TemplateFrameBatch)
        .where(
            TemplateFrameBatch.owner_id == owner_id,
            TemplateFrameBatch.status.in_(ACTIVE_BATCH_STATUSES),
        )
    )
    return int(count or 0)


async def _enqueue(
    batch_id: str, *, retry: bool = False
) -> bool:
    key = f"template_frame_batch:{batch_id}"
    if retry:
        key = f"{key}:retry:{uuid.uuid4().hex}"
    try:
        await get_queue().enqueue(
            Job(
                name=FRAME_BATCH_JOB,
                payload={"id": batch_id},
                idempotency_key=key,
                max_attempts=1,
                timeout_sec=120,
            )
        )
        return True
    except Exception:  # noqa: BLE001 - 入队失败要让批次显式失败
        logger.exception("帧候选批次入队失败 batch=%s", batch_id)
        return False


def _target_missing_message(label: str) -> str:
    return f"请先为参考图槽位「{label}」选择素材再生成候选帧"


async def create_batch(
    session: AsyncSession, actor: CurrentUser, key: str, payload: FrameBatchIn
) -> FrameBatchOut:
    settings = get_settings()
    head, row, spec = await _spec_context(session, actor, key, payload.version)
    frame_slots = [slot for slot in ordered_slots(spec) if slot.frame is not None]
    if not frame_slots:
        raise BadRequest("该模板不含帧插槽")
    by_key = {slot.key: slot for slot in spec.slots}
    target_ids: dict[str, str] = {}
    video_ids: list[str] = []
    for slot in frame_slots:
        frame = slot.frame
        if frame is None:  # pragma: no cover - frame_slots 已过滤
            continue
        for target_key in frame.target_slot_keys:
            target_slot = by_key.get(target_key)
            if target_slot is None:  # pragma: no cover - 已发布模板由 gate 保证
                raise BadRequest(f"帧插槽「{slot.key}」的目标参考图槽位无效")
            label = target_slot.label.strip() or target_slot.key
            ids = [
                str(item).strip()
                for item in payload.slot_values.get(target_slot.key, [])
                if str(item).strip()
            ]
            if not ids:
                raise BadRequest(_target_missing_message(label))
            if len(ids) != 1:
                raise BadRequest(f"参考图槽位「{label}」只能选择 1 张素材")
            target_ids[target_slot.key] = ids[0]
        video_slot = by_key.get(frame.video_slot_key)
        if video_slot is None or not video_slot.asset_id:  # pragma: no cover - gate 保证
            raise BadRequest(f"帧插槽「{slot.key}」的原视频槽位不存在或不是固定视频")
        video_ids.append(video_slot.asset_id)
    all_ids = sorted(set(video_ids) | set(target_ids.values()))
    lookup = get_library_lookup()
    refs = await lookup.get_many(session, all_ids)
    missing = [item for item in all_ids if item not in refs]
    if missing:
        raise BadRequest(f"参考素材不存在或已被删除：{'、'.join(missing)}")
    readable = await lookup.readable_ids(session, actor, all_ids)
    denied = [item for item in all_ids if item not in readable]
    if denied:
        raise Forbidden(f"无权限使用这些参考素材：{'、'.join(denied)}")
    for asset_id in all_ids:
        if refs[asset_id].state is not LibraryAssetState.ACTIVE:
            raise BadRequest(
                f"参考素材 {refs[asset_id].name or asset_id} 不可用（在回收站或尚未采纳的草稿里）"
            )
    for asset_id in sorted(set(video_ids)):
        ref = refs[asset_id]
        if ref.kind is not LibraryAssetKind.VIDEO or not ref.storage_key:
            raise BadRequest(f"参考视频不可用：{ref.name or asset_id}")
    target_mimes = {
        slot_key: _target_mime(refs[asset_id])
        for slot_key, asset_id in target_ids.items()
    }
    image_model = image_model_catalog().get(row.frame_image_model or "")
    if image_model is None:
        raise BadRequest("帧生图模型未选择或不可用")
    # 生图接口的参考图张数是按所选模型走的：原视频帧占第 1 张，后面每个目标参考图槽
    # 再占一张。这里按模型自己声明的上限校验，不能只按 Agnes 的 4 张写死。
    max_references = max(0, int(getattr(image_model, "max_references", 0) or 0))
    for slot in frame_slots:
        frame = slot.frame
        if frame is None:  # pragma: no cover - frame_slots 已过滤
            continue
        needed = 1 + len(frame.target_slot_keys)
        if needed > max_references:
            label = slot.label.strip() or slot.key
            raise BadRequest(
                f"帧插槽「{label}」需要 {needed} 张参考图"
                f"（原视频帧 + {len(frame.target_slot_keys)} 个目标参考图槽），"
                f"当前帧生图模型最多接受 {max_references} 张，"
                "请减少目标参考图槽或更换帧生图模型"
            )
    limit = settings.template_frame_max_active_batches_per_user
    if limit > 0 and await _count_active_batches(session, actor.id) >= limit:
        raise RateLimited(
            f"你已有 {limit} 个候选帧批次在排队或生成中：等其中一个完成或丢弃后再试"
        )
    frames_payload: list[dict[str, Any]] = []
    now = utcnow()
    for index, slot in enumerate(frame_slots):
        frame = slot.frame
        if frame is None:  # pragma: no cover
            continue
        video_slot = by_key[frame.video_slot_key]
        video_id = video_slot.asset_id or ""
        video_ref = refs[video_id]
        if video_ref.duration_ms and frame.time_sec > video_ref.duration_ms / 1000 + 0.05:
            label = slot.label.strip() or slot.key
            raise BadRequest(
                f"帧插槽「{label}」的时间点 {frame.time_sec:g} 秒"
                f"超出参考视频时长 {video_ref.duration_ms / 1000:g} 秒"
            )
        target_keys = list(frame.target_slot_keys)
        targets = [
            {
                "slotKey": target_key,
                "assetId": target_ids[target_key],
                "storageKey": refs[target_ids[target_key]].storage_key or "",
                "mime": target_mimes[target_key],
            }
            for target_key in target_keys
        ]
        frames_payload.append(
            {
                "frameSlotKey": slot.key,
                "frameIndex": index,
                "videoAssetId": video_id,
                "videoStorageKey": video_ref.storage_key,
                "timeSec": frame.time_sec,
                "targetSlotKeys": target_keys,
                "targets": targets,
                "prompt": compose_frame_prompt(frame.prompt, len(target_keys)),
                "userPrompt": frame.prompt,
            }
        )
    first_video_ref = refs[video_ids[0]]
    image_params = frame_image_params(
        image_model, first_video_ref.width, first_video_ref.height
    )
    inputs = {
        "specKey": head.spec_key,
        "specVersion": row.version,
        "imageModel": row.frame_image_model,
        "candidateCount": row.frame_candidate_count,
        "imageParams": image_params,
        "frames": frames_payload,
        "referenceAssetIds": all_ids,
    }
    batch = TemplateFrameBatch(
        owner_id=actor.id,
        spec_key=head.spec_key,
        spec_version=row.version,
        status="queued",
        image_model=row.frame_image_model,
        candidate_count=row.frame_candidate_count,
        inputs_json=json.dumps(inputs, ensure_ascii=False),
        selections_json="",
        error="",
        expires_at=now + timedelta(seconds=settings.template_frame_batch_ttl_sec),
    )
    session.add(batch)
    await session.flush()
    candidates: list[TemplateFrameCandidate] = []
    for frame_item in frames_payload:
        for candidate_index in range(row.frame_candidate_count):
            candidate = TemplateFrameCandidate(
                batch_id=batch.id,
                frame_slot_key=str(frame_item["frameSlotKey"]),
                frame_index=int(frame_item["frameIndex"]),
                candidate_index=candidate_index,
                status="pending",
                attempts=0,
            )
            session.add(candidate)
            candidates.append(candidate)
    await session.commit()
    if not await _enqueue(batch.id):
        batch.status = "failed"
        batch.error = "任务入队失败，请重试"
        batch.finished_at = utcnow()
        await session.commit()
    await session.refresh(batch)
    return _batch_out(batch, candidates)


async def list_batches(
    session: AsyncSession,
    actor: CurrentUser,
    key: str,
    *,
    version: int | None = None,
) -> list[FrameBatchOut]:
    head = await session.scalar(
        select(SpecRow).where(SpecRow.spec_key == key, SpecRow.deleted_at.is_(None))
    )
    if head is None:
        raise NotFound(f"配置不存在：{key}")
    if head.status != "published" and head.owner_id != actor.id:
        raise NotFound(f"配置不存在：{key}")
    stmt = select(TemplateFrameBatch).where(
        TemplateFrameBatch.owner_id == actor.id,
        TemplateFrameBatch.spec_key == key,
        TemplateFrameBatch.status.notin_(EXPIRED_BATCH_STATUSES),
    )
    if version is not None:
        stmt = stmt.where(TemplateFrameBatch.spec_version == version)
    rows = list(
        await session.scalars(
            stmt.order_by(TemplateFrameBatch.created_at.desc(), TemplateFrameBatch.id.desc())
        )
    )
    now = utcnow()
    rows = [row for row in rows if not _is_expired(row, now)][:20]
    out: list[FrameBatchOut] = []
    for batch in rows:
        out.append(await _batch_out_of(session, batch))
    return out


async def get_batch(
    session: AsyncSession, actor: CurrentUser, key: str, batch_id: str
) -> FrameBatchOut:
    batch = await _owned_batch(session, actor, key, batch_id)
    return await _batch_out_of(session, batch)


async def select_candidates(
    session: AsyncSession,
    actor: CurrentUser,
    key: str,
    batch_id: str,
    payload: FrameBatchSelectIn,
) -> FrameBatchOut:
    batch = await _owned_batch(session, actor, key, batch_id)
    if batch.status in EXPIRED_BATCH_STATUSES or _is_expired(batch):
        raise BadRequest("候选批次已过期或已丢弃")
    frames_meta = _input_frames(batch)
    frame_keys = {str(item.get("frameSlotKey") or "") for item in frames_meta}
    candidates = await _candidates_of(session, batch_id)
    by_id = {candidate.id: candidate for candidate in candidates}
    for slot_key, candidate_id in payload.selections.items():
        if slot_key not in frame_keys:
            raise BadRequest(f"未知帧槽位：{slot_key}")
        candidate = by_id.get(candidate_id)
        if candidate is None or candidate.frame_slot_key != slot_key:
            raise BadRequest(f"候选帧不存在或不属于帧槽位「{slot_key}」：{candidate_id}")
        if candidate.status != "succeeded":
            raise BadRequest(f"候选帧尚未生成成功：{candidate_id}")
    batch.selections_json = json.dumps(dict(payload.selections), ensure_ascii=False)
    await session.commit()
    await session.refresh(batch)
    return await _batch_out_of(session, batch)


async def retry_batch(
    session: AsyncSession,
    actor: CurrentUser,
    key: str,
    batch_id: str,
    payload: FrameBatchRetryIn,
) -> FrameBatchOut:
    settings = get_settings()
    batch = await _owned_batch(session, actor, key, batch_id)
    if batch.status in EXPIRED_BATCH_STATUSES or _is_expired(batch):
        raise BadRequest("候选批次已过期或已丢弃")
    if batch.status not in ("partial", "failed"):
        raise BadRequest("只有部分失败或失败的批次可以重试")
    candidates = await _candidates_of(session, batch_id)
    if payload.candidate_ids:
        wanted = set(payload.candidate_ids)
        known = {candidate.id for candidate in candidates}
        unknown = sorted(wanted - known)
        if unknown:
            raise BadRequest(f"候选帧不存在或不属于该批次：{'、'.join(unknown)}")
        targets = [candidate for candidate in candidates if candidate.id in wanted]
        for candidate in targets:
            if candidate.status != "failed":
                raise BadRequest(f"只能重试失败的候选帧：{candidate.id}")
    else:
        targets = [candidate for candidate in candidates if candidate.status == "failed"]
    if not targets:
        raise BadRequest("没有可重试的失败候选")
    max_retries = settings.template_frame_max_retries
    for candidate in targets:
        if candidate.attempts >= max_retries:
            raise BadRequest(f"候选帧重试次数已达上限（{max_retries} 次）：{candidate.id}")
    for candidate in targets:
        candidate.status = "pending"
        candidate.error = ""
        candidate.image_job_id = None
        candidate.attempts += 1
    batch.status = "running"
    batch.error = ""
    batch.finished_at = None
    if batch.started_at is None:
        batch.started_at = utcnow()
    await session.commit()
    if not await _enqueue(batch.id, retry=True):
        batch.status = "failed"
        batch.error = "任务入队失败，请重试"
        await session.commit()
    await session.refresh(batch)
    return await _batch_out_of(session, batch)


async def _delete_blob(key: str) -> None:
    if not key or key.startswith(("http://", "https://")):
        return
    try:
        await get_storage().delete(key)
    except Exception:  # noqa: BLE001 - 清理失败由周期回收重试
        logger.warning("删除帧候选 blob 失败 key=%s", key, exc_info=True)


async def discard_batch(
    session: AsyncSession, actor: CurrentUser, key: str, batch_id: str
) -> None:
    batch = await _owned_batch(session, actor, key, batch_id)
    candidates = await _candidates_of(session, batch_id)
    for candidate in candidates:
        if candidate.image_job_id and has_frame_image_generation():
            try:
                await get_frame_image_generation().purge_output(candidate.image_job_id)
            except Exception:  # noqa: BLE001
                logger.warning("清理帧候选生图输出失败 job=%s", candidate.image_job_id)
        await _delete_blob(candidate.storage_key)
        candidate.storage_key = ""
    for item in _input_frames(batch):
        frame_key = str(item.get("frameStorageKey") or "")
        await _delete_blob(frame_key)
    batch.status = "discarded"
    batch.finished_at = batch.finished_at or utcnow()
    await session.commit()


async def candidate_image(
    session: AsyncSession,
    actor: CurrentUser,
    key: str,
    batch_id: str,
    candidate_id: str,
) -> tuple[bytes, str]:
    batch = await _owned_batch(session, actor, key, batch_id)
    if batch.status in EXPIRED_BATCH_STATUSES or _is_expired(batch):
        raise NotFound("候选帧已失效")
    candidate = await session.get(TemplateFrameCandidate, candidate_id)
    if (
        candidate is None
        or candidate.batch_id != batch.id
        or candidate.status != "succeeded"
        or not candidate.storage_key
    ):
        raise NotFound("候选帧不存在或尚未生成成功")
    try:
        data = await get_storage().get(candidate.storage_key)
    except StorageError as exc:
        raise NotFound("候选帧文件已不存在") from exc
    return data, candidate.mime_type or "image/png"


class SpecFrameReferenceResolver:
    """`FrameReferenceResolver` 的 template_pack 实现（任务/编译校验候选帧）。"""

    async def resolve(
        self, session: AsyncSession, actor_id: str, ids: Sequence[str]
    ) -> Mapping[str, FrameReferenceInfo]:
        del actor_id
        wanted = [item for item in dict.fromkeys(ids) if item]
        if not wanted:
            return {}
        rows = await session.execute(
            select(TemplateFrameCandidate, TemplateFrameBatch)
            .join(TemplateFrameBatch, TemplateFrameBatch.id == TemplateFrameCandidate.batch_id)
            .where(TemplateFrameCandidate.id.in_(wanted))
        )
        out: dict[str, FrameReferenceInfo] = {}
        for candidate, batch in rows.all():
            out[candidate.id] = FrameReferenceInfo(
                id=candidate.id,
                owner_id=batch.owner_id,
                template_key=batch.spec_key,
                template_version=batch.spec_version,
                frame_slot_key=candidate.frame_slot_key,
                storage_key=candidate.storage_key,
                mime_type=candidate.mime_type or "image/png",
                size_bytes=candidate.size_bytes,
                status=candidate.status,
                batch_status=batch.status,
                expires_at=batch.expires_at,
                batch_id=batch.id,
            )
        return out

    async def claim_batch_costs(
        self, session: AsyncSession, batch_ids: Sequence[str], task_id: str
    ) -> set[str]:
        """把尚未归属的批次的生图费用归给 task_id；并发下只有一个任务能认领成功。"""
        claimed: set[str] = set()
        for batch_id in dict.fromkeys(item for item in batch_ids if item):
            result = cast(
                CursorResult[Any],
                await session.execute(
                    update(TemplateFrameBatch)
                    .where(
                        TemplateFrameBatch.id == batch_id,
                        TemplateFrameBatch.cost_task_id.is_(None),
                    )
                    .values(cost_task_id=task_id)
                ),
            )
            if result.rowcount:
                claimed.add(batch_id)
        return claimed

    async def cost_image_job_ids_by_task(
        self, session: AsyncSession, task_ids: Sequence[str]
    ) -> Mapping[str, tuple[str, ...]]:
        """已归给这些视频任务的截帧批次 → 整批候选的生图作业 id。"""
        wanted = [item for item in dict.fromkeys(task_ids) if item]
        if not wanted:
            return {}
        batches = list(
            (
                await session.scalars(
                    select(TemplateFrameBatch).where(
                        TemplateFrameBatch.cost_task_id.in_(wanted)
                    )
                )
            ).all()
        )
        if not batches:
            return {}
        candidates = list(
            (
                await session.scalars(
                    select(TemplateFrameCandidate).where(
                        TemplateFrameCandidate.batch_id.in_([b.id for b in batches])
                    )
                )
            ).all()
        )
        jobs_by_batch: dict[str, list[str]] = {}
        for candidate in candidates:
            if candidate.image_job_id:
                jobs_by_batch.setdefault(candidate.batch_id, []).append(
                    candidate.image_job_id
                )
        for batch in batches:
            # 候选行只记最近一次作业；历次失败的尝试 id 记在 inputs_json 里，一并计入。
            for item in _input_frames(batch):
                raw = item.get("imageJobIds")
                if isinstance(raw, list):
                    jobs_by_batch.setdefault(batch.id, []).extend(
                        str(job_id) for job_id in raw if isinstance(job_id, str) and job_id
                    )
        out: dict[str, list[str]] = {}
        for batch in batches:
            task_id = batch.cost_task_id or ""
            if task_id:
                out.setdefault(task_id, []).extend(jobs_by_batch.get(batch.id, []))
        return {task_id: tuple(dict.fromkeys(ids)) for task_id, ids in out.items()}

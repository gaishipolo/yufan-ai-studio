"""模板帧候选的内部生图作业：复用 image 作业/框架，但不进素材库、不进生图历史。

`purpose='frame_candidate'` 的 `ImageJob` 走同一条 image pipeline（模型校验、通道、
落盘、计费、用量），区别只在出口：
- `archive_request` 对非 `user` 返回 None → runner 不把产物送进草稿箱/素材库；
- `list_jobs` / `delete_jobs` / `retry` 只认 `purpose='user'`；
- 模板使用次数（`read_template_counts`）只算 `user`；用量看板不过滤（候选计入用量）。
"""

from __future__ import annotations

from pathlib import PurePosixPath
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from core.exceptions import BadRequest
from core.logging import get_logger
from core.param_schema import resolve_params
from core.ports.frame_image_generation import (
    FrameImageJobStatus,
    FrameImageRequest,
)
from db.session import get_session_factory
from generation.runner import get_runner
from generation.spec import STATUS_QUEUED, STATUS_SUCCEEDED
from infra import get_model_router, get_storage
from infra.ai.base import Capability
from modules.image.models import ImageJob, dumps_params, dumps_references
from modules.image.pipeline import KIND_IMAGE, MAX_REFERENCE_BYTES
from modules.image.reference_fit import ensure_reference_within_limit

logger = get_logger(__name__)

PURPOSE_FRAME_CANDIDATE = "frame_candidate"

_MIME_BY_SUFFIX = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
}


class InternalImageGeneration:
    """`FrameImageGeneration` 的 image 模块实现。"""

    async def submit(self, request: FrameImageRequest) -> str:
        router = get_model_router()
        spec = router.resolve(request.model)
        if spec is None:
            raise BadRequest(f"帧生图模型不存在或未启用：{request.model}")
        if spec.capability is not Capability.IMAGE:
            raise BadRequest(f"模型 {request.model!r} 不是生图模型")
        if spec.internal or spec.placeholder:
            raise BadRequest(f"模型 {request.model!r} 不能用于帧候选生图")
        # 供应商未接入时在这里就暴露（与普通生图受理同一口径）。
        router.provider_for(spec.id)
        params = resolve_params(spec.id, spec.param_schema or {}, dict(request.params))
        size = str(params.get("size") or "1024x1024")
        extra = {key: value for key, value in params.items() if key not in ("size", "count")}
        references: list[dict[str, str]] = []
        for item in request.references:
            if not item.storage_key:
                raise BadRequest("帧候选参考图缺少存储键")
            mime = item.mime_type or _MIME_BY_SUFFIX.get(
                PurePosixPath(item.storage_key).suffix.lower(), ""
            )
            # 与用户生图同口径：>6MB 的参考图在受理期自动压缩成派生副本，
            # 不在 worker 里才因「参考素材超过 6MB」失败（2026-12-30 生产实测）。
            storage_key, mime = await ensure_reference_within_limit(
                item.storage_key, mime, limit=MAX_REFERENCE_BYTES
            )
            references.append(
                {
                    "assetId": item.id,
                    "storageKey": storage_key,
                    "mimeType": mime,
                }
            )
        idempotency_key = (request.idempotency_key or "").strip()[:64] or None
        job = ImageJob(
            name=(request.name or "帧候选")[:200],
            prompt=request.prompt,
            purpose=PURPOSE_FRAME_CANDIDATE,
            size=size,
            count=1,
            params_json=dumps_params(extra),
            reference_json=dumps_references(references),
            text_json="",
            status=STATUS_QUEUED,
            model=spec.label,
            model_id=spec.id,
            owner_id=request.owner_id,
            idempotency_key=idempotency_key,
        )

        async def _existing_id(session: Any) -> str | None:
            if not idempotency_key:
                return None
            return await session.scalar(
                select(ImageJob.id).where(
                    ImageJob.owner_id == request.owner_id,
                    ImageJob.purpose == PURPOSE_FRAME_CANDIDATE,
                    ImageJob.idempotency_key == idempotency_key,
                )
            )

        async with get_session_factory()() as session:
            existing = await _existing_id(session)
            if existing is not None:
                # 并发/重试命中同一候选同一次尝试：复用原作业，不重复落库计费。
                return existing
            session.add(job)
            try:
                await session.commit()
            except IntegrityError:
                await session.rollback()
                raced = await _existing_id(session)
                if raced is not None:
                    return raced
                raise
            job_id = job.id
        try:
            await get_runner().dispatch(KIND_IMAGE, job_id)
        except Exception:  # noqa: BLE001 - 已落库，巡检会补投（与普通生图一致）
            logger.exception("帧候选生图入队失败，等待巡检补投 id=%s", job_id)
        return job_id

    async def status(self, job_id: str) -> FrameImageJobStatus | None:
        async with get_session_factory()() as session:
            job = await session.get(ImageJob, job_id)
            if job is None or job.purpose != PURPOSE_FRAME_CANDIDATE:
                return None
            output_key = (
                job.output_url
                if job.status == STATUS_SUCCEEDED and job.output_url
                else None
            )
            mime = (
                _MIME_BY_SUFFIX.get(PurePosixPath(output_key).suffix.lower(), "image/png")
                if output_key
                else ""
            )
            return FrameImageJobStatus(
                status=job.status,
                output_key=output_key,
                mime_type=mime,
                error=job.error_message or "",
            )

    async def purge_output(self, job_id: str) -> None:
        async with get_session_factory()() as session:
            job = await session.get(ImageJob, job_id)
            if job is None or job.purpose != PURPOSE_FRAME_CANDIDATE:
                return
            key = job.output_url or ""
        if not key or key.startswith(("http://", "https://")):
            return
        try:
            await get_storage().delete(key)
        except Exception:  # noqa: BLE001 - 清理失败由周期任务重试，不影响丢弃请求
            logger.warning("帧候选产物清理失败 id=%s key=%s", job_id, key, exc_info=True)

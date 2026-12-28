"""分块上传服务（Phase 4.3）：对象存储 multipart 直传 + 服务器中转回退 + 过期清理。

- direct：S3/MinIO multipart，客户端拿预签名地址逐块 PUT；CORS 不可用时调 fallback 转 relay；
- relay：客户端把分块 PUT 到服务器（本地存储 / 兜底路径都可用），完成时按序合并进收件箱对象；
- 所有分块上传完成后做大小与 sha256 校验，再由业务接口（创意上传 / 补片 / 柚柚兔中转）
  用 uploadId 领取并移入正式存储；过期会话由周期任务清理并 abort 未完成 multipart。
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import math
import re
import tempfile
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from fastapi import Request
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from core.context import CurrentUser
from core.exceptions import BadRequest, NotFound
from core.logging import get_logger
from db.base import utcnow
from infra import get_storage
from infra.storage.base import StorageError
from modules.teardown.limits import get_limits
from modules.teardown.models import TeardownUploadSession
from modules.teardown.schema import (
    TeardownUploadCompleteIn,
    TeardownUploadPartOut,
    TeardownUploadPartUrlItemOut,
    TeardownUploadPartUrlOut,
    TeardownUploadSessionOut,
    TeardownUploadStartIn,
    TeardownUploadStartOut,
)

logger = get_logger(__name__)
PART_KEY = "teardown/uploads/parts/{sid}/{number}.part"
INBOX_KEY = "teardown/uploads/inbox/{sid}.mp4"
PART_SIGN_TTL = 6 * 3600
_SAFE_SUFFIX = re.compile(r"\.[A-Za-z0-9]{1,8}$")


def _as_utc(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def _norm_etag(value: str) -> str:
    return (value or "").strip().strip('"')


def _supports_multipart(storage: Any) -> bool:
    return all(
        hasattr(storage, name)
        for name in (
            "create_multipart_upload",
            "presigned_part_urls",
            "list_multipart_parts",
            "complete_multipart_upload",
            "abort_multipart_upload",
        )
    )


def _part_range(session: TeardownUploadSession, number: int) -> tuple[int, int]:
    start = (number - 1) * session.part_size
    end = min(session.size_bytes, start + session.part_size)
    return start, end - start


class TeardownUploadService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    # ---- 出参
    @staticmethod
    def _session_out(row: TeardownUploadSession) -> TeardownUploadSessionOut:
        return TeardownUploadSessionOut(
            session_id=row.id,
            state=row.state or "active",
            mode=row.mode or "relay",
            filename=row.filename or "",
            size_bytes=row.size_bytes,
            part_size=row.part_size,
            total_parts=row.total_parts,
            sha256=row.sha256 or "",
            parts=[
                TeardownUploadPartOut(
                    part_number=int(p.get("partNumber") or 0),
                    etag=str(p.get("etag") or ""),
                    size=int(p.get("size") or 0),
                )
                for p in (row.parts or [])
                if isinstance(p, dict)
            ],
            expires_at=row.expires_at,
            error=row.error or "",
        )

    @staticmethod
    def _parts_out(parts: list[dict[str, Any]]) -> list[TeardownUploadPartOut]:
        return [
            TeardownUploadPartOut(
                part_number=int(p.get("partNumber") or 0),
                etag=str(p.get("etag") or ""),
                size=int(p.get("size") or 0),
            )
            for p in parts
        ]

    def _start_out(
        self, row: TeardownUploadSession, *, resumed: bool = False
    ) -> TeardownUploadStartOut:
        return TeardownUploadStartOut(
            session_id=row.id,
            mode=row.mode or "relay",
            part_size=row.part_size,
            total_parts=row.total_parts,
            filename=row.filename or "",
            resumed=resumed,
            expires_at=row.expires_at,
            parts=self._parts_out(
                [p for p in (row.parts or []) if isinstance(p, dict)]
            ),
        )

    async def _owned(self, actor: CurrentUser, session_id: str) -> TeardownUploadSession:
        row = await self.session.get(TeardownUploadSession, session_id)
        if row is None or row.owner_id != actor.id:
            raise NotFound("上传会话不存在")
        return row

    async def _require_active(self, row: TeardownUploadSession) -> None:
        if row.state in ("completed", "consumed", "consuming"):
            raise BadRequest("上传会话已完成")
        if row.state == "aborted":
            raise BadRequest("上传会话已取消")
        if row.state == "expired":
            raise BadRequest("上传会话已过期，请重新开始上传")
        if row.state != "active":
            raise BadRequest("上传会话状态异常")
        if _as_utc(row.expires_at) <= utcnow():
            await self._abort_storage(row)
            row.state = "expired"
            row.error = "上传会话已过期"
            await self.session.commit()
            raise BadRequest("上传会话已过期，请重新开始上传")

    async def _abort_storage(self, row: TeardownUploadSession) -> None:
        storage: Any = get_storage()
        if row.upload_id and _supports_multipart(storage):
            try:
                await storage.abort_multipart_upload(row.storage_key, row.upload_id)
            except Exception as exc:  # noqa: BLE001 - 清理失败只记日志
                logger.warning("取消 multipart 失败 session=%s: %s", row.id, exc)
        for part in row.parts or []:
            if not isinstance(part, dict):
                continue
            number = int(part.get("partNumber") or 0)
            if number:
                with contextlib.suppress(Exception):
                    await storage.delete(PART_KEY.format(sid=row.id, number=number))
        if row.storage_key:
            with contextlib.suppress(Exception):
                await storage.delete(row.storage_key)

    # ---- 开始 / 续传
    async def start(
        self, actor: CurrentUser, payload: TeardownUploadStartIn
    ) -> TeardownUploadStartOut:
        limits = get_limits()
        limit = limits.youyou_max_bytes if payload.purpose == "youyou" else limits.max_upload_bytes
        if payload.size_bytes > limit:
            raise BadRequest(f"文件超过 {limit // (1024 * 1024)}MB 上限")
        if payload.size_bytes < 1:
            raise BadRequest("文件为空")
        part_size = limits.upload_part_bytes
        total_parts = max(1, math.ceil(payload.size_bytes / part_size))
        if total_parts > 10000:
            raise BadRequest("分块数量超过上限，请调大每块大小配置")
        filename = payload.filename.strip()[:255] or "upload.mp4"
        if not _SAFE_SUFFIX.search(filename):
            filename += ".mp4"
        fingerprint = payload.fingerprint.strip()[:128] or hashlib.sha256(
            f"{filename}:{payload.size_bytes}:{payload.content_type}".encode()
        ).hexdigest()
        now = utcnow()
        existing = await self.session.scalar(
            select(TeardownUploadSession)
            .where(
                TeardownUploadSession.owner_id == actor.id,
                TeardownUploadSession.purpose == payload.purpose,
                TeardownUploadSession.filename == filename,
                TeardownUploadSession.size_bytes == payload.size_bytes,
                TeardownUploadSession.fingerprint == fingerprint,
                TeardownUploadSession.state == "active",
                TeardownUploadSession.expires_at > now,
            )
            .order_by(TeardownUploadSession.created_at.desc())
            .limit(1)
        )
        storage: Any = get_storage()
        supports_direct = bool(payload.direct) and _supports_multipart(storage)
        if existing is not None:
            if existing.mode == "direct" and existing.upload_id and _supports_multipart(storage):
                try:
                    listed = await storage.list_multipart_parts(
                        existing.storage_key, existing.upload_id
                    )
                    existing.parts = listed
                    await self.session.commit()
                    return self._start_out(existing, resumed=True)
                except Exception as exc:  # noqa: BLE001 - 远端 multipart 已失效则新建
                    logger.warning("续传查询 multipart 分块失败 session=%s: %s", existing.id, exc)
                    existing.state = "aborted"
                    existing.error = "multipart 已失效"
                    await self.session.commit()
            elif existing.mode == "relay":
                return self._start_out(existing, resumed=True)

        session_id = uuid.uuid4().hex
        storage_key = INBOX_KEY.format(sid=session_id)
        mode = "relay"
        upload_id = ""
        if supports_direct:
            try:
                upload_id = await storage.create_multipart_upload(
                    storage_key, content_type=payload.content_type or "video/mp4"
                )
                mode = "direct"
            except StorageError as exc:
                logger.warning("初始化 multipart 失败，回落服务器中转: %s", exc)
        row = TeardownUploadSession(
            id=session_id,
            owner_id=actor.id,
            filename=filename,
            content_type=(payload.content_type or "video/mp4")[:80],
            size_bytes=payload.size_bytes,
            part_size=part_size,
            total_parts=total_parts,
            fingerprint=fingerprint,
            purpose=payload.purpose,
            mode=mode,
            storage_key=storage_key,
            upload_id=upload_id,
            parts=[],
            state="active",
            expires_at=now + timedelta(seconds=limits.upload_session_ttl_sec),
        )
        self.session.add(row)
        await self.session.commit()
        await self.session.refresh(row)
        return self._start_out(row, resumed=False)

    # ---- 分块地址 / 中转分块
    async def part_urls(
        self, actor: CurrentUser, session_id: str, part_numbers: list[int]
    ) -> TeardownUploadPartUrlOut:
        row = await self._owned(actor, session_id)
        await self._require_active(row)
        numbers = sorted({int(n) for n in part_numbers})
        if any(n < 1 or n > row.total_parts for n in numbers):
            raise BadRequest("分块编号超出范围")
        existing = {
            int(p.get("partNumber") or 0): p
            for p in (row.parts or [])
            if isinstance(p, dict)
        }
        if row.mode == "direct":
            storage: Any = get_storage()
            if not row.upload_id or not _supports_multipart(storage):
                raise BadRequest("当前上传会话不支持直传，请切换服务器中转")
            urls = await storage.presigned_part_urls(
                row.storage_key, row.upload_id, numbers, expires_in=PART_SIGN_TTL
            )
            items = [
                TeardownUploadPartUrlItemOut(
                    part_number=n,
                    url=urls.get(n, ""),
                    uploaded=n in existing,
                    etag=str((existing.get(n) or {}).get("etag") or ""),
                    size=int((existing.get(n) or {}).get("size") or 0),
                )
                for n in numbers
            ]
        else:
            items = [
                TeardownUploadPartUrlItemOut(
                    part_number=n,
                    url="",
                    uploaded=n in existing,
                    etag=str((existing.get(n) or {}).get("etag") or ""),
                    size=int((existing.get(n) or {}).get("size") or 0),
                )
                for n in numbers
            ]
        return TeardownUploadPartUrlOut(
            session_id=row.id,
            mode=row.mode or "relay",
            part_size=row.part_size,
            total_parts=row.total_parts,
            urls=items,
        )

    async def put_relay_part(
        self, actor: CurrentUser, session_id: str, part_number: int, request: Request
    ) -> TeardownUploadPartOut:
        row = await self._owned(actor, session_id)
        await self._require_active(row)
        if row.mode != "relay":
            raise BadRequest("当前会话是直传模式，请使用预签名地址或先切换中转")
        if not 1 <= part_number <= row.total_parts:
            raise BadRequest("分块编号超出范围")
        _, expected_size = _part_range(row, part_number)
        storage: Any = get_storage()
        part_key = PART_KEY.format(sid=row.id, number=part_number)
        total = 0
        digest = hashlib.md5()
        with tempfile.TemporaryDirectory(prefix="teardown-part-") as folder:
            path = Path(folder) / "part.bin"
            with path.open("wb") as handle:
                async for chunk in request.stream():
                    if not chunk:
                        continue
                    total += len(chunk)
                    if total > expected_size:
                        raise BadRequest("分块大小超过预期")
                    digest.update(chunk)
                    await asyncio.to_thread(handle.write, chunk)
            if total != expected_size:
                raise BadRequest("分块大小不完整，请重传该块")
            await storage.put_file(part_key, path, content_type="application/octet-stream")
        etag = '"' + digest.hexdigest() + '"'
        parts = [
            p
            for p in (row.parts or [])
            if isinstance(p, dict) and int(p.get("partNumber") or 0) != part_number
        ]
        parts.append({"partNumber": part_number, "etag": etag, "size": total})
        parts.sort(key=lambda p: int(p.get("partNumber") or 0))
        row.parts = parts
        await self.session.commit()
        return TeardownUploadPartOut(part_number=part_number, etag=etag, size=total)

    async def fallback_relay(self, actor: CurrentUser, session_id: str) -> TeardownUploadStartOut:
        row = await self._owned(actor, session_id)
        await self._require_active(row)
        if row.mode == "direct":
            storage: Any = get_storage()
            if row.upload_id and _supports_multipart(storage):
                try:
                    await storage.abort_multipart_upload(row.storage_key, row.upload_id)
                except Exception as exc:  # noqa: BLE001
                    logger.warning("切换中转时取消 multipart 失败: %s", exc)
            row.mode = "relay"
            row.upload_id = ""
            row.parts = []
            await self.session.commit()
        return self._start_out(row, resumed=True)

    async def _digest_object(self, storage: Any, key: str) -> tuple[int, str]:
        size = 0
        digest = hashlib.sha256()
        async for chunk in storage.iter_chunks(key, chunk_size=1024 * 1024):
            size += len(chunk)
            digest.update(chunk)
        return size, digest.hexdigest()

    async def complete(
        self, actor: CurrentUser, session_id: str, payload: TeardownUploadCompleteIn
    ) -> TeardownUploadSessionOut:
        row = await self._owned(actor, session_id)
        if row.state in ("completed", "consumed"):
            return self._session_out(row)
        await self._require_active(row)
        storage: Any = get_storage()
        parts_map = {
            int(p.get("partNumber") or 0): p
            for p in (row.parts or [])
            if isinstance(p, dict)
        }
        ordered: list[dict[str, Any]] = []
        if row.mode == "direct":
            if not row.upload_id or not _supports_multipart(storage):
                raise BadRequest("直传会话缺少 uploadId，请重新开始")
            try:
                remote_parts = await storage.list_multipart_parts(
                    row.storage_key, row.upload_id
                )
            except StorageError as exc:
                raise BadRequest(f"查询已上传分块失败：{exc}") from exc
            remote_map = {
                int(p.get("partNumber") or 0): p
                for p in remote_parts
                if isinstance(p, dict)
            }
            submitted = (
                {p.part_number: p for p in payload.parts} if payload.parts else {}
            )
            if submitted and set(submitted) != set(range(1, row.total_parts + 1)):
                raise BadRequest("还有分块未上传完成")
            for n in range(1, row.total_parts + 1):
                remote = remote_map.get(n)
                if remote is None:
                    raise BadRequest(f"分块 {n} 尚未上传完成")
                expected = _part_range(row, n)[1]
                if int(remote.get("size") or 0) != expected:
                    raise BadRequest(f"分块 {n} 大小不一致，请重新上传")
                if submitted:
                    given = submitted[n]
                    if given.etag and _norm_etag(given.etag) != _norm_etag(
                        str(remote.get("etag") or "")
                    ):
                        raise BadRequest("分块校验不一致，请重新上传")
                ordered.append(
                    {
                        "partNumber": n,
                        "etag": str(remote.get("etag") or ""),
                        "size": expected,
                    }
                )
        else:
            if payload.parts:
                for p in payload.parts:
                    current = parts_map.get(p.part_number)
                    if current is None:
                        raise BadRequest("存在未上传的分块，请重新检查")
                    if p.etag and _norm_etag(p.etag) != _norm_etag(
                        str(current.get("etag") or "")
                    ):
                        raise BadRequest("分块校验不一致，请重新上传")
            if len(parts_map) != row.total_parts or any(
                n not in parts_map for n in range(1, row.total_parts + 1)
            ):
                raise BadRequest("还有分块未上传完成")
            ordered = [
                {
                    "partNumber": n,
                    "etag": str(parts_map[n].get("etag") or ""),
                    "size": _part_range(row, n)[1],
                }
                for n in range(1, row.total_parts + 1)
            ]
        try:
            if row.mode == "direct":
                await storage.complete_multipart_upload(
                    row.storage_key, row.upload_id, ordered
                )
                row.upload_id = ""
            else:
                final_key = row.storage_key or INBOX_KEY.format(sid=row.id)
                row.storage_key = final_key
                with tempfile.TemporaryDirectory(prefix="teardown-merge-") as folder:
                    path = Path(folder) / "merged.mp4"
                    digest = hashlib.sha256()
                    size = 0
                    with path.open("wb") as handle:
                        for n in range(1, row.total_parts + 1):
                            part_key = PART_KEY.format(sid=row.id, number=n)
                            data = await storage.get(part_key)
                            expected = _part_range(row, n)[1]
                            if len(data) != expected:
                                raise BadRequest(f"分块 {n} 大小不一致，请重新上传")
                            digest.update(data)
                            size += len(data)
                            await asyncio.to_thread(handle.write, data)
                    if size != row.size_bytes:
                        raise BadRequest("合并后文件大小与声明不一致")
                    await storage.put_file(
                        final_key, path, content_type=row.content_type or "video/mp4"
                    )
                for n in range(1, row.total_parts + 1):
                    with contextlib.suppress(Exception):
                        await storage.delete(PART_KEY.format(sid=row.id, number=n))
            actual_size, actual_sha = await self._digest_object(storage, row.storage_key)
            if actual_size != row.size_bytes:
                await storage.delete(row.storage_key)
                raise BadRequest("上传文件大小与声明不一致")
            if payload.sha256.strip() and actual_sha.lower() != payload.sha256.strip().lower():
                await storage.delete(row.storage_key)
                raise BadRequest("上传文件 sha256 校验失败")
        except BadRequest:
            row.state = "aborted"
            row.error = "完整性校验失败"
            await self.session.commit()
            raise
        except StorageError as exc:
            row.error = str(exc)[:300]
            await self.session.commit()
            raise BadRequest(f"合并分块失败：{exc}") from exc
        row.state = "completed"
        row.sha256 = actual_sha
        row.error = ""
        row.parts = ordered
        await self.session.commit()
        await self.session.refresh(row)
        return self._session_out(row)

    async def get(self, actor: CurrentUser, session_id: str) -> TeardownUploadSessionOut:
        row = await self._owned(actor, session_id)
        return self._session_out(row)

    async def abort(self, actor: CurrentUser, session_id: str) -> TeardownUploadSessionOut:
        row = await self._owned(actor, session_id)
        if row.state in ("aborted", "expired"):
            return self._session_out(row)
        if row.state in ("completed", "consumed", "consuming"):
            raise BadRequest("上传已完成，不能取消")
        await self._abort_storage(row)
        row.state = "aborted"
        row.error = "用户取消上传"
        await self.session.commit()
        await self.session.refresh(row)
        return self._session_out(row)

    # ---- 业务领取
    async def download_to_temp(
        self, actor: CurrentUser, session_id: str, dest: Path
    ) -> tuple[str, str, int, str]:
        """原子领取已完成上传并落成本地临时文件，供业务入库复用（审查 P2-9）。

        先用条件 UPDATE 把会话从 completed 改成 consuming（同一 uploadId 的并发
        提交只有一个请求能成功），再下载校验；失败退回 completed，业务侧失败由
        调用方 `release_claim` 退回，成功后 `mark_consumed` 再转 consumed。
        """

        row = await self._owned(actor, session_id)
        if row.state != "completed":
            raise BadRequest("上传尚未完成或已被使用")
        if _as_utc(row.expires_at) <= utcnow():
            raise BadRequest("上传会话已过期，请重新上传")
        # commit 可能让 ORM 属性过期，先取出后面要用的值
        filename = row.filename or "upload.mp4"
        content_type = row.content_type or "video/mp4"
        storage_key = row.storage_key
        expected_size = row.size_bytes
        expected_sha = row.sha256
        claimed = await self.session.execute(
            update(TeardownUploadSession)
            .where(
                TeardownUploadSession.id == row.id,
                TeardownUploadSession.owner_id == actor.id,
                TeardownUploadSession.state == "completed",
            )
            .values(state="consuming")
            .execution_options(synchronize_session=False)
        )
        await self.session.commit()
        if getattr(claimed, "rowcount", 0) != 1:
            raise BadRequest("上传尚未完成或已被使用")
        try:
            storage: Any = get_storage()
            size = 0
            digest = hashlib.sha256()
            with dest.open("wb") as handle:
                async for chunk in storage.iter_chunks(storage_key, chunk_size=1024 * 1024):
                    size += len(chunk)
                    digest.update(chunk)
                    await asyncio.to_thread(handle.write, chunk)
            if size != expected_size:
                raise BadRequest("上传文件大小不一致，请重新上传")
            sha = digest.hexdigest()
            if expected_sha and sha != expected_sha:
                raise BadRequest("上传文件 sha256 不一致，请重新上传")
            return filename, content_type, size, sha
        except BaseException:
            await self.release_claim(actor, session_id)
            raise

    async def release_claim(self, actor: CurrentUser, session_id: str) -> None:
        """消费失败时把 consuming 退回 completed，允许用同一 uploadId 重试。"""
        try:
            with contextlib.suppress(Exception):
                await self.session.rollback()
            await self.session.execute(
                update(TeardownUploadSession)
                .where(
                    TeardownUploadSession.id == session_id,
                    TeardownUploadSession.owner_id == actor.id,
                    TeardownUploadSession.state == "consuming",
                )
                .values(state="completed")
                .execution_options(synchronize_session=False)
            )
            await self.session.commit()
        except Exception as exc:  # noqa: BLE001 - 释放失败由过期清理兜底
            logger.warning("释放上传会话领取失败 session=%s: %s", session_id, exc)
            with contextlib.suppress(Exception):
                await self.session.rollback()

    async def mark_consumed(self, actor: CurrentUser, session_id: str) -> None:
        row = await self._owned(actor, session_id)
        if row.state != "consuming":
            return
        storage_key = row.storage_key
        consumed = await self.session.execute(
            update(TeardownUploadSession)
            .where(
                TeardownUploadSession.id == row.id,
                TeardownUploadSession.owner_id == actor.id,
                TeardownUploadSession.state == "consuming",
            )
            .values(state="consumed")
            .execution_options(synchronize_session=False)
        )
        await self.session.commit()
        if getattr(consumed, "rowcount", 0) != 1:
            return
        try:
            await get_storage().delete(storage_key)
        except Exception as exc:  # noqa: BLE001 - 收件箱残留由清理任务兜底
            logger.warning("清理已用上传收件箱失败 session=%s: %s", row.id, exc)

    # ---- 周期清理
    async def cleanup_expired(self) -> dict[str, int]:
        now = utcnow()
        rows = list(
            await self.session.scalars(
                select(TeardownUploadSession)
                .where(
                    TeardownUploadSession.state.in_(("active", "completed", "consuming")),
                    TeardownUploadSession.expires_at <= now,
                )
                .order_by(TeardownUploadSession.expires_at.asc())
                .limit(200)
            )
        )
        expired = 0
        for row in rows:
            await self._abort_storage(row)
            row.state = "expired"
            row.error = "上传会话已过期"
            expired += 1
        if rows:
            await self.session.commit()
        return {"expired": expired}

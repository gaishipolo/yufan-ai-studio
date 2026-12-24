"""创意拆解：清理辅助（检查点、删除失败遗留对象、周期回收）。

检查点（app_meta）在报告成功或创意被删除后一并清理；delete_item 删除对象存储失败时，
把 key 记进 app_meta 待删列表，由周期任务 teardown.gc 重试删除，避免无人回收的孤儿对象。
"""

from __future__ import annotations

from collections.abc import Sequence

from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession

from core.logging import get_logger
from core.scheduler import periodic
from db.app_meta import AppMeta, AppMetaHistory, get_json, merge_json, set_json
from db.session import get_session_factory
from infra import get_storage

logger = get_logger(__name__)

ORPHAN_OBJECTS_KEY = "teardown.gc.pending-delete"


def checkpoint_key(report_id: str) -> str:
    return f"teardown.report.checkpoint.{report_id}"


async def delete_report_checkpoints(
    session: AsyncSession, report_ids: Sequence[str]
) -> None:
    """删除报告检查点（含其审计历史）；与调用方同一事务，不 commit。"""
    keys = [checkpoint_key(rid) for rid in dict.fromkeys(report_ids) if rid]
    if not keys:
        return
    await session.execute(delete(AppMeta).where(AppMeta.key.in_(keys)))
    await session.execute(delete(AppMetaHistory).where(AppMetaHistory.key.in_(keys)))


async def remember_orphan_objects(
    session: AsyncSession, keys: Sequence[str]
) -> None:
    """把删除失败的对象 key 记入 app_meta 待删列表（不 commit，随调用方事务提交）。"""
    wanted = [str(key) for key in dict.fromkeys(keys) if key]
    if not wanted:
        return

    def _append(old: object) -> list[str]:
        existing = [str(k) for k in old] if isinstance(old, list) else []
        return [*existing, *(k for k in wanted if k not in existing)]

    await merge_json(
        session,
        ORPHAN_OBJECTS_KEY,
        _append,
        detail="拆解删除失败对象登记",
    )


@periodic("teardown.upload_cleanup", every=1800, leader_only=True)
async def cleanup_upload_sessions() -> None:
    """过期分块上传会话：取消未完成 multipart、删除中转分块与收件箱对象。"""

    from modules.teardown.multipart import TeardownUploadService

    async with get_session_factory()() as session:
        try:
            result = await TeardownUploadService(session).cleanup_expired()
            if result.get("expired"):
                logger.info("拆解分块上传清理：过期 %d 个会话", result["expired"])
        except Exception as exc:  # noqa: BLE001 - 清理失败留待下一轮
            logger.warning("拆解分块上传清理失败：%s", exc)


@periodic("teardown.gc", every=1800, leader_only=True)
async def reclaim_orphan_objects() -> None:
    """重试删除 app_meta 待删列表里的对象；仍失败的留待下一轮。"""
    async with get_session_factory()() as session:
        raw = await get_json(session, ORPHAN_OBJECTS_KEY)
    keys = [str(k) for k in raw if k] if isinstance(raw, list) else []
    if not keys:
        return
    storage = get_storage()
    remaining: list[str] = []
    deleted = 0
    for key in dict.fromkeys(keys):
        try:
            await storage.delete(key)
            deleted += 1
        except Exception as exc:  # noqa: BLE001 - 删除失败留到下一轮
            logger.warning("拆解孤儿对象回收失败 key=%s: %s", key, exc)
            remaining.append(key)
    async with get_session_factory()() as session:
        await set_json(
            session,
            ORPHAN_OBJECTS_KEY,
            remaining,
            actor="",
            detail="拆解孤儿对象回收",
        )
        await session.commit()
    if deleted or remaining:
        logger.info(
            "拆解孤儿对象回收：删除 %d，剩余 %d", deleted, len(remaining)
        )

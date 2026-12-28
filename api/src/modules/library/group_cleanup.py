"""删组时清理素材库的小组共享与负责人记录（2026-12-27 审查 P2-14）。

口径（用户拍板）：不设交接人；删组时删掉该组的共享行与负责人行——素材还被别的
小组或团队看见就保持不变，只靠这个组可见的退回原拥有者个人可见。
"""

from __future__ import annotations

from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from modules.library.models import LibraryAsset, LibraryAssetGroup, LibraryGroupLeader


class SqlGroupCleanup:
    """`group-cleanup` 端口实现：复用调用方 session / 事务，与删组一起提交。"""

    async def cleanup_deleted_group(self, session: AsyncSession, group_id: str) -> int:
        if not group_id:
            return 0
        await session.execute(
            delete(LibraryGroupLeader).where(LibraryGroupLeader.group_id == group_id)
        )
        affected_ids = list(
            await session.scalars(
                select(LibraryAssetGroup.asset_id).where(
                    LibraryAssetGroup.group_id == group_id
                )
            )
        )
        if not affected_ids:
            return 0
        await session.execute(
            delete(LibraryAssetGroup).where(LibraryAssetGroup.group_id == group_id)
        )
        still_shared = (
            select(LibraryAssetGroup.id)
            .where(LibraryAssetGroup.asset_id == LibraryAsset.id)
            .exists()
        )
        # 只靠这个组可见的素材退回拥有者个人可见；还可能被别的组看见的保持 group；
        # visibility=team 不依赖组行，条件里自然不动它。
        changed = await session.execute(
            update(LibraryAsset)
            .where(
                LibraryAsset.id.in_(affected_ids),
                LibraryAsset.visibility == "group",
                ~still_shared,
            )
            .values(
                visibility="personal",
                state_version=LibraryAsset.state_version + 1,
            )
            .execution_options(synchronize_session=False)
        )
        return int(getattr(changed, "rowcount", 0) or 0)

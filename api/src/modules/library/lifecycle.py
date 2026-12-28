"""生命周期：草稿 / 在库 / 回收站，以及删除权限矩阵（设计 §3.3–§3.5）。

## 两个「删除」不是一件事

- **移入回收站**（`delete`）：可恢复，只改状态；
- **彻底删除**（`purge`）：不可逆，删记录前必须过 `library-references`；物理字节
  交给周期孤儿清理（`library.orphan.gc`）在保护期后回收——不再同步删对象，
  避免与「并发上传同一份字节」撞车把新资产的原文件删掉（审查 P1-3）。

把这两件事塞进同一个接口，前端就没法在按钮上写清「这一下还能不能后悔」。

## 不变式

- A：`state ∈ {draft, trash} ⇒ visibility = personal`；
- B：`state = trash ⇒ library_asset_groups` 里没有该资产的行。

两条都在 `_to_trash()` 里**强制**成立（清组行 + 置 personal），而不是靠调用方
记得先调某个方法。原因是这两条一旦破，回收站里的东西会继续出现在小组库里，
而「删除」这个动作对共享出来的人意味着「同事不再能看到」——破了就不算删。
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any, Literal, cast

from sqlalchemy import delete, select, update
from sqlalchemy.engine import CursorResult
from sqlalchemy.ext.asyncio import AsyncSession

from core.audit import record as audit
from core.config import settings
from core.context import CurrentUser
from core.exceptions import Conflict, NotFound, StateChanged
from core.logging import get_logger
from core.ports.library_asset_observer import notify_assets_changed
from core.ports.library_references import ask_library_references
from infra.storage.base import ObjectStorage
from modules.library import access
from modules.library.errors import (
    AssetNotInTrash,
    DraftNotReviewable,
    DraftReviewForbidden,
    RevokeReasonRequired,
    SharedAssetNotDeletable,
    ShareRevokePending,
    TeamDeleteForbidden,
    TrashEntryReferenced,
)
from modules.library.models import (
    LibraryAsset,
    LibraryAssetGeneration,
    LibraryAssetGroup,
    LibraryAssetTag,
    LibraryDraftReview,
    LibraryPackItem,
    LibraryShareRequest,
    LibraryTextVersion,
)
from modules.library.schema import (
    DraftDecisionIn,
    LibraryAssetDetailOut,
)
from modules.library.tags import refresh_pack_ids, refresh_pack_projections

__all__ = ["LifecycleService"]

logger = get_logger(__name__)

#: 自审窄口写进申请单的标记，运营查账时按它筛出「合并动作」的记录。
SELF_LEADER_NOTE = "self_leader_combined"
#: 所有者「删除时自动撤销共享」写进申请单的标记。
OWNER_DELETE_NOTE = "owner_delete_combined"
#: 所有者没填理由时的默认撤销理由。
OWNER_DELETE_REASON = "删除共享素材时自动撤销共享"


class LifecycleService:
    def __init__(self, session: AsyncSession, storage: ObjectStorage) -> None:
        self.session = session
        self.storage = storage

    # ------------------------------------------------------------------ 删除

    async def delete(
        self,
        asset_id: str,
        actor: CurrentUser,
        *,
        revoke_own_group_share: bool = False,
        revoke_shared: bool = False,
        reason: str = "",
    ) -> None:
        """移入回收站。权限矩阵见设计 §3.4。

        顺序很重要：先判「在不在回收站」，再判「是不是别人的」，最后才判共享。
        反过来会让「别人回收站里的条目」返回 409 而不是 404——那就等于确认了
        「这个 id 存在」。
        """
        row = await access.load_asset(self.session, asset_id)
        is_admin = actor.has("library:delete:any")
        if not is_admin and row.owner_id != actor.id:
            raise NotFound("资产不存在")
        if row.state == "trash":
            raise Conflict("该资产已在回收站")
        if row.state == "draft":
            # 草稿直接删：`trashed_from_state=draft`，恢复时回到草稿箱而不是库内
            await self._to_trash(row, actor, reason="deleted", commit=True)
            return

        # 案例（`purpose=case`）是**对所有登录用户可见**的内容：撤下它影响的
        # 不只是作者自己，所有人的模板卡片都会当场少一张封面。所以无论删除者
        # 是 owner 还是管理员，都得留理由 —— 这条要在下面的分支之前判，否则
        # 「管理员恰好就是 owner」时会从最宽松那条路走过去。
        if row.purpose == access.PURPOSE_CASE and not reason.strip():
            raise RevokeReasonRequired()

        group_ids = (await access.asset_group_ids(self.session, [row.id])).get(row.id, [])
        pending = await self._pending_revoke(row.id)

        # 所有者勾选「删除时同时取消共享」：团队 / 小组共享都一步撤销并回收站。
        # 仍然留一条已通过的自审撤销单，审计与申请单一一对应；理由可省略。
        if (
            revoke_shared
            and row.owner_id == actor.id
            and (row.visibility in ("team", "group") or group_ids)
        ):
            if pending is not None:
                raise ShareRevokePending()
            await self._owner_revoke_and_delete(row, actor, group_ids, reason)
            return

        if not is_admin:
            if row.visibility == "team":
                raise TeamDeleteForbidden()
            if row.visibility == "group":
                if pending is not None:
                    raise ShareRevokePending()
                eligible = await self.can_revoke_and_delete(row, actor, group_ids)
                if revoke_own_group_share and eligible:
                    if not reason.strip():
                        # 一步不等于免记录：申请单里的 reason 是撤销的凭据
                        raise RevokeReasonRequired()
                    await self.revoke_and_delete(row, actor, group_ids[0], reason)
                    return
                raise SharedAssetNotDeletable(
                    details={"canRevokeAndDelete": eligible, "groupIds": group_ids}
                )
            # 案例（`purpose=case`）是**对所有登录用户可见**的内容：撤下它
            # 影响的不只是作者自己，所有人的模板卡片都会当场少一张封面。走
            # 「个人资产」那条最宽松的分支（一键进回收站、无理由、无凭据）
            # 会让这件事没有任何痕迹 —— 所以案例要像共享资产一样留理由。
            await self._to_trash(row, actor, reason="deleted", commit=True)
            return

        # 管理员兜底：删团队库 / 删别人的 / 删已共享的，都要留一条自审撤销记录
        shared = row.visibility != "personal" or bool(group_ids)
        if shared or row.owner_id != actor.id:
            if not reason.strip():
                raise RevokeReasonRequired()
            await self._admin_delete(row, actor, group_ids, reason)
            return
        await self._to_trash(row, actor, reason="deleted", commit=True)

    async def can_revoke_and_delete(
        self,
        row: LibraryAsset,
        actor: CurrentUser,
        group_ids: list[str] | None = None,
    ) -> bool:
        """设计 §3.4.1 的窄口：四个条件全满足才算命中。

        「只共享给本组」靠 `visibility=group` + 恰好一行组行来表达：共享到团队时
        `_apply_share` 会清空组行并把 visibility 置 team，所以「有 team 又有组」
        这种状态不存在。仍然再查一次组行数，是因为这条规则要挡住不可逆动作，
        宁可多重算一次，也不要依赖另一处的写入正确性。
        """
        if row.state != "active" or row.visibility != "group":
            return False
        if row.owner_id != actor.id:
            return False
        groups = group_ids or []
        if len(groups) != 1:
            return False
        my_groups = await access.all_groups(self.session, actor)
        if groups[0] not in my_groups:
            return False
        return await access.is_group_leader(self.session, actor.id, groups[0])

    async def revoke_and_delete(
        self, row: LibraryAsset, actor: CurrentUser, group_id: str, reason: str
    ) -> None:
        """窄口动作：一次事务里「自审撤销 + 移入回收站」。

        申请单必须真的落一行：审计与申请单一一对应，运营才能回答「这条素材是
        什么时候、被谁撤了共享」。所以这里的「一步」只是省掉了中间那两次点击，
        不是省掉了记录。
        """
        now = datetime.now(UTC)
        request = LibraryShareRequest(
            asset_id=row.id,
            applicant_id=actor.id,
            action="revoke",
            target="group",
            group_id=group_id,
            status="approved",
            reviewer_id=actor.id,
            note=SELF_LEADER_NOTE,
            reason=reason.strip() or "组长撤销本组共享并删除",
            decided_at=now,
            expected_version=row.state_version,
        )
        self.session.add(request)
        await self.session.flush()
        await self.session.execute(
            delete(LibraryAssetGroup).where(
                LibraryAssetGroup.asset_id == row.id,
                LibraryAssetGroup.group_id == group_id,
            )
        )
        row.visibility = "personal"
        await self._to_trash(row, actor, reason="deleted", commit=False)
        await self.session.commit()
        await audit(
            "library.asset.revoke_and_delete",
            actor_id=actor.id,
            target_type="library_asset",
            target_id=row.id,
            detail={"requestId": request.id, "groupId": group_id},
        )

    async def _owner_revoke_and_delete(
        self, row: LibraryAsset, actor: CurrentUser, group_ids: list[str], reason: str
    ) -> None:
        await self._revoke_requests_and_trash(
            row,
            actor,
            group_ids,
            reason.strip() or OWNER_DELETE_REASON,
            note=OWNER_DELETE_NOTE,
            audit_action="library.asset.owner_delete",
        )

    async def _admin_delete(
        self, row: LibraryAsset, actor: CurrentUser, group_ids: list[str], reason: str
    ) -> None:
        await self._revoke_requests_and_trash(
            row,
            actor,
            group_ids,
            reason.strip(),
            note="admin_forced",
            audit_action="library.asset.admin_delete",
        )

    async def _revoke_requests_and_trash(
        self,
        row: LibraryAsset,
        actor: CurrentUser,
        group_ids: list[str],
        reason: str,
        *,
        note: str,
        audit_action: str,
    ) -> None:
        """写已通过的自审撤销单 → 移入回收站，同一事务。

        团队共享登记成一条 `target=team` 的撤销单；小组共享逐组登记。
        管理员的强制删除与所有者的「删除时撤销共享」共用这一条路径，
        差别只在申请单标记与审计动作。
        """
        now = datetime.now(UTC)
        targets: list[dict[str, str]] = (
            [{"target": "team", "group_id": ""}]
            if row.visibility == "team"
            else [{"target": "group", "group_id": group_id} for group_id in group_ids]
        )
        request_ids: list[str] = []
        for item in targets:
            request = LibraryShareRequest(
                asset_id=row.id,
                applicant_id=actor.id,
                action="revoke",
                target=item["target"],
                group_id=item["group_id"],
                status="approved",
                reviewer_id=actor.id,
                note=note,
                reason=reason,
                decided_at=now,
                expected_version=row.state_version,
            )
            self.session.add(request)
            await self.session.flush()
            request_ids.append(request.id)
        await self._to_trash(row, actor, reason="deleted", commit=False)
        await self.session.commit()
        await audit(
            audit_action,
            actor_id=actor.id,
            target_type="library_asset",
            target_id=row.id,
            detail={"requestIds": request_ids, "ownerId": row.owner_id, "reason": reason},
        )

    # ------------------------------------------------------------------ 回收站

    async def restore(self, asset_id: str, actor: CurrentUser) -> LibraryAssetDetailOut:
        row = await access.load_asset(self.session, asset_id)
        is_admin = actor.has("library:delete:any")
        if not is_admin and row.owner_id != actor.id:
            raise NotFound("资产不存在")
        if row.state != "trash":
            raise AssetNotInTrash()

        # 回收站期间可能又重新上传了同一份字节（秒传按 `deleted_at IS NULL`
        # 判断，旧行不参与去重）。直接恢复会撞部分唯一索引，而且这条素材
        # 从此每次恢复都失败；提前给可读的 409。
        if row.sha256:
            duplicate = await self.session.scalar(
                select(LibraryAsset.id).where(
                    LibraryAsset.owner_id == row.owner_id,
                    LibraryAsset.sha256 == row.sha256,
                    LibraryAsset.kind == row.kind,
                    LibraryAsset.deleted_at.is_(None),
                    LibraryAsset.id != row.id,
                )
            )
            if duplicate:
                raise Conflict(
                    f"库里已有内容相同的素材（{duplicate}），不能恢复；"
                    "如需保留这一条，请先彻底删除另一条"
                )

        row.state = row.trashed_from_state or "active"
        row.visibility = "personal"  # 绝不恢复共享：要重新走一次申请
        # 案例同理：恢复不恢复「对全员可见」的身份，要重新走一次 `set_purpose`
        # （那边有二次确认、有审计）。否则恢复即等于重新对所有登录用户开放，
        # 而这条素材可能已经被别的模板引用着。
        previous_purpose = row.purpose
        row.purpose = ""
        row.trashed_from_state = None
        row.trash_reason = None
        row.trash_expires_at = None
        row.deleted_at = None
        row.deleted_by = None
        row.state_version += 1
        await self.session.flush()
        await refresh_pack_projections(self.session, [row.id])
        await self._notify_projection(row.id)
        await self.session.commit()
        await audit(
            "library.asset.restore",
            actor_id=actor.id,
            target_type="library_asset",
            target_id=row.id,
            detail={"state": row.state, "previousPurpose": previous_purpose},
        )
        from modules.library.service import LibraryService

        return await LibraryService(self.session, self.storage).detail(
            asset_id, actor, require_visible=False
        )

    async def purge(self, asset_id: str, actor: CurrentUser) -> None:
        """彻底删除。先过引用检查，被引用就 409 并说明「谁在用」。"""
        row = await access.load_asset(self.session, asset_id)
        is_admin = actor.has("library:delete:any")
        if not is_admin and row.owner_id != actor.id:
            raise NotFound("资产不存在")
        if row.state != "trash":
            raise AssetNotInTrash()

        # fail-closed：来源不齐或任一来源查询失败时抛 503，绝不把「查不到」当「没人引用」
        references = await ask_library_references(self.session, [row.id])
        blocked = references.get(row.id)
        if blocked:
            raise TrashEntryReferenced(details={"references": list(blocked)})

        if not await self._purge_row(row, actor):
            raise StateChanged("该资产已被恢复或删除，请刷新后重试")

    async def purge_expired(self, asset_id: str) -> bool:
        """GC 专用：到期的回收站条目，被引用则跳过并返回 False。"""
        row = await self.session.get(LibraryAsset, asset_id)
        if row is None or row.state != "trash":
            return False
        references = await ask_library_references(self.session, [row.id])
        if references.get(row.id):
            return False
        return await self._purge_row(row, None)

    async def _purge_row(
        self, row: LibraryAsset, actor: CurrentUser | None
    ) -> bool:
        affected_packs = set(
            await self.session.scalars(
                select(LibraryPackItem.pack_id).where(
                    LibraryPackItem.asset_id == row.id
                )
            )
        )
        # 物理字节**不在这里同步删**（2026-12-27 审查 P1-3）：删行前数出来的
        # 「没有其他引用」只是那一刻的快照。从计数到删对象之间，另一个用户上传
        # 同一份字节会重写同一个内容寻址对象并落一条新 active 行，旧删除随后
        # 仍按过期快照删对象 —— 新资产行在、字节 404，再传同一文件还会被自己的行
        # 命中，永远不会自愈。改为只删记录，字节交给周期 `library.orphan.gc`：
        # 按对象最近修改时间留 24 小时保护期，删前重新查全库引用（包括两列：
        # 别人的 `cover_key` 可能借这个对象当原片/缩略图）。

        # **闸门必须是第一条语句，而且要看 rowcount。**
        # `WHERE state='trash'` 写在最后等于没写：子表已经删掉、commit 也照做，
        # 只有那条 DELETE 静默命中 0 行。并发 restore 把行改回 active 时，
        # 用户看到「恢复成功」，拿回来的却是没有标签、没有分组关系、原文件 404
        # 的空壳——不可逆。所以：删不到就整段放弃，什么都不动。
        # 先取出 id：下面的 rollback 会让 ORM 实例过期，之后再访问 `row.id`
        # 会触发一次懒加载（行已经不在了），日志里就会抛异常把整个操作带崩
        asset_id = row.id
        purged = await self.session.execute(
            delete(LibraryAsset).where(
                LibraryAsset.id == asset_id, LibraryAsset.state == "trash"
            )
        )
        # DML 经 `session.execute` 返回的实际是 `CursorResult`（带 rowcount），
        # 而 SQLAlchemy 的注解按查询结果集写成 `Result`（没有 rowcount）。这里
        # 显式 cast，而不是 `getattr(purged, "rowcount", 0)`——后者一旦注解或
        # 返回类型漂移就会静默读成 0，把这道闸门自己关掉，且没有任何报错。
        deleted_rows = cast("CursorResult[Any]", purged).rowcount
        if deleted_rows != 1:
            await self.session.rollback()
            logger.info("彻底删除跳过：记录已恢复或不存在 id=%s", asset_id)
            return False

        await self.session.execute(
            delete(LibraryAssetTag).where(LibraryAssetTag.asset_id == row.id)
        )
        await self.session.execute(
            delete(LibraryAssetGroup).where(LibraryAssetGroup.asset_id == row.id)
        )
        await self.session.execute(
            delete(LibraryAssetGeneration).where(LibraryAssetGeneration.asset_id == row.id)
        )
        # 文本版本快照是行内正文，purge 后没有资产行可挂。版本行留着只会让
        # 注入口按 asset_id 查到一段「已经彻底删掉」的正文（可读性判据查的是
        # `library_assets`，这里不删就绕过删除语义了）。
        await self.session.execute(
            delete(LibraryTextVersion).where(LibraryTextVersion.asset_id == row.id)
        )
        # 审批轨迹跟着资产走：行没了留着只会让按 asset_id 的统计失真。
        await self.session.execute(
            delete(LibraryDraftReview).where(LibraryDraftReview.asset_id == row.id)
        )
        # 资产没了，挂在它上面的 pending 申请单必须一起关掉：否则审批人点
        # 「通过 / 驳回」只会拿到 404「资产不存在」，申请单永远留在待办列表里
        # （待我审核、健康检查的陈旧告警都清不掉）。
        await self.session.execute(
            update(LibraryShareRequest)
            .where(
                LibraryShareRequest.asset_id == row.id,
                LibraryShareRequest.status == "pending",
            )
            .values(status="cancelled", reviewer_id=None, decided_at=datetime.now(tz=UTC))
        )
        # 封装的成员关系两个方向都要清：这条素材本身可能是别人的成员，
        # 也可能它自己就是一个包。留着的话，`list_packs` 会 join 出一个
        # 已经不存在的 asset，包详情当场 500。
        await self.session.execute(
            delete(LibraryPackItem).where(LibraryPackItem.asset_id == row.id)
        )
        await self.session.execute(
            delete(LibraryPackItem).where(LibraryPackItem.pack_id == row.id)
        )
        if affected_packs:
            await refresh_pack_ids(self.session, sorted(affected_packs))
        await self._notify_projection(asset_id)
        await self.session.commit()

        await audit(
            "library.asset.purge",
            actor_id=actor.id if actor else None,
            target_type="library_asset",
            target_id=row.id,
            # 物理字节改由孤儿清理延迟回收；彻底删除当下释放的字节数是 0，
            # 不能把行上的 `size_bytes` 记成已释放。
            detail={
                "ownerId": row.owner_id,
                "bytesFreed": 0,
            },
        )
        return True

    # ------------------------------------------------------------------ 草稿

    async def approve_draft(
        self, asset_id: str, payload: DraftDecisionIn, actor: CurrentUser
    ) -> LibraryAssetDetailOut:
        row = await self._draft_for_review(asset_id, actor, payload.expected_version)
        now = datetime.now(UTC)
        await self._apply_decision(
            row,
            actor,
            decision="approved",
            reason=payload.reason,
            values={
                "state": "active",
                "visibility": "personal",
                "reviewed_by": actor.id,
                "reviewed_at": now,
                "reject_reason": None,
            },
        )
        await audit(
            "library.draft.approve",
            actor_id=actor.id,
            target_type="library_asset",
            target_id=row.id,
            detail={"selfReviewed": row.owner_id == actor.id},
        )
        from modules.library.service import LibraryService

        return await LibraryService(self.session, self.storage).detail(
            asset_id, actor, require_visible=False
        )

    async def reject_draft(
        self, asset_id: str, payload: DraftDecisionIn, actor: CurrentUser
    ) -> LibraryAssetDetailOut:
        row = await self._draft_for_review(asset_id, actor, payload.expected_version)
        now = datetime.now(UTC)
        await self._apply_decision(
            row,
            actor,
            decision="rejected",
            reason=payload.reason,
            values={
                "visibility": "personal",
                "state": "trash",
                "trashed_from_state": "draft",
                "trash_reason": "rejected",
                "trash_expires_at": now
                + timedelta(days=settings.library_trash_retention_days),
                "deleted_at": now,
                "deleted_by": actor.id,
                "reviewed_by": actor.id,
                "reviewed_at": now,
                "reject_reason": payload.reason or None,
            },
        )
        await audit(
            "library.draft.reject",
            actor_id=actor.id,
            target_type="library_asset",
            target_id=row.id,
            detail={"reason": payload.reason, "selfReviewed": row.owner_id == actor.id},
        )
        from modules.library.service import LibraryService

        return await LibraryService(self.session, self.storage).detail(
            asset_id, actor, require_visible=False
        )

    async def _apply_decision(
        self,
        row: LibraryAsset,
        actor: CurrentUser,
        *,
        decision: Literal["approved", "rejected"],
        reason: str | None,
        values: dict[str, Any],
    ) -> None:
        """用条件 UPDATE 抢占审批权，再把轨迹与状态写进同一事务。

        `_draft_for_review` 的版本比对与这里之间隔着 `await`：两个审批人同时
        进来都会通过那道比对。以 `state='draft' AND state_version=?` 作为
        UPDATE 的谓词，数据库保证只有一方 rowcount=1；另一方拿到 409，
        不会写出第二条轨迹，也不会让「采纳」与「驳回」互相覆盖。
        """
        snapshot = self._snapshot(row)
        result = await self.session.execute(
            update(LibraryAsset)
            .where(
                LibraryAsset.id == row.id,
                LibraryAsset.state == "draft",
                LibraryAsset.state_version == row.state_version,
            )
            .values(**values, state_version=LibraryAsset.state_version + 1)
            .execution_options(synchronize_session=False)
        )
        if (cast(CursorResult[Any], result).rowcount or 0) != 1:
            raise StateChanged("草稿已被处理，请刷新后重试")
        if decision == "rejected":
            # 不变式 B：驳回进回收站，组行必须一起清（脏数据也不能漏）。
            await self.session.execute(
                delete(LibraryAssetGroup).where(
                    LibraryAssetGroup.asset_id == row.id
                )
            )
        # 会话开了 expire_on_commit=False，不 refresh 的话后续 detail/审计
        # 读到的还是抢占前的旧状态。
        await self.session.refresh(row)
        self.session.add(
            LibraryDraftReview(
                asset_id=row.id,
                reviewer_id=actor.id,
                decision=decision,
                reason=reason,
                snapshot=snapshot,
            )
        )
        await self.session.commit()

    async def _draft_for_review(
        self, asset_id: str, actor: CurrentUser, expected_version: int | None
    ) -> LibraryAsset:
        row = await access.load_asset(self.session, asset_id)
        if row.owner_id != actor.id and not actor.has("library:draft:review"):
            # 草稿本身对审核人是可见的（列表里能看到），缺的是动作权限 → 403
            raise DraftReviewForbidden()
        if row.state != "draft":
            raise DraftNotReviewable()
        if expected_version is not None and row.state_version != expected_version:
            raise StateChanged(
                "草稿已被处理，请刷新后重试",
                details={"stateVersion": row.state_version},
            )
        return row

    def _snapshot(self, row: LibraryAsset) -> dict[str, Any]:
        return {
            "name": row.name,
            "kind": row.kind,
            "origin": row.origin,
            "sizeBytes": row.size_bytes,
            "ownerId": row.owner_id,
            "sourceKey": row.source_key,
            "stateVersion": row.state_version,
        }

    # ------------------------------------------------------------------ 内部

    async def _pending_revoke(self, asset_id: str) -> LibraryShareRequest | None:
        return await self.session.scalar(
            select(LibraryShareRequest).where(
                LibraryShareRequest.asset_id == asset_id,
                LibraryShareRequest.action == "revoke",
                LibraryShareRequest.status == "pending",
            )
        )

    async def _notify_projection(self, asset_id: str) -> None:
        """投影同步是派生数据的旁路，失败只能留日志，不能影响删除/恢复。"""
        try:
            async with self.session.begin_nested():
                await notify_assets_changed(self.session, [asset_id])
        except Exception:  # noqa: BLE001 - 旁路失败不拖垮生命周期动作
            logger.exception("素材变化通知投影失败 asset=%s", asset_id)

    async def _to_trash(
        self,
        row: LibraryAsset,
        actor: CurrentUser,
        *,
        reason: str,
        commit: bool,
    ) -> None:
        """移入回收站。**在这里**强制不变式 A 与 B。

        不要求调用方先撤销共享：共享行留着而状态变成 trash 时，小组库会继续
        列出这条「已删除」的资产（列表只按 visibility 过滤），删除就失去了语义。
        """
        # 不变式 B 无条件强制：数据漂移时（visibility=personal 却仍有组行）
        # 不清就会在恢复前的窗口里被小组库列出来。
        await self.session.execute(
            delete(LibraryAssetGroup).where(LibraryAssetGroup.asset_id == row.id)
        )
        row.visibility = "personal"
        # 恢复的去向由「进来之前在哪儿」决定：草稿被驳回的应回到草稿箱，
        # 而不是一恢复就直接进库（那等于跳过审核）。
        from_state = row.state if row.state in ("draft", "active") else "active"
        row.state = "trash"
        row.trashed_from_state = from_state
        row.trash_reason = reason
        row.trash_expires_at = datetime.now(UTC) + timedelta(
            days=settings.library_trash_retention_days
        )
        row.deleted_at = datetime.now(UTC)
        row.deleted_by = actor.id
        row.state_version += 1
        # 成员进了回收站：所属包的封面/共同标签要按「只剩活跃成员」重算。
        await self.session.flush()
        await refresh_pack_projections(self.session, [row.id])
        await self._notify_projection(row.id)
        if commit:
            await self.session.commit()
            await audit(
                "library.asset.delete",
                actor_id=actor.id,
                target_type="library_asset",
                target_id=row.id,
                detail={"reason": reason},
            )

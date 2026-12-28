"""批量写：**逐条判定、逐条提交，不整体回滚**。

设计 §3.4 第 3 条要求「一批 10 条里 3 条已共享 → 返回 7 成功、3 条明细」。
整体回滚会让人以为「一条都没删」，然后重试一遍又全失败。

做法是把每条丢进单条接口的同一个服务方法，捕获 `AppError` 记成明细：

- 权限按 **action** 判一次（不是每条判一次）：同一批里不会有「这条我能删、
  那条不能」，差异来自资产状态，不来自身份；
- 每条成功后立刻提交。失败时 `rollback()` 清掉该条的半截写入，**不影响**
  已经提交的条目——这是「逐条提交」的全部意义；
- `purge`（彻底删除）不在批量动作里：不可逆操作一次点错十条就没救了。
"""

from __future__ import annotations

from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from core.context import CurrentUser
from core.exceptions import AppError, BadRequest, ErrorCode, Forbidden, NotFound
from infra.storage.base import ObjectStorage
from modules.library import access
from modules.library.errors import AssetNotEditable
from modules.library.lifecycle import LifecycleService
from modules.library.schema import (
    AssetPatchIn,
    BulkAction,
    BulkIn,
    BulkItemResult,
    BulkOut,
    DraftDecisionIn,
    ShareRequestIn,
)
from modules.library.service import LibraryService
from modules.library.sharing import ShareService
from modules.library.tags import add_asset_tags, remove_asset_tags

__all__ = ["BulkService"]

#: 每个动作需要的权限点（任一满足即可）。与单条接口同口径：草稿采纳/驳回
#: 本人（`library:create`）或代审（`library:draft:review`）都能做。
PERMISSION_BY_ACTION: dict[BulkAction, tuple[str, ...]] = {
    BulkAction.ADD_TAG: ("library:update",),
    BulkAction.REMOVE_TAG: ("library:update",),
    BulkAction.RENAME: ("library:update",),
    BulkAction.DELETE: ("library:delete",),
    BulkAction.RESTORE: ("library:delete",),
    BulkAction.APPROVE_DRAFT: ("library:create", "library:draft:review"),
    BulkAction.REJECT_DRAFT: ("library:create", "library:draft:review"),
    BulkAction.REQUEST_SHARE: ("library:share",),
    BulkAction.REQUEST_REVOKE: ("library:share",),
}


def _validation_message(exc: ValidationError) -> str:
    """把嵌套入参模型的校验错误压成一条可展示文案（不把异常抛成整单 500）。"""
    errors = exc.errors()
    if not errors:
        return "参数不合法"
    first = errors[0]
    loc = ".".join(str(part) for part in first.get("loc", ()) if part not in ("body",))
    message = str(first.get("msg") or "参数不合法")
    return f"{loc}：{message}" if loc else message

#: 这些动作会把版本透传给下游服务做乐观锁比对（改名会覆盖名字、草稿决策会改状态、
#: 共享申请会写申请单快照）。
#:
#: 缺版本时不能静默当成「不校验」——那正是审查#5/#6 指出的缺口：A 打开列表后
#: B 改了名，A 批量改名会把 B 的修改冲掉，且没有任何提示（见 REVIEW_2026-11-23
#: 重要#5、一般#6）。宁可 400 让调用方把版本补上，也不要「看起来有保护、实际没有」。
#:
#: 传 `0` 也不行：`expected_versions` 的值必须是合法版本（≥1），0 在入参层
#: 就被拒（422），走不到这里（P2-2）。
#:
#: `delete` / `restore` / `addTag` / `removeTag` 不在此列：下游服务根本不接版本
#: （`LifecycleService.delete`、`add_asset_tags` 都没有这个参数），要求调用方传
#: 是纯粹的噪音。
VERSIONED_ACTIONS = {
    BulkAction.RENAME,
    BulkAction.APPROVE_DRAFT,
    BulkAction.REJECT_DRAFT,
    BulkAction.REQUEST_SHARE,
    BulkAction.REQUEST_REVOKE,
}

#: 报错文案用的中文动作名
ACTION_LABEL = {
    BulkAction.RENAME: "批量改名",
    BulkAction.APPROVE_DRAFT: "批量通过草稿",
    BulkAction.REJECT_DRAFT: "批量驳回草稿",
    BulkAction.REQUEST_SHARE: "批量申请共享",
    BulkAction.REQUEST_REVOKE: "批量申请撤销共享",
}


class BulkService:
    def __init__(self, session: AsyncSession, storage: ObjectStorage) -> None:
        self.session = session
        self.storage = storage

    async def run(self, payload: BulkIn, actor: CurrentUser) -> BulkOut:
        permissions = PERMISSION_BY_ACTION.get(payload.action)
        if permissions is None:  # pragma: no cover - 枚举穷尽，防御新增动作漏登记
            raise BadRequest(f"不支持的批量动作：{payload.action}")
        if not any(actor.has(permission) for permission in permissions):
            raise Forbidden(f"没有执行 {payload.action} 的权限")
        if payload.action in VERSIONED_ACTIONS:
            # 版本必须逐条给全：少一条，那一条就会在「没有保护」的情况下改写别人的成果。
            # 只看「缺 key」：传 0 已经在入参层被拒（422，0 不是合法版本）。
            missing = [
                asset_id
                for asset_id in dict.fromkeys(payload.ids)
                if asset_id not in payload.expected_versions
            ]
            if missing:
                raise BadRequest(
                    f"{ACTION_LABEL[payload.action]}需要带上每条资产的版本"
                    f"（expectedVersions），缺少 {len(missing)} 条"
                )

        results: list[BulkItemResult] = []
        for asset_id in dict.fromkeys(payload.ids):
            try:
                await self._apply(asset_id, payload, actor)
                results.append(BulkItemResult(id=asset_id, ok=True))
            except AppError as exc:
                # 该条可能已经写了半截（比如状态改完、提交前撞版本），清掉再记明细
                await self.session.rollback()
                results.append(
                    BulkItemResult(
                        id=asset_id,
                        ok=False,
                        error_code=exc.code,
                        message=exc.message,
                        details=exc.details if isinstance(exc.details, dict) else None,
                    )
                )
            except ValidationError as exc:
                # 嵌套入参模型（ShareRequestIn / DraftDecisionIn）校验失败也是
                # 「这一条不合法」，逐条记明细，不能整单 500（审查 P2-15）。
                await self.session.rollback()
                results.append(
                    BulkItemResult(
                        id=asset_id,
                        ok=False,
                        error_code=ErrorCode.VALIDATION_FAILED,
                        message=_validation_message(exc),
                    )
                )
        succeeded = sum(1 for item in results if item.ok)
        return BulkOut(
            succeeded=succeeded, failed=len(results) - succeeded, results=results
        )

    async def _apply(self, asset_id: str, payload: BulkIn, actor: CurrentUser) -> None:
        # 版本化动作在 `run()` 里已校验「逐条给全」，这里拿到的一定是合法版本；
        # 非版本化动作取到 None（不消费版本）。
        version = payload.expected_versions.get(asset_id)
        data = payload.payload or {}
        action = payload.action

        if action is BulkAction.ADD_TAG:
            tag_ids = self._str_list(data, "tagIds")
            if not tag_ids:
                raise BadRequest("addTag 需要 payload.tagIds")
            await self._require_writable(asset_id, actor)
            await add_asset_tags(self.session, asset_id, tag_ids)
            await self.session.commit()
            return
        if action is BulkAction.REMOVE_TAG:
            tag_ids = self._str_list(data, "tagIds")
            if not tag_ids:
                raise BadRequest("removeTag 需要 payload.tagIds")
            await self._require_writable(asset_id, actor)
            await remove_asset_tags(self.session, asset_id, tag_ids)
            await self.session.commit()
            return
        if action is BulkAction.RENAME:
            name = str(data.get("name") or "").strip()
            if not name:
                raise BadRequest("rename 需要 payload.name")
            await LibraryService(self.session, self.storage).patch(
                asset_id,
                AssetPatchIn(name=name[:200], expected_version=version),
                actor,
            )
            return
        if action is BulkAction.DELETE:
            await LifecycleService(self.session, self.storage).delete(
                asset_id,
                actor,
                revoke_own_group_share=bool(data.get("revokeOwnGroupShare")),
                revoke_shared=bool(data.get("revokeShared")),
                reason=str(data.get("reason") or ""),
            )
            return
        if action is BulkAction.RESTORE:
            await LifecycleService(self.session, self.storage).restore(asset_id, actor)
            return
        if action is BulkAction.APPROVE_DRAFT:
            await LifecycleService(self.session, self.storage).approve_draft(
                asset_id,
                DraftDecisionIn(reason=str(data.get("reason") or ""), expected_version=version),
                actor,
            )
            return
        if action is BulkAction.REJECT_DRAFT:
            await LifecycleService(self.session, self.storage).reject_draft(
                asset_id,
                DraftDecisionIn(reason=str(data.get("reason") or ""), expected_version=version),
                actor,
            )
            return
        if action is BulkAction.REQUEST_SHARE:
            await ShareService(self.session).request(
                ShareRequestIn(
                    asset_id=asset_id,
                    action="share",
                    target=str(data.get("target") or "group"),
                    group_id=str(data.get("groupId") or ""),
                    reason=str(data.get("reason") or ""),
                    expected_version=version,
                ),
                actor,
            )
            return
        if action is BulkAction.REQUEST_REVOKE:
            await ShareService(self.session).request(
                ShareRequestIn(
                    asset_id=asset_id,
                    action="revoke",
                    target=str(data.get("target") or "group"),
                    group_id=str(data.get("groupId") or ""),
                    reason=str(data.get("reason") or ""),
                    expected_version=version,
                ),
                actor,
            )
            return
        raise BadRequest(f"不支持的批量动作：{action}")

    def _str_list(self, data: dict, key: str) -> list[str]:
        raw = data.get(key) or []
        if not isinstance(raw, list):
            raise BadRequest(f"payload.{key} 必须是数组")
        return [str(item) for item in raw if item]

    async def _require_writable(self, asset_id: str, actor: CurrentUser) -> None:
        """打标签前先过一遍「看得见 + 是我的（或有 delete:any）」。

        与 `LibraryService.patch` 同一条线。不这么写的话，`addTag` 只要拿到
        一个 id 就能给**别人的**资产写标签：标签是全局词表，一次越权写会同时
        改到对方的组织信息，而返回结果里没有任何迹象。

        改名/删除走各自的服务方法，本来就有这一步；只有标签是直接写关联表，
        所以校验必须显式补在这里。
        """
        row = await access.load_visible(self.session, asset_id, actor)
        if row.owner_id != actor.id and not actor.has(access.PERM_DELETE_ANY):
            raise NotFound("资产不存在")
        # 与 `patch` 同一条口径：回收站里的条目一律不许再改（只能恢复或彻底删除）
        if row.state == "trash":
            raise AssetNotEditable()

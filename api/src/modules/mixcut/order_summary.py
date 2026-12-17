"""任务中心/审片队列的轻量 summary：phase 派生、SQL 过滤与计数。

只读查询，不把 `cuts/picks/renders/reviews` 全量回传给调用方；只为卡片封面从当前页
各单的 picks 取最多 3 个原片缩略图（不返回 picks 本身），也不复用 `_to_outs`。
列表过滤与 `phaseCounts` 共用同一组 `phase_clause`：tab 上的数字与点进去的
条数必须由同一份条件算出来，否则迟早出现「写 3 点进去 2 条」。

phase 不落库、不新增枚举：由 order.status + cuts 状态 + 是否存在 reject 审片
派生（规则见 `derive_phase`）。
"""

from __future__ import annotations

from collections.abc import Sequence

from sqlalchemy import case, exists, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.elements import ColumnElement

from core.config import get_settings
from core.context import CurrentUser
from core.exceptions import BadRequest
from core.ports.org_directory import user_names
from core.response import PageParams
from modules.mixcut.models import (
    MixcutAsset,
    MixcutAssetProjection,
    MixcutCut,
    MixcutOrder,
    MixcutRender,
    MixcutReview,
)
from modules.mixcut.schema import (
    MixcutOrderPhase,
    MixcutOrderSummaryOut,
    MixcutTaskCenterPageOut,
)
from modules.mixcut.status import MixcutStatus

#: 全部 phase：计数永远给全 8 个键（0 也要出现，前端 tab 不跳）。
PHASES: tuple[MixcutOrderPhase, ...] = (
    "draft",
    "queued",
    "rendering",
    "pending_review",
    "rejected",
    "cancelled",
    "completed",
    "failed",
)

_ORDER_READ_ANY = "mixcut:order:read:any"


def _cut_exists(*extra: ColumnElement[bool]) -> ColumnElement[bool]:
    """当前工单是否至少有一条（满足附加条件的）cut。"""
    return exists(
        select(1)
        .select_from(MixcutCut)
        .where(MixcutCut.order_id == MixcutOrder.id, *extra)
    )


def _all_cuts_queued() -> ColumnElement[bool]:
    """渲染中且所有 cut 都还在排队（至少一条 cut）。"""
    return _cut_exists() & ~_cut_exists(MixcutCut.status != MixcutStatus.QUEUED)


def _has_reject_review() -> ColumnElement[bool]:
    return exists(
        select(1)
        .select_from(MixcutReview)
        .where(
            MixcutReview.order_id == MixcutOrder.id,
            MixcutReview.decision == "reject",
        )
    )


def phase_clause(phase: MixcutOrderPhase) -> ColumnElement[bool]:
    """单个 phase 的 SQL 条件；列表过滤与计数共用这一份。"""
    if phase == "draft":
        return MixcutOrder.status == MixcutStatus.DRAFT
    if phase == "failed":
        # 失败优先：状态是 failed 就是 failed，即使部分 cut 已在待审。
        return MixcutOrder.status == MixcutStatus.FAILED
    if phase == "pending_review":
        return MixcutOrder.status == MixcutStatus.PENDING_REVIEW
    if phase == "completed":
        return MixcutOrder.status == MixcutStatus.COMPLETED
    if phase == "queued":
        return (MixcutOrder.status == MixcutStatus.RENDERING) & _all_cuts_queued()
    if phase == "rendering":
        # 有效工单至少有一条 cut；此时「不是全 queued」等价于「存在非 queued
        # cut」。零 cut 的异常渲染单落在这里，保证 8 个 phase 覆盖全表。
        return (MixcutOrder.status == MixcutStatus.RENDERING) & ~_all_cuts_queued()
    if phase == "rejected":
        return (MixcutOrder.status == MixcutStatus.DISCARDED) & _has_reject_review()
    if phase == "cancelled":
        return (MixcutOrder.status == MixcutStatus.DISCARDED) & ~_has_reject_review()
    # Literal 已在路由层收口；这里只防御内部误传。
    raise BadRequest(f"不支持的 phase：{phase}")


def derive_phase(
    status: str,
    *,
    cut_total: int,
    queued_count: int,
    has_reject: bool,
) -> MixcutOrderPhase:
    """order.status + cut 聚合 + reject 审片 → 展示 phase。

    - `failed` 优先于其它派生：它表示整单停住，需要人处理；
    - `queued` = 渲染中且**至少一条 cut 且全部 queued**；否则 `rendering`；
    - `discarded` 有 reject 审片才是 `rejected`，否则是取消/无审片废弃。
    """
    if status == MixcutStatus.DRAFT:
        return "draft"
    if status == MixcutStatus.FAILED:
        return "failed"
    if status == MixcutStatus.PENDING_REVIEW:
        return "pending_review"
    if status == MixcutStatus.COMPLETED:
        return "completed"
    if status == MixcutStatus.RENDERING:
        return "queued" if cut_total > 0 and queued_count == cut_total else "rendering"
    if status == MixcutStatus.DISCARDED:
        return "rejected" if has_reject else "cancelled"
    # 数据异常（库里出现未知 status）：按待审片兜底，保留原始 status 供排查，
    # 不让整页 500。正常代码路径不会走到这里。
    return "pending_review"


def _scope_clause(
    actor: CurrentUser, mine: bool
) -> ColumnElement[bool] | None:
    """列表与计数共用的可见范围：mine / read:any / owner-or-reviewer。"""
    if mine:
        return MixcutOrder.owner_id == actor.id
    if actor.has(_ORDER_READ_ANY):
        return None
    return or_(
        MixcutOrder.owner_id == actor.id,
        MixcutOrder.reviewer_id == actor.id,
    )


def _order_by(sort: str) -> tuple:
    if sort == "createdAt_asc":
        return (MixcutOrder.created_at.asc(), MixcutOrder.id)
    return (MixcutOrder.created_at.desc(), MixcutOrder.id)


class MixcutOrderSummaryService:
    """任务中心/审片队列的只读查询服务（不持有事务以外的状态）。"""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    # ------------------------------------------------------------ 对外入口
    async def page(
        self,
        actor: CurrentUser,
        *,
        status: str | None,
        phase: MixcutOrderPhase | None,
        mine: bool,
        params: PageParams,
        sort: str = "createdAt_desc",
    ) -> MixcutTaskCenterPageOut:
        if status and phase:
            raise BadRequest("status 与 phase 只能二选一")
        scope = _scope_clause(actor, mine)

        stmt = select(MixcutOrder)
        if scope is not None:
            stmt = stmt.where(scope)
        if status:
            stmt = stmt.where(MixcutOrder.status == status)
        if phase:
            stmt = stmt.where(phase_clause(phase))

        # 过滤在 count 之前：total 与当前页同口径。
        total = int(
            await self.session.scalar(
                select(func.count()).select_from(stmt.subquery())
            )
            or 0
        )
        orders = (
            await self.session.scalars(
                stmt.order_by(*_order_by(sort))
                .offset(params.offset)
                .limit(params.limit)
            )
        ).all()
        return MixcutTaskCenterPageOut(
            items=await self._summaries(orders),
            total=total,
            page=params.page,
            page_size=params.page_size,
            # 计数只跟随权限/mine，不跟随 status/phase 过滤。
            phase_counts=await self._phase_counts(scope),
        )

    async def review_queue(self, actor: CurrentUser) -> list[MixcutOrderSummaryOut]:
        """审片队列：受派且处于 queued/rendering/pending_review 的工单。

        `rendering` 包含刚提交（全部 cut queued）与重做后重新排队的工单，
        让审片人在结果出来前就能看到进度；旧 `/review/orders` 语义不变。
        """
        stmt = select(MixcutOrder).where(
            MixcutOrder.status.in_(
                [MixcutStatus.RENDERING, MixcutStatus.PENDING_REVIEW]
            )
        )
        if not actor.has(_ORDER_READ_ANY):
            stmt = stmt.where(MixcutOrder.reviewer_id == actor.id)
        orders = (
            await self.session.scalars(
                stmt.order_by(MixcutOrder.created_at.desc(), MixcutOrder.id)
            )
        ).all()
        return await self._summaries(orders)

    # ------------------------------------------------------------ 内部查询
    async def _phase_counts(
        self, scope: ColumnElement[bool] | None
    ) -> dict[str, int]:
        """一次聚合查询算出 8 个 phase 的数量（与列表共用 phase_clause）。"""
        columns = [
            func.coalesce(
                func.sum(case((phase_clause(phase), 1), else_=0)), 0
            ).label(phase)
            for phase in PHASES
        ]
        stmt = select(*columns).select_from(MixcutOrder)
        if scope is not None:
            stmt = stmt.where(scope)
        row = (await self.session.execute(stmt)).one()
        return {phase: int(row._mapping[phase] or 0) for phase in PHASES}

    async def _summaries(
        self, orders: Sequence[MixcutOrder]
    ) -> list[MixcutOrderSummaryOut]:
        if not orders:
            return []
        order_ids = [order.id for order in orders]

        cut_counts: dict[str, dict[str, int]] = {}
        cut_rows = (
            await self.session.execute(
                select(MixcutCut.order_id, MixcutCut.status, func.count())
                .where(MixcutCut.order_id.in_(order_ids))
                .group_by(MixcutCut.order_id, MixcutCut.status)
            )
        ).all()
        for order_id, cut_status, count in cut_rows:
            cut_counts.setdefault(str(order_id), {})[str(cut_status)] = int(count)

        reject_orders = set(
            (
                await self.session.scalars(
                    select(MixcutReview.order_id)
                    .where(
                        MixcutReview.order_id.in_(order_ids),
                        MixcutReview.decision == "reject",
                    )
                    .distinct()
                )
            ).all()
        )

        # 第一个已通过并入库的成片（按 cut 序号；同 cut 取最新 attempt）。
        first_asset: dict[str, str] = {}
        asset_rows = (
            await self.session.execute(
                select(
                    MixcutCut.order_id,
                    MixcutCut.index,
                    MixcutRender.library_asset_id,
                )
                .join(MixcutRender, MixcutRender.cut_id == MixcutCut.id)
                .where(
                    MixcutCut.order_id.in_(order_ids),
                    MixcutCut.status == MixcutStatus.APPROVED,
                    MixcutRender.library_asset_id != "",
                )
                .order_by(
                    MixcutCut.order_id,
                    MixcutCut.index,
                    MixcutRender.attempt.desc(),
                )
            )
        ).all()
        for order_id, _index, library_asset_id in asset_rows:
            first_asset.setdefault(str(order_id), str(library_asset_id))

        # 卡片封面：从当前页各单的 picks 取前 3 个原片，映射到混剪素材库里有封面的引用。
        # 只读当前页、每单最多 3 个，不把 picks 回传给列表；没有封面/引用已移出混剪
        # 时缺省，由前端回落渐变占位。
        pick_assets: dict[str, list[str]] = {}
        pick_rows = (
            await self.session.execute(
                select(MixcutCut.order_id, MixcutCut.index, MixcutCut.picks)
                .where(MixcutCut.order_id.in_(order_ids))
                .order_by(MixcutCut.order_id, MixcutCut.index)
            )
        ).all()
        for order_id, _index, picks in pick_rows:
            bucket = pick_assets.setdefault(str(order_id), [])
            if len(bucket) >= 3:
                continue
            for pick in picks or []:
                if not isinstance(pick, dict):
                    continue
                asset_id = str(pick.get("assetId") or pick.get("asset_id") or "")
                if asset_id and asset_id not in bucket:
                    bucket.append(asset_id)
                if len(bucket) >= 3:
                    break
        wanted_assets = sorted({aid for ids in pick_assets.values() for aid in ids})
        ref_by_asset: dict[str, str] = {}
        if wanted_assets:
            ref_rows = (
                await self.session.execute(
                    select(MixcutAsset.library_asset_id, MixcutAsset.id)
                    .join(
                        MixcutAssetProjection,
                        MixcutAssetProjection.library_asset_id
                        == MixcutAsset.library_asset_id,
                    )
                    .where(
                        MixcutAsset.library_asset_id.in_(wanted_assets),
                        MixcutAssetProjection.has_cover.is_(True),
                        MixcutAssetProjection.valid.is_(True),
                    )
                    .order_by(MixcutAsset.created_at, MixcutAsset.id)
                )
            ).all()
            for library_asset_id, reference_id in ref_rows:
                ref_by_asset.setdefault(str(library_asset_id), str(reference_id))
        prefix = get_settings().api_prefix
        cover_urls: dict[str, list[str]] = {
            oid: [
                f"{prefix}/mixcut/assets/{ref_by_asset[aid]}/thumbnail"
                for aid in ids
                if aid in ref_by_asset
            ]
            for oid, ids in pick_assets.items()
        }

        # 最近一条带错误码的 render（跨 cut 按创建时间），只作列表提示；
        # 结构化错误详情由后续批次单独提供。
        latest_error: dict[str, str] = {}
        error_rows = (
            await self.session.execute(
                select(
                    MixcutRender.order_id,
                    MixcutRender.error_code,
                    MixcutRender.created_at,
                    MixcutRender.id,
                )
                .where(
                    MixcutRender.order_id.in_(order_ids),
                    MixcutRender.error_code != "",
                )
                .order_by(
                    MixcutRender.order_id,
                    MixcutRender.created_at.desc(),
                    MixcutRender.id.desc(),
                )
            )
        ).all()
        for order_id, error_code, _created_at, _render_id in error_rows:
            latest_error.setdefault(str(order_id), str(error_code))

        names = await user_names(
            self.session,
            [order.owner_id for order in orders]
            + [order.reviewer_id for order in orders],
        )

        items: list[MixcutOrderSummaryOut] = []
        for order in orders:
            counts = cut_counts.get(order.id, {})
            cut_total = sum(counts.values())
            queued = counts.get(MixcutStatus.QUEUED, 0)
            items.append(
                MixcutOrderSummaryOut(
                    id=order.id,
                    title=order.title,
                    owner_id=order.owner_id,
                    owner_name=names.get(order.owner_id) or "未知用户",
                    reviewer_id=order.reviewer_id,
                    reviewer_name=names.get(order.reviewer_id) or "未指派",
                    status=order.status,
                    phase=derive_phase(
                        order.status,
                        cut_total=cut_total,
                        queued_count=queued,
                        has_reject=order.id in reject_orders,
                    ),
                    cut_count=order.cut_count,
                    approved_count=counts.get(MixcutStatus.APPROVED, 0),
                    rejected_count=counts.get(MixcutStatus.DISCARDED, 0),
                    pending_count=counts.get(MixcutStatus.PENDING_REVIEW, 0),
                    queued_count=queued,
                    rendering_count=counts.get(MixcutStatus.RENDERING, 0),
                    failed_count=counts.get(MixcutStatus.FAILED, 0),
                    first_approved_library_asset_id=first_asset.get(order.id),
                    cover_urls=cover_urls.get(order.id, []),
                    error=order.error,
                    latest_error_code=latest_error.get(order.id),
                    created_at=order.created_at,
                    submitted_at=order.submitted_at,
                    finished_at=order.finished_at,
                )
            )
        return items

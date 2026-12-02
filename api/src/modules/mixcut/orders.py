"""混剪工单：按框架随机选材，生成时间线并投递渲染、审片与入库。"""

from __future__ import annotations

import random
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from core import audit
from core.config import get_settings
from core.context import CurrentUser
from core.exceptions import AppError
from core.logging import get_logger
from core.ports.library_ingest import IngestRequest, get_library_ingest
from core.ports.library_lookup import (
    LibraryAssetKind,
    LibraryAssetRef,
    LibraryAssetState,
    get_library_lookup,
)
from core.ports.reviewer_directory import get_reviewer_directory
from core.response import Page, PageParams
from db.base import utcnow
from infra import get_queue, get_storage
from infra.queue.base import Job
from modules.mixcut.errors import (
    MixcutFrameworkForbidden,
    MixcutFrameworkNotFound,
    MixcutIngestFailed,
    MixcutInsufficientAssets,
    MixcutInvalidFramework,
    MixcutOrderForbidden,
    MixcutOrderNotFound,
    MixcutOrderState,
    MixcutRenderBusy,
    MixcutRenderNotFound,
    MixcutRenderNotReady,
    MixcutReviewerInvalid,
    MixcutReviewInvalid,
    MixcutScopeInvalid,
)
from modules.mixcut.frameworks import MixcutFrameworkConfig, MixcutSegment
from modules.mixcut.models import (
    MixcutAsset,
    MixcutAssetProjection,
    MixcutAssetTag,
    MixcutCut,
    MixcutCutAsset,
    MixcutFramework,
    MixcutOrder,
    MixcutRender,
    MixcutReview,
)
from modules.mixcut.schema import (
    MixcutCutOut,
    MixcutEstimateOut,
    MixcutOrderOut,
    MixcutOrderReuseOut,
    MixcutOrderReviewOut,
    MixcutPickOut,
    MixcutRenderOut,
    MixcutReviewBatchOut,
    MixcutReviewerOut,
    MixcutReviewOut,
    MixcutReviewResultOut,
    MixcutShortageOut,
)
from modules.mixcut.service import validate_framework_config
from modules.mixcut.status import (
    ACTIVE_CUT_STATUSES,
    TERMINAL_CUT_STATUSES,
    MixcutStatus,
)

logger = get_logger(__name__)


@dataclass(frozen=True, slots=True)
class Candidate:
    asset_id: str
    category_id: str
    ref: LibraryAssetRef
    tag_ids: frozenset[str]


@dataclass(frozen=True, slots=True)
class Shortage:
    segment_key: str
    available: int


class MixcutOrderService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.lookup = get_library_lookup()
        self.settings = get_settings()

    async def estimate(
        self,
        actor: CurrentUser,
        *,
        framework_id: str | None,
        config: MixcutFrameworkConfig | None,
        cut_count: int,
        scope_asset_ids: Sequence[str],
        preview_seed: str | None,
    ) -> MixcutEstimateOut:
        resolved, _framework = await self._resolve_config(actor, framework_id, config)
        config = resolved
        candidates = await self._candidates(scope_asset_ids)
        by_segment = self._segment_candidates(config, candidates)
        seed = preview_seed or uuid.uuid4().hex[:12]
        generated, shortage = self._generate(config, by_segment, cut_count, seed)
        return MixcutEstimateOut(
            max_cuts=len(generated),
            preview_seed=seed,
            shortages=(
                [MixcutShortageOut(segment_key=shortage.segment_key, available=shortage.available)]
                if shortage
                else []
            ),
        )

    async def create(
        self,
        actor: CurrentUser,
        *,
        title: str | None,
        framework_id: str | None,
        config: MixcutFrameworkConfig | None,
        cut_count: int,
        scope_asset_ids: Sequence[str],
        preview_seed: str | None,
        reviewer_id: str | None,
        submit_now: bool = False,
    ) -> MixcutOrderOut:
        resolved, framework = await self._resolve_config(actor, framework_id, config)
        config = resolved
        if reviewer_id:
            await self._require_reviewer(reviewer_id)
        if submit_now:
            await self._assert_render_capacity(actor.id)
        candidates = await self._candidates(scope_asset_ids)
        by_segment = self._segment_candidates(config, candidates)
        seed = preview_seed or uuid.uuid4().hex[:12]
        generated, shortage = self._generate(config, by_segment, cut_count, seed)
        if len(generated) < cut_count:
            raise MixcutInsufficientAssets(
                details=self._shortage_details(len(generated), shortage)
            )

        scope = (
            {"mode": "ids", "assetIds": list(dict.fromkeys(scope_asset_ids))}
            if scope_asset_ids
            else {"mode": "all"}
        )
        order = MixcutOrder(
            title=(title or "").strip() or self._default_title(),
            owner_id=actor.id,
            reviewer_id=reviewer_id or actor.id,
            framework_id=framework.id if framework is not None else "",
            config=config.model_dump(by_alias=False),
            scope=scope,
            cut_count=cut_count,
            seed=seed,
            status=MixcutStatus.RENDERING if submit_now else MixcutStatus.DRAFT,
            error="",
            state_version=1 if submit_now else 0,
            submitted_at=utcnow() if submit_now else None,
        )
        self.session.add(order)
        await self.session.flush()

        cuts: list[MixcutCut] = []
        for index, picks in enumerate(generated):
            cut = MixcutCut(
                order_id=order.id,
                index=index,
                status=MixcutStatus.QUEUED,
                seed=f"{seed}:{index}",
                picks=picks,
            )
            self.session.add(cut)
            await self.session.flush()
            cuts.append(cut)
            for pick in picks:
                self.session.add(
                    MixcutCutAsset(
                        cut_id=cut.id,
                        segment_key=str(pick["segmentKey"]),
                        asset_id=str(pick["assetId"]),
                    )
                )
        renders = [self._queue_render(cut) for cut in cuts] if submit_now else []
        await self.session.commit()
        for render in renders:
            await self._enqueue(render.id)
        await audit.record(
            "mixcut.order.create",
            actor_id=actor.id,
            target_type="mixcut_order",
            target_id=order.id,
            detail={"submitted": submit_now, "cutCount": cut_count},
        )
        return await self.get(actor, order.id)

    async def list_orders(
        self,
        actor: CurrentUser,
        *,
        status: str | None,
        mine: bool,
        params: PageParams,
    ) -> Page[MixcutOrderOut]:
        stmt = select(MixcutOrder)
        if mine:
            stmt = stmt.where(MixcutOrder.owner_id == actor.id)
        elif not actor.has("mixcut:order:read:any"):
            stmt = stmt.where(
                (MixcutOrder.owner_id == actor.id) | (MixcutOrder.reviewer_id == actor.id)
            )
        if status:
            stmt = stmt.where(MixcutOrder.status == status)
        total = int(
            await self.session.scalar(select(func.count()).select_from(stmt.subquery())) or 0
        )
        orders = (
            await self.session.scalars(
                stmt.order_by(MixcutOrder.created_at.desc(), MixcutOrder.id)
                .offset(params.offset)
                .limit(params.limit)
            )
        ).all()
        return Page.create(await self._to_outs(orders), total, params)

    async def get(self, actor: CurrentUser, order_id: str) -> MixcutOrderOut:
        order = await self.session.get(MixcutOrder, order_id)
        if order is None:
            raise MixcutOrderNotFound()
        self._require_access(order, actor)
        return (await self._to_outs([order]))[0]

    async def update_draft(
        self,
        actor: CurrentUser,
        order_id: str,
        *,
        title: str | None,
        config: MixcutFrameworkConfig | None,
        cut_count: int | None,
        scope_asset_ids: Sequence[str] | None,
        reviewer_id: str | None,
    ) -> MixcutOrderOut:
        order = await self.session.get(MixcutOrder, order_id)
        if order is None:
            raise MixcutOrderNotFound()
        self._require_owner(order, actor)
        if order.status != MixcutStatus.DRAFT:
            raise MixcutOrderState(details={"reason": "只有草稿可以编辑"})
        if reviewer_id:
            await self._require_reviewer(reviewer_id)

        resolved = (
            config if config is not None else MixcutFrameworkConfig.model_validate(order.config)
        )
        next_count = cut_count or order.cut_count
        if scope_asset_ids is None:
            scope_ids = [str(item) for item in (order.scope or {}).get("assetIds", [])]
        else:
            scope_ids = list(dict.fromkeys(scope_asset_ids))
        candidates = await self._candidates(scope_ids)
        by_segment = self._segment_candidates(resolved, candidates)
        seed = uuid.uuid4().hex[:12]
        generated, shortage = self._generate(resolved, by_segment, next_count, seed)
        if len(generated) < next_count:
            raise MixcutInsufficientAssets(
                details=self._shortage_details(len(generated), shortage)
            )

        from sqlalchemy import delete

        await self.session.execute(
            delete(MixcutCutAsset).where(
                MixcutCutAsset.cut_id.in_(
                    select(MixcutCut.id).where(MixcutCut.order_id == order.id)
                )
            )
        )
        await self.session.execute(delete(MixcutCut).where(MixcutCut.order_id == order.id))
        if title is not None:
            order.title = title.strip() or order.title
        if reviewer_id is not None:
            order.reviewer_id = reviewer_id or order.reviewer_id
        order.config = resolved.model_dump(by_alias=False)
        order.scope = {"mode": "ids", "assetIds": scope_ids} if scope_ids else {"mode": "all"}
        order.cut_count = next_count
        order.seed = seed
        order.error = ""
        for index, picks in enumerate(generated):
            cut = MixcutCut(
                order_id=order.id,
                index=index,
                status=MixcutStatus.QUEUED,
                seed=f"{seed}:{index}",
                picks=picks,
            )
            self.session.add(cut)
            await self.session.flush()
            for pick in picks:
                self.session.add(
                    MixcutCutAsset(
                        cut_id=cut.id,
                        segment_key=str(pick["segmentKey"]),
                        asset_id=str(pick["assetId"]),
                    )
                )
        await self.session.commit()
        await audit.record(
            "mixcut.order.update",
            actor_id=actor.id,
            target_type="mixcut_order",
            target_id=order.id,
        )
        return await self.get(actor, order.id)

    async def submit(self, actor: CurrentUser, order_id: str) -> MixcutOrderOut:
        order = await self.session.get(MixcutOrder, order_id)
        if order is None:
            raise MixcutOrderNotFound()
        self._require_owner(order, actor)
        if order.status != MixcutStatus.DRAFT:
            raise MixcutOrderState()
        await self._assert_render_capacity(order.owner_id)
        cuts = (
            await self.session.scalars(
                select(MixcutCut).where(MixcutCut.order_id == order.id).order_by(MixcutCut.index)
            )
        ).all()
        if not cuts:
            raise MixcutOrderState(details={"reason": "工单没有可渲染的片子"})
        renders: list[MixcutRender] = []
        for cut in cuts:
            cut.status = MixcutStatus.QUEUED
            renders.append(self._queue_render(cut))
        order.status = MixcutStatus.RENDERING
        order.submitted_at = utcnow()
        order.state_version += 1
        await self.session.commit()
        for render in renders:
            await self._enqueue(render.id)
        await audit.record(
            "mixcut.order.submit",
            actor_id=actor.id,
            target_type="mixcut_order",
            target_id=order.id,
        )
        return await self.get(actor, order_id)

    async def retry_cut(self, actor: CurrentUser, cut_id: str) -> MixcutOrderOut:
        cut = await self.session.get(MixcutCut, cut_id)
        if cut is None:
            raise MixcutOrderNotFound()
        order = await self.session.get(MixcutOrder, cut.order_id)
        if order is None:
            raise MixcutOrderNotFound()
        self._require_owner(order, actor)
        if cut.status != MixcutStatus.FAILED:
            raise MixcutOrderState(details={"reason": "只有渲染失败的片子可以重试"})
        await self._assert_render_capacity(order.owner_id, exclude_order_id=order.id)
        cut.status = MixcutStatus.QUEUED
        order.status = MixcutStatus.RENDERING
        order.error = ""
        order.state_version += 1
        render = self._queue_render(cut, await self._next_attempt(cut.id))
        await self.session.commit()
        await self._enqueue(render.id)
        await audit.record(
            "mixcut.order.retry",
            actor_id=actor.id,
            target_type="mixcut_cut",
            target_id=cut.id,
            detail={"orderId": order.id},
        )
        return await self.get(actor, order.id)

    async def cancel(self, actor: CurrentUser, order_id: str) -> MixcutOrderOut:
        order = await self.session.get(MixcutOrder, order_id)
        if order is None:
            raise MixcutOrderNotFound()
        self._require_owner(order, actor)
        if order.status not in {MixcutStatus.DRAFT, MixcutStatus.RENDERING}:
            raise MixcutOrderState(details={"reason": "只有草稿或生成中的工单可以取消"})
        for render in (
            await self.session.scalars(
                select(MixcutRender).where(MixcutRender.order_id == order.id)
            )
        ).all():
            if render.temp_key:
                await get_storage().delete(render.temp_key)
                render.temp_key = ""
                render.temp_size_bytes = 0
            if render.status in {MixcutStatus.QUEUED, MixcutStatus.RENDERING}:
                render.status = MixcutStatus.DISCARDED
        for cut in (
            await self.session.scalars(select(MixcutCut).where(MixcutCut.order_id == order.id))
        ).all():
            if cut.status in ACTIVE_CUT_STATUSES:
                cut.status = MixcutStatus.DISCARDED
        order.status = MixcutStatus.DISCARDED
        order.error = "工单已取消"
        order.finished_at = utcnow()
        order.state_version += 1
        await self.session.commit()
        await audit.record(
            "mixcut.order.cancel",
            actor_id=actor.id,
            target_type="mixcut_order",
            target_id=order.id,
        )
        return await self.get(actor, order.id)

    async def video_key_for_cut(self, actor: CurrentUser, cut_id: str) -> str:
        cut = await self.session.get(MixcutCut, cut_id)
        if cut is None:
            raise MixcutRenderNotFound()
        order = await self.session.get(MixcutOrder, cut.order_id)
        if order is None:
            raise MixcutOrderNotFound()
        self._require_access(order, actor)
        temp_key = await self.session.scalar(
            select(MixcutRender.temp_key)
            .where(MixcutRender.cut_id == cut.id, MixcutRender.status == MixcutStatus.SUCCEEDED)
            .order_by(MixcutRender.attempt.desc())
            .limit(1)
        )
        if not temp_key:
            raise MixcutRenderNotFound()
        return str(temp_key)

    async def video_key(self, actor: CurrentUser, render_id: str) -> str:
        render = await self.session.get(MixcutRender, render_id)
        if render is None:
            raise MixcutRenderNotFound()
        order = await self.session.get(MixcutOrder, render.order_id)
        if order is None:
            raise MixcutOrderNotFound()
        self._require_access(order, actor)
        if not render.temp_key:
            raise MixcutRenderNotFound()
        return render.temp_key

    async def _enqueue(self, render_id: str) -> None:
        await get_queue().enqueue(
            Job(
                name="mixcut.render",
                payload={"renderId": render_id},
                idempotency_key=f"mixcut.render:{render_id}",
                max_attempts=1,
                # 队列租约要比 ffmpeg 超时多留一分钟，避免 worker 正在正常收尾时被重投。
                timeout_sec=self.settings.mixcut_render_timeout_sec + 60,
            )
        )

    async def _to_outs(self, orders: Sequence[MixcutOrder]) -> list[MixcutOrderOut]:
        if not orders:
            return []
        order_ids = [order.id for order in orders]
        cuts = (
            await self.session.scalars(
                select(MixcutCut).where(MixcutCut.order_id.in_(order_ids)).order_by(MixcutCut.index)
            )
        ).all()
        by_order: dict[str, list[MixcutCut]] = {}
        cut_ids = [cut.id for cut in cuts]
        renders = (
            (
                await self.session.scalars(
                    select(MixcutRender)
                    .where(MixcutRender.cut_id.in_(cut_ids))
                    .order_by(MixcutRender.attempt)
                )
            ).all()
            if cut_ids
            else []
        )
        latest_render: dict[str, MixcutRender] = {}
        for render in renders:
            latest_render[render.cut_id] = render
        reviews = (
            (
                await self.session.scalars(
                    select(MixcutReview)
                    .where(MixcutReview.cut_id.in_(cut_ids))
                    .order_by(MixcutReview.created_at, MixcutReview.id)
                )
            ).all()
            if cut_ids
            else []
        )
        latest_review: dict[str, MixcutReview] = {}
        for review in reviews:
            latest_review[review.cut_id] = review
        for cut in cuts:
            by_order.setdefault(cut.order_id, []).append(cut)
        return [
            MixcutOrderOut(
                id=order.id,
                title=order.title,
                owner_id=order.owner_id,
                reviewer_id=order.reviewer_id,
                framework_id=order.framework_id,
                status=order.status,
                cut_count=order.cut_count,
                state_version=order.state_version,
                error=order.error,
                config=MixcutFrameworkConfig.model_validate(order.config),
                scope_asset_ids=[str(item) for item in (order.scope or {}).get("assetIds", [])],
                cuts=[
                    MixcutCutOut(
                        id=cut.id,
                        index=cut.index,
                        status=cut.status,
                        picks=[MixcutPickOut.model_validate(pick) for pick in cut.picks],
                        render=self._render_out(latest_render.get(cut.id)),
                        review_decision=latest_review[cut.id].decision
                        if cut.id in latest_review
                        else "",
                        review_reason=latest_review[cut.id].reason
                        if cut.id in latest_review
                        else "",
                        reviewed_at=latest_review[cut.id].created_at
                        if cut.id in latest_review
                        else None,
                    )
                    for cut in by_order.get(order.id, [])
                ],
                created_at=order.created_at,
                submitted_at=order.submitted_at,
                finished_at=order.finished_at,
            )
            for order in orders
        ]

    async def reviewers(self) -> list[MixcutReviewerOut]:
        directory = get_reviewer_directory()
        if directory is None:
            return []
        rows = await directory.reviewers(self.session, "mixcut:review")
        return [MixcutReviewerOut(id=row.id, name=row.name) for row in rows]

    async def reuse(self, actor: CurrentUser, order_id: str) -> MixcutOrderReuseOut:
        order = await self.session.get(MixcutOrder, order_id)
        if order is None:
            raise MixcutOrderNotFound()
        if order.owner_id != actor.id:
            raise MixcutOrderForbidden()
        if order.status not in {
            MixcutStatus.COMPLETED,
            MixcutStatus.DISCARDED,
            MixcutStatus.FAILED,
        }:
            raise MixcutOrderState(details={"reason": "只有已结束的工单可以再来一单"})

        config = MixcutFrameworkConfig.model_validate(order.config)
        scope_ids = [str(item) for item in (order.scope or {}).get("assetIds", [])]
        kept: list[str] = []
        dropped: list[str] = []
        if scope_ids:
            rows = (
                await self.session.execute(
                    select(
                        MixcutAsset.library_asset_id,
                        MixcutAssetProjection.valid,
                    )
                    .outerjoin(
                        MixcutAssetProjection,
                        MixcutAssetProjection.library_asset_id
                        == MixcutAsset.library_asset_id,
                    )
                    .where(MixcutAsset.library_asset_id.in_(scope_ids))
                )
            ).all()
            valid = {
                str(asset_id): bool(is_valid)
                for asset_id, is_valid in rows
            }
            readable = await self.lookup.readable_ids(
                self.session,
                actor,
                [asset_id for asset_id, is_valid in valid.items() if is_valid],
            )
            for asset_id in scope_ids:
                if valid.get(asset_id) and asset_id in readable:
                    kept.append(asset_id)
                else:
                    dropped.append(asset_id)

        reviewer_id = order.reviewer_id
        directory = get_reviewer_directory()
        reviewer_ids: set[str] = set()
        if directory is not None:
            reviewer_ids = {
                row.id
                for row in await directory.reviewers(self.session, "mixcut:review")
            }
        if reviewer_id not in reviewer_ids:
            reviewer_id = actor.id

        suffix = "-再来一单"
        return MixcutOrderReuseOut(
            title=f"{order.title[: 120 - len(suffix)]}{suffix}",
            reviewer_id=reviewer_id,
            config=config,
            scope_asset_ids=kept,
            dropped_scope_asset_ids=dropped,
            cut_count=order.cut_count,
        )

    async def review_detail(self, actor: CurrentUser, order_id: str) -> MixcutOrderReviewOut:
        order = await self.session.get(MixcutOrder, order_id)
        if order is None:
            raise MixcutOrderNotFound()
        if order.reviewer_id != actor.id and not actor.has("mixcut:order:read:any"):
            raise MixcutOrderForbidden()
        cuts = (
            await self.session.scalars(
                select(MixcutCut).where(MixcutCut.order_id == order.id)
            )
        ).all()
        reviews = (
            await self.session.scalars(
                select(MixcutReview)
                .where(MixcutReview.order_id == order.id)
                .order_by(MixcutReview.created_at, MixcutReview.id)
            )
        ).all()
        return MixcutOrderReviewOut(
            order=(await self._to_outs([order]))[0],
            reviews=[
                MixcutReviewOut(
                    id=row.id,
                    order_id=row.order_id,
                    cut_id=row.cut_id,
                    render_id=row.render_id,
                    reviewer_id=row.reviewer_id,
                    decision=row.decision,
                    reason=row.reason,
                    created_at=row.created_at,
                )
                for row in reviews
            ],
            approved_count=sum(1 for cut in cuts if cut.status == MixcutStatus.APPROVED),
            rejected_count=sum(1 for cut in cuts if cut.status == MixcutStatus.DISCARDED),
            pending_count=sum(1 for cut in cuts if cut.status == MixcutStatus.PENDING_REVIEW),
        )

    async def review_orders(self, actor: CurrentUser) -> list[MixcutOrderOut]:
        stmt = (
            select(MixcutOrder)
            .where(MixcutOrder.status == MixcutStatus.PENDING_REVIEW)
            .order_by(MixcutOrder.created_at.desc())
        )
        if not actor.has("mixcut:order:read:any"):
            stmt = stmt.where(MixcutOrder.reviewer_id == actor.id)
        orders = (await self.session.scalars(stmt)).all()
        return await self._to_outs(orders)

    async def review_cut(
        self,
        actor: CurrentUser,
        cut_id: str,
        *,
        decision: str,
        reason: str,
        on_reject: str | None,
    ) -> MixcutOrderOut:
        cut = await self.session.get(MixcutCut, cut_id)
        if cut is None:
            raise MixcutOrderNotFound()
        order = await self.session.get(MixcutOrder, cut.order_id)
        if order is None:
            raise MixcutOrderNotFound()
        if order.reviewer_id != actor.id and not actor.has("mixcut:order:read:any"):
            raise MixcutOrderForbidden()
        if cut.status != MixcutStatus.PENDING_REVIEW:
            raise MixcutOrderState(details={"reason": "这条不在待审状态"})

        render_id = await self._latest_render_id(cut.id)
        pending_renders: list[MixcutRender] = []
        if decision == "approve":
            render_id = await self._approve_cut(cut, order)
        elif decision == "reject":
            if not reason.strip() or on_reject not in {"remake", "discard"}:
                raise MixcutReviewInvalid()
            if on_reject == "remake":
                await self._assert_render_capacity(
                    order.owner_id, exclude_order_id=order.id
                )
                pending_renders.append(await self._remake_cut(cut, order))
            else:
                await self._discard_cut(cut, order)
        else:
            raise MixcutReviewInvalid()

        self.session.add(
            MixcutReview(
                order_id=order.id,
                cut_id=cut.id,
                render_id=render_id,
                reviewer_id=actor.id,
                decision=decision,
                reason=reason.strip(),
            )
        )
        await self.session.flush()
        await self._finish_if_done(order)
        await self.session.commit()
        for render in pending_renders:
            await self._enqueue(render.id)
        await audit.record(
            "mixcut.review",
            actor_id=actor.id,
            target_type="mixcut_cut",
            target_id=cut.id,
            detail={"orderId": order.id, "decision": decision, "onReject": on_reject},
        )
        return await self.get(actor, order.id)

    async def approve_all(self, actor: CurrentUser, order_id: str) -> MixcutReviewBatchOut:
        order = await self.session.get(MixcutOrder, order_id)
        if order is None:
            raise MixcutOrderNotFound()
        if order.reviewer_id != actor.id and not actor.has("mixcut:order:read:any"):
            raise MixcutOrderForbidden()
        cuts = (
            await self.session.scalars(
                select(MixcutCut).where(
                    MixcutCut.order_id == order.id,
                    MixcutCut.status == MixcutStatus.PENDING_REVIEW,
                )
            )
        ).all()
        results: list[MixcutReviewResultOut] = []
        for cut in cuts:
            try:
                render_id = await self._approve_cut(cut, order)
            except AppError as exc:
                logger.warning(
                    "混剪批量入库失败 order=%s cut=%s error=%s", order.id, cut.id, exc
                )
                results.append(
                    MixcutReviewResultOut(cut_id=cut.id, ok=False, message=exc.message)
                )
                continue
            self.session.add(
                MixcutReview(
                    order_id=order.id,
                    cut_id=cut.id,
                    render_id=render_id,
                    reviewer_id=actor.id,
                    decision="approve",
                    reason="",
                )
            )
            results.append(MixcutReviewResultOut(cut_id=cut.id, ok=True))
        await self.session.flush()
        await self._finish_if_done(order)
        await self.session.commit()
        await audit.record(
            "mixcut.review.batch",
            actor_id=actor.id,
            target_type="mixcut_order",
            target_id=order.id,
            detail={"approved": sum(1 for item in results if item.ok)},
        )
        return MixcutReviewBatchOut(results=results)

    async def _approve_cut(self, cut: MixcutCut, order: MixcutOrder) -> str:
        render = await self.session.scalar(
            select(MixcutRender)
            .where(MixcutRender.cut_id == cut.id, MixcutRender.status == MixcutStatus.SUCCEEDED)
            .order_by(MixcutRender.attempt.desc())
            .limit(1)
        )
        if render is None or not render.temp_key:
            raise MixcutRenderNotReady()
        ingest = get_library_ingest()
        # 入库口按协议自行提交草稿行；确认只 flush，审片终态随外层事务一起提交。
        try:
            result = await ingest.ingest_generated(
                self.session,
                IngestRequest(
                    source_module="mixcut",
                    source_task_id=cut.id,
                    source_key=f"mixcut:{order.id}:{cut.id}:{render.id}",
                    kind=LibraryAssetKind.VIDEO,
                    owner_id=order.owner_id,
                    name=f"{order.title}-第{cut.index + 1}条",
                    storage_key=render.temp_key,
                    mime_type="video/mp4",
                ),
            )
        except Exception as exc:  # noqa: BLE001 - 入库失败必须回 502 且保持待审
            logger.exception("混剪成片入库失败 order=%s cut=%s", order.id, cut.id)
            raise MixcutIngestFailed() from exc
        if not await ingest.confirm_generated(self.session, result.asset_id):
            raise MixcutIngestFailed()
        render.library_asset_id = result.asset_id
        await get_storage().delete(render.temp_key)
        render.temp_key = ""
        render.temp_size_bytes = 0
        cut.status = MixcutStatus.APPROVED
        return render.id

    async def _remake_cut(self, cut: MixcutCut, order: MixcutOrder) -> MixcutRender:
        config = MixcutFrameworkConfig.model_validate(order.config)
        scope = [str(item) for item in (order.scope or {}).get("assetIds", [])]
        candidates = await self._candidates(scope, strict=False)
        by_segment = self._segment_candidates(config, candidates)
        seed = uuid.uuid4().hex[:12]
        generated, shortage = self._generate(
            config,
            by_segment,
            1,
            seed,
            usage=await self._usage_excluding(cut),
        )
        if not generated:
            raise MixcutInsufficientAssets(details=self._shortage_details(0, shortage))
        for render in (
            await self.session.scalars(
                select(MixcutRender).where(MixcutRender.cut_id == cut.id)
            )
        ).all():
            if render.temp_key:
                await get_storage().delete(render.temp_key)
                render.temp_key = ""
                render.temp_size_bytes = 0
        for row in (
            await self.session.scalars(
                select(MixcutCutAsset).where(MixcutCutAsset.cut_id == cut.id)
            )
        ).all():
            await self.session.delete(row)
        await self.session.flush()
        cut.picks = generated[0]
        cut.seed = seed
        cut.status = MixcutStatus.QUEUED
        order.status = MixcutStatus.RENDERING
        order.state_version += 1
        for pick in generated[0]:
            self.session.add(
                MixcutCutAsset(
                    cut_id=cut.id,
                    segment_key=str(pick["segmentKey"]),
                    asset_id=str(pick["assetId"]),
                )
            )
        render = self._queue_render(cut, await self._next_attempt(cut.id))
        await self.session.flush()
        return render

    async def _discard_cut(self, cut: MixcutCut, order: MixcutOrder) -> None:
        for render in (
            await self.session.scalars(select(MixcutRender).where(MixcutRender.cut_id == cut.id))
        ).all():
            if render.temp_key:
                await get_storage().delete(render.temp_key)
                render.temp_key = ""
                render.temp_size_bytes = 0
        cut.status = MixcutStatus.DISCARDED
        order.status = MixcutStatus.PENDING_REVIEW

    async def _finish_if_done(self, order: MixcutOrder) -> None:
        statuses = (
            await self.session.scalars(
                select(MixcutCut.status).where(MixcutCut.order_id == order.id)
            )
        ).all()
        if not statuses or any(status not in TERMINAL_CUT_STATUSES for status in statuses):
            return
        order.status = (
            MixcutStatus.COMPLETED
            if MixcutStatus.APPROVED in statuses
            else MixcutStatus.DISCARDED
        )
        order.finished_at = utcnow()
        order.state_version += 1

    def _render_out(self, render: MixcutRender | None) -> MixcutRenderOut | None:
        if render is None:
            return None
        return MixcutRenderOut(
            id=render.id,
            attempt=render.attempt,
            status=render.status,
            progress=render.progress,
            video_url=(
                f"{self.settings.api_prefix}/mixcut/renders/{render.id}/video"
                if render.temp_key
                else None
            ),
            library_asset_id=render.library_asset_id,
            duration_sec=render.duration,
            error=render.error,
        )

    @staticmethod
    def _shortage_details(generated: int, shortage: Shortage | None) -> dict[str, object]:
        return {
            "maxCuts": generated,
            "shortages": (
                [{"segmentKey": shortage.segment_key, "available": shortage.available}]
                if shortage
                else []
            ),
        }

    def _default_title(self) -> str:
        return f"未命名工单-{datetime.now(UTC).date().isoformat()}"

    def _queue_render(self, cut: MixcutCut, attempt: int = 1) -> MixcutRender:
        render = MixcutRender(
            cut_id=cut.id,
            order_id=cut.order_id,
            attempt=attempt,
            status=MixcutStatus.QUEUED,
            progress=0,
            temp_key="",
            error_code="",
            error="",
            library_asset_id="",
        )
        self.session.add(render)
        return render

    async def _next_attempt(self, cut_id: str) -> int:
        current = await self.session.scalar(
            select(MixcutRender.attempt)
            .where(MixcutRender.cut_id == cut_id)
            .order_by(MixcutRender.attempt.desc())
            .limit(1)
        )
        return int(current or 0) + 1

    async def _latest_render_id(self, cut_id: str) -> str:
        return str(
            await self.session.scalar(
                select(MixcutRender.id)
                .where(MixcutRender.cut_id == cut_id)
                .order_by(MixcutRender.attempt.desc())
                .limit(1)
            )
            or ""
        )

    async def _usage_excluding(self, cut: MixcutCut) -> dict[str, int]:
        usage: dict[str, int] = {}
        rows = (
            await self.session.scalars(
                select(MixcutCut).where(
                    MixcutCut.order_id == cut.order_id,
                    MixcutCut.id != cut.id,
                    MixcutCut.status != MixcutStatus.DISCARDED,
                )
            )
        ).all()
        for row in rows:
            for pick in row.picks or []:
                asset_id = str(pick.get("assetId") or "")
                if asset_id:
                    usage[asset_id] = usage.get(asset_id, 0) + 1
        return usage

    async def _require_reviewer(self, reviewer_id: str) -> None:
        directory = get_reviewer_directory()
        if directory is None:
            raise MixcutReviewerInvalid()
        rows = await directory.reviewers(self.session, "mixcut:review")
        if reviewer_id not in {row.id for row in rows}:
            raise MixcutReviewerInvalid()

    async def _resolve_config(
        self,
        actor: CurrentUser,
        framework_id: str | None,
        config: MixcutFrameworkConfig | None,
    ) -> tuple[MixcutFrameworkConfig, MixcutFramework | None]:
        if config is not None:
            await validate_framework_config(self.session, self.lookup, config)
            return config, None
        if not framework_id:
            raise MixcutInvalidFramework(details={"reason": "缺少框架或自定义配置"})
        framework = await self._load_framework(framework_id, actor)
        resolved = MixcutFrameworkConfig.model_validate(framework.config)
        await validate_framework_config(self.session, self.lookup, resolved)
        return resolved, framework

    async def _load_framework(self, framework_id: str, actor: CurrentUser) -> MixcutFramework:
        framework = await self.session.get(MixcutFramework, framework_id)
        if framework is None:
            raise MixcutFrameworkNotFound()
        if framework.owner_id != actor.id and not actor.has("mixcut:framework:manage:any"):
            raise MixcutFrameworkForbidden()
        return framework

    async def _assert_render_capacity(
        self, owner_id: str, *, exclude_order_id: str = ""
    ) -> None:
        limit = self.settings.mixcut_max_rendering_orders_per_user
        if limit <= 0:
            return
        stmt = select(func.count()).select_from(MixcutOrder).where(
            MixcutOrder.owner_id == owner_id,
            MixcutOrder.status == MixcutStatus.RENDERING,
        )
        if exclude_order_id:
            stmt = stmt.where(MixcutOrder.id != exclude_order_id)
        active = int(await self.session.scalar(stmt) or 0)
        if active >= limit:
            raise MixcutRenderBusy(details={"limit": limit, "active": active})

    def _require_owner(self, order: MixcutOrder, actor: CurrentUser) -> None:
        if order.owner_id != actor.id:
            raise MixcutOrderForbidden()

    def _require_access(self, order: MixcutOrder, actor: CurrentUser) -> None:
        if (
            order.owner_id != actor.id
            and order.reviewer_id != actor.id
            and not actor.has("mixcut:order:read:any")
        ):
            raise MixcutOrderForbidden()

    async def _candidates(
        self, scope_asset_ids: Sequence[str], *, strict: bool = True
    ) -> dict[tuple[str, str], Candidate]:
        """按**原片 + 类别**折叠引用：同一原片在不同类别下各算一个候选。

        判据是「该原片存在一条类别匹配的引用」——类别与标签都只取自该类别下的
        引用，不会把别的类别的标签并进来，也不会「先读到哪条就用哪条类别」。
        这样同一原片先加入前段、再加入后段时，两个类别的段候选都能拿到它，且
        标签互不污染。段候选池的完整语义（产品/文件夹/标签叠加）由后续工单接管。

        结果按 `library_asset_id, created_at, id` 排序读取，避免依赖物理行序。
        """
        wanted = list(dict.fromkeys(scope_asset_ids))
        stmt = select(MixcutAsset)
        if wanted:
            stmt = stmt.where(MixcutAsset.library_asset_id.in_(wanted))
        stmt = stmt.order_by(
            MixcutAsset.library_asset_id, MixcutAsset.created_at, MixcutAsset.id
        )
        rows = (await self.session.scalars(stmt)).all()
        present = {row.library_asset_id for row in rows}
        if wanted:
            missing = [asset_id for asset_id in wanted if asset_id not in present]
            if missing and strict:
                raise MixcutScopeInvalid(details={"assetIds": missing[:20]})

        ordered_ids = [asset_id for asset_id in wanted if asset_id in present]
        refs = await self.lookup.get_many(self.session, ordered_ids)
        # 标签先按「引用 id」收，再归并到「原片 + 类别」：只并同类别的引用标签。
        reference_key = {row.id: (row.library_asset_id, row.category_id) for row in rows}
        tags_by_key: dict[tuple[str, str], set[str]] = {}
        if reference_key:
            tag_rows = (
                await self.session.execute(
                    select(MixcutAssetTag.mixcut_asset_id, MixcutAssetTag.tag_id).where(
                        MixcutAssetTag.mixcut_asset_id.in_(list(reference_key))
                    )
                )
            ).all()
            for reference_id, tag_id in tag_rows:
                key = reference_key.get(str(reference_id))
                if key is not None:
                    tags_by_key.setdefault(key, set()).add(str(tag_id))

        result: dict[tuple[str, str], Candidate] = {}
        for row in rows:
            ref = refs.get(row.library_asset_id)
            if ref is None or ref.state != LibraryAssetState.ACTIVE:
                continue
            key = (row.library_asset_id, row.category_id)
            if key in result:
                continue
            result[key] = Candidate(
                asset_id=row.library_asset_id,
                category_id=row.category_id,
                ref=ref,
                tag_ids=frozenset(tags_by_key.get(key, set())),
            )
        return result

    def _segment_candidates(
        self,
        config: MixcutFrameworkConfig,
        candidates: dict[tuple[str, str], Candidate],
    ) -> dict[str, list[Candidate]]:
        result: dict[str, list[Candidate]] = {}
        for segment in config.segments:
            pool: list[Candidate] = []
            for candidate in candidates.values():
                if candidate.category_id != segment.category_id:
                    continue
                if segment.mode == "manual":
                    if candidate.asset_id not in segment.asset_ids:
                        continue
                elif segment.tag_ids and not candidate.tag_ids.intersection(segment.tag_ids):
                    continue
                pool.append(candidate)
            result[segment.key] = sorted(pool, key=lambda item: item.asset_id)
        return result

    def _generate(
        self,
        config: MixcutFrameworkConfig,
        by_segment: dict[str, list[Candidate]],
        cut_count: int,
        seed: str,
        *,
        usage: dict[str, int] | None = None,
    ) -> tuple[list[list[dict[str, object]]], Shortage | None]:
        cap = max(1, config.limits.asset_max_uses_per_order)
        usage = dict(usage or {})
        generated: list[list[dict[str, object]]] = []

        for index in range(cut_count):
            rng = random.Random(f"{seed}:{index}")
            used: set[str] = set()
            picks: list[dict[str, object]] = []
            for segment in config.segments:
                pool = [
                    candidate
                    for candidate in by_segment.get(segment.key, [])
                    if candidate.asset_id not in used and usage.get(candidate.asset_id, 0) < cap
                ]
                if not pool:
                    return generated, Shortage(
                        segment_key=segment.key,
                        available=len(by_segment.get(segment.key, [])),
                    )
                candidate = rng.choice(pool)
                used.add(candidate.asset_id)
                usage[candidate.asset_id] = usage.get(candidate.asset_id, 0) + 1
                picks.append(self._pick(segment, candidate))
            generated.append(picks)
        return generated, None

    def _pick(self, segment: MixcutSegment, candidate: Candidate) -> dict[str, object]:
        return {
            "segmentKey": segment.key,
            "categoryId": segment.category_id,
            "assetId": candidate.asset_id,
            "name": candidate.ref.name,
            "durationSec": (
                candidate.ref.duration_ms / 1000 if candidate.ref.duration_ms else None
            ),
            "width": candidate.ref.width or None,
            "height": candidate.ref.height or None,
            "hasAudio": candidate.ref.has_audio,
        }

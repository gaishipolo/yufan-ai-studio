"""混剪工单：按框架随机选材，生成一批时间线；本期只落库，不渲染。"""

from __future__ import annotations

import random
import uuid
from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from core.config import get_settings
from core.context import CurrentUser
from core.ports.library_ingest import IngestRequest, get_library_ingest
from core.ports.library_lookup import (
    LibraryAssetKind,
    LibraryAssetRef,
    LibraryAssetState,
    get_library_lookup,
)
from infra import get_queue, get_storage
from infra.queue.base import Job
from modules.mixcut.errors import (
    MixcutFrameworkForbidden,
    MixcutFrameworkNotFound,
    MixcutInsufficientAssets,
    MixcutInvalidFramework,
    MixcutOrderForbidden,
    MixcutOrderNotFound,
    MixcutOrderState,
    MixcutRenderNotFound,
    MixcutRenderNotReady,
    MixcutReviewInvalid,
    MixcutScopeInvalid,
)
from modules.mixcut.frameworks import MixcutFrameworkConfig, MixcutSegment
from modules.mixcut.models import (
    MixcutAsset,
    MixcutAssetTag,
    MixcutCut,
    MixcutCutAsset,
    MixcutFramework,
    MixcutOrder,
    MixcutRender,
)
from modules.mixcut.schema import (
    MixcutCutOut,
    MixcutEstimateOut,
    MixcutOrderOut,
    MixcutPickOut,
    MixcutRenderOut,
    MixcutReviewBatchOut,
    MixcutReviewResultOut,
    MixcutShortageOut,
)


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
    ) -> MixcutOrderOut:
        resolved, framework = await self._resolve_config(actor, framework_id, config)
        config = resolved
        candidates = await self._candidates(scope_asset_ids)
        by_segment = self._segment_candidates(config, candidates)
        seed = preview_seed or uuid.uuid4().hex[:12]
        generated, shortage = self._generate(config, by_segment, cut_count, seed)
        if len(generated) < cut_count:
            raise MixcutInsufficientAssets(
                details={
                    "maxCuts": len(generated),
                    "shortages": (
                        [
                            {
                                "segmentKey": shortage.segment_key,
                                "available": shortage.available,
                            }
                        ]
                        if shortage
                        else []
                    ),
                }
            )

        scope = (
            {"mode": "ids", "assetIds": list(dict.fromkeys(scope_asset_ids))}
            if scope_asset_ids
            else {"mode": "all"}
        )
        order = MixcutOrder(
            title=(title or "").strip()
            or (framework.name if framework is not None else "自定义工单"),
            owner_id=actor.id,
            reviewer_id=reviewer_id or actor.id,
            framework_id=framework.id if framework is not None else "",
            config=config.model_dump(by_alias=False),
            scope=scope,
            cut_count=cut_count,
            seed=seed,
            status="draft",
            error="",
        )
        self.session.add(order)
        await self.session.flush()

        for index, picks in enumerate(generated):
            cut = MixcutCut(
                order_id=order.id,
                index=index,
                status="queued",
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
        return await self.get(actor, order.id)

    async def list(self, actor: CurrentUser) -> list[MixcutOrderOut]:
        stmt = select(MixcutOrder).order_by(MixcutOrder.created_at.desc())
        if not actor.has("mixcut:order:read:any"):
            stmt = stmt.where(
                (MixcutOrder.owner_id == actor.id) | (MixcutOrder.reviewer_id == actor.id)
            )
        orders = (await self.session.scalars(stmt)).all()
        return await self._to_outs(orders)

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
        if order.owner_id != actor.id:
            raise MixcutOrderForbidden()
        if order.status != "draft":
            raise MixcutOrderState(details={"reason": "只有草稿可以编辑"})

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
                details={
                    "maxCuts": len(generated),
                    "shortages": (
                        [
                            {
                                "segmentKey": shortage.segment_key,
                                "available": shortage.available,
                            }
                        ]
                        if shortage
                        else []
                    ),
                }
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
                status="queued",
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
        return await self.get(actor, order.id)

    async def submit(self, actor: CurrentUser, order_id: str) -> MixcutOrderOut:
        order = await self.session.get(MixcutOrder, order_id)
        if order is None:
            raise MixcutOrderNotFound()
        if order.owner_id != actor.id:
            raise MixcutOrderForbidden()
        if order.status != "draft":
            raise MixcutOrderState()
        cuts = (
            await self.session.scalars(
                select(MixcutCut).where(MixcutCut.order_id == order.id).order_by(MixcutCut.index)
            )
        ).all()
        if not cuts:
            raise MixcutOrderState(details={"reason": "工单没有可渲染的片子"})
        renders: list[MixcutRender] = []
        for cut in cuts:
            cut.status = "queued"
            render = MixcutRender(
                cut_id=cut.id,
                order_id=order.id,
                attempt=1,
                status="queued",
                progress=0,
                temp_key="",
                error_code="",
                error="",
                library_asset_id="",
            )
            self.session.add(render)
            renders.append(render)
        order.status = "rendering"
        await self.session.commit()
        for render in renders:
            await self._enqueue(render.id)
        return await self.get(actor, order_id)

    async def retry_cut(self, actor: CurrentUser, cut_id: str) -> MixcutOrderOut:
        cut = await self.session.get(MixcutCut, cut_id)
        if cut is None:
            raise MixcutOrderNotFound()
        order = await self.session.get(MixcutOrder, cut.order_id)
        if order is None:
            raise MixcutOrderNotFound()
        self._require_access(order, actor)
        if cut.status != "failed":
            raise MixcutOrderState(details={"reason": "只有渲染失败的片子可以重试"})
        next_attempt = (
            int(
                await self.session.scalar(
                    select(MixcutRender.attempt)
                    .where(MixcutRender.cut_id == cut.id)
                    .order_by(MixcutRender.attempt.desc())
                    .limit(1)
                )
                or 0
            )
            + 1
        )
        cut.status = "queued"
        order.status = "rendering"
        order.error = ""
        render = MixcutRender(
            cut_id=cut.id,
            order_id=order.id,
            attempt=next_attempt,
            status="queued",
            progress=0,
            temp_key="",
            error_code="",
            error="",
            library_asset_id="",
        )
        self.session.add(render)
        await self.session.commit()
        await self._enqueue(render.id)
        return await self.get(actor, order.id)

    async def cancel(self, actor: CurrentUser, order_id: str) -> MixcutOrderOut:
        order = await self.session.get(MixcutOrder, order_id)
        if order is None:
            raise MixcutOrderNotFound()
        if order.owner_id != actor.id and not actor.has("mixcut:order:read:any"):
            raise MixcutOrderForbidden()
        if order.status not in {"draft", "rendering"}:
            raise MixcutOrderState(details={"reason": "只有草稿或生成中的工单可以取消"})
        for render in (
            await self.session.scalars(
                select(MixcutRender).where(MixcutRender.order_id == order.id)
            )
        ).all():
            if render.temp_key:
                await get_storage().delete(render.temp_key)
                render.temp_key = ""
            if render.status in {"queued", "rendering"}:
                render.status = "discarded"
        for cut in (
            await self.session.scalars(select(MixcutCut).where(MixcutCut.order_id == order.id))
        ).all():
            if cut.status in {"queued", "rendering", "pending_review"}:
                cut.status = "discarded"
        order.status = "discarded"
        order.error = "工单已取消"
        await self.session.commit()
        return await self.get(actor, order.id)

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
                timeout_sec=900,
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
                config=MixcutFrameworkConfig.model_validate(order.config),
                scope_asset_ids=[str(item) for item in (order.scope or {}).get("assetIds", [])],
                cuts=[
                    MixcutCutOut(
                        id=cut.id,
                        index=cut.index,
                        status=cut.status,
                        picks=[MixcutPickOut.model_validate(pick) for pick in cut.picks],
                        render=self._render_out(latest_render.get(cut.id)),
                    )
                    for cut in by_order.get(order.id, [])
                ],
                created_at=order.created_at,
            )
            for order in orders
        ]

    async def review_orders(self, actor: CurrentUser) -> list[MixcutOrderOut]:
        stmt = (
            select(MixcutOrder)
            .where(MixcutOrder.status == "pending_review")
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
        if cut.status != "pending_review":
            raise MixcutOrderState(details={"reason": "这条不在待审状态"})

        if decision == "approve":
            await self._approve_cut(cut, order)
        elif decision == "reject":
            if not reason.strip() or on_reject not in {"remake", "discard"}:
                raise MixcutReviewInvalid()
            if on_reject == "remake":
                await self._remake_cut(cut, order)
            else:
                await self._discard_cut(cut, order)
        else:
            raise MixcutReviewInvalid()

        await self.session.flush()
        await self._finish_if_done(order)
        await self.session.commit()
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
                    MixcutCut.status == "pending_review",
                )
            )
        ).all()
        results: list[MixcutReviewResultOut] = []
        for cut in cuts:
            try:
                await self._approve_cut(cut, order)
                results.append(MixcutReviewResultOut(cut_id=cut.id, ok=True))
            except Exception as exc:  # noqa: BLE001 - 逐条返回失败，不能吞掉其它条
                results.append(MixcutReviewResultOut(cut_id=cut.id, ok=False, message=str(exc)))
        await self.session.flush()
        await self._finish_if_done(order)
        await self.session.commit()
        return MixcutReviewBatchOut(results=results)

    async def _approve_cut(self, cut: MixcutCut, order: MixcutOrder) -> None:
        render = await self.session.scalar(
            select(MixcutRender)
            .where(MixcutRender.cut_id == cut.id, MixcutRender.status == "succeeded")
            .order_by(MixcutRender.attempt.desc())
            .limit(1)
        )
        if render is None or not render.temp_key:
            raise MixcutRenderNotReady()
        ingest = get_library_ingest()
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
        if not await ingest.confirm_generated(self.session, result.asset_id):
            raise MixcutRenderNotReady(details={"reason": "入库后确认失败"})
        render.library_asset_id = result.asset_id
        await get_storage().delete(render.temp_key)
        render.temp_key = ""
        cut.status = "approved"

    async def _remake_cut(self, cut: MixcutCut, order: MixcutOrder) -> None:
        config = MixcutFrameworkConfig.model_validate(order.config)
        scope = [str(item) for item in (order.scope or {}).get("assetIds", [])]
        candidates = await self._candidates(scope)
        by_segment = self._segment_candidates(config, candidates)
        seed = uuid.uuid4().hex[:12]
        generated, shortage = self._generate(config, by_segment, 1, seed)
        if not generated:
            raise MixcutInsufficientAssets(
                details={
                    "maxCuts": 0,
                    "shortages": (
                        [
                            {
                                "segmentKey": shortage.segment_key,
                                "available": shortage.available,
                            }
                        ]
                        if shortage
                        else []
                    ),
                }
            )
        previous = await self.session.scalars(
            select(MixcutRender).where(MixcutRender.cut_id == cut.id)
        )
        for render in previous.all():
            if render.temp_key:
                await get_storage().delete(render.temp_key)
        await self.session.execute(select(MixcutCutAsset).where(MixcutCutAsset.cut_id == cut.id))
        for row in (
            await self.session.scalars(
                select(MixcutCutAsset).where(MixcutCutAsset.cut_id == cut.id)
            )
        ).all():
            await self.session.delete(row)
        cut.picks = generated[0]
        cut.seed = seed
        cut.status = "queued"
        order.status = "rendering"
        for pick in generated[0]:
            self.session.add(
                MixcutCutAsset(
                    cut_id=cut.id,
                    segment_key=str(pick["segmentKey"]),
                    asset_id=str(pick["assetId"]),
                )
            )
        next_attempt = (
            int(
                await self.session.scalar(
                    select(MixcutRender.attempt)
                    .where(MixcutRender.cut_id == cut.id)
                    .order_by(MixcutRender.attempt.desc())
                    .limit(1)
                )
                or 0
            )
            + 1
        )
        render = MixcutRender(
            cut_id=cut.id,
            order_id=order.id,
            attempt=next_attempt,
            status="queued",
            progress=0,
            temp_key="",
            error_code="",
            error="",
            library_asset_id="",
        )
        self.session.add(render)
        await self.session.commit()
        await self._enqueue(render.id)

    async def _discard_cut(self, cut: MixcutCut, order: MixcutOrder) -> None:
        for render in (
            await self.session.scalars(select(MixcutRender).where(MixcutRender.cut_id == cut.id))
        ).all():
            if render.temp_key:
                await get_storage().delete(render.temp_key)
                render.temp_key = ""
        cut.status = "discarded"
        order.status = "pending_review"

    async def _finish_if_done(self, order: MixcutOrder) -> None:
        statuses = (
            await self.session.scalars(
                select(MixcutCut.status).where(MixcutCut.order_id == order.id)
            )
        ).all()
        if not statuses or any(status not in {"approved", "discarded"} for status in statuses):
            return
        order.status = "completed" if "approved" in statuses else "discarded"

    def _render_out(self, render: MixcutRender | None) -> MixcutRenderOut | None:
        if render is None:
            return None
        return MixcutRenderOut(
            id=render.id,
            status=render.status,
            progress=render.progress,
            video_url=(
                f"{self.settings.api_prefix}/mixcut/renders/{render.id}/video"
                if render.temp_key
                else None
            ),
            library_asset_id=render.library_asset_id,
            error=render.error,
        )

    async def _resolve_config(
        self,
        actor: CurrentUser,
        framework_id: str | None,
        config: MixcutFrameworkConfig | None,
    ) -> tuple[MixcutFrameworkConfig, MixcutFramework | None]:
        if config is not None:
            return config, None
        if not framework_id:
            raise MixcutInvalidFramework(details={"reason": "缺少框架或自定义配置"})
        framework = await self._load_framework(framework_id, actor)
        return MixcutFrameworkConfig.model_validate(framework.config), framework

    async def _load_framework(self, framework_id: str, actor: CurrentUser) -> MixcutFramework:
        framework = await self.session.get(MixcutFramework, framework_id)
        if framework is None:
            raise MixcutFrameworkNotFound()
        if framework.owner_id != actor.id and not actor.has("mixcut:framework:manage:any"):
            raise MixcutFrameworkForbidden()
        return framework

    def _require_access(self, order: MixcutOrder, actor: CurrentUser) -> None:
        if (
            order.owner_id != actor.id
            and order.reviewer_id != actor.id
            and not actor.has("mixcut:order:read:any")
        ):
            raise MixcutOrderForbidden()

    async def _candidates(self, scope_asset_ids: Sequence[str]) -> dict[str, Candidate]:
        rows = (await self.session.scalars(select(MixcutAsset))).all()
        by_id = {row.library_asset_id: row for row in rows}
        if scope_asset_ids:
            missing = [asset_id for asset_id in scope_asset_ids if asset_id not in by_id]
            if missing:
                raise MixcutScopeInvalid(details={"assetIds": missing[:20]})
            rows = [by_id[asset_id] for asset_id in dict.fromkeys(scope_asset_ids)]

        ids = [row.library_asset_id for row in rows]
        refs = await self.lookup.get_many(self.session, ids)
        tag_rows = (
            await self.session.execute(
                select(MixcutAssetTag.library_asset_id, MixcutAssetTag.tag_id).where(
                    MixcutAssetTag.library_asset_id.in_(ids)
                )
            )
        ).all()
        tags_by_asset: dict[str, set[str]] = {}
        for asset_id, tag_id in tag_rows:
            tags_by_asset.setdefault(asset_id, set()).add(tag_id)

        result: dict[str, Candidate] = {}
        for row in rows:
            ref = refs.get(row.library_asset_id)
            if ref is None or ref.state != LibraryAssetState.ACTIVE:
                continue
            result[row.library_asset_id] = Candidate(
                asset_id=row.library_asset_id,
                category_id=row.category_id,
                ref=ref,
                tag_ids=frozenset(tags_by_asset.get(row.library_asset_id, set())),
            )
        return result

    def _segment_candidates(
        self,
        config: MixcutFrameworkConfig,
        candidates: dict[str, Candidate],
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
    ) -> tuple[list[list[dict[str, object]]], Shortage | None]:
        cap = max(1, config.limits.asset_max_uses_per_order)
        usage: dict[str, int] = {}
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

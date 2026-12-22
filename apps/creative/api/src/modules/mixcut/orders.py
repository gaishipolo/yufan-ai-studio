"""混剪工单：按段级候选池随机选材，生成时间线并投递渲染、审片与入库。

**产品在工单上，框架只存配方**：每段候选池 = 工单产品 + 段类别（硬边界）
+ 文件夹子树 / 标签（软边界）。下单时把每段去重后的原片池冻结进
`mixcut_segment_pools`，之后目录移动或引用删除都不影响这张工单。
"""

from __future__ import annotations

import asyncio
import hashlib
import random
import tempfile
import uuid
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from core import audit
from core.config import get_settings
from core.context import CurrentUser
from core.exceptions import AppError, BadRequest, Unavailable
from core.logging import get_logger
from core.ports.library_lookup import (
    LibraryAssetKind,
    LibraryAssetRef,
    LibraryAssetState,
    get_library_lookup,
)
from core.ports.org_directory import user_names
from core.ports.reviewer_directory import get_reviewer_directory
from core.response import Page, PageParams
from core.serving import Served
from db.base import utcnow
from infra import get_queue, get_storage
from infra.asr import ASR_MODEL_NAME, AsrUnavailable
from infra.asr import get_status as get_asr_status
from infra.media_probe import create_preview
from infra.queue.base import Job
from infra.storage.media_url import browser_media_url
from modules.mixcut import transcripts as transcript_cache
from modules.mixcut.errors import (
    MixcutFrameworkForbidden,
    MixcutFrameworkNotFound,
    MixcutInsufficientAssets,
    MixcutInvalidFramework,
    MixcutOrderForbidden,
    MixcutOrderNotFound,
    MixcutOrderState,
    MixcutProductArchived,
    MixcutProductNotFound,
    MixcutRenderBusy,
    MixcutRenderNotFound,
    MixcutRenderNotReady,
    MixcutReuseMismatch,
    MixcutReviewerInvalid,
    MixcutReviewInvalid,
)
from modules.mixcut.frameworks import (
    MixcutFrameworkLimits,
    MixcutOrderConfig,
    MixcutOrderSegment,
    as_order_config,
    load_framework_config,
    load_order_config,
)
from modules.mixcut.lifecycle import finish_order_if_done, ingest_cut_video
from modules.mixcut.models import (
    MixcutAsset,
    MixcutCategory,
    MixcutCut,
    MixcutCutAsset,
    MixcutFolder,
    MixcutFramework,
    MixcutOrder,
    MixcutProduct,
    MixcutRender,
    MixcutReview,
    MixcutSegmentPool,
    MixcutSubmitLock,
)
from modules.mixcut.pools import (
    PoolAsset,
    SegmentPool,
    resolve_pool_preview,
    resolve_pools,
    validate_segment_ranges,
)
from modules.mixcut.scene import read_boundaries
from modules.mixcut.schema import (
    MixcutCutOut,
    MixcutCutSubtitleCueOut,
    MixcutCutSubtitleOut,
    MixcutEstimateOut,
    MixcutLibraryCutOut,
    MixcutLibraryPageOut,
    MixcutLibraryProductOut,
    MixcutOrderOut,
    MixcutOrderReuseOut,
    MixcutOrderReviewOut,
    MixcutPickOut,
    MixcutPoolAssetOut,
    MixcutPoolPreviewOut,
    MixcutRenderOut,
    MixcutReviewBatchOut,
    MixcutReviewerOut,
    MixcutReviewOut,
    MixcutReviewResultOut,
    MixcutSegmentCountOut,
    MixcutSegmentEstimateOut,
    MixcutShortageOut,
    MixcutVoiceoverStatusOut,
)
from modules.mixcut.scope_config import ScopeLimits, get_scope_limits
from modules.mixcut.service import validate_framework_config
from modules.mixcut.status import (
    ACTIVE_CUT_STATUSES,
    MixcutRenderKind,
    MixcutStatus,
)
from modules.mixcut.subtitle import cues_from_records, is_valid_srt
from modules.mixcut.transcripts import VoiceoverIndex

logger = get_logger(__name__)

#: prepare 返回失败素材 id 的上限（前端展示/重试用，不是业务上限）。
VOICEOVER_FAILED_IDS_LIMIT = 50

#: 视觉扰动六档 → 相对中性幅度的缩放比例（D5）。
#: 最强=1.0（放大 7–10%、旋转 0.3–0.6°、调色、提速 2–3%）；
#: 向下按 20/40/60/80% 缩放；none=0（无 effects、无倍速）。
VISUAL_LEVEL_SCALE: dict[str, float] = {
    "none": 0.0,
    "weakest": 0.2,
    "weak": 0.4,
    "mid": 0.6,
    "strong": 0.8,
    "strongest": 1.0,
}

@dataclass(frozen=True, slots=True)
class Shortage:
    segment_key: str
    available: int
    missing: int
    #: 段级缺口之外的原因（v1 旧配置兜底）：没有它，details 只剩空 segmentKey。
    reason: str = ""


class MixcutOrderService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.lookup = get_library_lookup()
        self.settings = get_settings()

    async def estimate(
        self,
        actor: CurrentUser,
        *,
        product_id: str,
        framework_id: str | None,
        config: MixcutOrderConfig | None,
        cut_count: int,
        preview_seed: str | None,
    ) -> MixcutEstimateOut:
        resolved = await self._resolve_config(actor, product_id, framework_id, config)
        pools = await self._pools(actor, product_id, resolved)
        (
            pools,
            voiceover_status,
            voiceover_index,
            _prior_index,
            voiceover_reason,
        ) = await self._voiceover_selection(resolved, pools)
        seed = preview_seed or uuid.uuid4().hex[:12]
        visual_scale = VISUAL_LEVEL_SCALE[resolved.dedupe.visual_level]
        cut_effects = self._cut_effects_for(resolved, seed, cut_count)
        # estimate 必须与 create 用同一批 picks：镜头边界（片段入点）无条件读取，
        # 否则「预估看到的组合 ≠ 建单组合」，组合唯一/同区间检查就会对不上。
        boundaries = await self._scene_boundaries(pools)
        generated, shortage = self._generate(
            resolved,
            pools,
            cut_count,
            seed,
            boundaries=boundaries,
            cut_effects=cut_effects,
            voiceover_index=voiceover_index,
        )
        shortage = self._merge_shortage(shortage, voiceover_reason)
        # 0 = 不限：本段不构成瓶颈，按请求条数展示；>0 才是「候选数 × 上限」。
        cap_value = resolved.limits.asset_max_uses_per_order
        limits = get_scope_limits()
        cut_max_duration_sec = self._effective_cut_max_duration_sec(resolved, limits)
        # 视觉档位的倍率在 [1+0.02×scale, 1+0.03×scale] 内随机：最小时长用
        # 1+0.03×scale，最大时长用 1+0.02×scale，两端取并集罩住实际倍率。
        speed_multipliers = (
            (1.0 + 0.03 * visual_scale, 1.0 + 0.02 * visual_scale)
            if visual_scale > 0
            else (1.0,)
        )
        durations = {
            segment.key: self._combined_duration_bounds(
                segment,
                pools[segment.key].assets,
                limits,
                cut_max_duration_sec,
                speed_multipliers,
            )
            for segment in resolved.segments
        }
        segments = [
            MixcutSegmentEstimateOut(
                segment_key=segment.key,
                category_id=segment.category_id,
                candidate_count=pools[segment.key].count,
                include_count=len(segment.include_asset_ids),
                exclude_count=len(segment.exclude_asset_ids),
                max_cuts=(
                    cut_count
                    if cap_value <= 0
                    else pools[segment.key].count * cap_value
                ),
                shortage=(
                    0
                    if cap_value <= 0
                    else max(0, cut_count - pools[segment.key].count * cap_value)
                ),
                min_duration_sec=durations[segment.key][0],
                max_duration_sec=durations[segment.key][1],
            )
            for segment in resolved.segments
        ]
        # 成片时长区间 = 各段区间之和；有一段时长未知，整条就说不准。
        # 上界还要压到单条成片的时长上限 —— 选材时凑不出的组合不会真的渲出来。
        bounds = list(durations.values())
        min_total: float | None = None
        max_total: float | None = None
        if bounds and all(
            low is not None and high is not None for low, high in bounds
        ):
            low_total = sum(low for low, _ in bounds if low is not None)
            high_total = min(
                sum(high for _, high in bounds if high is not None),
                cut_max_duration_sec,
            )
            if low_total <= high_total:
                min_total, max_total = low_total, high_total
            # 各段最短的都超上限 → 这条成片根本凑不出来（估算已报缺口），
            # 时长区间无从说起，不给一个自相矛盾的数字。
        return MixcutEstimateOut(
            max_cuts=len(generated),
            preview_seed=seed,
            segments=segments,
            min_duration_sec=min_total,
            max_duration_sec=max_total,
            # 生效的成片时长上限：界面要显示「当前上限多少秒」，
            # 也让「继承全局」这件事对用户可见
            cut_max_duration_sec=cut_max_duration_sec,
            # 运维全局值：不随这一单的 override 变。前端用它当输入框上界，
            # 复用上面同一个 `limits`，不重新读配置。
            global_cut_max_duration_sec=float(limits.cut_max_duration_sec),
            voiceover=voiceover_status,
            shortages=(
                [
                    MixcutShortageOut(
                        segment_key=shortage.segment_key,
                        available=shortage.available,
                        missing=shortage.missing,
                        reason=shortage.reason,
                    )
                ]
                if shortage
                else []
            ),
        )

    async def _voiceover_selection(
        self,
        config: MixcutOrderConfig,
        pools: dict[str, SegmentPool],
        *,
        prior_picks: Sequence[Sequence[dict[str, object]]] = (),
    ) -> tuple[
        dict[str, SegmentPool],
        MixcutVoiceoverStatusOut | None,
        VoiceoverIndex | None,
        VoiceoverIndex | None,
        str,
    ]:
        """过滤缓存不可用的候选，并建好本次/prior 的句级索引。

        口播去重与自动字幕（ADR-0016）共用同一 ASR 缓存与过滤：两者都关闭时
        直接返回原池，不查表、不做任何归一化。noAudio 保留；有音轨但缺转写/
        失败/未完成才排除。仅自动字幕开启（口播 off）时只做池过滤与状态计数，
        不建口播索引、不要求 OpenCC、不检查 prior。prior 中若有音频素材缺可用
        转写，fail-closed（不静默跳过）。standard/strict 的阈值由请求内 policy 决定。
        """
        voiceover_on = config.dedupe.voiceover != "off"
        subtitle_auto = self._auto_subtitle(config)
        if not voiceover_on and not subtitle_auto:
            return pools, None, None, None, ""

        asr = get_asr_status()
        version, language = self._asr_key(config)
        asset_ids = sorted(
            {
                asset.library_asset_id
                for pool in pools.values()
                for asset in pool.assets
            }
        )
        statuses = await transcript_cache.read_transcript_status(
            self.session,
            asset_ids,
            version,
            language,
            model=ASR_MODEL_NAME,
        )
        transcripts = await transcript_cache.read_transcripts(
            self.session,
            asset_ids,
            version,
            language,
            model=ASR_MODEL_NAME,
        )
        filtered = transcript_cache.filter_voiceover_pools(
            pools, transcripts=transcripts, statuses=statuses
        )
        no_audio_ids = {
            asset.library_asset_id
            for pool in pools.values()
            for asset in pool.assets
            if not asset.ref.has_audio
        }
        audio_ids = set(asset_ids) - no_audio_ids
        waiting = filtered.pending + filtered.missing
        failed_ids = sorted(
            asset_id
            for asset_id in audio_ids
            if statuses.get(asset_id) == "failed"
        )
        status = MixcutVoiceoverStatusOut(
            enabled=True,
            model=asr.model,
            model_version=version,
            language=language,
            total=len(asset_ids),
            succeeded=(
                len(asset_ids)
                - len(no_audio_ids)
                - waiting
                - filtered.running
                - filtered.failed
            ),
            pending=waiting,
            running=filtered.running,
            failed=filtered.failed,
            no_audio=len(no_audio_ids),
            ready=(
                waiting == 0
                and filtered.running == 0
                and filtered.failed == 0
            ),
            enqueued=0,
            failed_asset_ids=failed_ids[:VOICEOVER_FAILED_IDS_LIMIT],
            failed_truncated=len(failed_ids) > VOICEOVER_FAILED_IDS_LIMIT,
        )
        if not voiceover_on:
            return filtered.pools, status, None, None, filtered.reason

        # noAudio 是「无台词」，即使历史缓存里意外有文本也不参与判重。
        audio_transcripts = {
            asset_id: transcript
            for asset_id, transcript in transcripts.items()
            if asset_id in audio_ids
        }
        try:
            policy = transcript_cache.voiceover_policy(config.dedupe.voiceover)
            index = transcript_cache.build_voiceover_index(
                audio_transcripts, policy=policy
            )
        except AsrUnavailable as exc:
            raise Unavailable(details={"reason": str(exc)}) from exc

        prior_ids = sorted(
            {
                str(pick.get("assetId") or "")
                for cut in prior_picks
                for pick in cut
                if pick.get("assetId") and pick.get("hasAudio") is not False
            }
        )
        missing_prior = [asset_id for asset_id in prior_ids if asset_id not in transcripts]
        if missing_prior:
            raise MixcutInsufficientAssets(
                details={
                    "maxCuts": 0,
                    "shortages": [],
                    "reason": (
                        f"口播去重：prior 素材缺少可用转写（{len(missing_prior)} 条）；"
                        "请等待自动转写完成后重试"
                    ),
                }
            )
        prior_index = index.subset(set(prior_ids))
        return filtered.pools, status, index, prior_index, filtered.reason

    @staticmethod
    def _merge_shortage(
        shortage: Shortage | None, reason: str
    ) -> Shortage | None:
        if shortage is None or not reason:
            return shortage
        combined = (
            f"{shortage.reason}；{reason}" if shortage.reason else reason
        )
        return Shortage(
            segment_key=shortage.segment_key,
            available=shortage.available,
            missing=shortage.missing,
            reason=combined,
        )

    async def prepare_voiceover(
        self,
        actor: CurrentUser,
        *,
        product_id: str,
        framework_id: str | None,
        config: MixcutOrderConfig | None,
        retry_failed: bool = False,
    ) -> MixcutVoiceoverStatusOut:
        """准备候选池的语音转写（口播去重 / 自动字幕共用）；只入队、不等待。

        启用条件：口播去重 ≠ off 或 自动字幕开；两者都关时不解析池、不入队，
        直接返回 enabled=false（200）。口播与字幕同开时只转写一次。
        provider/依赖/模型不可用返回 503；候选池超过 cap 返回 400，均不入队。
        """
        resolved = await self._resolve_config(
            actor, product_id, framework_id, config
        )
        asr = get_asr_status()
        base = {
            "model": asr.model,
            "model_version": asr.model_version,
            "language": asr.language,
        }
        if not self._asr_required(resolved):
            return MixcutVoiceoverStatusOut(enabled=False, **base)
        if not asr.available:
            raise Unavailable(details={"reason": asr.reason})

        pools = await self._pools(actor, product_id, resolved)
        assets: dict[str, PoolAsset] = {}
        for pool in pools.values():
            for asset in pool.assets:
                assets.setdefault(asset.library_asset_id, asset)
        asset_ids = sorted(assets)
        max_assets = self.settings.mixcut_voiceover_max_assets
        if len(asset_ids) > max_assets:
            raise BadRequest(
                "语音转写候选池超过上限",
                details={
                    "reason": "语音转写候选池超过上限，请收窄段范围后再试",
                    "count": len(asset_ids),
                    "max": max_assets,
                },
            )

        no_audio = {
            asset_id
            for asset_id, asset in assets.items()
            if not asset.ref.has_audio
        }
        rows = await transcript_cache.read_transcript_rows(
            self.session,
            asset_ids,
            asr.model_version,
            asr.language,
            model=ASR_MODEL_NAME,
        )
        enqueue_assets: list[str] = []
        for asset_id in asset_ids:
            if asset_id in no_audio:
                continue
            row = rows.get(asset_id)
            if row is None:
                await transcript_cache.write_transcript(
                    self.session,
                    asset_id=asset_id,
                    model=ASR_MODEL_NAME,
                    model_version=asr.model_version,
                    language=asr.language,
                    status="pending",
                )
                enqueue_assets.append(asset_id)
            elif row.status == "failed":
                if retry_failed:
                    row.status = "pending"
                    row.text = ""
                    row.segments = []
                    row.error = ""
                    row.computed_at = None
                    enqueue_assets.append(asset_id)
            elif row.status in {"pending", "running"}:
                # 行还在但队列可能因重启丢了：同幂等键再入队是安全的补投。
                enqueue_assets.append(asset_id)
        await self.session.commit()

        enqueued = 0
        for asset_id in enqueue_assets:
            if await transcript_cache.enqueue_transcript(
                asset_id, asr.model_version, asr.language
            ):
                enqueued += 1

        rows = await transcript_cache.read_transcript_rows(
            self.session,
            asset_ids,
            asr.model_version,
            asr.language,
            model=ASR_MODEL_NAME,
        )
        counts = {"succeeded": 0, "pending": 0, "running": 0, "failed": 0}
        failed_ids: list[str] = []
        for asset_id in asset_ids:
            if asset_id in no_audio:
                continue
            row = rows.get(asset_id)
            status = row.status if row is not None else "pending"
            if status in counts:
                counts[status] += 1
            if status == "failed":
                failed_ids.append(asset_id)
        failed_ids.sort()
        return MixcutVoiceoverStatusOut(
            enabled=True,
            total=len(asset_ids),
            no_audio=len(no_audio),
            ready=(
                counts["pending"] == 0
                and counts["running"] == 0
                and counts["failed"] == 0
            ),
            enqueued=enqueued,
            failed_asset_ids=failed_ids[:VOICEOVER_FAILED_IDS_LIMIT],
            failed_truncated=len(failed_ids) > VOICEOVER_FAILED_IDS_LIMIT,
            **base,
            **counts,
        )

    async def pool_preview(
        self,
        actor: CurrentUser,
        *,
        product_id: str,
        segment: MixcutOrderSegment,
        limit: int,
    ) -> MixcutPoolPreviewOut:
        """补充/取消选择器的数据源：范围内、范围外两组原片，各自截断各自计数。

        与建单共用 `resolve_pool_preview`：选择器里看到的「在范围内」「可补充」
        就是真正下单时的判定，不会出现「界面说能补、接口报越界」。
        两组是分开截断的 —— 范围外的素材再多也挤不掉取消侧的目标素材。
        解析范围不再按资产库可读性收窄（2026-12-17 决策）：所有有 mixcut:asset:read 的账号一致。
        """
        if await self.session.get(MixcutProduct, product_id) is None:
            raise MixcutProductNotFound(details={"productId": product_id})
        # 同一份 limits 既用于解析，也回传给选择器做前端封顶；不第二次读配置。
        limits = get_scope_limits()
        preview = await resolve_pool_preview(
            self.session,
            actor=actor,
            product_id=product_id,
            segment=segment,
            lookup=self.lookup,
            limit=limit,
            limits=limits,
        )
        folder_names = await self._folder_names(
            {asset.folder_id for asset in (*preview.scope_assets, *preview.outside_assets)}
        )
        included = set(segment.include_asset_ids)
        excluded = set(segment.exclude_asset_ids)
        return MixcutPoolPreviewOut(
            segment_key=preview.segment_key,
            category_id=preview.category_id,
            candidate_count=preview.candidate_count,
            eligible_count=preview.scope_count + preview.outside_count,
            scope_count=preview.scope_count,
            scope_truncated=preview.scope_truncated,
            scope_assets=[
                self._pool_asset_out(
                    asset,
                    folder_names=folder_names,
                    in_scope=True,
                    in_pool=asset.library_asset_id not in excluded,
                )
                for asset in preview.scope_assets
            ],
            outside_count=preview.outside_count,
            outside_truncated=preview.outside_truncated,
            outside_assets=[
                self._pool_asset_out(
                    asset,
                    folder_names=folder_names,
                    in_scope=False,
                    in_pool=asset.library_asset_id in included,
                )
                for asset in preview.outside_assets
            ],
            # 每侧各自的上限：选择器按它封顶，超出后不再新增。
            max_manual=limits.max_manual,
        )

    @staticmethod
    def _pool_asset_out(
        asset: PoolAsset,
        *,
        folder_names: dict[str, str],
        in_scope: bool,
        in_pool: bool,
    ) -> MixcutPoolAssetOut:
        return MixcutPoolAssetOut(
            library_asset_id=asset.library_asset_id,
            reference_id=asset.reference_id,
            name=asset.ref.name,
            duration_sec=(
                asset.ref.duration_ms / 1000 if asset.ref.duration_ms else None
            ),
            folder_id=asset.folder_id,
            folder_name=folder_names.get(asset.folder_id, ""),
            tag_ids=list(asset.tag_ids),
            in_scope=in_scope,
            in_pool=in_pool,
        )

    async def _folder_names(self, folder_ids: set[str]) -> dict[str, str]:
        wanted = {folder_id for folder_id in folder_ids if folder_id}
        if not wanted:
            return {}
        rows = (
            await self.session.execute(
                select(MixcutFolder.id, MixcutFolder.name).where(
                    MixcutFolder.id.in_(sorted(wanted))
                )
            )
        ).all()
        return {str(folder_id): str(name) for folder_id, name in rows}

    async def create(
        self,
        actor: CurrentUser,
        *,
        title: str | None,
        product_id: str,
        framework_id: str | None,
        config: MixcutOrderConfig | None,
        cut_count: int,
        preview_seed: str | None,
        reviewer_id: str | None,
        submit_now: bool = False,
        reuse_order_id: str | None = None,
    ) -> MixcutOrderOut:
        await self._require_creatable_product(actor, product_id, reuse_order_id)
        resolved = await self._resolve_config(actor, product_id, framework_id, config)
        await self._validate_order_media(actor, resolved)
        self._pin_subtitle_asr(resolved)
        if reviewer_id:
            await self._require_reviewer(reviewer_id)
        if submit_now:
            await self._assert_render_capacity(actor.id)
        pools = await self._pools(actor, product_id, resolved)
        (
            pools,
            _voiceover_status,
            voiceover_index,
            _prior_index,
            voiceover_reason,
        ) = await self._voiceover_selection(resolved, pools)
        seed = preview_seed or uuid.uuid4().hex[:12]
        boundaries = await self._scene_boundaries(pools)
        cut_effects = self._cut_effects_for(resolved, seed, cut_count)
        generated, shortage = self._generate(
            resolved,
            pools,
            cut_count,
            seed,
            boundaries=boundaries,
            cut_effects=cut_effects,
            voiceover_index=voiceover_index,
        )
        shortage = self._merge_shortage(shortage, voiceover_reason)
        if len(generated) < cut_count:
            raise MixcutInsufficientAssets(
                details=self._shortage_details(len(generated), shortage)
            )

        order = MixcutOrder(
            title=(title or "").strip() or self._default_title(),
            owner_id=actor.id,
            reviewer_id=reviewer_id or actor.id,
            # 传了自定义 config 时框架只是参考：记下真正生效的来源，别让工单
            # 挂着一个没用上的框架 id（否则「再下单」会以为配方来自框架）。
            framework_id=("" if config is not None else (framework_id or "")),
            product_id=product_id,
            config=resolved.model_dump(by_alias=False),
            cut_count=cut_count,
            seed=seed,
            status=MixcutStatus.RENDERING if submit_now else MixcutStatus.DRAFT,
            error="",
            state_version=1 if submit_now else 0,
            submitted_at=utcnow() if submit_now else None,
        )
        self.session.add(order)
        await self.session.flush()
        self._write_snapshot(order.id, pools)

        cuts: list[MixcutCut] = []
        for index, picks in enumerate(generated):
            cut = MixcutCut(
                order_id=order.id,
                index=index,
                status=MixcutStatus.QUEUED,
                seed=f"{seed}:{index}",
                picks=picks,
                effects=cut_effects[index] if cut_effects else None,
                combo_signature=self._combo_signature(picks),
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
        await self._commit_or_combo_conflict()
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
        return Page.create(
            await self._to_outs(orders, strip_subtitle_content=True), total, params
        )

    async def library_cuts(
        self,
        actor: CurrentUser,
        *,
        keyword: str,
        product_id: str | None,
        date_from: datetime | None,
        date_to: datetime | None,
        sort: str,
        params: PageParams,
    ) -> MixcutLibraryPageOut:
        """混剪成片库：已通过且已入库的成片列表（按产品 / 日期筛选与排序）。

        可见性与成片播放通道（`_require_video_access`）同一口径：
        owner / `mixcut:order:read:any` / 被指派且持 `mixcut:review` 的审片人。
        只列存档资产仍为 active 的成片（与 `video_key_for_cut` 同一判据），
        列出来的每条都保证能走 `/mixcut/cuts/{id}/video` 播放与下载。

        产品筛选取工单产品（`mixcut_orders.product_id`）：混剪按工单选产品，
        候选池与手动补充都限定在该产品下（见 pools.resolve_pools）。
        日期筛的是「生成时间」（归档那条 render 的完成时间），旧数据没有
        render 时间时回落到工单完成时间、再回落到 cut 创建时间。
        """
        latest_asset_id = (
            select(MixcutRender.library_asset_id)
            .where(
                MixcutRender.cut_id == MixcutCut.id,
                MixcutRender.status == MixcutStatus.SUCCEEDED,
                MixcutRender.library_asset_id != "",
            )
            .order_by(MixcutRender.attempt.desc())
            .limit(1)
            .scalar_subquery()
        )
        generated_render_at = (
            select(
                func.coalesce(MixcutRender.updated_at, MixcutRender.created_at)
            )
            .where(
                MixcutRender.cut_id == MixcutCut.id,
                MixcutRender.status == MixcutStatus.SUCCEEDED,
                MixcutRender.library_asset_id != "",
            )
            .order_by(MixcutRender.attempt.desc())
            .limit(1)
            .scalar_subquery()
        )
        effective_at = func.coalesce(
            generated_render_at, MixcutOrder.finished_at, MixcutCut.created_at
        )
        base = (
            select(
                MixcutCut.id,
                MixcutCut.order_id,
                MixcutCut.index,
                MixcutOrder.title,
                effective_at.label("generated_at"),
                latest_asset_id.label("library_asset_id"),
                MixcutOrder.product_id,
                MixcutProduct.name,
            )
            .join(MixcutOrder, MixcutOrder.id == MixcutCut.order_id)
            .outerjoin(MixcutProduct, MixcutProduct.id == MixcutOrder.product_id)
            .where(MixcutCut.status == MixcutStatus.APPROVED)
        )
        if not actor.has("mixcut:order:read:any"):
            visibility = MixcutOrder.owner_id == actor.id
            if actor.has("mixcut:review"):
                visibility = visibility | (MixcutOrder.reviewer_id == actor.id)
            base = base.where(visibility)

        # 先取可见范围内所有已通过成片，按存档可用性过滤：
        # 存档进了回收站 / 被删的成片不列（与播放通道同一判据），total 与列表同口径。
        candidates = (await self.session.execute(base)).all()
        lookup = get_library_lookup()
        asset_ids = list(
            dict.fromkeys(str(row[5]) for row in candidates if row[5])
        )
        active_refs: dict[str, LibraryAssetRef] = {}
        for chunk_start in range(0, len(asset_ids), 200):
            refs = await lookup.get_many(
                self.session, asset_ids[chunk_start : chunk_start + 200]
            )
            active_refs.update(
                {
                    asset_id: ref
                    for asset_id, ref in refs.items()
                    if ref.state == LibraryAssetState.ACTIVE and ref.storage_key
                }
            )
        rows = [row for row in candidates if str(row[5]) in active_refs]

        # 产品筛选项跟着「真的能看到的成片」走（忽略当前产品/日期/关键词筛选，
        # 避免选了某个产品后其它产品从下拉里消失）。
        products = [
            MixcutLibraryProductOut(id=str(pid), name=str(name or ""))
            for pid, name in sorted(
                {(str(row[6]), str(row[7] or "")) for row in rows if row[6]},
                key=lambda item: (item[1], item[0]),
            )
        ]

        def to_timestamp(value: datetime | None) -> float:
            if value is None:
                return 0.0
            if value.tzinfo is None:
                value = value.replace(tzinfo=UTC)
            return value.timestamp()

        kw = keyword.strip().casefold()
        product = (product_id or "").strip()
        start_ts = to_timestamp(date_from) if date_from is not None else None
        end_ts = to_timestamp(date_to) if date_to is not None else None
        rows = [
            row
            for row in rows
            if (not kw or kw in str(row[3]).casefold())
            and (not product or str(row[6]) == product)
            and (start_ts is None or to_timestamp(row[4]) >= start_ts)
            and (end_ts is None or to_timestamp(row[4]) < end_ts)
        ]
        total = len(rows)
        durations: dict[str, float | None] = {}
        if rows:
            renders = (
                await self.session.execute(
                    select(MixcutRender.cut_id, MixcutRender.duration)
                    .where(
                        MixcutRender.cut_id.in_([str(row[0]) for row in rows]),
                        MixcutRender.status == MixcutStatus.SUCCEEDED,
                        MixcutRender.library_asset_id != "",
                    )
                    .order_by(MixcutRender.attempt.asc())
                )
            ).all()
            for cut_id, duration in renders:
                durations[str(cut_id)] = duration

        if sort == "generatedAt_asc":
            rows.sort(key=lambda row: (to_timestamp(row[4]), str(row[0])))
        elif sort == "duration_desc":
            rows.sort(
                key=lambda row: (
                    durations.get(str(row[0]))
                    if durations.get(str(row[0])) is not None
                    else -1.0,
                    to_timestamp(row[4]),
                    str(row[0]),
                ),
                reverse=True,
            )
        elif sort == "duration_asc":
            rows.sort(
                key=lambda row: (
                    durations.get(str(row[0])) is None,
                    durations.get(str(row[0])) or 0.0,
                    str(row[0]),
                )
            )
        elif sort == "size_desc":
            rows.sort(
                key=lambda row: (
                    active_refs[str(row[5])].size_bytes,
                    to_timestamp(row[4]),
                    str(row[0]),
                ),
                reverse=True,
            )
        else:
            rows.sort(
                key=lambda row: (to_timestamp(row[4]), str(row[0])),
                reverse=True,
            )
        page_rows = rows[params.offset : params.offset + params.limit]
        storage = get_storage()
        items = []
        for row in page_rows:
            ref = active_refs[str(row[5])]
            cover_url = (
                await browser_media_url(
                    ref.cover_key, expires_in=6 * 3600, storage=storage
                )
                if ref.cover_key
                else None
            )
            items.append(
                MixcutLibraryCutOut(
                    cut_id=str(row[0]),
                    order_id=str(row[1]),
                    order_title=str(row[3]),
                    cut_index=int(row[2]),
                    product_id=str(row[6] or ""),
                    product_name=str(row[7] or ""),
                    generated_at=row[4],
                    duration_sec=durations.get(str(row[0])),
                    size_bytes=ref.size_bytes,
                    cover_url=cover_url,
                )
            )
        return MixcutLibraryPageOut(
            items=items,
            total=total,
            page=params.page,
            page_size=params.page_size,
            products=products,
        )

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
        config: MixcutOrderConfig | None,
        cut_count: int | None,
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

        resolved = config if config is not None else self._stored_config(order)
        await validate_framework_config(self.session, resolved)
        await self._validate_order_media(actor, resolved)
        self._pin_subtitle_asr(resolved)
        next_count = cut_count or order.cut_count
        pools = await self._pools(actor, order.product_id, resolved)
        (
            pools,
            _voiceover_status,
            voiceover_index,
            _prior_index,
            voiceover_reason,
        ) = await self._voiceover_selection(resolved, pools)
        seed = uuid.uuid4().hex[:12]
        boundaries = await self._scene_boundaries(pools)
        cut_effects = self._cut_effects_for(resolved, seed, next_count)
        generated, shortage = self._generate(
            resolved,
            pools,
            next_count,
            seed,
            boundaries=boundaries,
            cut_effects=cut_effects,
            voiceover_index=voiceover_index,
        )
        shortage = self._merge_shortage(shortage, voiceover_reason)
        if len(generated) < next_count:
            raise MixcutInsufficientAssets(
                details=self._shortage_details(len(generated), shortage)
            )

        await self.session.execute(
            delete(MixcutCutAsset).where(
                MixcutCutAsset.cut_id.in_(
                    select(MixcutCut.id).where(MixcutCut.order_id == order.id)
                )
            )
        )
        await self.session.execute(delete(MixcutCut).where(MixcutCut.order_id == order.id))
        await self.session.execute(
            delete(MixcutSegmentPool).where(MixcutSegmentPool.order_id == order.id)
        )
        if title is not None:
            order.title = title.strip() or order.title
        if reviewer_id is not None:
            order.reviewer_id = reviewer_id or order.reviewer_id
        order.config = resolved.model_dump(by_alias=False)
        order.cut_count = next_count
        order.seed = seed
        order.error = ""
        self._write_snapshot(order.id, pools)
        for index, picks in enumerate(generated):
            cut = MixcutCut(
                order_id=order.id,
                index=index,
                status=MixcutStatus.QUEUED,
                seed=f"{seed}:{index}",
                picks=picks,
                effects=cut_effects[index] if cut_effects else None,
                combo_signature=self._combo_signature(picks),
            )
            self.session.add(cut)
            # 逐条 flush 也必须走组合冲突翻译：并发改同一草稿时，另一事务可能
            # 已提交相同签名；裸 flush 的 IntegrityError 会变成 500。
            await self._flush_or_combo_conflict()
            for pick in picks:
                self.session.add(
                    MixcutCutAsset(
                        cut_id=cut.id,
                        segment_key=str(pick["segmentKey"]),
                        asset_id=str(pick["assetId"]),
                    )
                )
        await self._commit_or_combo_conflict()
        await audit.record(
            "mixcut.order.update",
            actor_id=actor.id,
            target_type="mixcut_order",
            target_id=order.id,
        )
        return await self.get(actor, order.id)

    async def submit(self, actor: CurrentUser, order_id: str) -> MixcutOrderOut:
        # 先锁订单再判状态：与 cancel 的 FOR UPDATE 串行，并发提交/取消不会互相覆盖。
        order = await self.session.scalar(
            select(MixcutOrder)
            .where(MixcutOrder.id == order_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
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
        # 锁顺序与 cancel 一致（先订单、后 cut）：与取消/并发重试串行，
        # 避免覆盖已取消状态或重复建渲染。
        order_id = await self.session.scalar(
            select(MixcutCut.order_id).where(MixcutCut.id == cut_id)
        )
        if order_id is None:
            raise MixcutOrderNotFound()
        order = await self.session.scalar(
            select(MixcutOrder)
            .where(MixcutOrder.id == order_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if order is None:
            raise MixcutOrderNotFound()
        self._require_owner(order, actor)
        cut = await self.session.scalar(
            select(MixcutCut)
            .where(MixcutCut.id == cut_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if cut is None:
            raise MixcutOrderNotFound()
        if cut.status != MixcutStatus.FAILED:
            raise MixcutOrderState(details={"reason": "只有渲染失败的片子可以重试"})
        await self._assert_render_capacity(order.owner_id, exclude_order_id=order.id)
        cut.status = MixcutStatus.QUEUED
        order.status = MixcutStatus.RENDERING
        order.error = ""
        order.state_version += 1
        latest_kind = (
            await self.session.scalar(
                select(MixcutRender.kind)
                .where(MixcutRender.cut_id == cut.id)
                .order_by(MixcutRender.attempt.desc())
                .limit(1)
            )
            or MixcutRenderKind.REVIEW
        )
        render = self._queue_render(
            cut, await self._next_attempt(cut.id), kind=str(latest_kind)
        )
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
        # 先锁 order：与 worker 的终态栅栏串行，避免「取消后又被写回」/反向覆盖。
        order = await self.session.scalar(
            select(MixcutOrder).where(MixcutOrder.id == order_id).with_for_update()
        )
        if order is None:
            raise MixcutOrderNotFound()
        self._require_owner(order, actor)
        if order.status not in {MixcutStatus.DRAFT, MixcutStatus.RENDERING}:
            raise MixcutOrderState(details={"reason": "只有草稿或生成中的工单可以取消"})
        stale_temp_keys: list[tuple[str, str]] = []
        for render in (
            await self.session.scalars(
                select(MixcutRender).where(MixcutRender.order_id == order.id)
            )
        ).all():
            if render.temp_key:
                # 提交成功后再删字节：提交失败回滚时数据库里的 temp_key 仍可用。
                stale_temp_keys.append((render.id, render.temp_key))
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
        await self._delete_stale_temp_files(stale_temp_keys)
        await audit.record(
            "mixcut.order.cancel",
            actor_id=actor.id,
            target_type="mixcut_order",
            target_id=order.id,
        )
        return await self.get(actor, order.id)

    async def video_key_for_cut(self, actor: CurrentUser, cut_id: str) -> str:
        """混剪域内的成片播放通道：能看这张工单的人就能看它的成片。

        待审成片读临时文件（`temp_key`）；审核通过后临时文件已清，改读资产库
        归档文件（`library_asset_id` 指向的 storage key）。这里不做资产库逐资产
        ACL——权限边界就是 `_require_video_access` 判定的混剪任务可见性。
        """
        cut = await self.session.get(MixcutCut, cut_id)
        if cut is None:
            raise MixcutRenderNotFound()
        order = await self.session.get(MixcutOrder, cut.order_id)
        if order is None:
            raise MixcutOrderNotFound()
        self._require_video_access(order, actor)
        temp_key = await self.session.scalar(
            select(MixcutRender.temp_key)
            .where(MixcutRender.cut_id == cut.id, MixcutRender.status == MixcutStatus.SUCCEEDED)
            .order_by(MixcutRender.attempt.desc())
            .limit(1)
        )
        if temp_key:
            return str(temp_key)
        asset_id = await self.session.scalar(
            select(MixcutRender.library_asset_id)
            .where(
                MixcutRender.cut_id == cut.id,
                MixcutRender.status == MixcutStatus.SUCCEEDED,
                MixcutRender.library_asset_id != "",
            )
            .order_by(MixcutRender.attempt.desc())
            .limit(1)
        )
        if not asset_id:
            raise MixcutRenderNotFound()
        ref = (
            await get_library_lookup().get_many(self.session, [str(asset_id)])
        ).get(str(asset_id))
        if ref is None or ref.state != LibraryAssetState.ACTIVE or not ref.storage_key:
            raise MixcutRenderNotFound("成片已不在资产库，可能已被删除或移入回收站")
        return ref.storage_key

    async def cut_thumbnail(self, actor: CurrentUser, cut_id: str) -> Served:
        """一条成片的缩略图：待审从临时成片抽帧，通过后优先用入库封面。

        权限与成片视频同一读边界（`_require_video_access`）。抽帧走资产库入库
        封面的同一工具，按 render 缓存；旧存档没有封面时从归档视频补抽并缓存。
        """
        cut = await self.session.get(MixcutCut, cut_id)
        if cut is None:
            raise MixcutRenderNotFound()
        order = await self.session.get(MixcutOrder, cut.order_id)
        if order is None:
            raise MixcutOrderNotFound()
        self._require_video_access(order, actor)
        render = await self.session.scalar(
            select(MixcutRender)
            .where(
                MixcutRender.cut_id == cut.id,
                MixcutRender.status == MixcutStatus.SUCCEEDED,
            )
            .order_by(MixcutRender.attempt.desc())
            .limit(1)
        )
        if render is None:
            raise MixcutRenderNotFound()
        storage = get_storage()
        thumb_key = f"mixcut/thumbs/{render.id}.jpg"
        source_key = render.temp_key
        if not source_key and render.library_asset_id:
            ref = (
                await get_library_lookup().get_many(
                    self.session, [render.library_asset_id]
                )
            ).get(render.library_asset_id)
            if (
                ref is None
                or ref.state != LibraryAssetState.ACTIVE
                or not ref.storage_key
            ):
                raise MixcutRenderNotFound(
                    "成片已不在资产库，可能已被删除或移入回收站"
                )
            if ref.cover_key:
                return await self._served_thumbnail(ref.cover_key)
            source_key = ref.storage_key
        if not source_key:
            raise MixcutRenderNotFound()
        if await storage.exists(thumb_key):
            return await self._served_thumbnail(thumb_key)
        with tempfile.TemporaryDirectory(prefix="mixcut-cut-thumb-") as folder:
            source = Path(folder) / "source.mp4"
            target = Path(folder) / "cover.jpg"
            with source.open("wb") as handle:
                async for chunk in storage.iter_chunks(source_key):
                    await asyncio.to_thread(handle.write, chunk)
            ok = await asyncio.to_thread(create_preview, source, target, "video")
            if not ok or not target.is_file():
                raise MixcutRenderNotFound("这条成片暂时无法生成缩略图")
            await storage.put_file(thumb_key, target, "image/jpeg")
        return await self._served_thumbnail(thumb_key)

    async def _served_thumbnail(self, key: str) -> Served:
        storage = get_storage()
        path = storage.local_path(key)
        if path is not None:
            return Served.local(path, "image/jpeg")
        # 封面由前端 XHR 取 blob（带 Bearer），307 到 OSS 会被跨域 CORS 拦成
        # 「无权预览」；同源转发，不依赖桶配置。
        return Served.stream(storage.iter_chunks(key), "image/jpeg")

    async def video_key(self, actor: CurrentUser, render_id: str) -> str:
        render = await self.session.get(MixcutRender, render_id)
        if render is None:
            raise MixcutRenderNotFound()
        cut = await self.session.get(MixcutCut, render.cut_id)
        # render 与 cut 的关系是只读链路：不一致时按不存在处理，避免靠拼接
        # render id / cut id 串到别的工单的视频。
        if cut is None or cut.order_id != render.order_id:
            raise MixcutRenderNotFound()
        order = await self.session.get(MixcutOrder, cut.order_id)
        if order is None:
            raise MixcutOrderNotFound()
        self._require_video_access(order, actor)
        if not render.temp_key:
            raise MixcutRenderNotFound()
        return render.temp_key

    @staticmethod
    def _can_manage_cut_subtitle(order: MixcutOrder, actor: CurrentUser) -> bool:
        """字幕文本读写权限（ADR-0017）：owner / read:any / 被指派审片人。"""
        if order.owner_id == actor.id or actor.has("mixcut:order:read:any"):
            return True
        return order.reviewer_id == actor.id and actor.has("mixcut:review")

    def _cut_subtitle_mode(
        self, order: MixcutOrder
    ) -> Literal["auto", "manual", "none"]:
        subtitle = self._stored_config(order).subtitle
        if subtitle is None:
            return "none"
        return subtitle.mode

    async def cut_subtitle(self, actor: CurrentUser, cut_id: str) -> MixcutCutSubtitleOut:
        """审片字幕文本（只读）：owner / 被指派审片人 / read:any 可读任意状态。"""
        cut = await self.session.get(MixcutCut, cut_id)
        if cut is None:
            raise MixcutOrderNotFound()
        order = await self.session.get(MixcutOrder, cut.order_id)
        if order is None:
            raise MixcutOrderNotFound()
        if not self._can_manage_cut_subtitle(order, actor):
            raise MixcutOrderForbidden()
        cues = cues_from_records(cut.subtitle_cues)
        editable = (
            cut.status == MixcutStatus.PENDING_REVIEW and cut.subtitle_cues is not None
        )
        return MixcutCutSubtitleOut(
            cut_id=cut.id,
            order_id=order.id,
            mode=self._cut_subtitle_mode(order),
            editable=editable,
            version=cut.subtitle_version,
            edited_by=cut.subtitle_edited_by,
            edited_at=cut.subtitle_edited_at,
            cues=[
                MixcutCutSubtitleCueOut(
                    start_sec=cue.start, end_sec=cue.end, text=cue.text
                )
                for cue in cues
            ],
        )

    async def update_cut_subtitle(
        self,
        actor: CurrentUser,
        cut_id: str,
        *,
        expected_version: int,
        texts: list[str],
    ) -> MixcutCutSubtitleOut:
        """保存审片字幕文本：只改文字不改时间点；版本乐观锁；仅待审可改。"""
        cut = await self.session.scalar(
            select(MixcutCut)
            .where(MixcutCut.id == cut_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if cut is None:
            raise MixcutOrderNotFound()
        order = await self.session.get(MixcutOrder, cut.order_id)
        if order is None:
            raise MixcutOrderNotFound()
        if not self._can_manage_cut_subtitle(order, actor):
            raise MixcutOrderForbidden()
        if cut.status != MixcutStatus.PENDING_REVIEW:
            raise MixcutOrderState(details={"reason": "只有待审成片可以编辑字幕文本"})
        records = cut.subtitle_cues
        if records is None:
            raise MixcutOrderState(details={"reason": "这条成片没有可编辑的识别文本"})
        # 脏 JSON 防御：先确认是数组再逐条校验（缺 start/end、非法值、非对象、
        # 标量/非数组都视为数据异常），不直接下标取值导致 500；正常记录保留原始
        # start/end 数值。
        if not isinstance(records, list):
            raise MixcutOrderState(
                details={"reason": "识别文本数据异常，请刷新后重试"}
            )
        cues = cues_from_records(records)
        if len(cues) != len(records):
            raise MixcutOrderState(
                details={"reason": "识别文本数据异常，请刷新后重试"}
            )
        if expected_version != cut.subtitle_version:
            raise MixcutOrderState(
                details={"reason": "字幕文本已被更新，请刷新后重试"}
            )
        if len(texts) != len(records):
            raise BadRequest(
                "字幕行数与原识别结果不一致",
                details={"reason": f"需要 {len(records)} 行，收到 {len(texts)} 行"},
            )
        new_records: list[dict[str, Any]] = []
        changed = 0
        for record, cue, text in zip(records, cues, texts, strict=True):
            new_text = text.strip()
            if new_text != cue.text:
                changed += 1
            # 时间点从入参排除来强制「只改文字、时间点不动」：原样保留。
            new_records.append(
                {
                    "start": record.get("start", cue.start),
                    "end": record.get("end", cue.end),
                    "text": new_text,
                }
            )
        cut.subtitle_cues = new_records
        cut.subtitle_version += 1
        cut.subtitle_edited_by = actor.id
        cut.subtitle_edited_at = utcnow()
        await self.session.commit()
        await audit.record(
            "mixcut.subtitle.edit",
            actor_id=actor.id,
            target_type="mixcut_cut",
            target_id=cut.id,
            detail={
                "orderId": order.id,
                "version": cut.subtitle_version,
                "changed": changed,
            },
        )
        return await self.cut_subtitle(actor, cut_id)

    async def _delete_stale_temp_files(
        self, entries: Sequence[tuple[str, str]]
    ) -> None:
        """事务提交后删除临时成片；删除失败把 key 写回 render 行交给 24h GC 重试。

        `reclaim_temp_renders` 只扫 `temp_key != ""` 的行：若只记日志不回写，
        删除失败的字节就失去 DB 指针、GC 永远找不到。失败时新开一小笔事务
        回写 temp_key（`updated_at` 随 onupdate 刷新），由周期 GC 重试删除。
        """
        if not entries:
            return
        storage = get_storage()
        failed: list[tuple[str, str]] = []
        for render_id, key in entries:
            try:
                await storage.delete(key)
            except Exception:  # noqa: BLE001 - 已提交，清理失败回写以便 GC 兜底
                logger.warning(
                    "混剪临时文件清理失败，回写 temp_key 等待 GC render=%s key=%s",
                    render_id,
                    key,
                    exc_info=True,
                )
                failed.append((render_id, key))
        if not failed:
            return
        try:
            for render_id, key in failed:
                await self.session.execute(
                    update(MixcutRender)
                    .where(MixcutRender.id == render_id)
                    .values(temp_key=key)
                )
            await self.session.commit()
        except Exception:  # noqa: BLE001 - 回写失败只能留日志（对象存储孤儿）
            await self.session.rollback()
            logger.exception(
                "混剪临时文件失败标记回写失败 keys=%s", [key for _, key in failed]
            )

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

    async def _to_outs(
        self,
        orders: Sequence[MixcutOrder],
        *,
        strip_subtitle_content: bool = False,
    ) -> list[MixcutOrderOut]:
        if not orders:
            return []
        order_ids = [order.id for order in orders]
        counts = (
            await self.session.execute(
                select(
                    MixcutSegmentPool.order_id,
                    MixcutSegmentPool.segment_key,
                    func.count(),
                )
                .where(MixcutSegmentPool.order_id.in_(order_ids))
                .group_by(MixcutSegmentPool.order_id, MixcutSegmentPool.segment_key)
                .order_by(MixcutSegmentPool.order_id, MixcutSegmentPool.segment_key)
            )
        ).all()
        by_order_counts: dict[str, list[MixcutSegmentCountOut]] = {}
        # 段池计数按该单 config.segments 的顺序回：快照表没有顺序列，GROUP BY 在 PG
        # 下也不保证返回顺序。配置里没有的 key（v1 旧配置/异常快照）排最后，
        # 以 segment_key 兜底，结果仍然确定。
        ranks = {
            order.id: {
                segment.key: index
                for index, segment in enumerate(self._stored_config(order).segments)
            }
            for order in orders
        }
        grouped_counts: dict[str, list[tuple[int, str, int]]] = {}
        for order_id, segment_key, count in counts:
            key = str(order_id)
            rank = ranks.get(key, {})
            grouped_counts.setdefault(key, []).append(
                (rank.get(str(segment_key), len(rank)), str(segment_key), int(count))
            )
        for order_id, items in grouped_counts.items():
            items.sort()
            by_order_counts[order_id] = [
                MixcutSegmentCountOut(segment_key=segment_key, library_asset_count=count)
                for _, segment_key, count in items
            ]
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
        outs = [
            MixcutOrderOut(
                id=order.id,
                title=order.title,
                owner_id=order.owner_id,
                reviewer_id=order.reviewer_id,
                framework_id=order.framework_id,
                product_id=order.product_id,
                status=order.status,
                cut_count=order.cut_count,
                state_version=order.state_version,
                error=order.error,
                config=self._out_config(order, strip_subtitle_content),
                segment_counts=by_order_counts.get(order.id, []),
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
        # 缩略图地址：成片走 cut 缩略图接口；素材走原片在混剪库里的引用缩略图
        # （按引用 id 走混剪域受保护接口，不依赖投影是否刷新；没有封面时接口 404，
        # 前端回落渐变占位）。
        prefix = self.settings.api_prefix
        pick_asset_ids = sorted(
            {
                pick.asset_id
                for out in outs
                for out_cut in out.cuts
                for pick in out_cut.picks
                if pick.asset_id
            }
        )
        ref_by_asset: dict[str, str] = {}
        if pick_asset_ids:
            ref_rows = (
                await self.session.execute(
                    select(MixcutAsset.library_asset_id, MixcutAsset.id)
                    .where(MixcutAsset.library_asset_id.in_(pick_asset_ids))
                    .order_by(MixcutAsset.created_at, MixcutAsset.id)
                )
            ).all()
            for library_asset_id, reference_id in ref_rows:
                ref_by_asset.setdefault(str(library_asset_id), str(reference_id))
        # 原片已不在混剪库（引用被移出）但资产库仍有封面：退回资产库封面的
        # 预签名地址，避免老工单的「用了哪些素材」永远只剩渐变块。
        fallback_covers: dict[str, str] = {}
        missing_ids = [aid for aid in pick_asset_ids if aid not in ref_by_asset]
        if missing_ids:
            storage = get_storage()
            refs = await get_library_lookup().get_many(self.session, missing_ids)
            for asset_id, ref in refs.items():
                if ref.state == LibraryAssetState.ACTIVE and ref.cover_key:
                    fallback_covers[asset_id] = await browser_media_url(
                        ref.cover_key, expires_in=6 * 3600, storage=storage
                    )
        for out in outs:
            for out_cut in out.cuts:
                if (
                    out_cut.render is not None
                    and out_cut.render.status == MixcutStatus.SUCCEEDED
                ):
                    out_cut.thumbnail_url = (
                        f"{prefix}/mixcut/cuts/{out_cut.id}/thumbnail"
                    )
                for pick_out in out_cut.picks:
                    ref_id = ref_by_asset.get(pick_out.asset_id)
                    if ref_id:
                        pick_out.thumbnail_url = (
                            f"{prefix}/mixcut/assets/{ref_id}/thumbnail"
                        )
                    elif pick_out.asset_id in fallback_covers:
                        pick_out.thumbnail_url = fallback_covers[pick_out.asset_id]
        return outs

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
        # 产品默认沿用原工单，配置连同文件夹与补充/取消一起预填；用户改成别的
        # 产品时由前端清空这些工单级范围（类别与标签保留），见 ticket 05。
        return MixcutOrderReuseOut(
            title=f"{order.title[: 120 - len(suffix)]}{suffix}",
            reviewer_id=reviewer_id,
            product_id=order.product_id,
            config=self._stored_config(order),
            cut_count=order.cut_count,
        )

    async def _enrich_review_names(
        self, out: MixcutOrderOut, order: MixcutOrder
    ) -> None:
        """审片上下文：类别名 + 生成人显示名（审片人没有素材库页面权限）。

        不依赖调用者的 `mixcut:asset:read`：类别名直接查本模块词表，生成人走
        org-directory 注入口；取不到就留 None，由前端兜底「其他用户/未分类」。
        """
        names = await user_names(self.session, [order.owner_id])
        out.owner_name = names.get(order.owner_id)
        category_ids = {
            pick.category_id
            for cut in out.cuts
            for pick in (cut.picks or [])
            if pick.category_id
        }
        if not category_ids:
            return
        rows = (
            await self.session.execute(
                select(MixcutCategory.id, MixcutCategory.name).where(
                    MixcutCategory.id.in_(sorted(category_ids))
                )
            )
        ).all()
        mapping = {str(category_id): str(name) for category_id, name in rows}
        for cut in out.cuts:
            for pick in cut.picks or []:
                if pick.category_id in mapping:
                    pick.category_name = mapping[pick.category_id]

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
        order_out = (await self._to_outs([order]))[0]
        await self._enrich_review_names(order_out, order)
        return MixcutOrderReviewOut(
            order=order_out,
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
        outs = await self._to_outs(orders, strip_subtitle_content=True)
        names = await user_names(
            self.session, [order.owner_id for order in orders]
        )
        for out in outs:
            out.owner_name = names.get(out.owner_id)
        return outs

    async def review_cut(
        self,
        actor: CurrentUser,
        cut_id: str,
        *,
        decision: str,
        reason: str,
        on_reject: str | None,
    ) -> MixcutOrderOut:
        # 先锁 cut 再判断状态：两个并发通过同一剪辑时，第二个事务等第一个提交后
        # 用 `populate_existing` 重读，看到 approved/discarded → 409，不重复入库。
        # SQLite 忽略 `FOR UPDATE`，那里只靠状态检查做顺序回归。
        cut = await self.session.scalar(
            select(MixcutCut)
            .where(MixcutCut.id == cut_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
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
        # 旧临时文件的删除推迟到 commit 成功之后：最终 flush 若撞组合唯一索引
        # 会回滚，提前删文件会让旧待审 cut 的 temp_key 指向已不存在的字节。
        stale_temp_keys: list[tuple[str, str]] = []
        if decision == "approve":
            render_id, final_render = await self._approve_cut(
                cut, order, stale_temp_keys=stale_temp_keys
            )
            if final_render is not None:
                pending_renders.append(final_render)
        elif decision == "reject":
            if not reason.strip() or on_reject not in {"remake", "discard"}:
                raise MixcutReviewInvalid()
            if on_reject == "remake":
                await self._assert_render_capacity(
                    order.owner_id, exclude_order_id=order.id
                )
                pending_renders.append(
                    await self._remake_cut(
                        cut, order, stale_temp_keys=stale_temp_keys
                    )
                )
            else:
                await self._discard_cut(
                    cut, order, stale_temp_keys=stale_temp_keys
                )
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
        await self._delete_stale_temp_files(stale_temp_keys)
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
        # 批量通过只对「整单待审」有意义：渲染中/已结束的工单即使残留待审片子，
        # 也不能从这里越级推进（单条审片仍按 cut 状态走，那是刻意保留的差异）。
        if order.status != MixcutStatus.PENDING_REVIEW:
            raise MixcutOrderState(details={"reason": "只有待审工单可以批量通过"})
        cuts = (
            await self.session.scalars(
                select(MixcutCut)
                .where(
                    MixcutCut.order_id == order.id,
                    MixcutCut.status == MixcutStatus.PENDING_REVIEW,
                )
                # 按 id 升序加锁：批量与单条审片互斥，且多行锁顺序固定不死锁。
                .order_by(MixcutCut.id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        ).all()
        results: list[MixcutReviewResultOut] = []
        pending_renders: list[MixcutRender] = []
        stale_temp_keys: list[tuple[str, str]] = []
        for cut in cuts:
            try:
                render_id, final_render = await self._approve_cut(
                    cut, order, stale_temp_keys=stale_temp_keys
                )
            except AppError as exc:
                logger.warning(
                    "混剪批量入库失败 order=%s cut=%s error=%s", order.id, cut.id, exc
                )
                results.append(
                    MixcutReviewResultOut(cut_id=cut.id, ok=False, message=exc.message)
                )
                continue
            if final_render is not None:
                pending_renders.append(final_render)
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
        await self._delete_stale_temp_files(stale_temp_keys)
        for render in pending_renders:
            await self._enqueue(render.id)
        await audit.record(
            "mixcut.review.batch",
            actor_id=actor.id,
            target_type="mixcut_order",
            target_id=order.id,
            detail={"approved": sum(1 for item in results if item.ok)},
        )
        return MixcutReviewBatchOut(results=results)

    async def _approve_cut(
        self,
        cut: MixcutCut,
        order: MixcutOrder,
        *,
        stale_temp_keys: list[tuple[str, str]],
    ) -> tuple[str, MixcutRender | None]:
        # 两条路径（单条 review_cut / 批量 approve_all）的最终防线：拿到的 cut
        # 可能已被并发事务推进过，状态不是 pending_review 就不再入库。
        if cut.status != MixcutStatus.PENDING_REVIEW:
            raise MixcutOrderState(details={"reason": "这条不在待审状态"})
        render = await self.session.scalar(
            select(MixcutRender)
            .where(MixcutRender.cut_id == cut.id, MixcutRender.status == MixcutStatus.SUCCEEDED)
            .order_by(MixcutRender.attempt.desc())
            .limit(1)
        )
        if render is None or not render.temp_key:
            raise MixcutRenderNotReady()
        # 自动字幕 + 有识别文本（至少一句非空白）→ 异步 final 渲染烧录字幕
        # （ADR-0017 D7）；manual / 旧单 cues NULL / 全空白 → 原同步入库。
        if (
            self._auto_subtitle(self._stored_config(order))
            and cut.subtitle_cues is not None
            and any(
                str(record.get("text") or "").strip()
                for record in cut.subtitle_cues
            )
        ):
            final = self._queue_render(
                cut, await self._next_attempt(cut.id), kind=MixcutRenderKind.FINAL
            )
            cut.status = MixcutStatus.QUEUED
            order.status = MixcutStatus.RENDERING
            order.error = ""
            order.state_version += 1
            return render.id, final
        # 入库口按协议自行提交草稿行；确认只 flush，审片终态随外层事务一起提交。
        asset_id = await ingest_cut_video(
            self.session,
            order=order,
            cut=cut,
            storage_key=render.temp_key,
            source_suffix=render.id,
        )
        render.library_asset_id = asset_id
        # 临时文件删除推迟到事务提交成功之后（同 `_remake_cut`）：提交失败回滚时
        # 数据库里的 temp_key 仍指向可用字节，不会悬空。
        stale_temp_keys.append((render.id, render.temp_key))
        render.temp_key = ""
        render.temp_size_bytes = 0
        cut.status = MixcutStatus.APPROVED
        return render.id, None

    async def _remake_cut(
        self,
        cut: MixcutCut,
        order: MixcutOrder,
        *,
        stale_temp_keys: list[tuple[str, str]],
    ) -> MixcutRender:
        config = self._stored_config(order)
        # 重做读**快照**而不是重新解析：目录移动、引用删除都不该改变重做结果。
        pools = await self._snapshot_pools(order.id, config)
        prior_picks = await self._prior_picks_excluding(cut)
        (
            pools,
            _voiceover_status,
            voiceover_index,
            prior_voiceover,
            voiceover_reason,
        ) = await self._voiceover_selection(
            config, pools, prior_picks=prior_picks
        )
        seed = uuid.uuid4().hex[:12]
        boundaries = await self._scene_boundaries(pools)
        cut_effects = self._cut_effects_for(config, seed, 1)
        generated, shortage = self._generate(
            config,
            pools,
            1,
            seed,
            usage=await self._usage_excluding(cut),
            boundaries=boundaries,
            prior_picks=prior_picks,
            cut_effects=cut_effects,
            voiceover_index=voiceover_index,
            prior_units=prior_voiceover,
        )
        shortage = self._merge_shortage(shortage, voiceover_reason)
        if not generated:
            raise MixcutInsufficientAssets(details=self._shortage_details(0, shortage))
        for render in (
            await self.session.scalars(
                select(MixcutRender).where(MixcutRender.cut_id == cut.id)
            )
        ).all():
            if render.temp_key:
                # 只清 DB 字段；字节删除由调用方在 commit 成功后执行，避免
                # 最终 flush 回滚时旧待审 cut 的 temp_key 指向已删除文件。
                stale_temp_keys.append((render.id, render.temp_key))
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
        cut.effects = cut_effects[0] if cut_effects else None
        cut.combo_signature = self._combo_signature(generated[0])
        # 重做重生识别文本：清空上次编辑的 cues/版本/编辑人（ADR-0017 D9）。
        cut.subtitle_cues = None
        cut.subtitle_version = 0
        cut.subtitle_edited_by = ""
        cut.subtitle_edited_at = None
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
        render = self._queue_render(
            cut, await self._next_attempt(cut.id), kind=MixcutRenderKind.REVIEW
        )
        await self._flush_or_combo_conflict()
        return render

    async def _discard_cut(
        self, cut: MixcutCut, order: MixcutOrder, *, stale_temp_keys: list[tuple[str, str]]
    ) -> None:
        for render in (
            await self.session.scalars(select(MixcutRender).where(MixcutRender.cut_id == cut.id))
        ).all():
            if render.temp_key:
                stale_temp_keys.append((render.id, render.temp_key))
                render.temp_key = ""
                render.temp_size_bytes = 0
        cut.status = MixcutStatus.DISCARDED
        # 多 cut 混合态：若同单另一条 cut 正在 finalize（queued/rendering），
        # 不能把整单拉回 pending_review（否则 cancel 会误判不可取消）。
        other_statuses = (
            await self.session.scalars(
                select(MixcutCut.status).where(
                    MixcutCut.order_id == order.id, MixcutCut.id != cut.id
                )
            )
        ).all()
        if not any(
            status in {MixcutStatus.QUEUED, MixcutStatus.RENDERING}
            for status in other_statuses
        ):
            order.status = MixcutStatus.PENDING_REVIEW

    async def _finish_if_done(self, order: MixcutOrder) -> None:
        await finish_order_if_done(self.session, order)

    def _render_out(self, render: MixcutRender | None) -> MixcutRenderOut | None:
        if render is None:
            return None
        return MixcutRenderOut(
            id=render.id,
            attempt=render.attempt,
            kind="final" if render.kind == MixcutRenderKind.FINAL else "review",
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
            error_code=render.error_code,
        )

    @staticmethod
    def _shortage_details(generated: int, shortage: Shortage | None) -> dict[str, object]:
        details: dict[str, object] = {
            "maxCuts": generated,
            "shortages": (
                [
                    {
                        "segmentKey": shortage.segment_key,
                        "available": shortage.available,
                        "missing": shortage.missing,
                    }
                ]
                if shortage
                else []
            ),
        }
        if shortage is not None and shortage.reason:
            # 空 segmentKey 说不出「为什么不够」：把版本过旧这类原因直接给出来。
            details["reason"] = shortage.reason
        return details

    def _default_title(self) -> str:
        return f"未命名工单-{datetime.now(UTC).date().isoformat()}"

    def _queue_render(
        self,
        cut: MixcutCut,
        attempt: int = 1,
        *,
        kind: str = MixcutRenderKind.REVIEW,
    ) -> MixcutRender:
        render = MixcutRender(
            cut_id=cut.id,
            order_id=cut.order_id,
            attempt=attempt,
            kind=kind,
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
        for row in await self._other_live_cuts(cut):
            for pick in row.picks or []:
                asset_id = str(pick.get("assetId") or "")
                if asset_id:
                    usage[asset_id] = usage.get(asset_id, 0) + 1
        return usage

    async def _prior_picks_excluding(
        self, cut: MixcutCut
    ) -> list[list[dict[str, object]]]:
        """重做时的重合基准：同一工单里其它**未废弃** cuts 的 picks。"""
        return [list(row.picks or []) for row in await self._other_live_cuts(cut)]

    async def _other_live_cuts(self, cut: MixcutCut) -> Sequence[MixcutCut]:
        return (
            await self.session.scalars(
                select(MixcutCut).where(
                    MixcutCut.order_id == cut.order_id,
                    MixcutCut.id != cut.id,
                    MixcutCut.status != MixcutStatus.DISCARDED,
                )
            )
        ).all()

    async def _require_reviewer(self, reviewer_id: str) -> None:
        directory = get_reviewer_directory()
        if directory is None:
            raise MixcutReviewerInvalid()
        rows = await directory.reviewers(self.session, "mixcut:review")
        if reviewer_id not in {row.id for row in rows}:
            raise MixcutReviewerInvalid()

    async def _require_creatable_product(
        self, actor: CurrentUser, product_id: str, reuse_order_id: str | None
    ) -> None:
        """新建 vs 复用的归档口径：新建必须未归档，复用（同款再下单）允许归档。

        归档产品还留在历史工单和框架上，不能让「同款再下单」对它们判死；但也
        不能让归档产品被直接选来新建。所以放行的条件写死在这三件事上：带了来源
        工单、来源对当前用户可读、来源与请求是同一个产品。
        """
        product = await self.session.get(MixcutProduct, product_id)
        if product is None:
            raise MixcutProductNotFound(details={"productId": product_id})
        if reuse_order_id:
            source = await self.session.get(MixcutOrder, reuse_order_id)
            if source is None:
                raise MixcutOrderNotFound(details={"reuseOrderId": reuse_order_id})
            self._require_access(source, actor)
            if source.product_id != product_id:
                raise MixcutReuseMismatch(
                    details={
                        "reuseOrderId": reuse_order_id,
                        "productId": product_id,
                        "sourceProductId": source.product_id,
                    }
                )
            return
        if product.archived:
            raise MixcutProductArchived(details={"productId": product_id})

    async def _resolve_config(
        self,
        actor: CurrentUser,
        product_id: str,
        framework_id: str | None,
        config: MixcutOrderConfig | None,
    ) -> MixcutOrderConfig:
        """工单配置 = 框架配方（可能来自框架）+ 本单运行范围；产品只校验存在。"""
        if await self.session.get(MixcutProduct, product_id) is None:
            raise MixcutProductNotFound(details={"productId": product_id})
        if config is not None:
            resolved = config
        elif framework_id:
            framework = await self._load_framework(framework_id, actor)
            try:
                resolved = as_order_config(load_framework_config(framework.config))
            except ValueError as exc:
                raise MixcutInvalidFramework(details={"reason": str(exc)}) from exc
        else:
            raise MixcutInvalidFramework(details={"reason": "缺少框架或自定义配置"})
        await validate_framework_config(self.session, resolved)
        # 请求态（estimate / prepare / create / update 入参）里的 asr pins 一律不信任：
        # create / update_draft 随后按当前 ASR 状态重新固化（ADR-0016）。
        self._clear_subtitle_asr_pins(resolved)
        return resolved

    @staticmethod
    def _auto_subtitle(config: MixcutOrderConfig) -> bool:
        return config.subtitle is not None and config.subtitle.mode == "auto"

    @staticmethod
    def _clear_subtitle_asr_pins(config: MixcutOrderConfig) -> None:
        if config.subtitle is not None:
            config.subtitle.asr_model_version = None
            config.subtitle.asr_language = None

    def _pin_subtitle_asr(self, config: MixcutOrderConfig) -> None:
        """建单 / 改草稿时固化自动字幕的 ASR 缓存键（模型版本 + 语言）。

        auto：清空人工内容并把当前 `get_asr_status()` 写进 config，worker /
        `_remake_cut` 按固化键读缓存，避免包升级换键后读不到转写；
        manual：清空 `asr_*` 字段（只有 auto 使用）。
        """
        subtitle = config.subtitle
        if subtitle is None:
            return
        if subtitle.mode == "auto":
            asr = get_asr_status()
            subtitle.content = None
            subtitle.name = ""
            subtitle.format = "srt"
            subtitle.asr_model_version = asr.model_version
            subtitle.asr_language = asr.language
        else:
            subtitle.asr_model_version = None
            subtitle.asr_language = None

    def _asr_required(self, config: MixcutOrderConfig) -> bool:
        """是否需要准备/读取语音转写：口播去重 ≠ off 或 自动字幕开（ADR-0016）。"""
        return config.dedupe.voiceover != "off" or self._auto_subtitle(config)

    def _asr_key(self, config: MixcutOrderConfig) -> tuple[str, str]:
        """语音转写缓存键：优先 auto 字幕的固化 pins，缺失回退当前 ASR 状态。"""
        asr = get_asr_status()
        subtitle = config.subtitle
        if (
            subtitle is not None
            and subtitle.mode == "auto"
            and subtitle.asr_model_version
            and subtitle.asr_language
        ):
            return subtitle.asr_model_version, subtitle.asr_language
        return asr.model_version, asr.language

    def _stored_config(self, order: MixcutOrder) -> MixcutOrderConfig:
        """读工单配置；v1 旧行（07 清场前）读不动时不把整个列表打成 400。"""
        try:
            return load_order_config(order.config)
        except ValueError as exc:
            logger.warning("工单配置是旧版本 order=%s：%s", order.id, exc)
            return MixcutOrderConfig.model_construct(
                segments=[], limits=MixcutFrameworkLimits(), settings={}
            )

    def _out_config(self, order: MixcutOrder, strip_subtitle_content: bool) -> MixcutOrderConfig:
        """列表响应剥离字幕正文（保留 format/name），避免每页体积膨胀。"""
        config = self._stored_config(order)
        subtitle = getattr(config, "subtitle", None)
        if strip_subtitle_content and subtitle is not None:
            config = config.model_copy(deep=True)
            config.subtitle = subtitle.model_copy(update={"content": None})
        return config

    async def _pools(
        self, actor: CurrentUser, product_id: str, config: MixcutOrderConfig
    ) -> dict[str, SegmentPool]:
        await validate_segment_ranges(
            self.session, product_id=product_id, segments=config.segments
        )
        return await resolve_pools(
            self.session,
            actor=actor,
            product_id=product_id,
            segments=config.segments,
            lookup=self.lookup,
            limits=get_scope_limits(),
        )

    def _write_snapshot(
        self, order_id: str, pools: dict[str, SegmentPool]
    ) -> None:
        """把每段去重后的原片池冻结进快照表（同一原片只一行）。"""
        for segment_key, pool in pools.items():
            for asset in pool.assets:
                self.session.add(
                    MixcutSegmentPool(
                        order_id=order_id,
                        segment_key=segment_key,
                        library_asset_id=asset.library_asset_id,
                        mixcut_asset_id=asset.reference_id,
                    )
                )

    async def _snapshot_pools(
        self, order_id: str, config: MixcutOrderConfig
    ) -> dict[str, SegmentPool]:
        """读下单时冻结的段池：只丢掉原片已失效的，不重新按目录解析。"""
        rows = (
            await self.session.execute(
                select(
                    MixcutSegmentPool.segment_key,
                    MixcutSegmentPool.library_asset_id,
                    MixcutSegmentPool.mixcut_asset_id,
                )
                .where(MixcutSegmentPool.order_id == order_id)
                .order_by(
                    MixcutSegmentPool.segment_key, MixcutSegmentPool.library_asset_id
                )
            )
        ).all()
        if not rows:
            return {}
        library_ids = list(dict.fromkeys(str(row[1]) for row in rows))
        refs = await self.lookup.get_many(self.session, library_ids)
        by_segment: dict[str, list[PoolAsset]] = {}
        for segment_key, library_asset_id, reference_id in rows:
            ref = refs.get(str(library_asset_id))
            if ref is None or ref.state != LibraryAssetState.ACTIVE:
                continue
            by_segment.setdefault(str(segment_key), []).append(
                PoolAsset(
                    library_asset_id=str(library_asset_id),
                    reference_id=str(reference_id),
                    ref=ref,
                )
            )
        category_of = {segment.key: segment.category_id for segment in config.segments}
        return {
            key: SegmentPool(
                segment_key=key,
                category_id=category_of.get(key, ""),
                assets=tuple(assets),
            )
            for key, assets in by_segment.items()
        }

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
        # 「先 count 再插入」的窗口会让 50 个并发提交一起看到 0 条在途、一起通过。
        # 同一 owner 的容量校验先串行化：upsert 锁行 → `FOR UPDATE` → count。
        # 锁在事务提交时释放，后来的事务能看到前面已提交的 rendering 单。
        statement: Any = (
            sqlite_insert(MixcutSubmitLock)
            if self.settings.is_sqlite
            else pg_insert(MixcutSubmitLock)
        )
        await self.session.execute(
            statement.values(owner_id=owner_id).on_conflict_do_nothing(
                index_elements=[MixcutSubmitLock.owner_id]
            )
        )
        # SQLite 忽略 `FOR UPDATE`（与 `service.py::_lock_projection_rows` 同口径），
        # 并发语义只在 PG 上成立；SQLite 用例只保留顺序回归。
        await self.session.execute(
            select(MixcutSubmitLock.owner_id)
            .where(MixcutSubmitLock.owner_id == owner_id)
            .with_for_update()
        )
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

    def _require_video_access(
        self,
        order: MixcutOrder,
        actor: CurrentUser,
    ) -> None:
        """成片视频的读边界：能看这张工单的人就能看它的成片。

        owner / `mixcut:order:read:any` 保持；被指派且持 `mixcut:review` 的
        审片人可看该工单的成片（含通过后的回放）。`mixcut:review` 仍不是无差别
        的工单读权限：非本单审片人不能靠猜 cut/render id 读别人的成片。
        """
        if order.owner_id == actor.id or actor.has("mixcut:order:read:any"):
            return
        if order.reviewer_id == actor.id and actor.has("mixcut:review"):
            return
        raise MixcutOrderForbidden()

    async def _validate_order_media(
        self, actor: CurrentUser, config: MixcutOrderConfig
    ) -> None:
        """字幕/配乐的语义校验（结构由 Pydantic 负责，ADR-0006 / ADR-0016）。

        字幕：`mode="auto"` 不接受非空人工内容；manual（缺省）保持旧校验
        （SRT 至少一条时间轴，纯文本不能为空白）。
        配乐：素材存在、是音频、ACTIVE、且当前用户可读。
        失败用既有 400（BadRequest），details 带 reason / assetId。
        """
        subtitle = config.subtitle
        if subtitle is not None:
            content = (subtitle.content or "").strip()
            if subtitle.mode == "auto":
                if content:
                    raise BadRequest(
                        "自动字幕不接受人工字幕文本",
                        details={
                            "reason": (
                                "自动字幕不需要字幕内容；请关闭自动字幕后重新上传，"
                                "或移除 content"
                            )
                        },
                    )
            else:
                if not content:
                    raise BadRequest(
                        "字幕内容不能为空",
                        details={"reason": "请上传有内容的字幕文件"},
                    )
                if subtitle.format == "srt" and not is_valid_srt(content):
                    raise BadRequest(
                        "SRT 字幕格式不正确",
                        details={"reason": "SRT 至少需要一条时间轴（HH:MM:SS,mmm --> ...）"},
                    )

        music = config.music
        if music is None:
            return
        refs = await self.lookup.get_many(self.session, [music.asset_id])
        ref = refs.get(music.asset_id)
        if (
            ref is None
            or ref.kind != LibraryAssetKind.AUDIO
            or ref.state != LibraryAssetState.ACTIVE
        ):
            raise BadRequest(
                "配乐素材不可用",
                details={
                    "reason": "配乐必须是仍然可用的音频素材",
                    "assetId": music.asset_id,
                },
            )
        readable = await self.lookup.readable_ids(
            self.session, actor, [music.asset_id]
        )
        if music.asset_id not in readable:
            raise BadRequest(
                "配乐素材不可用",
                details={
                    "reason": "没有该音频素材的读取权限",
                    "assetId": music.asset_id,
                },
            )

    async def _scene_boundaries(
        self, pools: dict[str, SegmentPool]
    ) -> dict[str, list[float]]:
        """读本单候选素材的镜头边界缓存（只读，不触发检测）。"""
        asset_ids = {
            asset.library_asset_id
            for pool in pools.values()
            for asset in pool.assets
        }
        return await read_boundaries(self.session, sorted(asset_ids))

    @staticmethod
    def _make_cut_effects(
        seed: str, index: int, scale: float = 1.0
    ) -> dict[str, float | int]:
        """一条 cut 的视觉扰动参数（effects.version=2）；独立 RNG。

        抽取顺序固定，保证同 seed/index/scale 可复现。`scale` 是相对中性幅度的
        缩放（最弱 0.2 … 最强 1.0）：`zoom = 1 + Δ×scale`、`speed = 1 + Δ×scale`，
        不是把绝对 zoom 乘 0.2（那会得到 0.214 这种非法值）。
        `speed` 是**整体倍率**，只用于把每段 speed 乘大，渲染层不会再次应用。
        """
        rng = random.Random(f"{seed}:{index}:effect")
        strength = max(0.0, float(scale))
        return {
            "version": 2,
            "zoom": 1.0 + rng.uniform(0.07, 0.10) * strength,
            "rotation_deg": rng.uniform(0.3, 0.6) * strength,
            "brightness": rng.uniform(-0.03, 0.03) * strength,
            "contrast": rng.uniform(-0.03, 0.03) * strength,
            "saturation": rng.uniform(-0.05, 0.05) * strength,
            "speed": 1.0 + rng.uniform(0.02, 0.03) * strength,
        }

    @classmethod
    def _cut_effects_for(
        cls, config: MixcutOrderConfig, seed: str, cut_count: int
    ) -> list[dict[str, float | int]] | None:
        """按 visualLevel 生成整单 effects；none 返回 None（无 effects、无倍速）。"""
        scale = VISUAL_LEVEL_SCALE[config.dedupe.visual_level]
        if scale <= 0:
            return None
        return [
            cls._make_cut_effects(seed, index, scale)
            for index in range(cut_count)
        ]

    def _generate(
        self,
        config: MixcutOrderConfig,
        pools: dict[str, SegmentPool],
        cut_count: int,
        seed: str,
        *,
        usage: dict[str, int] | None = None,
        boundaries: dict[str, list[float]] | None = None,
        prior_picks: Sequence[Sequence[dict[str, object]]] = (),
        cut_effects: Sequence[dict[str, float | int]] | None = None,
        voiceover_index: VoiceoverIndex | None = None,
        prior_units: VoiceoverIndex | None = None,
    ) -> tuple[list[list[dict[str, object]]], Shortage | None]:
        """按段池随机凑整单：全单遵守使用上限（cap=None 不限）。

        每次 `_pick_cut` 后统一检查三条去重规则（被拒就用同一 rng 重选）：
        1. 一条成片内同一素材的同一源区间不能出现两次（不同入点允许）；
        2. 工单内组合签名（assetId 集合）不能与 prior/本批已生成重复；
        3. 口播去重（若开启）。
        先按同段轮换偏好试 20 次；仍被挡住就关掉轮换偏好再试 20 次（避免轮换把本来
        还能凑出的唯一组合卡死）。只有被接受的组合才累加 usage，被拒的尝试不占 batch 使用次数。

        选材偏好（不是拒绝规则）：同一段位按 (segmentKey, assetId) 统计本批使用次数，
        优先挑用得最少的素材——池子够覆盖时就是一条一轮、全部用上；池子小于成片数时
        才均匀重复。重做时 prior_picks 带入同工单其它未废弃 cuts，重做的那条同样避开
        本段已经用过的素材。`assetMaxUsesPerOrder` 仍是全单硬上限。
        """
        # 段为空只可能来自 v1 旧工单的兜底配置（07 清场前）：宁可报「素材不够」，
        # 也不能悄悄建出没有 pick 的空成片。details 里要写明原因——空的 segmentKey
        # 只会让用户以为是目录/标签配错，其实是配置版本过旧。
        if not config.segments:
            return [], Shortage(
                segment_key="",
                available=0,
                missing=cut_count,
                reason="工单配置版本过旧，请重新下单",
            )
        cap_value = config.limits.asset_max_uses_per_order
        # 0 = 不限（None）；>0 才是硬上限（按 pick 次数全单累计）。
        cap: int | None = None if cap_value <= 0 else cap_value
        usage = dict(usage or {})
        # 同段轮换：segmentKey -> assetId -> 本批（含 prior）已用次数。
        # prior_picks 来自重做时同工单其它未废弃 cuts；新单为空，从 0 起算。
        segment_usage: dict[str, dict[str, int]] = {}
        for prior in prior_picks:
            for pick in prior:
                seg_key = str(pick.get("segmentKey") or "")
                asset_id = str(pick.get("assetId") or "")
                if seg_key and asset_id:
                    counts = segment_usage.setdefault(seg_key, {})
                    counts[asset_id] = counts.get(asset_id, 0) + 1
        generated: list[list[dict[str, object]]] = []
        limits = get_scope_limits()
        cut_max_duration_sec = self._effective_cut_max_duration_sec(config, limits)
        # 旧 cut 的 combo_signature 可能是 NULL（不回填）：从 prior_picks 现场
        # 计算签名参与比较，保证老工单也受新规则保护。
        used_signatures = {
            self._combo_signature(list(prior)) for prior in prior_picks if prior
        }

        active_prior = prior_units or VoiceoverIndex()
        for index in range(cut_count):
            rng = random.Random(f"{seed}:{index}")
            effect = (
                cut_effects[index]
                if cut_effects is not None and index < len(cut_effects)
                else None
            )
            raw_multiplier = effect.get("speed") if effect else None
            speed_multiplier = (
                float(raw_multiplier)
                if isinstance(raw_multiplier, (int, float))
                else 1.0
            )
            # 入点用独立 rng：不能消耗选材 rng，否则「预估看到的组合 ≠ 建单组合」。
            start_rng = lambda key, index=index: random.Random(  # noqa: E731
                f"{seed}:{index}:{key}:start"
            )
            picks: list[dict[str, object]] | None = None
            # 组合唯一 / 同成片同区间 / 口播都是「被拒就重选」，共用 20 次尝试。
            attempts = transcript_cache.VOICEOVER_MAX_ATTEMPTS
            signature_blocked = False
            interval_blocked = False
            voiceover_blocked = False
            signature = ""
            for attempt in range(attempts * 2):
                picks, failed_segment, available = self._pick_cut(
                    rng,
                    config.segments,
                    pools,
                    usage,
                    cap,
                    limits.asset_max_duration_sec,
                    cut_max_duration_sec,
                    boundaries=boundaries,
                    start_rng_factory=start_rng,
                    speed_multiplier=speed_multiplier,
                    # 前 20 次按同段轮换偏好；仍被去重挡住时放下轮换偏好兜底，
                    # 避免「必须用最少次数的素材」把本来还能凑出的唯一组合卡死。
                    segment_usage=segment_usage if attempt < attempts else None,
                )
                if picks is None:
                    return generated, Shortage(
                        segment_key=failed_segment,
                        available=available,
                        missing=cut_count - index,
                        reason="在单段或单条时长上限内凑不出可用组合",
                    )
                current_voiceover = None
                if voiceover_index is not None:
                    asset_ids = {str(pick["assetId"]) for pick in picks}
                    current_voiceover = voiceover_index.subset(asset_ids)
                signature = self._combo_signature(picks)
                signature_ok = signature not in used_signatures
                interval_ok = not self._within_cut_interval_conflict(picks)
                voiceover_ok = current_voiceover is None or not (
                    transcript_cache.voiceover_conflict(
                        current_voiceover, active_prior
                    )
                )
                if not signature_ok:
                    signature_blocked = True
                if not interval_ok:
                    interval_blocked = True
                if not voiceover_ok:
                    voiceover_blocked = True
                if signature_ok and interval_ok and voiceover_ok:
                    break
            else:
                reasons: list[str] = []
                if signature_blocked:
                    reasons.append("工单内已有相同素材组合")
                if interval_blocked:
                    reasons.append("同一成片内同区间重复")
                if voiceover_blocked:
                    reasons.append("口播去重：台词重复")
                detail = "、".join(reasons) or "去重约束"
                return generated, Shortage(
                    segment_key="",
                    available=0,
                    missing=cut_count - index,
                    reason=f"被去重限制（{detail}），凑不出满足条件的组合",
                )
            used_signatures.add(signature)
            for pick in picks:
                asset_id = str(pick["assetId"])
                usage[asset_id] = usage.get(asset_id, 0) + 1
                seg_key = str(pick.get("segmentKey") or "")
                if seg_key:
                    counts = segment_usage.setdefault(seg_key, {})
                    counts[asset_id] = counts.get(asset_id, 0) + 1
            if current_voiceover is not None:
                active_prior = active_prior.merge(current_voiceover)
            generated.append(picks)
        return generated, None

    @staticmethod
    def _source_span(pick: dict[str, object]) -> tuple[float, float] | None:
        """一条 pick 用掉的**源片时间区间**（秒）；时长未知返回 None。

        有片段时长：`[startSec, startSec + clipDurationSec]` —— 倍速只改变输出
        时长，不改变用了原片多长。没有片段时长：整条原片 `[0, durationSec *
        speed]`（durationSec 是输出时长）。
        """
        clip = pick.get("clipDurationSec")
        speed = float(pick.get("speed") or 1.0)  # type: ignore[arg-type]
        start = float(pick.get("startSec") or 0.0)  # type: ignore[arg-type]
        if clip is not None:
            return (start, start + float(clip))  # type: ignore[arg-type]
        duration = pick.get("durationSec")
        if duration is None:
            return None
        return (0.0, float(duration) * speed)  # type: ignore[arg-type]

    @staticmethod
    def _combo_signature(picks: Sequence[dict[str, object]]) -> str:
        """工单内组合签名：assetId 集合（排序去重）的 SHA-256（64 hex）。

        集合语义：段位/顺序/重复出现都不改变签名；同一素材出现两次仍算一个 id。
        """
        asset_ids = sorted(
            {str(pick.get("assetId") or "") for pick in picks} - {""}
        )
        return hashlib.sha256("|".join(asset_ids).encode("utf-8")).hexdigest()

    @classmethod
    def _within_cut_interval_conflict(
        cls, picks: Sequence[dict[str, object]]
    ) -> bool:
        """一条成片内是否出现「同一素材的同一源区间」两次。

        规则（D4）：完全相同区间禁止；不同入点（区间不同，即使部分重叠）允许；
        任一方时长未知时无法证明不同，按重复保守禁止。
        """
        seen: dict[str, list[tuple[float, float] | None]] = {}
        for pick in picks:
            asset_id = str(pick.get("assetId") or "")
            if not asset_id:
                continue
            span = cls._source_span(pick)
            previous = seen.setdefault(asset_id, [])
            for other in previous:
                if span is None or other is None:
                    return True
                if span == other:
                    return True
            previous.append(span)
        return False

    @staticmethod
    def _is_combo_conflict_error(exc: IntegrityError) -> bool:
        """是否撞到工单内组合唯一索引（SQLite 与 PG 的错误文案都认）。"""
        text = str(getattr(exc, "orig", exc))
        return "combo_signature" in text or "uq_mixcut_cuts_order_combo" in text

    def _combo_conflict(self, exc: IntegrityError) -> MixcutInsufficientAssets:
        """把组合唯一索引冲突翻译成可读 409（不回 500、不泄漏 SQL 细节）。"""
        return MixcutInsufficientAssets(
            details={
                "reason": "素材集合已被本单另一条成片使用，请调整素材或条数后重试",
                "maxCuts": 0,
                "shortages": [],
            }
        )

    async def _commit_or_combo_conflict(self) -> None:
        try:
            await self.session.commit()
        except IntegrityError as exc:
            if not self._is_combo_conflict_error(exc):
                raise
            await self.session.rollback()
            raise self._combo_conflict(exc) from exc

    async def _flush_or_combo_conflict(self) -> None:
        try:
            await self.session.flush()
        except IntegrityError as exc:
            if not self._is_combo_conflict_error(exc):
                raise
            await self.session.rollback()
            raise self._combo_conflict(exc) from exc

    def _pick_cut(
        self,
        rng: random.Random,
        segments: Sequence[MixcutOrderSegment],
        pools: dict[str, SegmentPool],
        usage: dict[str, int],
        cap: int | None,
        max_asset_duration_sec: int,
        max_cut_duration_sec: float,
        *,
        boundaries: dict[str, list[float]] | None = None,
        start_rng_factory: Callable[[str], random.Random] | None = None,
        speed_multiplier: float = 1.0,
        segment_usage: Mapping[str, Mapping[str, int]] | None = None,
    ) -> tuple[list[dict[str, object]] | None, str, int]:
        """给一条成片选材：遵守全单上限，并落在两个时长上限内。

        同一素材允许出现在不同段（新语义）：这里只负责「单段时长/成片时长/cap」，
        同成片同区间与组合唯一由 `_generate` 在拿到 picks 后统一检查并重选。
        `cap=None` = 不限。先随机试几次；都凑不出时用「各段取最短可用素材」兜底。
        未知时长的素材不参与时长限制（图片等没有时长），与旧行为一致。

        `segment_usage` 给了时，每段先按该段已用次数分桶、只保留用得最少的素材，
        再在桶内随机（同优先级之间保留随机感）；时长不合适的素材不参与分桶。
        """
        def pairs_for(
            segment: MixcutOrderSegment, local_usage: dict[str, int]
        ) -> list[tuple[PoolAsset, float | None]]:
            pool = pools.get(segment.key)
            pairs: list[tuple[PoolAsset, float | None]] = []
            for asset in pool.assets if pool is not None else ():
                # cap 按 pick 次数计：同一 cut 里出现两次也要算 2 次。
                if (
                    cap is not None
                    and usage.get(asset.library_asset_id, 0)
                    + local_usage.get(asset.library_asset_id, 0)
                    >= cap
                ):
                    continue
                duration = self._segment_duration_sec(
                    segment, asset, speed_multiplier
                )
                if duration is not None and duration > max_asset_duration_sec:
                    continue
                pairs.append((asset, duration))
            return pairs

        def prefer_unused(
            pairs: list[tuple[PoolAsset, float | None]], used: set[str]
        ) -> list[tuple[PoolAsset, float | None]]:
            """一条成片里优先选还没用过的素材；池子不够时才允许复用。

            复用本身是合法的（同区间检查在 `_generate`），但随机选材若从一开始
            就允许重复，「20 段/20 素材」这类配置几乎永远撞同区间；先用旧行为
            （段内尽量不重复）能保持可预期，池子耗尽再退回复用。
            """
            unused = [
                item for item in pairs if item[0].library_asset_id not in used
            ]
            return unused or pairs

        def build(
            choose: Callable[
                [list[tuple[PoolAsset, float | None]]],
                tuple[PoolAsset, float | None],
            ],
        ) -> tuple[list[dict[str, object]] | None, str, int]:
            used: set[str] = set()
            local_usage: dict[str, int] = {}
            picks: list[dict[str, object]] = []
            total = 0.0
            for index, segment in enumerate(segments):
                pairs = prefer_unused(pairs_for(segment, local_usage), used)
                if not pairs:
                    pool = pools.get(segment.key)
                    return None, segment.key, len(pool.assets) if pool is not None else 0
                reserve = 0.0
                for later in segments[index + 1 :]:
                    later_pairs = prefer_unused(
                        pairs_for(later, local_usage), used
                    )
                    if not later_pairs:
                        pool = pools.get(later.key)
                        return (
                            None,
                            later.key,
                            len(pool.assets) if pool is not None else 0,
                        )
                    known = [duration for _, duration in later_pairs if duration is not None]
                    if known:
                        reserve += min(known)
                fitting = [
                    item
                    for item in pairs
                    if item[1] is None or total + item[1] + reserve <= max_cut_duration_sec
                ]
                if not fitting:
                    pool = pools.get(segment.key)
                    return None, segment.key, len(pool.assets) if pool is not None else 0
                counts = (
                    segment_usage.get(segment.key)
                    if segment_usage is not None
                    else None
                )
                if counts:
                    least_used = min(
                        counts.get(item[0].library_asset_id, 0) for item in fitting
                    )
                    fitting = [
                        item
                        for item in fitting
                        if counts.get(item[0].library_asset_id, 0) == least_used
                    ]
                asset, duration = choose(fitting)
                used.add(asset.library_asset_id)
                local_usage[asset.library_asset_id] = (
                    local_usage.get(asset.library_asset_id, 0) + 1
                )
                start = self._start_sec(
                    segment, asset, boundaries, start_rng_factory
                )
                picks.append(
                    self._pick(
                        segment,
                        asset,
                        start=start,
                        speed_multiplier=speed_multiplier,
                    )
                )
                total += duration or 0.0
            return picks, "", 0

        for _ in range(8):
            picks, failed_segment, available = build(rng.choice)
            if picks is not None:
                return picks, "", 0
        return build(
            lambda fitting: min(
                fitting,
                key=lambda item: (item[1] is None, item[1] or 0.0),
            )
        )

    @staticmethod
    def _effective_cut_max_duration_sec(
        config: MixcutOrderConfig, limits: ScopeLimits
    ) -> float:
        """这一单生效的成片时长上限（秒）。

        工单/配方里写了就以它为准，但**只能收紧**：运维那个键（
        `MIXCUT_CUT_MAX_DURATION_SEC`）是护栏 —— 运行时配置页写的是「单条成片
        最长时长」，不是默认值。所以取两者的较小值：用户能让这一单更短，
        要更长得由运维在 OPS 调全局。

        片段是完整原片（ADR-0001）时，成片长度由素材决定 —— 这一条是用户
        唯一能自己拧的旋钮（让这一单更短，贴合平台要求）。
        """
        override = config.limits.cut_max_duration_sec
        global_limit = float(limits.cut_max_duration_sec)
        if override is None:
            return global_limit
        return min(float(override), global_limit)

    @staticmethod
    def _duration_bounds(
        segment: MixcutOrderSegment,
        assets: Sequence[PoolAsset],
        limits: ScopeLimits,
        cut_max_duration_sec: float,
        *,
        speed_multiplier: float = 1.0,
    ) -> tuple[float | None, float | None]:
        """候选素材能进成片的时长下界/上界（秒）。

        片段是**完整原片**（ADR-0001），时长不由用户定，所以只能给区间：
        抽到最短的那条有多短、抽到最长的那条有多长。

        口径必须与选材（`_pick_cut`）完全一致，否则会出现「估出来 40 秒、
        渲出来 2 秒」这种对不上的账：

        - 量的是**用进成片的长度**（`_segment_duration_sec`：片段时长与原片
          长度取小），不是原片长度 —— 设了片段时长后，40 秒的原片只取 2 秒，
          它仍然过得了单段上限；
        - 超过单段上限的素材选材时会被跳过，不参与区间；
        - 时长未知的素材不参与区间；
        - 上界还要压到这一单的成片时长上限 —— 一段不可能比整条成片还长。
        """
        values = [
            effective
            for asset in assets
            if (
                effective := MixcutOrderService._segment_duration_sec(
                    segment, asset, speed_multiplier
                )
            )
            is not None
            and effective <= limits.asset_max_duration_sec
        ]
        if not values:
            return None, None
        low = min(values)
        high = min(max(values), cut_max_duration_sec)
        if low > high:
            # 这一段连最短的那条都超过这一单的成片上限 —— 这一段根本放不进去，
            # 别给出「20s–15s」这种倒挂的区间。
            return None, None
        return low, high

    @staticmethod
    def _asset_duration_sec(asset: PoolAsset) -> float | None:
        duration_ms = asset.ref.duration_ms
        return None if duration_ms is None else duration_ms / 1000.0

    @staticmethod
    def _segment_duration_sec(
        segment: MixcutOrderSegment,
        asset: PoolAsset,
        speed_multiplier: float = 1.0,
    ) -> float | None:
        """这一段用这条原片时的实际片段时长。

        段里设了片段时长就取它（不超过原片总长），没设就是整段原片。

        时长上限按**片段时长**算：设了片段时长后，原片再长也不该被单段上限
        拒掉 —— 实际只用其中几秒。一条成片的总时长上限同理。

        B 的画面扰动把整条 cut 的统一倍率乘到段倍速上；这里必须用**有效
        倍速**算输出时长，否则预估/时长上限会和真实成片对不上。
        """
        total = MixcutOrderService._asset_duration_sec(asset)
        clip = segment.clip_duration_sec
        speed = (segment.speed or 1.0) * speed_multiplier
        if clip is None:
            return None if total is None else total / speed
        if total is None:
            return clip / speed
        # M1 的片段时长是**源长度**；倍速后成片里占的长度按输出算（ADR-0005）。
        return min(clip, total) / speed

    @classmethod
    def _combined_duration_bounds(
        cls,
        segment: MixcutOrderSegment,
        assets: Sequence[PoolAsset],
        limits: ScopeLimits,
        cut_max_duration_sec: float,
        speed_multipliers: Sequence[float],
    ) -> tuple[float | None, float | None]:
        """多档倍率下的区间并集：最低取最小、最高取最大，罩住实际倍率。"""
        pairs = [
            cls._duration_bounds(
                segment,
                assets,
                limits,
                cut_max_duration_sec,
                speed_multiplier=multiplier,
            )
            for multiplier in speed_multipliers
        ]
        lows = [low for low, _ in pairs if low is not None]
        highs = [high for _, high in pairs if high is not None]
        return (
            min(lows) if lows else None,
            max(highs) if highs else None,
        )

    @classmethod
    def _start_sec(
        cls,
        segment: MixcutOrderSegment,
        asset: PoolAsset,
        boundaries: dict[str, list[float]] | None,
        start_rng_factory: Callable[[str], random.Random] | None,
    ) -> float:
        """这一段用这条原片时的入点（秒）。

        只有设了片段时长才选入点；合法边界 = `0 < b <= 原片时长 - 片段时长`。
        没有缓存/没有合法边界/时长未知 → 回退 0（不阻塞建单）。
        使用独立 rng（`seed:index:segmentKey:start`），不消耗选材 rng。
        """
        clip = segment.clip_duration_sec
        if clip is None or not boundaries:
            return 0.0
        total = cls._asset_duration_sec(asset)
        if total is None:
            return 0.0
        latest = total - clip
        if latest <= 0:
            return 0.0
        candidates = sorted(
            float(value)
            for value in boundaries.get(asset.library_asset_id, ())
            if 0 < float(value) <= latest
        )
        if not candidates:
            return 0.0
        rng = start_rng_factory(segment.key) if start_rng_factory else None
        return float(rng.choice(candidates)) if rng else float(candidates[0])

    def _pick(
        self,
        segment: MixcutOrderSegment,
        asset: PoolAsset,
        *,
        start: float = 0.0,
        speed_multiplier: float = 1.0,
    ) -> dict[str, object]:
        ref = asset.ref
        clip = segment.clip_duration_sec
        speed = (segment.speed or 1.0) * speed_multiplier
        total = self._asset_duration_sec(asset)
        if clip is None:
            source: float | None = ref.duration_ms / 1000 if ref.duration_ms else None
        elif total is None:
            # D1-A：原片比片段短时按实际长度截短（min），不缩小候选池。
            source = clip
        else:
            source = min(clip, max(0.0, total - start))
        duration = None if source is None else source / speed
        pick: dict[str, object] = {
            "segmentKey": segment.key,
            "categoryId": segment.category_id,
            "assetId": asset.library_asset_id,
            "name": ref.name,
            # 片段时长：默认整段原片（一期行为），设了片段时长就是那一段。
            # 消费方（审片页显示、worker 渲染）都按这一个口径读。
            "durationSec": duration,
            "width": ref.width or None,
            "height": ref.height or None,
            "hasAudio": ref.has_audio,
        }
        if clip is not None:
            # 入点来自镜头边界缓存（ADR-0004）；无缓存/无合法边界时是 0。
            pick["startSec"] = float(start)
            pick["clipDurationSec"] = clip
        # 只在非默认值时固化，保持旧 picks 形状不变（worker 缺省按 1/1/none）。
        if speed != 1:
            pick["speed"] = speed
        volume = segment.volume
        if volume != 1:
            pick["volume"] = volume
        if segment.transition != "none":
            pick["transition"] = segment.transition
        return pick

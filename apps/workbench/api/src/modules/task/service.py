"""任务领域服务：业务规则都在这一层，路由只做协议转换。

事务边界明确：一次 service 方法 = 一次提交。

注意这里的 service **不认识供应商、不认识队列协议细节**：
创建任务只调用 `runner.dispatch()`，提交/轮询/重试/事件都由生成框架负责。
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from pathlib import PurePosixPath
from typing import Any

import httpx
from sqlalchemy import Select, delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from core.audit import record as audit
from core.config import get_settings
from core.context import CurrentUser
from core.exceptions import (
    BadRequest,
    Conflict,
    Forbidden,
    InvalidState,
    NotImplementedFeature,
    RateLimited,
    UpstreamError,
)
from core.idempotency import fingerprint_matches, request_fingerprint
from core.library_refs import normalize_reference_ids, resolve_reference_images
from core.library_text import dumps_text_refs, freeze_text_refs
from core.logging import get_logger
from core.ports.billing import TaskCost, billing
from core.ports.frame_candidates import (
    FrameReferenceInfo,
    get_frame_reference_resolver,
    has_frame_reference_resolver,
)
from core.ports.library_lookup import (
    LibraryAssetKind,
    LibraryAssetRef,
    LibraryAssetState,
    LibraryVisibility,
    get_library_lookup,
    has_library_lookup,
)
from core.ports.submission_ledger import abandon_submission
from core.ports.template_catalog import get_template_catalog, has_template_catalog
from core.reference_limits import check_reference_duration, check_side_lengths
from core.response import PageParams
from db.clock import read_now
from db.guarded_update import update_with_predicate
from generation.runner import get_runner
from infra import get_storage
from infra.ai.base import (
    CancelCapable,
    Capability,
    ModelSpec,
    ReferenceLimit,
    reference_limits_of,
)
from infra.ai.router import ModelRouter
from infra.artifacts import artifact_urls
from infra.queue.base import JobQueue
from modules.task.enums import STATUS_LABEL, AspectRatio, TaskScope, TaskStatus
from modules.task.feed_schema import (
    TaskTagDimensionOut,
    TaskTagOptionsOut,
    TaskTagValueOut,
)
from modules.task.models import (
    TaskAssetReference,
    TaskFavorite,
    TaskIdempotencyTombstone,
    VideoTask,
    dumps_frame_refs,
    dumps_params,
    parse_frame_refs_json,
    remember_previous_external_id,
)
from modules.task.params import (
    resolve_aspect_ratio,
    resolve_billing_mode,
    resolve_duration,
    resolve_extra_params,
    resolve_model,
    resolve_style_preset,
)
from modules.task.permissions import (
    PERM_CANCEL_ANY,
    PERM_READ_ALL,
    PERM_RETRY_ANY,
)
from modules.task.pipeline import KIND_VIDEO
from modules.task.repository import TaskRepository
from modules.task.schema import (
    CreateTaskIn,
    TaskCostOut,
    TaskListOut,
    TaskListQuery,
    TaskOut,
    TaskRetryOut,
    TaskStats,
    TaskVariantOut,
)
from modules.task.tag_scope import configured_dimension_ids

logger = get_logger(__name__)


def cost_out(cost: TaskCost | None, *, billing_mode: str | None = None) -> TaskCostOut:
    """端口结果 → 出参。

    状态优先级（前一条压过后面所有）：

    1. `billingMode == "free"` 且**没有净额**（端口没这条记录，或记录里金额为空）
       → `free`。免费队列没花钱，但供应商不上报时端口给不出金额；这是
       「免费队列 + 无金额」的唯一豁免。金额明确为 0 的记录不算（见下条）。
    2. 其余情况照抄端口的状态与金额，**不**把 None 说成 `settled`——未知就是
       未知，前端据此显示「暂无花费」而不是「0」。供应商明确上报 0 元时照抄
       `settled + 0`，前端显示 `¥0.00`；**不**改写成 `free`：免费供应商与付费
       供应商上报 0 是同一个金额事实，不应出现两种文案。免费队列若真留下
       0 或正数净额，同样照抄端口（0 元 / 异常扣费都要看得见）。

    所以免费队列若真留下正数净额（`amount_fen` > 0），出参是端口的 `settled`
    + 真实金额：那是异常扣费，必须让它露出来，不能被 `free` 盖掉——`free`
    的含义就是「没花钱」，两者同时成立是自相矛盾。
    """
    free = billing_mode == "free" and (cost is None or cost.amount_fen is None)
    if cost is None:
        return TaskCostOut(state="free" if free else "unknown")
    return TaskCostOut(
        amount_fen=cost.amount_fen,
        state="free" if free else cost.state,
        kind=cost.kind,
        converted=cost.converted,
        refunded_fen=cost.refunded_fen,
        occurred_at=cost.occurred_at,
    )


async def load_costs(*, source: str, task_ids: Sequence[str]) -> dict[str, TaskCost]:
    """一次批量读花费。端口没接上、或读失败时返回空表：调用方按「没有计费数据」处理。

    计费是**次要数据源**：事件表缺列 / 迁移没跑 / 数据库抖动都不该让任务中心
    （详情、列表、任务中心 feed）整页 500。读不出来就是「不知道花了多少」，
    前端显示「暂无花费」，等下一次请求再试。

    `asyncio.CancelledError` 继承自 `BaseException`，下面的 `except Exception`
    捕不到它，取消语义不受影响。
    """
    port = billing()
    if port is None or not task_ids:
        return {}
    try:
        return await port.task_costs(source=source, task_ids=task_ids)
    except Exception:  # noqa: BLE001 - 次要数据源不可用只能降级，不能让任务中心跟着挂
        logger.warning(
            "读取任务花费失败，按未知处理 source=%s count=%d",
            source,
            len(task_ids),
            exc_info=True,
        )
        return {}


def merge_task_costs(base: TaskCost | None, extras: Sequence[TaskCost]) -> TaskCost | None:
    """把截帧生图费用并入视频任务花费（只影响展示，不改计费流水）。

    流水仍分别记在视频与各自的截帧生图作业上；用量看板直接按流水求和，
    不会因为视频任务多展示了一段并入金额就重复计费。
    """
    components = [item for item in (base, *extras) if item is not None]
    if not components:
        return None
    if base is not None and not any(item.amount_fen is not None for item in extras):
        # 没有可并入的截帧金额：保持视频自身口径（unknown/estimate/free 交给 cost_out）
        return base
    known = [item for item in components if item.amount_fen is not None]
    if not known:
        return base
    converted = any(item.converted for item in known)
    kinds = {item.kind for item in known if item.kind is not None}
    kind = next(iter(kinds)) if len(kinds) == 1 else ("credits" if converted else "money")
    moments = [item.occurred_at for item in known if item.occurred_at is not None]
    return TaskCost(
        amount_fen=sum(item.amount_fen or 0 for item in known),
        state="settled",
        kind=kind,
        converted=converted,
        refunded_fen=sum(item.refunded_fen for item in components),
        occurred_at=max(moments) if moments else None,
    )


async def load_frame_cost_components(
    session: AsyncSession | None, task_ids: Sequence[str]
) -> dict[str, list[TaskCost]]:
    """已归属到这些视频任务的截帧批次费用 → 视频任务 id → 各生图作业花费。"""
    if session is None or not task_ids or not has_frame_reference_resolver():
        return {}
    try:
        links = await get_frame_reference_resolver().cost_image_job_ids_by_task(
            session, task_ids
        )
    except Exception:  # noqa: BLE001 - 费用归属是次要数据，读不出来按不并入处理
        logger.warning("读取截帧生图费用归属失败 count=%d", len(task_ids), exc_info=True)
        return {}
    job_ids = sorted({job_id for ids in links.values() for job_id in ids if job_id})
    if not job_ids:
        return {}
    image_costs = await load_costs(source="image", task_ids=job_ids)
    out: dict[str, list[TaskCost]] = {}
    for task_id, ids in links.items():
        components = [image_costs[job_id] for job_id in ids if job_id in image_costs]
        if components:
            out[task_id] = components
    return out


async def load_video_costs(
    *, task_ids: Sequence[str], session: AsyncSession | None = None
) -> dict[str, TaskCost]:
    """视频任务花费：视频自身流水 + 已归给它的截帧生图费用（仅展示口径）。"""
    costs = await load_costs(source="video", task_ids=task_ids)
    components = await load_frame_cost_components(session, task_ids)
    for task_id, extras in components.items():
        merged = merge_task_costs(costs.get(task_id), extras)
        if merged is not None:
            costs[task_id] = merged
    return costs

#: 去字幕模型的 id（驱动里同名常量；这里只用它写库与解析规格）
DESUBTITLE_MODEL_ID = "libtv-subtitle-eraser"


def _desubtitle_size(aspect_ratio: str) -> tuple[int, int]:
    """画幅 → 上游要的 `videoListV2` 宽高。

    取 720P 那一档：去字幕是**擦除**，不放大分辨率，给原片尺寸即可；
    给错也不影响出片，只影响上游的排队与切片估算。
    """
    try:
        left, right = aspect_ratio.split(":", 1)
        width, height = int(left), int(right)
        if width <= 0 or height <= 0:
            raise ValueError
    except ValueError:
        return 720, 1280
    # 短边固定 720P，长边按比例取整到 8 的倍数（编码器对奇数尺寸不友好）。
    if width >= height:
        return max(720, round(720 * width / height / 8) * 8), 720
    return 720, max(720, round(720 * height / width / 8) * 8)



DEFAULT_TITLE = "未命名任务"

#: 视频 / 音频参考素材的时长门禁统一由 `core/reference_limits.py` 持有
#: （兜底单段 1–15 秒、同类合计 15 秒；模型/provider 声明了更宽/更紧的区间时
#: 以声明为准，如 Agnes 音频 2–12 秒、LibTV Seedance 2.5 Flash 参考视频 1–30 秒）。
#: 受理期在资产库时长上判一次，物化期按真实字节再判一次，两处共用同一判据。

#: 报错文案里的素材称呼。三处判据（张数 / 字节 / 时长）共用一份，避免
#: 同一件事在不同错误里被叫成「音频」和「音轨」。
_REFERENCE_KIND_LABELS = {"image": "图片", "video": "视频", "audio": "音频"}


def _kind_label(kind: str) -> str:
    return _REFERENCE_KIND_LABELS.get(kind, kind)


def _mb(size: int) -> str:
    """给人看的体积（判据全是整 MB，不必处理小数）。"""
    return f"{size // (1024 * 1024)}MB"


def _provider_limits(spec: ModelSpec, provider: Any) -> dict[str, ReferenceLimit]:
    return reference_limits_of(provider, spec.id)


def _check_reference_limits(spec: ModelSpec, provider: Any, references: Sequence[Any]) -> None:
    """按供应商声明的参考素材限制校验（张数 / 图片边长 / 体积）。

    限制由**供应商**声明（`ReferenceLimitsCapable`），不是各链各写一份：
    图片边长范围各渠道不一样（Agnes 256-5760，百炼 240-8000），写成全局
    常量就会把「百炼能用的图」在受理期拒掉，而用户不知道错在哪。

    边长按资产库里的宽高判；**宽高为 0**（历史行 / 未探测完）时放行 ——
    提交前还有一道按真实字节的检查（`core.reference_limits`），两道都过
    才不会被上游一句英文打回。

    体积同理：`size_bytes` 为 0 的行跳过单份判、也不计入合计（拿 0 当真实
    体积会把「一张图」算成 0 字节，合计永远不超限 —— 那是假通过）。物化期
    读真实字节时还有一道。
    """
    limits = _provider_limits(spec, provider)
    if not limits:
        return
    counts: dict[str, int] = {}
    for ref in references:
        counts[ref.kind.value] = counts.get(ref.kind.value, 0) + 1
    for kind, count in counts.items():
        limit = limits.get(kind)
        if limit is None or not limit.max_count:
            continue
        if count > limit.max_count:
            raise BadRequest(
                f"模型 {spec.label} 最多接受 {limit.max_count} 个 {kind} 参考素材，"
                f"本次传了 {count} 个"
            )
    for ref in references:
        limit = limits.get(ref.kind.value)
        if limit is None or not limit.min_side or not limit.max_side:
            continue
        if not ref.width or not ref.height:
            continue
        check_side_lengths(
            label=ref.name or ref.id,
            width=ref.width,
            height=ref.height,
            min_side=limit.min_side,
            max_side=limit.max_side,
        )
    # 体积：**先判单份再判合计**。反过来的话，五张图里有一张 30MB 时用户
    # 只会看到「合计超了 50MB」，猜不到该压哪一张。
    totals: dict[str, int] = {}
    for ref in references:
        limit = limits.get(ref.kind.value)
        if limit is None:
            continue
        size = ref.size_bytes
        if not size:
            continue
        if limit.max_bytes and size > limit.max_bytes:
            raise BadRequest(
                f"{_kind_label(ref.kind.value)}参考素材「{ref.name or ref.id}」"
                f"超过 {_mb(limit.max_bytes)}，请压缩后再提交"
            )
        totals[ref.kind.value] = totals.get(ref.kind.value, 0) + size
    for kind, total in totals.items():
        limit = limits.get(kind)
        if limit is None or not limit.max_total_bytes:
            continue
        if total > limit.max_total_bytes:
            raise BadRequest(
                f"{_kind_label(kind)}参考素材合计不能超过 "
                f"{_mb(limit.max_total_bytes)}（本次合计 {_mb(total)}），"
                "请减少素材或压缩后再提交"
            )


def _check_reference_durations(
    spec: ModelSpec, provider: Any, references: Sequence[Any]
) -> None:
    """校验视频 / 音频参考素材的时长（单段上限 + 同类合计上限）。

    **时长区间优先取供应商声明**：Agnes 视频的音频是 2–12 秒且**合计**也不得
    超过 12 秒（三段各 5 秒单看都合法、合计 15 秒照样被上游拒）。供应商没声明
    就退回兜底的 1–15 秒 —— 那是 LibTV「原片」的口径，不能拿它去判 Agnes。

    **静默跳过没有时长信息的那几条**：资产库里的 `duration` 可能是 0（历史
    行、未探测完），这时拿不到可信的时长，判「超长」会误伤合法素材。物化期
    会重新探测真实字节，那时才判得准。
    """
    limits = _provider_limits(spec, provider)
    totals = {"video": 0.0, "audio": 0.0}
    for ref in references:
        kind = ref.kind.value
        if kind not in totals:
            continue
        millis = ref.duration_ms
        if not millis:
            continue
        totals[kind] = check_reference_duration(
            kind_label=_kind_label(kind),
            label=ref.name or ref.id,
            seconds=millis / 1000,
            limit=limits.get(kind),
            accumulated=totals[kind],
        )


def merge_tags(
    asset_tags: Mapping[str, list[str]], asset_ids: Sequence[str] | None
) -> list[str]:
    """几张素材的标签并成一份（去重、保序）。

    保的是「素材的顺序 → 标签的顺序」：同一张卡上标签的次序跟着素材走，
    刷新一次位置不变。
    """
    picked: list[str] = []
    for asset_id in asset_ids or []:
        for name in asset_tags.get(str(asset_id), []):
            if name not in picked:
                picked.append(name)
    return picked


def _reference_kinds(spec: ModelSpec) -> tuple[LibraryAssetKind, ...]:
    """这个模型能收哪几类参考素材 —— **由模型声明**。

    声明为空时按三类都收处理：兼容只声明了张数、没声明类型的旧模型，
    也避免一次「声明写错」把整条受理期堵死。
    """
    fallback = (
        LibraryAssetKind.IMAGE,
        LibraryAssetKind.VIDEO,
        LibraryAssetKind.AUDIO,
    )
    if not spec.reference_kinds:
        return fallback
    kinds: list[LibraryAssetKind] = []
    for raw in spec.reference_kinds:
        try:
            kind = LibraryAssetKind(str(raw))
        except ValueError:
            logger.warning("模型 %s 声明了未知的参考素材类型 %r，已忽略", spec.id, raw)
            continue
        if kind in fallback:
            kinds.append(kind)
    return tuple(kinds) or fallback


# 帧参考（模板帧替换选中候选）的受理期辅助：mime/后缀推导、合成资产快照、
# 快照复制。候选表属于 template_pack，这里只经 `core.ports.frame_candidates`
# 取只读事实，不 import 业务模块。
_IMAGE_SUFFIX_BY_MIME = {
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/webp": ".webp",
}
_IMAGE_MIME_BY_SUFFIX = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
}


def _normalize_frame_ids(raw: Sequence[str]) -> list[str]:
    """去空白、去重保序；空白 id 直接拒绝（不能静默当作没选帧）。"""
    cleaned = [item.strip() for item in raw]
    if any(not item for item in cleaned):
        raise BadRequest("帧参考 id 不能为空")
    return list(dict.fromkeys(cleaned))


def _frame_mime_and_suffix(storage_key: str, mime_type: str) -> tuple[str, str]:
    """从候选 key / mime 推出（content_type, 后缀）；认不出的按 png 处理。"""
    suffix = PurePosixPath(storage_key).suffix.lower()
    declared = (mime_type or "").strip().lower()
    if suffix in _IMAGE_MIME_BY_SUFFIX:
        return (
            declared if declared in _IMAGE_SUFFIX_BY_MIME else _IMAGE_MIME_BY_SUFFIX[suffix],
            suffix,
        )
    suffix = _IMAGE_SUFFIX_BY_MIME.get(declared, ".png")
    mime = declared if declared in _IMAGE_SUFFIX_BY_MIME else _IMAGE_MIME_BY_SUFFIX[suffix]
    return mime, suffix


def _frame_asset_ref(info: FrameReferenceInfo, index: int) -> LibraryAssetRef:
    """把只读候选信息合成 `LibraryAssetRef`，参与现有的张数/体积/类型校验。

    `duration_ms=None` 让时长门禁跳过（帧是图片）；`width/height=0` 让受理期
    边长门禁跳过（物化期还有一道按真实字节的检查）。
    """
    return LibraryAssetRef(
        id=info.id,
        owner_id=info.owner_id,
        kind=LibraryAssetKind.IMAGE,
        name=f"参考帧 {index + 1}",
        state=LibraryAssetState.ACTIVE,
        visibility=LibraryVisibility.PERSONAL,
        mime_type=info.mime_type,
        storage_key=info.storage_key,
        size_bytes=info.size_bytes,
        duration_ms=None,
    )


async def _resolve_frame_references(
    session: AsyncSession,
    actor: CurrentUser,
    payload: CreateTaskIn,
    frame_ids: Sequence[str],
) -> list[FrameReferenceInfo]:
    """经端口校验帧候选（存在/本人/成功/批次有效/模板版本匹配），返回快照信息。"""
    if not frame_ids:
        return []
    resolver = get_frame_reference_resolver()
    infos = await resolver.resolve(session, actor.id, frame_ids)
    missing = [candidate_id for candidate_id in frame_ids if candidate_id not in infos]
    if missing:
        raise BadRequest(f"候选帧不存在或已失效：{'、'.join(missing)}")
    request_key = (payload.template_key or "").strip()
    request_version = payload.template_version
    now = datetime.now(tz=UTC)
    resolved: list[FrameReferenceInfo] = []
    for candidate_id in frame_ids:
        info = infos[candidate_id]
        if info.owner_id != actor.id:
            raise Forbidden(f"无权使用候选帧：{candidate_id}")
        if not request_key or request_version is None:
            raise BadRequest("使用帧参考时必须同时提供 templateKey 与 templateVersion")
        if info.template_key != request_key or info.template_version != request_version:
            raise BadRequest(f"候选帧不属于当前模板版本：{candidate_id}")
        if info.status != "succeeded":
            raise BadRequest(f"候选帧尚未生成成功：{candidate_id}")
        if info.batch_status in ("expired", "discarded"):
            raise BadRequest(f"候选帧批次已失效：{candidate_id}")
        expires = info.expires_at
        if expires is not None:
            if expires.tzinfo is None:
                expires = expires.replace(tzinfo=UTC)
            if expires <= now:
                raise BadRequest(f"候选帧已过期：{candidate_id}")
        if not info.storage_key:
            raise BadRequest(f"候选帧素材已不可用：{candidate_id}")
        resolved.append(info)
    return resolved


async def _delete_storage_keys(keys: Sequence[str]) -> None:
    """尽力删除任务自有的帧快照 key（受理失败/幂等竞争/删除任务时清理）。"""
    if not keys:
        return
    storage = get_storage()
    for key in keys:
        try:
            await storage.delete(key)
        except Exception:  # noqa: BLE001 - 清理失败只能留痕，不能盖住原始错误
            logger.warning("清理任务帧快照失败 key=%s", key, exc_info=True)


def _frame_snapshot_keys(task: VideoTask) -> list[str]:
    """从任务的 `frame_refs_json` 取出待清的快照 key（只认 `task-frames/` 前缀）。

    旧任务（空串）返回空列表；历史脏数据解析失败只留痕、不阻断删除任务。
    """
    try:
        entries = parse_frame_refs_json(task.frame_refs_json)
    except ValueError:
        logger.warning("任务帧快照 JSON 无法解析，跳过清理 id=%s", task.id, exc_info=True)
        return []
    keys: list[str] = []
    for entry in entries:
        key = str(entry.get("key") or "").strip()
        if key.startswith("task-frames/"):
            keys.append(key)
    return keys


async def _snapshot_frame_refs(
    task_id: str, infos: Sequence[FrameReferenceInfo]
) -> tuple[str, list[str]]:
    """把选中候选字节复制到任务自有 key（`task-frames/{task_id}/{i}{suffix}`）。

    返回（`frame_refs_json` 文本, 已复制的 key 列表）。任一读取/写入失败都抛
    400 并清掉本次已复制的半截 key —— 不允许「任务建了但快照缺一张」。
    """
    storage = get_storage()
    entries: list[dict[str, str]] = []
    copied: list[str] = []
    try:
        for index, info in enumerate(infos):
            source = info.storage_key
            if not source:
                raise BadRequest(f"候选帧素材已不可用：{info.id}")
            mime, suffix = _frame_mime_and_suffix(source, info.mime_type)
            target_key = f"task-frames/{task_id}/{index}{suffix}"
            try:
                data = await storage.get(source)
            except Exception as exc:  # noqa: BLE001 - 存储失败统一转 400
                logger.warning(
                    "读取候选帧字节失败 id=%s key=%s", info.id, source, exc_info=True
                )
                raise BadRequest(
                    "参考帧素材已不可用，无法保存任务快照，请重新生成候选帧"
                ) from exc
            if not data:
                raise BadRequest("参考帧素材为空，无法保存任务快照，请重新生成候选帧")
            try:
                await storage.put(target_key, data, mime)
            except Exception as exc:  # noqa: BLE001 - 存储失败统一转 400
                logger.warning(
                    "保存任务帧快照失败 id=%s key=%s", info.id, target_key, exc_info=True
                )
                raise BadRequest("参考帧快照保存失败，请稍后重试") from exc
            copied.append(target_key)
            entries.append(
                {
                    "id": info.id,
                    "key": target_key,
                    "kind": "image",
                    "name": f"参考帧 {index + 1}",
                    "mime": mime,
                }
            )
    except Exception:
        await _delete_storage_keys(copied)
        raise
    return dumps_frame_refs(entries), copied


class TaskService:
    def __init__(
        self,
        session: AsyncSession,
        repo: TaskRepository,
        queue: JobQueue,
        router: ModelRouter,
    ) -> None:
        self.session = session
        self.repo = repo
        self.queue = queue
        self.router = router

    # ------------------------------------------------------------------ 查询
    async def tag_asset_ids(self, actor: CurrentUser, tag_id: str) -> set[str]:
        """该标签下、actor 现在可读且在库的素材 id（任务侧只用 id 集合衔接）。"""
        return await get_library_lookup().tagged_asset_ids(self.session, actor, tag_id)

    async def visible_query(
        self, actor: CurrentUser, query: TaskListQuery
    ) -> Select[Any]:
        """可见性入口：标签条件经 `LibraryLookup` 换算成素材 id，再进 base_query。"""
        tag_asset_ids = (
            await self.tag_asset_ids(actor, query.tag_id) if query.tag_id else None
        )
        return await self.repo.base_query(query, actor, tag_asset_ids=tag_asset_ids)

    async def list_tasks(
        self, actor: CurrentUser, query: TaskListQuery, page: PageParams
    ) -> TaskListOut:
        base = await self.visible_query(actor, query)
        stats = await self.repo.count_by_status(base)

        stmt = self.repo.apply_sort(self.repo.apply_status(base, query.status), query.sort)
        rows, total = await self.repo.paginate(stmt, page)

        items = await self.present_many(rows, actor)
        return TaskListOut(
            items=items,
            total=total,
            page=page.page,
            page_size=page.page_size,
            stats=stats,
            can_read_all=actor.has(PERM_READ_ALL),
        )

    async def tag_options(
        self, actor: CurrentUser, scope: TaskScope
    ) -> TaskTagOptionsOut:
        """当前可见视频任务实际用到的标签维度与取值。

        只按 scope 收窄（复用 `base_query` 的降级规则），不受状态/来源/关键词影响；
        只查引用索引，不碰生图表。整条链路两次批量查询，不按任务 N+1。
        """
        base = await self.repo.base_query(TaskListQuery(scope=scope), actor)
        task_ids = base.with_only_columns(VideoTask.id)
        asset_ids = list(
            (
                await self.session.scalars(
                    select(TaskAssetReference.asset_id)
                    .where(TaskAssetReference.task_id.in_(task_ids))
                    .distinct()
                )
            ).all()
        )
        dimensions = await get_library_lookup().used_tag_dimensions(
            self.session,
            actor,
            asset_ids,
            dimension_ids=configured_dimension_ids(),
        )
        return TaskTagOptionsOut(
            dimensions=[
                TaskTagDimensionOut(
                    id=dimension.id,
                    name=dimension.name,
                    values=[
                        TaskTagValueOut(id=value.id, name=value.name)
                        for value in dimension.values
                    ],
                )
                for dimension in dimensions
            ]
        )

    async def stats(self, actor: CurrentUser, scope: TaskScope = TaskScope.MINE) -> TaskStats:
        """按 scope 统计（与列表同一套降级规则），保证角标与列表数字同口径。

        默认仍按 MINE——侧边栏角标是「我的待办」，不该因为账号有 read:all
        就把别人的任务数算进来；管理员在看「全部」时前端应传 scope=all。
        """
        stmt = await self.repo.base_query(TaskListQuery(scope=scope), actor)
        return await self.repo.count_by_status(stmt)

    async def get_task(self, task_id: str, actor: CurrentUser | None = None) -> VideoTask:
        task = await self.repo.get_or_404(task_id, "任务不存在")
        if actor and not self._can_access(task, actor):
            raise Forbidden("无权查看他人的任务")
        return task

    @staticmethod
    def _can_access(task: VideoTask, actor: CurrentUser) -> bool:
        """跨用户可见性只认 `task:read:all`，不认角色名。

        角色名写死会让「运营」「审核」等新角色永远绕不过 403，
        也让权限点目录与实际判定脱节。
        """
        return task.author_id == actor.id or actor.has(PERM_READ_ALL)

    # ------------------------------------------------------------------ 命令
    async def _assert_in_flight_room(
        self, actor: CurrentUser, *, owner_id: str | None = None
    ) -> None:
        """一个人攒几十条任务，占的是**共享上游**的位次，而他并没有因此更快。

        `task.create` 的限流只拦频率（每分钟几条），拦不住「一口气点几十条」。
        一条任务从提交到出片要几分钟，而这几分钟里：
        - 它占着 LibTV 账号的上游排队位次（账号是全团队共享的）；
        - 它每 2-5 秒要投一条 poll job。
        挂 30 条的人把别人的任务排到自己后面，自己也一样在队尾。

        判据是 queued + running 的条数，与前端判断「还要不要轮询」同一个口径。
        上限来自 `TASK_MAX_IN_FLIGHT_PER_USER`，`0` = 不限（老行为）。

        注意：这里压的**不是** worker 槽位 —— 等出片不占槽位，槽位只在上传 /
        提交 / 下载那几秒被占。所以「调大并发」解决不了这件事。
        """
        limit = get_settings().task_max_in_flight_per_user
        if limit <= 0:
            return
        target = owner_id or actor.id
        in_flight = await self.repo.count_in_flight(target)
        if in_flight >= limit:
            raise RateLimited(
                f"该账号已有 {in_flight} 条任务在排队或生成中（上限 {limit} 条）："
                "等其中几条跑完再提交，否则会挤占别人的排队时间"
            )

    async def _enforce_in_flight_after_commit(
        self, owner_id: str, task_id: str
    ) -> None:
        """插入后按确定顺序复核名额，兜住并发窗口。

        「count 后 insert」两个并发请求都能读到 `limit-1`。提交后按
        `(created_at, id)` 重新排名，超出上限的那条自己撤掉；只撤自己，
        不误伤先到的那条。跨进程也成立（不依赖进程内锁）。
        """
        limit = get_settings().task_max_in_flight_per_user
        if limit <= 0:
            return
        ids = list(
            await self.session.scalars(
                select(VideoTask.id)
                .where(
                    VideoTask.author_id == owner_id,
                    VideoTask.status.in_(
                        (TaskStatus.QUEUED.value, TaskStatus.RUNNING.value)
                    ),
                )
                .order_by(VideoTask.created_at, VideoTask.id)
            )
        )
        if len(ids) <= limit or task_id in ids[:limit]:
            return
        await self.session.execute(
            delete(TaskAssetReference).where(TaskAssetReference.task_id == task_id)
        )
        await self.session.execute(delete(VideoTask).where(VideoTask.id == task_id))
        await self.session.commit()
        raise RateLimited(
            f"该账号在途任务已达上限 {limit} 条，本次提交未生效，请稍后重试"
        )

    async def _idempotent_task(
        self, actor_id: str, key: str, fingerprint: str
    ) -> VideoTask | None:
        """同键重放：同内容返回原任务，不同内容 409。"""
        row = await self.session.scalar(
            select(VideoTask).where(
                VideoTask.author_id == actor_id,
                VideoTask.idempotency_key == key,
            )
        )
        if row is None:
            tombstone = await self.session.scalar(
                select(TaskIdempotencyTombstone.id).where(
                    TaskIdempotencyTombstone.owner_id == actor_id,
                    TaskIdempotencyTombstone.key == key,
                )
            )
            if tombstone is not None:
                raise Conflict(
                    "该幂等键对应的任务已被删除：要重新生成请使用新的幂等键"
                )
            return None
        if not fingerprint_matches(row.idempotency_fingerprint, fingerprint):
            raise Conflict(
                "该幂等键已经用于另一份任务请求：同一次提交请复用原键，"
                "新的提交请生成新的幂等键"
            )
        return row

    async def create_task(self, actor: CurrentUser, payload: CreateTaskIn) -> VideoTask:
        """创建任务：校验参数 → 落库（queued）→ 交给生成框架。

        请求线程不做任何模型调用，避免长耗时阻塞；前端拿到 queued 后靠轮询推进。
        模型与参数在这里就校验，非法请求**当场 400**，而不是异步失败后才暴露。

        带 `idempotencyKey` 时，同键同内容直接返回原任务（不重复提交供应商）；
        不同键仍是两次独立提交，可以并发。
        """
        key = payload.idempotency_key
        fingerprint = request_fingerprint(payload) if key else ""
        if key:
            # 放在容量检查之前：已经创建过的任务重放时不该被“在途已满”挡住。
            existing = await self._idempotent_task(actor.id, key, fingerprint)
            if existing is not None:
                return existing
        # 先看队列容量：这一步不依赖 payload，放在最前面 —— 被挡住时不该先花
        # 一轮解析模型/参考素材的代价。
        await self._assert_in_flight_room(actor)
        spec = resolve_model(self.router, payload.model, capability=Capability.VIDEO)
        duration_sec = resolve_duration(spec, payload.duration_sec)
        aspect_ratio = resolve_aspect_ratio(spec, AspectRatio(payload.aspect_ratio).value)
        # 风格预设也走模型 schema：模型没声明这个参数就明确拒绝，别把自造的键
        # 原样发给供应商（上游要么忽略、要么 400，两种都不可控）。
        style_preset = resolve_style_preset(spec, payload.style_preset)
        # 计费模式同样走模型 schema：当前只有 LibTV 有免费/积分两条队列。
        # 未声明这个参数的模型传非空值直接拒 —— 否则用户以为切了积分加速，
        # 实际那条代码路径根本不可达（上游只有一条队列）。
        billing_mode = resolve_billing_mode(spec, payload.billing_mode)
        # 模型声明的**其余**参数：键必须来自模型 schema，未声明的键当场 400。
        # 这一步之前没有 —— 前端只能传那四个写死的顶层键，于是工作台把
        # `stylePreset` 无条件带着（模型没声明 → 400），而模型新声明的参数
        # 压根没有入口。现在按 schema 走，与生图那条链同一份口径。
        extra_params = resolve_extra_params(spec, payload.params)

        # 参考素材在受理期就过一遍资产库：存在 / 可读 / 在库 / 类型受支持。
        # 不做这一步的话，前端传一个别人的私有资产 id 也会被原样落库——
        # 任务详情页能把 id 变成图，等于靠「猜 id」绕过了共享审批。
        # 现在这批 id 会真的交给驱动（`VideoTaskStore.load` 换成 storage key），
        # 所以「模型声明 0 张」必须当场拒：收下再静默丢掉，用户只会拿到一段
        # 与参考素材毫无关系的成片，界面上却没有任何异常。
        frame_ids = _normalize_frame_ids(payload.frame_reference_ids)
        if (payload.reference_library_ids or frame_ids) and spec.max_references <= 0:
            raise BadRequest(
                f"模型 {spec.label} 不支持参考素材，请换用支持参考素材的模型"
            )
        library_limit = spec.max_references
        if frame_ids:
            # 帧参考与库参考共用模型的总参考张数上限；先把总数判掉，给出的文案
            # 才说清「一共几张、其中帧几张」，而不是让 resolve 报「最多 0 张图」。
            if len(frame_ids) > spec.max_references:
                raise BadRequest(
                    f"模型 {spec.label} 最多接受 {spec.max_references} 张参考素材，"
                    f"本次帧参考 {len(frame_ids)} 张"
                )
            library_limit = spec.max_references - len(frame_ids)
            normalized_library = normalize_reference_ids(payload.reference_library_ids)
            if len(normalized_library) > library_limit:
                raise BadRequest(
                    f"模型 {spec.label} 最多接受 {spec.max_references} 张参考素材，"
                    f"本次共 {len(normalized_library) + len(frame_ids)} 张"
                    f"（库参考 {len(normalized_library)} 张 + 帧参考 {len(frame_ids)} 张）"
                )
        references = await resolve_reference_images(
            self.session,
            actor,
            payload.reference_library_ids,
            limit=library_limit,
            # 视频替换模型吃「原片视频 + 参考图 + 音频」混合输入；纯文生视频
            # 模型在上面已经被 0 张上限挡掉了。
            # 能收哪几类**由模型声明**：视频替换模型吃「原片视频 + 参考图 + 音频」
            # 混合输入，Agnes 视频只吃「参考图 + 参考音频」。纯文生视频模型
            # 在上面已经被 0 张上限挡掉了。
            kinds=_reference_kinds(spec),
        )
        frame_infos = await _resolve_frame_references(
            self.session, actor, payload, frame_ids
        )
        if frame_infos and LibraryAssetKind.IMAGE not in _reference_kinds(spec):
            raise BadRequest(
                f"模型 {spec.label} 不支持图片参考素材，无法使用帧参考"
            )
        frame_refs = [
            _frame_asset_ref(info, index) for index, info in enumerate(frame_infos)
        ]
        all_references = [*references, *frame_refs]
        # 参考素材的张数 / 边长 / 体积 / 时长：限制一律由供应商声明。
        # 先解析 provider 再判，是因为时长区间也来自声明（Agnes 音频 2-12 秒，
        # LibTV 原片 1-15 秒）—— 判据取错会把能用的素材挡在门外。
        try:
            provider = self.router.provider_for(spec.id)
        except Exception:  # noqa: BLE001 - 装配异常不该把受理期变成 500
            logger.exception("解析供应商失败 model=%s", spec.id)
            # 带了参考素材却拿不到供应商声明时不能 fail-open：超张数/超时长/
            # 格式不符的素材会被放行到上游，用户要么收到英文 400，要么拿到一段
            # 被静默截断的成片。宁可当场 502 让他稍后重试。
            if references or frame_refs:
                raise UpstreamError(
                    "模型供应商暂时不可用，无法校验参考素材，请稍后重试"
                ) from None
            provider = None
        _check_reference_limits(spec, provider, all_references)
        _check_reference_durations(spec, provider, all_references)

        # 文本快照在受理期冻结，与生图同一口径：提交 / 重试只读这份，
        # 资产改稿不会让同一条任务的两跳用上不同的提示词。
        text_refs = await freeze_text_refs(
            self.session,
            actor,
            payload.text_library_ids,
            prompt=payload.prompt,
        )

        title = ((payload.title or "").strip() or payload.prompt)[:200]
        # 模板身份只做统计：没有 key 时 version/name 一律不落，避免半截数据。
        template_key = (payload.template_key or "").strip() or None
        template_version = payload.template_version if template_key else None
        template_name = (
            (payload.template_name or "").strip() or None if template_key else None
        )
        if template_key:
            # 模板身份只做统计，绝不能由客户端自报：任意 key 都能刷高使用次数、
            # 伪造版本与名称。有目录就问真实版本；不存在/越界就整组丢弃（不落半截）。
            info = (
                await get_template_catalog().resolve(template_key, template_version)
                if has_template_catalog()
                else None
            )
            if info is None:
                template_key = None
                template_version = None
                template_name = None
            else:
                template_version = info.version
                template_name = info.name
        task_id = uuid.uuid4().hex
        frame_refs_json = ""
        copied_frame_keys: list[str] = []
        if frame_infos:
            # 候选批次会过期/回收，任务必须把选中候选字节复制到自己的 key。
            # 任一复制失败直接 400，不创建任务（`_snapshot_frame_refs` 已清理半截 key）。
            frame_refs_json, copied_frame_keys = await _snapshot_frame_refs(
                task_id, frame_infos
            )
        task = VideoTask(
            id=task_id,
            title=title or DEFAULT_TITLE,
            prompt=payload.prompt.strip(),
            template_key=template_key,
            template_version=template_version,
            template_name=template_name,
            status=TaskStatus.QUEUED.value,
            # `model` 存可读名（列表/详情直接展示、关键词搜索也按它），
            # `model_id` 存目录 id（聚合、与 /models 对齐、路由供应商都用它）
            model=spec.label,
            model_id=spec.id,
            duration_sec=duration_sec,
            aspect_ratio=aspect_ratio,
            progress=0,
            style_preset=style_preset,
            # 计费模式按任务冻结：重试必须用当初那一条，换队列等于换计费口径。
            billing_mode=billing_mode,
            # 其余参数也按任务冻结：重试是从这一行重建生成请求的，
            # 不落库就会用默认参数重新提交 —— 用户选的 quality / seed 无声丢失。
            params_json=dumps_params(extra_params),
            # 存去重保序之后的 id：同一张图传两遍不会多占一个保护名额
            reference_library_ids=[ref.id for ref in references],
            frame_refs_json=frame_refs_json,
            text_json=dumps_text_refs(text_refs),
            # 封面由真实结果决定：**不写占位图**。以前这里塞一张 picsum 风景照，
            # 生成完又没人改它（供应商不回首帧），任务中心一直显示那张假图 ——
            # 用户看到的是「生成结果没出来」，其实成片早就有了。
            # 空串让前端走渐变兜底；成片入库后由 `attach_cover` 写回真实首帧。
            cover_url="",
            author_id=actor.id,
            author_name=actor.name,
            idempotency_key=key or None,
            idempotency_fingerprint=fingerprint or None,
        )
        try:
            await self.repo.add(task)
            await self.session.commit()
        except IntegrityError:
            # 并发同键：唯一索引兜底；回读那一条并按指纹决定重放还是 409。
            await self.session.rollback()
            await _delete_storage_keys(copied_frame_keys)
            if key:
                raced = await self._idempotent_task(actor.id, key, fingerprint)
                if raced is not None:
                    return raced
            raise
        except Exception:
            await _delete_storage_keys(copied_frame_keys)
            raise

        try:
            await self._enforce_in_flight_after_commit(actor.id, task.id)
        except RateLimited:
            # 提交后被在途上限淘汰：任务行已删，刚复制的帧快照一并清掉。
            await _delete_storage_keys(copied_frame_keys)
            raise
        if frame_infos:
            # 放在在途淘汰之后：被删掉的任务不能占着批次费用；失败也不阻断派发。
            await self._claim_frame_costs(task.id, frame_infos)
        # 一行完成「入队 + 幂等键 + 超时 + 后续轮询编排」
        await self._dispatch(task)
        logger.info("任务已创建并入队 id=%s author=%s model=%s", task.id, actor.id, spec.id)
        return task

    async def _claim_frame_costs(
        self, task_id: str, frame_infos: Sequence[FrameReferenceInfo]
    ) -> None:
        """把截帧批次的生图费用归给第一条使用它的视频任务；失败只留痕，不阻断任务。"""
        batch_ids = [info.batch_id for info in frame_infos if info.batch_id]
        if not batch_ids or not has_frame_reference_resolver():
            return
        try:
            await get_frame_reference_resolver().claim_batch_costs(
                self.session, batch_ids, task_id
            )
            await self.session.commit()
        except Exception:  # noqa: BLE001 - 费用归属是次要数据，失败不能影响任务创建/派发
            logger.warning("截帧生图费用归属失败 task=%s", task_id, exc_info=True)
            await self.session.rollback()

    async def create_desubtitle(self, task_id: str, actor: CurrentUser) -> VideoTask:
        """给一条已完成的视频派生「去字幕版」。

        **幂等**：同一父任务只允许一条 `subtitle_erased`（数据库上有部分唯一索引），
        已存在就直接返回它 —— 用户连点两次不会下两单，也不会重复扣费。

        源视频直接记父任务的 `output_url`：成片在对象存储里是 key，
        驱动提交前会把它物化成临时文件再传上游（见 `_submit_desubtitle`）。
        """
        # `POST /tasks/{id}/desubtitle` 返回完整 `TaskOut`（含 `prompt`），因此非作者
        # 必须同时具备可读权限（`get_task` 守住 `task:read:all`）与替他人触发生成的
        # 权限（`task:retry:any`）；与 `retry_task` 只返回精简 `TaskRetryOut` 的设计不同，
        # 不能省掉 `get_task`。
        parent = await self.get_task(task_id, actor)
        if parent.author_id != actor.id and not actor.has(PERM_RETRY_ANY):
            raise Forbidden("无权为他人的任务创建去字幕版")
        if parent.derived_from_task_id is not None or parent.variant != "original":
            raise InvalidState("只能为原片创建去字幕版")
        if TaskStatus(parent.status) is not TaskStatus.COMPLETED:
            raise InvalidState("只有已完成的视频可以去字幕")
        if not parent.output_url:
            raise InvalidState("这条任务还没有成片，无法去字幕")
        parent_id = parent.id

        existing = await self.session.scalar(
            select(VideoTask).where(
                VideoTask.derived_from_task_id == parent.id,
                VideoTask.variant == "subtitle_erased",
            )
        )
        if existing is not None:
            if TaskStatus(existing.status) is TaskStatus.FAILED:
                # 直接 200 会把「上次失败了」说成「已提交」：用户再点几次也不会重跑。
                # 失败可能已在上游产生费用，自动重提不礼貌；把派生任务 id 给出，
                # 让调用方走 `POST /tasks/{id}/retry`（确认后重提）。
                raise Conflict(
                    "这条成片的去字幕上一次失败了：重试可能再次产生费用，"
                    "请确认后对该派生任务重试",
                    details={
                        "reason": "desubtitle_previous_failed",
                        "variantId": existing.id,
                        "externalId": existing.external_id or "",
                    },
                )
            return existing

        # 去字幕的作者是成片作者：替人操作时占的也该是那位作者的名额。
        await self._assert_in_flight_room(actor, owner_id=parent.author_id)

        width, height = _desubtitle_size(parent.aspect_ratio)
        suffix = "（去字幕）"
        base_title = (parent.title or DEFAULT_TITLE).strip()[: 200 - len(suffix)]
        task = VideoTask(
            title=f"{base_title}{suffix}",
            prompt=parent.prompt,
            status=TaskStatus.QUEUED.value,
            model="LibTV · 智能去字幕",
            model_id=DESUBTITLE_MODEL_ID,
            duration_sec=parent.duration_sec,
            aspect_ratio=parent.aspect_ratio,
            billing_mode="free",
            # 源视频、宽高时长都按父任务冻结：重试时不能因为父任务被改过就换输入
            params_json=dumps_params(
                {
                    "sourceUrl": parent.output_url,
                    "width": width,
                    "height": height,
                    "duration": float(parent.duration_sec or 4),
                }
            ),
            reference_library_ids=[],
            text_json="[]",
            cover_url="",
            author_id=parent.author_id,
            author_name=parent.author_name,
            derived_from_task_id=parent.id,
            variant="subtitle_erased",
        )
        try:
            await self.repo.add(task)
            await self.session.commit()
        except IntegrityError:
            # 并发点到第二次：唯一索引兜底，回读已存在的那条
            await self.session.rollback()
            raced = await self.session.scalar(
                select(VideoTask).where(
                    VideoTask.derived_from_task_id == parent_id,
                    VideoTask.variant == "subtitle_erased",
                )
            )
            if raced is None:
                raise
            return raced

        await self._enforce_in_flight_after_commit(task.author_id, task.id)
        await self._dispatch(task)
        logger.info("去字幕任务已创建 id=%s parent=%s", task.id, parent.id)
        return task

    async def retry_task(
        self, task_id: str, actor: CurrentUser, *, confirm_charged: bool = False
    ) -> VideoTask:
        # 这里刻意**不走** `get_task(task_id, actor)`：`read:all` 与 `retry:any`
        # 是两个独立开关，谁都不蕴含谁。先过可见性会让「只有 retry:any 的客服」永远
        # 403（权限点勾了没反应），而只有 `read:all` 的运营也不该顺带获得「替人花钱」
        # 的能力（R4-06 / R5-05）。
        task = await self.repo.get_or_404(task_id, "任务不存在")
        if task.author_id != actor.id and not actor.has(PERM_RETRY_ANY):
            raise Forbidden("无权重试他人的任务")
        if TaskStatus(task.status) is not TaskStatus.FAILED:
            raise InvalidState("仅失败的任务可以重试")

        # 已下线的模型不能重试：重试会重新提交上游并可能再次计费。
        # 放在在途检查之前：这是「这条任务为什么不能重试」的确定答案。
        retry_spec = self.router.spec_for(task.model_id or task.model)
        if retry_spec is not None and retry_spec.retired:
            raise BadRequest(f"模型「{retry_spec.label}」已下线，不能重试该任务")

        # 重试也会把一条记录推回 queued，同样是「往队列里加一条」。
        # 放在这里而不是更早：先让「不是失败任务」「没权限」这些明确的错误赢，
        # 否则用户看到的是一句与真实原因无关的「已在途太多」。
        # 替他人重试时名额要按任务作者算：重新排队后占的是作者的在途数，
        # 按操作者算会让客服名额永远有余额、作者被推过上限（审查 P3-3）。
        await self._assert_in_flight_room(actor, owner_id=task.author_id)

        # 「已提交到供应商」有两种证据：拿到任务号，或提交意图已落库但结果没回来
        # （`submit_attempts > 0` 且无 external_id）。后者的钱同样可能已经花了，
        # 不能只认任务号——否则一次超时/连接断开后的失败可以直接重提，而它
        # 恰恰是唯一能证明「可能已扣费」的记录。默认都拒绝，必须显式确认。
        previous_external_id = task.external_id
        previous_attempts = task.submit_attempts or 0
        previous_error = task.error_message or ""
        possibly_charged = bool(previous_external_id) or previous_attempts > 0
        if possibly_charged and not confirm_charged:
            proof = (
                f"任务号 {previous_external_id}"
                if previous_external_id
                else f"已尝试提交 {previous_attempts} 次、结果未知"
            )
            raise InvalidState(
                f"该次生成已提交到供应商（{proof}），可能已产生费用："
                "请先核对结果；确认要重新生成时带 confirmCharged=true 重试",
                details={
                    "reason": "confirm_charged_required",
                    "confirmChargedRequired": True,
                    "externalId": previous_external_id or "",
                    "submitAttempts": previous_attempts,
                },
            )
        history: list[str] = []
        if previous_external_id:
            history = remember_previous_external_id(task, previous_external_id)

        task.status = TaskStatus.QUEUED.value
        task.progress = 0
        task.error_message = None
        task.external_id = None
        # 人工重试 = 用户明确要求「再来一次」：清掉旧的提交意图标记，
        # 否则「attempts>0 且无 external_id」会被误判为「提交结果未知」，
        # 重试刚入队就被防重复计费的防线拦下（R3-01）
        task.submit_attempts = 0
        # 上一轮的供应商形态快照不能带进新一轮：沿用旧值会让恢复器拿旧驱动的
        # 「sync/async」分类去决定能否续轮询，与本次提交实际形态可能不同源。
        task.submit_mode = None
        task.output_url = None
        task.downloadable = False
        # 封面也是上一版产物的，**要清掉**：留着的话重试期间卡片会继续显示旧片的
        # 首帧，用户以为「点了重试没反应」。新片入库后由 `attach_cover` 再写回来。
        task.cover_url = ""
        task.finished_at = None
        # 这一轮从现在起算：`GenerationRecord.timeout_started_at` 取的就是它，
        # 不清的话重试「刚因超时失败」的任务会带着上一次的创建时间进轮询，
        # 第一跳就被判超时，形成「重试 → 立刻超时」的死循环。
        #
        # 取**数据库时钟**：本轮起点与超时判定必须同源，否则多实例的时钟偏差
        # 会随时长累积（见 `db/clock.py`）。
        task.started_at = await read_now(self.session)
        task.updated_at = datetime.now(tz=UTC)

        # 业务表清了号还不够：百炼的台账键就是任务 id，上一轮的 submitted 行
        # 还在的话，下一跳 submit 的只读恢复会把它捡回来 —— 用户点了重提，
        # 一次新的付费 POST 都不发，拿回的还是上一轮那条失败任务。
        # **先作废、再提交复位**：abandon 是独立事务；失败就回滚，任务保持
        # failed 可再次重试，不能出现「已 queued 但没派发、也退不回来」的半死状态。
        try:
            await abandon_submission(task.id)
        except Exception:  # noqa: BLE001 - 台账不可用时拒绝这次重试，而不是留下半死任务
            logger.exception("重试前作废提交台账失败 id=%s", task.id)
            await self.session.rollback()
            raise UpstreamError("提交台账暂时不可用，请稍后重试") from None
        await self.session.commit()

        await audit(
            "task.retry",
            actor_id=actor.id,
            target_type="video_task",
            target_id=task.id,
            detail={
                "previousExternalId": previous_external_id,
                "previousExternalIds": history,
                # 确认重试会清掉 attempts / error 字段；审计保留这一轮的唯一证据。
                "previousSubmitAttempts": previous_attempts,
                "previousError": previous_error,
                "confirmedCharged": confirm_charged,
            },
        )
        await self._dispatch(task)
        return task

    async def cancel_task(self, task_id: str, actor: CurrentUser) -> VideoTask:
        """取消一条视频任务。

        两层语义：
        - 未提交供应商：一条条件 UPDATE 就够。runner 的 `mark_submitting` 谓词是
          「状态不在终态」，写入成功后提交会自然被拦住；
        - 已提交供应商：先调驱动 `cancel()`，**只有供应商确认成功**才落本地取消。
          结果未知时保持 running，等轮询看到上游 CANCELED 再收口。
        """
        task = await self.repo.get_or_404(task_id, "任务不存在")
        if task.author_id != actor.id and not actor.has(PERM_CANCEL_ANY):
            raise Forbidden("无权取消他人的生成任务")

        if task.status == TaskStatus.CANCELLED.value:
            return task
        if task.status not in (TaskStatus.QUEUED.value, TaskStatus.RUNNING.value):
            label = STATUS_LABEL[TaskStatus(task.status)]
            raise Conflict(f"任务已结束（{label}），不能取消")
        if not task.external_id and task.submit_attempts > 0:
            raise Conflict(
                "任务正在提交中（已发出请求、尚未拿到供应商任务号），"
                "此刻取消可能造成供应商侧继续计费却无法停止；请稍后重试"
            )

        if task.external_id:
            model = task.model_id or task.model
            if not self._provider_supports_cancel(model):
                raise NotImplementedFeature(
                    "该供应商不支持自动取消上游任务，请到供应商控制台核对"
                )
            provider = self.router.provider_for(model)
            try:
                await provider.cancel(task.external_id)
            except NotImplementedFeature:
                await self._audit_cancel(actor, task, outcome="unsupported")
                raise
            except Conflict as exc:
                await self._audit_cancel(
                    actor, task, outcome="rejected", error=str(exc)
                )
                fresh = await self._reload_task(task_id)
                if fresh.status == TaskStatus.CANCELLED.value:
                    return fresh
                raise
            except BadRequest as exc:
                await self._audit_cancel(
                    actor, task, outcome="rejected", error=str(exc)
                )
                raise
            except (UpstreamError, httpx.HTTPError, TimeoutError, OSError) as exc:
                # 只有**传输层**失败才是「结果未知」：请求可能已经到了上游，
                # 也可能没到，本地只能保持 running 等下一跳轮询收口。
                await self._audit_cancel(
                    actor, task, outcome="unknown", error=str(exc)
                )
                raise UpstreamError(
                    f"供应商取消结果未知：{exc}，请稍后重试"
                ) from exc
            except Exception as exc:  # noqa: BLE001 - 编程错误必须暴露，不能伪装成上游问题
                # NameError / TypeError / AttributeError 之类是**我们的代码坏了**，
                # 不是「供应商没说清」。以前这里兜底成 502「结果未知」，用户被引导去
                # 查上游，真正的原因（驱动里用了没导入的名字）却只留在 detail 里
                # —— 2026-12-05 就这么把一次 NameError 报成了供应商问题。
                logger.exception(
                    "取消任务时驱动抛了非上游异常 task=%s provider=%s", task.id, model
                )
                await self._audit_cancel(
                    actor, task, outcome="bug", error=repr(exc)
                )
                raise

            if not await self._mark_cancelled(task_id, external_id=task.external_id):
                fresh = await self._reload_task(task_id)
                await self._audit_cancel(
                    actor, fresh, outcome="provider_confirmed_local_missed"
                )
                return fresh
            await self.session.commit()
            await self._audit_cancel(actor, task, outcome="provider")
            return await self._reload_task(task_id)

        if not await self._mark_cancelled(task_id, external_id=None):
            fresh = await self._reload_task(task_id)
            if fresh.status == TaskStatus.CANCELLED.value:
                return fresh
            if not fresh.external_id and fresh.submit_attempts > 0:
                raise Conflict(
                    "任务正在提交中（已发出请求、尚未拿到供应商任务号），请稍后重试"
                )
            raise Conflict("任务状态已变化，请刷新后重试")
        await self.session.commit()
        await self._audit_cancel(actor, task, outcome="local")
        return await self._reload_task(task_id)

    def _provider_supports_cancel(self, model: str) -> bool:
        try:
            provider = self.router.provider_for(model)
        except Exception:  # noqa: BLE001 - 模型下线/路由异常按不支持处理
            return False
        return isinstance(provider, CancelCapable) and bool(provider.supports_cancel)

    async def _mark_cancelled(
        self, task_id: str, *, external_id: str | None
    ) -> bool:
        """条件置取消。`external_id` 为空时同时要求「还没提交、没有提交意图」。"""
        conditions: list[Any] = [
            VideoTask.status.in_(
                (TaskStatus.QUEUED.value, TaskStatus.RUNNING.value)
            )
        ]
        if external_id is None:
            conditions.extend(
                [
                    VideoTask.external_id.is_(None),
                    VideoTask.submit_attempts == 0,
                ]
            )
        else:
            conditions.append(VideoTask.external_id == external_id)
        return await update_with_predicate(
            self.session,
            VideoTask,
            task_id,
            {
                "status": TaskStatus.CANCELLED.value,
                "error_message": None,
                "finished_at": datetime.now(tz=UTC),
            },
            *conditions,
        )

    async def _reload_task(self, task_id: str) -> VideoTask:
        await self.session.rollback()
        return await self.repo.get_or_404(task_id, "任务不存在")

    async def _audit_cancel(
        self,
        actor: CurrentUser,
        task: VideoTask,
        *,
        outcome: str,
        error: str = "",
    ) -> None:
        await audit(
            "task.cancel",
            actor_id=actor.id,
            target_type="video_task",
            target_id=task.id,
            detail={
                "outcome": outcome,
                "status": task.status,
                "externalId": task.external_id or "",
                "submitAttempts": task.submit_attempts,
                **({"error": error[:200]} if error else {}),
            },
        )

    async def toggle_favorite(self, task_id: str, actor: CurrentUser) -> VideoTask:
        """收藏切换，**按账号**存。

        先查有没有：有就删（→ 取消），没有就插（→ 收藏）。并发两次点击可能同时
        走到「插入」分支，靠 `(user_id, task_id)` 唯一约束兜住——撞上就说明另一路
        已经插进去了，结果一样是「已收藏」，所以吞掉 IntegrityError 而不是 500。
        """
        task = await self.get_task(task_id, actor)
        existing = await self.session.scalar(
            select(TaskFavorite.id).where(
                TaskFavorite.user_id == actor.id, TaskFavorite.task_id == task.id
            )
        )
        if existing:
            await self.session.execute(
                delete(TaskFavorite).where(TaskFavorite.id == existing)
            )
            await self.session.commit()
            return task

        self.session.add(TaskFavorite(user_id=actor.id, task_id=task.id))
        try:
            await self.session.commit()
        except IntegrityError:
            await self.session.rollback()
        return task

    async def update_task(
        self, task_id: str, actor: CurrentUser, *, title: str | None, favorited: bool | None
    ) -> VideoTask:
        task = await self.get_task(task_id, actor)
        if title is not None:
            # `task:update` 的文案是「编辑自己的任务」；能看全站不等于能改别人的
            # 展示字段，否则「只读他人」被静默扩成可写。
            if task.author_id != actor.id:
                raise Forbidden("只能修改自己任务的标题")
            # 空标题是合法输入（用户清空），落成占位名，而不是静默忽略
            task.title = title.strip()[:200] or DEFAULT_TITLE
        if favorited is not None:
            # 显式置位（批量收藏走这条）：带 `WHERE` 的 DELETE 与「不存在才插」，
            # 都不依赖当前值，重复调用幂等。
            await self.session.execute(
                delete(TaskFavorite).where(
                    TaskFavorite.user_id == actor.id, TaskFavorite.task_id == task.id
                )
            )
            if favorited:
                self.session.add(TaskFavorite(user_id=actor.id, task_id=task.id))
        await self.session.commit()
        return task

    async def delete_tasks(
        self, ids: list[str], actor: CurrentUser
    ) -> tuple[int, list[str]]:
        """批量删除，返回 (删除条数, 被跳过的 id)。

        跳过有三种原因：id 根本不存在、属于别人且调用者没有 `task:read:all`、
        或者（极端并发）刚被别人删掉。**不再静默**：前端要把 skipped 显示出来，
        否则用户会以为是自己少选了。详情接口对无权限是 403，这里不整批 403 是
        因为批量场景下一条越权不该让其余十条白删——但必须让调用方看得见。
        """
        tasks = await self.repo.get_many(ids)
        owned = [t for t in tasks if self._can_access(t, actor)]
        owned_ids = {task.id for task in owned}
        # 「查不到」与「没权限」都落在这里：对外都是「这条没删成」，
        # 具体原因在服务端日志里区分（不向无权限者泄漏「这个 id 存在」）
        skipped = [task_id for task_id in ids if task_id not in owned_ids]
        # 收藏行没有外键级联，任务删了不跟着清就会留下指向已删任务的孤儿行：
        # 它们不影响读（永远查不到对应任务），但会在「我收藏了哪些」的查询里
        # 一直占位，而且没人会再回来删它们。
        derived = list((await self.session.scalars(
            select(VideoTask).where(VideoTask.derived_from_task_id.in_(owned_ids))
        )).all()) if owned_ids else []
        # 父卡删除时同事务清理派生任务；返回值仍按用户请求的任务计数。
        removing = {task.id: task for task in [*derived, *owned]}
        # 在途任务不能「行一删就完事」：上游可能仍在跑/计费，而任务号是唯一
        # 对账凭证。删除前先留审计、尽力取消、作废台账，再删业务行。
        for task in removing.values():
            if task.status not in (TaskStatus.QUEUED.value, TaskStatus.RUNNING.value):
                continue
            await audit(
                "task.delete",
                actor_id=actor.id,
                target_type="video_task",
                target_id=task.id,
                detail={
                    "status": task.status,
                    "externalId": task.external_id or "",
                    "submitAttempts": task.submit_attempts,
                    "errorMessage": task.error_message or "",
                },
            )
            if task.external_id:
                try:
                    provider = self.router.provider_for(task.model_id or task.model)
                    await provider.cancel(task.external_id)
                except Exception:  # noqa: BLE001 - 取消失败仍要保留审计并继续删
                    logger.exception(
                        "删除前取消上游失败 id=%s external=%s", task.id, task.external_id
                    )
            if task.external_id or task.submit_attempts:
                try:
                    await abandon_submission(task.id)
                except Exception:  # noqa: BLE001 - 台账作废失败不能留下删不掉的卡
                    logger.exception("删除前作废提交台账失败 id=%s", task.id)
        # 删行会释放唯一索引：给用过的幂等键留墓碑，挡住同键重放。
        tombstoned: list[TaskIdempotencyTombstone] = []
        for task in removing.values():
            if not task.idempotency_key:
                continue
            exists = await self.session.scalar(
                select(TaskIdempotencyTombstone.id).where(
                    TaskIdempotencyTombstone.owner_id == task.author_id,
                    TaskIdempotencyTombstone.key == task.idempotency_key,
                )
            )
            if exists is None:
                tombstoned.append(
                    TaskIdempotencyTombstone(
                        owner_id=task.author_id,
                        key=task.idempotency_key,
                        fingerprint=task.idempotency_fingerprint or "",
                        task_id=task.id,
                    )
                )
        if tombstoned:
            self.session.add_all(tombstoned)
        await self.repo.purge_favorites(list(removing))
        # ORM 事件也会清索引；这里显式再删一次，兜住批量 SQL / 事件被绕过的路径。
        await self.session.execute(
            delete(TaskAssetReference).where(
                TaskAssetReference.task_id.in_(list(removing))
            )
        )
        for task in removing.values():
            await self.session.delete(task)
        await self.session.commit()
        snapshot_keys = [
            key for task in removing.values() for key in _frame_snapshot_keys(task)
        ]
        await _delete_storage_keys(snapshot_keys)
        # 在途任务上面已逐条留痕（含供应商任务号）；已终态的行同样要回答
        # 「谁在什么时候删掉了哪条」，否则删除成了唯一没有审计的破坏动作。
        terminal = [
            task
            for task in removing.values()
            if task.status not in (TaskStatus.QUEUED.value, TaskStatus.RUNNING.value)
        ]
        if terminal:
            await audit(
                "task.delete",
                actor_id=actor.id,
                target_type="video_task",
                detail={
                    "ids": [task.id for task in terminal],
                    "skipped": skipped,
                    "externalIds": [
                        task.external_id for task in terminal if task.external_id
                    ],
                },
            )
        if skipped:
            logger.warning(
                "批量删除跳过 %d 条（不存在或无权限）: %s", len(skipped), skipped[:20]
            )
        return len(owned), skipped

    # ------------------------------------------------------------------ 内部
    def _can_cancel(self, task: VideoTask) -> bool:
        if task.status == TaskStatus.QUEUED.value:
            return task.submit_attempts == 0 and not task.external_id
        if task.status == TaskStatus.RUNNING.value and task.external_id:
            return self._provider_supports_cancel(task.model_id or task.model)
        return False

    def to_out(self, task: VideoTask, *, favorited: bool = False) -> TaskOut:
        """ORM → 出参，并补齐 `modelId`。

        历史数据（以及早期前端）里 `model` 存的是可读名，`model_id` 为空；
        这里用目录反查补齐，接口层面永远是「label + id」成对出现，
        调用方不需要知道库里存的是哪一种形态。

        `favorited` 必须由调用方按**当前账号**传进来：收藏是 `task_favorites`
        里的行，不在任务行上（见 `TaskFavorite`）。默认 False 是「没查出来」的
        安全取值——宁可漏一个收藏标记，也不要凭空告诉某人他收藏过。
        """
        out = TaskOut.model_validate(task)
        out.favorited = favorited
        out.can_cancel = self._can_cancel(task)
        if not out.model_id:
            spec = self.router.spec_for(task.model)
            out.model_id = spec.id if spec else None
        return out

    async def asset_tags(
        self, actor: CurrentUser, asset_ids: Sequence[str]
    ) -> dict[str, list[str]]:
        """一批素材 id → 它们身上的标签名（短名）。

        两条过滤，都是「不该显示的就不显示」：
          - **当前账号还能读**：素材被撤销共享、被移出小组后，它的分类不该
            继续出现在别人的任务卡上；
          - **素材还在库里（active）**：进了回收站的素材已经被用户「删掉」，
            再在卡上声明它的分类等于告诉人它还在。

        **一次批量**：把这一页所有素材 id 摊平去重，一次问「哪些还能读」
        「这些素材还在不在」「它们挂了哪些标签」。放进 `to_out` / `present`
        的循环里就是 48 张卡 48 次数据库往返。
        """
        if not has_library_lookup():
            # 没装配资产库模块时不能让整个列表 503：标签只是展示用的上下文，
            # 缺了只是这一行空着。
            logger.warning("资产库查询未注册，任务卡不显示素材标签")
            return {}
        unique = [str(item) for item in dict.fromkeys(asset_ids) if str(item)]
        if not unique:
            return {}
        lookup = get_library_lookup()
        readable = await lookup.readable_ids(self.session, actor, unique)
        refs = await lookup.get_many(self.session, unique)
        usable = [
            asset_id
            for asset_id in unique
            if asset_id in readable
            and asset_id in refs
            and refs[asset_id].state == LibraryAssetState.ACTIVE
        ]
        if not usable:
            return {}
        # 只显示**运维配了的一级维度**下面那些标签；没配就全给（配置是
        # 收窄工具，不是开关）。读的是进程内快照，不为每次列表打库。
        return dict(
            await lookup.tag_names(
                self.session,
                usable,
                dimension_ids=configured_dimension_ids(),
            )
        )

    async def material_tags_many(
        self, actor: CurrentUser, tasks: Sequence[VideoTask]
    ) -> dict[str, list[str]]:
        """任务 → 所用素材的标签名（短名）。

        素材范围 = `reference_library_ids`（参考图 / 原片）。一条任务用了几张
        素材就把这几张的标签并起来（去重、保序）。
        """
        wanted = [
            str(asset_id)
            for task in tasks
            for asset_id in (task.reference_library_ids or [])
            if str(asset_id)
        ]
        if not wanted:
            # 这一页没有任何参考素材：不查库（省掉三次往返），也不碰 session。
            return {}
        tags = await self.asset_tags(actor, wanted)
        result: dict[str, list[str]] = {}
        for task in tasks:
            picked = merge_tags(tags, task.reference_library_ids)
            if picked:
                result[task.id] = picked
        return result

    async def present(self, task: VideoTask, actor: CurrentUser) -> TaskOut:
        """出参：`to_out` + 当前账号的收藏状态 + 封面 key 现签成地址。

        「库里存 key、出参才变地址」是 `infra.artifacts` 定下的口径（换存储驱动
        不裂图）。`feed` 一直在做这件事，详情 / 列表漏了：前端拿
        `library/previews/xx.jpg` 当 URL 用，封面直接 404 —— 表现为任务卡空白、
        预览弹窗的海报是一块黑。
        """
        favorited = bool(await self.repo.favorite_task_ids(actor.id, [task.id]))
        out = self.to_out(task, favorited=favorited)
        out.subtitle_erase = await self._subtitle_variant(task)
        out.cost = await self._cost_out(
            source="video", task_id=task.id, billing_mode=task.billing_mode
        )
        out.material_tags = (await self.material_tags_many(actor, [task])).get(task.id, [])
        if out.cover_url:
            try:
                out.cover_url = (await artifact_urls([out.cover_url]))[0] or out.cover_url
            except Exception:  # noqa: BLE001 - 地址算不出来不该让详情接口 500
                logger.exception("任务封面地址转换失败 id=%s", task.id)
        return out

    async def _subtitle_variant(self, task: VideoTask) -> TaskVariantOut | None:
        """这条任务的去字幕版（没有就 None），成片地址现签。"""
        return (await self.subtitle_variants([task.id])).get(task.id)

    async def _cost_out(
        self, *, source: str, task_id: str, billing_mode: str | None
    ) -> TaskCostOut:
        """单条花费。批量场景用 `load_video_costs` / `load_costs` + `cost_out`，不要逐条走这里。"""
        session = getattr(self, "session", None)
        if source == "video":
            costs = await load_video_costs(task_ids=[task_id], session=session)
        else:
            costs = await load_costs(source=source, task_ids=[task_id])
        return cost_out(costs.get(task_id), billing_mode=billing_mode)

    async def subtitle_variants(self, task_ids: Sequence[str]) -> dict[str, TaskVariantOut]:
        """列表与详情共用一次批量查询、一次地址转换，避免逐卡查派生任务。"""
        if not task_ids:
            return {}
        variants = (await self.session.scalars(
            select(VideoTask).where(
                VideoTask.derived_from_task_id.in_(task_ids),
                VideoTask.variant == "subtitle_erased",
            )
        )).all()
        try:
            urls = await artifact_urls([
                item.output_url if item.status == TaskStatus.COMPLETED.value else None
                for item in variants
            ])
        except Exception:  # noqa: BLE001
            # 与封面同口径：去字幕地址签不出来只让这一格空着，不能让列表/详情 500。
            logger.exception("去字幕成片地址转换失败 count=%d", len(variants))
            urls = [""] * len(variants)
        return {
            item.derived_from_task_id: TaskVariantOut(
                id=item.id, status=TaskStatus(item.status), progress=item.progress,
                output_url=url or None, error_message=item.error_message,
            )
            for item, url in zip(variants, urls, strict=True)
            if item.derived_from_task_id is not None
        }

    async def present_many(
        self, tasks: Sequence[VideoTask], actor: CurrentUser
    ) -> list[TaskOut]:
        """批量版 `present`：封面一次签名、收藏一次查询，避免 24 条各来一遍。"""
        favorites = await self.repo.favorite_task_ids(actor.id, [task.id for task in tasks])
        outs = [self.to_out(task, favorited=task.id in favorites) for task in tasks]
        variants = await self.subtitle_variants([task.id for task in tasks])
        for out in outs:
            out.subtitle_erase = variants.get(out.id)
        # 一页一次批量取花费：逐条查就是 24 次端口往返。
        costs = await load_video_costs(
            task_ids=[task.id for task in tasks],
            session=getattr(self, "session", None),
        )
        for out, task in zip(outs, tasks, strict=True):
            out.cost = cost_out(costs.get(task.id), billing_mode=task.billing_mode)
        # 同理：素材标签也是一页一次，不逐条查。
        tags = await self.material_tags_many(actor, tasks)
        for out in outs:
            out.material_tags = tags.get(out.id, [])
        keys = [out.cover_url for out in outs]
        if not any(keys):
            return outs
        try:
            urls = await artifact_urls(keys)
        except Exception:  # noqa: BLE001 - 同上：签不出来就留 key，前端兜底显示占位
            logger.exception("任务封面地址批量转换失败 count=%d", len(outs))
            return outs
        for out, url in zip(outs, urls, strict=False):
            if url:
                out.cover_url = url
        return outs

    def to_retry_out(self, task: VideoTask) -> TaskRetryOut:
        """重试的出参：**最小投影**。

        `retry_task` 只能按 id 取行（不能先过可见性，见方法注释），
        所以这里绝不能返回整份 `TaskOut`——否则「能重试」顺带成了
        「能读任意失败任务的 prompt 与作者」（R6-05）。
        """
        return TaskRetryOut(
            id=task.id, status=TaskStatus(task.status), updated_at=task.updated_at
        )

    async def _dispatch(self, task: VideoTask) -> None:
        """入队失败必须让任务显式变为 failed。

        「已提交事务 + 入队失败」如果不处理，任务会永久停在 queued，
        用户只能看到一直排队中，也没有重试入口。
        """
        try:
            await get_runner(self.queue).dispatch(KIND_VIDEO, task.id)
        except Exception:  # noqa: BLE001
            logger.exception("任务入队失败 id=%s", task.id)
            task.status = TaskStatus.FAILED.value
            task.error_message = "任务调度失败，请重试"
            task.finished_at = datetime.now(tz=UTC)
            await self.session.commit()
            raise UpstreamError("任务调度失败，请稍后重试") from None

__all__ = ["KIND_VIDEO", "TaskService"]

"""AI 分类：单条素材的「素材分类测试」与生产分类共用的限制/解析。

只做后端能力，**不写素材、不写建议、不改生产配置**：测试接口是只读的，
模型回复解析失败也按「测试结果」返回，由页面同时展示原始响应与原因。
唯一会落库的是付费调用的留痕（`mixcut.classification.test`：模型、token 用量、
耗时、解析是否成功），不记提示词与回复正文 —— 与 `llm_config.provider.test`
同一习惯，因为这次调用是真花钱的。

为什么限制放在这里而不是 `infra.llm`：50MB / 30 秒是**业务上限**，不是协议
能力；生产分类任务（后续 Task）会复用这里的常量与校验。适配层只负责把视频
字节编码成 `data:video/mp4;base64,...`，不认识素材体积和时长。

## 一次编码

任务层把**原始字节**放进 `LlmVideoPart`，不在这里 base64。编码只发生在供应商
适配层的一处；测试接口用**显式模型 id** 走单次调用，不进 `llm/default` 降级链，
所以同一请求里视频只会被编码一次，也不会向多家供应商重复发送同一段付费视频。

## 内存风险

50MB 原片 → 过 `storage.get()` 的 50MB bytes → 适配层 base64 出约 67MB 的
str → `httpx` 序列化 JSON 时再复制一份请求体。峰值是「并发测试数 × ~120MB」，
且没有流式上传路径（首版明确不引入 File ID）。这是已知风险，靠限制并发 /
只在配置页人工触发来控制，不做静默压缩。
"""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field
from pathlib import PurePosixPath
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from core.audit import record as audit
from core.context import CurrentUser
from core.exceptions import UpstreamError
from core.logging import get_logger
from core.ports.library_lookup import (
    LibraryAssetKind,
    LibraryAssetRef,
    LibraryAssetState,
    get_library_lookup,
)
from infra import get_storage
from infra.llm import (
    LlmMessage,
    LlmRequest,
    LlmResponse,
    LlmTextPart,
    LlmVideoPart,
)
from infra.llm import complete as llm_complete
from infra.llm.json_fence import strip_json_fence
from modules.mixcut.classification_config import (
    DEFAULT_SYSTEM_PROMPT,
    DEFAULT_USER_PROMPT_TEMPLATE,
    check_extra_params,
    render_user_prompt_template,
    require_video_model,
    validate_user_prompt_template,
)
from modules.mixcut.errors import (
    MixcutAssetNotFound,
    MixcutClassifyRejected,
)
from modules.mixcut.models import (
    MixcutAsset,
    MixcutAssetProjection,
    MixcutCategory,
    MixcutTag,
)
from modules.mixcut.schema import (
    MixcutClassifyParsedOut,
    MixcutClassifyTestIn,
    MixcutClassifyTestOut,
    MixcutClassifyUsageOut,
)

logger = get_logger(__name__)

#: 全局业务上限：原片体积 / 时长。超限在**发送前**拒绝，不抽帧、不压缩、不换 File ID。
MAX_VIDEO_BYTES = 50 * 1024 * 1024
MAX_VIDEO_DURATION_SEC = 30.0

#: 内置任务说明 + 输出 JSON schema 的版本号。
#
# 为什么单独一个值：`system_prompt` 是**用户可配**的话，改了它不代表"我们要求
# 模型返回的结构"变了；而任务说明、JSON schema、词表注入方式一旦变了，历史建议
# 的解读口径就变了。任务表里记的是这个值，配置页的提示词快照另存。
CLASSIFICATION_PROMPT_VERSION = "2026-12-04.1"

#: 本适配层认的视频格式在 `openai_compatible.SUPPORTED_VIDEO_MEDIA_TYPES`；
#: 这里只负责把素材元数据翻译成 media_type，非白名单值会被适配层明确 400。
_VIDEO_MIME_BY_SUFFIX = {
    ".mp4": "video/mp4",
    ".m4v": "video/mp4",
    ".mov": "video/quicktime",
    ".webm": "video/webm",
    ".mkv": "video/x-matroska",
}
_GENERIC_MIME_TYPES = frozenset({"", "application/octet-stream", "binary/octet-stream"})


class ClassificationParseError(ValueError):
    """模型回复不是约定形状。测试接口捕获它并返回 `ok=false` + 原始响应。"""


@dataclass(frozen=True, slots=True)
class ClassificationTaxonomy:
    """现有词表快照：只用来拼提示词和校验模型输出。"""

    #: 规范顺序的 (id, name)
    categories: tuple[tuple[str, str], ...] = ()
    #: category_id -> ((tag_id, tag_name), ...)
    tags_by_category: dict[str, tuple[tuple[str, str], ...]] = field(default_factory=dict)
    category_names: dict[str, str] = field(default_factory=dict)
    tag_names: dict[str, str] = field(default_factory=dict)
    #: tag_id -> category_id（校验「标签属于所选类别」）
    tag_category: dict[str, str] = field(default_factory=dict)


def _reject(message: str) -> MixcutClassifyRejected:
    return MixcutClassifyRejected(message)


def _require_video_model(model_id: str) -> str:
    """模型必须已在 LLM 配置里标记「视频」能力；返回规范化后的平台模型 id。

    网关 `/models` 不给能力字段，能力只能人工标注；没标视频就发视频，等于把
    失败留给上游（还照样计费）。这里在读取 50MB 原片之前就明确拒绝。
    """
    try:
        return require_video_model(model_id, purpose="素材分类测试")
    except ValueError as exc:
        # 文案来自 `infra.llm`，已按用户视角写清是前缀、网关、密钥还是模型表的问题。
        raise _reject(str(exc)) from exc


def _check_extra_params(extra_params: dict[str, Any]) -> None:
    try:
        check_extra_params(extra_params)
    except ValueError as exc:
        raise _reject(str(exc)) from exc


def _check_user_prompt_template(template: str) -> None:
    """测试页临时模板：留空用内置默认，非空时校验长度与占位符。"""
    if not template.strip():
        return
    try:
        validate_user_prompt_template(template)
    except ValueError as exc:
        raise _reject(str(exc)) from exc


def require_video_asset(ref: LibraryAssetRef) -> None:
    """分类的素材前置条件：原片可用、是视频、有文件。

    生产任务与配置页测试走同一份判断：两处各写一遍，漂移的方向总是「生产少校验
    一条」，于是超限/非视频的请求照样发出去、照样计费。
    """
    if ref.state != LibraryAssetState.ACTIVE:
        raise _reject("素材原片不在可用状态（草稿或回收站），请刷新素材库后重新选择")
    if ref.kind != LibraryAssetKind.VIDEO:
        raise _reject(
            f"首版只支持视频素材，当前素材类型是 {ref.kind.value}，不能用于分类"
        )
    if not ref.storage_key.strip():
        raise _reject("素材原片没有可读取的文件，请刷新素材库后重试")


def material_duration_sec(
    ref: LibraryAssetRef, projection: MixcutAssetProjection | None
) -> float | None:
    """素材时长：优先素材库原片，退化到混剪投影；两处都没有就不猜。"""
    if ref.duration_ms is not None:
        return ref.duration_ms / 1000.0
    if projection is not None and projection.duration_sec is not None:
        return float(projection.duration_sec)
    return None


def check_video_limits(ref: LibraryAssetRef, duration_sec: float | None) -> None:
    """50MB / 30 秒的全局业务上限；超限在发送前拒绝。"""
    max_mb = MAX_VIDEO_BYTES / (1024 * 1024)
    if ref.size_bytes > MAX_VIDEO_BYTES:
        raise _reject(
            f"原视频约 {ref.size_bytes / (1024 * 1024):.1f}MB，超过 {max_mb:.0f}MB 上限；"
            "不会自动压缩，请换一条素材"
        )
    if duration_sec is None:
        raise _reject("无法确认素材时长，不能校验 30 秒上限；请刷新素材库后重试")
    if duration_sec > MAX_VIDEO_DURATION_SEC:
        raise _reject(
            f"原视频时长 {duration_sec:.1f} 秒，超过 {MAX_VIDEO_DURATION_SEC:.0f} 秒上限；"
            "不会自动裁剪，请换一条素材"
        )


def video_media_type(ref: LibraryAssetRef) -> str:
    """素材元数据 → 视频 media_type；非白名单格式交给适配层明确拒绝。"""
    mime = (ref.mime_type or "").strip().lower()
    if mime not in _GENERIC_MIME_TYPES:
        return mime
    suffix = PurePosixPath(ref.storage_key).suffix.lower()
    return _VIDEO_MIME_BY_SUFFIX.get(suffix, "application/octet-stream")


async def load_taxonomy(session: AsyncSession) -> ClassificationTaxonomy:
    categories = (
        await session.scalars(
            select(MixcutCategory).order_by(MixcutCategory.sort_order, MixcutCategory.name)
        )
    ).all()
    tags = (
        await session.scalars(
            select(MixcutTag).order_by(MixcutTag.sort_order, MixcutTag.name)
        )
    ).all()

    category_names = {row.id: row.name for row in categories}
    tag_names = {row.id: row.name for row in tags}
    tag_category = {row.id: row.category_id for row in tags}
    grouped: dict[str, list[tuple[str, str]]] = {}
    for row in tags:
        grouped.setdefault(row.category_id, []).append((row.id, row.name))
    return ClassificationTaxonomy(
        categories=tuple((row.id, row.name) for row in categories),
        tags_by_category={key: tuple(value) for key, value in grouped.items()},
        category_names=category_names,
        tag_names=tag_names,
        tag_category=tag_category,
    )


def _taxonomy_prompt(taxonomy: ClassificationTaxonomy) -> str:
    if not taxonomy.categories:
        return "（当前还没有配置任何素材类别；无法判断时请输出空 categoryId 与空 tagIds）"
    lines: list[str] = []
    for category_id, category_name in taxonomy.categories:
        lines.append(f"- categoryId={category_id} 名称={category_name}")
        tags = taxonomy.tags_by_category.get(category_id, ())
        if not tags:
            lines.append("  标签：（该类别下没有标签）")
            continue
        rendered = "、".join(f"tagId={tag_id} 名称={name}" for tag_id, name in tags)
        lines.append(f"  标签：{rendered}")
    return "\n".join(lines)


def _user_prompt(
    taxonomy: ClassificationTaxonomy,
    *,
    asset_name: str,
    duration_sec: float,
    template: str = DEFAULT_USER_PROMPT_TEMPLATE,
) -> str:
    """按用户指令模板拼用户消息：模板留空用内置默认，占位符由这里注入。"""
    used = template if template.strip() else DEFAULT_USER_PROMPT_TEMPLATE
    return render_user_prompt_template(
        used,
        {
            "taxonomy": _taxonomy_prompt(taxonomy),
            "asset_name": asset_name,
            "duration_sec": f"{duration_sec:.1f}",
        },
    )


def build_classification_messages(
    *,
    taxonomy: ClassificationTaxonomy,
    system_prompt: str,
    asset_name: str,
    duration_sec: float,
    video: bytes,
    media_type: str,
    user_prompt_template: str = "",
) -> tuple[LlmMessage, ...]:
    """system 角色说明 + 用户消息（文本说明 + 原始视频字节）。

    视频放原始字节，**不在这里 base64**：编码只在供应商适配层发生一次。
    """
    system = system_prompt.strip() or DEFAULT_SYSTEM_PROMPT
    return (
        LlmMessage("system", system),
        LlmMessage(
            "user",
            (
                LlmTextPart(
                    _user_prompt(
                        taxonomy,
                        asset_name=asset_name,
                        duration_sec=duration_sec,
                        template=user_prompt_template,
                    )
                ),
                LlmVideoPart(video, media_type),
            ),
        ),
    )


_REASONING_OPEN = re.compile(r"<\s*(think|thinking|thought)\b[^>]*>", re.IGNORECASE)


def _strip_reasoning(text: str) -> str | None:
    """移除 <think>/<thinking>/<thought> 区块；未闭合返回 None。

    未闭合说明回复被截断。此时绝不把 reasoning 里的草稿 JSON 当答案；
    交给调用方按解析失败处理。
    """
    remaining = text
    while True:
        opening = _REASONING_OPEN.search(remaining)
        if opening is None:
            return remaining
        tag = opening.group(1)
        closing = re.search(
            rf"</\s*{re.escape(tag)}\s*>",
            remaining[opening.end() :],
            re.IGNORECASE,
        )
        if closing is None:
            return None
        remaining = (
            remaining[: opening.start()]
            + remaining[opening.end() + closing.end() :]
        )


def _iter_json_objects(text: str):
    """按出现顺序产出完整 JSON 对象；跳过无效候选，只返回 dict。

    用 raw_decode 从每个 `{` 尝试，而不是 first `{` ~ last `}` 切片：后者会把
    reasoning 草稿、尾随解释和最终 JSON 拼在一起（m3 的 Extra data 根因）。
    """
    decoder = json.JSONDecoder()
    cursor = 0
    while True:
        start = text.find("{", cursor)
        if start < 0:
            return
        try:
            value, end = decoder.raw_decode(text, start)
        except ValueError:
            cursor = start + 1
            continue
        if isinstance(value, dict):
            yield value
        cursor = max(end, start + 1)


def _pick(payload: dict[str, Any], camel: str, snake: str) -> Any:
    if camel in payload:
        return payload[camel]
    if snake in payload:
        return payload[snake]
    raise ClassificationParseError(f"模型回复缺少字段 {camel}")


def _parse_payload(
    payload: dict[str, Any], taxonomy: ClassificationTaxonomy
) -> MixcutClassifyParsedOut:
    raw_category = _pick(payload, "categoryId", "category_id")
    if raw_category is None:
        raw_category = ""
    if not isinstance(raw_category, str):
        raise ClassificationParseError("categoryId 必须是字符串或空值")
    category_id = raw_category.strip()
    if category_id and category_id not in taxonomy.category_names:
        raise ClassificationParseError(
            f"categoryId={category_id} 不在现有类别里；模型不能发明新类别"
        )

    raw_tags = _pick(payload, "tagIds", "tag_ids")
    if raw_tags is None:
        raw_tags = []
    if not isinstance(raw_tags, list):
        raise ClassificationParseError("tagIds 必须是字符串数组")
    tag_ids: list[str] = []
    for item in raw_tags:
        if not isinstance(item, str):
            raise ClassificationParseError("tagIds 只能放字符串")
        tag_id = item.strip()
        if not tag_id:
            continue
        if tag_id in tag_ids:
            continue
        if tag_id not in taxonomy.tag_names:
            raise ClassificationParseError(
                f"tagId={tag_id} 不在现有标签里；模型不能发明新标签"
            )
        if taxonomy.tag_category.get(tag_id) != category_id:
            raise ClassificationParseError(
                f"标签 {taxonomy.tag_names.get(tag_id, tag_id)} 不属于所选类别"
                f"（categoryId={category_id or '空'}）"
            )
        tag_ids.append(tag_id)
    if tag_ids and not category_id:
        raise ClassificationParseError("给出了标签但没有给出类别")

    if "confidence" not in payload:
        raise ClassificationParseError("模型回复缺少字段 confidence")
    raw_confidence = payload["confidence"]
    if isinstance(raw_confidence, bool) or not isinstance(
        raw_confidence, (int, float)
    ):
        raise ClassificationParseError("confidence 必须是 0 到 1 之间的数字")
    confidence = float(raw_confidence)
    if not 0 <= confidence <= 1:
        raise ClassificationParseError("confidence 必须在 0 到 1 之间")

    if "reason" not in payload:
        raise ClassificationParseError("模型回复缺少字段 reason")
    raw_reason = payload["reason"]
    if not isinstance(raw_reason, str):
        raise ClassificationParseError("reason 必须是字符串")

    return MixcutClassifyParsedOut(
        category_id=category_id,
        category_name=taxonomy.category_names.get(category_id, ""),
        tag_ids=tag_ids,
        tag_names=[taxonomy.tag_names[tag_id] for tag_id in tag_ids],
        confidence=confidence,
        reason=raw_reason.strip(),
    )


def parse_classification_answer(
    text: str, taxonomy: ClassificationTaxonomy
) -> MixcutClassifyParsedOut:
    """解析模型回复；任何形状不对都抛 `ClassificationParseError`，不静默成功。

    只接受提示词约定的四个字段（也容忍 snake_case 别名）。类别 / 标签必须是
    现有词表里的 id —— 测试页要能直接暴露「模型发明了新词」这件事。

    先剥离 reasoning，再扫描答案段中的完整 JSON 对象，取第一个通过 schema
    校验的对象；这样 m3 的 answer 段可用，又不会把 reasoning 草稿当答案。
    """
    candidate = strip_json_fence(text)
    if not candidate.strip():
        raise ClassificationParseError("模型回复为空，没有可解析的 JSON")
    stripped = _strip_reasoning(candidate)
    if stripped is None:
        raise ClassificationParseError("模型回复里的思考过程未闭合，不能解析")
    if not stripped.strip():
        raise ClassificationParseError("模型回复为空，没有可解析的 JSON")

    errors: list[ClassificationParseError] = []
    for payload in _iter_json_objects(stripped):
        try:
            return _parse_payload(payload, taxonomy)
        except ClassificationParseError as exc:
            errors.append(exc)
    if errors:
        raise errors[0]
    raise ClassificationParseError("模型回复里没有 JSON 对象；请检查提示词或换一个模型")


def _usage_of(answer: LlmResponse) -> MixcutClassifyUsageOut:
    usage = answer.usage
    return MixcutClassifyUsageOut(
        prompt_tokens=int(getattr(usage, "prompt_tokens", 0) or 0),
        completion_tokens=int(getattr(usage, "completion_tokens", 0) or 0),
        total_tokens=int(getattr(usage, "total_tokens", 0) or 0),
    )


def _add_usage(
    total: MixcutClassifyUsageOut, extra: MixcutClassifyUsageOut
) -> MixcutClassifyUsageOut:
    return MixcutClassifyUsageOut(
        prompt_tokens=total.prompt_tokens + extra.prompt_tokens,
        completion_tokens=total.completion_tokens + extra.completion_tokens,
        total_tokens=total.total_tokens + extra.total_tokens,
    )


async def _audit_paid_call(
    *,
    actor: CurrentUser,
    reference_id: str,
    model: str,
    usage: MixcutClassifyUsageOut,
    elapsed_ms: int,
    ok: bool,
) -> None:
    """一次付费调用的留痕：模型、token 用量、耗时、解析是否成功。

    与 `llm_config.provider.test` 同一习惯：**不记**提示词、模型回复正文与密钥。
    留痕失败不影响测试结果（`core.audit.record` 自己吞异常）。
    """
    await audit(
        "mixcut.classification.test",
        actor_id=actor.id,
        target_type="mixcut_asset",
        target_id=reference_id,
        detail={
            "model": model,
            "prompt_tokens": usage.prompt_tokens,
            "completion_tokens": usage.completion_tokens,
            "elapsed_ms": elapsed_ms,
            "ok": ok,
        },
    )


async def run_classification_test(
    session: AsyncSession,
    actor: CurrentUser,
    payload: MixcutClassifyTestIn,
) -> MixcutClassifyTestOut:
    """执行一次单条素材分类测试：只读、不落建议、不改生产配置。"""
    # 整次测试的总预算从**进入接口**就开始算：读盘、查词表、拼提示词都花在里面。
    # `elapsedMs` 仍然只表示模型调用耗时，两个时钟分开。
    budget_deadline = time.monotonic() + payload.budget_sec

    row = await session.get(MixcutAsset, payload.asset_id)
    if row is None:
        raise MixcutAssetNotFound()

    lookup = get_library_lookup()
    refs = await lookup.get_many(session, [row.library_asset_id])
    ref = refs.get(row.library_asset_id)
    if ref is None:
        raise MixcutAssetNotFound("素材库原片不存在，可能已被删除")

    # 不按资产库可读性拦截（2026-12-17 决策）：只要求原片有效（active + 视频），
    # 由下面的 `require_video_asset(ref)` 校验。
    # 模型能力在读取 50MB 原片之前校验：能力不对时连字节都不读。
    model_id = _require_video_model(payload.model_id)
    fallback_model = ""
    if payload.fallback_model.strip():
        try:
            fallback_model = require_video_model(
                payload.fallback_model, purpose="素材分类备用模型"
            )
        except ValueError as exc:
            raise _reject(str(exc)) from exc
        if fallback_model == model_id:
            raise _reject("备用模型不能与主模型相同")
    _check_extra_params(payload.extra_params)
    _check_user_prompt_template(payload.user_prompt_template)
    require_video_asset(ref)

    projection = await session.get(MixcutAssetProjection, row.library_asset_id)
    duration_sec = material_duration_sec(ref, projection)
    check_video_limits(ref, duration_sec)
    if duration_sec is None:  # pragma: no cover - check_video_limits 已拒绝未知时长
        raise _reject("无法确认素材时长，不能校验 30 秒上限；请刷新素材库后重试")

    taxonomy = await load_taxonomy(session)

    storage = get_storage()
    video = await storage.get(ref.storage_key.strip())
    if not video:
        raise _reject("素材原片文件为空，无法发送给模型")
    if len(video) > MAX_VIDEO_BYTES:
        # 元数据可能滞后：读回来的真实字节也要再守一次。
        raise _reject(
            f"原视频 {len(video) / (1024 * 1024):.1f}MB，超过 "
            f"{MAX_VIDEO_BYTES / (1024 * 1024):.0f}MB 上限；不会自动压缩，请换一条素材"
        )

    messages = build_classification_messages(
        taxonomy=taxonomy,
        system_prompt=payload.system_prompt,
        asset_name=ref.name or row.library_asset_id,
        duration_sec=duration_sec,
        video=video,
        media_type=video_media_type(ref),
        user_prompt_template=payload.user_prompt_template,
    )
    params: dict[str, Any] = {
        "temperature": payload.temperature,
        "max_tokens": payload.max_tokens,
        **payload.extra_params,
    }
    candidates = [model_id]
    if fallback_model and fallback_model != model_id:
        candidates.append(fallback_model)
    started = time.monotonic()
    total_usage = MixcutClassifyUsageOut()
    for index, target_model in enumerate(candidates):
        is_last = index == len(candidates) - 1
        request = LlmRequest(model=target_model, messages=messages, params=params)
        try:
            # 显式模型 id：默认不走 `llm/default` 降级链，视频只编码一次、只发一家；
            # 只有显式配置了备用模型时，主模型这一轮失败后才用备用模型再试一次。
            answer = await llm_complete(
                request,
                timeout_sec=payload.timeout_sec,
                deadline=budget_deadline,
            )
        except httpx.HTTPError as exc:
            if not is_last:
                logger.warning(
                    "分类测试主模型调用失败，改用备用模型 %s：%s",
                    candidates[index + 1],
                    type(exc).__name__,
                )
                continue
            # 网络层异常（连不上 / 超时）客户端不包装；给一句不泄露细节的明确错误。
            raise UpstreamError("分类测试失败：无法连接到模型网关") from exc
        except Exception as exc:  # noqa: BLE001 - 主模型失败后交给备用模型，最后原样抛出
            if not is_last:
                logger.warning(
                    "分类测试主模型调用失败，改用备用模型 %s：%s: %s",
                    candidates[index + 1],
                    type(exc).__name__,
                    str(exc)[:200],
                )
                continue
            raise
        total_usage = _add_usage(total_usage, _usage_of(answer))
        elapsed_ms = max(0, int((time.monotonic() - started) * 1000))
        actual_model = answer.platform_model or target_model
        try:
            parsed = parse_classification_answer(answer.text, taxonomy)
        except ClassificationParseError as exc:
            if not is_last:
                logger.warning(
                    "分类测试主模型解析失败，改用备用模型 %s：%s",
                    candidates[index + 1],
                    str(exc)[:200],
                )
                continue
            await _audit_paid_call(
                actor=actor,
                reference_id=payload.asset_id,
                model=actual_model,
                usage=total_usage,
                elapsed_ms=elapsed_ms,
                ok=False,
            )
            # HTTP 200 + ok=false：调用成功且已计费，解析失败是测试结果而不是传输错误。
            return MixcutClassifyTestOut(
                ok=False,
                model=actual_model,
                result=None,
                raw_response=answer.text,
                finish_reason=answer.finish_reason or "",
                usage=total_usage,
                elapsed_ms=elapsed_ms,
                error=str(exc),
            )
        await _audit_paid_call(
            actor=actor,
            reference_id=payload.asset_id,
            model=actual_model,
            usage=total_usage,
            elapsed_ms=elapsed_ms,
            ok=True,
        )
        return MixcutClassifyTestOut(
            ok=True,
            model=actual_model,
            result=parsed,
            raw_response=answer.text,
            finish_reason=answer.finish_reason or "",
            usage=total_usage,
            elapsed_ms=elapsed_ms,
        )
    raise UpstreamError("分类测试失败：没有可用模型")  # pragma: no cover - 循环至少一项


__all__ = [
    "CLASSIFICATION_PROMPT_VERSION",
    "ClassificationParseError",
    "ClassificationTaxonomy",
    "DEFAULT_SYSTEM_PROMPT",
    "MAX_VIDEO_BYTES",
    "MAX_VIDEO_DURATION_SEC",
    "build_classification_messages",
    "check_video_limits",
    "load_taxonomy",
    "material_duration_sec",
    "parse_classification_answer",
    "require_video_asset",
    "run_classification_test",
    "video_media_type",
]

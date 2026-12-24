"""通用 OpenAI 兼容供应商的配置与模型表。

不绑死某一家：任意一个 OpenAI 兼容端点的 `base_url` + `api_key` 都能接。
V1 只做这一家；将来真要并存第二家，另建一个 `providers/<name>.py`，
换前缀即可，不改本文件。

配置必须是 `DriverSettings` 子类：运维页的字段自动发现
（`runtime_config._discover_vendor_fields` → `import_all_driver_settings`
的 `infra/**` rglob）与 `.env.example` 双向对齐守卫都只认这个基类。
写成模块级常量，运维页不会出现、守卫巡检不到、改 `.env` 也不热生效。
"""

from __future__ import annotations

import base64
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, ClassVar

from core.exceptions import BadRequest
from infra.driver_config import DriverSettings, driver_config
from infra.env_settings import vendor_settings
from infra.llm.base import (
    LlmContentPart,
    LlmImagePart,
    LlmMessage,
    LlmTextPart,
    LlmToolCall,
    LlmVideoPart,
)
from infra.llm.providers.source import (
    MAX_CHAIN,
    ModelSpec,
    load_provider_profile,
    normalize_model_chain,
    parse_model_chain,
    parse_model_entries,
    provider_settings,
)
from infra.runtime_settings.resolve import get_resolver


class LLMSettings(DriverSettings):
    """任意一个 OpenAI 兼容端点的接入参数。"""

    model_config = driver_config("LLM")

    base_url: str = ""  # 空 → 400，不猜默认网关
    api_key: str = ""
    timeout_sec: float = 120.0
    # 当前供应商的「平台 id → 上游模型名」映射（JSON 数组）。
    models: str = ""
    # 全局模型优先/降级链（JSON 数组，第一项为默认模型）。只有 `llm/default`
    # 走这条链；链项形如 `primary/qwen-plus` 或 `minimax/flash`。
    model_chain: str = ""
    # 页面保存网关时允许的私网/本机主机（逗号分隔）。空 = 只允许公网。
    allowed_hosts: str = ""

    # V1 没有业务场景：生产不配 LLM 也应当能起。等真接业务再加入必填。
    # ClassVar 必须保留：写成普通字段会被 pydantic 当成 env 项，
    # config guard 会要求 .env.example 多列一个没用的键。
    prod_required_fields: ClassVar[tuple[str, ...]] = ()

    # ---- 配置翻译：client 只调这些方法，不直接碰字段。
    # 也是 config guard 要求的「字段有真实使用点」（它只在类定义文件里找 `.field`）。

    def chat_completions_url(self) -> str:
        """在 base_url 后拼上固定的 chat 路径。空串由 client 判 400。"""
        return self.base_url.strip().rstrip("/") + "/chat/completions"

    def bearer_token(self) -> str:
        return self.api_key.strip()

    def request_timeout(self) -> float:
        return self.timeout_sec

    def model_table(self) -> dict[str, str]:
        """解析当前供应商的 models 字段。坏 JSON 直接抛 ``ValueError``。"""
        raw = self.models.strip()
        if not raw:
            return {}
        return dict(parse_model_entries(raw))

    def model_chain_ids(self) -> tuple[str, ...]:
        """解析 ``LLM_MODEL_CHAIN``；坏值抛 ``ValueError``（由调用方转 400）。"""
        return parse_model_chain(self.model_chain)

    def allowed_host_set(self) -> frozenset[str]:
        """``LLM_ALLOWED_HOSTS``：页面允许保存的私网/本机主机（可含端口）。"""
        raw = self.allowed_hosts.replace(";", ",")
        return frozenset(part.strip().lower() for part in raw.split(",") if part.strip())


get_llm_settings = vendor_settings(LLMSettings, env_prefix="LLM")

#: 平台 id → 上游 model 名。保留给将来的代码内映射；页面配置优先。
MODELS: dict[str, str] = {}

#: 本适配层认的视频格式。只认一种：`video_url` + base64 data URL。
#: 其它格式（webm / mov / 网关私有字段）一律明确报错，不静默抽帧或转码降级。
SUPPORTED_VIDEO_MEDIA_TYPES = frozenset({"video/mp4"})

#: 本适配层认的图片格式：`image_url` + base64 data URL。
SUPPORTED_IMAGE_MEDIA_TYPES = frozenset({"image/jpeg", "image/png", "image/webp"})

@dataclass(frozen=True, slots=True)
class ProviderRuntime:
    """一次调用需要的供应商运行时配置。"""

    name: str
    settings: LLMSettings
    model_map: dict[str, str]
    api_key_env: str
    label: str
    #: 平台模型 id → 规格（能力、思考开关等），调用时按模型决定是否禁用思考。
    model_specs: dict[str, ModelSpec]


def load_provider(name: str) -> ProviderRuntime:
    """读某个供应商的配置；缺网关等配置错误一律是 4xx。

    配置来自运行时快照（数据库，env 优先），不再读 `.env`：页面写进数据库的
    值必须在这里立刻可见，否则就是又一次「页面能读、运行时读空」。

    模型表解析（id 规范化 + 查重）在 `source.load_provider_profile` 里：业务
    预检（如素材分类测试）调的是同一处，不能各写一套口径。
    """
    values = get_resolver().values()
    try:
        profile = load_provider_profile(name, values)
    except ValueError as exc:
        raise BadRequest(str(exc)) from exc
    config = profile.config
    return ProviderRuntime(
        name=config.name,
        settings=provider_settings(name, values),
        model_map={spec.id: spec.upstream for spec in profile.specs},
        api_key_env=config.api_key_env,
        label=f"LLM {config.name}",
        model_specs={spec.id: spec for spec in profile.specs},
    )


def resolve_model(
    platform_id: str,
    settings: LLMSettings | None = None,
    model_map: dict[str, str] | None = None,
) -> str:
    """把平台 id 翻成上游 model 名；未知 id 抛 `ValueError`（由客户端转 400）。

    优先级：显式 `model_map`（连通测试指定）> `settings.models`（当前供应商
    页面存的映射）> 模块常量 `MODELS`。

    - 映射表里有 → 用映射值；
    - 其它 id 必须在该供应商的映射表里，不猜。
    """
    from_settings = settings.model_table() if settings else {}
    table = {**MODELS, **from_settings, **(model_map or {})}
    if platform_id in table:
        return table[platform_id]
    if platform_id == "llm/default":
        raise ValueError("llm/default 只能由 complete() 走模型链解析")
    raise ValueError(f"未知的 LLM 模型 id：{platform_id}（未在供应商模型映射里登记）")


def wire_message(message: LlmMessage) -> dict[str, Any]:
    """LlmMessage → OpenAI message。有值才发，不塞空串给上游。

    - 普通消息与无工具调用时输出与旧版完全一致；
    - role=assistant 且带 tool_calls 时按 OpenAI 兼容格式输出
      `tool_calls: [{id, type: "function", function: {name, arguments}}]`；
    - role=tool 时原样带 tool_call_id（与 assistant tool_calls[].id 配对）。
    """
    wire: dict[str, Any] = {"role": message.role, "content": wire_content(message.content)}
    if message.name:
        wire["name"] = message.name
    if message.tool_call_id:
        wire["tool_call_id"] = message.tool_call_id
    if message.tool_calls:
        if message.role != "assistant":
            raise BadRequest("只有 assistant 消息可以携带 tool_calls")
        calls: list[dict[str, Any]] = []
        for call in message.tool_calls:
            if not isinstance(call, LlmToolCall):
                raise BadRequest("assistant 消息的 tool_calls 必须都是 LlmToolCall")
            calls.append(
                {
                    "id": call.id,
                    "type": "function",
                    "function": {"name": call.name, "arguments": call.arguments},
                }
            )
        wire["tool_calls"] = calls
    return wire


def wire_content(content: str | Sequence[LlmContentPart]) -> Any:
    """统一内容段 → 本供应商的 wire 形状。

    - 纯文本原样发字符串（现有调用方的请求体一个字节都不变）；
    - 内容段数组翻译成 OpenAI 多模态片段数组：文本段 → `{"type": "text"}`，
      视频段 → `{"type": "video_url", "video_url": {"url": "data:video/mp4;base64,..."}}`；
    - 不认识的段类型 / 不支持的视频格式：`BadRequest`，不猜方言、不静默降级。
    """
    if isinstance(content, str):
        return content
    if not isinstance(content, (tuple, list)) or not content:
        raise BadRequest(
            "LLM 消息内容必须是文本，或至少一段的文本/视频内容段数组"
        )
    parts: list[dict[str, Any]] = []
    for part in content:
        if isinstance(part, LlmTextPart):
            parts.append({"type": "text", "text": part.text})
        elif isinstance(part, LlmImagePart):
            parts.append({"type": "image_url", "image_url": {"url": image_data_url(part)}})
        elif isinstance(part, LlmVideoPart):
            parts.append({"type": "video_url", "video_url": {"url": video_data_url(part)}})
        else:
            raise BadRequest(
                f"不支持的 LLM 内容段类型：{type(part).__name__}"
                "（当前只支持文本段、图片段与视频段）"
            )
    return parts


def image_data_url(part: LlmImagePart) -> str:
    """图片段 → `data:<media-type>;base64,<payload>`，格式白名单与类型守卫同视频段。"""
    if not isinstance(part.media_type, str):
        raise BadRequest(
            "图片媒体类型必须是字符串："
            + f"收到 {type(part.media_type).__name__}（形如 image/jpeg）"
        )
    media_type = part.media_type.strip().lower()
    if media_type not in SUPPORTED_IMAGE_MEDIA_TYPES:
        raise BadRequest(
            f"不支持的图片格式：{part.media_type or '（空）'}；当前适配层只支持 "
            + "、".join(sorted(SUPPORTED_IMAGE_MEDIA_TYPES))
        )
    if isinstance(part.data, str):
        raise BadRequest("图片内容必须是原始字节，不能是已 base64 的字符串")
    if not isinstance(part.data, (bytes, bytearray, memoryview)):
        raise BadRequest(
            "图片内容必须是 bytes/bytearray/memoryview："
            + f"收到 {type(part.data).__name__}"
        )
    if not part.data:
        raise BadRequest("图片内容为空：请检查关键帧提取结果")
    return f"data:{media_type};base64," + base64.b64encode(part.data).decode("ascii")


def video_data_url(part: LlmVideoPart) -> str:
    """视频段 → `data:<media-type>;base64,<payload>`。

    格式不在白名单里就明确拒绝：网关认不认是它的事，我们自己不能装作能发。

    类型守卫与格式白名单同等重要：dataclass 不做运行期校验，`str`（已 base64 的串）
    或 `media_type=None` 一旦漏进来，`b64encode` / `.strip()` 会抛 TypeError /
    AttributeError，出站变 500 —— 那是把「调用方传错形状」伪装成服务端故障，
    还让降级链白白重打一次。所以在**发请求之前**统一 400，文案说清正确形状。
    """
    if not isinstance(part.media_type, str):
        raise BadRequest(
            "视频媒体类型必须是字符串："
            + f"收到 {type(part.media_type).__name__}（形如 video/mp4）"
        )
    media_type = part.media_type.strip().lower()
    if media_type not in SUPPORTED_VIDEO_MEDIA_TYPES:
        raise BadRequest(
            f"不支持的视频格式：{part.media_type or '（空）'}；当前适配层只支持 "
            + "、".join(sorted(SUPPORTED_VIDEO_MEDIA_TYPES))
            + "（以 base64 data URL 内联，不做转码/抽帧）"
        )
    if isinstance(part.data, str):
        raise BadRequest(
            "视频内容必须是原始字节，不能是已 base64 的字符串"
            "（编码由适配层统一做，传原始字节即可）"
        )
    if not isinstance(part.data, (bytes, bytearray, memoryview)):
        raise BadRequest(
            "视频内容必须是 bytes/bytearray/memoryview："
            + f"收到 {type(part.data).__name__}"
        )
    if not part.data:
        raise BadRequest("视频内容为空：请检查选取的素材文件")
    return f"data:{media_type};base64," + base64.b64encode(part.data).decode("ascii")


__all__ = [
    "LLMSettings",
    "MAX_CHAIN",
    "MODELS",
    "ProviderRuntime",
    "SUPPORTED_IMAGE_MEDIA_TYPES",
    "SUPPORTED_VIDEO_MEDIA_TYPES",
    "get_llm_settings",
    "image_data_url",
    "load_provider",
    "normalize_model_chain",
    "parse_model_chain",
    "resolve_model",
    "video_data_url",
    "wire_content",
    "wire_message",
]

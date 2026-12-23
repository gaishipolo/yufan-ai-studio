"""LLM 调用的能力层协议（L1）。

与 `infra/ai/base.py` 的生成协议并列、互不混用：
- `infra/ai` 是 submit/poll/cancel 的**生成范式**（产物是文件/URL）；
- 这里是单次同步调用（产物是文本）。

协议从第一天就用**消息数组**：agent 每轮往数组尾部追加即可，
不必改客户端。assistant 的 tool_calls 与 tool 结果消息都走同一套 LlmMessage，
请求拼装与多轮循环分别见 providers/openai_compatible.py 与 tool_loop.py。
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True, slots=True)
class LlmTextPart:
    """多模态消息里的一段文本。"""

    text: str


@dataclass(frozen=True, slots=True)
class LlmImagePart:
    """多模态消息里的一张图片（关键帧）。

    与视频段同口径：只传原始字节，不传 base64；编码与格式白名单在供应商适配层。
    """

    data: bytes
    media_type: str = "image/jpeg"


@dataclass(frozen=True, slots=True)
class LlmVideoPart:
    """多模态消息里的一段视频内容。

    这里放**原始字节**，不放 base64 串：编码成 `data:<media-type>;base64,...`
    由供应商适配层做（见 `providers/openai_compatible.py`），全仓只有一个编码点，
    调用方不会因为「传了已经 base64 的串」被二次编码。

    dataclass 不做运行期类型校验，所以形状由适配层守：`data` 不是
    bytes/bytearray/memoryview、`media_type` 不是 str，都在发请求之前 400，
    不让 TypeError/AttributeError 变成 500。
    """

    data: bytes
    #: 只声明内容类型；适配层据此决定是否支持（当前只认 video/mp4）。
    media_type: str = "video/mp4"


#: 统一内容段：供应商适配层负责映射到各自的 wire format。
LlmContentPart = LlmTextPart | LlmImagePart | LlmVideoPart


@dataclass(frozen=True, slots=True)
class LlmMessage:
    """一条消息。字段名与 OpenAI 兼容协议对齐，不另造一套。

    `content` 是文本（纯文本调用方唯一会用到、也不会被改写的形状），或是
    按顺序排列的内容段数组（文本段 + 视频段）。两种形状都走到适配层再翻译，
    调用方不拼供应商方言。
    """

    role: str  # system | user | assistant | tool
    content: str | Sequence[LlmContentPart]
    name: str = ""  # 作者名（tool 角色时是工具名）
    # role=tool 时必填：agent 把工具结果喂回去，上游靠它和 assistant 的
    # tool_calls[].id 配对。
    tool_call_id: str = ""
    # 仅 role=assistant 使用：模型本轮发起的工具调用，喂回历史时原样带回上游。
    tool_calls: tuple[LlmToolCall, ...] = ()


@dataclass(frozen=True, slots=True)
class LlmRequest:
    """单次调用请求。

    `model` 是平台内 id（如 `llm/qwen-plus`），不是上游 model 名 ——
    翻译在供应商层做，调用方永远只认平台 id，换供应商不改业务代码。
    """

    model: str
    messages: tuple[LlmMessage, ...]
    # 必须 default_factory：实测 `params: Mapping = ...` 时
    # `LlmRequest(...).params is Ellipsis`，不传就把省略号透给上游。
    params: Mapping[str, Any] = field(default_factory=dict)
    request_id: str = ""


@dataclass(frozen=True, slots=True)
class LlmUsage:
    """token 用量。随响应返回，将来由 agent 模块落业务表记账。"""

    prompt_tokens: int
    completion_tokens: int
    total_tokens: int


@dataclass(frozen=True, slots=True)
class LlmToolCall:
    """一次工具调用：响应里解析出来，或用 assistant 消息原样回传给上游。"""

    id: str
    name: str
    # JSON 字符串（OpenAI 原样），不是 dict —— agent 将来只 json.loads 一次。
    arguments: str


@dataclass(frozen=True, slots=True)
class LlmResponse:
    """单次调用的返回。产物只有文本，不落库、不进队列。"""

    text: str
    model: str
    finish_reason: str  # stop | length | tool_calls | ...
    usage: LlmUsage
    tool_calls: tuple[LlmToolCall, ...] = ()
    raw_id: str = ""
    #: 实际使用的平台模型 id（降级链里可能是 `llm/default` 之后的某一项）。
    platform_model: str = ""


__all__ = [
    "LlmContentPart",
    "LlmImagePart",
    "LlmMessage",
    "LlmRequest",
    "LlmResponse",
    "LlmTextPart",
    "LlmToolCall",
    "LlmUsage",
    "LlmVideoPart",
]

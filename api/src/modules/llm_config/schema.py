"""LLM 配置页出入参。snake_case 书写，序列化自动 camelCase。"""

from __future__ import annotations

from pydantic import Field

from core.schema import CamelModel
from infra.llm.providers.source import CAPABILITY_TEXT

__all__ = [
    "FetchModelsOut",
    "RenameProviderIn",
    "LlmModelOut",
    "LlmProviderOut",
    "LlmProvidersOut",
    "ModelChainIn",
    "SaveProviderIn",
    "UpstreamModelOut",
]


class LlmModelOut(CamelModel):
    """一个模型：平台 id、上游名、能力标记。

    能力默认 `text`：网关 `/models` 不带能力字段，只能人工标注；旧页面不带
    这个字段提交/读取时，行为与以前一致（纯文本模型）。
    """

    id: str
    upstream: str
    #: text / image / video 的组合；不传按 `["text"]`。
    capabilities: list[str] = Field(
        default_factory=lambda: [CAPABILITY_TEXT],
        description="模型能力：text / image / video；省略为 text",
    )
    #: 每百万输入/输出 token 的单价（费用单位与配置一致）；不填表示未配置、不算费用。
    input_price_per_mtok: float | None = Field(
        default=None, ge=0, description="每百万输入 token 单价；不填表示未配置"
    )
    output_price_per_mtok: float | None = Field(
        default=None, ge=0, description="每百万输出 token 单价；不填表示未配置"
    )
    #: 是否启用模型思考；关闭时请求带 enable_thinking=false（通义千问 / DashScope 等兼容服务）。
    thinking: bool = Field(
        default=True, description="是否启用模型思考；关闭时请求带 enable_thinking=false"
    )


class LlmProviderOut(CamelModel):
    name: str
    base_url: str
    api_key_configured: bool = False
    api_key_masked: str = ""
    api_key_fingerprint: str = ""
    models: list[LlmModelOut] = Field(default_factory=list)
    #: 生效值来自哪里：environment = 进程环境变量；database = 配置库；default = 默认值
    source: str = Field(
        default="default",
        description="environment = 进程环境变量；database = 配置库；default = 默认值",
    )
    #: 该供应商自己的配置错误（模型列表解析失败）；其它供应商照常返回。
    config_error: str = ""


class LlmProvidersOut(CamelModel):
    providers: list[LlmProviderOut] = Field(default_factory=list)
    # 全局默认模型/降级链；第一项即默认模型。
    model_chain: list[str] = Field(default_factory=list)
    #: LLM_MODEL_CHAIN 解析失败时的原因；此时 model_chain 为空，页面仍可展示供应商。
    model_chain_error: str = ""


class RenameProviderIn(CamelModel):
    #: 新供应商名。改名会同步迁移 env 键、模型 id 前缀和降级链。
    name: str


class SaveProviderIn(CamelModel):
    name: str
    base_url: str
    # 空串 = 不改已有密钥（与 runtime_config 同口径）
    api_key: str = ""
    models: list[LlmModelOut] = Field(default_factory=list)


class FetchModelsIn(CamelModel):
    """拉取模型时的草稿覆盖：新供应商还没保存，只能把网关/密钥带过来。

    留空 = 用已保存的配置（编辑老供应商时不必重填密钥）。
    """

    base_url: str = ""
    api_key: str = ""


class ModelChainIn(CamelModel):
    models: list[str] = Field(default_factory=list)


class ProviderTestOut(CamelModel):
    model: str
    finish_reason: str = ""
    text: str = ""
    prompt_tokens: int = 0
    completion_tokens: int = 0


class UpstreamModelOut(CamelModel):
    id: str


class FetchModelsOut(CamelModel):
    models: list[UpstreamModelOut] = Field(default_factory=list)

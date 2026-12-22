"""语音识别配置页出入参。snake_case 书写，序列化自动 camelCase。"""

from __future__ import annotations

from pydantic import Field

from core.schema import CamelModel

__all__ = [
    "AsrChainIn",
    "AsrFallbackOut",
    "AsrHttpConfigIn",
    "AsrLocalStatusOut",
    "AsrProviderOut",
    "AsrProviderSaveIn",
    "AsrProvidersOut",
    "AsrStatusOut",
]


class AsrHttpConfigIn(CamelModel):
    """一个通用 HTTP 转写供应商的全部配置（不含名字与密钥）。"""

    model: str = ""
    mode: str = "sync"
    url: str = ""
    method: str = "POST"
    headers: dict[str, str] = Field(default_factory=dict)
    auth_header: str = "Authorization"
    auth_prefix: str = "Bearer "
    content_type: str = "json"
    body_template: str = ""
    form_fields: dict[str, str] = Field(default_factory=dict)
    file_field: str = "file"
    language: str = ""
    timeout_sec: int = 120
    max_duration_sec: int = 0
    max_bytes: int = 0
    text_path: str = ""
    segments_path: str = ""
    segment_text: str = "text"
    segment_start: str = "start"
    segment_end: str = "end"
    time_unit: str = "sec"
    language_path: str = ""
    task_id_path: str = ""
    poll_url: str = ""
    poll_method: str = "GET"
    poll_headers: dict[str, str] = Field(default_factory=dict)
    status_path: str = ""
    success_values: list[str] = Field(default_factory=lambda: ["SUCCEEDED"])
    failure_values: list[str] = Field(default_factory=lambda: ["FAILED", "CANCELED"])
    result_url_path: str = ""
    poll_interval_sec: float = 3.0
    poll_timeout_sec: int = 300


class AsrProviderOut(CamelModel):
    name: str
    source: str = Field(
        default="default",
        description="environment = 进程环境变量；database = 配置库；default = 默认值",
    )
    config: AsrHttpConfigIn | None = None
    config_error: str = ""
    available: bool = False
    reason: str = ""
    model: str = ""
    model_version: str = ""
    language: str = ""
    api_key_configured: bool = False
    api_key_masked: str = ""
    api_key_fingerprint: str = ""


class AsrLocalStatusOut(CamelModel):
    available: bool
    reason: str = ""
    model: str = ""
    model_version: str = ""
    language: str = ""


class AsrStatusOut(CamelModel):
    provider: str = ""
    available: bool = False
    reason: str = ""
    model: str = ""
    model_version: str = ""
    language: str = ""
    chain: list[str] = Field(default_factory=list)


class AsrFallbackOut(CamelModel):
    at: str
    provider: str
    error: str


class AsrProvidersOut(CamelModel):
    providers: list[AsrProviderOut] = Field(default_factory=list)
    chain: list[str] = Field(default_factory=list)
    chain_error: str = ""
    status: AsrStatusOut
    local: AsrLocalStatusOut
    recent_fallbacks: list[AsrFallbackOut] = Field(default_factory=list)


class AsrProviderSaveIn(CamelModel):
    name: str
    # 空串 = 不改已有密钥（与 LLM 配置同口径）
    api_key: str = ""
    config: AsrHttpConfigIn


class AsrChainIn(CamelModel):
    providers: list[str] = Field(default_factory=list)

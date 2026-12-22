"""ASR 供应商配置模型、降级链解析与可用性判断。

配置落在 `runtime_settings`（与 LLM 供应商同一套加密/快照机制）：

```
ASR_<NAME>_CONFIG   供应商配置 JSON（非密钥：接口地址、模板、字段映射、上限等）
ASR_<NAME>_API_KEY  API Key（密钥，加密落库、出参只给掩码）
ASR_PROVIDER_CHAIN  全局供应商顺序（JSON 数组，第一项默认，失败按顺序降级）
```

内置的 `local`（faster-whisper）不落这两类键，可以直接写进降级链。

读取优先级：进程环境变量 > 数据库快照 > 默认。历史 `ASR_PROVIDER` 只在
没有 `ASR_PROVIDER_CHAIN` 时生效（`off` 关闭、`local` 只走本地）。
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import re
from collections.abc import Mapping
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from core.config import Settings, get_settings
from infra.asr.base import AsrStatus
from infra.runtime_settings.resolve import get_resolver

__all__ = [
    "ASR_MODEL_NAME",
    "LOCAL_PROVIDER",
    "MAX_CHAIN",
    "PROVIDER_CHAIN_KEY",
    "AsrHttpConfig",
    "ProviderStatus",
    "api_key_key",
    "config_key",
    "config_version",
    "configured_provider_names",
    "discover_provider_names",
    "encode_http_config",
    "http_config_to_dict",
    "local_provider_status",
    "normalize_provider_name",
    "parse_chain",
    "parse_http_config",
    "provider_status",
    "read_provider",
    "read_raw_provider",
    "resolve_chain",
    "runtime_asr_status",
    "status_from_values",
]

#: 本地 faster-whisper 的模型名；也是混剪转写缓存里的 `model` 命名空间。
ASR_MODEL_NAME = "faster-whisper"
LOCAL_PROVIDER = "local"
PROVIDER_CHAIN_KEY = "ASR_PROVIDER_CHAIN"
MAX_CHAIN = 20
MAX_MODEL_LEN = 80
MAX_TIMEOUT_SEC = 600
DEFAULT_TIMEOUT_SEC = 120

_NAME_RE = re.compile(r"^[a-z][a-z0-9_]{0,29}$")
_CONFIG_KEY_RE = re.compile(r"^ASR_([A-Z0-9_]+)_CONFIG$")
_PLACEHOLDER_RE = re.compile(r"\{\{\s*([A-Za-z0-9_]+)\s*\}\}")

_SUBMIT_PLACEHOLDERS = frozenset(
    {
        "model",
        "language",
        "filename",
        "mime",
        "format",
        "audio_base64",
        "audio_data_uri",
        "audio_url",
    }
)
_POLL_PLACEHOLDERS = frozenset({"task_id", "model", "language", "filename", "mime", "format"})


def normalize_provider_name(raw: str) -> str:
    name = raw.strip().lower()
    if name == LOCAL_PROVIDER:
        raise ValueError("local 是内置供应商保留名：请使用其它供应商名")
    if name == "off":
        raise ValueError("off 是保留名：请使用其它供应商名")
    if not _NAME_RE.match(name):
        raise ValueError("供应商名只能用小写字母、数字、下划线，且以字母开头（最长 30 字）")
    return name


def config_key(name: str) -> str:
    return f"ASR_{normalize_provider_name(name).upper()}_CONFIG"


def api_key_key(name: str) -> str:
    return f"ASR_{normalize_provider_name(name).upper()}_API_KEY"


def _effective(key: str, values: Mapping[str, str]) -> tuple[str, str]:
    env_value = os.environ.get(key)
    if env_value is not None:
        return env_value, "environment"
    db_value = values.get(key)
    if db_value is not None:
        return db_value, "database"
    return "", "default"


def configured_provider_names(values: Mapping[str, str]) -> tuple[str, ...]:
    names: set[str] = set()
    for source in (values.keys(), os.environ.keys()):
        for key in source:
            match = _CONFIG_KEY_RE.match(key)
            if match:
                names.add(match.group(1).lower())
    names.discard(LOCAL_PROVIDER)
    return tuple(sorted(names))


def discover_provider_names(values: Mapping[str, str]) -> tuple[str, ...]:
    """页面列出供应商用：只看数据库/快照里的 `_CONFIG` 键。"""
    names: set[str] = set()
    for key in values:
        match = _CONFIG_KEY_RE.match(key)
        if match:
            names.add(match.group(1).lower())
    names.discard(LOCAL_PROVIDER)
    return tuple(sorted(names))


def _check_placeholders(label: str, text: str, allowed: frozenset[str]) -> None:
    for match in _PLACEHOLDER_RE.finditer(text):
        token = match.group(1)
        if token not in allowed:
            raise ValueError(
                f"{label} 里有不认识的占位符：{{{{{token}}}}}；可用："
                + "、".join(sorted(allowed))
            )


def _replace_placeholders(text: str, values: Mapping[str, str]) -> str:
    def repl(match: re.Match[str]) -> str:
        return values.get(match.group(1), "")

    return _PLACEHOLDER_RE.sub(repl, text)


def _str_map(
    data: Mapping[str, Any], key: str, *, label: str, allowed: frozenset[str] | None
) -> tuple[tuple[str, str], ...]:
    raw = data.get(key) or {}
    if not isinstance(raw, Mapping):
        raise ValueError(f"{label} 必须是 JSON 对象（键值都是字符串）")
    result: list[tuple[str, str]] = []
    for name, value in raw.items():
        if not isinstance(name, str) or not name.strip():
            raise ValueError(f"{label} 的键不能为空")
        if not isinstance(value, str):
            raise ValueError(f"{label}.{name} 必须是字符串")
        if any(ch in value for ch in ("\n", "\r", "\x00")):
            raise ValueError(f"{label}.{name} 不能包含换行或空字符")
        if allowed is not None:
            _check_placeholders(f"{label}.{name}", value, allowed)
        result.append((name.strip(), value))
    return tuple(result)


def _url_ok(url: str) -> bool:
    if not url or any(ch.isspace() for ch in url):
        return False
    parts = urlparse(url)
    return parts.scheme in ("http", "https") and bool(parts.netloc)


@dataclass(frozen=True, slots=True)
class AsrHttpConfig:
    """一个云端 ASR 供应商的完整请求/响应配置。

    只描述 HTTP 形状（同步/异步、multipart/JSON、模板占位符、返回字段路径），
    不认识具体厂商；MiniMax / 千问 / OpenAI 兼容都只是填好的预设。
    """

    name: str
    model: str
    mode: str = "sync"  # sync | async
    url: str = ""
    method: str = "POST"
    headers: tuple[tuple[str, str], ...] = ()
    auth_header: str = "Authorization"
    auth_prefix: str = "Bearer "
    content_type: str = "json"  # json | multipart
    body_template: str = ""
    form_fields: tuple[tuple[str, str], ...] = ()
    file_field: str = "file"
    language: str = ""
    timeout_sec: int = DEFAULT_TIMEOUT_SEC
    max_duration_sec: int = 0
    max_bytes: int = 0
    text_path: str = ""
    segments_path: str = ""
    segment_text: str = "text"
    segment_start: str = "start"
    segment_end: str = "end"
    time_unit: str = "sec"  # sec | ms
    language_path: str = ""
    task_id_path: str = ""
    poll_url: str = ""
    poll_method: str = "GET"
    poll_headers: tuple[tuple[str, str], ...] = ()
    status_path: str = ""
    success_values: tuple[str, ...] = ("SUCCEEDED",)
    failure_values: tuple[str, ...] = ("FAILED", "CANCELED")
    result_url_path: str = ""
    poll_interval_sec: float = 3.0
    poll_timeout_sec: int = 300
    config_error: str = ""

    def dict(self) -> dict[str, Any]:
        data = asdict(self)
        data.pop("name", None)
        data.pop("config_error", None)
        data["headers"] = dict(self.headers)
        data["form_fields"] = dict(self.form_fields)
        data["poll_headers"] = dict(self.poll_headers)
        data["success_values"] = list(self.success_values)
        data["failure_values"] = list(self.failure_values)
        return data


def _as_dict(raw: str | Mapping[str, Any]) -> Mapping[str, Any]:
    if isinstance(raw, Mapping):
        return raw
    text = (raw or "").strip()
    if not text:
        raise ValueError("配置为空")
    try:
        parsed = json.loads(text)
    except ValueError as exc:
        raise ValueError("不是合法 JSON") from exc
    if not isinstance(parsed, Mapping):
        raise ValueError("配置必须是 JSON 对象")
    return parsed


def parse_http_config(name: str, raw: str | Mapping[str, Any]) -> AsrHttpConfig:
    """解析并校验一个供应商的 HTTP 配置；坏配置直接抛 `ValueError`。"""
    data = _as_dict(raw)

    def text_of(key: str, default: str = "") -> str:
        value = data.get(key, default)
        if value is None:
            return default
        if not isinstance(value, str):
            raise ValueError(f"{key} 必须是字符串")
        return value.strip()

    def int_of(key: str, default: int, *, low: int = 0, high: int | None = None) -> int:
        value = data.get(key, default)
        if value is None or value == "":
            return default
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValueError(f"{key} 必须是整数")
        if value < low or (high is not None and value > high):
            limit = f"{low}..{high}" if high is not None else f">= {low}"
            raise ValueError(f"{key} 超出范围（{limit}）")
        return value

    model = text_of("model")
    if not model:
        raise ValueError("模型名不能为空（用于请求里的 {{model}} 与缓存版本）")
    mode = text_of("mode", "sync").lower() or "sync"
    if mode not in ("sync", "async"):
        raise ValueError("mode 只能是 sync 或 async")
    content_type = text_of("content_type", "json").lower() or "json"
    if content_type not in ("json", "multipart"):
        raise ValueError("content_type 只能是 json 或 multipart")
    headers = _str_map(data, "headers", label="headers", allowed=_SUBMIT_PLACEHOLDERS)
    poll_headers = _str_map(
        data, "poll_headers", label="poll_headers", allowed=_POLL_PLACEHOLDERS
    )
    form_fields = _str_map(
        data, "form_fields", label="form_fields", allowed=_SUBMIT_PLACEHOLDERS
    )
    file_field = text_of("file_field", "file") or "file"
    auth_header = text_of("auth_header", "Authorization")
    auth_prefix = data.get("auth_prefix", "Bearer ")
    if not isinstance(auth_prefix, str):
        raise ValueError("auth_prefix 必须是字符串")
    # 页面表单/Pydantic 会裁掉末尾空白，`Bearer ` 存成 `Bearer` 后拼出来是
    # `Bearer<key>`（上游 401）。鉴权方案名后统一补一个空格；免鉴权前缀保持空串。
    if auth_header and auth_prefix and not auth_prefix.endswith((" ", "\t")):
        auth_prefix = auth_prefix + " "
    url = text_of("url")
    _check_placeholders("url", url, _SUBMIT_PLACEHOLDERS)
    url_sample = _replace_placeholders(url, dict.fromkeys(_SUBMIT_PLACEHOLDERS, "x"))
    if not _url_ok(url_sample):
        raise ValueError("请求地址必须是完整的 http(s) URL")

    body_template = data.get("body_template", "")
    if body_template is None:
        body_template = ""
    if not isinstance(body_template, str):
        raise ValueError("body_template 必须是字符串（JSON 文本）")
    body_template = body_template.strip()
    if content_type == "json":
        if not body_template:
            raise ValueError("JSON 请求体模板不能为空")
        _check_placeholders("body_template", body_template, _SUBMIT_PLACEHOLDERS)
        sample = _replace_placeholders(body_template, dict.fromkeys(_SUBMIT_PLACEHOLDERS, "x"))
        try:
            json.loads(sample)
        except ValueError as exc:
            raise ValueError("body_template 不是合法 JSON") from exc
    else:
        if not form_fields:
            raise ValueError("multipart 请求至少要配置一个 form_fields 表单字段")

    text_path = text_of("text_path")
    segments_path = text_of("segments_path")
    if not text_path and not segments_path:
        raise ValueError("返回映射至少需要配置 text_path 或 segments_path 之一")
    for label, path in (
        ("text_path", text_path),
        ("segments_path", segments_path),
        ("language_path", text_of("language_path")),
    ):
        if path and not re.fullmatch(r"[A-Za-z0-9_.\[\]-]+", path):
            raise ValueError(
                f"{label} 字段路径格式不合法（示例：output.text / transcripts[0].sentences）"
            )
    segment_text = text_of("segment_text", "text") or "text"
    segment_start = text_of("segment_start", "start") or "start"
    segment_end = text_of("segment_end", "end") or "end"
    time_unit = text_of("time_unit", "sec").lower() or "sec"
    if time_unit not in ("sec", "ms"):
        raise ValueError("time_unit 只能是 sec 或 ms")
    method = text_of("method", "POST").upper() or "POST"
    if method not in ("POST", "GET", "PUT"):
        raise ValueError("method 只支持 POST/GET/PUT")

    timeout_sec = int_of("timeout_sec", DEFAULT_TIMEOUT_SEC, low=1, high=MAX_TIMEOUT_SEC)
    max_duration_sec = int_of("max_duration_sec", 0, low=0, high=86400)
    max_bytes = int_of("max_bytes", 0, low=0, high=2 * 1024 * 1024 * 1024)

    task_id_path = text_of("task_id_path")
    poll_url = text_of("poll_url")
    poll_method = text_of("poll_method", "GET").upper() or "GET"
    status_path = text_of("status_path")
    result_url_path = text_of("result_url_path")
    success_raw = data.get("success_values", ["SUCCEEDED"])
    failure_raw = data.get("failure_values", ["FAILED", "CANCELED"])
    success_values = _str_list("success_values", success_raw)
    failure_values = _str_list("failure_values", failure_raw)
    interval = data.get("poll_interval_sec", 3.0)
    if isinstance(interval, bool) or not isinstance(interval, (int, float)):
        raise ValueError("poll_interval_sec 必须是数字")
    poll_interval = float(interval)
    if poll_interval <= 0 or poll_interval > 600:
        raise ValueError("poll_interval_sec 需在 (0, 600] 秒内")
    poll_timeout = int_of("poll_timeout_sec", 300, low=1, high=86400)

    if mode == "async":
        if not task_id_path:
            raise ValueError("异步模式需要配置 task_id_path（从提交响应取任务 id）")
        if not poll_url or "{{task_id}}" not in poll_url:
            raise ValueError("异步模式需要配置 poll_url，并用 {{task_id}} 占位")
        sample_poll = _replace_placeholders(poll_url, {"task_id": "x"})
        if not _url_ok(sample_poll):
            raise ValueError("poll_url 必须是完整的 http(s) URL")
        _check_placeholders("poll_url", poll_url, _POLL_PLACEHOLDERS | {"task_id"})
        if not status_path:
            raise ValueError("异步模式需要配置 status_path（任务状态字段）")
        if not success_values:
            raise ValueError("异步模式需要至少一个 success_values")
        if poll_method not in ("GET", "POST"):
            raise ValueError("poll_method 只支持 GET/POST")
    for label, path in (
        ("task_id_path", task_id_path),
        ("status_path", status_path),
        ("result_url_path", result_url_path),
    ):
        if path and not re.fullmatch(r"[A-Za-z0-9_.\[\]-]+", path):
            raise ValueError(f"{label} 字段路径格式不合法")

    return AsrHttpConfig(
        name=name,
        model=model,
        mode=mode,
        url=url,
        method=method,
        headers=headers,
        auth_header=auth_header,
        auth_prefix=auth_prefix,
        content_type=content_type,
        body_template=body_template,
        form_fields=form_fields,
        file_field=file_field,
        language=text_of("language"),
        timeout_sec=timeout_sec,
        max_duration_sec=max_duration_sec,
        max_bytes=max_bytes,
        text_path=text_path,
        segments_path=segments_path,
        segment_text=segment_text,
        segment_start=segment_start,
        segment_end=segment_end,
        time_unit=time_unit,
        language_path=text_of("language_path"),
        task_id_path=task_id_path,
        poll_url=poll_url,
        poll_method=poll_method,
        poll_headers=poll_headers,
        status_path=status_path,
        success_values=success_values,
        failure_values=failure_values,
        result_url_path=result_url_path,
        poll_interval_sec=poll_interval,
        poll_timeout_sec=poll_timeout,
    )


def _str_list(label: str, raw: Any) -> tuple[str, ...]:
    if not isinstance(raw, (list, tuple)):
        raise ValueError(f"{label} 必须是数组")
    result: list[str] = []
    for item in raw:
        if not isinstance(item, str) or not item.strip():
            raise ValueError(f"{label} 只能放非空字符串")
        result.append(item.strip())
    return tuple(result)


def http_config_to_dict(cfg: AsrHttpConfig) -> dict[str, Any]:
    return cfg.dict()


def encode_http_config(cfg: AsrHttpConfig) -> str:
    return json.dumps(cfg.dict(), ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def parse_chain(raw: str) -> tuple[str, ...]:
    text = (raw or "").strip()
    if not text:
        return ()
    try:
        parsed = json.loads(text)
    except ValueError as exc:
        raise ValueError("不是合法 JSON 数组") from exc
    if not isinstance(parsed, list):
        raise ValueError("必须是供应商名的 JSON 数组")
    if len(parsed) > MAX_CHAIN:
        raise ValueError(f"降级链最多 {MAX_CHAIN} 个供应商")
    result: list[str] = []
    for item in parsed:
        if not isinstance(item, str) or not item.strip():
            raise ValueError("降级链只能放非空字符串")
        name = item.strip().lower()
        if name not in (LOCAL_PROVIDER,):
            name = normalize_provider_name(name)
        if name in result:
            raise ValueError(f"降级链里供应商重复：{name}")
        result.append(name)
    return tuple(result)


def resolve_chain(values: Mapping[str, str], settings: Settings) -> tuple[tuple[str, ...], str]:
    raw, _ = _effective(PROVIDER_CHAIN_KEY, values)
    if raw.strip():
        try:
            return parse_chain(raw), ""
        except ValueError as exc:
            return (), f"{PROVIDER_CHAIN_KEY} 配置有误：{exc}"
    provider = (settings.asr_provider or "").strip().lower()
    if provider in ("", LOCAL_PROVIDER):
        return (LOCAL_PROVIDER,), ""
    if provider == "off":
        return (), ""
    return (), f"语音转写 provider={provider!r} 暂不支持，请在语音识别配置里添加供应商并设置顺序"


@dataclass(frozen=True, slots=True)
class ProviderStatus:
    name: str
    kind: str  # local | http
    available: bool
    reason: str
    model: str
    model_version: str
    language: str
    config_error: str = ""


def _model_path_missing(model: str) -> bool:
    if not model:
        return True
    path = Path(model)
    looks_like_path = path.is_absolute() or "/" in model or "\\" in model
    return looks_like_path and not path.exists()


def local_provider_status(settings: Settings) -> ProviderStatus:
    version = settings.asr_model_version
    base = dict(
        name=LOCAL_PROVIDER,
        kind="local",
        model=ASR_MODEL_NAME,
        model_version=version,
        language=settings.asr_language,
    )
    missing = [
        name
        for name in ("faster_whisper", "av", "opencc")
        if importlib.util.find_spec(name) is None
    ]
    if missing:
        return ProviderStatus(
            **base,
            available=False,
            reason="未安装 faster-whisper/av/opencc，请安装可选依赖 api[asr]："
            + ", ".join(missing),
        )
    if _model_path_missing(settings.asr_model):
        return ProviderStatus(
            **base,
            available=False,
            reason=f"ASR_MODEL 路径不存在：{settings.asr_model}",
        )
    return ProviderStatus(**base, available=True, reason="")


def config_version(cfg: AsrHttpConfig) -> str:
    digest = hashlib.sha256(encode_http_config(cfg).encode("utf-8")).hexdigest()[:8]
    model = cfg.model[:40]
    version = f"http-{cfg.name[:16]}-{model}-{digest}"
    return version[:MAX_MODEL_LEN]


def provider_status(name: str, values: Mapping[str, str], settings: Settings) -> ProviderStatus:
    if name == LOCAL_PROVIDER:
        return local_provider_status(settings)
    raw_config, _ = _effective(config_key(name), values)
    raw_key, _ = _effective(api_key_key(name), values)
    base = dict(
        name=name,
        kind="http",
        model=name,
        model_version="",
        language=settings.asr_language,
    )
    if not raw_config.strip():
        return ProviderStatus(
            **base,
            available=False,
            reason="未配置（缺少供应商配置）",
            config_error="",
        )
    try:
        cfg = parse_http_config(name, raw_config)
    except ValueError as exc:
        return ProviderStatus(
            **base,
            available=False,
            reason=f"配置有误：{exc}",
            config_error=str(exc),
        )
    language = cfg.language or settings.asr_language
    if cfg.auth_header.strip() and not raw_key.strip():
        return ProviderStatus(
            **{
                **base,
                "model": name,
                "model_version": config_version(cfg),
                "language": language,
            },
            available=False,
            reason="未配置 API Key",
        )
    return ProviderStatus(
        **{
            **base,
            "model": name,
            "model_version": config_version(cfg),
            "language": language,
        },
        available=True,
        reason="",
    )


def status_from_values(values: Mapping[str, str], settings: Settings) -> AsrStatus:
    chain, chain_error = resolve_chain(values, settings)
    if chain_error:
        return AsrStatus(
            provider=(settings.asr_provider or "off"),
            available=False,
            reason=chain_error,
            model=ASR_MODEL_NAME,
            model_version="",
            language=settings.asr_language,
            chain=(),
        )
    if not chain:
        provider = (settings.asr_provider or "off").strip().lower()
        if provider == "off":
            reason = "语音转写已关闭（ASR_PROVIDER=off）"
        else:
            reason = "未配置语音转写供应商"
        return AsrStatus(
            provider=provider or "off",
            available=False,
            reason=reason,
            model=ASR_MODEL_NAME,
            model_version="",
            language=settings.asr_language,
            chain=(),
        )
    statuses = [provider_status(name, values, settings) for name in chain]
    for item in statuses:
        if item.available:
            return AsrStatus(
                provider=item.name,
                available=True,
                reason="",
                model=item.model,
                model_version=item.model_version,
                language=item.language,
                chain=chain,
            )
    first = statuses[0]
    reason = (
        "；".join(f"{item.name}: {item.reason}" for item in statuses)
        or "没有可用的语音转写供应商"
    )
    return AsrStatus(
        provider=first.name,
        available=False,
        reason=reason,
        model=first.model,
        model_version=first.model_version,
        language=first.language,
        chain=chain,
    )


def read_provider(name: str, values: Mapping[str, str]) -> tuple[AsrHttpConfig, str]:
    """读取云端供应商的 (配置, API Key 明文)；仅运行时/测试内部使用，不进出参。"""
    raw_config, _ = _effective(config_key(name), values)
    raw_key, _ = _effective(api_key_key(name), values)
    return parse_http_config(name, raw_config), raw_key


def read_raw_provider(name: str, values: Mapping[str, str]) -> tuple[str, str, str]:
    """页面读取用：(配置原文, API Key 明文, 配置来源 environment/database/default)。"""
    raw_config, source = _effective(config_key(name), values)
    raw_key, _ = _effective(api_key_key(name), values)
    return raw_config, raw_key, source


def runtime_asr_status() -> AsrStatus:
    """运行时读取当前生效状态（配置快照 + 进程环境变量）。"""
    settings = get_settings()
    values = get_resolver().values()
    return status_from_values(values, settings)

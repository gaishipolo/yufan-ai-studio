"""LLM 供应商配置的**读取**（进程环境变量 + 运行时配置快照）。

配置页（`modules/llm_config`）负责写，运行时（`infra.llm`）负责读；两边按同一组
键工作。取值优先级与全局一致：**进程环境变量 > 数据库快照 > 默认**。

快照就是 `get_resolver().values()`（`runtime_settings` 表，已解密）。本模块不直接
读库：调用方把快照传进来，`values=None` 时才回落到当前进程快照。这样单元测试
可以只喂一个 dict，不必起数据库。读取逻辑放在 infra 的原因很具体：

- 运行时在 infra，按依赖方向不能 import 业务模块；
- 业务模块 import infra 是允许的（见 `tests/test_architecture.py`）。

页面与运行时各写一份解析，必然出现「页面能读、运行时读空」的断链——2026-11-27
`LLM_DEFAULT_*` 那次事故就是同一类问题。所以这里只留一份。

## 形状

```
LLM_<NAME>_BASE_URL / _API_KEY / _MODELS / _TIMEOUT_SEC

旧 `LLM_<NAME>_MODEL`（单值上游名）已废弃：运行时不再读取；它只保留在
`all_keys_of` 里用于删除/改名时清理。模型 id 与上游名以 `_MODELS` 为准。
```

旧 `default` 供应商（`LLM_BASE_URL` 等无名字键）已停用；历史配置通过
`app llm-migrate-default --name primary` 一次性迁移。

`read_lines` / `read_file_values` 只剩迁移命令在用（把旧 `.env` 搬进数据库）；
运行时路径一律走快照，不再读 `.env`。

`LLM_MODEL_CHAIN` 是**全局**键，不属于任何供应商；它由 `openai_compatible`
按「平台模型 id 的有序列表」解析，第一项即默认模型。
"""

from __future__ import annotations

import json
import os
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from core.config import ENV_FILE

if TYPE_CHECKING:  # openai_compatible 反向 import 本模块，只在类型/调用时取。
    from infra.llm.providers.openai_compatible import LLMSettings

_ENV_PATH = Path(ENV_FILE)


def env_path() -> Path:
    """`.env` 的唯一路径来源：store 写、source 读都走它，避免各存一份。"""
    return _ENV_PATH

#: `.env` 一行一个键；允许 `export KEY=...`，与 Python dotenv 的常见写法一致。
LINE_RE = re.compile(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)$")
_NAME_RE = re.compile(r"^[a-z][a-z0-9_]{0,29}$")
_MAX_TIMEOUT_SEC = 600.0
_DEFAULT_TIMEOUT_SEC = 120.0

#: 一个供应商最多挂多少模型。页面写入与运行时加载共用这个上限。
MAX_MODELS = 100
#: 降级链最多多少个模型。太长的链意味着一次业务调用可能打穿多家供应商。
MAX_CHAIN = 20


def normalize_provider_name(raw: str) -> str:
    name = raw.strip().lower()
    if name in ("default", "llm"):
        raise ValueError(f"{name} 是保留名：请使用其它供应商名")
    if not _NAME_RE.match(name):
        raise ValueError("供应商名只能用小写字母、数字、下划线，且以字母开头（最长 30 字）")
    return name


def keys_of(name: str) -> tuple[str, str, str]:
    """(base_url, api_key, models) 三个 env 键。所有供应商都带名字。"""
    prefix = f"LLM_{normalize_provider_name(name).upper()}"
    return f"{prefix}_BASE_URL", f"{prefix}_API_KEY", f"{prefix}_MODELS"


def all_keys_of(name: str) -> tuple[str, str, str, str, str]:
    """供应商在当前配置形状下可能出现的全部 env 键。

    删除供应商时必须按**精确键名**清，不能用 `LLM_<NAME>_` 前缀：
    `alpha` 与 `alpha_two` 共享前缀，前缀删除会把兄弟供应商一起搬走。

    含已废弃的 `_MODEL`：它不再被读取，但删除/改名时要一并清掉，
    否则同名重建会继承旧值。
    """
    base_url, api_key, models = keys_of(name)
    prefix = base_url.removesuffix("_BASE_URL")
    return base_url, api_key, models, f"{prefix}_MODEL", f"{prefix}_TIMEOUT_SEC"


def parse_model_entries(raw: str) -> tuple[tuple[str, str], ...]:
    """解析 ``LLM_*_MODELS`` 的 JSON 数组，返回 ``(平台 id, 上游名)``。

    页面读取、保存和运行时加载共用这一处：坏 JSON 不再出现"页面 500、
    运行时静默忽略"两套行为。空串表示没配置，返回空元组。
    """
    text = raw.strip()
    if not text:
        return ()
    try:
        parsed = json.loads(text)
    except ValueError as exc:
        raise ValueError("不是合法 JSON") from exc
    if not isinstance(parsed, list):
        raise ValueError("必须是 JSON 数组")
    if len(parsed) > MAX_MODELS:
        raise ValueError(f"最多 {MAX_MODELS} 个模型")
    entries: list[tuple[str, str]] = []
    for item in parsed:
        if not isinstance(item, dict):
            raise ValueError("每个模型项必须是对象")
        model_id = item.get("id")
        upstream = item.get("upstream")
        if not isinstance(model_id, str) or not model_id.strip():
            raise ValueError("模型的 id 不能为空")
        if not isinstance(upstream, str) or not upstream.strip():
            raise ValueError(f"模型 {model_id.strip()} 的上游名不能为空")
        entries.append((model_id.strip(), upstream.strip()))
    return tuple(entries)


def provider_keys(name: str) -> tuple[str, str, str]:
    """供应商的三个 env 键。已不再兼容 default / LLM_MODEL 旧形状。"""
    return keys_of(name)


def read_lines() -> list[str]:
    """读 `.env` 的原始行。

    **仅供 `llm-migrate-default` 一次性迁移命令使用**：运行时不再读 `.env`，
    配置一律来自运行时快照（见 `snapshot()`）。导入命令有自己的文件解析
    （`runtime_config_cli`），不复用这里。
    """
    try:
        return env_path().read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return []


def read_file_values() -> dict[str, str]:
    """读 `.env` 的扁平键值。同样**仅供一次性迁移命令使用**。"""
    values: dict[str, str] = {}
    for line in read_lines():
        match = LINE_RE.match(line)
        if match is None:
            continue
        raw = match.group(2).strip()
        if len(raw) >= 2 and raw[0] == raw[-1] and raw[0] in ("'", '"'):
            raw = raw[1:-1]
        values[match.group(1)] = raw
    return values


def snapshot() -> Mapping[str, str]:
    """当前进程的运行时配置快照（来自数据库，已解密）。

    局部 import：`runtime_settings` 依赖 db 层，而本模块在驱动配置/巡检的
    import 链上，不能在模块加载期就把数据库拖进来。
    """
    from infra.runtime_settings.resolve import get_resolver

    return get_resolver().values()


def effective(key: str, values: Mapping[str, str] | None = None) -> tuple[str, str]:
    """取生效值：进程环境变量 > 运行时快照 > 空。

    `values` 显式给定时按它查（测试与导入命令）；`None` 表示用当前进程快照。
    来源取值只有 `environment` / `database` / `default` —— `.env` 已不是运行时
    配置的来源，旧 `env_file` / `none` 两个词随之取消。
    """
    if key in os.environ:
        return os.environ[key], "environment"
    source = snapshot() if values is None else values
    # 一次 `.get`：`in` + `[]` 之间若被并发删除就是 KeyError，而这是每次调用
    # 都走的读路径；值都是字符串，`None` 只可能是「没有这个键」。
    value = source.get(key)
    if value is not None:
        return value, "database"
    return "", "default"


def _env_keys() -> set[str]:
    return {key.upper() for key in os.environ if key.upper().startswith("LLM_")}


def discover_provider_names(values: Mapping[str, str] | None = None) -> tuple[str, ...]:
    """反推供应商名：凡是有 `LLM_*_BASE_URL` 的就认为存在。

    键集合 = 运行时快照的键 ∪ 进程环境变量里的 `LLM_*`。容器部署常把
    `LLM_<NAME>_*` 注入环境，只看快照会让页面显示"还没有供应商"，而运行时
    其实是好的。

    只有具名供应商（`LLM_<NAME>_BASE_URL`）会被发现；default 旧形状不再列出，
    历史配置由迁移命令处理。
    """
    source = snapshot() if values is None else values
    file_keys = {key.upper() for key in source}
    keys = file_keys | _env_keys()

    names: set[str] = set()
    for key in keys:
        match = re.match(r"^LLM_(.+)_BASE_URL$", key)
        if match is None:
            continue
        candidate = match.group(1).lower()
        if candidate != "default" and _NAME_RE.match(candidate):
            names.add(candidate)
    return tuple(sorted(names))


def provider_of(platform_id: str) -> str:
    """平台模型 id → 供应商名。旧 `llm/*` 与无前缀 id 一律失效。"""
    if platform_id == "llm/default":
        raise ValueError("llm/default 是默认模型别名，不是供应商模型")
    if "/" not in platform_id:
        raise ValueError(f"模型 id 必须带供应商前缀：{platform_id}")
    prefix = platform_id.split("/", 1)[0].strip().lower()
    if prefix == "llm":
        raise ValueError(f"旧 llm/* 模型 id 已停用：{platform_id}")
    if not _NAME_RE.match(prefix):
        raise ValueError(f"模型 id 的供应商前缀不合法：{platform_id}")
    return normalize_provider_name(prefix)


def model_prefix(provider_name: str) -> str:
    return normalize_provider_name(provider_name)


def normalize_model_id(provider_name: str, model_id: str) -> str:
    """模型 id 必须是 ``<供应商名>/<名字>``。旧 `llm/*` 不再兼容。"""
    mid = model_id.strip()
    prefix = model_prefix(provider_name)
    if mid.startswith("llm/"):
        raise ValueError(
            f"旧 llm/* 模型 id 已停用：{mid}；请迁移成 {prefix}/... 的形式"
        )
    if not mid.startswith(prefix + "/"):
        raise ValueError(f"供应商 {provider_name} 的模型 id 必须以 {prefix}/ 开头：{mid}")
    if not mid[len(prefix) + 1 :].strip():
        raise ValueError(f"模型 id 不能只有前缀：{mid}")
    return mid


def _timeout(raw: str, env_name: str) -> float:
    if not raw.strip():
        return _DEFAULT_TIMEOUT_SEC
    try:
        value = float(raw)
    except ValueError as exc:
        raise ValueError(f"{env_name} 不是数字：{raw!r}") from exc
    if value <= 0:
        raise ValueError(f"{env_name} 必须大于 0")
    if value > _MAX_TIMEOUT_SEC:
        raise ValueError(f"{env_name} 不能超过 {_MAX_TIMEOUT_SEC:g} 秒")
    return value


@dataclass(frozen=True, slots=True)
class ProviderConfig:
    """某个供应商的原始配置（明文只在服务端内部流转）。"""

    name: str
    base_url: str
    api_key: str
    models: str
    timeout_sec: float
    base_url_env: str
    api_key_env: str
    models_env: str


def provider_config(
    name: str, values: Mapping[str, str] | None = None
) -> ProviderConfig:
    """某个供应商的生效配置（env > 快照 > 默认）。"""
    name = normalize_provider_name(name)
    source = snapshot() if values is None else values
    url_key, key_key, models_key = provider_keys(name)
    base_url, _ = effective(url_key, source)
    api_key, _ = effective(key_key, source)
    models, _ = effective(models_key, source)
    prefix = f"LLM_{name.upper()}"
    timeout_raw, _ = effective(f"{prefix}_TIMEOUT_SEC", source)
    return ProviderConfig(
        name=name,
        base_url=base_url,
        api_key=api_key,
        models=models,
        timeout_sec=_timeout(timeout_raw, f"{prefix}_TIMEOUT_SEC"),
        base_url_env=url_key,
        api_key_env=key_key,
        models_env=models_key,
    )


def provider_settings(
    name: str, values: Mapping[str, str] | None = None
) -> LLMSettings:
    """某个供应商的 `LLMSettings`（运行时与配置页共用同一次解析）。

    延迟 import：`openai_compatible` 依赖本模块，模块级 import 会成环。
    """
    from infra.llm.providers.openai_compatible import LLMSettings

    config = provider_config(name, values)
    return LLMSettings(
        base_url=config.base_url,
        api_key=config.api_key,
        timeout_sec=config.timeout_sec,
        models=config.models,
    )


def credentials_of(
    name: str, values: Mapping[str, str] | None = None
) -> tuple[str, str]:
    """服务端内部取明文 (base_url, api_key)；不进任何出参。"""
    config = provider_config(name, values)
    return config.base_url, config.api_key


def parse_model_chain(raw: str) -> tuple[str, ...]:
    """解析模型优先链（JSON 数组，第一项为默认模型）。

    链项是**平台模型 id**（`primary/qwen-plus` / `minimax/flash`），不是上游名。
    `llm/default` 不能出现在链里——它表示整条链本身，放进去会自我递归；
    旧 `llm/*` 前缀也已停用。
    """
    text = raw.strip()
    if not text:
        return ()
    try:
        parsed = json.loads(text)
    except ValueError as exc:
        raise ValueError("LLM_MODEL_CHAIN 不是合法 JSON") from exc
    if not isinstance(parsed, list):
        raise ValueError("LLM_MODEL_CHAIN 必须是 JSON 数组")
    return normalize_model_chain(parsed)


def encode_model_chain(chain: Sequence[str]) -> str:
    """模型链落盘形状：JSON 数组。读写两侧共用这一种编码。"""
    return json.dumps(list(chain), ensure_ascii=False, separators=(",", ":"))


def normalize_model_chain(
    items: object, *, label: str = "LLM_MODEL_CHAIN"
) -> tuple[str, ...]:
    """模型链的**唯一**语法校验：禁 `llm/default`、禁 `llm/*`、查重、≤`MAX_CHAIN`。

    保存（store）、运行时解析、迁移三处以前各写一份，上限与非法项口径会漂移；
    现在都调这里。`label` 只影响报错文案，不改变规则。
    """
    if not isinstance(items, (list, tuple)):
        raise ValueError(f"{label} 必须是数组")
    chain: list[str] = []
    seen: set[str] = set()
    for item in items:
        if not isinstance(item, str) or not item.strip():
            raise ValueError(f"{label} 只能放非空字符串")
        model_id = item.strip()
        if model_id == "llm/default":
            raise ValueError(f"{label} 不能包含 llm/default")
        if model_id.startswith("llm/"):
            raise ValueError(f"{label} 里的旧 llm/* 模型 id 已停用：{model_id}")
        if model_id in seen:
            raise ValueError(f"{label} 里模型重复：{model_id}")
        seen.add(model_id)
        chain.append(model_id)
    if len(chain) > MAX_CHAIN:
        raise ValueError(f"{label} 最多 {MAX_CHAIN} 个模型")
    return tuple(chain)


__all__ = [
    "LINE_RE",
    "MAX_CHAIN",
    "MAX_MODELS",
    "normalize_model_chain",
    "encode_model_chain",
    "parse_model_chain",
    "ProviderConfig",
    "all_keys_of",
    "credentials_of",
    "discover_provider_names",
    "effective",
    "keys_of",
    "model_prefix",
    "normalize_model_id",
    "normalize_provider_name",
    "parse_model_entries",
    "provider_config",
    "provider_keys",
    "provider_of",
    "provider_settings",
    "read_file_values",
    "read_lines",
    "snapshot",
]



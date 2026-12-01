"""运行时配置的一次性迁移命令：导入 `.env` / 导出快照 / 生成主密钥。

## 为什么需要这条命令

`runtime_settings` 上线后，运行时不再读 `.env`：`LLM_<NAME>_BASE_URL/API_KEY/
MODELS/TIMEOUT_SEC`、`LLM_MODEL_CHAIN` 和运维页那几个字段都只从数据库来。
没有这一步，升级后 LLM 页会显示「还没有供应商」，而 `.env` 看起来一切正常
—— 这是发布闸门，不是可选优化。

## 导入范围

- 运维页清单 `modules.model_driver.runtime_config.FIELDS`（白名单、供应商接入
  项、功能开关）——「哪些键能在页面上改」只有这一处来源，导入口径必须跟它一致；
- 所有具名供应商的 `LLM_<NAME>_BASE_URL / _API_KEY / _MODELS / _TIMEOUT_SEC`；
  供应商按 `LLM_<NAME>_BASE_URL` 发现，与运行时同一份 `discover_provider_names`；
- 全局 `LLM_MODEL_CHAIN`。

**不含** bootstrap 级配置（`CONFIG_SECRET_KEY`、`DB_URL`、`LLM_ALLOWED_HOSTS`…）：
它们是「能不能连上库、能不能发请求」的前提，搬进库就成了自锁。

## 语义

- **环境变量优先**：由进程环境提供的键跳过并报告 —— 写进库也不会被读到；
- **默认不覆盖**：库里已有的键保留，`overwrite=True` 才改写；
- **dry-run 不写库**：只报告范围、将要写入的键与其中哪些是密钥；
- **密钥**：运维页 `secret=True` 的字段与 `LLM_*_API_KEY`，以 `secret_keys` 交给
  `store.write` 加密（本模块不直接调 `encrypt_secret`），缺主密钥直接失败；
- 写入行 `updated_by` 记为 `cli:config-import`，与页面修改区分开。
"""

from __future__ import annotations

import asyncio
import base64
import os
import secrets
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import TypeVar

from sqlalchemy import select

from core.config import ENV_FILE
from db.runtime_settings import RuntimeSetting
from db.session import get_session_factory
from infra.llm.providers.source import (
    LINE_RE,
    MODEL_CHAIN_KEY,
    discover_provider_names,
    keys_of,
    parse_model_chain,
    parse_model_entries,
    provider_config,
)
from infra.runtime_settings import store
from infra.runtime_settings.crypto import decrypt_secret
from infra.runtime_settings.resolve import get_resolver
from modules.llm_config.store import validate_base_url
from modules.model_driver.runtime_config import FIELDS, validate_value

_ACTOR = "cli:config-import"
_LLM_PREFIX = "LLM_"
_TIMEOUT_SUFFIX = "TIMEOUT_SEC"
_API_KEY_SUFFIX = "API_KEY"
_BASE_URL_SUFFIX = "BASE_URL"
_MODELS_SUFFIX = "MODELS"

_T = TypeVar("_T")


@dataclass(frozen=True, slots=True)
class ImportReport:
    """一次导入的结果。键名不是秘密，值一律不出现。"""

    #: 命中导入范围的全部键（含跳过与已存在的）
    keys: tuple[str, ...]
    #: 本次会写入（或 dry-run 下「将要写入」）的键
    to_write: tuple[str, ...]
    #: 其中按密钥加密落库的键
    secret: tuple[str, ...]
    #: 由进程环境变量提供、因此跳过的键
    skipped_env: tuple[str, ...]
    #: 库里已有、未加 `overwrite` 而跳过的键
    skipped_existing: tuple[str, ...]


def _read_env_file(path: Path) -> dict[str, str]:
    """只认 KEY=value / export KEY=value；导入是冷路径，不追求复用运行时解析。"""
    values: dict[str, str] = {}
    if not path.exists():
        return values
    for line in path.read_text(encoding="utf-8").splitlines():
        match = LINE_RE.match(line)
        if match is None:
            continue
        raw = match.group(2).strip()
        if len(raw) >= 2 and raw[0] == raw[-1] and raw[0] in ("'", '"'):
            raw = raw[1:-1]
        values[match.group(1)] = raw
    return values


def _llm_keys(values: Mapping[str, str]) -> set[str]:
    """LLM 侧的导入范围：链 + 每个供应商的四个键。

    `discover_provider_names` 也会看进程环境变量（容器部署常把 `LLM_<NAME>_*`
    注入环境）。多算出来的名字无害：`collect_import_keys` 只保留 `.env` 里
    真有的键，而环境提供的键本来就要跳过。
    """
    keys: set[str] = {MODEL_CHAIN_KEY}
    for name in discover_provider_names(values):
        base_url, api_key, models = keys_of(name)
        keys.update({base_url, api_key, models})
        keys.add(f"{_LLM_PREFIX}{name.upper()}_{_TIMEOUT_SUFFIX}")
    return keys


def _validate_timeout(key: str, value: str) -> None:
    """超时项只有运行时读它（不在运维页清单里）——借运行时那一份解析。

    「是数字 / 大于 0 / 不超过上限」这三条写在这里就是第二份，上限迟早漂移。
    代价是报错文案由运行时给（已经带了键名），所以不再套 `_checked`。
    """
    name = key[len(_LLM_PREFIX) : -len(f"_{_TIMEOUT_SUFFIX}")]
    provider_config(name.lower(), {key: value})


def _checked(key: str, value: str, check: Callable[[str], _T]) -> _T:
    """校验失败时补上键名：`.env` 里十几个 `LLM_*`，只报「不是合法 JSON」等于没说。"""
    try:
        return check(value)
    except ValueError as exc:
        raise ValueError(f"{key}：{exc}") from exc


def _validate_import(values: Mapping[str, str]) -> dict[str, str]:
    """按页面同一套校验走一遍，返回**归一化后**的值。

    运维页字段与网关地址的校验函数本身有返回值（去空格、域名小写、去掉末尾
    `/`），页面写入的就是它；导入若把 `.env` 原文塞进库，同一个键在两条路径上
    会长得不一样。模型列表与降级链按原样入库：运行时解析的是同一份 JSON。
    """
    fields = {field.key for field in FIELDS}
    clean: dict[str, str] = {}
    for key, value in values.items():
        if key in fields:
            # `partial` 而不是 lambda：循环变量的绑定在这里就要定下来。
            clean[key] = _checked(key, value, partial(validate_value, key))
        elif key == MODEL_CHAIN_KEY:
            _checked(key, value, parse_model_chain)
            clean[key] = value
        elif key.endswith(f"_{_BASE_URL_SUFFIX}"):
            clean[key] = _checked(key, value, validate_base_url)
        elif key.endswith(f"_{_MODELS_SUFFIX}"):
            _checked(key, value, parse_model_entries)
            clean[key] = value
        elif key.endswith(f"_{_TIMEOUT_SUFFIX}"):
            _validate_timeout(key, value)
            clean[key] = value
        else:  # pragma: no cover - 范围已由 collect_import_keys 收窄
            clean[key] = value
    return clean


def _secret_keys(keys: Mapping[str, str]) -> set[str]:
    """密钥判定：运维页 `secret=True` 的字段 + `LLM_*_API_KEY`。"""
    secret = {field.key for field in FIELDS if field.secret}
    secret |= {
        key
        for key in keys
        if key.startswith(_LLM_PREFIX) and key.endswith(f"_{_API_KEY_SUFFIX}")
    }
    return secret


def collect_import_keys(values: Mapping[str, str]) -> dict[str, str]:
    """从一份 `.env` 视图里挑出**导入范围**内的键（不改写值）。"""
    wanted = {field.key for field in FIELDS} | _llm_keys(values)
    return {key: value for key, value in values.items() if key in wanted}


async def _stored_keys() -> set[str]:
    """库里已有的键名。只要键名：判断「覆盖与否」不需要把整表解密一遍。"""
    async with get_session_factory()() as session:
        return set((await session.scalars(select(RuntimeSetting.key))).all())


async def import_env(*, dry_run: bool, overwrite: bool) -> ImportReport:
    """把 `.env` 里的运行时配置搬进数据库（幂等；重复跑不会重复加分项）。"""
    values = _read_env_file(Path(ENV_FILE))
    wanted = collect_import_keys(values)
    # 环境变量提供的键**先剔除再校验**：它们不会被写进库，`.env` 里那份是等着
    # 清理的残留，拿它去校验等于让一行过期的旧配置挡住整次发布。
    skipped_env = tuple(sorted(key for key in wanted if key in os.environ))
    clean = _validate_import(
        {key: value for key, value in wanted.items() if key not in os.environ}
    )
    secret_keys = _secret_keys(clean)

    to_write = dict(clean)
    existing = await _stored_keys()
    if overwrite:
        skipped_existing: tuple[str, ...] = ()
    else:
        skipped_existing = tuple(sorted(set(to_write) & existing))
        to_write = {key: value for key, value in to_write.items() if key not in existing}

    if not dry_run and to_write:
        async with get_session_factory()() as session:
            await store.write(session, to_write, secret_keys=secret_keys, actor=_ACTOR)
        # 本进程立刻读到新值；其它副本靠 revision 轮询收敛（约 1~2 秒）。
        await get_resolver().refresh(force=True)

    return ImportReport(
        keys=tuple(sorted(wanted)),
        to_write=tuple(sorted(to_write)),
        secret=tuple(sorted(secret_keys & set(to_write))),
        skipped_env=skipped_env,
        skipped_existing=skipped_existing,
    )


async def export_env(path: str, *, include_secrets: bool) -> int:
    """把库里的运行时配置导出成 `.env` 形状，默认脱敏。

    这是**回滚**用的：清理 `.env` 之后要退回旧镜像，得先有这份文件。
    脱敏时密钥写成 `# KEY=<masked>`（注释行）—— dotenv 解析器不会把它读成值，
    也就不会用掩码把真密钥覆盖掉。只读键名时不碰密文，缺主密钥也能列清单。
    """
    async with get_session_factory()() as session:
        rows = (await session.scalars(select(RuntimeSetting))).all()
    lines: list[str] = []
    for row in sorted(rows, key=lambda item: item.key):
        if row.is_secret and not include_secrets:
            lines.append(f"# {row.key}=<masked>")
            continue
        value = decrypt_secret(row.key, row.value) if row.is_secret else row.value
        lines.append(f"{row.key}={value}")
    target = Path(path)
    # 写文件是阻塞调用：命令是一次性的，但 `export_env` 也可能被接口/脚本 await，
    # 不把阻塞 IO 放进事件循环（与 `store.write` 之外的重活同一个处理）。
    await asyncio.to_thread(target.write_text, "\n".join(lines) + "\n", encoding="utf-8")
    if include_secrets:
        # 明文密钥落盘：收紧到属主可读写。Windows 上 chmod 语义有限，真正兜底的是
        # 「导出到受控目录、用完就删」这条运维纪律。
        await asyncio.to_thread(target.chmod, 0o600)
    return len(lines)


def gen_key() -> str:
    """32 字节随机数的 base64：`CONFIG_SECRET_KEY` 的推荐形状。"""
    return base64.b64encode(secrets.token_bytes(32)).decode("ascii")


__all__ = [
    "ImportReport",
    "collect_import_keys",
    "export_env",
    "gen_key",
    "import_env",
]
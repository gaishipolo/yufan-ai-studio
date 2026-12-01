"""驱动配置的 revision 缓存：改配置（数据库 / 环境变量）下次请求即生效。

## 为什么不用 `lru_cache`

`DriverSettings` 用 pydantic-settings 的 `env_file=(ENV_FILE,)`，**每次实例化都
整读 `.env` 并解析**。原来的 `@lru_cache(maxsize=1)` 把这次读取永久缓存住了 ——
改 `GRSAI_API_KEY` 必须重启服务（2026-11-23 那次空 key 事故的直接原因之一）。

## 为什么放在 infra

白名单（image / library 模块）与供应商配置（model_driver 模块）都要用这套机制，
而业务模块之间禁止 import（`tests/test_architecture.py`）。上移到 infra 后
`modules/model_driver/kit/settings.py` 只保留 re-export，调用点无需改动。

## 缓存键

**配置 revision + 环境变量前缀快照**。

- 数据库里的运行时配置变了 → revision 变（由轮询刷新到 resolver）→ 重建
- 环境变量变了（容器注入 / 测试 monkeypatch）→ 快照指纹变 → 重建
- 数据库覆盖值按前缀收进实例构造参数，环境变量**不进覆盖**（优先级 env > DB）；
  环境变量用**别名**提供时也算（`NODE_BINARY` 之于 `LibTvSettings.node`），
  只看「库里有没有这个前缀的键」认不出那是同一个配置项（见 `_drop_env_locked`）
- 写配置的是运维页 / LLM 页：写入端在同一次提交后 `clear_cache()`，本副本立刻生效
- 坏配置**不缓存**（否则坏值被粘住，改好了也不生效）

`env_file` 为什么还在：`DB_URL`、`STORAGE_*`、`LLM_ALLOWED_HOSTS`、`NODE_BINARY`
与各驱动的调优参数只从 `.env` / 环境变量读（搬进库就成了自锁）。对**已迁移**的键，
库里有行时构造参数压过 dotenv，库里没有行时回落到 `.env`——也就是说 `.env` 是
清理完成前的**最低优先级兜底**，手改它不再是生效路径。

## 为什么不做成 TTL

TTL 的「最长延迟 N 秒」在**改 key 止血**场景里意味着继续用坏 key 提交 N 秒。
revision 是变更即生效：写入方 bump revision，各副本轮询到就重建（对应 D3 拍板）。
"""

from __future__ import annotations

import hashlib
import os
from collections.abc import Callable
from typing import TypeVar

T = TypeVar("T")

# 缓存项：(类, 配置 revision, env 快照指纹) → 实例
_cache: dict[tuple[type, int, tuple[tuple[str, str], ...]], object] = {}

#: 缓存条目上限。键里含 env 快照，所以**每次 env 变化都会新增一条键**。
#: 正常部署 env 长期不变（只有 1 条），但密钥轮转 / 容器注入频繁变动时会累积。
#: 超过上限就整体清空 —— 重建一次配置的成本远低于让缓存无限增长。
_MAX_CACHE_ENTRIES = 32


def _env_snapshot(env_prefixes: tuple[str, ...]) -> tuple[tuple[str, str], ...]:
    """只取本供应商前缀的环境变量。

    排序保证指纹稳定 —— 否则 os.environ 的迭代顺序变化会误判为配置变更。
    取全量里与本供应商相关的部分：容器注入的 key 改了也要能感知到。

    前缀可以有多个：供应商的参数偶尔带**旧名**（不带本供应商前缀），
    那个名字也要进快照，否则改它不生效。
    """
    uppers = tuple(prefix.upper() for prefix in env_prefixes)
    return tuple(
        sorted(
            (k, v)
            for k, v in os.environ.items()
            if any(k.upper().startswith(u) for u in uppers)
        )
    )


def _env_candidates(prefix: str, name: str, field: object) -> tuple[str, ...]:
    """这个字段可能由哪些环境变量名提供（统一大写）。

    两种形状：pydantic 默认的「前缀 + 字段名」，以及字段自己声明的
    `validation_alias`（`str` 或 `AliasChoices`）。别名不带前缀 ——
    pydantic 显式声明别名时不再套 `env_prefix`。
    """
    candidates = [f"{prefix}_{name}".upper()]
    alias = getattr(field, "validation_alias", None)
    if isinstance(alias, str):
        candidates.append(alias.upper())
    else:
        candidates.extend(
            choice.upper()
            for choice in getattr(alias, "choices", ())
            if isinstance(choice, str)
        )
    return tuple(candidates)


def _drop_env_locked(cls: type, prefix: str, overrides: dict[str, str]) -> dict[str, str]:
    """环境变量已经提供的字段，不再接受数据库覆盖值。

    优先级是 env > DB，而 `overrides_for_prefix` 只按「前缀 + 键名」判断环境里
    有没有这个配置项。`LibTvSettings.node` 的环境变量是别名 `NODE_BINARY`：
    环境里配了它、库里同时有 `LIBTV_NODE` 时，那一层认不出两者是同一个字段，
    于是库里的值被当成构造参数传进去 —— **init 参数优先于环境变量**，环境变量
    静默失效。而页面读 `effective()` 用的是别名，显示「环境变量生效」。
    所以覆盖前按字段名再筛一遍：名字对上任意一个候选就丢掉库里的值。
    """
    if not overrides or not os.environ:
        return overrides
    env_names = {name.upper() for name in os.environ}
    fields = getattr(cls, "model_fields", {})
    locked = {
        name
        for name in overrides
        if name in fields
        and any(
            candidate in env_names
            for candidate in _env_candidates(prefix, name, fields[name])
        )
    }
    if not locked:
        return overrides
    return {key: value for key, value in overrides.items() if key not in locked}


def _driver_prefix(cls: type) -> str:
    """配置类在数据库里的键前缀（大写、**不带**结尾下划线）。

    `driver_config("LIBTV")` 存的是 `env_prefix="LIBTV_"`（带下划线），而 resolver 的
    `overrides_for_prefix` 自己补一个 —— 这里统一成「不带下划线」的形状，
    免得拼出 `LIBTV__API_KEY` 这种永远匹配不上的键。
    """
    config = getattr(cls, "model_config", None)
    raw = str(config.get("env_prefix") or "") if config is not None else ""
    return raw.rstrip("_").upper()


def driver_overrides(cls: type, *, env_prefix: str | None = None) -> dict[str, str]:
    """这个配置类**当前生效**的数据库覆盖值（字段名 → 值）。

    优先级是 env > DB > 默认值，所以两件事都必须做：

    - 只取 resolver 快照里「本前缀 + `cls` 的已知字段名」的键（其它前缀是别的驱动的）；
    - 环境变量已经提供的字段直接丢掉（见 `_drop_env_locked`）。pydantic 的 **init
      参数优先于环境变量**，不筛一遍就是库里的旧值静默压过容器注入的新值。

    三处消费方必须是同一份实现，否则「页面显示的值 / 实例真正跑的值 / 指纹算的值」
    会各说一口话：

    - `vendor_settings`：把值交给构造函数；
    - `config_fingerprint`：`app doctor` 报的指纹；
    - `ensure_prod_driver_settings`：生产启动守卫。

    `env_prefix` 只在调用方另持前缀时显式传入（`vendor_settings` 的旧名候选）；
    默认从 `cls.model_config` 的 `env_prefix` 推导。
    """
    prefix = (env_prefix or "").rstrip("_").upper() or _driver_prefix(cls)
    # 非 pydantic 的替身类没有 `model_fields`，无从把键名映射成构造参数（不做覆盖）
    fields = tuple(getattr(cls, "model_fields", ()))
    if not prefix or not fields:
        return {}
    from infra.runtime_settings.resolve import get_resolver

    overrides = get_resolver().overrides_for_prefix(prefix, fields)
    return _drop_env_locked(cls, prefix, overrides)


def vendor_settings(
    cls: type[T], *, env_prefix: str | tuple[str, ...]
) -> Callable[[], T]:
    """生成一个「按配置 revision 缓存」的 settings getter。

    用法（驱动侧）：
        get_grsai_settings = vendor_settings(GrsaiSettings, env_prefix="GRSAI")
        # 参数带旧名时把旧名也列进来（改它要能立刻生效）：
        get_libtv_settings = vendor_settings(
            LibTvSettings, env_prefix=("LIBTV", "NODE_BINARY")
        )

    返回的 getter 保持无参调用，与原 `@lru_cache` 版签名一致。
    """
    prefixes = (env_prefix,) if isinstance(env_prefix, str) else tuple(env_prefix)

    def getter() -> T:
        from infra.runtime_settings.resolve import get_resolver

        resolver = get_resolver()
        env_snapshot = _env_snapshot(prefixes)
        key = (cls, resolver.revision(), env_snapshot)
        cached = _cache.get(key)
        if cached is not None:
            return cached  # type: ignore[return-value]
        if len(_cache) >= _MAX_CACHE_ENTRIES:
            _cache.clear()
        primary = prefixes[0]
        # 库里的覆盖值按字段名交给构造函数（`env > DB` 的筛选在 helper 里）。
        # 字段名能当构造参数，是因为驱动配置打开了 `validate_by_name`：带
        # `validation_alias` 的字段（`LibTvSettings.node`）默认只认别名，按字段名
        # 传进来的值会被静默丢掉 —— 那等于库里的值永远进不了实例。
        instance = cls(**driver_overrides(cls, env_prefix=primary))
        _cache[key] = instance
        return instance

    return getter


def clear_cache() -> None:
    """清掉全部缓存实例。

    配置写入端（运维页 / LLM 页）写完调用它，让改动立刻对**所有** getter 生效；
    测试也用它隔离用例。
    """
    _cache.clear()


#: 敏感字段名（子串匹配，忽略大小写）。这些字段的**值**不进指纹明文。
_SENSITIVE_HINTS = ("key", "secret", "token", "password", "passwd", "credential", "cookie")


def _field_digest(name: str, value: object) -> str:
    """字段的指纹片段。

    敏感字段用**值的哈希**而不是明文：指纹会进日志、进巡检报告，不能带密钥；
    但密钥轮转也应该被指纹反映出来（否则运维看不出「配置换了一版」）。
    """
    text = str(value)
    if any(hint in name.lower() for hint in _SENSITIVE_HINTS):
        text = hashlib.sha256(text.encode("utf-8")).hexdigest()[:8]
    return f"{name}={text}"


def config_fingerprint(cls: type) -> str:
    """当前生效配置的指纹（**不含密钥明文**）。

    给 `app doctor` 用：运维需要知道「现在生效的是哪一版配置」，但指纹不能
    出现密钥。取实例字段（名 + 值）排序后 sha256，取前 12 位。

    **必须是数据库覆盖之后的生效值**：配置的唯一读写口已经换成配置库，
    发布收尾会清掉 `.env` 里已迁移的键。只按 `cls()`（env/.env）算指纹的话，
    清理之后它算的是「一份谁都没在跑的默认配置」，改过库里的值指纹也不动——
    这条自检就再也证明不了「现在生效的是哪一版」。

    配置本身是坏的（缺必填）时返回 ``"invalid"`` —— 巡检要能一眼看出「这版
    配置没读出来」，而不是把坏配置算成一个看起来正常的指纹。
    """
    try:
        instance = cls(**driver_overrides(cls))
    except Exception:  # noqa: BLE001 - 坏配置也要能给出指纹
        return "invalid"
    fields = type(instance).model_fields
    parts = sorted(
        _field_digest(name, getattr(instance, name, "")) for name in fields
    )
    return hashlib.sha256("\n".join(parts).encode("utf-8")).hexdigest()[:12]


__all__ = ["clear_cache", "config_fingerprint", "driver_overrides", "vendor_settings"]

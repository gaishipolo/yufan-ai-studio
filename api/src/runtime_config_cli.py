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
- **空值等于没写**：`KEY=` / `KEY=   ` 这类行在导入前就被剔除。不剔除的话三种
  事故都会发生：空的白名单按「必填项不能为空」挡住整次导入；空密钥在
  `--overwrite` 下把库里已有的密文清成空串；空的可选项凭空造一行空值，
  页面从此显示「已配置」而运行时读到的是空串（默认值也不再生效）。
  真要把某项清掉，请到页面操作（可选非密钥置空 = 删除行），不要靠导入；
- **默认不覆盖**：库里已有的键保留，`overwrite=True` 才改写；
- **dry-run 不写库**：只报告范围、将要写入的键与其中哪些是密钥；
- **密钥**：运维页 `secret=True` 的字段与 `LLM_*_API_KEY`，以 `secret_keys` 交给
  `store.write` 加密（本模块不直接调 `encrypt_secret`），缺主密钥直接失败；
- 写入行 `updated_by` 记为 `cli:config-import`，与页面修改区分开。

## 与页面同一套校验

`.env` 是手写的，页面上挡得住的东西它一样能带进来，所以导入不是「搬字符串」：

- `LLM_<NAME>_MODELS` 交给页面那份 `llm_config.store.parse_models`（强制
  `<name>/` 前缀、拒绝重复 id），入库的是 `encode_models` 的规范 JSON；
- `LLM_MODEL_CHAIN` 交给 `parse_model_chain`，并交叉核对每个 id 都在
  「本次导入的模型 ∪ 库里已有的模型 ∪ 环境变量提供的模型」里，入库的是
  `encode_model_chain`；
- `LLM_*_API_KEY` 走 `validate_env_value("密钥", ...)`（长度、换行、空字符）。

否则同一个键会按「从页面写」还是「从 `.env` 导」长出两种形状，而页面对后者
并不设防。
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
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
    encode_model_chain,
    keys_of,
    parse_model_chain,
    provider_config,
)
from infra.runtime_settings import store
from infra.runtime_settings.crypto import decrypt_secret
from infra.runtime_settings.resolve import ConfigUnavailable, get_resolver
from modules.llm_config.store import (
    encode_models,
    parse_models,
    validate_base_url,
    validate_env_value,
)
from modules.model_driver.runtime_config import FIELDS, validate_generation_budget, validate_value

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

    #: 命中导入范围的全部非空键（含跳过与已存在的）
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


def _provider_name_of(key: str, suffix: str) -> str:
    """`LLM_<NAME>_<SUFFIX>` → `<name>`（小写，与运行时的供应商名同一形状）。"""
    return key[len(_LLM_PREFIX) : -len(f"_{suffix}")].lower()


def _canonical_models(raw: str, name: str) -> str:
    """页面那份解析 + 编码：强制 `<name>/` 前缀、拒绝重复 id。"""
    return encode_models(parse_models(raw, name))


def _canonical_chain(raw: str) -> str:
    return encode_model_chain(parse_model_chain(raw))


def _model_ids(raw: str, name: str) -> set[str]:
    """一份 `LLM_<NAME>_MODELS` 里的平台模型 id；坏值返回空集。

    这份值可能来自库里或环境变量（不是本次要写的），坏掉时页面已经会把它显示成
    `config_error`、运行时也会明确报错——它不能为链提供成员，但不该让整次导入
    卡在这份「不归本次管」的旧配置上。
    """
    try:
        return {model.id for model in parse_models(raw, name)}
    except ValueError:
        return set()


async def _stored_models() -> set[str]:
    """库里已有的模型 id。只认 `_MODELS` 行：它们从不加密，不必为了链校验解密整表。

    代价是「库里模型列表被标成密钥」这种不可能的形状会被跳过（`is_secret` 行不解析），
    换来的是**缺主密钥时这条校验照样能跑**——链的成员是公开信息。
    """
    async with get_session_factory()() as session:
        rows = (
            await session.execute(
                select(RuntimeSetting.key, RuntimeSetting.value, RuntimeSetting.is_secret)
            )
        ).all()
    ids: set[str] = set()
    for key, value, is_secret in rows:
        if is_secret or not key.startswith(_LLM_PREFIX):
            continue
        if not key.endswith(f"_{_MODELS_SUFFIX}"):
            continue
        ids |= _model_ids(value, _provider_name_of(key, _MODELS_SUFFIX))
    return ids


async def _check_chain_members(clean: Mapping[str, str]) -> None:
    """链里的每个 id 必须真的存在，否则页面显示「默认模型」而运行时 400。

    可用集合 = 本次导入的模型 ∪ 库里已有的模型 ∪ 环境变量提供的模型。第三项不能
    漏：环境变量提供的 `_MODELS` 不进库（env > DB），但它在运行时照样是可用的。
    """
    raw = clean.get(MODEL_CHAIN_KEY)
    if raw is None:
        return
    chain = parse_model_chain(raw)
    if not chain:
        return
    available: set[str] = set()
    for source in (clean, os.environ):
        for key, value in source.items():
            if key.startswith(_LLM_PREFIX) and key.endswith(f"_{_MODELS_SUFFIX}"):
                available |= _model_ids(value, _provider_name_of(key, _MODELS_SUFFIX))
    available |= await _stored_models()
    unknown = [model_id for model_id in chain if model_id not in available]
    if unknown:
        raise ValueError(
            f"{MODEL_CHAIN_KEY}：这些模型不在任何供应商的模型映射里：" + "、".join(unknown)
        )


def _validate_import(values: Mapping[str, str]) -> dict[str, str]:
    """按页面同一套校验走一遍，返回**归一化后**的值。

    运维页字段、网关地址、模型列表与降级链的校验函数本身有返回值，页面写入的就是
    那些返回值（去空格、域名小写、去掉末尾 `/`、模型 id 补前缀、JSON 收紧成一种
    形状）；导入若把 `.env` 原文塞进库，同一个键在两条路径上会长得不一样。
    """
    fields = {field.key for field in FIELDS}
    clean: dict[str, str] = {}
    for key, value in values.items():
        if key in fields:
            # `partial` 而不是 lambda：循环变量的绑定在这里就要定下来。
            clean[key] = _checked(key, value, partial(validate_value, key))
        elif key == MODEL_CHAIN_KEY:
            clean[key] = _checked(key, value, _canonical_chain)
        elif key.endswith(f"_{_BASE_URL_SUFFIX}"):
            clean[key] = _checked(key, value, validate_base_url)
        elif key.endswith(f"_{_MODELS_SUFFIX}"):
            clean[key] = _checked(
                key,
                value,
                partial(_canonical_models, name=_provider_name_of(key, _MODELS_SUFFIX)),
            )
        elif key.endswith(f"_{_API_KEY_SUFFIX}"):
            clean[key] = _checked(key, value, partial(validate_env_value, "密钥"))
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


def _non_blank(values: Mapping[str, str]) -> dict[str, str]:
    """去掉 `KEY=` / `KEY=   ` 这类空值行。

    `.env.example` 里大量样板就是「键在、值留空」，而导入的语义是「把配好的值
    搬进库」。空值先剔除再走校验与写库，三件事才都成立：

    - 空的白名单不按「必填项不能为空」挡住整次导入（它本来就没配）；
    - 空的密钥在 `--overwrite` 下**不会**把库里已有的密文覆盖成空串（那是清空
      key，不是「这次没配」）；
    - 空的可选项不会凭空造出一行空值（有行 = 已配置，默认值不再生效）。

    供应商发现也基于过滤后的视图：`LLM_<NAME>_BASE_URL` 是空的就等于没这个供应商，
    它的其余键不该单独进库。
    """
    return {key: value for key, value in values.items() if value.strip()}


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
    values = _non_blank(_read_env_file(Path(ENV_FILE)))
    wanted = collect_import_keys(values)
    # 环境变量提供的键**先剔除再校验**：它们不会被写进库，`.env` 里那份是等着
    # 清理的残留，拿它去校验等于让一行过期的旧配置挡住整次发布。
    skipped_env = tuple(sorted(key for key in wanted if key in os.environ))
    clean = _validate_import(
        {key: value for key, value in wanted.items() if key not in os.environ}
    )
    # 生成编排的三项互相约束（超时 / 轮询次数 / 间隔）：逐键校验管不到，
    # 导入路径与运维页保存走同一口径（库里已有 / 环境变量提供的值也算数，
    # 只看默认值会误判：例如库里 polls=100 时只导入 timeout=3600 会被放行）。
    resolver = get_resolver()
    # CLI 进程里快照通常还没加载过：先读一遍现有的生效值（env > 库 > 默认），
    # 下面的校验才看得到「库里已存的轮询次数 / 间隔」。
    with contextlib.suppress(ConfigUnavailable):
        await resolver.refresh(force=True)
    current_generation = {
        field.key: resolver.effective(field.key, field.default)[0] for field in FIELDS
    }
    validate_generation_budget({**current_generation, **clean})
    # 链的成员校验要读库（「库里已有的模型」也算数），所以放在纯校验之后。
    await _check_chain_members(clean)
    secret_keys = _secret_keys(clean)

    to_write = dict(clean)
    existing = await _stored_keys()
    if overwrite:
        skipped_existing: tuple[str, ...] = ()
    else:
        skipped_existing = tuple(sorted(set(to_write) & existing))
        to_write = {key: value for key, value in to_write.items() if key not in existing}

    written: tuple[str, ...] = ()
    if not dry_run and to_write:
        async with get_session_factory()() as session:
            # 「不覆盖」由 SQL 判定（`ON CONFLICT DO NOTHING`），不靠上面那次读：
            # 读与写之间的窗口里，页面改了同一个键的话，`.env` 的值会把它盖回去。
            written = await store.write(
                session,
                to_write,
                secret_keys=secret_keys,
                actor=_ACTOR,
                overwrite_existing=overwrite,
            )
        # 本进程立刻读到新值；其它副本靠 revision 轮询收敛（约 1~2 秒）。
        await get_resolver().refresh(force=True)

    # 实跑报**真的写进去**的键：并发窗口里被跳过的键不算写成功了（审查 P3-5：
    # 之前 secret 在 written 为空时回退到 to_write，会把 0 个写入报成写了密钥）。
    reported = set(to_write) if dry_run else set(written)
    return ImportReport(
        keys=tuple(sorted(wanted)),
        to_write=tuple(sorted(reported)),
        secret=tuple(sorted(secret_keys & reported)),
        skipped_env=skipped_env,
        skipped_existing=skipped_existing,
    )


def _is_live_env_file(target: Path) -> bool:
    """输出路径是否就是运行时读的 `.env`（比较**解析后**的绝对路径）。

    只做路径规范化与一次 stat：放在同步函数里，读起来明确它是「判断」而不是 IO。
    """
    return target.resolve() == Path(ENV_FILE).resolve()


def _write_private(path: Path, text: str) -> None:
    """创建那一刻就是 0600：明文密钥没有「先 0644 再 chmod」那个窗口。

    代价是**已存在的文件保留它自己的权限**（`O_CREAT` 的 mode 只对新建生效）。
    导出的正常用法就是给一个新路径；要覆盖旧文件请先确认它的权限。
    """
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        # `os.write` 允许短写（部分平台/管道上很常见），一次就当成写完会静默
        # 截断一份备份文件 —— 回滚时才发现少了半把 key。
        data = memoryview(text.encode("utf-8"))
        while data:
            data = data[os.write(fd, data) :]
    finally:
        os.close(fd)


async def export_env(path: str, *, include_secrets: bool, force: bool = False) -> int:
    """把库里的运行时配置导出成 `.env` 形状，默认脱敏。

    这是**回滚**用的：清理 `.env` 之后要退回旧镜像，得先有这份文件。
    脱敏时密钥写成 `# KEY=<masked>`（注释行）—— dotenv 解析器不会把它读成值，
    也就不会用掩码把真密钥覆盖掉。只读键名时不碰密文，缺主密钥也能列清单。

    `--out` 指向 `ENV_FILE` 本身时**默认拒绝**：那份文件是启动配置与 `import-env`
    的输入，被一份快照（或一份全是注释的脱敏文件）覆盖之后，下一次启动读到的就是
    导出内容，而且没有任何提示。`force=True` 才允许。
    """
    target = Path(path)
    if not force and _is_live_env_file(target):
        raise ValueError(
            f"{target} 就是运行时读取的 {ENV_FILE}：导出会把它覆盖成一份快照，"
            "下次启动与 `config import-env` 读到的都是导出内容。"
            "请换一个输出路径；确实要覆盖请显式加 --force"
        )
    async with get_session_factory()() as session:
        rows = (await session.scalars(select(RuntimeSetting))).all()
    lines: list[str] = []
    for row in sorted(rows, key=lambda item: item.key):
        if row.is_secret and not include_secrets:
            lines.append(f"# {row.key}=<masked>")
            continue
        value = row.value
        if row.is_secret:
            try:
                value = decrypt_secret(row.key, row.value)
            except ValueError as exc:
                # 与 store.read_rows 同一口径：坏在哪个键要说出来（键名不是秘密）
                raise ValueError(f"{row.key} 解密失败：{exc}") from exc
        lines.append(f"{row.key}={value}")
    text = "\n".join(lines) + "\n"
    if include_secrets:
        # 明文密钥落盘：权限收紧在创建那一刻（见 `_write_private`）。
        await asyncio.to_thread(_write_private, target, text)
    else:
        # 写文件是阻塞调用：命令是一次性的，但 `export_env` 也可能被接口/脚本
        # await，不把阻塞 IO 放进事件循环。
        await asyncio.to_thread(target.write_text, text, encoding="utf-8")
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

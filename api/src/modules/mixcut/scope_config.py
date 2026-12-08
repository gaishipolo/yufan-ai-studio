"""混剪范围限制的唯一读取入口：候选池上限、手选上限、单段/单条时长、文件夹深度、默认含子树。

## 为什么要有这个访问器

这些值放在 OPS 运行时配置页（`runtime_settings`），改值热生效。消费方至少有三
处：段候选池解析（ticket 04）、文件夹深度校验、范围选择器「默认含子树」。任何一
处直接写死数字，运维页就成了装饰 —— 改了页面、行为不变，而且没人会去搜第二遍。

所以**所有消费方都只能从这里读**，不要自己 `get_resolver().effective(...)`：

```python
limits = get_scope_limits()
if depth > limits.folder_max_depth:
    raise BadRequest(...)
```

## 键名与默认值为什么在这里再声明一份

「哪些键能改、标签、校验口径」归 OPS 页所属的 `modules/model_driver.runtime_config`
（业务模块之间不许互相 import，而那份清单是 import 期常量，也不能等 mixcut 启动后
再 bind）。这里声明的是**语义**：键名、默认值、合法区间。两份声明由
`tests/test_mixcut_scope_config.py` 的守卫钉在一起 —— 键名、默认值、上下限任何一项
漂移都会红。

## 读不到合法值时怎么办

环境变量可能被手写成 `abc`、`0`、`-3`。这里**不抛异常**：候选池解析、建目录这些
路径上每个请求都 500 只会让人以为混剪坏了，而实际只是有一条环境变量写错。回落到
代码默认值并记一条警告（同一组「键 + 值」只记一次，避免刷日志）。数据库里的值在
写入时就校验过，走到这条兜底的通常是 env。
"""

from __future__ import annotations

from dataclasses import dataclass

from core.logging import get_logger
from infra.runtime_settings.resolve import get_resolver

__all__ = [
    "SCOPE_FIELDS",
    "ScopeField",
    "ScopeLimits",
    "get_scope_limits",
]

logger = get_logger(__name__)

POOL_KEY = "MIXCUT_SCOPE_MAX_POOL"
MANUAL_KEY = "MIXCUT_SCOPE_MAX_MANUAL"
ASSET_DURATION_KEY = "MIXCUT_ASSET_MAX_DURATION_SEC"
CUT_DURATION_KEY = "MIXCUT_CUT_MAX_DURATION_SEC"
DEPTH_KEY = "MIXCUT_FOLDER_MAX_DEPTH"
DESCENDANTS_KEY = "MIXCUT_FOLDER_INCLUDE_DESCENDANTS"

INTEGER = "integer"
BOOLEAN = "boolean"


@dataclass(frozen=True, slots=True)
class ScopeField:
    """一个范围限制项的语义声明（不含页面文案）。

    页面文案与校验在 `modules/model_driver.runtime_config`；这里只留「配置是什么
    意思、默认多少、合法区间多大」，供访问器解析与守卫对账。
    """

    key: str
    kind: str
    default: str
    minimum: int | None = None
    maximum: int | None = None


SCOPE_FIELDS: tuple[ScopeField, ...] = (
    ScopeField(POOL_KEY, INTEGER, "5000", minimum=1, maximum=1_000_000),
    ScopeField(MANUAL_KEY, INTEGER, "500", minimum=1, maximum=1_000_000),
    ScopeField(ASSET_DURATION_KEY, INTEGER, "30", minimum=1, maximum=3600),
    ScopeField(CUT_DURATION_KEY, INTEGER, "90", minimum=1, maximum=3600),
    ScopeField(DEPTH_KEY, INTEGER, "8", minimum=1, maximum=32),
    ScopeField(DESCENDANTS_KEY, BOOLEAN, "true"),
)

_FIELDS_BY_KEY = {field.key: field for field in SCOPE_FIELDS}

#: 已经为「某个键读到某个非法值」告警过的记录：同样的错误只记一次。
_warned: dict[str, str] = {}

_TRUE = ("1", "true", "yes", "on")
_FALSE = ("0", "false", "no", "off")


@dataclass(frozen=True, slots=True)
class ScopeLimits:
    """当前生效的范围限制（改配置后下一次调用即刷新）。"""

    #: 单段候选池去重后的原片上限
    max_pool: int
    #: 每段手动补充 / 手动取消各自的原片上限
    max_manual: int
    #: 单个素材参与自动选材的最长时长（秒）；未知时长不参与限制
    asset_max_duration_sec: int
    #: 一条成片的总时长上限（秒）；按选中素材的已知时长求和
    cut_max_duration_sec: int
    #: 产品下文件夹允许嵌套的最大层数
    folder_max_depth: int
    #: 勾选文件夹时是否默认连带子孙目录
    folder_include_descendants: bool


def _warn_once(key: str, raw: str, reason: str) -> None:
    if _warned.get(key) == raw:
        return
    _warned[key] = raw
    logger.warning("混剪范围配置 %s=%r 不可用（%s），改用默认值", key, raw, reason)


def _read(field: ScopeField) -> str:
    """返回原始生效值；非法时回落默认值并告警。"""
    raw, _source = get_resolver().effective(field.key, field.default)
    try:
        return _normalize(field, raw)
    except ValueError as exc:
        _warn_once(field.key, raw, str(exc))
        return _normalize(field, field.default)


def _normalize(field: ScopeField, raw: str) -> str:
    """把原始字符串归一成合法写法；非法直接抛 `ValueError`（由调用方兜底）。

    口径与运维页的校验保持一致（`model_driver.runtime_config`）：整数只认十进制
    正整数，布尔只认 true/false（外加常见的 1/0/yes/no/on/off）。
    """
    text = raw.strip()
    if field.kind == BOOLEAN:
        lowered = text.lower()
        if lowered in _TRUE:
            return "true"
        if lowered in _FALSE:
            return "false"
        raise ValueError("布尔项只接受 true / false")
    if not text.isascii() or not text.isdigit():
        raise ValueError("整数项只能是十进制正整数")
    number = int(text)
    if field.minimum is not None and number < field.minimum:
        raise ValueError(f"小于下限 {field.minimum}")
    if field.maximum is not None and number > field.maximum:
        raise ValueError(f"超过上限 {field.maximum}")
    return str(number)


def get_scope_limits() -> ScopeLimits:
    """当前生效的范围限制。

    同步读进程内快照（resolver），不会为每次调用打库；其它副本的改动由 revision
    轮询收敛（约 1–2 秒），本副本保存后立刻生效。
    """
    pool = _FIELDS_BY_KEY[POOL_KEY]
    manual = _FIELDS_BY_KEY[MANUAL_KEY]
    asset_duration = _FIELDS_BY_KEY[ASSET_DURATION_KEY]
    cut_duration = _FIELDS_BY_KEY[CUT_DURATION_KEY]
    depth = _FIELDS_BY_KEY[DEPTH_KEY]
    descendants = _FIELDS_BY_KEY[DESCENDANTS_KEY]
    return ScopeLimits(
        max_pool=int(_read(pool)),
        max_manual=int(_read(manual)),
        asset_max_duration_sec=int(_read(asset_duration)),
        cut_max_duration_sec=int(_read(cut_duration)),
        folder_max_depth=int(_read(depth)),
        folder_include_descendants=_read(descendants) == "true",
    )

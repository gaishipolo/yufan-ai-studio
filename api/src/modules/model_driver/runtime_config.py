"""运维页可编辑的运行时配置：声明清单 + 加密落库 + 脱敏。

## 为什么放在 model_driver 模块

运维页归 `model_driver` 拥有（页面码 `page:ops` 由它声明），而这份清单里
有供应商的字段名与中文标签 —— 公共层不该认识供应商（架构守卫会拦），
业务模块之间又不许互相 import，所以清单只能放在运维页所属的模块里。
白名单的两个 key 只是字符串声明，不需要 import image / library。

读写机制在 `infra/runtime_settings`（加解密、revision CAS、快照解析），
本模块只负责「哪些键能改、怎么校验、怎么脱敏」。加密 KV 里不含任何供应商名，
所以它可以放在框架层。

## 清单从哪来

- 白名单两项固定声明（安全防线，归 image / library，文案必须精确）；
- 混剪范围限制六项固定声明（键名与默认值在同一份声明里，见下）；
- 供应商接入项**从已登记的 `DriverSettings` 自动发现** —— 新增供应商只要按约定
  声明 `api_key` / `base_url`，运维页就自动出现，不需要记得来改这里。
- 积分换算比例项（`计费`）**按声明按积分计费的驱动名派生**：
  键名规则与 `infra.billing.rates` 读的一致，公共代码里不出现任何供应商名。
  按金额计费或免费的驱动不生成这一项 —— 它们永远不读比例，摆出来只会误导。

## 混剪范围限制为什么在这里声明

范围限制的**读取入口**是 `modules.mixcut.scope_config`（候选池解析、文件夹深度
校验、筛选器默认值都从那里拿）。但「哪些键能改、标签、校验」必须写在 OPS 页
所属模块里 —— 业务模块之间不许互相 import，而本清单是 import 期常量，也不能等
别的模块启动后再 bind。所以键名与默认值在两处各有一份，由
`tests/test_mixcut_scope_config.py` 的守卫钉死（键名 / 默认值 / 上下限不一致就红）。
新增范围键要同时改两处，仍然是一次发版动作。

「哪些配置能在页面上改」只有这一处来源：前端展示、写入键校验、脱敏规则都读它。
少一处就会漂移 —— 要么页面摆了改不动的控件，要么接口收了不该收的键。

## 写入语义

- **只改声明过的键**，其它键原样保留（`runtime_settings` 是键值表，没有「整份文件」）；
- 单事务写：加密 upsert + revision 自增（`store.write`），CAS 冲突整笔重试；
- 写完立刻刷新本地 resolver，保存的这个副本下一次读就是新值，不必重启；
  其它副本靠 revision 轮询（约 1~2 秒）收敛；
- 审计只记「哪个键变了」，**不记值**（密钥写进审计表就收不回来）。

空值语义：必填项拒绝空值；可选非密钥置空 = 删除该行（回落默认值）；
密钥留空 = 不改。

## 环境变量优先级与只读项

优先级是 `os.environ > 数据库 > 默认值`（`resolver.effective` 里环境变量
实时读取）。若某个键由进程环境变量注入（容器 secrets / systemd Environment），
改库**不会生效**。这类项在清单里标 `source=environment`、`editable=False`，
页面明说原因，而不是让用户改完一片绿、下次请求还是旧值。

## 密钥脱敏

密钥字段的**明文不出现在出参**，只给「是否已配」与哈希指纹（前 8 位）。
指纹让运维能看出「换过key」，又不能反推原文。审计同理不记值。
"""

from __future__ import annotations

import hashlib
import math
import os
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

from sqlalchemy.ext.asyncio import AsyncSession

from core.logging import get_logger
from infra.billing.rates import RATE_KEY_PREFIX
from infra.http import validate_public_url
from infra.runtime_settings import store
from infra.runtime_settings.resolve import ConfigUnavailable, get_resolver

logger = get_logger(__name__)

#: 单值长度上限。白名单/URL 都不会超；挡住误粘贴整段文本把库里的值撑坏。
_MAX_VALUE_LEN = 2048
#: 域名白名单单项：只认 host[:port]，不认带协议/路径的 URL（那是 SSRF 入口）。
_HOST_RE = re.compile(r"^(\*\.)?[A-Za-z0-9]([A-Za-z0-9.-]*[A-Za-z0-9])?(:\d{1,5})?$")
_URL_RE = re.compile(r"^https?://[^\s]+$", re.IGNORECASE)
#: 整数配置只认十进制正整数；`-1` / `+1` / `1_000` / `8.5` 一律拒绝。
_INTEGER_RE = re.compile(r"[0-9]+")
#: 积分换算比例的上界 / 下界 / 归一化后的字符上限（下界见 `_validate_rate`）。
_MAX_RATE = Decimal("1000")
_MIN_RATE = Decimal("1e-9")
_MAX_RATE_TEXT_LEN = 24


def _validate_hosts(value: str) -> str:
    parts = [part.strip().lower() for part in value.replace(";", ",").split(",")]
    parts = [part for part in parts if part]
    if not parts:
        return ""
    bad = [part for part in parts if not _HOST_RE.match(part)]
    if bad:
        raise ValueError(
            "白名单只接受域名、*.域名 或 host:port（逗号分隔），不能带 http:// 或路径："
            + "、".join(bad)
        )
    return ",".join(parts)


def _validate_url(value: str) -> str:
    value = value.strip()
    if value and not _URL_RE.match(value):
        raise ValueError("地址必须是 http:// 或 https:// 开头的完整 URL")
    return value


def _validate_base_url(value: str) -> str:
    """供应商网关地址：协议对**还不够**，host 也不能指向内网。

    这个地址会被**带着 API Key** 去请求上游。写成 `http://169.254.169.254/` 时，
    密钥就发给了云厂商的元数据接口；写成 `http://10.0.0.5/` 时，密钥发给了内网
    某台机器 —— 「配置写错」就此变成「密钥外泄」。

    口径与出网校验一致（`infra.http.validate_public_url`）：字面量地址按公网判定，
    内网域名按黑名单判定。**不解析 DNS** —— 域名解析到内网这里查不出来，那条要
    靠上游域名与网络策略兜。

    浏览器调试地址（`browser_url`）不受这条约束：本地 Chrome 的调试端口本来
    就是 `127.0.0.1`，挡住它等于把功能删了。
    """
    value = _validate_url(value)
    if not value:
        return value
    try:
        validate_public_url(value)
    except ValueError as exc:
        raise ValueError(f"地址不能指向内网或本机（{exc}）") from exc
    return value


def _validate_any(value: str) -> str:
    return value.strip()


def _int_bounds(lo: int, hi: int) -> Callable[[str], str]:
    """整数配置的校验器：区间由闭包给定，报错必须说明「合法范围是什么」。

    页面上的数字输入框不挡人：负数、零、`8.5`、`1e3` 都能敲进去。这里统一口径：
    只认十进制正整数（不认符号、小数、千分位），超出区间当场拒绝并说原因 ——
    静默夹到边界会让运维以为改成功了。
    """

    def validate(value: str) -> str:
        text = value.strip()
        if not text:
            raise ValueError(f"必须是 {lo}–{hi} 之间的整数，不能写成空值")
        if not _INTEGER_RE.fullmatch(text):
            raise ValueError(
                f"只能是 {lo}–{hi} 之间的整数（不能带负号、小数点或单位）：{text}"
            )
        number = int(text)
        if not lo <= number <= hi:
            raise ValueError(f"必须在 {lo}–{hi} 之间（当前 {number}）")
        return str(number)

    return validate


@dataclass(frozen=True, slots=True)
class ConfigField:
    """一个可在运维页编辑的配置项。"""

    key: str
    label: str
    group: str
    secret: bool
    validate: Callable[[str], str] = _validate_any
    hint: str = ""
    required: bool = False
    #: 可选非密钥项置空时，是否当作**合法空值**存库（而不是删行回落默认）。
    #: 目前只有 GENERATION_THROTTLE_DELAYS 用：留空 = 不排队直接失败是有效取值。
    allow_empty: bool = False
    #: 前端控件类型：文本输入 / 布尔开关 / 整数输入。布尔项的值统一存 `true`/`false`。
    input_type: str = "text"
    #: 没有数据库行、也没有环境变量时生效的值。页面要能展示「默认值是多少」，
    #: 否则用户取消改动后看不出会回到哪。空串 = 这一项没有默认值。
    default: str = ""
    #: 整数项的合法区间；前端据此在提交前拦住非法值，后端用同一对边界校验。
    minimum: int | None = None
    maximum: int | None = None
    #: select 项的可选值 (value, label)；互斥选项由它定义
    choices: tuple[tuple[str, str], ...] = ()


# 白名单是安全防线，不是某个供应商的接入参数：文案固定、必填、host 校验。
# 不写进「供应商自动发现」里，是因为它们归 image / library 模块，
# 而运维页不该 import 业务模块（跨模块 import 被架构守卫禁止）。
def _validate_bool(value: str) -> str:
    """布尔开关统一写成 `true` / `false`，避免 `1`/`yes` 混进 .env。"""
    normalized = value.strip().lower()
    if normalized in ("1", "true", "yes", "on"):
        return "true"
    if normalized in ("0", "false", "no", "off"):
        return "false"
    raise ValueError("只接受 true / false")


def _validate_rate(value: str) -> str:
    """积分 → 人民币比例：正十进制；留空表示不换算（删除该行）。

    `rates.credit_rate` 把 0 与非法值一律当「未知」，所以这里对 0 直接拒绝
    （提示文案里另有说明）。`is_finite()` 必须排在比较之前：`Decimal("NaN") <= 0`
    本身就会抛 `InvalidOperation`，而那是 `ArithmeticError`，不是 `ValueError`。

    下界不是洁癖：`1e-1000000` 是正的有限十进制，能过「> 0」，但下面要把它展开成
    普通定点字符串存进 `runtime_settings` —— 那是一百多万字符，每个副本解密一遍。
    `Decimal()` 的指数因此必须被下界先截住（比较是精确的，不展开位数）。
    """
    text = value.strip()
    if not text:
        return ""
    try:
        rate = Decimal(text)
    except InvalidOperation as exc:
        raise ValueError("积分换算比例必须是十进制数，例如 0.05") from exc
    if not rate.is_finite() or rate <= 0 or rate > _MAX_RATE:
        raise ValueError(f"积分换算比例必须大于 0 且不超过 {_MAX_RATE}")
    if rate < _MIN_RATE:
        # 文案写普通小数：`_MIN_RATE` 直接格式化是科学计数法（1E-9），对运维不好读。
        raise ValueError("积分换算比例必须不小于 0.000000001（即 1e-9），例如 0.05")
    # `normalize()` 按上下文精度（28 位有效数字）收敛，长度已基本有界；
    # 这条长度兜底防的是「日后有人调低下界」时同样的撑库问题。
    normalized = format(rate.normalize(), "f")
    if len(normalized) > _MAX_RATE_TEXT_LEN:
        raise ValueError(
            f"积分换算比例精度过高（最多 {_MAX_RATE_TEXT_LEN} 个字符），例如 0.05"
        )
    return normalized


_GENERATION_GROUP = "生成编排"


def _validate_poll_interval(value: str) -> str:
    """轮询间隔兜底：正数秒（可带小数），上限 3600。"""
    text = value.strip()
    if not text:
        raise ValueError("轮询间隔不能为空（默认 10 秒）")
    try:
        number = float(text)
    except ValueError as exc:
        raise ValueError("轮询间隔必须是数字（秒），例如 10 或 2.5") from exc
    if not math.isfinite(number) or number < 0.1 or number > 3600:
        raise ValueError("轮询间隔必须在 0.1–3600 秒之间")
    return str(int(number)) if number.is_integer() else format(number, "g")


def _validate_throttle_delays(value: str) -> str:
    """限流重投等待表：逗号分隔的正数秒；留空 = 不排队、直接失败。"""
    text = value.strip()
    if not text:
        return ""
    delays: list[str] = []
    for part in text.replace("；", ",").replace(";", ",").split(","):
        item = part.strip()
        if not item:
            continue
        try:
            number = float(item)
        except ValueError as exc:
            raise ValueError("限流重投等待表只能填逗号分隔的秒数，例如 10,20,30") from exc
        if not math.isfinite(number) or number <= 0 or number > 3600:
            raise ValueError("限流重投等待表的每一项都必须大于 0 且不超过 3600 秒")
        delays.append(str(int(number)) if number.is_integer() else format(number, "g"))
    return ",".join(delays)


# 生成编排的六个运行时参数（原先只在 .env 里，改一次要发版重启）。
# 键名与 core.config.Settings 的环境变量一一对应，写入后由
# infra.runtime_settings.generation_overlay 应用到 Settings 单例（热生效）。
_GENERATION_FIELDS: tuple[ConfigField, ...] = (
    ConfigField(
        "GENERATION_TIMEOUT_SEC",
        "生成超时（秒）",
        _GENERATION_GROUP,
        secret=False,
        validate=_int_bounds(30, 86400),
        hint=(
            "单条生成任务的墙钟超时预算，按本轮起点算；超过即判「生成超时」并给出超时文案"
            "（默认 3600 = 1 小时）"
        ),
        input_type="integer",
        default="3600",
        minimum=30,
        maximum=86400,
    ),
    ConfigField(
        "GENERATION_POLL_INTERVAL_SEC",
        "轮询间隔兜底（秒）",
        _GENERATION_GROUP,
        secret=False,
        validate=_validate_poll_interval,
        hint=(
            "全局兜底间隔；实际节奏取「全局 + 业务链路声明 + 驱动声明」里最慢的那个"
            "（部分驱动会声明自己的节奏，如 5 秒）。默认 10 秒 ≈ 一小时 360 次轮询"
        ),
        default="10",
    ),
    ConfigField(
        "GENERATION_MAX_POLLS",
        "轮询次数上限",
        _GENERATION_GROUP,
        secret=False,
        validate=_int_bounds(1, 100000),
        hint=(
            "本次进程内的轮询次数上限（重启归零）；实际生效 = min(本值, 生成超时 ÷ 实际间隔)，"
            "到顶按「轮询次数判据」判超时。需与超时/间隔匹配：次数 × 间隔 ≥ 超时 × 0.8"
        ),
        input_type="integer",
        default="400",
        minimum=1,
        maximum=100000,
    ),
    ConfigField(
        "GENERATION_MAX_WALL_CLOCK_SEC",
        "排队顺延硬上限（秒）",
        _GENERATION_GROUP,
        secret=False,
        validate=_int_bounds(60, 604800),
        hint=(
            "上游一直回「排队中」时墙钟起点会顺延，但按建单时间最多顺延到这里"
            "（默认 10800 = 3 小时）"
        ),
        input_type="integer",
        default="10800",
        minimum=60,
        maximum=604800,
    ),
    ConfigField(
        "GENERATION_PERSIST_TIMEOUT_SEC",
        "产物落盘超时（秒）",
        _GENERATION_GROUP,
        secret=False,
        validate=_int_bounds(10, 3600),
        hint=(
            "轮询到成功态后下载成片/成图并入库的独立预算（默认 300 秒）；"
            "也计入轮询 job 的硬超时"
        ),
        input_type="integer",
        default="300",
        minimum=10,
        maximum=3600,
    ),
    ConfigField(
        "GENERATION_THROTTLE_DELAYS",
        "限流重投等待表（秒）",
        _GENERATION_GROUP,
        secret=False,
        validate=_validate_throttle_delays,
        hint=(
            "上游限流/账号忙时重新排队提交的等待序列（逗号分隔，"
            "默认 10,20,30,60,90,120,180,240 ≈ 12.5 分钟）；留空 = 不排队直接失败"
        ),
        allow_empty=True,
        default="10,20,30,60,90,120,180,240",
    ),
)


_ALLOWLIST_FIELDS: tuple[ConfigField, ...] = (
    ConfigField(
        "IMAGE_ASSET_ALLOWED_HOSTS",
        "成图 CDN 白名单",
        "白名单",
        secret=False,
        validate=_validate_hosts,
        required=True,
        hint=(
            "成图地址只允许这些域名（逗号分隔，支持 *.域名 后缀通配）；"
            "缺域名会让任务成功但存不进封面"
        ),
    ),
    ConfigField(
        "LIBRARY_INGEST_ALLOWED_HOSTS",
        "素材入库来源白名单",
        "白名单",
        secret=False,
        validate=_validate_hosts,
        required=True,
        hint=(
            "从外部链接入库时允许下载的域名（逗号分隔，支持 *.域名 后缀通配）；"
            "缺域名会让成片进不了草稿箱"
        ),
    ),
)

# AI 工作台：全局配置（运维面板）。既用作跨服务器调接口的地址（/api/v1/...），
# 也用来拼「已封装，去工作台修改」的跳转链接；只做协议校验（允许局域网 / http 地址）。
_WORKBENCH_GROUP = "工作台"
_WORKBENCH_FIELDS: tuple[ConfigField, ...] = (
    ConfigField(
        "WORKBENCH_BASE_URL",
        "AI 工作台地址",
        _WORKBENCH_GROUP,
        secret=False,
        validate=_validate_url,
        hint="AI 工作台服务的根地址（如 http://8.148.228.101:8080）；"
        "封装模板调它下面的 /api/v1 接口，「去工作台修改」链接也按它拼",
    ),
)

# 混剪范围限制：键名 / 默认值 / 区间必须与 `modules.mixcut.scope_config` 一致
# （守卫在 `tests/test_mixcut_scope_config.py`）。这里是**唯一**的校验口径：
# 访问器只做容错回读，不做第二套规则。
_MIXCUT_GROUP = "混剪"
_INT_SLOT = _int_bounds(1, 1_000_000)
_DURATION_SLOT = _int_bounds(1, 3600)
_DEPTH_SLOT = _int_bounds(1, 32)

_MIXCUT_FIELDS: tuple[ConfigField, ...] = (
    ConfigField(
        "MIXCUT_SCOPE_MAX_POOL",
        "单段候选池上限",
        _MIXCUT_GROUP,
        secret=False,
        validate=_INT_SLOT,
        hint="一段候选池去重后最多多少条素材；超出时下单会被拒绝并提示收窄范围",
        input_type="integer",
        default="5000",
        minimum=1,
        maximum=1_000_000,
    ),
    ConfigField(
        "MIXCUT_SCOPE_MAX_MANUAL",
        "手动补充 / 取消上限",
        _MIXCUT_GROUP,
        secret=False,
        validate=_INT_SLOT,
        hint="每段手动补充与手动取消各自最多多少条原片",
        input_type="integer",
        default="500",
        minimum=1,
        maximum=1_000_000,
    ),
    ConfigField(
        "MIXCUT_ASSET_MAX_DURATION_SEC",
        "单段素材最长时长（秒）",
        _MIXCUT_GROUP,
        secret=False,
        validate=_DURATION_SLOT,
        hint="超过这个时长的素材不参与自动选材；按素材库已知时长判断，未知时长不拦截",
        input_type="integer",
        default="30",
        minimum=1,
        maximum=3600,
    ),
    ConfigField(
        "MIXCUT_CUT_MAX_DURATION_SEC",
        "单条成片最长时长（秒）",
        _MIXCUT_GROUP,
        secret=False,
        validate=_DURATION_SLOT,
        hint="一条成片选中素材的时长之和上限；凑不出时预估可出条数会减少",
        input_type="integer",
        default="90",
        minimum=1,
        maximum=3600,
    ),
    ConfigField(
        "MIXCUT_FOLDER_MAX_DEPTH",
        "文件夹最大深度",
        _MIXCUT_GROUP,
        secret=False,
        validate=_DEPTH_SLOT,
        hint="产品下文件夹允许嵌套的层数；建目录或移动时超过会被拒绝",
        input_type="integer",
        default="8",
        minimum=1,
        maximum=32,
    ),
    ConfigField(
        "MIXCUT_FOLDER_INCLUDE_DESCENDANTS",
        "文件夹筛选默认含子树",
        _MIXCUT_GROUP,
        secret=False,
        validate=_validate_bool,
        hint="段范围选择器里勾选文件夹时默认是否连带子孙目录",
        input_type="boolean",
        default="true",
    ),
)

# 有米云采集：CDP 浏览器地址、Chrome 路径与自动登录账号密码。
_YOUMI_GROUP = "有米云"
_YOUMI_FIELDS: tuple[ConfigField, ...] = (
    ConfigField(
        "YOUMI_CDP_URL",
        "浏览器调试地址",
        _YOUMI_GROUP,
        secret=False,
        validate=_validate_url,
        hint="采集 Chrome 的 CDP 地址，默认 http://127.0.0.1:9421；浏览器被关闭时会自动重启",
        default="http://127.0.0.1:9421",
    ),
    ConfigField(
        "YOUMI_CHROME_PATH",
        "Chrome 可执行文件",
        _YOUMI_GROUP,
        secret=False,
        validate=_validate_any,
        hint="浏览器意外关闭时用这个路径重新启动（默认标准安装路径）",
        default=r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    ),
    ConfigField(
        "YOUMI_ACCOUNT",
        "有米云账号",
        _YOUMI_GROUP,
        secret=False,
        validate=_validate_any,
        hint="有米有数登录账号（手机号或邮箱），用于登录态过期后自动登录",
    ),
    ConfigField(
        "YOUMI_PASSWORD",
        "有米云密码",
        _YOUMI_GROUP,
        secret=True,
        validate=_validate_any,
        hint="填写新值覆盖；留空表示不改。用于登录态过期后自动登录",
    ),
)

_BROWSER_LOGIN_GROUP = "浏览器登录"
_FEISHU_GROUP = "飞书通知"


def _validate_login_mode(value: str) -> str:
    normalized = value.strip().lower()
    if normalized not in {"qr", "sms"}:
        raise ValueError("登录方式只能是 qr（微信扫码）或 sms（手机号+验证码）")
    return normalized


def _validate_phone(value: str) -> str:
    text = value.strip()
    if not text:
        return ""
    if not re.fullmatch(r"1[3-9]\d{9}", text):
        raise ValueError("手机号需为 11 位大陆手机号")
    return text


def _validate_receive_id_type(value: str) -> str:
    normalized = value.strip().lower() or "open_id"
    if normalized not in {"open_id", "chat_id"}:
        raise ValueError("只接受 open_id（发给个人）或 chat_id（发到群）")
    return normalized


_LOGIN_MODE_CHOICES: tuple[tuple[str, str], ...] = (
    ("qr", "二维码"),
    ("sms", "手机号 + 验证码"),
)


def _auto_login_field(port: str) -> tuple[ConfigField, ...]:
    group = _BROWSER_LOGIN_GROUP
    return (
        ConfigField(
            f"BROWSER_{port}_AUTO_LOGIN",
            f"{port} 自动登录",
            group,
            secret=False,
            validate=_validate_bool,
            hint="开启后每 5 分钟检查登录态，失效时自动发送二维码/验证码链接；"
            "关闭后定时检查不再触发登录、不再发飞书",
            input_type="boolean",
            default="false",
        ),
        ConfigField(
            f"BROWSER_{port}_LOGIN_MODE",
            f"{port} 登录方式",
            group,
            secret=False,
            validate=_validate_login_mode,
            hint="二选一：二维码（微信扫码）或手机号 + 验证码",
            input_type="select",
            default="qr",
            choices=_LOGIN_MODE_CHOICES,
        ),
        ConfigField(
            f"BROWSER_{port}_PHONE",
            f"{port} 手机号",
            group,
            secret=False,
            validate=_validate_phone,
            hint="仅选择「手机号 + 验证码」时必填；选二维码可留空",
        ),
    )


_BROWSER_LOGIN_FIELDS: tuple[ConfigField, ...] = (
    *_auto_login_field("9411"),
    *_auto_login_field("9412"),
)

_FEISHU_FIELDS: tuple[ConfigField, ...] = (
    ConfigField(
        "FEISHU_APP_ID",
        "App ID",
        _FEISHU_GROUP,
        secret=False,
        validate=_validate_any,
        hint="飞书自建应用的 App ID，用于发送登录二维码与验证码链接",
    ),
    ConfigField(
        "FEISHU_APP_SECRET",
        "App Secret",
        _FEISHU_GROUP,
        secret=True,
        validate=_validate_any,
        hint="飞书自建应用的 App Secret；留空表示不改",
    ),
    ConfigField(
        "FEISHU_RECEIVE_ID",
        "接收人 / 群 ID",
        _FEISHU_GROUP,
        secret=False,
        validate=_validate_any,
        hint="登录通知发到哪：你的 open_id，或某个群 chat_id（类型见下一项）",
    ),
    ConfigField(
        "FEISHU_RECEIVE_ID_TYPE",
        "接收 ID 类型",
        _FEISHU_GROUP,
        secret=False,
        validate=_validate_receive_id_type,
        hint="open_id = 发给个人；chat_id = 发到群",
        default="open_id",
    ),
)

# 功能开关：按字段名后缀自动发现（不含供应商名），标签从后缀映射。
_FEATURE_FIELDS: tuple[tuple[str, str, str], ...] = (
    (
        "free_queue_enabled",
        "免费队列",
        "关闭后只保留积分队列；修改后模型选项与提交校验立即生效",
    ),
)
_FEATURE_GROUP = "功能开关"

# 供应商侧只暴露「接入类」字段：密钥、网关地址、浏览器账号地址。
# 超时、并发、模型名等是调优参数，不进运维页（页面越精简越不会被误改）。
_CONNECTION_FIELD_PARTS = ("api_key", "base_url", "browser_url")
_SECRET_FIELD_PARTS = ("api_key", "secret", "token", "password")

# 字段名 → 展示文案。按字段名匹配，不含任何供应商名（公共代码不认识供应商）。
_FIELD_LABELS: tuple[tuple[str, str, str], ...] = (
    ("api_key", "密钥", "填写新值覆盖；留空表示不改。明文不会显示，也不会写进审计"),
    (
        "base_url",
        "网关地址",
        "供应商 API 地址，必须是完整的公网 http(s) URL（不能指向内网或本机）",
    ),
    # 前缀区分「免费 / 积分」两个池子：`credits_browser_urls` 也含 `browser_urls`，
    # 按字段名做「最长匹配」（见 _discover_vendor_fields），不再靠元组顺序抢先命中。
    (
        "credits_browser_urls",
        "积分队列账号池",
        "积分队列的浏览器调试地址池，逗号分隔；换账号不必重启",
    ),
    (
        "browser_urls",
        "免费队列账号池",
        "免费队列的浏览器调试地址池，逗号分隔；换账号不必重启",
    ),
    (
        "credits_browser_url",
        "积分队列账号",
        "积分队列使用的浏览器调试地址；开启积分队列时必填",
    ),
    (
        "browser_url",
        "兜底队列账号",
        "账号池为空时使用的浏览器调试地址；代码默认 http://127.0.0.1:9226",
    ),
)


def _discover_vendor_fields() -> tuple[ConfigField, ...]:
    """从已登记的 `DriverSettings` 自动派生供应商接入项。

    这正是「新增供应商不用改公共文件」的既有模式：驱动一 import，它的
    Settings 就登记进 `infra.driver_config`，这里按字段名筛出接入类参数。
    新增供应商只要按约定声明 `api_key` / `base_url`，运维页就自动出现对应项
    —— 不需要记得来改这份清单。

    白名单 Settings（image / library）不带这些字段名，不会被误收进来。
    `LLM` 前缀整体跳过：具名供应商由 LLM 配置页管理（`LLM_<NAME>_*`），
    这里只会发现旧的 `LLM_BASE_URL` / `LLM_API_KEY`（默认供应商已废弃），
    摆在运维页只会让人以为 LLM 没配。
    """
    import importlib
    import pkgutil

    from infra.driver_config import import_all_driver_settings

    drivers_package = importlib.import_module("modules.model_driver.drivers")
    driver_modules = tuple(
        f"{drivers_package.__name__}.{name}"
        for _, name, _ in pkgutil.iter_modules(drivers_package.__path__)
        if not name.startswith("_")
    )
    classes = import_all_driver_settings(extra_modules=driver_modules)

    found: dict[str, ConfigField] = {}
    for cls in classes:
        prefix = str(cls.model_config.get("env_prefix") or "").upper()
        if prefix.rstrip("_") == "LLM":
            continue
        for name in cls.model_fields:
            lower = name.lower()
            feature = next(
                (item for item in _FEATURE_FIELDS if lower.endswith(item[0])),
                None,
            )
            if feature is not None:
                key = f"{prefix}{name.upper()}"
                _, label_extra, hint = feature
                found[key] = ConfigField(
                    key=key,
                    label=f"{prefix.rstrip('_')} {label_extra}",
                    group=_FEATURE_GROUP,
                    secret=False,
                    validate=_validate_bool,
                    hint=hint,
                    input_type="boolean",
                )
                continue
            kind = next(
                (k for k in _CONNECTION_FIELD_PARTS if k in lower),
                None,
            )
            if kind is None:
                continue
            key = f"{prefix}{name.upper()}"
            # 取**最长**命中的字段名：`credits_browser_urls` 同时包含
            # `credits_browser_url` 与 `browser_urls`，按元组顺序取第一个会把
            # 积分池错标成免费池（两个「队列账号池」分不清）。
            best = max(
                (
                    (len(part), text, note)
                    for part, text, note in _FIELD_LABELS
                    if part in lower
                ),
                key=lambda item: item[0],
            )
            label_extra, hint = best[1], best[2]
            label = f"{prefix.rstrip('_')} {label_extra}"
            found[key] = ConfigField(
                key=key,
                label=label,
                group="供应商接入",
                secret=any(part in lower for part in _SECRET_FIELD_PARTS),
                # 网关地址要查 host（带密钥出网），浏览器调试地址只查协议
                # （本地 CDP 端口就是 127.0.0.1）。
                validate=(
                    _validate_base_url
                    if kind == "base_url"
                    else (_validate_url if "url" in lower else _validate_any)
                ),
                hint=hint,
            )
    return tuple(found[key] for key in sorted(found))


_BILLING_GROUP = "计费"


def _discover_billing_fields() -> tuple[ConfigField, ...]:
    """按声明「按积分计费」的已加载驱动派生换算比例项。

    比例归 `infra.billing.rates` 读，键名规则只有那一处来源：前缀直接取
    `RATE_KEY_PREFIX`，拼法与该模块的 `rate_key()` 一致（前缀 + 大写驱动名）。
    这里自己写一遍前缀就会漂移 —— 页面上填得下、计费侧永远读不到。
    import 放在函数里：驱动发现会触发路由注册，顶层导入会成环。
    """
    from modules.model_driver.registry import credit_billing_drivers

    fields: list[ConfigField] = []
    for name in credit_billing_drivers():
        key = f"{RATE_KEY_PREFIX}{name.upper()}"
        fields.append(
            ConfigField(
                key,
                f"{name} 积分换算（元/积分）",
                _BILLING_GROUP,
                secret=False,
                validate=_validate_rate,
                hint=(
                    "仅当该供应商按积分计费时需要；1 积分 = 该值人民币；"
                    "留空表示不换算（费用显示未知）；填 0 等同未配置，费用显示未知"
                ),
            )
        )
    return tuple(sorted(fields, key=lambda field: field.key))


#: 整份可编辑清单：白名单 + 混剪范围 + 供应商接入项 + 按驱动派生的积分换算比例。
#:
#: **首次访问时才构建**（见 `_build_fields`），运行期由模块级 `__getattr__`
#: 提供 —— `from ...runtime_config import FIELDS` 与 `runtime_config.FIELDS`
#: 都照常用。这里只写类型标注、不赋值，是为了让类型检查认得这个名字。
FIELDS: tuple[ConfigField, ...]


def _build_fields() -> tuple[ConfigField, ...]:
    """构建整份清单，并守住「key 不重复」。

    为什么不在 import 期直接算：积分比例项来自 `driver_summaries()`，那会触发
    驱动发现，发现完还要把驱动自报的端点挂到 `modules.model_driver.router` 上。
    而本模块正是被 `router` 顶层 import 的（它要用 `apply_updates` / `list_items`），
    于是 import 期算清单就会在「router 模块还没执行完、`router` 对象还不存在」时
    回头 import 它 —— 循环导入。清单改为首次使用时构建（进程内只构建一次），
    那时 `router` 早已加载完毕。
    """
    from core.product_modules import module_available

    fields = (
        _GENERATION_FIELDS
        + _ALLOWLIST_FIELDS
        + _WORKBENCH_FIELDS
        + (_MIXCUT_FIELDS if module_available("mixcut") else ())
        + (_YOUMI_FIELDS if module_available("teardown") else ())
        + _BROWSER_LOGIN_FIELDS
        + _FEISHU_FIELDS
        + _discover_vendor_fields()
        + _discover_billing_fields()
    )
    by_key = {field.key: field for field in fields}
    if len(by_key) != len(fields):  # pragma: no cover - 声明写错时必须早炸
        raise RuntimeError("runtime_config.FIELDS 有重复 key")
    return fields


_FIELDS_CACHE: tuple[ConfigField, ...] | None = None
_FIELDS_BY_KEY_CACHE: dict[str, ConfigField] | None = None


def _fields() -> tuple[ConfigField, ...]:
    global _FIELDS_CACHE
    if _FIELDS_CACHE is None:
        _FIELDS_CACHE = _build_fields()
    return _FIELDS_CACHE


def _fields_by_key() -> dict[str, ConfigField]:
    global _FIELDS_BY_KEY_CACHE
    if _FIELDS_BY_KEY_CACHE is None:
        _FIELDS_BY_KEY_CACHE = {field.key: field for field in _fields()}
    return _FIELDS_BY_KEY_CACHE


def __getattr__(name: str) -> tuple[ConfigField, ...]:
    """PEP 562：清单惰性构建，名字对外仍是 `runtime_config.FIELDS`。"""
    if name == "FIELDS":
        return _fields()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


@dataclass(frozen=True, slots=True)
class ConfigItem:
    """出参中的一项，密钥的 `value` 恒为空。"""

    key: str
    label: str
    group: str
    secret: bool
    value: str
    configured: bool
    fingerprint: str
    masked: str
    source: str  # environment / database / default
    editable: bool
    hint: str
    required: bool
    input_type: str
    #: 没有数据库行、也没有环境变量时生效的值（空串 = 无默认值）
    default: str = ""
    #: 整数项的合法区间，页面据此在提交前拦住非法值
    minimum: int | None = None
    maximum: int | None = None
    #: 当前值不可用时的解释（空串 = 无需说明）。见 `_display_value`。
    warning: str = ""
    #: select 项的可选值 (value, label)
    choices: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True, slots=True)
class ConfigUpdate:
    """一次写入的结果。"""

    updated: tuple[str, ...]
    unchanged: tuple[str, ...]
    skipped: tuple[str, ...]


def _fingerprint(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()[:8]


#: 掩码保留的首尾位数。太短认不出是哪把 key，太长等于把 key 泄露一半。
_MASK_EDGE = 2


def _mask(value: str) -> str:
    """密钥的脱敏展示：前 4 + `***` + 后 4；短到不足以遮时全遮。"""
    if not value:
        return ""
    if len(value) <= 8:
        return "*" * len(value)
    return f"{value[:_MASK_EDGE]}***{value[-_MASK_EDGE:]}"


def _display_value(field: ConfigField, value: str, source: str) -> tuple[str, str]:
    """页面要展示的值 + 「当前值不可用」时的解释。

    `value` 必须是**运行时真的会用**的那个值：消费方（`modules.mixcut.
    scope_config`）对环境变量和手改的库值都先按同一套规则归一，非法时回落默认值。
    直接把原文透传会让页面说反话 —— `MIXCUT_FOLDER_INCLUDE_DESCENDANTS=yes`
    是校验器明确接受并归一成 `true` 的写法，页面却只认字面量 `true`，开关显示
    「关闭」而运行时是 true；`abc` 则连一句解释都没有（2026-12-04 评审 I1）。

    归一用字段自己的 `validate`，不引入第二套规则。失败时 `value` 回落默认值，
    原因原样带出（它已经写清了合法范围），页面照此显示。

    空值要分两种：`source == "default"` 是「没配」（布尔开关显示关闭、整数空白），
    而环境变量或库里**写成空串**是「配错了」—— 访问器对空串同样回落默认值，
    所以这里必须走一遍校验并给出说明，否则开关显示「关闭」、运行时却是开启
    （2026-12-04 复评 F1）。
    """
    if field.secret or field.input_type not in {"integer", "boolean", "select"}:
        return value, ""
    if not value and source == "default":
        # 没配的开关按「关闭」展示；下拉项显示默认项；整数项没有值就无可归一。
        if field.input_type == "boolean":
            return "false", ""
        if field.input_type == "select":
            return field.default or (field.choices[0][0] if field.choices else ""), ""
        return "", ""
    try:
        return field.validate(value), ""
    except ValueError as exc:
        where = "环境变量值" if source == "environment" else "数据库中的值"
        fallback = (
            f"按默认值 {field.default} 生效"
            if field.default
            else "这一项没有默认值，运行时取不到合法值"
        )
        return field.default, f"{where}非法（{exc}），运行时{fallback}"


def list_items() -> tuple[ConfigItem, ...]:
    """当前生效的配置清单（密钥只有掩码与指纹，没有完整明文）。

    读的是进程内快照（resolver），不会为每次 GET 打库：刷新由启动任务、
    写入后的显式 refresh 与周期轮询负责。
    """
    resolver = get_resolver()
    items: list[ConfigItem] = []
    for field in _fields():
        value, source = resolver.effective(field.key, field.default)
        value, warning = _display_value(field, value, source)
        items.append(
            ConfigItem(
                key=field.key,
                label=field.label,
                group=field.group,
                secret=field.secret,
                value="" if field.secret else value,
                configured=bool(value),
                fingerprint=_fingerprint(value) if field.secret and value else "",
                masked=_mask(value) if field.secret else "",
                source=source,
                editable=source != "environment",
                hint=field.hint,
                required=field.required,
                input_type=field.input_type,
                default=field.default,
                minimum=field.minimum,
                maximum=field.maximum,
                choices=field.choices,
                warning=warning,
            )
        )
    return tuple(items)


def _validate_value(field: ConfigField, value: str) -> str:
    if len(value) > _MAX_VALUE_LEN:
        raise ValueError(f"{field.label} 超过 {_MAX_VALUE_LEN} 字符")
    if any(ch in value for ch in ("\n", "\r", "\x00")):
        raise ValueError(f"{field.label} 不能包含换行或空字符")
    normalized = field.validate(value)
    # 必填项不接受空值。
    #
    # 白名单写成空 = 把它从「白名单」降级成黑名单兜底：host 校验还在，但只挡
    # 非公网 IP 字面量与明显的内网域名，不解析 DNS —— 防线看着还在，实际没了。
    # 页面上一项还标着「必填」，只有重启时的启动自检才会报，运维的人看不出问题。
    #
    # 密钥的空串另有含义（留空 = 不改），在 `apply_updates` 里提前跳过了，
    # 走不到这里；这里管的是「写一个空的白名单」。
    # 可选非密钥置空会先被当成「删除行」处理，同样走不到这里。
    if field.required and not normalized.strip():
        raise ValueError(f"{field.label} 是必填项，不能写成空值")
    return normalized


def validate_value(key: str, value: str) -> str:
    """导入命令复用页面同一套校验；未知键直接拒绝。"""
    field = _fields_by_key().get(key)
    if field is None:
        raise ValueError(f"不支持编辑的配置项：{key}")
    return _validate_value(field, value)


def validate_generation_budget(values: Mapping[str, str]) -> None:
    """轮询预算必须撑得住超时：与启动期 `Settings._guard_generation_budget` 同口径。

    运维页允许独立改超时 / 次数 / 间隔；不拦的话「超时改 1 小时、次数和间隔没跟上」
    会让测试中的「次数 × 间隔 ≥ 超时 × 0.8」失守 —— 墙钟判据还没到，任务先按
    「轮询次数判据」失败（或间隔太大，墙钟只够问两三次）。
    """
    def _num(key: str) -> float | None:
        text = str(values.get(key, "")).strip()
        if not text:
            return None
        try:
            return float(text)
        except ValueError:
            return None

    timeout = _num("GENERATION_TIMEOUT_SEC")
    interval = _num("GENERATION_POLL_INTERVAL_SEC")
    polls = _num("GENERATION_MAX_POLLS")
    if timeout is None or interval is None or polls is None or interval <= 0 or timeout <= 0:
        return
    budget = polls * interval
    if budget < timeout * 0.8:
        raise ValueError(
            f"轮询预算不足：GENERATION_MAX_POLLS({polls:g}) × "
            f"GENERATION_POLL_INTERVAL_SEC({interval:g}) = {budget:g} 秒，"
            f"撑不到 GENERATION_TIMEOUT_SEC={timeout:g} 秒（需 ≥ 超时 × 0.8）；"
            "请同时调大轮询次数/间隔，或调小超时"
        )
    affordable = int(timeout / interval)
    if affordable < 3:
        raise ValueError(
            f"轮询间隔过慢：GENERATION_TIMEOUT_SEC={timeout:g} 秒 按 "
            f"GENERATION_POLL_INTERVAL_SEC={interval:g} 只够问 {affordable} 次（至少 3 次）；"
            "请调小间隔，或调大超时"
        )


async def apply_updates(
    session: AsyncSession, values: dict[str, str], actor: str
) -> ConfigUpdate:
    """把改动写进 `runtime_settings`，返回哪些真改了、哪些没变、哪些被跳过。

    `values` 里未声明的键直接拒绝（由路由层转成 400），避免绕过清单写任意键。
    由进程环境变量提供的项跳过并说明 —— 写了也不生效，不能骗用户。
    值没变的不写库：revision 一涨，所有副本都要重读并解密一遍整表。
    """
    by_key = _fields_by_key()
    unknown = set(values) - set(by_key)
    if unknown:
        raise ValueError("不支持编辑的配置项：" + "、".join(sorted(unknown)))

    skipped: list[str] = []
    changes: dict[str, str] = {}
    removals: set[str] = set()
    secret_keys: set[str] = set()
    for key, raw in values.items():
        field = by_key[key]
        if key in os.environ:
            skipped.append(key)
            continue
        # 密钥空串 = 不改：页面上的密码框留空提交不能把现有密钥清掉
        if field.secret and not raw.strip():
            continue
        # 可选非密钥置空 = 删除行，回落默认值。判断放在校验之前：开关
        # （`true/false` 校验）与地址一样，清空是「用默认值」而不是格式错误。
        # `allow_empty` 的字段例外：空串本身就是有效值（如限流等待表留空 = 不排队）。
        if not field.required and not field.secret and not field.allow_empty and not raw.strip():
            removals.add(key)
            continue
        value = _validate_value(field, raw)
        if field.secret:
            secret_keys.add(key)
        changes[key] = value

# 比较基准是**生效值**（数据库 > 默认值），不是「库里有没有这一行」：
    # 把默认值原样填回来不算改动，revision 不该涨。
    current = {
        field.key: get_resolver().effective(field.key, field.default)[0]
        for field in _fields()
    }
    real = {key: value for key, value in changes.items() if current.get(key, "") != value}
    # 跨字段校验：登录方式与手机号互斥搭配——选短信方式必须有手机号。
    # 只在本次改动触及该端口的两个键时检查，避免挡住「只想关掉自动登录开关」的保存。
    candidate = dict(current)
    candidate.update(changes)
    for key in removals:
        candidate[key] = by_key[key].default
    # 跨字段校验：生成编排的三项互相约束（与启动期守卫同口径）——
    # 只在本次改动触及其中任一项时检查，避免挡住别的保存。
    if {"GENERATION_TIMEOUT_SEC", "GENERATION_POLL_INTERVAL_SEC", "GENERATION_MAX_POLLS"} & (
        set(changes) | removals
    ):
        validate_generation_budget(candidate)
    for port in ("9411", "9412"):
        touched = {f"BROWSER_{port}_LOGIN_MODE", f"BROWSER_{port}_PHONE"}
        if not (touched & (set(changes) | removals)):
            continue
        if candidate.get(f"BROWSER_{port}_LOGIN_MODE") == "sms" and not str(
            candidate.get(f"BROWSER_{port}_PHONE") or ""
        ).strip():
            raise ValueError(
                f"账号 {port} 选择「手机号 + 验证码」登录时必须填写手机号"
            )
    # 置空 = 删除覆盖行。只有库里真有这一行时才需要写：否则删一个不存在的键
    # 也会推高 revision，所有副本白重读一遍整表。
    stored_keys = set(get_resolver().values())
    real_removals = {key for key in removals if key in stored_keys}
    unchanged = tuple(
        key for key in changes if key not in real and key not in real_removals
    )
    if not real and not real_removals:
        return ConfigUpdate(updated=(), unchanged=unchanged, skipped=tuple(skipped))

    await store.write(
        session,
        real,
        secret_keys=secret_keys,
        actor=actor,
        removals=real_removals,
    )
    # 保存的这个副本立刻生效（其它副本靠 revision 轮询收敛）。
    #
    # 库已经写进去了，这里只是让本地快照跟上：从未加载成功过（启动时库还不可用）
    # 而这次读又失败时 `refresh` 会抛 `ConfigUnavailable`，说明快照读不到而不是
    # 写入失败 —— 把它变成 500 会让用户以为没保存、再点一次「保存」，而那一笔会
    # 因为「值没变」被当成 unchanged。交给下一轮轮询重试即可，其它异常照常上抛。
    try:
        await get_resolver().refresh(force=True)
    except ConfigUnavailable:
        logger.warning("运行时配置已写入，但本地快照刷新失败，将在下一轮轮询重试")
    return ConfigUpdate(
        updated=tuple([*real, *sorted(real_removals)]),
        unchanged=unchanged,
        skipped=tuple(skipped),
    )


__all__ = [
    "FIELDS",
    "ConfigField",
    "ConfigItem",
    "ConfigUpdate",
    "apply_updates",
    "list_items",
    "validate_generation_budget",
    "validate_value",
]

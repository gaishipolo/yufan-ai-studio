"""LibTV 执行器监督层：提交 / 轮询 / 下载都交给独立子进程与 Node 桥接层。

本模块由 `drivers/libtv.py` 的 Provider 调用，也通过 `core/ports/model_generation`
暴露给模板库（业务模块不许直接 import `modules/*`）。归档工作区的目录约定
由 `infra.archive` 与 `generic_inputs` 负责，这里只认 `run.json` 与执行回执。
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import subprocess
import sys
import threading
import time
import uuid
from contextlib import suppress
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import urlopen

import httpx
from pydantic import AliasChoices, BaseModel, Field, field_validator

from core.exceptions import BadRequest, UpstreamError
from core.logging import get_logger
from infra.archive import get_archive_storage, run_dir
from infra.driver_config import DriverSettings, driver_config
from modules.model_driver.kit.settings import vendor_settings
from modules.model_driver.libtv.state import (
    LIBTV_PROCESS_PROTOCOL,
    ExecutorResult,
    LibTVState,
)

logger = get_logger(__name__)
MODEL_ID = "libtv-wan3.0"
# 这些故障需要修复执行环境，再由「继续」恢复已有 task_id 的查询。
EXECUTOR_BLOCKED = frozenset(
    {
        "STALE_LOCK",
        "LOCK_CLEANUP_FAILED",
        "EXECUTOR_IO_FAILED",
        "EXECUTOR_CRASHED",
        "EXECUTOR_ENVIRONMENT_BLOCKED",
    }
)


class LibTvSettings(DriverSettings):
    """LibTV 驱动的参数。环境变量前缀 `LIBTV_`（键名与迁移前一致）。"""

    model_config = driver_config("LIBTV")

    # node 可执行文件：只有 LibTV 的执行器需要它（适配器是 .mjs，跑在 node 上）。
    # 以前它挂在全局配置里（`NODE_BINARY`，旧名 `LIBTV_NODE`）——那是把供应商
    # 参数塞进了公共配置层。现在归供应商自己，两个名字都继续生效，
    # 部署侧不用改 `.env`。
    node: str = Field(
        "node", validation_alias=AliasChoices("NODE_BINARY", "LIBTV_NODE")
    )

    @field_validator("node", mode="before")
    @classmethod
    def _empty_node_means_default(cls, v: object) -> object:
        """`NODE_BINARY=`（写成空）等同于没配。

        空串不是「走 PATH」而是「找不到可执行文件」：`shutil.which("")` 返回 None，
        自检会报 `PATH 里找不到 ''`，而配置看上去是配了。
        """
        if isinstance(v, str) and not v.strip():
            return "node"
        return v

    # 适配器从已登录的本地浏览器读 Cookie；显式下发，避免依赖 API 进程继承的环境变量。
    #
    # 单账号时代的键，**仍然有效**：既是「免费队列账号池」的默认值，也是所有
    # 没有绑定过账号的历史任务的回退账号。双账号部署请用下面两个键。
    browser_url: str = "http://127.0.0.1:9226"
    # 免费队列账号池，逗号分隔、按优先级排列。第一个是默认账号。
    # 免费队列不花积分，所以这里可以放额度快用完的账号；它掉线时才会往后取。
    browser_urls: str = ""
    # 积分队列专用账号。9411 的积分快用完了，积分加速（`billingMode=credits`）
    # 必须落到还有额度的那个账号上，所以**单独一个键**，不从账号池里挑：
    # 从池子里挑意味着「谁在线谁接单」，而积分只在这个账号上有。
    #
    # 单账号部署仍然用这个键；**两个号都有积分**时改用下面的 `credits_browser_urls`，
    # 此时这个键作为池子的兜底（池子为空时才看它）。
    credits_browser_url: str = ""
    # 积分账号池，逗号分隔。适合「多个账号都还有积分、想一起吃积分队列」的部署：
    # 新任务按「最久没被分到」的顺序轮流落到**在线**账号上，两个账号的上传/提交
    # 各有一把 `host-port` 锁（见 `process.account_lock_name`），所以能并行交接，
    # 出片能力约等于几个账号的上游队列相加。
    #
    # 两条边界：
    # - 池子里的账号**必须都已登录、都能付积分**。掉线（CDP 连不上）会被跳过，但
    #   **登录态与余额不在这里判断**：探一次登录态要起一个 node 子进程，而选号发生在
    #   每一次上传/提交之前。没登录的号会被分到任务，然后在 login 阶段失败。
    # - 已经绑定过账号的任务不重挑（`run.json::browser_url`），所以中途改池子
    #   只影响还没上传的新任务。
    credits_browser_urls: str = ""

    #: 免费队列开关。下线后：模型 schema 只留 `credits`，提交侧拒绝 `free`。
    #: 在运维页改完，提交校验下次请求即生效；模型 schema 在 import 时生成，需重启后端。
    free_queue_enabled: bool = False


# 配置热生效（D3）：缓存键是「运行时配置 revision + 环境变量快照」——经配置
# 写入接口改的值下一次请求就进新实例；**手改 `.env` 不再热生效**（没有写入端推进
# revision，快照不变），那类改动要重启或经配置接口写一次落库。
#
# 对 libtv 尤其实际：`browser_urls` 是**免费队列账号池**、`credits_browser_url`
# 是**积分账号**。账号掉线要换账号时，经配置接口改完就能立刻生效，不必重启服务 ——
# 而「换账号」正是为了绕开 `EXECUTOR_BUSY`（排队信号）卡住的情况。
#: `NODE_BINARY` 也纳进快照：它是 node 的旧名（别名），改它要能立刻生效，
#: 而它不带 `LIBTV_` 前缀，只按前缀扫环境变量会漏掉。
get_libtv_settings = vendor_settings(LibTvSettings, env_prefix=("LIBTV", "NODE_BINARY"))


def free_queue_enabled() -> bool:
    """免费队列是否开放（运维开关 `LIBTV_FREE_QUEUE_ENABLED`，运维页改完即生效）。"""
    return get_libtv_settings().free_queue_enabled


def _normalize_url(value: str) -> str:
    """去掉空白与结尾斜杠：`http://127.0.0.1:9411/` 与 `...:9411` 是同一个账号。"""
    return value.strip().rstrip("/")


def account_urls() -> tuple[str, ...]:
    """免费队列可用的账号，按配置顺序去重。

    没配 `LIBTV_BROWSER_URLS` 时退回单账号时代的行为（只有 `LIBTV_BROWSER_URL`），
    老部署一行都不用改。
    """
    settings = get_libtv_settings()
    raw = settings.browser_urls.replace(";", ",").replace("\n", ",")
    urls = [_normalize_url(item) for item in raw.split(",") if item.strip()]
    if not urls:
        urls = [_normalize_url(settings.browser_url)]
    return tuple(dict.fromkeys(urls))


def configured_browser_urls() -> tuple[str, ...]:
    """显式配置的免费队列账号池（不含 `browser_url` 兜底）。

    与 `account_urls()` 的区别：那个在没配池子时会回退到 `browser_url`（默认
    9226），用于选号兜底；这里只回消费者真正在配置里写过的地址——展示账号状态
    时不能把一个没在用的兜底账号也列出来。
    """
    settings = get_libtv_settings()
    raw = str(settings.browser_urls or "").replace(";", ",").replace("\n", ",")
    urls = [_normalize_url(item) for item in raw.split(",") if item.strip()]
    return tuple(dict.fromkeys(urls))


def credit_account_urls() -> tuple[str, ...]:
    """积分队列可用的账号，按配置顺序去重。

    `LIBTV_CREDITS_BROWSER_URLS` 是多账号写法（两个号都还有积分时用）；
    没配就退回 `LIBTV_CREDITS_BROWSER_URL` 这个单账号键，再没有就返回空元组，
    由调用方回退到默认账号。空串不会被当成「一个空账号」——`browser_online("")`
    恒为 False，混进来会让选号永远落到兜底分支。
    """
    settings = get_libtv_settings()
    raw = str(settings.credits_browser_urls or "")
    raw = raw.replace(";", ",").replace("\n", ",")
    urls = [_normalize_url(item) for item in raw.split(",") if item.strip()]
    if urls:
        return tuple(dict.fromkeys(urls))
    single = _normalize_url(settings.credits_browser_url)
    return (single,) if single else ()


def credit_account_url() -> str:
    """积分队列的**默认**账号（池子第一个）；没配就是空串，由调用方回退。

    池子里有多个账号时，这个函数只代表「第一个」，不代表「唯一」——
    查额度、展示状态用它够；给任务选号必须走 `select_browser`。
    """
    urls = credit_account_urls()
    return urls[0] if urls else ""


# CDP 探测的超时。这个值不能大：它挡在每一次上传/提交前面，
# 而浏览器就是在 127.0.0.1，半秒都连不上的端口就是没起来。
_PROBE_TIMEOUT_SEC = 2.0


def browser_online(url: str) -> bool:
    """这个 CDP 端口现在有没有浏览器在监听。

    只探测 loopback：这两个账号都是本机 Chrome，允许远端地址等于把
    「浏览器里已登录的 Cookie」交给任意主机，和适配器里
    `Only a loopback CDP endpoint is allowed` 是同一道门。
    """
    parsed = urlsplit(url)
    if parsed.scheme != "http" or parsed.hostname not in ("127.0.0.1", "localhost", "::1"):
        return False
    try:
        with urlopen(f"{url}/json/version", timeout=_PROBE_TIMEOUT_SEC) as response:
            return response.status == 200
    except (OSError, ValueError):
        # 连不上 / 超时 / 端口上不是 CDP，全部当作「这个账号现在用不了」。
        return False


#: 积分账号池的轮转游标：`账号 -> 上次被分到的时间戳`（monotonic）。
#:
#: 为什么不按「在途条数」排序：在途数只存在于各任务的 `run.json` 里，要在选号
#: 这一步数它就得扫归档目录（可能是共享盘），而选号发生在**每一次上传/提交之前**，
#: 这个开销不值。同一个账号的上传/提交本来就有一把串行锁，所以「最久没被分到」
#: 已经足够把两个账号喂匀：轮到谁，谁的锁就是空的。
#:
#: 进程内状态：重启后从零开始，最多第一轮按配置顺序各分一次，没有正确性问题。
_credit_cursor: dict[str, float] = {}
_credit_cursor_lock = threading.Lock()


def _pick_credit_account(candidates: tuple[str, ...]) -> str:
    """从候选里挑最久没被分到的那个（同分按配置顺序）。

    `time.monotonic()` 而不是 `time.time()`：系统时间被校准往回跳时，
    用墙钟会让某个账号长时间「永远最旧」，任务全压到它一个号上。
    """
    now = time.monotonic()
    with _credit_cursor_lock:
        chosen = min(
            candidates,
            key=lambda url: (_credit_cursor.get(url, float("-inf")), candidates.index(url)),
        )
        _credit_cursor[chosen] = now
        # 池子改小以后旧账号的时间戳没必要留着，顺手清掉，避免字典无限长。
        for stale in tuple(_credit_cursor):
            if stale not in candidates:
                del _credit_cursor[stale]
    return chosen


def select_browser(billing_mode: str, *, has_task: bool) -> str:
    """按计费模式挑一个浏览器账号。

    规则顺序即优先级：

    1. **已经有上游 `task_id` 的任务不换号**。这时返回的是账号池第一位，
       也就是单账号时代唯一那个账号 —— 历史任务都是它提交的，换号后
       查询会得到「任务不存在」，而且看起来像上游把任务弄丢了。
    2. **积分队列走积分账号池**：池里只有一个账号时行为与从前完全一致
       （它掉线也照样返回它，让报错带上具体端口，而不是换到一个没配的号上）；
       有两个及以上时，先筛掉没在线的，再按「最久没被分到」轮流分配 ——
       多个账号都还有积分时，这样两个号才能一起吃积分队列，否则第二个号
       永远接不到单（9412 空转就是这么来的）。
    3. **免费队列按顺序取第一个在线的**：免费不花积分，优先用额度快用完的
       那个；它没起来才往后取。
    """
    pool = account_urls()
    primary = pool[0]
    if has_task:
        return primary
    if billing_mode == "credits":
        credits = credit_account_urls()
        if not credits:
            return primary
        if len(credits) == 1:
            return credits[0]
        online = tuple(url for url in credits if browser_online(url))
        # 全掉线时仍然按轮转返回一个真实端口：错误消息要能指着某个号去查。
        return _pick_credit_account(online or credits)
    for url in pool:
        if browser_online(url):
            return url
    # 全都没起来时仍然返回默认账号：真正的错误由适配器报
    # （`EXECUTOR_BROWSER_UNAVAILABLE`，消息里带着这个地址和启动方式），
    # 这里返回空串只会让那句提示丢掉它最需要的信息。
    return primary


async def submit_desubtitle(
    *, account: str, source: str, width: int, height: int, duration: float
) -> dict[str, object]:
    """提交一条去字幕任务，返回 `{"taskId": ..., "power": ...}`。

    走 `runtime/desubtitle.mjs` 而不是在 Python 里复刻：本地成片要先经
    `MediaUploader` 上传（含视频审核），那套分片/校验逻辑 vendor 里已经有了，
    再写一份 Python 版就是第二个会漂移的口径。
    """
    script = Path(__file__).parent / "runtime/desubtitle.mjs"
    payload = json.dumps(
        {
            "account": account,
            "source": source,
            "width": width,
            "height": height,
            "duration": duration,
        }
    )
    process: asyncio.subprocess.Process | None = None
    try:
        process = await asyncio.create_subprocess_exec(
            get_libtv_settings().node,
            str(script),
            payload,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, stderr = await asyncio.wait_for(process.communicate(), timeout=1500)
    except (TimeoutError, asyncio.CancelledError) as exc:
        if process is not None:
            if process.returncode is None:
                with suppress(ProcessLookupError):
                    process.kill()
            await process.communicate()
        if isinstance(exc, asyncio.CancelledError):
            raise
        raise UpstreamError("去字幕执行器超时，已停止子进程") from exc
    except OSError as exc:
        raise UpstreamError(f"去字幕执行器不可用：{exc}") from exc

    line = (stdout or b"").decode("utf-8", "replace").strip().splitlines()
    parsed: dict[str, object] = {}
    if line:
        try:
            parsed = json.loads(line[-1])
        except ValueError:
            parsed = {}
    if process.returncode != 0 or parsed.get("error"):
        detail = parsed.get("error") or (stderr or b"").decode("utf-8", "replace").strip()[-200:]
        # create 请求发出后的超时/无 task_id 或子进程异常退出未输出回执：
        # 归为 UpstreamError（502），让 GenerationRunner._possibly_delivered 保留 submit_attempts，
        # 避免自动重提导致重复扣费。
        if parsed.get("code") == "SUBMISSION_UNKNOWN" or not parsed:
            raise UpstreamError(f"去字幕提交结果未知：{detail}")
        raise BadRequest(f"去字幕未提交：{detail}")
    return parsed


def canvas_project_id(browser: str) -> str:
    """浏览器里**当前打开的画布** uuid（去字幕建任务要它，否则上游回 30001）。

    与桥接层 `currentCanvasProjectId()` 同一口径：读 CDP 的 `/json/list`，
    从 `?projectId=` 里取。取不到就返回空串，由调用方报一条能照做的错。
    """
    try:
        with httpx.Client(timeout=4.0) as client:
            tabs = client.get(f"{browser}/json/list").json()
    except (httpx.HTTPError, ValueError):
        return ""
    for tab in tabs if isinstance(tabs, list) else []:
        match = re.search(
            # 站点域名已从 liblib.tv 迁到 libtv.com，两个都认，别再只写旧域名。
            r"(?:liblib\.tv|libtv\.com)/canvas\?[^#]*projectId=([0-9a-f]{32})",
            str(tab.get("url") or ""), re.I
        )
        if match:
            return match.group(1)
    return ""


def browser_for(path: Path) -> str:
    """这个任务该用哪个浏览器账号。

    `run.json` 里的 `browser_url` 是**账号绑定**：桥接层在第一个阶段就把当时
    用的账号写进去，后续的上传/提交/查询/下载只读它。上游的 `task_id` 与上传
    素材都属于那个账号，中途换号 = 查到别人的任务或查不到任务。
    """
    try:
        meta = state(path)
    except Exception:  # noqa: BLE001 - 读不到档案时退回默认账号，别把阶段卡死在这里
        # run.json 缺失或不合法时，后面的桥接层会给出一条准确的错；
        # 这里如果直接抛，用户看到的是 `EXECUTOR_IO_FAILED`，
        # 和「档案没准备好」这件事对不上，排查方向会跑偏。
        logger.warning("LibTV 档案不可读，回退默认账号 path=%s", path)
        return account_urls()[0]
    pinned = _normalize_url(meta.browser_url or "")
    if pinned:
        return pinned
    return select_browser(meta.billing_mode or "free", has_task=bool(meta.task_id))


# 不能传给执行器的环境变量。原因很具体：宿主若从带 WorkBuddy 垫片的终端启动，
# `PYTHONPATH` 指向垫片目录，子进程会加载那里的 `sitecustomize`，把 `unlink` 换成
# 「进回收站 + 批量删除守卫」。执行器清理 `records/worker.lock` 时撞上守卫就退出，
# 任务被写成「LibTV 查询中断：safe-delete 安全守卫……」，而上游其实还在正常生成。
# 执行器不需要这些变量：导入路径由 venv 的 .pth 提供，node 也不需要额外的 --require。
_SHIM_ENV_KEYS = frozenset({"PYTHONPATH", "NODE_OPTIONS", "BASH_ENV"})
_SHIM_ENV_PREFIXES = ("CODEBUDDY_SAFE_DELETE",)


def supervisor_env() -> dict[str, str]:
    """执行器子进程的环境：继承宿主，但剥掉会改变删除语义的垫片变量。"""
    return {
        key: value
        for key, value in os.environ.items()
        if key.upper() not in _SHIM_ENV_KEYS and not key.upper().startswith(_SHIM_ENV_PREFIXES)
    }


class Pointer(BaseModel):
    path: str


class AdapterError(BaseModel):
    code: str
    stage: str
    # 适配器给的原始说明。**必须留着**：`LOGIN_REQUIRED` 既可能是「浏览器根本没连上」，
    # 也可能是「浏览器连着但没登录」，两者的下一动作完全不同，只有 detail 能分开。
    detail: str = ""


# CDP 连接层的失败特征（见 vendor 的 canvas-transport：先 GET /json/version，再连 ws）。
_BROWSER_DOWN_HINTS = (
    "fetch failed",
    "CDP discovery",
    "CDP connection",
    "Only a loopback",
    "Unexpected CDP",
)


def explain_login_failure(
    result: ExecutorResult, error: AdapterError | None, browser: str = ""
) -> ExecutorResult:
    """把登录阶段的粗码分成「浏览器没连上」与「浏览器里没登录」。

    适配器在两种情况下都写 `LOGIN_REQUIRED`（stage=login），但用户要做的事不同：
    前者去启动/重启执行器浏览器（`start-services.ps1 -WithBrowser`），后者才是登录。
    混成一个码的后果已经在生产上出现过：浏览器进程没起来，页面却提示「登录」，
    人去重登一个仍然有效的会话，真正停掉的浏览器一直没人管。

    `browser` 是**这个任务实际用的账号**（多账号部署下有 9411/9412 两个）。
    不传时退回默认账号：那句提示里的端口是「去哪儿排查」的唯一线索，
    报错的人必须看到出问题的是哪一个账号，而不是默认那一个。
    """
    if error is None or error.code != "LOGIN_REQUIRED":
        return result
    account = browser or account_urls()[0]
    detail = error.detail or error.code
    if any(hint in detail for hint in _BROWSER_DOWN_HINTS):
        # 文案跟着阶段走：upload 阶段还没花钱，说「不会重复计费」；查询/下载阶段
        # 任务已经在上游跑着，得说「恢复查询」而不是假装还没提交。
        if result.stage in ("poll", "download"):
            tail = "启动后会自动恢复查询，上游任务未取消"
        else:
            tail = (
                "在你自己终端运行 start-services.ps1 -WithBrowser 启动后点继续；"
                "尚未提交，不会重复计费"
            )
        return result.model_copy(
            update={
                "code": "EXECUTOR_BROWSER_UNAVAILABLE",
                "message": f"执行器浏览器未连接（CDP {account}，{detail}）。{tail}",
            }
        )
    return result.model_copy(
        update={
            "code": "EXECUTOR_LOGIN_REQUIRED",
            "message": f"账号 {account} 的浏览器里没有有效的 LibTV 登录，请在该浏览器登录后点继续",
        }
    )


def run_path(run_id: str) -> Path:
    """索引指针 → 运行工作区目录。

    档案在本地工作区、指针在归档存储，两边分开（见 `infra/archive/runs.py`）：
    执行器要真实目录，而列表/恢复只依赖指针。
    """
    if not re.fullmatch(r"[a-f0-9]{32}", run_id):
        raise BadRequest("调用标识无效")
    return run_dir(get_archive_storage(), run_id)


def state(path: Path) -> LibTVState:
    return LibTVState.model_validate(get_archive_storage().read(path / "run.json"))


def save_state(path: Path, meta: LibTVState) -> None:
    """把状态写回 `run.json`（人工解封 / 自动对账后继续提交都用它）。

    `mode="json"` 是必须的：`created_at` 是 datetime，直接写会变成 Python repr，
    桥接层 `load()` 读到就炸。
    """
    get_archive_storage().write(path / "run.json", meta.model_dump(mode="json"))


def read_result(path: Path) -> tuple[ExecutorResult, AdapterError | None]:
    storage = get_archive_storage()
    result = ExecutorResult.model_validate(storage.read(path))
    errorfile = path.parent / "executor-error.json"
    error = (
        AdapterError.model_validate(storage.read(errorfile)) if errorfile.exists() else None
    )
    return result, error


def environment_blocked(logfile: Path) -> bool:
    """只认本次监督日志的明确守卫标记，不向用户透出原始日志或推测普通崩溃原因。"""
    try:
        with logfile.open("rb") as stream:
            # 读取有界尾部，避免把大日志全量载入内存。
            stream.seek(0, os.SEEK_END)
            stream.seek(max(0, stream.tell() - 65536))
            return b"[safe-delete][SAFE_DELETE_BULK_CONFIRM_REQUIRED]" in stream.read(65536)
    except OSError:
        # 辅助诊断失败不能掩盖原有执行器故障。
        logger.warning("LibTV 监督日志不可读 log=%s", logfile)
        return False


async def execute_stage(
    run_id: str, stage: str, *, browser: str | None = None
) -> ExecutorResult:
    try:
        return await _execute_stage(run_id, stage, browser=browser)
    except OSError:
        logger.exception("LibTV 阶段文件访问或进程启动失败 run_id=%s stage=%s", run_id, stage)
        return ExecutorResult(
            code="EXECUTOR_IO_FAILED",
            stage=stage,
            message="执行器文件或进程不可用；请检查共享盘、文件权限和运行环境",
        )


async def _execute_stage(
    run_id: str, stage: str, *, browser: str | None = None
) -> ExecutorResult:
    path = await asyncio.to_thread(run_path, run_id)
    # 账号在**这一层**定：任务有可能被绑定到 9411/9412 中的某一个，
    # 而绑定关系存在档案里（`run.json::browser_url`），只有这里同时看得到档案与配置。
    # 调用方（`_submit_untracked`）已经为本轮选过号时必须沿用，**不能再选一次**：
    # 每调一次 `select_browser` 都会推进积分池的轮转游标（`_credit_cursor`）。
    # 一次提交选两次的后果是第一次选的号只拿去拼报错文案、实际上传落到另一个号，
    # 双账号形同虚设（2026-12-27 生产实测 5 天里 100% 落 9412、9411 闲置）。
    if not browser:
        browser = await asyncio.to_thread(browser_for, path)
    # 适配器目录由监督进程按仓库内位置计算，这里不再接收任何外部路径配置。
    resultfile = path / "records" / f"operation-{uuid.uuid4().hex}.json"
    # 参数走 stdin 的 JSON（带版本号），不再靠位置对齐：新增参数只要给默认值，
    # 启动方不必同步改一遍，也不会出现「读串位」这种错位到别的字段的故障。
    payload = json.dumps(
        {
            "version": LIBTV_PROCESS_PROTOCOL,
            "stage": stage,
            "run": str(path),
            "node": get_libtv_settings().node,
            "result": str(resultfile),
            # 账号也走参数包：监督进程要用它挑账号级串行锁，桥接层要用它连 CDP。
            # 只给环境变量不够——锁名与「连哪个浏览器」必须是同一个来源。
            "browser": browser,
        },
        ensure_ascii=False,
    ).encode("utf-8")
    logdir = path / "logs"
    await asyncio.to_thread(logdir.mkdir, parents=True, exist_ok=True)
    logfile = logdir / f"supervisor-{resultfile.stem}.log"
    with logfile.open("wb") as errors:
        process = await asyncio.to_thread(
            subprocess.Popen,
            [sys.executable, "-m", "modules.model_driver.libtv.process"],
            # A console Ctrl+C during API restart must not interrupt the durable
            # supervisor before it can write its receipt.
            creationflags=(subprocess.CREATE_NEW_PROCESS_GROUP if sys.platform == "win32" else 0),
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=errors,
            env={**supervisor_env(), "JS_REVERSE_BROWSER_URL": browser},
        )
        # 取消等待不杀监督进程；子进程继承日志句柄，可继续保存回执。
        # Windows 的 uvicorn reload 使用 Selector loop，不支持 asyncio 子进程 API。
        await asyncio.to_thread(process.communicate, payload)
    if process.returncode and await asyncio.to_thread(environment_blocked, logfile):
        logger.error(
            "LibTV 监督进程被安全守卫中断 run_id=%s stage=%s exit=%s log=%s",
            run_id,
            stage,
            process.returncode,
            logfile,
        )
        return ExecutorResult(
            code="EXECUTOR_ENVIRONMENT_BLOCKED",
            stage=stage,
            message=(
                "运行环境的 safe-delete 安全守卫阻止了执行器清理；"
                "请检查 API 服务运行环境及删除操作授权，处理后再继续；"
                f"诊断日志：logs/{logfile.name}"
            ),
        )
    if not resultfile.exists():
        logger.error(
            "LibTV 监督进程未返回回执 run_id=%s stage=%s exit=%s log=%s",
            run_id,
            stage,
            process.returncode,
            logfile,
        )
        return ExecutorResult(
            code="EXECUTOR_CRASHED",
            stage=stage,
            message=(
                f"监督进程未返回回执（退出码 {process.returncode}）；请检查 logs/{logfile.name}"
            ),
        )
    result, error = await asyncio.to_thread(read_result, resultfile)
    if result.code != "OK":
        logger.warning(
            "LibTV 阶段未完成 run_id=%s stage=%s code=%s detail=%s",
            run_id,
            stage,
            result.code,
            error.code if error is not None else None,
        )
        if error is not None and not result.message:
            # 只回一个码等于没说：`RELEASE_INVALID` 可能是清单不一致、桥接层参数
            # 不合法，也可能是某个 vendor 模块 import 失败，三者的下一动作完全不同。
            # 桥接层已经把这些写进 `records/executor-error.json` 的 detail（长凭证
            # 由它自己脱敏），这里必须原样带给用户，否则任务详情页只剩一个码。
            result.message = f"{error.code}：{error.detail}" if error.detail else error.code
        # 登录阶段的粗码在这里落脚：浏览器没连上 / 没登录，两种下一动作。
        result = explain_login_failure(result, error, browser)
        if result.code == "EXECUTOR_LOGIN_REQUIRED":
            # 任务侧兜底：检测到登录失效后异步拉起自动登录（二维码/接码链接发飞书）。
            from modules.model_driver.libtv import login as libtv_login

            libtv_login.schedule_login(browser)
    return result



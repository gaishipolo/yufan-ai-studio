"""应用工厂：所有装配都在这里，`main.py` 只引用它。

这样测试可以 `create_app()` 出独立实例，不依赖全局状态。

本文件**不应该因为新增业务功能而修改**：
- 业务模块 → `api/discovery.py` 自动发现
- 权限点     → 各模块在 `ModuleSpec.permissions` 声明
- job handler → 各模块 `@register_handler` 注册
- 基础设施   → `infra/loader.py` 按配置名动态加载
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from typing import TYPE_CHECKING

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from api.discovery import active_modules
from api.errors import UnhandledErrorMiddleware, register_exception_handlers
from api.media import router as media_router
from api.middleware import (
    DEFAULT_RATE_LIMIT_EXCLUDE,
    GlobalRateLimitMiddleware,
    RequestContextMiddleware,
)
from api.ops import build_ops_router
from api.remote_proxy import RemoteProxyMiddleware
from api.v1.router import build_v1_router
from core.config import get_settings
from core.logging import get_logger, setup_logging
from core.permissions import catalog
from core.scheduler import Scheduler, periodic_jobs
from core.security import shutdown_hash_pool
from db.session import dispose_engine
from infra import get_queue
from workers import Worker, handler_names

logger = get_logger(__name__)

#: 停机时留给调度器跑完当前一轮的宽限期（秒）。任务本身可能更长，
#: 到点仍未退出就强制取消——不可逆任务宁可留日志，也不能让进程永远关不掉。
_SCHEDULER_GRACE_SEC = 30.0

#: 仓库根（`api/src/app.py` → `api/src` → `api` → 仓库）。`WEB_DIST_DIR` 的相对
#: 路径按它解析：后端进程的 cwd 取决于怎么起的（`app serve` 是 `api/`），
#: 拿 cwd 当基准会让同一份 `.env` 在不同启动方式下指向不同目录。
_REPO_ROOT = Path(__file__).resolve().parents[2]

if TYPE_CHECKING:
    from api.module import ModuleSpec
    from infra.runtime_settings.resolve import RuntimeSettingsResolver

DESCRIPTION = """
雨范 AI 短视频工作台后端。

- 统一响应：`{code, message, data}`，`code=0` 为成功
- 字段命名：出入参均为 camelCase，与前端 TypeScript 类型一一对应
- 生成任务：提交与轮询走队列，业务侧只调用 `runner.dispatch()`
"""


async def _shutdown_step(name: str, action: Callable[[], Awaitable[None]]) -> None:
    """执行一步收尾，失败只记账不外抛。

    收尾步骤之间是**并列关系**：任何一步失败都不该让后面的步骤被跳过
    （跳过 `dispose_engine()` = 每次 `--reload` 漏一批连接池）。所以每步
    各自兜住，把异常变成一条 error 日志——停机过程没人盯着日志，但
    「端口没释放」「连接池泄漏」这类问题会被运维从日志里翻出来。
    """
    try:
        await action()
    except Exception:  # noqa: BLE001 - 收尾失败不能中断其它收尾
        logger.exception("收尾步骤失败：%s", name)


def load_extension_points() -> None:
    """导入期注册类扩展点（job handler 等）。

    模块被自动发现时会顺带 import，所以业务模块的 handler 无需在此登记；
    这里只加载框架自带的 handler。
    """
    # 审计写入端：core 只定义协议，具体落库在 db 层注册
    from db import audit_sink as _audit_sink  # noqa: F401

    # 自动备份：import 即注册 `@periodic("core.backup")`。
    # 同样不能靠 `app backup` 那条 CLI 路径——手敲命令 == 没有人跑 == 没有备份。
    from db import backup as _backup  # noqa: F401

    # outbox 投递：import 即注册 `@periodic("core.outbox")`。
    # 不能靠 `init_db()` 顺带加载——那只在非生产环境执行，生产用 Alembic 建表，
    # 结果是「事件写进去了，但永远没有投递器」这种只在生产出现的静默故障。
    from db import outbox as _outbox  # noqa: F401
    from generation import worker as _generation_worker  # noqa: F401

    # 计费端口实现：import 即注册（未注册时各读接口返回中性值）。
    from infra import billing as _billing  # noqa: F401

    # 选主租约存储：core 只声明窄协议（不反向 import infra），实现在这里接线。
    # `LEADER_ELECTOR=backend` 时 core 直接用这份实现；没接线就响亮失败，
    # 绝不静默退回 local 选主（多实例各跑一份不可逆删除）。
    from infra.archive import bind_core_lease_store

    bind_core_lease_store()


async def _bootstrap_dev_schema() -> None:
    """开发/测试环境的建表：按判据分流，只有一条建表路径。

    以前这里是 `await init_db()`，而 `init_db()` 无条件 `create_all`。后果是
    同一个库被两条路径同时管：ORM 抢先建出迁移链里还没有的表 →
    `alembic_version` 落后 → 之后 `alembic upgrade head` 在 `create_table`
    处撞 `DuplicateTableError`，整条迁移链卡死。本仓为此手工核对过 7 个
    迁移才把本机库对齐。

    现在按 `db.migrations.plan_schema_bootstrap()` 分三种情况：

    - 库里没有 `alembic_version`（从未被迁移管过）→ 按 ORM 建表；
    - 库归迁移管且落后 head → **跑迁移**（不是 create_all，那正是造偏差的动作）；
    - 库已在 head / 状态不明确 → 什么都不做。

    **迁移失败不阻断启动**：开发环境里迁移写错了还要改代码继续调，
    起不来的话连改都改不了。失败会记 error 日志，`app doctor` 也会报出来。
    """
    from db.migrations import apply_schema_bootstrap

    # 判据与实现在 `db/migrations.py`：`app init-db` 与 `app seed` 走同一份。
    await apply_schema_bootstrap(allow_migration_failure=True)


async def _load_runtime_config(resolver: RuntimeSettingsResolver) -> None:
    """启动期加载配置快照，失败时把原因翻译成「该跑哪条命令」。

    滚动上线时这两类失败几乎必然出现一次：新镜像先起、主密钥还没注入，或者
    迁移还没跑。原来这里只说「运行时配置加载失败：「运行时配置暂不可用」」——
    `ConfigUnavailable` 把真实原因藏进了 `__cause__`，现场只能去翻数据库连接，
    而真正要做的事是 `app config gen-key` / `alembic upgrade head`。

    仍是 `raise ... from exc`：链路上保留原始异常，日志里能看到完整 traceback。
    """
    from sqlalchemy.exc import OperationalError, ProgrammingError

    from infra.runtime_settings.crypto import SecretKeyMissing

    try:
        await resolver.refresh(force=True)
    except Exception as exc:  # noqa: BLE001
        cause = exc.__cause__ or exc
        if isinstance(cause, SecretKeyMissing):
            raise RuntimeError(
                "运行时配置加载失败：未配置 CONFIG_SECRET_KEY，密钥类配置无法解密。"
                "先用 `app config gen-key` 生成主密钥并注入所有副本，再启动"
            ) from exc
        if isinstance(cause, (OperationalError, ProgrammingError)):
            # 表不存在（sqlite 抛 OperationalError，PG 是 UndefinedTable/ProgrammingError）。
            # 开发环境本来会自动建表，走到这里的多是生产或「库里还是旧 schema」。
            raise RuntimeError(
                "运行时配置加载失败：runtime_settings 表读不出来"
                f"（{type(cause).__name__}: {cause}）。"
                "先跑 `alembic upgrade head` 建表 / 补迁移，再启动"
            ) from exc
        raise RuntimeError(
            f"运行时配置加载失败：{type(cause).__name__}: {cause}"
        ) from exc


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    setup_logging(settings.app_env, settings.debug)
    logger.info("启动 %s（env=%s）", settings.app_name, settings.app_env)

    load_extension_points()

    # ---- 顺序：建表 → 加载配置快照 → 配置断言 ----
    # 1. 建表 / 迁移（仅非生产）：resolver 要读 `runtime_settings` 表，第一次启动
    #    时那张表还不存在。
    # 2. resolver 加载快照：之后所有读配置的动作（守卫、启动恢复、驱动 getter）
    #    看的都必须是这一版。
    # 3. 配置断言：判据是**生效值**（env > DB > 默认），不是一份只看 .env 的
    #    `cls()`。配置的唯一读写口已经换成配置库，发布收尾会清掉 `.env` 里那些
    #    键 —— 断言排在加载之前的话，库里配好的必填项会被判成缺失，生产起不来。
    #
    # 断言仍然排在**任何业务副作用之前**（R13-03）：启动恢复、worker、调度器都在
    # 后面。以前它们在 lifespan 末尾，启动失败前已经跑完全部恢复（可能判死几条
    # 记录、发几条失败通知）、起完后 worker，而 `try: yield` 在那之后，`finally`
    # 根本进不去——worker 后台任务与 engine 都不会被回收。
    if settings.app_env != "prod":
        await _bootstrap_dev_schema()

    from infra.runtime_settings.resolve import get_resolver

    resolver = get_resolver()
    # 失败原因要说清楚（缺主密钥 / 表没建 / 解不开某一行），见 `_load_runtime_config`。
    await _load_runtime_config(resolver)

    from core.audit import ensure_audit_sink
    from infra.driver_config import (
        ensure_prod_driver_settings,
        ensure_prod_queue_driver,
        precheck_submit_budgets,
    )

    # 审计写入端是唯一「没接上会静默丢数据」的注入口：record() 按设计吞掉一切，
    # 不抛异常也不打日志。生产环境必须在启动期炸掉，不能等到对账时才发现全是空的。
    ensure_audit_sink(settings.app_env)
    # 成图下载校验没配白名单时会静默回落到黑名单兜底（挡不住 DNS 解析到内网）。
    # 这里读的是「生效值」（env > DB），必须在 `resolver.refresh()` 之后。
    ensure_prod_driver_settings(settings.app_env)
    # 进程内队列在生产里等于「重启丢任务 + 多实例各跑各的」，且与共享库/盘冲突
    ensure_prod_queue_driver(settings.app_env, settings.queue_driver)
    if settings.queue_driver == "memory" and settings.app_env != "prod":
        # dev 不炸（本地单实例很常见），但要把代价说清楚：这条日志是排查
        # 「任务莫名失败」时第一个该看的地方。
        logger.warning(
            "队列驱动是 memory（进程内）：重启即丢，且任务只在创建它的进程里执行。"
            "多实例共用同一数据库 / 运行目录时，别的实例的启动恢复会把这些记录"
            "当成自己的活（还会用本机 CDP 端口），失败后写库把真任务判死。"
        )
    # 阈值声明坏了会让周期巡检永久停摆（`Scheduler.run_once` 吞异常后 continue），
    # 在启动期先算一遍，坏配置立刻失败而不是每 5 分钟刷一条错（R13-06）。
    logger.info("提交预算预检：%s", precheck_submit_budgets() or "无驱动声明")

    # 选主器在**启动恢复与 worker 之前**取好：`backend` 模式会去拿归档存储实例，
    # 而这一步抛异常时还没起 worker、也没改写任何记录，失败是干净的。
    # 以前它在 `worker.start()` 之后调用、又在 `try/finally` 之外 —— 那里一旦失败，
    # worker 的消费协程与数据库引擎都不会被回收（进程退不干净、端口占着）。
    # 配置取值本身已在 `Settings` 的校验器里判死，这里只是把副作用挪到安全位置。
    from core.coordination import get_leader_elector

    elector = get_leader_elector()
    logger.info("周期任务选主策略：%s", elector.name)

    # 启动恢复的唯一入口：模块自带的 startup 与框架恢复都在里面执行。
    # `worker_enabled` 是动作级约束（本实例不消费队列 → 不做恢复），
    # 贴在入口上才能同时覆盖两类实现（R13-01）。
    from generation.recovery import run_startup_recovery

    modules = active_modules()
    await run_startup_recovery(modules, worker_enabled=settings.worker_enabled)

    worker = Worker(get_queue(), concurrency=settings.worker_concurrency)
    if settings.worker_enabled:
        await worker.start()
    app.state.worker = worker

    logger.info(
        "扩展点就绪：模块 %d 个 [%s] | 权限点 %d 个 | job handler %s",
        len(modules),
        ", ".join(s.name for s in modules),
        len(catalog),
        handler_names(),
    )
    # 注入口未接上不报错（可选依赖），但要在日志里留痕：`app modules` 同样能看到
    from api.ports import port_status

    for port, registered in port_status():
        if not registered:
            logger.info(
                "注入口未注册：%s（%s）→ %s",
                port.name,
                port.protocol,
                port.when_unregistered,
            )

    # 运行工作区是本机还是共享，决定了「换台机器能不能打开历史任务」。默认配置下
    # 这个事实只存在于源码注释里，部署的人看不到，于是把「档案不存在」当数据丢失（T21）
    from infra.archive.runs import workspace_needs_attention, workspace_note

    if workspace_needs_attention():
        logger.warning("运行工作区：%s", workspace_note())
    else:
        logger.info("运行工作区：%s", workspace_note())

    # 周期任务：调度器本身不认识任何具体任务，任务由模块在 import 期注册。
    # 不可逆任务（GC）标了 leader_only，租约策略按 LEADER_ELECTOR 注入。
    stop_scheduler = asyncio.Event()
    scheduler_task: asyncio.Task[None] | None = None
    if settings.scheduler_enabled and periodic_jobs():
        scheduler_task = asyncio.create_task(
            Scheduler(elector=elector).serve(stop_scheduler)
        )

    if settings.anonymous_allowed:
        # 匿名回退给的是演示账号（含 `*`）。单独看合理，和「监听 0.0.0.0」叠在一起
        # 就是内网里的免登录超管接口——这种事写在文档里没人看，打进日志才有人问（R4-16）
        logger.warning(
            "匿名访问已开启：未携带令牌的请求将以演示账号执行（权限 `*`）。"
            "仅限本机开发；生产环境请设置 APP_ENV=prod 或显式 ALLOW_ANONYMOUS=false"
        )

    if settings.metrics_enabled and settings.app_env == "prod" and not settings.metrics_token:
        # 不拦启动：监控没配好不该让服务起不来。但必须留痕——否则表现是
        # 「面板全空」，而没人会想到去看 /metrics 返回的 403
        logger.warning(
            "METRICS_ENABLED 已开但未设置 METRICS_TOKEN：/metrics 将返回 403，抓不到任何指标"
        )

    config_stop = asyncio.Event()
    config_task: asyncio.Task[None] | None = None
    try:
        # 轮询任务**在 try 之内**创建，且与 `yield` 之间不再夹任何启动动作：
        # 之前它建在 `try` 前面，中间任何一步失败都会带着一个没人取消的后台任务
        # 退出启动流程（每 TTL 一次打库，`finally` 又进不去）。
        if settings.app_env != "test":
            # 测试不启轮询：用例用显式 `await resolver.refresh(...)` 控制快照，
            # 后台任务会和断言抢「这一版配置」的时序。
            config_task = asyncio.create_task(resolver.run_forever(config_stop))
        yield
    finally:
        # 停机必须**按顺序全部走完**：调度器 → 队列 worker → 出站连接 → 数据库
        # 引擎 → 线程池。任何一步抛异常都不能让后面的步骤被跳过——
        # 跳过 `dispose_engine()` 会留下未关闭的连接池（`--reload` 每轮漏一批，
        # 端口占用），跳过 `worker.stop()` 会让队列里的任务停在半途。
        #
        # 之前这里是「一串 await」：调度器那一步抛出非 TimeoutError 的异常
        # （比如任务内部抛了 RuntimeError）时，`finally` 直接中断，
        # 后面四个收尾动作**一个都不会执行**。现在每一段各自兜住并记账，
        # 收尾动作一个都不少。
        # 轮询任务每 TTL 一次打库：只读、无副作用，先停它再走后面的收尾，
        # 免得收尾期间它又建一个会话。
        config_stop.set()
        if config_task is not None:
            config_task.cancel()
            with suppress(asyncio.CancelledError):
                await config_task

        stop_scheduler.set()
        if scheduler_task is not None:
            # **先给宽限期，再强杀。** `serve()` 只在两轮之间检查 stop，
            # 正在跑的那一轮是在 `asyncio.wait_for(job.handler())` 里等着的。
            # 立刻 cancel 会把不可逆任务（回收站 GC / 备份）掐在半途；调度器
            # 在取消路径上也会保留租约并进入冷却，别让别的实例立刻接管同一件事。
            try:
                await asyncio.wait_for(scheduler_task, timeout=_SCHEDULER_GRACE_SEC)
            except TimeoutError:
                logger.warning(
                    "调度器 %.0f 秒内未退出（正在跑的任务可能仍在执行），已强制取消",
                    _SCHEDULER_GRACE_SEC,
                )
            except asyncio.CancelledError:
                pass
            except Exception:  # noqa: BLE001 - 调度器自身崩了不能拖累收尾
                logger.exception("调度器退出时异常，继续收尾")

        # 出站连接池：不显式关闭的话，`--reload` 每轮都会把一批 keep-alive 连接
        # 留给内核，几分钟后开始出现 TIME_WAIT 堆积与「连接被重置」
        from infra.http import close_http

        await _shutdown_step("队列 worker", worker.stop)
        await _shutdown_step("出站连接池", close_http)
        await _shutdown_step("数据库引擎", dispose_engine)
        # 口令线程池不随进程退出立刻回收（靠 atexit join），`--reload` 时每轮都留一组线程
        shutdown_hash_pool()
        logger.info("已关闭")


def _web_dist() -> Path | None:
    """解析 `WEB_DIST_DIR`；返回 None = 页面不由后端发（只发接口）。

    相对路径先按仓库根、再按启动目录试：部署时写 `studio/dist` 还是
    `../studio/dist` 取决于当时的 cwd，两种写法都接受，别让人猜。

    目录里没有 `index.html` 时同样当作没配，**不报错**：
    「先起后端、再构建前端」是很自然的顺序，那期间首页退回 JSON 问候语即可，
    启动直接失败反而让人以为配置写错了。
    """
    raw = get_settings().web_dist_dir.strip()
    if not raw:
        return None
    given = Path(raw)
    candidates = [given] if given.is_absolute() else [_REPO_ROOT / given, Path.cwd() / given]
    for candidate in candidates:
        resolved = candidate.resolve()
        if (resolved / "index.html").is_file():
            return resolved
    return None


def _mount_web(app: FastAPI, dist: Path) -> None:
    """把前端构建产物挂到根路径：页面与接口同源，生产只开一个端口。

    只接管 GET，且必须注册在所有 `include_router` 之后 —— `/api/...` 与
    `/static/...` 仍然先命中真路由，这里只兜「浏览器直接打开或刷新某个前端路由」。

    未命中文件时回退 `index.html` 是 BrowserRouter 的硬要求：`/tasks/T001`
    在磁盘上并不存在，不回退就是刷新即 404。反过来，`/api/...` 拼错必须
    仍是 404 JSON —— 回退成页面的话前端只会报「JSON 解析失败」，排查方向全偏。
    """
    assets = dist / "assets"
    if assets.is_dir():
        # 带内容 hash 的文件名，命中即返回，不必走下面的回退判断
        app.mount("/assets", StaticFiles(directory=assets), name="web-assets")

    settings = get_settings()
    index = dist / "index.html"
    # `/api` 整段保留，不只是 `API_PREFIX`：`/api/.env`、`/api/xxx` 这类路径
    # 不该被回退成一张页面（看起来像 200，实际什么都没有）。
    reserved = (
        "/api",
        settings.api_prefix,
        settings.storage_public_base,
        "/metrics",
        "/docs",
        "/redoc",
        "/openapi.json",
    )

    @app.get("/{full_path:path}", include_in_schema=False)
    async def web_index(full_path: str) -> FileResponse:
        path = f"/{full_path}"
        if any(path == item or path.startswith(item + "/") for item in reserved):
            raise HTTPException(status_code=404, detail="Not Found")
        if full_path:
            candidate = (dist / full_path).resolve()
            # 目录穿越（`/../x`）解析后会落在外层，不认它，回退首页
            if candidate.is_file() and dist in candidate.parents:
                return FileResponse(candidate)
        # 首页必须每次回源：重新 build 之后 index.html 指向的是新的 hash 文件名，
        # 浏览器拿缓存里那份旧首页就会去要一个已经不存在的 js（表现为白屏）。
        # 带 hash 的资源不受影响，它们靠文件名区分版本。
        return FileResponse(index, headers={"Cache-Control": "no-cache"})


def _mount_static(app: FastAPI, public_base: str) -> None:
    """本地存储驱动下，按签名 token 提供对象读服务。

    以前是整目录 `StaticFiles` 公开挂载：知道 key 就能匿名取封面/成片。
    现在只接受带 `?token=` 的短期地址（`LocalStorage.presigned_download_url`
    签发），未签名、过期或被篡改一律 401。
    """
    settings = get_settings()
    if settings.storage_driver != "local":
        return
    root = Path(settings.storage_local_root).resolve()
    root.mkdir(parents=True, exist_ok=True)

    from infra.storage.static_token import verify_static_token

    @app.get(public_base + "/{path:path}", include_in_schema=False)
    async def storage_file(path: str, token: str = "") -> FileResponse:
        if not verify_static_token(path, token):
            raise HTTPException(status_code=401, detail="对象地址已过期或未授权")
        target = (root / path).resolve()
        if root not in target.parents or not target.is_file():
            raise HTTPException(status_code=404, detail="对象不存在")
        return FileResponse(target)


def create_app() -> FastAPI:
    settings = get_settings()
    load_extension_points()
    web_dist = _web_dist()

    app = FastAPI(
        title=settings.app_name,
        version="0.2.0",
        description=DESCRIPTION,
        docs_url="/docs" if settings.app_env != "prod" else None,
        redoc_url="/redoc" if settings.app_env != "prod" else None,
        openapi_url="/openapi.json" if settings.app_env != "prod" else None,
        lifespan=lifespan,
    )

    # 顺序：后添加的在外层。CORS 必须在最外层，异常响应才能带上跨域头。
    # 全局限流放在 RequestContext **内侧**：429 也要有 request id 和访问日志，
    # 否则「谁被限了」只能靠猜。默认关闭（额度 0 时整层透传，零开销）。
    # `/assets` 是前端打包出来的静态文件，一个人打开一个页面就是十几个请求：
    # 把它们算进按 IP 的限流桶，等于「页面越复杂越容易 429」，所以一并排除。
    # **兜底 500 必须落在最内层**：它接住的异常不再往外传，而它生成的 500 响应
    # 会向外流经 RequestContext（补 X-Request-Id）与 CORS（补跨域头）。
    # Starlette 的 add_middleware 把新项插到列表最前（= 最外层），所以**最先
    # 加的反而最内层** —— 这里必须放在其它中间件之前。
    app.add_middleware(UnhandledErrorMiddleware)
    # 远端代理（创意服接云端）：/identity/*、/inbox/* 整段转云端。放在
    # UnhandledError 之后（更外层），代理响应照样经过 RequestContext
    # （X-Request-Id / 访问日志）、全局限流与 CORS；两个地址都没配时不装这一层。
    remote_mounts: dict[str, str] = {}
    if settings.identity_remote_base_url.strip():
        remote_mounts[settings.api_prefix + "/identity"] = (
            settings.identity_remote_base_url.rstrip("/") + "/identity"
        )
    if settings.inbox_remote_base_url.strip():
        remote_mounts[settings.api_prefix + "/inbox"] = (
            settings.inbox_remote_base_url.rstrip("/") + "/inbox"
        )
    if remote_mounts:
        app.add_middleware(
            RemoteProxyMiddleware,
            mounts=remote_mounts,
            timeout_sec=settings.remote_proxy_timeout_sec,
        )
    app.add_middleware(
        GlobalRateLimitMiddleware,
        limit_per_min=settings.rate_limit_global_per_min,
        exclude=DEFAULT_RATE_LIMIT_EXCLUDE
        + (settings.api_prefix + "/health",)
        + (settings.api_prefix + "/media",)
        + (("/assets",) if web_dist is not None else ()),
    )
    app.add_middleware(RequestContextMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=settings.cors_allow_credentials,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["X-Request-Id", "X-Process-Time-Ms"],
    )

    register_exception_handlers(app)
    app.include_router(build_v1_router(), prefix=settings.api_prefix)
    # 同源媒体代理（签名地址；不进 OpenAPI）：公网页面不能直连私网对象存储时由后端转发字节。
    app.include_router(media_router, prefix=settings.api_prefix)
    # 运维端点挂根路径、不进 OpenAPI：抓取方是 Prometheus，不是登录用户，
    # 凭据是独立的 METRICS_TOKEN（见 api/ops.py）
    app.include_router(build_ops_router())
    _mount_static(app, settings.storage_public_base)

    if web_dist is None:
        # 没配 `WEB_DIST_DIR`：后端只是接口服务，首页给一句问候语便于探活
        @app.get("/", include_in_schema=False)
        async def root() -> dict[str, str]:
            return {"service": settings.app_name, "docs": "/docs", "api": settings.api_prefix}
    else:
        # 配了：`/` 由前端页面接管（探活请用 `/api/v1/health`）
        _mount_web(app, web_dist)

    # 放在 include_router 之后：模块导入时才会登记 scope，早于这里就是空集
    _check_rate_limit_overrides()
    # 同理必须在 include_router 之后：模块导入才会注册 handler / 周期任务。
    # 声明了却没注册 = 队列会被永远堵住，所以这一项直接拒绝启动。
    # 权限码拼错只有普通用户会遇到（超管有 `*`），一并在这里拦。
    _check_assembly()
    return app


def collect_assembly() -> tuple[
    tuple[ModuleSpec, ...], dict[str, str], dict[str, str]
]:
    """运行时装配快照：模块声明 + 实际注册的 handler / 周期任务。

    返回 `(specs, {handler 名: 所在模块}, {周期任务名: 所在模块})`。
    `app doctor` 与 `app modules` 用同一份数据做对账，避免「三处各实现一遍、
    结果各不相同」——CLI 曾经因为少调一次 `load_extension_points()`，
    打印出的 handler 清单比线上少两个，而命令本身看起来完全正常。
    """
    from api.discovery import discover_modules
    from workers import HANDLERS

    load_extension_points()  # 幂等：框架自带的 handler 也要在快照里
    specs = tuple(discover_modules())
    jobs = {name: fn.__module__ for name, fn in HANDLERS.items()}
    periodic = {job.name: job.handler.__module__ for job in periodic_jobs()}
    return specs, jobs, periodic


def _check_assembly() -> None:
    """启动自检：模块声明了 job / 周期任务，就必须真的注册。

    为什么不等第一个任务：漏了副作用 import 的模块，表现是「任务永远 queued」，
    而队列里堆着的那些任务没有任何一处日志会说「handler 不存在」。
    参考 `api/assembly.py` 的模块文档。
    """
    from api.assembly import assert_assembly, permission_gap_details_for_modules
    from core.exceptions import RegistryError

    specs, jobs, periodic = collect_assembly()
    assert_assembly(specs, jobs=jobs, periodic=periodic)

    # 权限码：拼错一个字母时，超级管理员（`*`）一切正常，别人永远 403。
    # 遍历**模块 router** 而不是 `build_v1_router()` 的产物——后者在当前
    # FastAPI 版本里是 `_IncludedRouter` 占位（延迟到建 OpenAPI 时才展开），
    # 里面的 `.routes` 数等于模块数而不是接口数，照着遍历会得到「零个问题」。
    from api.discovery import all_product_sources_loaded

    gaps = permission_gap_details_for_modules(specs, set(catalog.codes()))
    if gaps:
        # 只有显式标了 product_optional 的跨产品权限码（例如公共模型驱动里的接口
        # 用了工作台 task 模块的 task:read）在单产品装配时降级为告警；拼错或其它
        # 缺口仍然启动失败。全量装配时所有缺口都必须有人声明。
        full = all_product_sources_loaded()
        fatal = [g for g in gaps if full or not g.product_optional]
        if fatal:
            raise RegistryError(
                "路由用了没有任何模块声明的权限码"
                "（拼错时表现为「超管能用、别人永远 403」）：\n  "
                + "\n  ".join(str(g) for g in fatal)
            )
        logger.warning(
            "单产品装配：%d 个跨产品权限码不属于本产品，相关接口仅超管可用：\n  %s",
            len(gaps),
            "\n  ".join(str(g) for g in gaps),
        )

    # 鉴权契约（审查 P3-2）：public=False 的模块路由必须挂认证依赖，或按模块
    # 显式登记在 PUBLIC_ROUTES；漏挂时不再"静默可匿名调用"，直接拒绝启动。
    from api.route_auth_policy import route_auth_gaps

    auth_gaps = route_auth_gaps(specs)
    if auth_gaps:
        raise RegistryError(
            "以下路由没有任何认证依赖，而所属模块 public=False"
            "（漏挂 require/ActorDep/设备认证，或未显式登记 PUBLIC_ROUTES）：\n  "
            + "\n  ".join(auth_gaps)
        )


def _check_rate_limit_overrides() -> None:
    """启动自检：额度覆盖配置写错就起不来。

    为什么不等第一个请求：`resolve_budget()` 是在 async 依赖里调的，那里抛异常
    会变成一次 500，而且只影响**被限流的那些接口**——表现是「有的接口 500、
    有的正常」，比直接启动失败难查十倍。

    未知 scope 只记 error 不阻断：`create_app()` 的导入顺序决定了这里未必已经
    见过所有模块，误判成「配置写错了」不该让服务起不来。真正的对账在
    `tests/test_ratelimit.py::test_every_override_names_a_real_scope`。
    """
    from core.ratelimit import declared_scopes, parsed_overrides, unknown_overrides

    overrides = parsed_overrides()  # 非法 JSON / 类型错 → 直接抛
    if not overrides:
        return
    unknown = unknown_overrides(declared_scopes())
    if unknown:
        logger.error(
            "RATE_LIMIT_OVERRIDES 里有代码中不存在的 scope：%s（已按原样忽略）",
            ", ".join(unknown),
        )

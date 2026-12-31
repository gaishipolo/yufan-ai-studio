"""应用配置：单一事实来源，全部通过环境变量覆盖。

约定：环境变量名 = 字段名大写（大小写不敏感），例如 `DB_URL`、`CORS_ORIGINS`。
本地开发可直接复制 `.env.example` 为 `.env`。
"""

from __future__ import annotations

import ipaddress
import json
import os
from pathlib import Path
from typing import Annotated, Literal

from pydantic import AliasChoices, Field, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

# 生产环境 JWT 密钥最小长度（HS256 推荐值，见 RFC 7518 §3.2）
_MIN_SECRET_BYTES = 32
_WEAK_SECRET_PREFIXES = ("dev-only", "change-me")

# 周期任务的集群协调策略。`local` = 单实例直接跑；`backend` = 用归档存储的条件写
# 抢租约（多实例部署必须用它，否则不可逆任务会各跑一份）。
_LEADER_ELECTORS = frozenset({"local", "backend"})

# 允许的签名算法。**刻意不含 `none`**：PyJWT 支持它（= 不签名），而
# `jwt.decode(..., algorithms=[settings.jwt_algorithm])` 会原样接受它。
# 也就是说 `JWT_ALGORITHM=none` 这一个拼写错误，就能把整套鉴权变成
# 「谁都能用任意 `sub` 自签一张票」——而且日志里不会有任何异常。
# 不在白名单里的名字（含 typo）一律启动失败，不静默回退到默认值。
_JWT_ALGORITHMS = frozenset(
    {
        "HS256",
        "HS384",
        "HS512",
        "RS256",
        "RS384",
        "RS512",
        "ES256",
        "ES384",
        "ES512",
        "PS256",
        "PS384",
        "PS512",
        "EdDSA",
    }
)

# api/ 目录（本文件在 api/src/core/config.py）：运行期产物的锚点。
# 用绝对路径做默认值，保证「从哪个目录启动都读到同一份数据」。
_VAR_DIR = Path(__file__).resolve().parents[2] / "var"

# 墙钟里至少要问几次供应商。低于这个数 → 结果还没回来，任务就被墙钟掐死了
# （问三次还不回来，基本可以认定这条链路出问题了）。
_MIN_AFFORDABLE_POLLS = 3

# `.env` 的位置可被 `SETTINGS_ENV_FILE` 覆盖，测试用它指向一个不存在的文件：
# 否则测试结果取决于开发者本机 `.env`——把 `STORAGE_DRIVER` 切成 s3、或者填了
# `S3_*` 凭据之后，「本机绿、CI 红」（或反过来）就一定会发生。
# `infra/driver_config.py` 的驱动配置读同一个变量，改这里要一起改。
ENV_FILE = os.getenv("SETTINGS_ENV_FILE", ".env")


class Settings(BaseSettings):
    """全局配置。新增配置项时只需在此添加字段并补充 .env.example。"""

    model_config = SettingsConfigDict(
        env_file=(ENV_FILE,),
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # ---------- 应用 ----------
    app_name: str = "雨范 AI 短视频工作台 API"
    app_env: Literal["dev", "test", "prod"] = "dev"
    debug: bool = True
    api_prefix: str = "/api/v1"

    # ---------- 演示数据 ----------
    # `app seed` 种出来的演示账号是谁。放在配置里而不是写死成某个模块的常量：
    # 演示数据是**跨模块连贯**的（任务属于这个用户、分镜引用模板），各模块种的
    # 行必须指向同一个账号。让框架硬编码 `"u_001"` 等于框架认识业务数据；
    # 让各模块各抄一份常量，改一次要改五处且没人告诉你改漏了。
    # 这是框架唯一认识的「演示」语义：一个 id 和一个昵称，都是字符串。
    demo_user_id: str = "u_001"
    demo_user_name: str = "老大"

    # ---------- 跨域 ----------
    # 支持 `a,b,c` 逗号分隔或 JSON 数组两种写法
    cors_origins: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: ["http://localhost:5173", "http://127.0.0.1:5173"]
    )
    cors_allow_credentials: bool = True

    # ---------- 数据库 ----------
    # 默认值是**绝对路径**（锚定 api/ 目录），不随 cwd 变化：
    # 用 `./var/app.db` 时，在 api/ 下启动和在 api/src 下启动会落到两个不同的库，
    # 后者是个空库——登录 401、列表空，排查半天才发现数据在另一个文件里。
    db_url: str = f"sqlite+aiosqlite:///{(_VAR_DIR / 'app.db').as_posix()}"
    db_echo: bool = False
    db_pool_size: int = 10
    db_max_overflow: int = 20
    # 从池里借连接最多等多久。默认的 30 秒是「全站卡死三十秒」的长度：
    # 池被占满时，每一个新请求都会安静地挂在这里，看起来像服务没响应，
    # 而日志里一条错误都没有。5 秒足够覆盖正常的排队抖动，超出就该快速失败。
    # 别往 1 秒以下调：启动期有并发借连接（worker 起来就开始取任务、各模块
    # 恢复也并行查库），实际量到 `0.05s` 会让服务卡在 startup 起不来。
    db_pool_timeout: float = 5.0
    # 连接最长复用时长（秒）。PG 侧被中间件/防火墙掐掉空闲连接后，
    # 拿到的是半开连接，报 `server closed the connection unexpectedly`；
    # `pool_pre_ping` 能挡大部分，但它与真正使用之间仍有窗口。定期换新连接更彻底。
    db_pool_recycle: int = 1800
    # 单条语句的服务端超时（毫秒，PostgreSQL 的 `statement_timeout`；0 = 不设）。
    # 没有它，一条漏了索引的大表扫描会一直占着连接直到把池占满——
    # 故障形态不是「变慢」，而是「同时全部停住」。sqlite 无此概念，配了也不生效。
    db_statement_timeout_ms: int = 0
    # 测试专用：PG 测试会在 TestClient 与多个 asyncio.run 之间切换事件循环，
    # asyncpg 连接不能跨循环复用，打开后改用 NullPool。
    db_null_pool: bool = False
    # SQLite 写锁等待（秒）。测试库由同一进程的多个事件循环共享，
    # 偶发排队时默认立即报 "database is locked"；给锁留一个等待窗口。
    db_sqlite_busy_timeout_sec: float = 30.0

    # ---------- 鉴权 ----------
    # 未携带令牌时是否回退到演示账号（None = dev/test 自动放开，prod 关闭）
    allow_anonymous: bool | None = None
    jwt_secret: str = "dev-only-secret-change-me-0123456789abcdef"
    jwt_algorithm: str = "HS256"

    @field_validator("jwt_algorithm")
    @classmethod
    def _check_jwt_algorithm(cls, value: str) -> str:
        """算法白名单。`none` 与拼错的名字都在启动期炸掉（见 `_JWT_ALGORITHMS`）。

        这类配置的失败形态特别安静：`none` 下一切功能正常，只是令牌不再校验
        签名；拼成 `HS25G` 则要等第一次登录才报 `Algorithm not supported`。
        两种都不该等到线上才被发现。
        """
        normalized = value.strip()
        if normalized not in _JWT_ALGORITHMS:
            hint = (
                "（`none` 等于不签名，任何人都能伪造任意用户）"
                if normalized.lower() == "none"
                else ""
            )
            raise ValueError(
                f"JWT_ALGORITHM={normalized!r} 不在允许的算法列表里{hint}；"
                f"可选：{', '.join(sorted(_JWT_ALGORITHMS))}"
            )
        return normalized

    access_token_ttl_seconds: int = 7200
    # 刷新令牌有效期（默认 7 天）。access 令牌短、refresh 令牌长是刻意的：
    # 短的那张每次请求都在验证，长的那张只在续期时用一次，泄漏面小得多。
    # 续期时滑动延长，活跃用户的会话不会在第 7 天突然断掉。
    refresh_token_ttl_seconds: int = 7 * 24 * 3600
    # 登录审计保留天数：超过的由 `app prune-logins` 清掉（不自动跑，见 README）
    login_event_retention_days: int = 90
    # 可信反向代理的地址/网段（逗号分隔），只有直连对端在名单里才读 X-Forwarded-For。
    # 留空 = 不信任任何代理：限流按「直连 IP」计数，伪造请求头无效。
    trusted_proxies: str = ""

    @field_validator("trusted_proxies")
    @classmethod
    def _check_trusted_proxies(cls, value: str) -> str:
        """写错一个网段就启动失败，而不是默默按「不信任」跑。

        这类配置的错误表现是「限流看起来生效了，实际全站共用一个键」，
        上线后极难发现，不如在启动期炸掉。
        """
        for item in value.replace(";", ",").split(","):
            item = item.strip()
            if not item:
                continue
            try:
                network = ipaddress.ip_network(item, strict=False)
            except ValueError as exc:
                raise ValueError(f"TRUSTED_PROXIES 中的 {item!r} 不是合法地址/网段") from exc
            if network.prefixlen == 0:
                # `0.0.0.0/0` / `::/0` 是**语法合法**的，但语义是「信任任何人」：
                # `core.net` 在整条链都可信时会取链首地址，客户端伪造一个
                # X-Forwarded-For 就能每请求换一个限流桶，审计里的来源 IP 也全假。
                # 这类配置最要命的是「看起来生效了」，所以在启动期拒掉。
                raise ValueError(
                    f"TRUSTED_PROXIES 中的 {item!r} 覆盖全部地址："
                    "等于信任任意伪造的 X-Forwarded-For，请写具体代理地址/网段"
                )
        return value

    # ---------- 远端接入（创意服 → 云端）----------
    # 创意服（局域网部署）配置后走「云端唯一账号源 + 云端消息主库」：
    # - IDENTITY_REMOTE_BASE_URL 非空 → /api/v1/identity/* 转发云端，
    #   请求主体解析改调云端 /identity/me
    # - INBOX_REMOTE_BASE_URL 非空 → /api/v1/inbox/* 转发云端
    # 都是「云端 API 根」（含 /api/v1），如 http://8.148.228.101:8080/api/v1。
    # 留空 = 本进程本地数据。
    identity_remote_base_url: str = ""
    inbox_remote_base_url: str = ""
    # 服务间通知令牌：云端 POST /inbox/notifications 校验 X-Inbox-Service-Token；
    # 留空 = 该接口拒绝所有请求（fail-closed）。
    inbox_service_token: str = ""
    # 远端代理 / 远程身份解析的单次 HTTP 超时（秒）。
    remote_proxy_timeout_sec: float = 15.0

    # ---------- 运行时配置（数据库）----------
    # 加密库中密钥的主密钥。空 = 只允许读写非密钥项。
    config_secret_key: str = ""
    # 各副本轮询配置 revision 的间隔（秒）。下限由 resolve 层兜住。
    config_cache_ttl_seconds: float = 1.0

    # ---------- 基础设施（策略选择）----------
    # 刻意不使用 Literal：新增驱动/供应商不应该需要修改本文件。
    # 名字对应 `infra.<kind>.<name>` 模块，未实现时启动即报错。
    #
    # 驱动**自己的参数**（provider 的 base_url/api_key、归档盘根目录、node 路径）
    # 不放这里，见 `infra/driver_config.py`：每个驱动一个 `XxxSettings`，
    # 环境变量前缀 = 驱动名大写（`AGNES_API_KEY`、`LIBTV_NODE`、`MEDIA_ARCHIVE_ROOT`）。
    # 这条边界是「部署时就确定、所有驱动共有」与「只有某个驱动懂」的分界。
    storage_driver: str = "local"
    storage_local_root: str = (_VAR_DIR / "storage").as_posix()
    storage_public_base: str = "/static"
    # 浏览器读对象字节是否统一走同源媒体代理 `/api/v1/media/<key>?token=...`：
    # 对象存储只在私网、页面却从公网入口访问时打开（否则浏览器会拦下直连内网地址的请求）。
    storage_media_proxy: bool = False

    # 前端构建产物目录（`studio/dist`）。留空 = 后端只发接口，页面由 vite（开发）
    # 或 nginx（生产）发。填了就让后端把页面一起发了：页面与接口同源，生产只开
    # 一个端口，也就不再需要 CORS。
    # 相对路径先按仓库根、再按启动目录解析（`app serve` 的 cwd 是 `api/`）。
    # 目录里没有 index.html 时按「没配」处理，见 `app._web_dist`。
    web_dist_dir: str = ""

    # 产品选择（逗号分隔：workbench / creative）。留空 = 加载仓库里全部产品模块（开发/全量测试）。
    # 云上只跑 AI 工作台时填 workbench；本地只跑混剪+拆解时填 creative。
    # 模块是否属于某产品由所在目录决定：apps/<product>/api/src/modules/<name>。
    app_products: str = ""

    # memory = 进程内（重启即丢，开发用）；db = 落 queued_jobs 表（重启不丢，租约接管
    # 崩溃任务）。将来接 redis 只需新增 infra/queue/redis.py 并改这一行。
    queue_driver: str = "memory"
    # 租约时长：job 被领走后多久没续租就认为「领的人崩了」，可以被别人接手。
    # worker 在 handler 执行期间按它的 1/4 续租（`workers.py` 的 `_renew_lease`），
    # 所以这个值**不需要**大于 handler 的最长耗时——它只决定「崩溃后多久被接走」。
    # 调小 = 故障恢复更快，代价是数据库抖动时更容易被误判为「崩了」（续租会补上）。
    queue_lease_sec: float = 300.0
    # 空队列时的轮询间隔。db 驱动每个 worker 每这么久查一次库：
    # 10 个 worker × 5 次/秒 = 50 QPS 的空查询，小库能扛；再高就该换驱动了。
    queue_poll_interval_sec: float = 0.2
    # 连续空转时退避的封顶间隔。**它同时是「空闲时入队到被取走」的最坏延迟**：
    # 默认 1 秒，比 200ms 差，换来空转查询少 5 倍；调小等于取消退避。
    # 队列里跑的是「短 job + 延迟重投」，1 秒抖动远小于一次供应商轮询。
    queue_idle_max_interval_sec: float = 1.0
    # 缓存驱动：memory = 进程内，随进程消失；redis 等共享实现未落地时启动即报错。
    # **只放可丢失的加速数据**：限流计数、模型清单、热点只读查询。
    # 会话与令牌的权威状态在 DB，不能只放这里——多实例下各缓存各的等于没登录。
    cache_driver: str = "memory"
    # key 前缀：多个环境共用一个 Redis 时用来隔离。改名只会让旧键全部 miss（无害）。
    cache_key_prefix: str = "yufan"
    # 归档盘驱动。以前归档盘是写死的 `LocalArchiveStorage()`，`.env.example`
    # 里「换实现只改这里」这句承诺对它不成立；现在它和 storage / queue 同形态。
    archive_driver: str = "local"
    # 生成运行的归档工作区（执行器要真实目录：inputs/outputs/records）。
    # 留空 = 本地驱动沿用 `<归档根>/runs`；归档切远端时落到 `api/var/runs`。
    #
    # 改名过：原来叫 `REPLACEMENT_RUNS_ROOT`，但它服务的是**全部**生成链
    # （视频 / 生图 / 模型驱动都有工作区），留着旧名字只会让人以为只有替换链用它。
    # 旧环境变量仍然认（`AliasChoices`），部署侧不用改 `.env` 就能升级。
    task_runs_root: str = Field(
        default="",
        validation_alias=AliasChoices("TASK_RUNS_ROOT", "REPLACEMENT_RUNS_ROOT"),
    )
    worker_enabled: bool = True
    worker_concurrency: int = 2
    # 单个账号最多同时有几条任务「在途」（queued + running）。`0` = 不限。
    #
    # 为什么需要它：`task.create` 的限流只拦**频率**（每分钟几次），不拦「一口气
    # 点几十条」。而一条任务从提交到出片要几分钟，这几分钟里它一直占着两个
    # **共享**资源的位次：LibTV 账号的上游排队位次、以及每 2-5 秒一跳的 poll。
    # 一个人挂 30 条，别人的任务就排在他后面（上游按提交顺序排），他自己也在
    # 队尾 —— 谁都没变快。
    #
    # 注意要压的**不是** worker 槽位：等出片不占槽位，槽位只在上传/提交/下载
    # 那几秒被占（见 `docs/CAPACITY.md` §1.1）。所以调大 `worker_concurrency`
    # 也解决不了「一个人挂 30 条」这件事。
    #
    # 5 的依据：正常干活时在途量是个位数；超过 5 条说明是在攒队列。
    task_max_in_flight_per_user: int = 5

    # 生图的同一个问题（T37，2026-11-23 已做）。原来只有视频任务有在途上限，
    # 生图只有频率限流（`image.generate` 每分钟 60 次）——频率限流拦不住
    # 「一分钟点 60 次」，而 60 条生图会占满**该供应商**账号的上游排队位次
    # （账号是全团队共享的），挤掉的是别人的任务。
    #
    # 口径与任务一致：queued + running 的条数，`0` = 不限（老行为）。
    #
    # 与 `task_max_in_flight_per_user` **分开计数**是**有意的**，不是待修的漏洞
    # （2026-11-23 逐条核实）：两条链路默认**不共用**同一个上游资源——
    #   - 视频默认走 LibTV：占**共享账号**的上游排队位次，且每 2-5 秒一跳 poll；
    #   - 生图默认走 Agnes：**同步**提交（`image/pipeline.py`：submit 直接返回
    #     终态、框架不轮询），既不占本机 worker 槽位（等出片不占槽，见
    #     `docs/CAPACITY.md` §1.1），也不产生 poll 负载。
    # 真正会撞的只有「**同一个供应商被两条链路同时用**」（百炼视频 + 百炼生图
    # 吃同一份配额）。那时该封的是「一人在**同一供应商**上的在途总数」，
    # 而不是「视频 + 生图之和」——后者会把「同时做视频和生图」的正常用户
    # 误伤（默认组合 LibTV + Agnes 本来就不争抢）。
    #
    # 触发条件（真要做时）：① 实际开始用「百炼视频 + 百炼生图」同一账号；
    # ② 出现单用户刷满上游位次的实际投诉 / 额度告警；③ 上游开始报并发超限。
    # 届时按**供应商分组**做合计上限（`core/ports` 新增计数口 + 两个模块各
    # 注册一个来源 + create/retry 共四处闸门），不要把两个上限合并成一个。
    image_max_in_flight_per_user: int = 5

    # ---------- 模板帧候选批次（截帧换元素）----------
    # 同一账号最多同时有几个活跃批次（queued/running）。`0` = 不限。
    template_frame_max_active_batches_per_user: int = 2
    # 批次有效期（秒，默认 24h）：过期后候选不可再选/编译/重试，周期任务回收 blob。
    template_frame_batch_ttl_sec: int = 86400
    # 单个候选生图作业超时（秒，默认 10 分钟）；reconcile 判 failed。
    template_frame_candidate_timeout_sec: int = 600
    # 单个候选最多允许重试次数（手动 retry 上限）。
    template_frame_max_retries: int = 3

    # ---------- 混剪渲染资源 ----------
    # 同一账号最多同时有几张工单处于 rendering。`0` = 不限。
    # 计数是近似值：提交/重做并发时两个请求可能同时通过检查，第一阶段接受这个窗口，
    # 真正的硬上限仍是 worker 并发与 ffmpeg 超时。
    mixcut_max_rendering_orders_per_user: int = 2
    # 同一账号未审/未清理的临时成片总大小上限（MB）。`0` = 不限。
    # 渲染完成前按「已占用 + 本次输出大小」检查；并发渲染同样存在近似窗口。
    mixcut_temp_storage_limit_mb: int = 2048
    # 单条渲染/ffmpeg 超时（秒）。worker 用同一值限制子进程；队列租约额外留 60 秒。
    mixcut_render_timeout_sec: int = 900
    # ffmpeg 编码与滤镜线程数；0 = 交给 ffmpeg 自动决定。
    mixcut_ffmpeg_threads: int = 2

    # ---------- 拆解上传 / 原片护栏（Phase 4 D-1） ----------
    #: 工作台与采集单请求上传上限（MB）；默认 200，可调大。
    teardown_max_upload_mb: int = Field(default=200, ge=1, le=10240)
    #: 拆解允许的视频时长上限（秒）；默认 180。
    teardown_max_duration_sec: float = Field(default=180.0, gt=0, le=36000)
    #: 柚柚兔原片下载上限（MB）与时长上限（秒）；默认与上传/拆解一致（200MB / 180 秒）。
    teardown_youyou_max_original_mb: int = Field(default=200, ge=1, le=10240)
    teardown_youyou_max_duration_sec: float = Field(default=180.0, gt=0, le=36000)
    #: 分块直传每块大小（MB）与上传会话有效期（小时）。
    teardown_upload_part_mb: int = Field(default=8, ge=1, le=1024)
    teardown_upload_session_ttl_hours: int = Field(default=24, ge=1, le=168)
    #: 柚柚兔内网原片是否允许服务端直取（默认关闭，走扩展中转）；允许的私网 CIDR 可配。
    teardown_youyou_lan_fetch: bool = False
    teardown_youyou_lan_cidrs: str = "192.168.0.0/16,10.0.0.0/8,172.16.0.0/12"
    #: 拆解适配器目录（固定目录 + 管理员放置；默认 api/var/teardown-adapters）
    teardown_adapter_dir: str = (_VAR_DIR / "teardown-adapters").as_posix()

    # ---------- 语音转写（ASR）----------
    # 默认 local：模型/依赖不装时 prepare 明确 503，不静默降级；off = 明确关闭。
    # 生产离线部署应把 ASR_MODEL 指到本地模型目录，并设置 ASR_MODEL_ROOT。
    asr_provider: str = "local"
    asr_model: str = "small"
    asr_device: str = "cpu"
    asr_compute_type: str = "int8"
    asr_language: str = "zh"
    asr_beam_size: int = Field(default=5, ge=1)
    asr_cpu_threads: int = Field(default=8, ge=0)
    # 单条素材转写超时（秒）；队列 timeout 额外留 60 秒。
    asr_timeout_sec: int = Field(default=300, ge=1)
    #: 云端 ASR 限流 / 临时错误 / 超时的最大尝试次数与退避基数（第 n 次失败后等 n × 基数秒）
    asr_retry_attempts: int = Field(default=3, ge=1, le=10)
    asr_retry_backoff_sec: float = Field(default=5.0, ge=0.0)
    # 同一进程内同时跑几条 ASR；默认 1，避免和渲染抢 CPU。
    asr_max_concurrency: int = Field(default=1, ge=1)
    asr_vad_filter: bool = False
    asr_model_root: str = ""
    # 云端 ASR 供应商使用 {{audio_url}} 传入本地音频时，拼接同源媒体地址用的
    # 公网基础地址（例如 http://8.148.228.101）；为空则该模式不可用。
    asr_media_url_base: str = ""
    # prepare 一次最多准备多少条唯一原片；超过直接 400，不入队。
    mixcut_voiceover_max_assets: int = Field(default=200, ge=1, le=5000)

    @property
    def asr_model_version(self) -> str:
        """缓存键里的模型版本：模型/精度/beam/vad/包版本任一变化都应换键。"""
        from importlib.metadata import PackageNotFoundError, version

        def package_version(name: str) -> str:
            try:
                return version(name)
            except PackageNotFoundError:
                return "0"

        model = Path(self.asr_model).name or self.asr_model or "unknown"
        raw = (
            f"fw-{package_version('faster-whisper')}-{model}-"
            f"{self.asr_compute_type}-beam{self.asr_beam_size}-"
            f"vad{int(self.asr_vad_filter)}-av{package_version('av')}-v1"
        )
        return raw[:80]

    # ---------- 视频任务巡检 ----------
    # video 的链路比生图长（上传 → 提交 → 轮询 → 下载 → 落盘 → 入库），
    # 任何一环的 job 进死信都会让记录停在 running；而 `image` 有
    # `image.reconcile`、video 原来只有「进程启动时恢复一次」。用户不会为了
    # 一个卡住的任务去重启服务，所以必须有周期巡检兜住。
    #
    # 判据是「超过 N 秒没有任何写入」，不是「状态是 running」——后者会把
    # 正在正常推进的任务也捞进来，每轮都多排一条 poll job（幂等键会挡住，
    # 但会把 polls 计数打回 0，掩盖真实的次数上限）。
    # 默认 900 秒：正常视频 5-8 分钟出片，15 分钟没有任何写入只可能是链路断了。
    task_reconcile_enabled: bool = True
    task_reconcile_stale_sec: int = 900
    task_reconcile_interval_sec: float = 300.0
    task_reconcile_batch: int = 100

    # 周期任务调度器（模块自己 @periodic 注册）。多副本部署时每个进程都会跑一份，
    # 所以 handler 必须幂等；需要「全集群只跑一次」要先换掉 queue_driver。
    scheduler_enabled: bool = True
    # 回收站 GC 默认关闭：删除不可逆，而调度器没有分布式选主，多实例会各跑一份。
    # 单机确认后再开；间隔、保留期都可单独调。
    # 周期任务是**小时级扫描**而不是「每日 03:00」：调度器只支持间隔，没有 cron；
    # 保留期是 30 天，早一小时晚一小时对用户无差别，而漏跑一天差别很大。
    library_trash_gc_enabled: bool = False
    library_trash_gc_interval_sec: float = 3600.0
    library_trash_retention_days: float = 30.0
    # 单轮 GC 的批大小：一次最多处理多少条过期条目，避免一轮跑太久
    # 把调度器的其他任务推后（handler 超时是 every*2）。
    library_trash_gc_batch: int = 200
    # 批量下载：单次**展开后**的条目上限与字节上限。上限存在的理由不是省带宽，
    # 而是「一个人点一下就把 worker 占满十分钟」。超限返回 413，提示分批。
    library_download_max_items: int = 100
    # 2 GB：解压后总量，按资产行登记的 size_bytes 求和（不用 zip 实际大小，
    # 否则压缩率高的视频会让闸门形同虚设）。
    library_download_max_bytes: int = 2 * 1024 * 1024 * 1024
    # zip 保留时长。任务行不删，只删字节；过期后再取文件给 409。
    library_download_ttl_hours: float = 24.0
    # 过期 zip 的清扫。与回收站 GC 不同，这里删的是**我们自己生成的临时产物**，
    # 用户点开只会看到 409，所以默认开启；多实例仍靠 leader_only 收敛到一台。
    library_download_gc_enabled: bool = True
    library_download_gc_interval_sec: float = 3600.0
    # 孤儿对象清理：彻底删除只删记录，留下的原片/缩略图字节由周期任务
    # `library.orphan.gc` 在保护期后回收（也兜住历史遗留的无引用对象）。
    # 只删「对象最近修改时间早于保护期 且 全库已无引用」的字节；多实例同样靠
    # leader_only 收敛到一台。默认开启：删的是没有任何库内引用的对象。
    library_blob_gc_enabled: bool = True
    library_blob_gc_interval_sec: float = 3600.0
    library_blob_gc_min_age_hours: int = 24
    # 周期任务的集群协调能力：local = 单实例直接跑；backend = 用归档存储的
    # 条件写抢租约，全集群只有一个实例执行「不可逆/非幂等」的任务。
    leader_elector: str = "local"

    @field_validator("leader_elector")
    @classmethod
    def _check_leader_elector(cls, value: str) -> str:
        """取值只认 local / backend，且**在配置加载期**就判死。

        以前这里没有校验，拼错（比如 `LEADER_ELECTOR=redis`）会在
        `app.py` 里取选主器时才抛 RuntimeError —— 而那一步在 `worker.start()`
        之后、`try/finally` 之外，于是启动失败时 worker 的消费协程与数据库引擎
        一个都不会被回收：进程退不干净，端口与连接池都留在那儿，下一轮启动
        直接撞「端口占用」。配置错误必须在读配置时就爆，不该留到半路。
        """
        normalized = value.strip().lower()
        if normalized not in _LEADER_ELECTORS:
            raise ValueError(
                f"LEADER_ELECTOR={value!r} 不可用；可选：{', '.join(sorted(_LEADER_ELECTORS))}"
                "（多实例部署必须用 backend，否则不可逆的周期任务会各跑一份）"
            )
        return normalized

    # ---------- 事件 outbox ----------
    # 进程内事件总线是「尽力而为」：订阅者抛异常只记日志、进程崩了就丢。
    # 需要保证「业务提交成功 → 事件一定被投递」的链路写 outbox 表，
    # 由这个周期任务补投（至少一次，消费方要幂等）。
    outbox_enabled: bool = True
    outbox_dispatch_interval_sec: float = 5.0
    outbox_batch_size: int = 100
    # 投递重试上限：到顶转 failed 留档，不再无限重投
    outbox_max_attempts: int = 5
    # 终态（delivered / failed）事件的保留天数，到点由周期任务清掉。
    # pending 无论多老都不清——那是还没发出去的事件，删了就是丢数据。
    outbox_retention_days: float = 7.0

    # ---------- 限流 ----------
    # 计数落在缓存层（`CACHE_DRIVER`）。memory 时各实例各算各的，
    # 多实例部署要换成共享缓存，否则「每 IP 每分钟 60 次」会变成 60×N 次。
    rate_limit_enabled: bool = True
    # 默认额度：只在路由显式引用时生效
    rate_limit_default_per_min: int = 60
    # 全局兜底额度（按客户端 IP 计，次/分钟）。**0 = 关闭**，默认关闭。
    #
    # 为什么默认关：全局中间件按 IP 计数，NAT / 反向代理后面一个出口 IP 会代表整栋楼，
    # 额度定小了正常用户一起 429。它防的是「脚本扫接口」，不是「用户点太快」——
    # 后者应该由路由级 `rate_limit()` 按用户算。要开就明确写个数，别指望默认值兜底。
    rate_limit_global_per_min: int = 0
    # 按 scope 覆盖额度：JSON，`{"task.create": 120, "asset.upload": 10}`。
    # 写错（非法 JSON、scope 里带冒号、次数不是非负整数）直接启动失败；
    # 写了代码里不存在的 scope 由测试对账（`tests/test_ratelimit.py`）。
    rate_limit_overrides: str = ""
    # 整体倍率：活动期间放宽（2.0）、故障时收紧（0.5）、全关（0）。
    # 先覆盖后缩放——`SCALE=0` 必须真的全关，不能有接口从覆盖里漏出来。
    rate_limit_scale: float = 1.0

    # ---------- 备份 ----------
    # 自动备份默认关：开着的代价是每天在磁盘上多一份库、且 sqlite 下 backup API 要持读锁。
    # 生产建议开（BACKUP_AUTO_ENABLED=true），并配好保留天数。
    backup_auto_enabled: bool = False
    backup_dir: str = "var/backups"
    backup_interval_hours: int = 24
    # 保留天数：0 表示永不删除（磁盘会一直涨，只适合手动管理）。
    backup_retention_days: int = 7
    # 单个 `pg_dump` / `pg_restore` 命令的上限（秒）。**必须有**：
    # 命令卡住（库连不上、被锁、网络半开）时 `subprocess.run` 会永远等下去，
    # 而它跑在 `asyncio.to_thread` 里——取消协程并不会杀掉子进程和那个线程。
    # 一轮一轮攒下来，线程池会被占满，之后所有 `to_thread` 都排队。
    # 默认 1 小时：大于任何正常备份耗时，又小于「没人注意到」的时间尺度。
    backup_command_timeout_sec: float = 3600.0
    # `pg_dump` / `pg_restore` 所在目录。留空 = 只从进程 PATH 找。
    # 服务由计划任务 / 容器 / 桌面启动器拉起时，继承的 PATH 常常不含 PG 客户端，
    # 显式配一个目录比「装了就行」可靠；Docker 化部署尤其需要（客户端只在容器内）。
    backup_pg_bin_dir: str = ""

    # ---------- 导出 ----------
    # 单次导出的行数上限。**必须有**：没有上限的导出等于「把整张表拉进内存」，
    # 一个几百万行的任务表就能把 worker 的 RSS 打满；而 worker 是共享进程，
    # 会连带同一进程里其他模块的 job 一起 OOM。
    export_max_rows: int = 100_000
    # 单次导出的**字节**上限。行数上限挡不住「行少但每行很长」：几百行长文本
    # 也能堆出几百 MB。字节熔断是最后一道闸，宁可明确失败也不要吃穿内存
    # （worker 是共享进程，会连带同进程里其他模块的 job 一起 OOM）。
    export_max_bytes: int = 64 * 1024 * 1024
    # 产物保留时长（小时）。到期由周期任务 `export.reclaim` 删字节，**记录行保留**
    # （状态转 expired），这样「上周导过什么」查得到，只是文件没了。
    export_ttl_hours: int = 168
    # 「卡住」判定：`queued` / `running` 超过这么久没有任何推进，视为丢失并置失败。
    # 必须**大于** worker 单次 job 的超时（否则会把正常在跑的导出判成卡死），
    # 又必须**小于**「用户会来问」的时间尺度（否则记录永远挂在列表上转圈）。
    export_stale_after_sec: int = 900

    # ---------- 可观测 ----------
    # Prometheus 抓取端点（`/metrics`，不进 OpenAPI、不走业务鉴权）。
    # 关闭时返回 404 而不是 403：不对外暴露「这里本来有个端点」。
    metrics_enabled: bool = True
    # 抓取凭据（`Authorization: Bearer <token>`）。生产环境留空时端点直接 403：
    # 路由模板、队列积压、驱动名对内部人员是信息，对扫描器是地图。
    metrics_token: str = ""
    # 就绪探针的降级阈值。只影响 `degraded`，不影响 `down`：
    # down 表示「不能服务请求」（库/队列不可用），degraded 表示「能服务但在漏」。
    # 把积压报成 down 会让编排系统摘掉整批实例——本来只是事件晚几分钟。
    health_outbox_pending_limit: int = 1000
    # 死信是「跑过但没成功」的任务，需要人看。默认容忍少量：偶发的坏载荷不该
    # 让整个集群显示不健康，但持续增长必须被看到。
    health_dead_job_limit: int = 10

    # ---------- LLM 随机改写 ----------
    # 单次上游调用的超时（秒）。推理模型的 thinking token 也计入 completion：
    # 实测同一模板在 qwen 上约 80s / 4800 tokens，短超时会在生成中途掐断并报 502。
    llm_rewrite_call_timeout_sec: float = 120.0
    # 整次随机改写的总预算（秒）：超过后不再启动下一个模型。
    # 必须 ≥ 单次超时，否则降级链的下一项还没开始就没有时间了。
    llm_rewrite_total_budget_sec: float = 180.0

    # ---------- 功能开关 ----------
    # 不引配置中心：一份静态 JSON 足够覆盖「上线前先关掉、出问题立刻关掉」。
    # 业务侧统一调用 `core.flags.is_on("xxx")`，不要在模块里各自读环境变量——
    # 否则「有哪些开关」这个问题得靠 grep 才能回答。
    feature_flags: Annotated[dict[str, bool], NoDecode] = Field(default_factory=dict)

    # ---------- 生成编排 ----------
    # 轮询用「延迟投递」实现，不占 worker 槽位。
    # 2026-12-30：墙钟延长到 1 小时（上游 wan3.0 卡 99% 拖满 30 分钟就被判超时），
    # 同时把节奏从 2 秒放慢到 10 秒 —— 一小时约 360 次，与调前半小时的轮询次数
    # 持平，不因预算翻倍就对上游翻倍打点。驱动/业务链路声明更慢时取最慢的那个。
    generation_poll_interval_sec: float = 10.0
    # 轮询次数上限是「本次进程内」的计数，重启会归零；真正的超时预算见
    # `generation_timeout_sec`（按任务创建时间算墙钟）。两个值应当互相匹配：
    # 400 × 10 = 4000 > 3600 = timeout（略留余量，保证墙钟判据先到），
    # 配置不一致会在启动期提示。
    generation_max_polls: int = 400
    generation_timeout_sec: int = 3600
    # 排队顺延的硬上限（秒）。上游说「还在排队」时墙钟会顺延，但不能无限顺延：
    # 一个永远排不上的任务必须有个尽头，否则它既不出片也不失败，占着列表和队列。
    # 3 小时 = 常见免费队列等待（20-40 分钟）的若干倍，只用来兜底。
    generation_max_wall_clock_sec: int = 10800
    # 产物**落盘**自己的预算（秒）。几百 MB 的成片下载不该占满「轮询这一跳」
    # 的预算：预算耗尽会把这一跳判成「没拿到结果」，下一跳重新拉一遍，而它
    # 照样会超时 —— 于是无限重跳，产物永远进不了库。
    #
    # 落盘超时的兜底是「退回供应商直链」（见 `generation/runner.py` 的
    # `_persist`）：任务能落终态，代价是产物没存进自己的存储。
    generation_persist_timeout_sec: int = 300
    # 上游「限流 / 队列满」时的排队重投间隔（秒，逗号分隔；留空 = 不排队，直接失败）。
    #
    # 为什么要单独一张表：worker 的 2s/4s 指数退避是给「瞬时抖动」用的，而上游视频
    # 队列满了要等的是**别人跑完**——实测 6 秒内重打三次必然还是满的，用户看到的就是
    # 一句「提交生成失败」。这里改成「任务留在 queued、按这张表慢慢等」，
    # 队列一松就自动补交，等满这张表才如实失败。
    generation_throttle_delays: str = "10,20,30,60,90,120,180,240"

    # ---------- 派生属性 ----------
    @property
    def is_dev(self) -> bool:
        return self.app_env == "dev"

    @property
    def anonymous_allowed(self) -> bool:
        """匿名访问策略：显式配置优先，否则只在非生产环境放开。"""
        if self.allow_anonymous is not None:
            return self.allow_anonymous
        return self.app_env in ("dev", "test")

    @property
    def is_sqlite(self) -> bool:
        return self.db_url.startswith("sqlite")

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _split_origins(cls, v: object) -> object:
        """兼容 `a,b` / `["a","b"]` / 已解析列表三种输入。"""
        if isinstance(v, str):
            raw = v.strip()
            if not raw:
                return []
            if raw.startswith("["):
                return json.loads(raw)
            return [item.strip() for item in raw.split(",") if item.strip()]
        return v

    @field_validator("api_prefix")
    @classmethod
    def _normalize_prefix(cls, v: str) -> str:
        if not v.startswith("/"):
            v = f"/{v}"
        return v.rstrip("/")

    @field_validator("feature_flags", mode="before")
    @classmethod
    def _parse_flags(cls, v: object) -> object:
        """兼容 JSON 与环境变量里的 `a,b` 写法。

        两种都支持是因为两种场景都真实存在：Compose / K8s 的配置里写
        `FEATURE_FLAGS={"new_upload": false}` 更清楚；命令行临时试用
        `FEATURE_FLAGS=new_upload` 更省事。值为 `false` 的键保留在字典里，
        这样「显式关掉」和「从没声明」在 `enabled()` 里可以区分。
        """
        if isinstance(v, str):
            raw = v.strip()
            if not raw:
                return {}
            if raw.startswith("{"):
                parsed = json.loads(raw)

                def _as_bool(value: object) -> bool:
                    # JSON 里写字符串 "false"/"0"/"off" 不能被 bool() 当成 True
                    # （Python 里任何非空字符串都是真值，审查 P3-9）。
                    if isinstance(value, bool):
                        return value
                    if isinstance(value, str):
                        return value.strip().lower() not in ("", "0", "false", "no", "off")
                    return bool(value)

                return {str(key): _as_bool(value) for key, value in parsed.items()}
            return {item.strip(): True for item in raw.split(",") if item.strip()}
        return v

    @model_validator(mode="after")
    def _guard_generation_budget(self) -> Settings:
        """轮询预算必须撑得住声明的超时时间。

        这条守卫的由来：`GENERATION_TIMEOUT_SEC` 曾经**没有任何代码读取**，
        真实超时是 `max_polls × poll_interval`（默认 150×2 = 300 秒），
        而配置写着 1800 秒。默认值下每个 5 分钟的视频都会被误判成超时，
        而配置里那两个数字看上去都很正常 —— 这种错只能靠启动期算一遍才发现。

        允许 `预算 > 超时`（墙钟是权威，多留的轮询次数不会被用到），
        但 `预算 < 超时 × 0.8` 说明调小 `max_polls` 的人真正改变的是超时语义，
        必须显式改 `generation_timeout_sec`。
        """
        budget = self.generation_max_polls * self.generation_poll_interval_sec
        if budget < self.generation_timeout_sec * 0.8:
            raise ValueError(
                f"轮询预算不足：GENERATION_MAX_POLLS({self.generation_max_polls}) × "
                f"GENERATION_POLL_INTERVAL_SEC({self.generation_poll_interval_sec}) "
                f"= {budget:.0f} 秒，撑不到 GENERATION_TIMEOUT_SEC="
                f"{self.generation_timeout_sec} 秒。请调大轮询次数，"
                f"或显式调小超时时间（两者语义不同，不要只改一个）"
            )
        # 反向的失配也要挡住：间隔大到「墙钟只够问几次」时，任务会在结果回来
        # 之前就被墙钟掐死，而配置看上去完全正常 —— 900 次 × 600 秒 ≫ 1800 秒，
        # 上面的守卫照样放行，但 1800 秒只够问 3 次。
        affordable = int(
            self.generation_timeout_sec / max(self.generation_poll_interval_sec, 0.001)
        )
        if affordable < _MIN_AFFORDABLE_POLLS:
            raise ValueError(
                f"轮询间隔过慢：GENERATION_TIMEOUT_SEC={self.generation_timeout_sec} 秒 "
                f"按 GENERATION_POLL_INTERVAL_SEC={self.generation_poll_interval_sec} "
                f"只够问 {affordable} 次（至少要 {_MIN_AFFORDABLE_POLLS} 次）。"
                f"间隔一大，墙钟会先于结果回来把任务掐死。请调小间隔，"
                f"或显式调大超时时间"
            )
        return self

    @model_validator(mode="after")
    def _guard_production(self) -> Settings:
        """生产启动前的硬性检查：宁可起不来，也不要裸奔上线。

        这类配置错误的典型剧本是「照着 .env.example 部署」，
        出错后日志里看不出任何异常，因此必须挡在启动期。
        """
        if self.app_env != "prod":
            return self

        problems: list[str] = []
        if self.allow_anonymous:
            problems.append("ALLOW_ANONYMOUS 必须为 false（匿名请求会拿到超级权限）")
        if self.jwt_secret.startswith(_WEAK_SECRET_PREFIXES):
            problems.append("JWT_SECRET 仍是样例值，请用 `openssl rand -hex 32` 生成")
        elif len(self.jwt_secret.encode()) < _MIN_SECRET_BYTES:
            problems.append(f"JWT_SECRET 长度不足 {_MIN_SECRET_BYTES} 字节")
        # 主密钥派生的密钥用 HKDF，没有盐也没有拉伸：口令弱 = 拿到库备份就能
        # 离线暴力破解全部供应商密钥。所以弱口令要在启动期就挡住。
        #
        # 「缺主密钥」（空值）**不在这里拦**：没用到运行时配置的部署根本不需要它，
        # 硬拦会让无关部署起不来；那种情况由 `doctor` 报「未配置 CONFIG_SECRET_KEY」。
        if self.config_secret_key:
            weak = False
            if self.config_secret_key.startswith(_WEAK_SECRET_PREFIXES):
                problems.append(
                    "CONFIG_SECRET_KEY 仍是样例值，请用 `app config gen-key` 生成"
                )
                weak = True
            elif len(self.config_secret_key.encode()) < _MIN_SECRET_BYTES:
                problems.append(f"CONFIG_SECRET_KEY 长度不足 {_MIN_SECRET_BYTES} 字节")
                weak = True
            if self.config_secret_key == self.jwt_secret:
                problems.append(
                    "CONFIG_SECRET_KEY 不能与 JWT_SECRET 相同：一个泄露就同时废掉两样"
                )
                weak = True
            if weak:
                # 这条不是「换个值就好」：HKDF 从口令派生、没有换密钥的再包装机制，
                # 换主密钥 = 库里已加密的配置全部解不开（只能重新导入）。
                # 不说清楚，运维会把它当成「补一个配置项」。
                problems.append(
                    "注意：更换 CONFIG_SECRET_KEY 会让库里已加密的配置全部解不开"
                    "（需要重新导入），所以第一次就要配对"
                )
        if "*" in self.cors_origins:
            problems.append("CORS_ORIGINS 不允许通配 *，请写具体来源")
        if self.debug:
            problems.append("DEBUG 必须为 false")
        if problems:
            raise ValueError("生产环境配置不安全：" + "；".join(problems))
        return self


_settings = Settings()


def get_settings() -> Settings:
    """进程内单例。**不要直接 `Settings()`**：那会得到第二套配置。

    这里刻意不是 `lru_cache`：`cache_clear()` 之后 `get_settings()` 会返回**新对象**，
    而所有 `from core.config import settings` 过的地方还绑在旧对象上——
    症状是「改了环境变量，一半代码生效、一半不生效」，而且看起来完全不合理。
    要重读环境变量请用 `reload_settings()`。
    """
    return _settings


def reload_settings() -> Settings:
    """按当前环境变量重建配置，并**原地**刷新单例。

    为什么是原地刷新而不是换对象：见 `get_settings` 的说明。原地刷新之后，
    所有已经 import 过 `settings` 的模块会一起看到新值——「一个进程只有一份配置」
    这件事必须始终成立，否则排查配置问题时看到的现场是自相矛盾的。

    **不重建 `@lru_cache` 派生的单例**（`get_archive_storage()`、`get_event_bus()`、
    `get_rate_limiter()`、`get_leader_elector()`、`get_model_router()` 等 10 个）。
    这些对象在第一次取用时就把 `settings` 里的值读走了：改了 `ARCHIVE_ROOT`
    再 reload，`settings.archive_root` 是新值，但归档盘实例还指着旧目录。

    例外是「**从配置值派生的纯函数**」（`parsed_overrides()`）：那里没有「对象
    持有旧配置」，只有一份可以由新配置重算的缓存，所以它跟着一起清。判据是
    「清掉之后下一次调用会按新配置重新算吗」—— 会，就该清。

    这不是「忘了清缓存」，而是分层决定的：`core` 不能反向 import `infra` 去调
    `cache_clear()`。所以它只承诺「配置值刷新」，不承诺「派生对象重建」——
    需要换驱动/换目录的场景请重启进程（运维脚本 `app migrate-storage` 也是这么做的）。

    测试里要临时改配置，**优先 monkeypatch 那个单例对象的属性**
    （`monkeypatch.setattr(get_archive_settings(), "root", tmp)`），而不是 `setenv`
    之后指望 reload 生效——后者会得到「一半新一半旧」的现场。
    """
    fresh = Settings()
    for name in type(fresh).model_fields:
        setattr(_settings, name, getattr(fresh, name))
    # 有一类 lru_cache **必须**跟着清：它不是「对象持有了旧配置」，而是
    # 「从配置值派生的纯函数」。`parsed_overrides()` 就是这种 —— 不清的话，
    # `RATE_LIMIT_OVERRIDES` 改了、`settings.rate_limit_overrides` 是新值，
    # 而限流仍按旧覆盖执行（`resolve_budget` 每次都读这个缓存）。
    #
    # 函数级 import：`core.ratelimit` 在模块级 import 了 `core.config`，
    # 顶层互相 import 会成环。
    from core import ratelimit as _ratelimit

    _ratelimit.parsed_overrides.cache_clear()
    return _settings


settings = _settings

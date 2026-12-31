"""部署自检：把「跑起来才发现」的隐式前提变成一条条可查的结论。

README 里那些人肉约定最容易在切 S3 时出事：

- 桶要私有 + 配 CORS —— 服务端测不了 CORS，但能明确提示；
- 发布版号的 CAS 依赖 `If-None-Match` 条件写 —— 某些 S3 兼容实现**静默忽略**
  这个头。一旦忽略，两个实例会同时写成功，而日志里一句错都没有；
- 归档索引在 DB、模板 worker 读 JSON 镜像 —— 两边不一致时模板会「看得见、
  用不了」。

`app doctor` 与 `app verify-blobs` 共用 `infra/archive/integrity.py`，避免两处
抽样逻辑漂移。所有检查都是只读的，唯一例外是条件写探针（写完立即删除）。
"""

from __future__ import annotations

import asyncio
import urllib.error
import urllib.request
from collections.abc import Awaitable, Callable
from contextlib import suppress
from dataclasses import dataclass, field

from api.module import Level
from core.config import settings
from infra.archive import get_archive_storage
from infra.archive.integrity import verify_blobs
from infra.queue.base import StatsCapable

_CAS_PROBE = "catalog/locks/_doctor_cas.json"

__all__ = ["Check", "DoctorReport", "run_doctor"]


@dataclass(frozen=True)
class Check:
    name: str
    level: Level
    message: str


@dataclass
class DoctorReport:
    checks: list[Check] = field(default_factory=list)

    def add(self, name: str, level: Level, message: str) -> None:
        self.checks.append(Check(name, level, message))

    @property
    def failures(self) -> list[Check]:
        return [c for c in self.checks if c.level == "FAIL"]

    @property
    def warnings(self) -> list[Check]:
        return [c for c in self.checks if c.level == "WARN"]

    def render(self) -> str:
        lines = [f"[{c.level:4}] {c.name:24} {c.message}" for c in self.checks]
        lines.append(
            f"共 {len(self.checks)} 项：失败 {len(self.failures)}、"
            f"警告 {len(self.warnings)}"
        )
        return "\n".join(lines)


def _check_ports(report: DoctorReport) -> None:
    """CLI 默认不发现模块，注入口就不会注册 —— 自检必须先加载它们。

    这里核的是 **fail-closed** 注入口。它们的共同点：没注册时系统照常启动、
    接口照常返回 200，只是功能**静默半残**——所以只能靠自检把人叫回来。

    - `ports.library_references`：`library_assets.id` 的引用来源不齐 → v2 资产的
      「彻底删除」不再被拦（不可逆的数据错误）。
      v1 的 `ports.references` 随 `assets` 表于 2026-11-13 下线，只剩这一条。
    - `library-ingest`：生成成功但写不进草稿箱（用户看到「完成」，库里总是空的）
    - `model-generation`：下游模块（模板/分镜）发起不了生成

    只核 references 那一个是不够的：另外两个缺了之后，`app doctor` 一片绿，
    而线上表现是「功能不见了」。这类问题排查成本极高，因为没有任何报错。
    """
    from api.discovery import discover_modules
    from app import load_extension_points
    from core.audit import has_audit_sink
    from core.ports.library_ingest import has_library_ingest
    from core.ports.library_references import (
        declared_library_reference_sources,
        library_reference_count,
        library_reference_gaps,
    )
    from core.ports.model_generation import has_model_generation

    # CLI 不跑 lifespan，两个扩展点都要手动装配；否则会误报「审计未注册」
    load_extension_points()
    specs = discover_modules()

    # 不再「数够 2 个就 PASS」：那对第三个来源漏登记毫无察觉，而失败方向是永久丢数据。
    # 现在对账 ModuleSpec 声明集合 vs 实际注册集合，缺一即 FAIL。
    library_gaps = library_reference_gaps()
    declared = declared_library_reference_sources()
    module_names = {spec.name for spec in specs}
    undeclared = sorted(
        name
        for name, module in declared.items()
        if not module.startswith("_") and module not in module_names
    )
    if library_gaps:
        report.add(
            "ports.library_references",
            "FAIL",
            "资产的彻底删除会被拒绝：" + "；".join(library_gaps),
        )
    elif undeclared:
        report.add(
            "ports.library_references",
            "WARN",
            f"{library_reference_count()} 个来源已注册，但这些来源没有 ModuleSpec 声明："
            + "、".join(undeclared),
        )
    else:
        report.add(
            "ports.library_references",
            "PASS",
            f"{library_reference_count()} 个引用来源齐全且全部有声明（fail-closed 生效）",
        )

    if has_audit_sink():
        report.add("ports.audit", "PASS", "审计写入端已注册")
    elif settings.app_env == "prod":
        report.add("ports.audit", "FAIL", "生产环境审计写入端未注册，留痕会全部丢失")
    else:
        report.add("ports.audit", "INFO", "审计写入端未注册（非生产环境允许）")

    # 这两条不分环境：缺了就是「功能静默消失」，开发环境更需要看见——
    # 开发环境恰恰是它最容易被踩到的地方（草稿箱一直是空的，就是这么来的）。
    if has_library_ingest():
        report.add("ports.ingest", "PASS", "生成结果入库端已注册")
    else:
        report.add(
            "ports.ingest",
            "FAIL",
            "没有模块注册 LibraryIngest：生成结果写不进草稿箱，"
            "用户会看到「生成完成」而资产库里什么都没有",
        )

    if has_model_generation():
        report.add("ports.generation", "PASS", "统一生成接口已注册")
    else:
        report.add(
            "ports.generation",
            "FAIL",
            "没有模块注册 ModelGeneration：模板/分镜等下游模块发起不了生成",
        )


def _check_assembly(report: DoctorReport) -> None:
    """模块声明 vs 运行时注册，双向对账。

    启动期只拦「声明了没注册」（那是漏副作用 import 的唯一信号）。这里两个方向
    都看：反向那种不影响运行，但意味着清单不全——下一个读 `app modules` 的人
    看不到这个 handler 属于谁，改动时不知道该去哪个模块找。
    """
    from api.assembly import assembly_gaps
    from app import collect_assembly

    specs, jobs, periodic = collect_assembly()
    gaps = assembly_gaps(specs, jobs=jobs, periodic=periodic)
    missing = [gap for gap in gaps if gap.fatal]
    unnamed = [gap for gap in gaps if not gap.fatal]

    if missing:
        report.add("runtime.assembly", "FAIL", "；".join(str(g) for g in missing))
    elif unnamed:
        report.add("runtime.assembly", "WARN", "；".join(str(g) for g in unnamed))
    else:
        report.add(
            "runtime.assembly",
            "PASS",
            f"{len(jobs)} 个 job handler、{len(periodic)} 个周期任务全部有模块声明",
        )


def _check_archive_storage(report: DoctorReport) -> None:
    storage = get_archive_storage()
    try:
        storage.list_keys("catalog", suffix=".json")
    except Exception as exc:  # noqa: BLE001 - 自检要报告而不是崩掉
        report.add("archive.connect", "FAIL", f"归档存储不可达：{type(exc).__name__}: {exc}")
        return
    report.add(
        "archive.connect",
        "PASS",
        f"驱动 {type(storage).__name__} 可达（ARCHIVE_DRIVER={settings.archive_driver}）",
    )

    # 条件写是发布版号 CAS 的唯一支点：被静默忽略时不会有任何运行期报错
    try:
        # 清残留探针也要在 try 里：只有读权限 / 删除瞬断时不能把整份自检打崩
        storage.remove(_CAS_PROBE)
        first = storage.create(_CAS_PROBE, {"probe": True})
        second = storage.create(_CAS_PROBE, {"probe": True})
    except Exception as exc:  # noqa: BLE001
        report.add("archive.cas", "FAIL", f"条件写探针异常：{type(exc).__name__}: {exc}")
        return
    finally:
        # 探针清理失败不该盖掉真正的结论
        with suppress(Exception):
            storage.remove(_CAS_PROBE)
    if first and not second:
        report.add("archive.cas", "PASS", "条件写生效，多实例发布不会撞出同版号")
    else:
        report.add(
            "archive.cas",
            "FAIL",
            f"条件写失效（first={first}, second={second}）：服务端忽略了 If-None-Match，"
            "发布 CAS 会静默退化",
        )

    if settings.archive_driver == "local":
        report.add("archive.cors", "INFO", "本地驱动无需 CORS")
    else:
        url = storage.download_url(_CAS_PROBE)
        if not url:
            report.add("archive.cors", "FAIL", "远端驱动没有生成预签名地址")
        else:
            report.add(
                "archive.cors",
                "INFO",
                "远端桶需配 CORS（AllowOrigin=前端来源、AllowMethods=GET,HEAD、"
                "ExposeHeaders=Content-Length,Content-Range,ETag）；浏览器拿 307 后直连对象存储",
            )
            try:
                with urllib.request.urlopen(url, timeout=3) as response:  # noqa: S310
                    report.add("archive.presign", "PASS", f"预签名 GET 返回 {response.status}")
            except urllib.error.HTTPError as exc:
                # 探针已删除，404/NoSuchKey 说明签名被接受；403 是签名/权限真的错了
                level: Level = "FAIL" if exc.code in (401, 403) else "PASS"
                report.add(
                    "archive.presign",
                    level,
                    f"预签名返回 HTTP {exc.code}（探针已删，{exc.code} 属预期）"
                    if level == "PASS"
                    else f"预签名被拒绝：HTTP {exc.code}",
                )
            except Exception as exc:  # noqa: BLE001
                report.add(
                    "archive.presign", "WARN", f"预签名地址无法直连：{type(exc).__name__}: {exc}"
                )


def _check_workspace_and_blobs(report: DoctorReport, sample: int) -> None:
    from infra.archive.runs import orphan_pointers, pointer_ids

    storage = get_archive_storage()
    total = len(pointer_ids())
    missing = orphan_pointers()
    if missing:
        report.add(
            "archive.runs",
            "WARN",
            f"{len(missing)}/{total} 个档案只有指针、没有本机工作区；"
            "多实例部署要把 REPLACEMENT_RUNS_ROOT 指到共享盘",
        )
    else:
        report.add("archive.runs", "PASS", f"运行工作区可见 {total}/{total} 个档案")

    try:
        result = verify_blobs(storage, sample=sample)
    except Exception as exc:  # noqa: BLE001 - 自检要报告而不是崩掉
        report.add("archive.integrity", "FAIL", f"完整性巡检无法完成：{type(exc).__name__}: {exc}")
    else:
        report.add(
            "archive.integrity",
            "FAIL" if not result.healthy else "PASS",
            result.summary() + ("" if result.healthy else f"；损坏对象：{result.bad[:5]}"),
        )
    from core.coordination import get_leader_elector
    from infra.blob import client_cache_info

    elector = get_leader_elector()
    mode = elector.name
    if settings.library_trash_gc_enabled and mode == "local":
        report.add(
            "runtime.leader",
            "FAIL",
            "LIBRARY_TRASH_GC_ENABLED=true 但 LEADER_ELECTOR=local：多实例会各删一份。"
            "改成 backend（归档存储条件写租约），或确认全集群只有一个进程",
        )
    else:
        report.add(
            "runtime.leader",
            "PASS" if mode == "backend" else "INFO",
            f"周期任务选主={mode}；"
            f"回收站 GC={'开启' if settings.library_trash_gc_enabled else '关闭'}",
        )
    cache = client_cache_info()
    report.add(
        "storage.topology",
        "INFO",
        f"STORAGE_DRIVER={settings.storage_driver} / ARCHIVE_DRIVER={settings.archive_driver}"
        f" / LEADER_ELECTOR={mode}；共享 S3 client 缓存 {cache['currsize']} 个"
        f"（两条通路连接参数相同应为 1）",
    )


async def _check_cache_channel(report: DoctorReport) -> None:
    """缓存驱动真做一次读写往返。

    只报 `CACHE_DRIVER=memory` 没有意义：换成 Redis 后连不上，启动、健康检查、
    业务只读接口全都正常，直到限流开始每请求 500 才发现。这里用「写 → 读 → 删」
    证明它真的可用，而不是「配置看起来对」。
    """
    from infra import get_cache
    from infra.cache.base import cache_key

    probe = cache_key("doctor", "probe")
    try:
        cache = get_cache()
        await cache.set(probe, b"1", ttl=30)
        value = await cache.get(probe)
        await cache.delete(probe)
    except Exception as exc:  # 缓存驱动是可选依赖，故障不该让 doctor 自身崩溃
        report.add(
            "runtime.cache",
            "FAIL",
            f"CACHE_DRIVER={settings.cache_driver} 不可用：{exc}",
        )
        return
    if value != b"1":
        report.add(
            "runtime.cache",
            "FAIL",
            f"CACHE_DRIVER={settings.cache_driver} 读写不一致（写 1 读回 {value!r}）",
        )
        return
    report.add(
        "runtime.cache",
        "PASS",
        f"CACHE_DRIVER={settings.cache_driver}，读写往返正常；前缀 {settings.cache_key_prefix!r}",
    )


async def _check_queue_channel(report: DoctorReport) -> None:
    """队列：db 驱动要证明表真的可读写；memory 驱动在生产是「重启就丢任务」。

    只报驱动名没有意义。`QUEUE_DRIVER=db` 却没跑迁移时，启动、健康检查、接口
    全都正常，第一条任务入队才 500。这里真查一次在途数量，把这类部署事故拦在自检里。
    """
    from infra import get_queue

    try:
        queue = get_queue()
        depth = await queue.size()
    except Exception as exc:  # 队列是可选依赖，故障不该让 doctor 自身崩溃
        report.add(
            "runtime.queue",
            "FAIL",
            f"QUEUE_DRIVER={settings.queue_driver} 不可用：{exc}"
            "（db 驱动要先跑 alembic upgrade head 建表）",
        )
        return

    # 用鸭子类型而不是 isinstance：不想为了一个检查把 db 驱动 import 进来
    stats_fn = queue.stats if isinstance(queue, StatsCapable) else None
    if stats_fn is not None:
        stats = await stats_fn()
        detail = (
            f"QUEUE_DRIVER={settings.queue_driver}，在途 {depth} 条"
            f"（pending {stats.get('pending', 0)} / running {stats.get('running', 0)}），"
            f"死信 {stats.get('dead', 0)} 条；"
            f"租约 {settings.queue_lease_sec:g}s（执行中自动续租，长任务不会因超租约被重跑）"
        )
        if stats.get("dead"):
            report.add("runtime.queue", "WARN", detail + "。死信需人工确认后清理")
        else:
            report.add("runtime.queue", "PASS", detail)
        return

    detail = (
        f"QUEUE_DRIVER={settings.queue_driver}，在途 {depth} 条；"
        "重启会丢在途任务，跨实例不可见"
    )
    if settings.worker_enabled and settings.app_env == "prod":
        report.add("runtime.queue", "WARN", detail + "。生产建议 QUEUE_DRIVER=db")
    else:
        report.add("runtime.queue", "INFO", detail)


async def _check_schema_head(report: DoctorReport) -> None:
    """数据库模式是否停在迁移 head 上。

    开发/测试用 `Base.metadata.create_all` 建表，生产用 Alembic —— 两条路径。
    生产环境一旦是 create_all 建的（或升级时漏跑迁移），表现是「代码更新了、
    表还是旧的」，第一条访问新列的查询才 500。自检要在这里把它拦下。

    判据复用 `db.migrations.plan_schema_bootstrap()`：启动、建表、doctor
    三处对「这个库归谁管」的判断必须是同一个，否则会出现「doctor 说该跑迁移、
    启动却按 ORM 建了表」这种自相矛盾的状态——而矛盾的解法总是「把判据删掉」。
    """
    from db.migrations import SchemaAction, plan_schema_bootstrap
    from db.session import get_engine

    plan = await plan_schema_bootstrap(get_engine())
    if plan.forked:
        # 分叉必须 FAIL：这不是「状态不明确」，是 `upgrade head` **一定会失败**。
        # 判据里 `head` 会塌成空串，所以要用原始 head 列表判断，不能看 `plan.head`。
        report.add("schema.head", "FAIL", plan.reason)
        return
    if plan.action == SchemaAction.CREATE_ALL:
        level: Level = "FAIL" if settings.app_env == "prod" else "INFO"
        report.add(
            "schema.head",
            level,
            "库里没有 alembic_version：当前模式由 create_all 建立。"
            "生产必须用 `alembic upgrade head`，否则后续迁移无法增量执行",
        )
        return
    if plan.action == SchemaAction.UPGRADE:
        report.add(
            "schema.head",
            "FAIL",
            f"数据库停在 {plan.current}，迁移 head 是 {plan.head}："
            "先执行 `alembic upgrade head`",
        )
        return
    if plan.current == plan.head:
        report.add("schema.head", "PASS", f"数据库已到 head（{plan.head}）")
        return
    report.add("schema.head", "WARN", plan.reason)


async def _check_outbox_channel(report: DoctorReport) -> None:
    """outbox 是否有积压或彻底失败的事件。

    投递器是周期任务，坏了不会让任何接口报错——事件就这么静静地堆着，
    直到有人发现「通知没发出去」。这是自检必须覆盖的一类静默故障。
    """
    from sqlalchemy import func, select

    from db.outbox import OUTBOX_DELIVERED, OUTBOX_FAILED, OUTBOX_PENDING, OutboxEvent
    from db.session import get_session_factory

    try:
        async with get_session_factory()() as session:
            rows = await session.execute(
                select(OutboxEvent.status, func.count()).group_by(OutboxEvent.status)
            )
            counts = {str(status): int(count) for status, count in rows.all()}
    except Exception as exc:  # noqa: BLE001 - 迁移没跑时表不存在
        report.add("runtime.outbox", "WARN", f"读不到 outbox_events：{type(exc).__name__}: {exc}")
        return

    pending = counts.get(OUTBOX_PENDING, 0)
    failed = counts.get(OUTBOX_FAILED, 0)
    delivered = counts.get(OUTBOX_DELIVERED, 0)
    detail = f"待投递 {pending} / 已投递 {delivered} / 失败 {failed}"
    if not settings.outbox_enabled:
        report.add("runtime.outbox", "INFO", detail + "；OUTBOX_ENABLED=false，不会自动投递")
    elif failed:
        report.add(
            "runtime.outbox",
            "WARN",
            detail + f"；{failed} 条重试用尽，需人工确认后清理（事件已丢，业务侧要补偿）",
        )
    elif pending > settings.health_outbox_pending_limit:
        report.add(
            "runtime.outbox",
            "WARN",
            detail + f"；积压超过阈值 {settings.health_outbox_pending_limit}，检查投递器与订阅方",
        )
    else:
        report.add(
            "runtime.outbox",
            "PASS",
            detail + f"；每 {settings.outbox_dispatch_interval_sec:g}s 投递一轮",
        )


def _check_metrics_exposure(report: DoctorReport) -> None:
    if not settings.metrics_enabled:
        report.add("runtime.metrics", "INFO", "METRICS_ENABLED=false，/metrics 返回 404")
        return
    if settings.app_env == "prod" and not settings.metrics_token:
        report.add(
            "runtime.metrics",
            "WARN",
            "生产环境未设置 METRICS_TOKEN：/metrics 会返回 403，抓不到任何指标",
        )
        return
    auth = "Bearer token 校验" if settings.metrics_token else "非生产环境免鉴权"
    report.add("runtime.metrics", "PASS", f"GET /metrics 可抓取（{auth}）")


def _check_flags(report: DoctorReport) -> None:
    from core.flags import enabled

    flags = enabled()
    if not flags:
        report.add("runtime.flags", "INFO", "未声明功能开关")
        return
    detail = "、".join(
        f"{name}={'on' if value else 'off'}" for name, value in sorted(flags.items())
    )
    report.add("runtime.flags", "INFO", f"{len(flags)} 个开关：{detail}")


def _check_rate_limits(report: DoctorReport) -> None:
    """额度配置：解析得开是硬要求，对账得上才算绿。

    CLI 不走 `create_app()`，路由模块可能没被导入，`declared_scopes()` 就是空集。
    空集时**不做**未知 scope 检查，并如实说明——否则这里会天天报假警，
    下一个人就会开始忽略这一行（空检查必须显式承认自己是空的）。
    """
    from core.config import settings
    from core.ratelimit import declared_scopes, parsed_overrides, unknown_overrides

    try:
        overrides = parsed_overrides()
    except ValueError as exc:
        report.add("runtime.rate_limit", "FAIL", f"RATE_LIMIT_OVERRIDES 解析失败：{exc}")
        return

    known = declared_scopes()
    unknown = unknown_overrides(known) if known else []
    if unknown:
        report.add(
            "runtime.rate_limit", "FAIL", f"覆盖了不存在的 scope：{', '.join(unknown)}"
        )
        return
    if overrides:
        detail = "、".join(f"{name}={value}" for name, value in sorted(overrides.items()))
        report.add("runtime.rate_limit", "INFO", f"{len(overrides)} 条覆盖：{detail}")
    elif known:
        report.add("runtime.rate_limit", "INFO", "未覆盖额度，全部使用路由上的基线")
    else:
        report.add(
            "runtime.rate_limit", "INFO", "未覆盖额度；路由未导入，未做 scope 对账"
        )

    scale = settings.rate_limit_scale
    if scale != 1.0:
        note = "全关" if scale <= 0 else f"{scale:g}×"
        report.add(
            "runtime.rate_limit.scale", "WARN", f"整体倍率 {note}，线上额度与代码不同"
        )


def _check_db_pool(report: DoctorReport) -> None:
    """连接池参数：容量与「借不到要等多久」都该被看见。

    重点不是把数字念一遍，而是把**一个只在出事时才暴露的事实**提前说出来：
    池满了会等多久、PG 上有没有语句超时。这两项都是「不配也能跑」，
    所以永远不会有报错提醒你它们没配——直到某天一条慢查询把池占满。
    """
    from core.config import settings

    if settings.is_sqlite:
        # sqlite 没有语句超时的概念（`busy_timeout` 管的是等锁，不是语句时长），
        # 报了会让人以为设了就有用
        report.add(
            "runtime.db_pool",
            "INFO",
            f"sqlite：池 {settings.db_pool_size}+{settings.db_max_overflow}，"
            f"借不到等 {settings.db_pool_timeout:g}s；语句超时在此方言下不适用",
        )
        return

    detail = (
        f"池 {settings.db_pool_size}+{settings.db_max_overflow}，"
        f"借不到等 {settings.db_pool_timeout:g}s，连接复用上限 {settings.db_pool_recycle}s"
    )
    if settings.db_statement_timeout_ms <= 0:
        report.add(
            "runtime.db_pool",
            "WARN",
            detail + "；DB_STATEMENT_TIMEOUT_MS=0，一条慢查询可以一直占着连接把池占满",
        )
    else:
        report.add(
            "runtime.db_pool",
            "PASS",
            detail + f"，语句超时 {settings.db_statement_timeout_ms}ms",
        )


def _check_http_channel(report: DoctorReport) -> None:
    """出站 HTTP 只报配置，不发真实请求。

    doctor 会在没有外网的机器上跑，探测供应商连通性属于部署验收，不是自检。
    """
    from infra.http import get_http_settings

    config = get_http_settings()
    report.add(
        "runtime.http",
        "INFO",
        f"出站超时 {config.timeout_sec}s / 连接池 {config.max_connections}"
        f"；Worker 并发 {settings.worker_concurrency}"
        f"（连接池应不小于并发的 2 倍）",
    )


async def _check_runtime_settings(report: DoctorReport) -> None:
    """运行时配置库是否读得动、主密钥在不在。

    读不出来时运行时装作「什么都没配」：LLM 页面零供应商、白名单退回兜底，
    而启动、健康检查、只读接口全绿。这里把「能不能解密整表」变成一条可查的
    结论 —— 缺主密钥（`CONFIG_SECRET_KEY`）与库不可用是两种不同的处置。

    **空表 + 缺主密钥不能报 PASS**：密钥行还不存在只是「还没配密钥类配置」，
    而这台机器现在**写不了**任何密钥（store.write 会拒绝）。等真的去页面上
    填 API key 才 400，现场只会怀疑表单。所以报告一条 WARN 点名缺的那一项。
    表里已有密钥行时缺密钥仍然是 FAIL —— 那是「整表读不出来」，运行时会
    像整份配置都没了。
    """
    from core.config import get_settings
    from db.session import get_session_factory
    from infra.runtime_settings import store
    from infra.runtime_settings.crypto import SecretKeyMissing

    try:
        async with get_session_factory()() as session:
            revision = await store.read_revision(session)
            rows = await store.read_rows(session)
    except SecretKeyMissing as exc:
        report.add("runtime.config", "FAIL", f"密钥配置无法解密：{exc}")
        return
    except Exception as exc:  # noqa: BLE001 - 自检要报告而不是崩掉
        report.add("runtime.config", "FAIL", f"读取失败：{type(exc).__name__}: {exc}")
        return

    if not get_settings().config_secret_key.strip():
        if any(row.is_secret for row in rows.values()):
            # 理论上 `read_rows` 已经抛过 SecretKeyMissing；留着是为了「规则」本身
            # 可读：有密钥行 + 没主密钥 = 整表读不出来。
            report.add(
                "runtime.config",
                "FAIL",
                "未配置 CONFIG_SECRET_KEY：库里已有密钥类配置，解密整表会失败",
            )
            return
        report.add(
            "runtime.config",
            "WARN",
            f"未配置 CONFIG_SECRET_KEY：revision {revision}、{len(rows)} 项均非密钥，"
            "但密钥类配置的写入会被拒绝，页面填 API key 会报错；先跑 `app config gen-key`",
        )
        return

    report.add("runtime.config", "PASS", f"revision {revision}，共 {len(rows)} 项")


async def _load_runtime_snapshot() -> None:
    """把配置库快照加载进 resolver，再跑后面读配置的检查。

    `app doctor` 是 CLI，不走 lifespan，快照默认是空的：`config_fingerprint`
    与模块自检读到的都会是「一份谁都没在跑的默认配置」——发布收尾清掉 `.env`
    里已迁移的键之后，指纹就再也证明不了「现在生效的是哪一版」。

    失败不在这里报：`runtime.config` 那条会给出具体原因（缺主密钥 / 库不可用），
    而这里多报一条只会让人以为有两个问题。
    """
    from infra.runtime_settings.resolve import get_resolver

    with suppress(Exception):
        await get_resolver().refresh(force=True)


def _guard_sync(
    report: DoctorReport, name: str, check: Callable[[DoctorReport], None]
) -> None:
    """跑一项同步检查；它自己崩了要落一条 FAIL，而不是让整份 doctor 中断。"""
    try:
        check(report)
    except Exception as exc:  # noqa: BLE001 - 自检要报告而不是崩掉
        report.add(name, "FAIL", f"检查执行异常：{type(exc).__name__}: {exc}")


async def _guard_async(
    report: DoctorReport, name: str, check: Callable[[DoctorReport], Awaitable[None]]
) -> None:
    try:
        await check(report)
    except Exception as exc:  # noqa: BLE001 - 自检要报告而不是崩掉
        report.add(name, "FAIL", f"检查执行异常：{type(exc).__name__}: {exc}")


async def run_doctor(*, sample: int = 10) -> DoctorReport:
    """逐项隔离执行：任一项依赖不可用只影响自己，后面的检查照常跑完。

    app doctor 存在的意义就是「依赖出故障时告诉人哪里坏了」；旧写法里
    归档删除探针 / 归档不可达时的 pointer_ids / DB 不可达时的 schema 计划
    任何一处抛异常都会让整份报告一行不打印（审查 P2-13）。
    """
    report = DoctorReport()
    await _load_runtime_snapshot()
    _guard_sync(report, "ports", _check_ports)
    _guard_sync(report, "runtime.assembly", _check_assembly)
    await _guard_async(
        report, "archive.cas", lambda r: asyncio.to_thread(_check_archive_storage, r)
    )
    await _guard_async(report, "schema.head", _check_schema_head)
    await _guard_async(report, "runtime.cache", _check_cache_channel)
    await _guard_async(report, "runtime.queue", _check_queue_channel)
    await _guard_async(report, "runtime.outbox", _check_outbox_channel)
    _guard_sync(report, "runtime.metrics", _check_metrics_exposure)
    _guard_sync(report, "runtime.flags", _check_flags)
    _guard_sync(report, "runtime.ratelimit", _check_rate_limits)
    _guard_sync(report, "runtime.db_pool", _check_db_pool)
    await _guard_async(report, "runtime.config", _check_runtime_settings)
    _guard_sync(report, "runtime.http", _check_http_channel)
    await _guard_async(
        report,
        "archive.workspace",
        lambda r: asyncio.to_thread(_check_workspace_and_blobs, r, sample),
    )
    await _guard_async(report, "modules.doctor", _check_modules)
    return report


async def _check_modules(report: DoctorReport) -> None:
    """跑各模块自己声明的自检（`ModuleSpec.doctor`）。

    为什么不在本文件里写死这些检查：它们只对一个模块成立（「生图结果还是旧
    `/static` 地址吗」「归档用量离配额还有多远」）。写死在这里就等于框架反向
    import 业务模块——删掉那个模块，`app doctor` 直接 `ModuleNotFoundError`
    崩在半路，后面十几项一条都看不到；而手册第 0 节写着 api 不认识业务模块。

    异常单独兜：某个模块的自检抛了，只该让**这一条**变红，不该把整份报告打断。
    doctor 的用途就是「一次把所有问题列全」，一条检查失败反而吞掉其余 20 条，
    是工具本身最不该有的行为。
    """
    from api.discovery import active_modules

    for spec in active_modules():
        if spec.doctor is None:
            continue
        try:
            await spec.doctor(report)
        except Exception as exc:  # noqa: BLE001 - 一条自检失败不该拖垮整份报告
            report.add(
                f"module.{spec.name}",
                "FAIL",
                f"模块自检未完成：{type(exc).__name__}: {exc}",
            )


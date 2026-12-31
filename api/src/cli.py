"""命令行入口：`app <command>`。

app serve                          # 启动开发服务器
app init-db [--force]             # 建表：按判据走（归迁移管的库改跑迁移；--force 无条件建表）
app seed [--reset]                 # 灌演示数据
app create-admin --username admin  # 创建/修复超级管理员（生产首启必跑一次）
app modules                        # 列出已发现的模块与权限点
app models                         # 列出可用模型（供应商路由结果）
app config import-env [--dry-run] [--overwrite]  # 把 .env 运行时配置搬进数据库（0 键 = 非 0 退出）
app config export-env --out <file> [--include-secrets] [--force]  # 导出快照（默认脱敏），回滚用
app config gen-key                 # 生成 32 字节 base64 主密钥（CONFIG_SECRET_KEY）
app export-openapi                 # 导出接口契约（docs/ + 前端 TS 类型）
app migrate-storage                # 把本地 storage 根目录的对象搬进当前驱动（local → s3）
app migrate-archive                # 把本地归档根的内容搬进当前归档驱动（local → s3）
app verify-blobs [--all]           # 读回字节重算 sha256，报告损坏/缺失对象
app doctor                         # 部署自检：条件写、预签名、镜像一致性、完整性抽检
app jobs [--state dead] [--json]   # 看队列：在途/死信；--redrive <id> 重投、--drop <id> 删除
app runs-status                    # 运行工作区现状：多少档案只在本机可见
app backup [--out var/backups]     # 备份数据库（sqlite 快照 / postgres pg_dump）+ 清单
app restore --from-dir <dir> --force # 用备份覆盖当前库（先另存现场）
app new-module voice --label 配音   # 生成新模块脚手架
app meta [key]                     # 查看 app_meta 的运行期状态及其写入轨迹
```

下面这些命令**不在这个文件里**，由业务模块通过 `ModuleSpec.cli` 自己挂上来
（`app --help` 里能看到当前实际有哪些；`library` / `drivers` 就是这么来的）：

    create-admin / prune-logins / prune-sessions / sync-roles / purge-users  ← modules/identity

判据是「这条命令认不认识业务表」：`migrate-storage` 扫 schema 里所有 `*_url` 列、
`verify-blobs` 只读归档盘字节，都不认识业务模型，所以留在框架。
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:  # 只用于注解：命令行入口保持「用到才 import」，别把启动链拖长
    from infra.storage.base import ObjectStorage


def _cmd_serve(args: argparse.Namespace) -> None:
    import uvicorn

    uvicorn.run(
        "main:app",
        host=args.host,
        port=args.port,
        reload=args.reload,
    )


def _cmd_init_db(args: argparse.Namespace) -> None:
    """按 ORM 元数据建表。

    默认**跟着判据走**：库归 Alembic 管（有 `alembic_version`）就不建表——
    这是防止「表存在但版本号落后」的偏差再次发生的唯一办法。
    `--force` 才无条件建表，用它的人要自己负责后续 `alembic upgrade` 的冲突。
    """
    async def run() -> str:
        from db.migrations import SchemaAction, apply_schema_bootstrap
        from db.session import init_db

        if args.force:
            await init_db(force=True)
            return "数据表已按 ORM 元数据创建（--force：未按判据检查）"
        # 判据与实现在 db/migrations.py：启动期与 app seed 走同一份。
        plan = await apply_schema_bootstrap()
        if plan.action == SchemaAction.CREATE_ALL:
            return "数据表已按 ORM 元数据创建"
        if plan.action == SchemaAction.UPGRADE:
            return f"数据库已从 {plan.current} 升到 head（{plan.head}）"
        return f"未改动 schema：{plan.reason}"

    print(asyncio.run(run()))


def _cmd_seed(args: argparse.Namespace) -> None:
    """写入演示数据。

    `seed` 里的账号口令是**固定字符串**（`admin@12345` 等），一旦进生产就是
    一个已知口令的超级管理员。而部署脚本里「顺手跑一次 seed 初始化数据」很常见，
    所以这里必须按环境硬拒，不能只在注释里写「生产用 create-admin」（R6-06）。
    """
    from core.config import get_settings

    if get_settings().app_env == "prod" and not args.force:
        print(
            "生产环境拒绝写入演示数据：seed 会创建口令固定的账号。确需写入请显式加 --force",
            file=sys.stderr,
        )
        raise SystemExit(1)

    from seed import seed

    counts = asyncio.run(seed(reset=args.reset))
    print("演示数据已写入：", ", ".join(f"{k}={v}" for k, v in counts.items()))


def _cmd_meta(args: argparse.Namespace) -> None:
    """看 `app_meta` 里的状态：不传键列全部，传键看它怎么被改过来的。

    这张表存的是「上一次运行时系统认定的事实」（权限目录快照、功能开关…）。
    它过去只有最后写入者胜、没有痕迹，出问题只能翻日志猜；有了 `version` /
    `updated_by` / `app_meta_history`，这里就是排查入口。
    """
    from sqlalchemy import select

    from db.app_meta import AppMeta, history, read_entry
    from db.session import get_session_factory

    async def run() -> tuple[list[Any], Any, list[Any]]:
        async with get_session_factory()() as session:
            if not args.key:
                rows = list(
                    (await session.scalars(select(AppMeta).order_by(AppMeta.key))).all()
                )
                return rows, None, []
            entry = await read_entry(session, args.key)
            rows_ = await history(session, args.key, limit=args.limit)
            return [], entry, list(rows_)

    rows, entry, trail = asyncio.run(run())
    if args.key:
        if entry is None:
            print(f"{args.key}: 不存在")
            return
        print(f"{args.key}  v{entry.version}  最后写入 {entry.updated_by or '-'}")
        print(f"  {entry.value}")
        if trail:
            print("最近写入：")
            for item in trail:
                stamp = item.created_at.strftime("%Y-%m-%d %H:%M:%S")
                print(f"  {stamp}  v{item.version}  {item.actor or '-'}  {item.detail}")
        return
    if not rows:
        print("app_meta 是空的（还没有任何需要记住的运行期事实）")
        return
    for row in rows:
        updated = row.updated_at.strftime("%Y-%m-%d %H:%M")
        preview = row.value if len(row.value) <= 60 else row.value[:57] + "…"
        print(f"{row.key}  v{row.version}  {updated}  {row.updated_by or '-'}  {preview}")


def _cmd_modules(_: argparse.Namespace) -> None:
    from api.assembly import assembly_gaps, permission_gaps_for_modules
    from api.routing import iter_api_routes
    from app import collect_assembly
    from core.permissions import catalog
    from core.scheduler import periodic_jobs
    from generation import pipeline_kinds
    from workers import handler_names

    # 和 create_app() 共用同一份装配快照。CLI 曾经自己装配一遍，代价是
    # 「漏了副作用 import 的模块」在这里根本不出现，而命令看起来一切正常——
    # 于是这个「检查装配的命令」本身成了假阳性来源。
    specs, jobs, periodic = collect_assembly()
    gaps = assembly_gaps(specs, jobs=jobs, periodic=periodic)
    bad_permissions = permission_gaps_for_modules(specs, set(catalog.codes()))  # type: ignore[arg-type]

    width = max((len(",".join(sorted(s.permission_codes())) or "-") for s in specs), default=8)
    width = max(width, 8) + 2

    print(f"{'模块':<12}{'路由':<6}{'权限点':<{width}}说明")
    print("-" * (12 + 6 + width + 20))
    for spec in specs:
        perms = ",".join(sorted(spec.permission_codes())) or "-"
        # 走 `iter_api_routes`：用 include_router 聚合子路由的模块（template）
        # `router.routes` 里只有占位，直接 len() 会把 20 条接口报成 2 条。
        route_count = sum(1 for _ in iter_api_routes(spec.router.routes))
        print(f"{spec.name:<12}{route_count:<6}{perms:<{width}}{spec.description}")

    print()
    print(f"生成流水线：{pipeline_kinds() or '-'}")
    print(f"Job handler：{handler_names() or '-'}")
    print(f"周期任务：{', '.join(f'{j.name}({j.every:g}s)' for j in periodic_jobs()) or '-'}")
    print(f"权限点合计：{len(catalog)}")

    # 注入口是「可选依赖」：没接上不报错，但必须能从命令行看出来，
    # 否则「为什么离职的人还在跑任务」只能靠读代码发现（A3）
    from api.ports import port_status

    print()
    print("跨模块注入口：")
    for port, registered in port_status():
        state = "已注册" if registered else f"未注册（{port.when_unregistered}）"
        print(f"  {port.name:<20}{state:<12}{port.protocol:<24}{port.implementer}")

    # 先把清单打完整再判失败：这个命令的用途是「确认被识别」，
    # 装配合不上时最需要看到的恰恰是「实际有什么」，而不是一行报错。
    missing = [gap for gap in gaps if gap.fatal]
    if missing or bad_permissions:
        print(file=sys.stderr)
        if missing:
            print("装配不完整（声明了但没注册）：", file=sys.stderr)
            for gap in missing:
                print(f"  - {gap}", file=sys.stderr)
        if bad_permissions:
            print("权限码没有模块声明（超管能用、别人永远 403）：", file=sys.stderr)
            for code in bad_permissions:
                print(f"  - {code}", file=sys.stderr)
        raise SystemExit(1)


def _cmd_models(_: argparse.Namespace) -> None:
    from infra import get_model_router

    router = get_model_router()
    summary = router.summary()
    print("供应商：", ", ".join(summary["providers"]) or "-")
    print()
    print(f"{'模型 ID':<18}{'能力':<10}{'供应商':<14}{'展示名'}")
    print("-" * 60)
    for model in summary["models"]:
        print(
            f"{model['id']:<18}{str(model['capability']):<10}"
            f"{model['provider']:<14}{model['label']}"
        )


def _cmd_llm_check(args: argparse.Namespace) -> None:
    """部署验收：对 OpenAI 兼容端点发一次真实最小请求。

    不放进 doctor —— doctor 明确「不发真实请求、只报配置」（见
    `_check_http_channel` 的 docstring），在没外网的机器上也要能跑。
    连通性是部署验收，由人在这里显式触发。
    """
    import asyncio

    import httpx

    from core.exceptions import AppError
    from infra.llm import LlmMessage, LlmRequest, complete

    request = LlmRequest(
        model=args.model or "llm/default",
        messages=(LlmMessage("user", "只回复 OK 两个字，用于连通性检查"),),
        # 不给 max_tokens：M3.1 这类模型先烧 reasoning token，给 8 个会被吃光，
        # 用户看到「连通正常但回复是空的」，误以为文本解析坏了。
        # 连通检查要验的是「文本真的能取回来」，不是「HTTP 200」。
    )
    try:
        result = asyncio.run(complete(request))
    except AppError as exc:
        print(f"LLM 连通失败：{exc.message}", file=sys.stderr)
        raise SystemExit(1) from exc
    except httpx.HTTPError as exc:
        # 网络层异常没有包成 AppError（与驱动一致）；CLI 不把 traceback 甩给运维。
        print(f"LLM 连通失败：无法连接到供应商网关（{type(exc).__name__}）", file=sys.stderr)
        raise SystemExit(1) from exc
    print(f"LLM 连通正常：{result.model} · {result.finish_reason}")
    print(f"  模型：{result.platform_model or request.model}")
    print(f"  回复：{result.text[:80]}")
    print(
        f"  usage：prompt {result.usage.prompt_tokens}"
        f" / completion {result.usage.completion_tokens}"
    )


def _cmd_config_import_env(args: argparse.Namespace) -> None:
    """把 `.env` 里的运行时配置导入数据库。

    发布闸门：运行时改读数据库之后，`.env` 里的 `LLM_<NAME>_*` 与
    `LLM_MODEL_CHAIN` 没有任何其它入口，不导入就是「页面零供应商」。
    导入范围、跳过规则与校验都在 `runtime_config_cli`；这里只负责把失败
    翻译成一句能照着做的话（缺主密钥、值不合法、库不可用、CAS 冲突）。
    """
    from core.config import ENV_FILE
    from infra.runtime_settings.crypto import SecretKeyMissing
    from infra.runtime_settings.resolve import ConfigUnavailable
    from infra.runtime_settings.store import RuntimeConflict
    from runtime_config_cli import import_env

    try:
        report = asyncio.run(import_env(dry_run=args.dry_run, overwrite=args.overwrite))
    except SecretKeyMissing as exc:
        print(
            f"导入失败：{exc}。先用 `app config gen-key` 生成主密钥，"
            "注入所有副本的 CONFIG_SECRET_KEY 后再导入",
            file=sys.stderr,
        )
        raise SystemExit(1) from exc
    except RuntimeConflict as exc:
        # 连续 CAS 冲突（别的副本正在写配置）：没有任何一行落库，重跑一次就行。
        # 不翻译的话这里会是一条 traceback，而发布脚本只看得懂退出码。
        print(
            f"导入失败：{exc}。没有写入任何配置，稍后重跑一次即可"
            "（发布窗口内请先停掉页面上的配置修改）",
            file=sys.stderr,
        )
        raise SystemExit(1) from exc
    except ValueError as exc:
        print(f"导入失败：{exc}", file=sys.stderr)
        raise SystemExit(1) from exc
    except ConfigUnavailable as exc:
        print(f"导入失败：运行时配置不可用（{exc}），请检查数据库连接", file=sys.stderr)
        raise SystemExit(1) from exc

    if args.dry_run:
        print("dry-run：不写库（去掉 --dry-run 才真正导入）")
    if not report.keys:
        # 0 个键几乎总是「文件路径不对」：相对路径的 `.env` 按**当前工作目录**解析，
        # 在仓库根跑 `app config import-env` 会读到一份空文件却看起来一切正常。
        # 这是发布闸门：**必须非 0 退出**，否则发布脚本会把「什么都没导入」当成成功。
        # 幂等重跑（键都在、只是不需要再写）仍然退出 0——那种情况 `report.keys` 非空。
        print(
            f"没有可导入的键：确认 {ENV_FILE} 存在，且含运维页字段或 LLM_* 配置",
            file=sys.stderr,
        )
        raise SystemExit(1)
    verb = "将写入" if args.dry_run else "已写入"
    print(
        f"导入范围 {len(report.keys)} 个键，{verb} {len(report.to_write)} 个"
        f"（其中密钥 {len(report.secret)} 个）"
    )
    for label, keys in (
        ("跳过（由进程环境变量提供，写库也不生效）", report.skipped_env),
        ("跳过（库里已有，加 --overwrite 才覆盖）", report.skipped_existing),
    ):
        if not keys:
            continue
        print(f"{label}：{len(keys)} 个")
        for key in keys:
            print(f"  {key}")
    for key in report.to_write:
        print(f"  {key}{'（密钥）' if key in report.secret else ''}")


def _cmd_config_export_env(args: argparse.Namespace) -> None:
    """应急导出：默认脱敏，`--include-secrets` 才写明文（落盘权限 0600）。

    `--out` 指到 `ENV_FILE` 本身时默认拒绝（`export_env` 里判断）：那份文件是启动
    配置与 `import-env` 的输入，被一份快照覆盖之后，下一次启动读到的就是导出内容。
    """
    from infra.runtime_settings.crypto import SecretKeyMissing
    from runtime_config_cli import export_env

    try:
        count = asyncio.run(
            export_env(
                args.out, include_secrets=args.include_secrets, force=args.force
            )
        )
    except SecretKeyMissing as exc:
        print(f"导出失败：{exc}（脱敏导出不需要主密钥，但明文导出需要）", file=sys.stderr)
        raise SystemExit(1) from exc
    except ValueError as exc:
        print(f"导出失败：{exc}", file=sys.stderr)
        raise SystemExit(1) from exc

    print(f"已导出 {count} 个键 → {args.out}")
    if args.include_secrets:
        print(
            "注意：文件含明文密钥。用完请删除或转移到受控位置"
            "（新建文件按 0600 创建；Windows 的权限位语义有限，别指望它）"
        )
    else:
        print("密钥已脱敏（值写成了注释行）。回滚要完整文件时加 --include-secrets。")


def _cmd_config_gen_key(_: argparse.Namespace) -> None:
    """打印一把新的主密钥。

    提示写 stderr：stdout 只有那串 base64，方便直接 `$(...)` 取走。
    """
    from runtime_config_cli import gen_key

    print(gen_key())
    print(
        "把这一行填进所有副本的 CONFIG_SECRET_KEY（必须是同一个值）："
        "换掉它，库里已有的密钥就再也解不开。",
        file=sys.stderr,
    )


def _cmd_export_openapi(args: argparse.Namespace) -> None:
    """把 OpenAPI 固化成给前端用的四份文件（json / md / ts / permissions）。"""
    from openapi_export import DEFAULT_JSON, DEFAULT_MD, DEFAULT_PERMS, DEFAULT_TS, export

    targets = {
        "json": Path(args.out_json) if args.out_json else DEFAULT_JSON,
        "md": Path(args.out_md) if args.out_md else DEFAULT_MD,
        "ts": Path(args.out_ts) if args.out_ts else DEFAULT_TS,
        "perms": Path(args.out_perms) if getattr(args, "out_perms", "") else DEFAULT_PERMS,
    }
    try:
        status = export(
            json_path=targets["json"],
            md_path=targets["md"],
            ts_path=targets["ts"],
            perms_path=targets["perms"],
            check=args.check,
        )
    except SystemExit as exc:
        print(str(exc), file=sys.stderr)
        raise

    verb = {"written": "已写入", "unchanged": "无变化", "stale": "已过期", "missing": "缺失"}
    for kind, path in targets.items():
        print(f"{verb.get(status[str(path)], status[str(path)]):<8}{kind:<5}{path}")


def _cmd_migrate_storage(args: argparse.Namespace) -> None:
    """把本地存储目录里的对象按 key 搬进当前 `STORAGE_DRIVER`，并修正库里的旧地址。

    切驱动要做两件事，缺一件就露馅：

    1. **搬对象**。DB 里的 `storage_key` 不变，桶里却没有对象 —— 素材列表还在，
       点开 404。
    2. **把落库的旧地址剥成 key**。`image_jobs.output_url` 存的是生成那一刻
       `url_for()` 的产物（本地驱动下是 `/static/images/xxx.png`）。`/static` 只在
       本地驱动挂载（`app._mount_static`），切到 S3 之后这些历史地址直接没人应答。
       现在读路径只认 key（出参时按当前驱动现签），所以这一步是「把数据搬回
       驱动无关的形态」，跑完再换多少次驱动都不会失联。
    """
    from core.config import settings
    from infra import get_storage
    from infra.storage.migration import migrate_local_objects

    if settings.storage_driver == "local":
        print(
            "当前 STORAGE_DRIVER=local，目标就是源目录本身。"
            "先把 STORAGE_DRIVER 配成 s3（连同 S3_* 四项）再执行本命令",
            file=sys.stderr,
        )
        raise SystemExit(1)

    root = Path(args.root).resolve() if args.root else Path(settings.storage_local_root)
    if not root.is_dir():
        print(f"源目录不存在：{root}", file=sys.stderr)
        raise SystemExit(1)

    storage = get_storage()
    report = asyncio.run(
        migrate_local_objects(storage, root, dry_run=args.dry_run, delete_source=args.delete_source)
    )
    print(f"源目录：{root}")
    print(f"目标驱动：{settings.storage_driver}")
    for line in report.lines():
        print(line)

    if not args.dry_run and not args.skip_urls:
        rewritten, scanned = asyncio.run(_strip_legacy_urls(storage))
        print(f"  已把 {rewritten} 处落库地址剥成对象 key（候选 {scanned} 行）")

    if report.failed:
        raise SystemExit(1)


async def _strip_legacy_urls(
    storage: ObjectStorage,
    *,
    batch_size: int = 1000,
) -> tuple[int, int]:
    """把落库的旧绝对地址剥成对象 key；返回（改写数，**候选行数**）。

    以前各模块把 `url_for()` 的产物（`/static/images/xxx.png`）直接落库，现在只存
    key、地址在出参时按当前驱动现签。老值留着就等于把「生成那一刻的驱动」固化进
    数据：换一次驱动失联一次。

    **扫的是整张 schema，不是某张表**：这曾经是 `image_jobs.output_url` /
    `cover_url` 的专用修复，于是 CLI 为了它 `from modules.image.models import
    ImageJob`——删掉生图模块，`app migrate-storage` 就崩，而且下一个犯同样毛病的
    模块还得再来改一遍。判断标准很直白：**「库里存了本服务的绝对地址」是个
    跨模块的数据纪律，不是某个模块的私事**，所以按列名（`*_url`）扫全部表。

    只剥「本服务拼得出来的」前缀（当前驱动的 `url_for("")` 与静态前缀），
    供应商直链、`data:`、协议相对地址原样保留 —— 那些本来就不是我们的对象。

    ## 为什么分批

    早先的写法是「整表 `select(table)` 读进内存 → 逐行 `update`」：大库上内存
    随行数线性涨、每行一次往返；中途被打断就停在「对象搬完了、地址还没剥」的
    状态 —— 正是「切驱动后历史 `/static` 地址失联」。

    现在三件事一起改：

    - **只取主键与 `*_url` 列**（不再整行读）；
    - **用 `LIKE '前缀%'` 粗筛候选行**（锚定在开头，与 `_strip_prefix` 的判定
      口径一致）：大部分行的 url 列是空的，没必要把它们读进内存；
    - **按主键分批**（默认 1000 行一批），每批一次事务：往返次数与**候选行数**
      成正比（不是与表行数成正比），中断时最多丢掉最后一批。

    分页用**主键游标**（`WHERE pk > 上一批的最后一个 pk`）而不是 LIMIT/OFFSET：
    改写过的行不再命中 LIKE 过滤条件，用 OFFSET 会随行集变化而漏行。

    中断后重跑是安全的：已剥掉的地址不再匹配前缀 → 不会被二次处理。
    """
    from sqlalchemy import or_, select

    from core.config import settings
    from db.base import Base
    from db.session import get_session_factory

    prefixes = tuple(
        {
            settings.storage_public_base.rstrip("/") + "/",
            storage.url_for(""),
        }
    )
    rewritten = 0
    scanned = 0

    async with get_session_factory()() as session:
        for table in Base.metadata.sorted_tables:
            columns = [c for c in table.columns if c.name.endswith("_url")]
            if not columns:
                continue
            pk_columns = list(table.primary_key.columns)
            if not pk_columns:
                # 不再假设「每张表都有 id 列」：没有主键就没法定位行，
                # 静默跳过并提示（早先会在这里抛 AttributeError，整条命令崩掉）。
                print(f"  跳过没有主键的表：{table.name}")
                continue
            where = or_(
                *[
                    column.like(_like_prefix(prefix), escape="\\")
                    for column in columns
                    for prefix in prefixes
                ]
            )
            last_key: tuple[object, ...] | None = None
            table_rows = 0
            table_rewritten = 0
            while True:
                stmt = select(*pk_columns, *columns).where(where)
                if last_key is not None:
                    stmt = stmt.where(_pk_after(pk_columns, last_key))
                rows = (
                    await session.execute(
                        stmt.order_by(*pk_columns).limit(batch_size)
                    )
                ).mappings().all()
                if not rows:
                    break
                last_key = tuple(rows[-1][column.name] for column in pk_columns)
                table_rows += len(rows)
                scanned += len(rows)
                payload: list[dict[str, object]] = []
                for row in rows:
                    changes = {
                        column.name: key
                        for column in columns
                        if (key := _strip_prefix(row[column.name], prefixes)) is not None
                    }
                    if not changes:
                        continue
                    payload.append(
                        {
                            **{column.name: row[column.name] for column in pk_columns},
                            **changes,
                        }
                    )
                if payload:
                    await _bulk_update_by_pk(session, table, pk_columns, payload)
                    batch_rewritten = sum(len(item) - len(pk_columns) for item in payload)
                    table_rewritten += batch_rewritten
                    rewritten += batch_rewritten
                # 每批一次事务：中断时已完成的几批是完整的，不会停在半截状态
                await session.commit()
                if len(rows) >= batch_size:
                    print(
                        f"  {table.name}：已扫 {table_rows} 行，改写 {table_rewritten} 处",
                        flush=True,
                    )
            if table_rows:
                print(f"  {table.name}：候选 {table_rows} 行，改写 {table_rewritten} 处")

    return rewritten, scanned


def _like_prefix(prefix: str) -> str:
    """把前缀变成 LIKE 的模式（锚定在开头）。

    `%` 与 `_` 在 LIKE 里是通配符：域名里出现下划线（`my_cdn.example.com`）
    会让粗筛匹配得更宽 —— 那只是多读几行，不会漏行；但 `%` 会让整表都进候选集，
    所以转义掉。
    """
    escaped = prefix.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"{escaped}%"


def _pk_after(pk_columns: list[Any], last_key: tuple[object, ...]) -> Any:
    """「主键比上一批的最后一个更大」的谓词（字典序）。"""
    from sqlalchemy import and_, or_

    if len(pk_columns) == 1:
        return pk_columns[0] > last_key[0]
    branches = []
    for index, column in enumerate(pk_columns):
        equals = [pk_columns[i] == last_key[i] for i in range(index)]
        branches.append(and_(*equals, column > last_key[index]))
    return or_(*branches)


async def _bulk_update_by_pk(
    session: Any,
    table: Any,
    pk_columns: list[Any],
    payload: list[dict[str, object]],
) -> None:
    """按主键批量改写：一批一次往返。

    映射过的表走 ORM 的「按主键批量更新」（一条 executemany）；没映射的表
    （关联表之类）退回逐行 UPDATE —— 那种表通常没有 `*_url` 列，走不到这里。
    """
    from sqlalchemy import and_, update
    from sqlalchemy.orm import class_mapper

    try:
        entity = class_mapper(table).class_
    except Exception:  # noqa: BLE001 - 没映射的表退回逐行
        entity = None
    if entity is not None:
        await session.execute(
            update(entity).execution_options(synchronize_session=False), payload
        )
        return
    pk_names = {column.name for column in pk_columns}
    for item in payload:
        where = and_(*[column == item[column.name] for column in pk_columns])
        values = {key: value for key, value in item.items() if key not in pk_names}
        await session.execute(update(table).where(where).values(**values))


def _strip_prefix(value: str | None, prefixes: tuple[str, ...]) -> str | None:
    """命中前缀就返回剩余部分（对象 key），否则 `None`。"""
    if not value:
        return None
    for prefix in prefixes:
        if prefix and value.startswith(prefix):
            key = value[len(prefix) :]
            # `//host/...` 这类协议相对地址不是我们的对象
            return key if key and not key.startswith("/") else None
    return None


def _cmd_migrate_archive(args: argparse.Namespace) -> None:
    """把本地归档根的内容搬进当前归档驱动（`local → s3`），幂等。

    只搬**服务会读的对象**：`catalog/`（素材镜像、封装草稿与发布版本）、
    `blobs/`（素材字节）、`previews/`（缩略图与转码流）、`library/`（换内容寻址
    之前的旧 key，历史记录仍指向它）。

    `runs/` 不搬：那是执行器的工作区，必须留在本地（`REPLACEMENT_RUNS_ROOT`）。
    `inbox/`、`incoming/`、`trash/` 是人手投放/临时上传/回收目录，也不属于内容。
    """
    from core.config import settings
    from infra.archive import get_archive_storage, local_storage

    if settings.archive_driver == "local":
        print("当前归档驱动就是本地目录，没有可搬的目标；先把 ARCHIVE_DRIVER 切到 s3")
        raise SystemExit(2)
    target = get_archive_storage()
    source = local_storage()

    copied = skipped = failed = 0
    for prefix in ("catalog", "blobs", "previews", "library"):
        for key in source.list_keys(prefix):
            if target.exists(key):
                skipped += 1
                continue
            if args.dry_run:
                copied += 1
                continue
            try:
                if key.startswith("catalog/") and key.endswith(".json"):
                    target.write(key, source.read(key))
                else:
                    with source.materialize(key) as path:
                        target.copy(path, key)
            except Exception as exc:  # noqa: BLE001 - 单个对象失败不该中断整次迁移
                failed += 1
                print(f"  失败 {key}：{exc}", file=sys.stderr)
                continue
            copied += 1

    print(f"已复制 {copied} 个对象，已存在 {skipped} 个，失败 {failed} 个")
    if args.dry_run:
        print("（dry-run：未写入目标驱动）")
    if failed:
        raise SystemExit(1)


def _cmd_audit_events(args: argparse.Namespace) -> None:
    """查看最近的操作留痕：分享、撤回、回收站、彻底删除、封装发布。"""
    asyncio.run(_show_audit_events(args.action, args.limit, args.target))


async def _show_audit_events(action: str, limit: int, target: str) -> None:
    from sqlalchemy import desc, select

    from db.audit import AuditEvent
    from db.session import get_session_factory

    stmt = select(AuditEvent)
    if action:
        stmt = stmt.where(AuditEvent.action == action)
    if target:
        stmt = stmt.where(AuditEvent.target_id == target)
    stmt = stmt.order_by(desc(AuditEvent.created_at)).limit(limit)
    async with get_session_factory()() as session:
        rows = (await session.execute(stmt)).scalars().all()
    if not rows:
        print("没有匹配的留痕记录")
        return
    for row in rows:
        detail = row.detail[:120] + ("…" if len(row.detail) > 120 else "")
        print(
            f"{row.created_at:%Y-%m-%d %H:%M:%S}  {row.action:28} "
            f"actor={row.actor_id or '-':8} target={row.target_id}  {detail}"
        )


def _cmd_jobs(args: argparse.Namespace) -> None:
    """队列的可读入口：看、按 id 重投、按 id 删除。

    `db` 驱动把任务落进 `queued_jobs`，死信「留档给人看」——但在此之前没有地方能看：
    `app doctor` 只给一个数字，要看内容得自己写 SQL。而写 SQL 去 `DELETE` 正是这条
    命令要替掉的事：删错一行，表现是「某个任务凭空消失」，没有任何报错。

    只做三件事：看、重投一条、删除一条。**不做批量重投**：一次把几十条死信推回队列
    等于同时给供应商发几十个请求，那应该是一个人逐条确认的决定，不该是一条命令的默认。
    """
    asyncio.run(_jobs(args))


async def _jobs(args: argparse.Namespace) -> None:
    import json as jsonlib

    from sqlalchemy import desc, select

    from core.config import settings
    from db.jobs import QueuedJob
    from db.session import get_session_factory

    if settings.queue_driver != "db":
        print(
            f"QUEUE_DRIVER={settings.queue_driver}：只有 db 驱动把任务落库，这里查不到东西。\n"
            "内存驱动的「积压」只存在于进程内存里（重启即丢）——这也正是生产要用 db 的理由。"
        )
        raise SystemExit(2)

    async with get_session_factory()() as session:
        if args.drop:
            await _drop_job(session, args.drop, force=args.force)
            return
        if args.redrive:
            await _redrive_job(session, args.redrive)
            return

        limit = max(1, min(args.limit, 500))
        stmt = select(QueuedJob).order_by(desc(QueuedJob.created_at)).limit(limit)
        if args.state:
            stmt = stmt.where(QueuedJob.status == args.state)
        rows = (await session.execute(stmt)).scalars().all()

        if args.json:
            print(
                jsonlib.dumps(
                    [_job_as_dict(row) for row in rows],
                    ensure_ascii=False,
                    indent=2,
                    default=str,
                )
            )
            return
        if not rows:
            print("队列里没有匹配的记录")
            return
        for row in rows:
            lease = f"{row.lease_expires_at:%m-%d %H:%M:%S}" if row.lease_expires_at else "-"
            print(
                f"{row.status:8} {row.id}  {row.name:24} "
                f"attempts={row.attempts}/{row.max_attempts} "
                f"run_at={row.run_at:%m-%d %H:%M:%S} lease={lease}"
            )
            if row.last_error:
                print(f"         └ {row.last_error[:140]}")
        print(f"\n共 {len(rows)} 条（最多显示 {limit}）")
        print(
            "死信是留档用的：确认无害要重跑用 `app jobs --redrive <id>`，"
            "确认不要了用 `app jobs --drop <id> --force`。"
        )


def _job_as_dict(row: Any) -> dict[str, Any]:
    return {
        "id": row.id,
        "name": row.name,
        "status": row.status,
        "attempts": row.attempts,
        "max_attempts": row.max_attempts,
        "run_at": row.run_at,
        "lease_expires_at": row.lease_expires_at,
        "created_at": row.created_at,
        "last_error": row.last_error,
    }


async def _redrive_job(session: Any, job_id: str) -> None:
    """把一条死信重新排队。

    只允许死信：在途任务的重投等于让它被执行两遍，那是把人手伸进了 worker 的状态机。
    """
    from sqlalchemy import update

    from db.base import utcnow
    from db.jobs import JOB_DEAD, JOB_PENDING, QueuedJob

    row = await session.get(QueuedJob, job_id)
    if row is None:
        print(f"没有这个任务：{job_id}")
        raise SystemExit(1)
    if row.status != JOB_DEAD:
        print(
            f"{job_id} 现在是 {row.status}，不需要重投。"
            "在途任务由 worker 自己推进；重投会让同一件事被执行两遍。"
        )
        raise SystemExit(1)

    now = utcnow()
    # 条件更新：查状态与重投之间 worker 可能已把这一行领取为 running（或改过
    # 状态），只更新「此刻仍是 dead」的行并核对 rowcount；否则会把在跑任务重置
    # 为 pending 并清掉租约凭据，导致任务被中止后二次执行（审查 P2-14）。
    updated = await session.execute(
        update(QueuedJob)
        .where(QueuedJob.id == job_id, QueuedJob.status == JOB_DEAD)
        .values(
            status=JOB_PENDING,
            run_at=now,
            attempts=0,
            lease_expires_at=None,
            lease_token=None,
            last_error="",
            updated_at=now,
        )
    )
    if getattr(updated, "rowcount", 0) != 1:
        await session.rollback()
        print(
            f"{job_id} 在检查和重投之间已被 worker 领取为 running（或记录已变化），拒绝重投。"
        )
        raise SystemExit(1)
    await session.commit()
    print(f"已重投 {job_id}（{row.name}），attempts 归零")
    print(
        "注意：它成为死信之前可能已经产生了副作用（供应商扣费、文件已写），"
        "handler 必须自己幂等，队列不替你去重。"
    )


async def _drop_job(session: Any, job_id: str, *, force: bool) -> None:
    """删除一条队列记录。

    `running` 一律拒绝：那可能是别的实例正在执行的任务，删掉它等于让一个活着的 worker
    白跑，而它自己不会知道（回执时会发现凭据对不上，但那时活已经干完了）。
    """
    from sqlalchemy import delete

    from db.jobs import JOB_RUNNING, QueuedJob

    if not force:
        print("删除不可恢复：确认这条记录不再需要之后，加 --force 再跑一次。")
        raise SystemExit(1)
    row = await session.get(QueuedJob, job_id)
    if row is None:
        print(f"没有这个任务：{job_id}")
        raise SystemExit(1)
    if row.status == JOB_RUNNING:
        print(
            f"{job_id} 正在被某个 worker 执行（running），拒绝删除。\n"
            "崩溃留下的 running 行会在租约过期后被接手；要立刻处理请先停掉 worker。"
        )
        raise SystemExit(1)
    # 条件删除：查状态与删除之间，worker 可能把这一行领取为 running；
    # 只删「此刻仍不是 running」的行，避免把正在执行的队列记录删掉（审查 P2-6）。
    deleted = await session.execute(
        delete(QueuedJob).where(QueuedJob.id == job_id, QueuedJob.status != JOB_RUNNING)
    )
    if getattr(deleted, "rowcount", 0) != 1:
        await session.rollback()
        print(
            f"{job_id} 在检查和删除之间已被 worker 领取为 running（或记录已变化），拒绝删除。\n"
            "崩溃留下的 running 行会在租约过期后被接手；要立刻处理请先停掉 worker。"
        )
        raise SystemExit(1)
    await session.commit()
    print(f"已删除 {job_id}（{row.name}，状态 {row.status}）")


def _cmd_verify_blobs(args: argparse.Namespace) -> None:
    """读回字节重算摘要：key 既是命名也是校验和，不需要另存元数据。"""
    from infra.archive import get_archive_storage
    from infra.archive.integrity import verify_blobs

    report = verify_blobs(get_archive_storage(), sample=None if args.all else args.sample)
    print(report.summary())
    for key in report.missing:
        print(f"  [缺失] {key}")
    for key in report.corrupted:
        print(f"  [摘要不符] {key}")
    if not report.healthy and not args.lenient:
        raise SystemExit(1)


def _cmd_doctor(args: argparse.Namespace) -> None:
    from api.diagnostics import run_doctor

    report = asyncio.run(run_doctor(sample=args.sample))
    print(report.render())
    if report.failures:
        raise SystemExit(1)
    if args.strict and report.warnings:
        raise SystemExit(1)


def _cmd_backup(args: argparse.Namespace) -> None:
    from db.backup import BackupError, create_backup

    out_dir = Path(args.out).resolve()
    try:
        target, manifest = asyncio.run(create_backup(out_dir, note=args.note))
    except BackupError as exc:
        print(f"备份失败：{exc}", file=sys.stderr)
        raise SystemExit(1) from exc
    print(f"备份目录：{target}")
    print(f"  {manifest.summary()}")
    print("提示：对象存储里的字节不在这份备份里，请确认归档盘自身的版本化/复制策略。")


def _cmd_restore(args: argparse.Namespace) -> None:
    from db.backup import BackupError, restore_backup

    try:
        manifest = restore_backup(Path(args.from_dir).resolve(), force=args.force)
    except BackupError as exc:
        print(f"恢复失败：{exc}", file=sys.stderr)
        raise SystemExit(1) from exc
    print(f"已恢复：{manifest.created_at}（schema={manifest.schema_head or '未知'}）")
    print("请重启服务后再验证：连接池里可能还有指向旧文件的句柄。")


def _cmd_runs_status(_: argparse.Namespace) -> None:
    """运行工作区的部署形态，以及有多少历史档案在这台机器上打不开。

    T21 的落地：切到远端归档之后，索引指针在桶里、`run.json` 与成片在本地。
    任务列表照样能看到档案，点开却是「调用档案不存在」——不知道这个前提的人
    会当成数据丢了。这条命令把「多少档案只在本机可见」变成一句可查的话。
    """
    from infra.archive.runs import (
        orphan_pointers,
        pointer_ids,
        runs_root,
        workspace_needs_attention,
        workspace_note,
    )

    print(workspace_note())
    print(f"工作区根：{runs_root()}")
    if workspace_needs_attention():
        print("  这是默认的单机形态；多实例或换机器要共享，请设置 REPLACEMENT_RUNS_ROOT")

    total = len(pointer_ids())
    missing = orphan_pointers()
    print(f"归档登记 {total} 个档案，本机可见 {total - len(missing)} 个")
    if missing:
        print(f"以下 {len(missing)} 个只有指针、没有工作区（换机器后就是这个表现）：")
        for run_id in missing[:20]:
            print(f"  {run_id}")
        if len(missing) > 20:
            print(f"  ……另有 {len(missing) - 20} 个")


def _cmd_new_module(args: argparse.Namespace) -> None:
    from scaffold import ModulePlan, ScaffoldError, create_module

    plan = ModulePlan(
        name=args.name,
        label=args.label,
        perm=args.perm or args.name,
        slot=args.slot,
        group=args.group,
        with_generation=args.generation,
        capability=args.capability,
    )
    try:
        written = create_module(plan, Path(args.root).resolve())
    except ScaffoldError as exc:
        print(f"生成失败：{exc}", file=sys.stderr)
        raise SystemExit(1) from exc

    print(f"已创建模块 {plan.name}：")
    for path in written:
        print(f"  + {path.relative_to(Path(args.root).resolve())}")
    print()
    print("下一步：")
    print("  1. 补全 service.py 的业务逻辑（当前接口返回 501）")
    print(
        f"  2. 执行 alembic revision --autogenerate -m '{plan.name} init'，"
        "然后 alembic upgrade head"
    )
    print("     （漏了这步，测试环境照样绿，生产第一条查询就 no such column）")
    print("  3. 重启服务，`app modules` 应能看到该模块")
    print("  4. 权限点会自动并入内置角色（启动时补「新增」的），不需要再手工跑 sync-roles")
    print("     例外：老库第一次升到这一版会做一次全量补齐，见 docs/OPS.md「升级」")


def _register_module_commands(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """让每个模块把自己的运维命令挂上来（`ModuleSpec.cli`）。

    两条刻意的设计：

    1. **单个模块 import 失败不拖垮整个入口**。`app backup` / `app restore` 正是
       「出事时才跑」的命令，而那时候坏掉的可能就是某个模块。所以逐模块兜异常、
       打一行 stderr 后继续——丢几条运维命令，好过整个 CLI 起不来。
    2. **撞名要红**。模块想注册一个已经存在的命令名（比如 `backup`），框架命令就被
       业务模块顶掉了，只有用到的人才会发现。这里按解析器对象身份比对，一旦被替换
       立刻报错并**把原命令还原**（`RegistryError` 由上层兜住）。
       注意这个兜底是跨版本的：Python 3.13 的 argparse 自己抛
       `conflicting subparser`，而 3.11/3.12（`pyproject` 的 target）是**静默覆盖**；
       只写「信任 argparse」等于在 3.11 上留一个静默的洞。

    这个函数顺带也**保证了「命令执行时模块已发现」**：它跑在 `parse_args` 之前，
    所以任何模块命令执行时 `core.permissions.catalog` 与各注入口都已经填好了。
    没有这条保证的话，每个「要读目录 / 要引用检查器」的命令都得自己再调一次
    `discover_modules()`——漏一次就是静默拿到空目录（`sync-roles --prune-snapshot`
    会把整张权限快照抹掉）。代价是每条命令都要 import 一遍模块，实测约 0.8s。
    """
    from api.discovery import active_modules
    from core.exceptions import RegistryError

    try:
        specs = active_modules()
    except Exception as exc:  # noqa: BLE001 - 见函数说明第 1 条
        print(f"模块发现失败（{exc}），业务模块的运维命令不可用", file=sys.stderr)
        return

    for spec in specs:
        if spec.cli is None:
            continue
        snapshot = dict(sub.choices)
        try:
            spec.cli(sub)
        except Exception as exc:  # noqa: BLE001 - 见函数说明第 1 条
            print(
                f"模块 {spec.name} 的命令行注册失败（{exc}），它的运维命令将不可用",
                file=sys.stderr,
            )
            continue
        # 撞名检查**放在 try 之外**：它是配置错误，不是「某个模块加载失败」，
        # 吞掉它等于让模块的命令静默消失、退出码还是 0 —— CI 不会红，
        # 而框架命令（`backup` / `restore`）曾经被顶掉过。
        for name, parser_obj in snapshot.items():
            if sub.choices.get(name) is not parser_obj:
                # **把被顶掉的命令还回去再报错**：只检查不修复的话，框架命令
                # （`backup` / `restore` 这类救命命令）在那之后就已经是坏的，
                # 而报错只是打印一行——用户手里的 CLI 已经不能用了。
                sub.choices[name] = parser_obj
                raise RegistryError(
                    f"模块 {spec.name} 用命令名 {name!r} 覆盖了已有的命令"
                )


def main(argv: list[str] | None = None) -> int:
    from core.exceptions import RegistryError

    parser = argparse.ArgumentParser(prog="app", description="雨范 AI 短视频工作台后端")
    sub = parser.add_subparsers(dest="command", required=True)

    p_serve = sub.add_parser("serve", help="启动 API 服务")
    p_serve.add_argument("--host", default="0.0.0.0")
    p_serve.add_argument("--port", type=int, default=8080)
    p_serve.add_argument("--reload", action="store_true", help="代码变更自动重启")
    p_serve.set_defaults(func=_cmd_serve)

    p_init = sub.add_parser("init-db", help="按 ORM 元数据建表")
    p_init.add_argument(
        "--force",
        action="store_true",
        help="无条件按 ORM 建表，不问「这个库归不归 Alembic 管」"
        "（库里有 alembic_version 时慎用：会让版本号与实际表结构脱节）",
    )
    p_init.set_defaults(func=_cmd_init_db)

    p_seed = sub.add_parser("seed", help="写入演示数据")
    p_seed.add_argument("--reset", action="store_true", help="先清空现有数据")
    p_seed.add_argument(
        "--force",
        action="store_true",
        help="允许在 APP_ENV=prod 下写入（默认拒绝：演示账号口令是固定的）",
    )
    p_seed.set_defaults(func=_cmd_seed)


    p_meta = sub.add_parser(
        "meta",
        help="查看 app_meta 里的运行期状态（不传 key 列全部；传 key 看写入轨迹）",
    )
    p_meta.add_argument("key", nargs="?", default="", help="例如 permissions.catalog")
    p_meta.add_argument("--limit", type=int, default=20, help="轨迹条数，默认 20")
    p_meta.set_defaults(func=_cmd_meta)

    p_runs = sub.add_parser(
        "runs-status",
        help="运行工作区现状：位置、是否为跨机器共享、多少档案只在本机可见",
    )
    p_runs.set_defaults(func=_cmd_runs_status)

    p_modules = sub.add_parser("modules", help="列出已发现的模块与扩展点")
    p_modules.set_defaults(func=_cmd_modules)

    p_models = sub.add_parser("models", help="列出模型目录")
    p_models.set_defaults(func=_cmd_models)

    # 部署验收：真实发一条最小请求。不放进 doctor（它不发外网请求）。
    p_llm_check = sub.add_parser("llm-check", help="检查 OpenAI 兼容 LLM 端点连通性")
    p_llm_check.add_argument(
        "--model",
        default="",
        help="平台模型 id（默认 llm/default，即 LLM 配置页的默认模型/降级链）",
    )
    p_llm_check.set_defaults(func=_cmd_llm_check)

    p_config = sub.add_parser("config", help="运行时配置：导入 .env / 导出 / 生成主密钥")
    config_sub = p_config.add_subparsers(dest="config_action", required=True)
    # 只为了让 `--force` 的帮助文案写出**真实**的 .env 路径（`SETTINGS_ENV_FILE`
    # 可覆盖它，写死 ".env" 会让人对着另一份文件犯迷糊）。
    from core.config import ENV_FILE as _env_file

    p_config_import = config_sub.add_parser(
        "import-env", help="把 .env 中的运行时配置导入数据库（幂等，默认不覆盖）"
    )
    p_config_import.add_argument("--dry-run", action="store_true", help="只报告，不写库")
    p_config_import.add_argument(
        "--overwrite", action="store_true", help="覆盖库里已有的键（默认保留现有值）"
    )
    p_config_import.set_defaults(func=_cmd_config_import_env)

    p_config_export = config_sub.add_parser(
        "export-env", help="导出数据库配置到文件（默认脱敏，回滚用）"
    )
    p_config_export.add_argument("--out", required=True, help="输出文件路径")
    p_config_export.add_argument(
        "--include-secrets", action="store_true", help="连密钥明文一起导出（新建文件按 0600 创建）"
    )
    p_config_export.add_argument(
        "--force",
        action="store_true",
        help=f"允许把输出写到 {_env_file} 本身（默认拒绝：会把启动配置覆盖成一份快照）",
    )
    p_config_export.set_defaults(func=_cmd_config_export_env)

    p_config_key = config_sub.add_parser("gen-key", help="生成 32 字节 base64 主密钥")
    p_config_key.set_defaults(func=_cmd_config_gen_key)

    p_export = sub.add_parser(
        "export-openapi", help="导出接口契约（docs/openapi.json + docs/API.md + 前端 schema.ts）"
    )
    p_export.add_argument("--out-json", default="", help="OpenAPI JSON 输出路径")
    p_export.add_argument("--out-md", default="", help="Markdown 文档输出路径")
    p_export.add_argument("--out-ts", default="", help="前端 TS 类型输出路径")
    p_export.add_argument("--out-perms", default="", help="前端权限点常量输出路径")
    p_export.add_argument(
        "--check", action="store_true", help="只比对不写入，不一致时以非 0 退出（CI 用）"
    )
    p_export.set_defaults(func=_cmd_export_openapi)


    p_migrate = sub.add_parser(
        "migrate-storage",
        help="把本地 storage 目录的对象按 key 搬进当前驱动（切 s3 前跑一次）",
    )
    p_migrate.add_argument("--root", default="", help="源目录，默认取 STORAGE_LOCAL_ROOT")
    p_migrate.add_argument("--dry-run", action="store_true", help="只统计文件数，不写入")
    p_migrate.add_argument(
        "--delete-source",
        action="store_true",
        help="复制成功后删除源文件（默认保留：本地目录是回滚依据）",
    )
    p_migrate.add_argument(
        "--skip-urls",
        action="store_true",
        help="不改写落库的 /static 旧地址（只在明确要保留本地驱动可读时使用）",
    )
    p_migrate.set_defaults(func=_cmd_migrate_storage)


    p_archive = sub.add_parser(
        "migrate-archive",
        help="把本地归档根的内容（catalog/blobs/previews/library）搬进当前归档驱动，幂等",
    )
    p_archive.add_argument("--dry-run", action="store_true", help="只统计，不写入")
    p_archive.set_defaults(func=_cmd_migrate_archive)


    p_verify = sub.add_parser(
        "verify-blobs", help="读回字节重算 sha256，报告损坏或缺失的归档对象"
    )
    p_verify.add_argument("--all", action="store_true", help="全量校验（默认只抽样）")
    p_verify.add_argument("--sample", type=int, default=20, help="抽样个数（默认 20）")
    p_verify.add_argument("--lenient", action="store_true", help="发现损坏也不返回非零退出码")
    p_verify.set_defaults(func=_cmd_verify_blobs)


    p_doctor = sub.add_parser("doctor", help="部署自检：条件写、预签名、镜像一致性、完整性抽检")
    p_doctor.add_argument("--sample", type=int, default=10, help="完整性抽检个数（默认 10）")
    p_doctor.add_argument("--strict", action="store_true", help="有 WARN 也返回非零退出码")
    p_doctor.set_defaults(func=_cmd_doctor)

    p_audit = sub.add_parser("audit-events", help="查看最近的操作留痕（状态变更与发布）")
    p_audit.add_argument("--action", default="", help="按动作过滤，如 asset.archive.share")
    p_audit.add_argument("--target", default="", help="按对象 id 过滤")
    p_audit.add_argument("--limit", type=int, default=30, help="条数（默认 30）")
    p_audit.set_defaults(func=_cmd_audit_events)

    p_jobs = sub.add_parser(
        "jobs", help="查看队列（在途/死信），按 id 重投或删除死信"
    )
    p_jobs.add_argument(
        "--state", choices=("pending", "running", "dead"), default=None, help="只看某个状态"
    )
    p_jobs.add_argument("--limit", type=int, default=20, help="条数（默认 20）")
    p_jobs.add_argument("--json", action="store_true", help="输出 JSON（给脚本用）")
    p_jobs.add_argument("--redrive", metavar="ID", help="把一条死信重新排队（attempts 归零）")
    p_jobs.add_argument("--drop", metavar="ID", help="删除一条记录（需 --force）")
    p_jobs.add_argument("--force", action="store_true", help="确认执行 --drop")
    p_jobs.set_defaults(func=_cmd_jobs)

    p_backup = sub.add_parser(
        "backup", help="备份数据库（sqlite 一致快照 / postgres pg_dump）并写清单"
    )
    p_backup.add_argument("--out", default="var/backups", help="备份根目录（默认 var/backups）")
    p_backup.add_argument("--note", default="", help="备注，写进 manifest.json")
    p_backup.set_defaults(func=_cmd_backup)

    p_restore = sub.add_parser("restore", help="用备份覆盖当前库（会先把现场另存）")
    p_restore.add_argument("--from-dir", required=True, help="备份目录（含 manifest.json）")
    p_restore.add_argument(
        "--force", action="store_true", help="覆盖已有数据必须显式确认（postgres 下同理）"
    )
    p_restore.set_defaults(func=_cmd_restore)

    p_new = sub.add_parser("new-module", help="生成新模块脚手架")
    p_new.add_argument("name", help="模块名（snake_case），同时作为目录名与 pipeline kind")
    p_new.add_argument("--label", required=True, help="中文名，用于路由标签与权限名")
    p_new.add_argument("--perm", default="", help="权限前缀，默认与模块名相同")
    p_new.add_argument(
        "--slot",
        type=int,
        default=0,
        help="错误码号段 1-9，必填（0 为框架保留）；见 docs/EXTENDING.md 第 7 节",
    )
    p_new.add_argument("--group", default="业务", help="权限分组（用于角色配置界面）")
    p_new.add_argument("--generation", action="store_true", help="同时生成生成流水线骨架")
    p_new.add_argument(
        "--capability",
        default="",
        choices=["", "image", "video", "audio"],
        help="生成能力，--generation 时必填：决定请求交给哪一类供应商",
    )
    p_new.add_argument(
        "--root",
        default=".",
        help="项目根（必须含 src/modules；在 api/ 下执行，或显式传 --root api）",
    )
    p_new.set_defaults(func=_cmd_new_module)

    try:
        _register_module_commands(sub)
    except RegistryError as exc:
        # 撞名是配置错误，必须硬失败（退出码非 0），不能降级成一行警告
        print(f"命令行注册冲突：{exc}", file=sys.stderr)
        return 2

    args = parser.parse_args(argv)
    args.func(args)
    return 0


if __name__ == "__main__":
    sys.exit(main())

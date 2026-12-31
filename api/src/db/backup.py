"""备份与恢复：把「有没有备份」变成「备份能不能恢复」。

## 为什么不能只写一条 `cp app.db`

1. **sqlite 在 WAL 模式下不是单文件**：正在写的时候直接 `cp` 会拿到半份数据
   （页面已经写进 `-wal`，主文件还没 checkpoint）。必须用 sqlite 的 backup API，
   它保证复制出的是一致快照。
2. **备份没有清单就没有意义**：恢复的人需要知道「这份备份是哪个版本的模式、
   有多少行、什么时候、什么环境」。没有 `manifest.json`，你只能靠目录名猜。
3. **恢复是破坏性操作**：必须先留一份现场，否则「恢复了一个更旧的库」这件事
   本身无法回退。sqlite 留成 `<库文件>.pre-restore-*`；postgres 没有「库文件」可存，
   落到 `BACKUP_DIR` 下的 `backup-pre-restore-*`（它本身就是一份可恢复的备份，
   `app restore --from` 能直接用它回退）。

   postgres 的恢复还必须是**单事务**：`pg_restore --clean` 逐条 DROP 且各自提交，
   中途失败会停在「删了一半、建了一半」且不可回滚 —— `--single-transaction` 让它
   整体成功或整体回滚。

## 边界（写出来免得被当成万能工具）

- **对象存储里的字节不在备份范围内**。归档盘 / S3 桶的备份靠存储侧策略
  （版本化、跨区复制），本命令只负责「元数据与业务行」。恢复后如果对象也丢了，
  `app verify-blobs` 会告诉你哪些 key 不存在。
- **postgres 依赖 `pg_dump` / `pg_restore`**：默认从进程 PATH 找，也可用
  `BACKUP_PG_BIN_DIR` 显式指定客户端目录（Docker 化部署常用）。没找到就明确报错，
  不做「退化成 SQL 文本导出」这种半成品——那种备份在恢复时才发现不完整。
  **客户端版本不能高于服务端**：`pg_restore --single-transaction` 会下发
  `SET transaction_timeout`（PG 17 才有的参数），拿 PG 17 的客户端去恢复 PG 16 的库
  会直接失败（`unrecognized configuration parameter`）。
- **不自动重启服务**。恢复完请重启（连接池里还有指向旧文件的句柄）。
"""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import sqlite3
import subprocess
from contextlib import closing
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import text

from core.config import get_settings
from core.logging import get_logger
from core.scheduler import periodic

logger = get_logger(__name__)

MANIFEST_NAME = "manifest.json"
DB_FILE_NAME = "database.dump"


class BackupError(RuntimeError):
    """备份/恢复无法继续，消息面向使用者（CLI 直接打印）。"""


@dataclass
class BackupManifest:
    created_at: str
    app_env: str
    dialect: str
    file: str
    note: str = ""
    schema_head: str = ""
    tables: dict[str, int] = field(default_factory=dict)

    def summary(self) -> str:
        tables = "、".join(f"{name}={count}" for name, count in sorted(self.tables.items()))
        return (
            f"{self.created_at}（env={self.app_env}，{self.dialect}，"
            f"schema={self.schema_head or '未知'}）\n  表行数：{tables or '无'}"
        )


def _sqlite_path() -> Path:
    url = get_settings().db_url
    if ":memory:" in url:
        raise BackupError("内存库无法备份（DB_URL 指向 :memory:）")
    if "///" not in url:
        raise BackupError(f"无法从 DB_URL 解析 sqlite 文件路径：{url}")
    raw = url.split("///", 1)[1]
    path = Path(raw)
    return path if path.is_absolute() else Path.cwd() / path


def _pg_url() -> str:
    """把 SQLAlchemy 的异步 URL 换成 libpq 认识的 URL。"""
    url = get_settings().db_url
    for prefix in ("postgresql+asyncpg://", "postgres+asyncpg://"):
        if url.startswith(prefix):
            return "postgresql://" + url[len(prefix) :]
    if url.startswith("postgresql://"):
        return url
    raise BackupError(f"不支持的数据库 URL：{url.split('://')[0]}")


def _dump_sqlite(target: Path) -> None:
    source = _sqlite_path()
    if not source.exists():
        raise BackupError(f"数据库文件不存在：{source}")
    # sqlite3 的 backup API：在源库上加共享锁复制，得到一致快照；
    # 直接 shutil.copy 在 WAL 模式下可能漏掉尚未 checkpoint 的页。
    #
    # **必须用 closing() 包一层**：`with sqlite3.connect(...)` 里，连接对象是
    # 事务上下文管理器，`__exit__` 只 commit/rollback，**不 close**。连接要等引用
    # 计数归零才由 `__del__` 关闭，其间文件句柄一直开着——Windows 上这会挡住
    # 「恢复时替换数据库文件」，也会让每次备份漏一个 fd。CPython 的 `__del__`
    # 还会打一条 `ResourceWarning: unclosed database`，在 CI 日志里被标成 failure。
    try:
        with closing(sqlite3.connect(source)) as src, closing(sqlite3.connect(target)) as dst:
            src.backup(dst)
    except sqlite3.Error as exc:
        # sqlite 的原生异常（源库被写锁占用、文件不是合法库…）在这里包成
        # `BackupError`：CLI 只捕 `BackupError`，不包就是一条裸 traceback，
        # 使用者看到的是「Traceback…」而不是「备份失败：源库被锁」。
        raise BackupError(f"备份失败（{source}）：{exc}") from exc
    except OSError as exc:
        # 磁盘满、目标目录不可写…… 同上：不是 traceback，是一句能读的话。
        raise BackupError(f"备份失败（写入 {target}）：{exc}") from exc


def _restore_sqlite(source: Path) -> None:
    target = _sqlite_path()
    try:
        if target.exists():
            stamp = datetime.now(tz=UTC).strftime("%Y%m%d-%H%M%S")
            safety = target.with_name(f"{target.name}.pre-restore-{stamp}")
            shutil.copy2(target, safety)
            logger.info("恢复前现场已保留：%s", safety)
        target.parent.mkdir(parents=True, exist_ok=True)
        # 同上：`with sqlite3.connect(...)` 不关闭连接。恢复完必须立刻放开目标文件，
        # 否则「恢复成功」之后紧接着的任何 rename / 二次备份都可能撞上占用。
        with closing(sqlite3.connect(source)) as src, closing(sqlite3.connect(target)) as dst:
            src.backup(dst)
    except sqlite3.Error as exc:
        raise BackupError(f"恢复失败（{source} → {target}）：{exc}") from exc
    except OSError as exc:
        # 留现场那一步就失败（磁盘满、目录不可写）同样要包：CLI 只捕 BackupError。
        raise BackupError(f"恢复失败（写入 {target}）：{exc}") from exc


def _run(command: list[str], *, what: str) -> None:
    """跑一条外部命令，带超时。

    `timeout` 不是可选的礼貌：`pg_dump` 连着库、`pg_restore` 持着锁，两者在
    「TCP 半开」时都不会返回。这段代码跑在 `asyncio.to_thread` 里，而取消协程
    **不会**杀掉子进程，也不会回收那个线程——每小时攒一个，线程池满了之后
    连审计落库、预览派生这些无关的事都会排队。所以超时必须在这里生效：
    `subprocess.run` 会在超时时先 kill 子进程再抛 `TimeoutExpired`。
    """
    settings = get_settings()
    timeout = settings.backup_command_timeout_sec
    env = None
    command = list(command)
    bin_dir = settings.backup_pg_bin_dir.strip()
    if bin_dir:
        # Windows 的 CreateProcess 用**父进程** PATH 解析可执行文件名，subprocess 的
        # `env` 参数改不了这一点——只把目录塞进 env["PATH"] 照样 FileNotFoundError。
        # 所以显式目录必须解析成绝对路径；env 注入保留，让子进程能找到同目录的 DLL。
        # 服务由计划任务 / 容器 / 桌面启动器拉起时，继承的 PATH 未必有 PG 客户端。
        exe = Path(bin_dir) / (command[0] + (".exe" if os.name == "nt" else ""))
        if exe.is_file():
            command[0] = str(exe)
        env = os.environ.copy()
        env["PATH"] = f"{bin_dir}{os.pathsep}{env.get('PATH', '')}"
    try:
        completed = subprocess.run(
            command, capture_output=True, text=True, check=False, timeout=timeout, env=env
        )
    except FileNotFoundError as exc:
        raise BackupError(
            f"{what} 需要命令 `{command[0]}`，但 PATH 里没有"
            "（可配 BACKUP_PG_BIN_DIR 指向 pg_dump 所在目录）"
        ) from exc
    except subprocess.TimeoutExpired as exc:
        raise BackupError(
            f"{what} 超过 {timeout:.0f} 秒未返回，已终止（检查数据库连通性与 "
            f"BACKUP_COMMAND_TIMEOUT_SEC）：{command[0]}"
        ) from exc
    if completed.returncode != 0:
        raise BackupError(f"{what} 失败（exit={completed.returncode}）：{completed.stderr.strip()}")


async def _collect_metadata() -> tuple[str, dict[str, int]]:
    """读 schema 版本与各表行数。读不到的部分留空，不因此让备份失败。"""
    from db import registry
    from db.base import Base
    from db.session import get_session_factory

    registry.load_all_models()
    head = ""
    counts: dict[str, int] = {}
    async with get_session_factory()() as session:
        try:
            head = str(await session.scalar(text("SELECT version_num FROM alembic_version")) or "")
        except Exception:  # noqa: BLE001 - 用 create_all 建的库没有这张表
            head = ""
        for table in Base.metadata.sorted_tables:
            try:
                count = await session.scalar(text(f'SELECT count(*) FROM "{table.name}"'))
            except Exception:  # noqa: BLE001 - 表可能还没建
                continue
            counts[table.name] = int(count or 0)
    return head, counts


def _pre_restore_dump_pg() -> Path:
    """恢复前先 dump 一份现场（postgres），返回现场目录。

    sqlite 分支把现场存成 `<库文件>.pre-restore-<时间戳>`；postgres 没有「库文件」
    可存，落到 `BACKUP_DIR` 下 —— 目录名沿用 `backup-` 前缀，于是：

    - `app restore --from <这个目录>` 能直接把它恢复回去；
    - 保留期清理（`prune_backups`）照样按同一套规则管它，不会无限堆积。

    **代价要说清**：现场默认 7 天后会被保留期清理删掉（`BACKUP_RETENTION_DAYS`）——
    想回退就得趁早。这是有意的：一份没人认领的「恢复前现场」和一份没人认领的
    备份，在磁盘上的代价是一样的。

    清单里的表行数留空：这份现场是**恢复过程中**取的，恢复动作本身就在改库，
    此刻再统计行数既不准确也要额外一次全表扫描。
    """
    settings = get_settings()
    stamp = datetime.now(tz=UTC).strftime("%Y%m%d-%H%M%S")
    target_dir = Path(settings.backup_dir) / f"backup-pre-restore-{stamp}"
    target_dir.mkdir(parents=True, exist_ok=True)
    dump = target_dir / DB_FILE_NAME
    _run(
        ["pg_dump", "--format=custom", "--no-owner", "--file", str(dump), _pg_url()],
        what="pg_dump（恢复前现场）",
    )
    manifest = BackupManifest(
        created_at=datetime.now(tz=UTC).isoformat(timespec="seconds"),
        app_env=settings.app_env,
        dialect="postgresql",
        file=DB_FILE_NAME,
        note="恢复前现场（restore 之前的库状态）",
    )
    (target_dir / MANIFEST_NAME).write_text(
        json.dumps(asdict(manifest), ensure_ascii=False, indent=2), encoding="utf-8"
    )
    logger.info("恢复前现场已保留：%s", target_dir)
    return target_dir


async def create_backup(out_dir: Path, *, note: str = "") -> tuple[Path, BackupManifest]:
    """生成一份备份，返回备份目录与清单。"""
    stamp = datetime.now(tz=UTC).strftime("%Y%m%d-%H%M%S")
    target_dir = out_dir / f"backup-{stamp}"
    target_dir.mkdir(parents=True, exist_ok=True)
    dump = target_dir / DB_FILE_NAME

    settings = get_settings()
    dialect = "sqlite" if settings.is_sqlite else "postgresql"
    if settings.is_sqlite:
        # 走线程：backup API 会持读锁并逐页复制，库稍大就是几百毫秒到数秒的阻塞。
        # 在 CLI 里无所谓，但同一个函数现在也由周期任务调用——阻塞的是事件循环。
        await asyncio.to_thread(_dump_sqlite, dump)
    else:
        await asyncio.to_thread(
            _run,
            ["pg_dump", "--format=custom", "--no-owner", "--file", str(dump), _pg_url()],
            what="pg_dump",
        )

    head, tables = await _collect_metadata()
    manifest = BackupManifest(
        created_at=datetime.now(tz=UTC).isoformat(timespec="seconds"),
        app_env=settings.app_env,
        dialect=dialect,
        file=DB_FILE_NAME,
        note=note,
        schema_head=head,
        tables=tables,
    )
    (target_dir / MANIFEST_NAME).write_text(
        json.dumps(asdict(manifest), ensure_ascii=False, indent=2), encoding="utf-8"
    )
    logger.info("备份完成：%s", target_dir)
    return target_dir, manifest


def read_manifest(backup_dir: Path) -> BackupManifest:
    path = backup_dir / MANIFEST_NAME
    if not path.exists():
        raise BackupError(f"不是有效的备份目录（缺 {MANIFEST_NAME}）：{backup_dir}")
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeDecodeError) as exc:
        raise BackupError(f"备份清单无法读取：{path}（{type(exc).__name__}）") from exc
    if not isinstance(raw, dict):
        raise BackupError("备份清单格式不正确：不是 JSON 对象")
    dump_file = raw.get("file", DB_FILE_NAME)
    # file 会被直接拼成 backup_dir / file 交给 restore：只允许纯文件名，
    # 拒绝 ../ 与绝对路径（路径穿越，审查 P3-8）。
    # 分隔符必须同时按 POSIX 与 Windows 口径查：Linux 上 Path("C:\\x").name
    # 仍是整个字符串，不显式判反斜杠/盘符会让 Windows 绝对路径蒙混过关。
    if (
        not isinstance(dump_file, str)
        or not dump_file
        or Path(dump_file).name != dump_file
        or dump_file in (".", "..")
        or any(sep in dump_file for sep in ("/", "\\", "\x00"))
        or (len(dump_file) >= 2 and dump_file[1] == ":")
    ):
        raise BackupError(f"备份清单的 file 字段非法：{dump_file!r}")
    raw_tables = raw.get("tables") or {}
    if not isinstance(raw_tables, dict):
        raise BackupError("备份清单的 tables 字段格式不正确：不是对象")
    try:
        tables = {str(key): int(value) for key, value in raw_tables.items()}
    except (TypeError, ValueError) as exc:
        raise BackupError("备份清单的 tables 字段包含不可解析的计数") from exc
    return BackupManifest(
        created_at=raw.get("created_at", ""),
        app_env=raw.get("app_env", ""),
        dialect=raw.get("dialect", ""),
        file=dump_file,
        note=raw.get("note", ""),
        schema_head=raw.get("schema_head", ""),
        tables=tables,
    )


def restore_backup(backup_dir: Path, *, force: bool = False) -> BackupManifest:
    """用备份覆盖当前库。

    `force=False` 时只允许恢复到「当前还没有库」的环境（新建部署）。
    覆盖已有数据必须显式 `--force`：这个参数存在的意义是让执行者读一遍这句话。
    """
    manifest = read_manifest(backup_dir)
    settings = get_settings()
    current = "sqlite" if settings.is_sqlite else "postgresql"
    if manifest.dialect != current:
        raise BackupError(
            f"备份来自 {manifest.dialect}，当前是 {current}：跨方言恢复不受支持"
        )

    dump = backup_dir / manifest.file
    if not dump.exists():
        raise BackupError(f"备份文件缺失：{dump}")

    if current == "sqlite":
        target = _sqlite_path()
        if target.exists() and not force:
            raise BackupError(
                f"目标库已存在：{target}\n"
                "覆盖会丢数据。确认后加 --force（会先把现场另存为 .pre-restore-*）"
            )
        _restore_sqlite(dump)
    else:
        if not force:
            raise BackupError(
                "postgres 恢复会清空现有对象，确认后加 --force"
                "（会先把现场另存为一份备份到 BACKUP_DIR）"
            )
        # **现场先落地**：dump 失败 → 恢复中止，库原样不动。
        # 顺序不能反：先动库再想留现场，就没有现场可留了。
        _pre_restore_dump_pg()
        _run(
            [
                "pg_restore",
                "--clean",
                "--if-exists",
                # 单事务：--clean 逐条 DROP 且各自提交，中途失败会停在
                # 「删了一半、建了一半」且不可回滚；--single-transaction 让它
                # 整体成功或整体回滚（PG 16 上实测过，见 §16）。
                "--single-transaction",
                "--no-owner",
                "--dbname",
                _pg_url(),
                str(dump),
            ],
            what="pg_restore",
        )

    logger.info("恢复完成：%s", backup_dir)
    return manifest


# --------------------------------------------------------------------------- #
# 自动备份与保留期
# --------------------------------------------------------------------------- #
def prune_backups(out_dir: Path, *, retention_days: int) -> int:
    """删掉超过保留期的备份目录，返回删除数量。

    三条自我约束：

    1. **只认带 `manifest.json` 的 `backup-*` 目录**。别的目录一律不碰——
       把 `BACKUP_DIR` 指到 `var/` 这种大目录是很容易犯的错，靠通配符删会出人命。
    2. **按清单里的 `created_at` 判断，不看目录 mtime**。恢复演练时会把备份
       `cp` 到别处、mtime 变成今天，按 mtime 排序会把最老的那份当成最新的留着、
       把别的都删掉——正好删反。
    3. **`retention_days <= 0` 直接返回**，表示"永不清理"。宁可磁盘涨，也不做
       默认删除：删备份是不可逆的，只有显式配了天数才动手。
    """
    if retention_days <= 0 or not out_dir.is_dir():
        return 0

    cutoff = datetime.now(tz=UTC) - timedelta(days=retention_days)
    removed = 0
    for entry in sorted(out_dir.iterdir()):
        if not entry.is_dir() or not entry.name.startswith("backup-"):
            continue
        if not (entry / MANIFEST_NAME).exists():
            continue
        try:
            created = datetime.fromisoformat(read_manifest(entry).created_at)
        except (BackupError, ValueError):
            # 清单坏了就不删：这可能正是唯一一份还能看出问题的现场
            logger.warning("备份清单无法解析，跳过清理：%s", entry)
            continue
        if created.tzinfo is None:
            created = created.replace(tzinfo=UTC)
        if created >= cutoff:
            continue
        try:
            shutil.rmtree(entry)
        except OSError as exc:
            logger.warning("清理备份失败：%s（%s）", entry, exc)
            continue
        removed += 1
    if removed:
        logger.info("清理过期备份 %d 份（保留 %d 天）：%s", removed, retention_days, out_dir)
    return removed


@periodic(
    "core.backup",
    every=max(3600.0, get_settings().backup_interval_hours * 3600),
    immediate=False,
    # 多副本各备一份纯浪费磁盘与读锁，且不会换来确定性；抢不到租约这一轮跳过即可。
    # 与 `core.outbox` 的取舍相反——那边重复投递只是冗余，这边重复备份是实打实的成本。
    leader_only=True,
)
async def backup_loop() -> None:
    """周期入口：自动备份 + 清理过期备份。默认关闭，`BACKUP_AUTO_ENABLED=true` 打开。"""
    settings = get_settings()
    if not settings.backup_auto_enabled:
        return
    out_dir = Path(settings.backup_dir)
    try:
        _, manifest = await create_backup(out_dir, note=f"auto:{settings.app_env}")
    except Exception as exc:  # noqa: BLE001 - 周期任务的边界：任何失败都不该冒出去
        # 这里必须捕 `Exception` 而不是列几种类型：连不上库抛的是
        # `sqlalchemy.exc.OperationalError`、磁盘满抛 OSError、清单写失败抛别的，
        # 而这段代码的全部意义是「这一轮的清理不能被备份失败拖住」。
        # 只列几个类型时，恰好是出故障那天才发现漏了一个。
        logger.error("自动备份失败：%s: %s", type(exc).__name__, exc)
    else:
        logger.info(
            "自动备份完成：%s（schema=%s，%d 张表）",
            manifest.created_at,
            manifest.schema_head or "未知",
            len(manifest.tables),
        )
    await asyncio.to_thread(
        prune_backups, out_dir, retention_days=settings.backup_retention_days
    )


__all__ = [
    "BackupError",
    "BackupManifest",
    "backup_loop",
    "create_backup",
    "prune_backups",
    "read_manifest",
    "restore_backup",
]

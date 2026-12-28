"""回收站 GC：把过期条目物理删除。

## 为什么是小时级扫描而不是「每日 03:00」

调度器（`core/scheduler.py`）只有间隔，没有 cron 表达式。设计文档里写的是
「每日 03:00」，实现上取 3600 秒扫一次：保留期是 30 天，早一小时晚一小时对
「剩余 N 天」没有影响；而真按 24 小时跑，进程在那一刻重启就会漏掉整整一天。
需要精确时刻的话应该换调度器，不该在一个周期任务里手写「现在几点」。

## 三条纪律

1. **默认关闭**（`LIBRARY_TRASH_GC_ENABLED=false`）：删除不可逆，而
   `LEADER_ELECTOR=local` 时每个实例都认为自己该跑。单机确认后再开。
2. **被引用就跳过，不阻断**：一条被模板引用的资产不该让整轮 GC 停摆。
   跳过的条数进报告与审计，doctor 里也单独计数。
3. **只扫 `state='trash' AND trash_expires_at <= now`**：不做「没到期就顺手删」
   的优化——保留期是给用户反悔用的。
"""

from __future__ import annotations

import asyncio
import re
import tempfile
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import cast

from sqlalchemy import and_, or_, select

from core.audit import record as audit
from core.config import settings
from core.logging import get_logger
from core.scheduler import periodic
from db.base import utcnow
from db.session import get_session_factory
from infra import get_storage
from infra.media_probe import create_preview, frame_is_flat
from infra.storage.base import ObjectStorage, StorageError, StoredObject
from modules.library.lifecycle import LifecycleService
from modules.library.models import LibraryAsset, LibraryDownloadJob, LibraryTag
from modules.library.service import clip_key, large_preview_key, preview_key

logger = get_logger(__name__)

#: 封面修复每页读取多少条资产。默认路径按页扫完整库（keyset 游标），
#: 每页只加载这么多 ORM 实体，不会整表读进内存（审查 P2-18）。
PREVIEW_REPAIR_BATCH = 200

#: 存量标签归层一轮最多处理多少个一级标签。词表本身是人工维护的小表（父子的
#: 关系必须整表算，不能分片），但**工作量**要能分批：一轮改不完就说清楚还剩
#: 多少，下一轮接着来。
TAG_TREE_BATCH = 50

__all__ = [
    "ORPHAN_OBJECT_PREFIXES",
    "BlobPruneReport",
    "PreviewReport",
    "TAG_TREE_SEED",
    "TagTreeReport",
    "TrashGcReport",
    "orphan_gc",
    "run_blob_prune",
    "run_orphan_gc",
    "run_preview_repair",
    "run_tag_tree_init",
    "run_trash_gc",
    "trash_gc",
]


@dataclass
class TrashGcReport:
    scanned: int = 0
    purged: int = 0
    blocked: list[str] = field(default_factory=list)
    #: 单条处理失败（引用源不可用 / 存储抖动）。**不能中断整轮**：否则每轮
    #: 都在同一位置炸，过期条目无限堆积且没有任何报告。
    errors: list[str] = field(default_factory=list)
    dry_run: bool = False

    @property
    def blocked_count(self) -> int:
        return len(self.blocked)


@dataclass
class BlobPruneReport:
    prefix: str = ""
    scanned: int = 0
    orphans: list[tuple[str, int]] = field(default_factory=list)
    young: int = 0
    remaining: int = 0
    deleted: int = 0
    bytes_freed: int = 0
    errors: list[str] = field(default_factory=list)
    dry_run: bool = True

    @property
    def orphan_bytes(self) -> int:
        return sum(size for _, size in self.orphans)

    def lines(self) -> list[str]:
        if self.dry_run:
            return [
                f"试运行：前缀 {self.prefix} 下 {self.scanned} 个对象，"
                f"可清理孤儿 {len(self.orphans)} 个（{self.orphan_bytes} 字节）",
                f"保护期内 {self.young} 个已跳过；"
                f"还有 {self.remaining} 个超出本轮上限",
            ]
        return [
            f"前缀 {self.prefix} 下 {self.scanned} 个对象，"
            f"疑似孤儿 {len(self.orphans)} 个",
            f"已删 {self.deleted} 个（{self.bytes_freed} 字节），"
            f"保护期跳过 {self.young} 个，剩余 {self.remaining} 个",
            *[f"删除失败：{line}" for line in self.errors[:20]],
        ]


async def run_trash_gc(
    *, batch: int | None = None, dry_run: bool = False, now: datetime | None = None
) -> TrashGcReport:
    """扫一轮过期的回收站条目。`dry_run` 只列 id，不删任何东西（CLI 用）。"""
    limit = batch or settings.library_trash_gc_batch
    moment = now or datetime.now(UTC)
    report = TrashGcReport(dry_run=dry_run)
    async with get_session_factory()() as session:
        asset_ids = list(
            await session.scalars(
                select(LibraryAsset.id)
                .where(
                    LibraryAsset.state == "trash",
                    LibraryAsset.trash_expires_at.is_not(None),
                    LibraryAsset.trash_expires_at <= moment,
                )
                .order_by(LibraryAsset.trash_expires_at)
                .limit(limit)
            )
        )
        report.scanned = len(asset_ids)
        if dry_run:
            return report
        service = LifecycleService(session=session, storage=get_storage())
        for asset_id in asset_ids:
            try:
                purged = await service.purge_expired(asset_id)
            except Exception as exc:  # noqa: BLE001 - 单条失败不阻塞其余条目
                # 引用源未装配 / 查询失败时 `purge_expired` 按设计抛 503。
                # 不回滚的话同一 session 后续每条都会撞在失败事务上。
                await session.rollback()
                report.errors.append(f"{asset_id}: {exc}")
                logger.exception("回收站 GC 处理失败 id=%s", asset_id)
                continue
            if purged:
                report.purged += 1
            else:
                # 被引用 / 已被并发恢复：跳过但记下来，别让它永远卡在这里没人知道
                report.blocked.append(asset_id)
    if report.purged or report.blocked or report.errors:
        await audit(
            "library.trash.gc",
            target_type="library_asset",
            detail={
                "scanned": report.scanned,
                "purged": report.purged,
                "blocked": report.blocked_count,
                "errors": len(report.errors),
            },
        )
        logger.info(
            "回收站 GC：扫描 %s，清理 %s，跳过 %s，异常 %s",
            report.scanned,
            report.purged,
            report.blocked_count,
            len(report.errors),
        )
    return report


@periodic(
    "library.trash.gc",
    every=max(1.0, settings.library_trash_gc_interval_sec),
    immediate=False,
    # 删除不可逆：先抢集群租约，抢不到就跳过这一轮
    leader_only=True,
)
async def trash_gc() -> None:
    if not settings.library_trash_gc_enabled:
        logger.debug("回收站 GC 未启用（LIBRARY_TRASH_GC_ENABLED=false），本轮跳过")
        return
    await run_trash_gc()


async def _referenced_object_keys() -> set[str]:
    """库里还在引用的对象 key。

    资产行按全量算（草稿 / 回收站也算）：只要行还在，字节就不能删。
    打包 zip 同样是对象，过期清理由 download-gc 负责，这里不能抢。
    """
    async with get_session_factory()() as session:
        keys: set[str] = set()
        for storage_key, cover_key, digest, kind in await session.execute(
            select(
                LibraryAsset.storage_key,
                LibraryAsset.cover_key,
                LibraryAsset.sha256,
                LibraryAsset.kind,
            )
        ):
            if storage_key:
                keys.add(storage_key)
            if cover_key:
                keys.add(cover_key)
            # 按摘要派生的缓存（悬浮大图 / 浏览器可播视频流）落在 previews 前缀下，
            # 但不登记在任何列里；它们是这条资产记录的可再生派生对象，不删——
            # 否则孤儿清理每小时都会把缓存清掉、下次访问再重建。
            if digest and re.fullmatch(r"[0-9a-f]{64}", digest):
                if kind in ("image", "video"):
                    keys.add(large_preview_key(digest))
                if kind == "video":
                    keys.add(clip_key(digest))
        for storage_key in await session.scalars(
            select(LibraryDownloadJob.storage_key)
        ):
            if storage_key:
                keys.add(storage_key)
        return keys


async def _fresh_object(storage: ObjectStorage, key: str) -> StoredObject | None:
    """删前复核单个对象（last_modified 等元数据）；不存在返回 None。

    存储协议没有单对象 stat：按父目录前缀列一次（原片 / 缩略图都按摘要分桶，
    目录里对象数量有限），再按 key 精确取回。列举本身失败按存储异常上抛，
    调用方记进报告并跳过这个对象。
    """
    parent = f"{key.rsplit('/', 1)[0]}/" if "/" in key else ""
    listing = await storage.list_objects(parent)
    return next((obj for obj in listing if obj.key == key), None)


async def run_blob_prune(
    *,
    prefix: str = "library/blobs/",
    min_age_hours: int = 24,
    limit: int = 1000,
    execute: bool = False,
) -> BlobPruneReport:
    """列出「对象存储里有、库里无引用」的字节；默认只列，不删。

    保护期按对象的 `last_modified` 算：写字节与落库之间有一个窗口，
    刚写入的对象不能被巡检当成孤儿。
    """
    storage = get_storage()
    objects = await storage.list_objects(prefix)
    referenced = await _referenced_object_keys()
    cutoff = utcnow() - timedelta(hours=max(1, min_age_hours))
    candidates = [item for item in objects if item.key not in referenced]
    old = [item for item in candidates if item.last_modified <= cutoff]
    report = BlobPruneReport(
        prefix=prefix,
        scanned=len(objects),
        young=len(candidates) - len(old),
        dry_run=not execute,
    )
    selected = old[:limit] if limit > 0 else old
    report.remaining = max(0, len(old) - len(selected))
    report.orphans = [(item.key, item.size) for item in selected]
    if not execute:
        return report

    # 删除前再查一次引用：列举到删除之间可能刚好有新的行引用了同一个
    # 内容寻址 key。多这一条 SELECT 换的是「不误删刚被复用的字节」。
    referenced_now = await _referenced_object_keys()
    skipped: set[str] = set()
    for item in selected:
        if item.key in referenced_now:
            report.remaining += 1
            continue
        # 删每个对象前再取一次元数据：上传方先 put_file 重写同一个内容寻址对象、
        # 资产行还没提交时，引用复查看不见新行，对象的 last_modified 却已经是新的。
        # 晚于保护期切点说明刚被重写过，跳过（2026-12-27 审查 P1-3 的残留窗口）。
        try:
            fresh = await _fresh_object(storage, item.key)
        except StorageError as exc:
            report.errors.append(f"{item.key}：{exc}")
            skipped.add(item.key)
            continue
        if fresh is None:
            skipped.add(item.key)
            continue
        if fresh.last_modified > cutoff:
            report.young += 1
            skipped.add(item.key)
            continue
        try:
            await storage.delete(item.key)
        except StorageError as exc:
            report.errors.append(f"{item.key}：{exc}")
            continue
        report.deleted += 1
        report.bytes_freed += item.size
    # 删除后重算：被引用 / 刚被重写 / 已经不存在的项不该留在 orphans 里。
    report.orphans = [
        (key, size)
        for key, size in report.orphans
        if key not in referenced_now and key not in skipped
    ]
    logger.info(
        "孤儿字节巡检：扫描 %s，删除 %s（%s 字节），跳过 %s",
        report.scanned,
        report.deleted,
        report.bytes_freed,
        report.young,
    )
    return report


#: 孤儿可能落在三个前缀下：原片在 blobs、缩略图在 previews；下载 zip 在
#: 任务行已被 purge 删掉后没有任何记录可清（`library.download.gc` 只扫仍有
#: 任务行的记录），也交给这里按保护期回收（审查 P2-17）。
ORPHAN_OBJECT_PREFIXES: tuple[str, ...] = (
    "library/blobs/",
    "library/previews/",
    "library/downloads/",
)


async def run_orphan_gc(
    *,
    min_age_hours: int | None = None,
    limit: int = 1000,
) -> list[BlobPruneReport]:
    """周期孤儿清理：每个前缀执行一次 `run_blob_prune(execute=True)`。

    彻底删除只删记录、不再同步删对象（审查 P1-3）：删行前数出来的「无引用」
    只是当时快照，并发上传同内容字节会在同一对象上重写并落新行。这里按
    **对象最近修改时间**留保护期（默认 24 小时），并在删前重新查一次全库引用
    （`_referenced_object_keys` 同时覆盖 `storage_key` 与 `cover_key`）。
    """
    age = (
        settings.library_blob_gc_min_age_hours
        if min_age_hours is None
        else min_age_hours
    )
    reports: list[BlobPruneReport] = []
    for prefix in ORPHAN_OBJECT_PREFIXES:
        reports.append(
            await run_blob_prune(
                prefix=prefix,
                min_age_hours=age,
                limit=limit,
                execute=True,
            )
        )
    return reports


@periodic(
    "library.orphan.gc",
    every=max(60.0, settings.library_blob_gc_interval_sec),
    immediate=False,
    # 删除不可逆：多实例下靠 leader_only 收敛到一台（LEADER_ELECTOR=backend 时）
    leader_only=True,
)
async def orphan_gc() -> None:
    if not settings.library_blob_gc_enabled:
        logger.debug("孤儿对象清理未启用（LIBRARY_BLOB_GC_ENABLED=false），本轮跳过")
        return
    reports = await run_orphan_gc()
    deleted = sum(report.deleted for report in reports)
    failed = sum(len(report.errors) for report in reports)
    if deleted or failed:
        logger.info(
            "孤儿对象清理：删除 %d 个（%d 字节），失败 %d 个",
            deleted,
            sum(report.bytes_freed for report in reports),
            failed,
        )


@dataclass
class PreviewReport:
    """一轮封面修复的结果。`ok` 与 `rebuilt` 分开数，是因为「本来就是好的」和
    「这次修好了」都算「扫完没事」，但排查时只有后者能对上刚才看到的那张裂图。"""

    scanned: int = 0
    ok: int = 0
    rebuilt: int = 0
    failed: list[tuple[str, str]] = field(default_factory=list)
    dry_run: bool = False

    @property
    def broken(self) -> int:
        return len(self.failed)

    @property
    def pending(self) -> int:
        """需要重建的条数（试运行时就是「会修几条」）。"""
        return self.scanned - self.ok

    def lines(self) -> list[str]:
        head = (
            f"试运行：扫描 {self.scanned}，封面缺失或空白 {self.pending}"
            if self.dry_run
            else f"扫描 {self.scanned}，封面正常 {self.ok}，重建 {self.rebuilt}，失败 {self.broken}"
        )
        rows = [head]
        rows += [f"  失败 {asset_id}：{reason}" for asset_id, reason in self.failed[:20]]
        return rows


async def run_preview_repair(
    *,
    batch: int | None = None,
    dry_run: bool = False,
    owner: str = "",
    refresh_blank: bool = False,
) -> PreviewReport:
    """重建「记录在、字节不在」的缩略图。

    ## 为什么需要它

    原图按 `sha256` 落在 `library/blobs/`，封面是按同一摘要派生的
    `library/previews/*.jpg`：**两套字节，一条记录**。封面的字节没了，原图仍然完好，
    用户看到的却是列表一片渐变占位、详情页一个裂图标——这时候「素材丢了吗」
    只能靠翻存储才知道。对账不该靠人肉翻，所以给一个可反复跑的入口。

    ## 判据

    `cover_key` 非空但 `exists()` 为假，或者 `cover_key` 为空（当年生成失败，
    例如视频抽帧那次 ffmpeg 超时）——两者都要重建。`kind` 只扫 `image` / `video`：
    音频与文本没有封面（自己的 `sha256` 为空），给它重建会把别人的图写到
    `previews/<空摘要>` 上去。

    `refresh_blank=True` 额外扫视频封面：只处理**旧缓存键**（抽帧策略换代前
    写下、`cover_key` 还不是 `preview_key(sha256)` 的）里接近纯色 / 泛白
    淡入的封面。新键封面已经是代表帧，不再重读，所以重复跑是幂等的。

    `--dry-run` 只探测不写，用来先回答「到底有几条」。
    """
    storage = get_storage()
    report = PreviewReport(dry_run=dry_run)
    page_size = max(1, batch or PREVIEW_REPAIR_BATCH)
    cursor: tuple[datetime, str] | None = None
    async with get_session_factory()() as session:
        while True:
            query = (
                select(LibraryAsset)
                .where(
                    LibraryAsset.deleted_at.is_(None),
                    LibraryAsset.kind.in_(("image", "video")),
                    LibraryAsset.storage_key != "",
                    LibraryAsset.sha256 != "",
                )
                .order_by(LibraryAsset.created_at, LibraryAsset.id)
                .limit(page_size)
            )
            if owner:
                query = query.where(LibraryAsset.owner_id == owner)
            if cursor is not None:
                created_at, last_id = cursor
                query = query.where(
                    or_(
                        LibraryAsset.created_at > created_at,
                        and_(
                            LibraryAsset.created_at == created_at,
                            LibraryAsset.id > last_id,
                        ),
                    )
                )
            rows = list(await session.scalars(query))
            if not rows:
                break

            for row in rows:
                report.scanned += 1
                try:
                    intact = bool(row.cover_key) and await storage.exists(row.cover_key)
                    if (
                        intact
                        and refresh_blank
                        and row.kind == "video"
                        and row.sha256
                        and row.cover_key != preview_key(row.sha256)
                    ):
                        intact = not await _is_flat_cover(storage, row.cover_key)
                except StorageError:
                    # 探测本身失败（权限、网关）：记成失败继续下一条，别让一条坏账号
                    # 把整轮修复停住——这正是要来修「裂图」的人最不想看到的。
                    report.failed.append((row.id, "封面探测失败"))
                    continue
                if intact:
                    report.ok += 1
                    continue
                if dry_run:
                    continue
                try:
                    key = await _rebuild_cover(storage, row)
                except (StorageError, OSError, RuntimeError) as exc:
                    report.failed.append((row.id, str(exc)[:120]))
                    continue
                if not key:
                    report.failed.append((row.id, "生成缩略图失败（原图可能已损坏）"))
                    continue
                row.cover_key = key
                await session.commit()
                report.rebuilt += 1

            cursor = (rows[-1].created_at, rows[-1].id)
            if len(rows) < page_size:
                break

    if report.rebuilt:
        logger.info(
            "封面修复：扫描 %s，重建 %s，失败 %s",
            report.scanned,
            report.rebuilt,
            report.broken,
        )
    return report


# --------------------------------------------------------------------------- #
# 存量标签归层
# --------------------------------------------------------------------------- #
#: 用户拍板的初始映射：一级 → 旗下的二级。刻意**不写进迁移**：环境之间词表不同，
#: 一个新部署凭空多出几个标签比「没归层」更难解释。归层由运维命令按名字匹配。
TAG_TREE_SEED: dict[str, tuple[str, ...]] = {
    "产品": ("3030", "T35"),
    "角色": ("菜菜",),
}


@dataclass
class TagTreeReport:
    dry_run: bool = False
    changed: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)

    def lines(self) -> list[str]:
        verb = "试运行：将移动" if self.dry_run else "已移动"
        rows = [
            f"{verb} {len(self.changed)} 个标签到二级"
            + (f"：{', '.join(self.changed)}" if self.changed else "")
        ]
        if self.skipped:
            rows.append("跳过：" + "；".join(self.skipped[:20]))
        if self.dry_run and self.changed:
            rows.append("加 --no-dry-run 才写库")
        return rows


async def run_tag_tree_init(
    *,
    dry_run: bool = False,
    mapping: dict[str, tuple[str, ...]] | None = None,
    batch: int | None = None,
) -> TagTreeReport:
    """把存量扁平词表按 `TAG_TREE_SEED` 归成两级；幂等、默认试运行。

    只**提升**已有标签，不新建、不改名、不删绑定：迁移已经把全部存量标签设成
    一级，这里只把点名的几个改成二级，其余保持一级（包括「音乐」「AI生成」
    这些没有子标签的词——它们仍是能直接打在素材上的叶子）。

    跳过比"抢过来"安全：目标已挂在别的一级下、或它自己还有子标签（挂过去就
    成了三级），都记进报告让人去看，不悄悄改结构。第二次跑 `changed` 应为 0。
    """
    seed = TAG_TREE_SEED if mapping is None else mapping
    report = TagTreeReport(dry_run=dry_run)
    async with get_session_factory()() as session:
        rows = (await session.scalars(select(LibraryTag))).all()
        # 当父只认一级：同名二级是合法的，别把某个系列下的「小红书」当成父。
        # 但按名字找**待移动**的标签要包含二级，否则复跑会对已归层的三个标签
        # 报「不存在」——幂等命令不该把「已经好了」说成「缺东西」。
        top: dict[str, LibraryTag] = {}
        children_of: dict[str, list[str]] = {}
        for row in rows:
            if row.parent_id:
                children_of.setdefault(row.parent_id, []).append(row.name)
            else:
                top.setdefault(row.name, row)
        by_name: dict[str, LibraryTag] = dict(top)
        for row in rows:
            if row.parent_id:
                by_name.setdefault(row.name, row)

        # 一轮只处理有限个一级标签：词表是人工维护的小表（父子关系必须整表
        # 算，不能分片读），但**工作量**要能分批——一轮改不完就说清楚还剩
        # 多少，下一轮接着来，而不是让一条命令无限膨胀。
        limit = batch or TAG_TREE_BATCH
        pending = list(seed.items())
        if len(pending) > limit:
            report.skipped.append(
                f"本轮只处理 {limit} 个一级标签，其余 {len(pending) - limit} 个留到下一轮"
            )
        for parent_name, child_names in pending[:limit]:
            parent = top.get(parent_name)
            if parent is None:
                report.skipped.append(f"一级「{parent_name}」不存在")
                continue
            for child_name in child_names:
                child = by_name.get(child_name)
                if child is None:
                    report.skipped.append(f"「{child_name}」不存在")
                    continue
                if child.parent_id == parent.id:
                    continue  # 已就位，幂等
                if child.parent_id:
                    report.skipped.append(f"「{child_name}」已挂在别的一级下，不抢")
                    continue
                if children_of.get(child.id):
                    report.skipped.append(f"「{child_name}」还有子标签，挂过去会变成三级")
                    continue
                report.changed.append(f"{parent_name} / {child_name}")
                if not dry_run:
                    child.parent_id = parent.id
        if report.changed and not dry_run:
            await session.commit()
    return report


async def _is_flat_cover(storage: ObjectStorage, key: str) -> bool:
    """读回封面字节判断是不是空白 / 泛白帧；解码失败也当成该重建。"""
    data = await storage.get(key)
    try:
        return frame_is_flat(data)
    except (OSError, SyntaxError, ValueError):
        return True


async def _rebuild_cover(storage: ObjectStorage, row: LibraryAsset) -> str:
    """下载原图 → 生成缩略图 → 写回对象存储。返回写成的 key，失败返回空串。"""
    with tempfile.TemporaryDirectory(prefix="library-cover-") as folder:
        source = Path(folder) / "source"
        local = storage.local_path(row.storage_key)
        if local is not None:
            if not local.is_file():
                raise StorageError(f"原图不存在：{row.storage_key}")
            source = local
        else:
            with source.open("wb") as handle:
                async for chunk in storage.iter_chunks(row.storage_key):
                    await asyncio.to_thread(handle.write, chunk)
        target = Path(folder) / "cover.jpg"
        if not await asyncio.to_thread(create_preview, source, target, row.kind):
            return ""
        if not target.is_file():
            return ""
        key = preview_key(cast(str, row.sha256))
        await storage.put_file(key, target, "image/jpeg")
        return key

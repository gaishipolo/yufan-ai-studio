"""孤儿字节巡检：默认只报告，保护期内不删。"""

from __future__ import annotations

import asyncio
import os
import time
from pathlib import Path

import pytest

from infra.storage.local import LocalStorage
from modules.library import maintenance


def _age(path: Path, hours: int) -> None:
    stamp = time.time() - hours * 3600
    os.utime(path, (stamp, stamp))


def test_prune_reports_then_deletes_only_old_orphans(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "storage"
    storage = LocalStorage(root=str(root))

    async def seed() -> None:
        await storage.put("library/blobs/aa/keep.png", b"keep")
        await storage.put("library/blobs/aa/orphan.png", b"orphan")
        await storage.put("library/blobs/aa/young.png", b"young")

    asyncio.run(seed())
    _age(root / "library/blobs/aa/keep.png", 48)
    _age(root / "library/blobs/aa/orphan.png", 48)

    async def referenced() -> set[str]:
        return {"library/blobs/aa/keep.png"}

    monkeypatch.setattr(maintenance, "get_storage", lambda: storage)
    monkeypatch.setattr(maintenance, "_referenced_object_keys", referenced)

    dry = asyncio.run(maintenance.run_blob_prune(prefix="library/blobs/"))
    assert dry.dry_run is True
    assert {key for key, _ in dry.orphans} == {"library/blobs/aa/orphan.png"}
    assert dry.young == 1
    assert asyncio.run(storage.exists("library/blobs/aa/orphan.png"))

    done = asyncio.run(maintenance.run_blob_prune(prefix="library/blobs/", execute=True))
    assert done.deleted == 1
    assert done.bytes_freed == len(b"orphan")
    assert not asyncio.run(storage.exists("library/blobs/aa/orphan.png"))
    # 被引用的与保护期内的都还在。
    assert asyncio.run(storage.exists("library/blobs/aa/keep.png"))
    assert asyncio.run(storage.exists("library/blobs/aa/young.png"))


def test_orphan_gc_covers_blobs_and_previews(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """周期孤儿清理要同时覆盖原片（blobs）与缩略图（previews）。"""
    root = tmp_path / "storage"
    storage = LocalStorage(root=str(root))

    async def seed() -> None:
        await storage.put("library/blobs/aa/orphan.png", b"old-blob")
        await storage.put("library/previews/aa/orphan.jpg", b"old-preview")
        await storage.put("library/blobs/aa/keep.png", b"keep")

    asyncio.run(seed())
    _age(root / "library/blobs/aa/orphan.png", 48)
    _age(root / "library/previews/aa/orphan.jpg", 48)
    _age(root / "library/blobs/aa/keep.png", 48)

    async def referenced() -> set[str]:
        return {"library/blobs/aa/keep.png"}

    monkeypatch.setattr(maintenance, "get_storage", lambda: storage)
    monkeypatch.setattr(maintenance, "_referenced_object_keys", referenced)

    reports = asyncio.run(maintenance.run_orphan_gc(min_age_hours=24))

    assert {report.prefix for report in reports} == {
        "library/blobs/",
        "library/previews/",
        "library/downloads/",
    }
    assert sum(report.deleted for report in reports) == 2
    assert not asyncio.run(storage.exists("library/blobs/aa/orphan.png"))
    assert not asyncio.run(storage.exists("library/previews/aa/orphan.jpg"))
    assert asyncio.run(storage.exists("library/blobs/aa/keep.png"))


def test_orphan_gc_covers_purged_download_zip_objects(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """账号 purge 删掉下载任务行后，旧 zip 由孤儿清理按保护期回收（P2-17）。"""
    root = tmp_path / "storage"
    storage = LocalStorage(root=str(root))

    async def seed() -> None:
        await storage.put("library/downloads/orphan.zip", b"old-zip")
        await storage.put("library/downloads/keep.zip", b"kept-zip")

    asyncio.run(seed())
    _age(root / "library/downloads/orphan.zip", 48)
    _age(root / "library/downloads/keep.zip", 48)

    async def referenced() -> set[str]:
        return {"library/downloads/keep.zip"}

    monkeypatch.setattr(maintenance, "get_storage", lambda: storage)
    monkeypatch.setattr(maintenance, "_referenced_object_keys", referenced)

    reports = asyncio.run(maintenance.run_orphan_gc(min_age_hours=24))

    assert "library/downloads/" in {report.prefix for report in reports}
    assert not asyncio.run(storage.exists("library/downloads/orphan.zip"))
    assert asyncio.run(storage.exists("library/downloads/keep.zip"))


def test_orphan_gc_is_registered_as_leader_only() -> None:
    """周期任务要真正注册上，且标成 leader_only（不可逆删除不能每个实例都跑）。"""
    from core.scheduler import periodic_jobs

    job = next((j for j in periodic_jobs() if j.name == "library.orphan.gc"), None)
    assert job is not None, "library.orphan.gc 没有注册到周期任务表"
    assert job.leader_only is True


def test_prune_skips_object_rewritten_after_scan(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """首次列举之后对象被重新 put_file 过（mtime 变新）→ 删前复核必须跳过。

    上传方先重写同一个内容寻址对象、资产行还没提交时，引用复查看不到新行；
    只有对象元数据能证明它刚被重写（审查 P1-3 的残留窗口）。
    """
    from dataclasses import replace
    from datetime import UTC, datetime

    root = tmp_path / "storage"
    storage = LocalStorage(root=str(root))

    async def seed() -> None:
        await storage.put("library/blobs/aa/rewritten.png", b"old-but-rewritten")

    asyncio.run(seed())
    _age(root / "library/blobs/aa/rewritten.png", 48)
    fresh_mtime = datetime.now(UTC)

    class _RewrittenStorage:
        def __getattr__(self, name: str):
            return getattr(storage, name)

        async def list_objects(self, prefix: str = ""):
            items = await storage.list_objects(prefix)
            if prefix == "library/blobs/aa/":
                # 删前复核（父目录）：目标对象的 last_modified 已是刚写入的时间
                return [
                    replace(item, last_modified=fresh_mtime)
                    if item.key == "library/blobs/aa/rewritten.png"
                    else item
                    for item in items
                ]
            return items

    async def referenced() -> set[str]:
        return set()

    monkeypatch.setattr(maintenance, "get_storage", lambda: _RewrittenStorage())
    monkeypatch.setattr(maintenance, "_referenced_object_keys", referenced)

    report = asyncio.run(maintenance.run_blob_prune(prefix="library/blobs/", execute=True))

    assert report.deleted == 0, "对象刚被重写（mtime 新鲜）却仍被删了"
    assert asyncio.run(storage.exists("library/blobs/aa/rewritten.png"))


def test_referenced_keys_include_derived_preview_caches(client, api: str) -> None:
    """previews 前缀下还有按摘要派生的悬浮大图 / 浏览器视频流：不落库，但删不得。"""
    from library_support import insert_asset

    from modules.library.service import clip_key, large_preview_key

    digest = "ab" * 32
    insert_asset(
        owner_id="u_001",
        kind="video",
        state="active",
        storage_key=f"library/blobs/ab/{digest}.mp4",
        sha256=digest,
    )
    keys = asyncio.run(maintenance._referenced_object_keys())
    assert large_preview_key(digest) in keys
    assert clip_key(digest) in keys
    assert f"library/blobs/ab/{digest}.mp4" in keys
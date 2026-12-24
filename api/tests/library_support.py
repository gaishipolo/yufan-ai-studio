"""资产库 M2 用例的共享夹具：造角色、用户、小组、资产与草稿。

不放进 `conftest.py`：只有 v2 的用例需要这些（建角色、建组、直接插草稿行），
放进全局夹具会让别的模块的用例也依赖它们，而 `conftest` 里每多一样东西，
「这个用例为什么需要它」就更难回答一次。

命名说明：本文件不以 `test_` 开头，pytest 不会把它当用例文件收集。
"""

from __future__ import annotations

import asyncio
import io
from typing import Any

# 登录 / 请求头 / 后缀的**唯一实现**在 `auth_support`（与 identity、image 的
# 用例共用一份）。这里只取本模块自己用得到的三个：通用的那两个（`login` 与
# `suffix`）用例方直接从 `auth_support` 取 —— 中间再转一层，只会让「这份实现在
# 哪里」多一个答案。
from auth_support import IDENTITY, login, suffix
from fastapi.testclient import TestClient
from identity_support import with_pages
from PIL import Image


def make_role(
    client: TestClient, admin: dict[str, str], permissions: list[str]
) -> dict[str, Any]:
    code = f"lib_{suffix()}"
    response = client.post(
        f"{IDENTITY}/roles",
        json={"code": code, "name": code, "permissions": with_pages(permissions)},
        headers=admin,
    )
    assert response.status_code == 201, response.text
    return response.json()["data"]


def make_user(
    client: TestClient,
    admin: dict[str, str],
    permissions: list[str],
    *,
    group_ids: list[str] | None = None,
) -> tuple[dict[str, Any], dict[str, str]]:
    """建「专属角色 + 用户」并登录，返回 (用户, 请求头)。"""
    role = make_role(client, admin, permissions)
    username = f"lib_{suffix()}"
    payload: dict[str, Any] = {
        "username": username,
        "password": "lib-pass-12345",
        "displayName": username,
        "roleIds": [role["id"]],
    }
    if group_ids:
        payload["groupIds"] = group_ids
    response = client.post(f"{IDENTITY}/users", json=payload, headers=admin)
    assert response.status_code == 201, response.text
    return response.json()["data"], login(client, username, "lib-pass-12345")


def make_group(client: TestClient, admin: dict[str, str], members: list[str]) -> dict[str, Any]:
    name = f"lib_group_{suffix()}"
    response = client.post(
        f"{IDENTITY}/groups", json={"name": name, "description": "资产库用例"}, headers=admin
    )
    assert response.status_code == 201, response.text
    group = response.json()["data"]
    if members:
        set_members(client, admin, group["id"], members)
    return group


def set_members(
    client: TestClient, admin: dict[str, str], group_id: str, user_ids: list[str]
) -> None:
    response = client.put(
        f"{IDENTITY}/groups/{group_id}/members",
        json={"userIds": user_ids},
        headers=admin,
    )
    assert response.status_code == 200, response.text


def png_bytes(color: str = "purple", size: tuple[int, int] = (32, 32)) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", size, color).save(buffer, format="PNG")
    return buffer.getvalue()


def jpeg_bytes(color: str = "purple", size: tuple[int, int] = (32, 32)) -> bytes:
    """同样的内容只能有一个扩展名的反例：`.jpg` 与 `.jpeg` 都算 JPEG。

    内容校验按 `image.format`（"JPEG"）比对，所以同一份字节可以合法地以上述
    两个扩展名入库，落到**两个不同**的 `storage_key` 上、共享同一个 `sha256`。
    引用计数按 sha256 数会把这些当成「还有人用」。
    """
    buffer = io.BytesIO()
    Image.new("RGB", size, color).save(buffer, format="JPEG")
    return buffer.getvalue()


def upload_image(
    client: TestClient,
    api: str,
    headers: dict[str, str],
    *,
    name: str = "cover.png",
    color: str = "purple",
    fmt: str = "PNG",
) -> dict[str, Any]:
    payload = jpeg_bytes(color) if fmt == "JPEG" else png_bytes(color)
    response = client.post(
        f"{api}/library/assets/upload",
        content=payload,
        params={"filename": name, "kind": "image"},
        headers=headers,
    )
    assert response.status_code == 201, response.text
    return response.json()["data"]


_MIXCUT_VIDEO_BYTES: bytes | None = None


def _mixcut_test_video() -> tuple[str, int]:
    """一份共享的极小 mp4：只给真正走渲染的混剪用例当输入，字节只生成一次。

    每次调用都重新把对象写回存储：同一 worker 里排在前面的用例（如孤儿 blob 清理）
    可能把这份无引用样本删掉，只缓存 key 会让后续渲染用例读到「对象不存在」。
    """
    global _MIXCUT_VIDEO_BYTES
    if _MIXCUT_VIDEO_BYTES is None:
        import subprocess
        import tempfile
        from pathlib import Path

        import imageio_ffmpeg

        with tempfile.TemporaryDirectory(prefix="mixcut-fixture-") as folder:
            path = Path(folder) / "clip.mp4"
            subprocess.run(
                [
                    imageio_ffmpeg.get_ffmpeg_exe(),
                    "-y",
                    "-loglevel",
                    "error",
                    "-f",
                    "lavfi",
                    "-i",
                    "testsrc2=size=64x64:rate=10:duration=1",
                    "-c:v",
                    "libx264",
                    "-pix_fmt",
                    "yuv420p",
                    str(path),
                ],
                check=True,
                capture_output=True,
            )
            _MIXCUT_VIDEO_BYTES = path.read_bytes()
    data = _MIXCUT_VIDEO_BYTES
    key = "mixcut-tests/sample.mp4"
    # 对象还在就不重写：每次覆盖同一个 key 时，Windows 上若前面的用例/后台线程仍
    # 以只读句柄持有它，os.replace 会报 WinError 5（拒绝访问，全量运行时出现过）。
    # 被孤儿清理删掉时再写回，语义与之前一致。
    if not blob_exists(key):
        put_blob(key, data, "video/mp4")
    return key, len(data)


def upload_mixcut_video(
    client: TestClient,
    api: str,
    headers: dict[str, str],
    *,
    name: str = "clip.mp4",
    color: str = "purple",
    fmt: str = "PNG",
    has_audio: bool = False,
) -> dict[str, Any]:
    """剪辑库用例专用的视频资产：真实落一份小 mp4，元数据走库。

    混剪只接受视频；这些用例原来用 `upload_image` 图省事，会让「只收视频」的
    校验失去测试意义。`client/api/headers/color/fmt` 保留是为了调用点不必改形参。
    """
    key, size = _mixcut_test_video()
    asset_id = insert_asset(
        name=name,
        kind="video",
        mime_type="video/mp4",
        owner_id="u_001",
        state="active",
        storage_key=key,
        size_bytes=size,
        duration=1.0,
        width=64,
        height=64,
        has_audio=has_audio,
    )
    return {
        "id": asset_id,
        "name": name,
        "kind": "video",
        "mimeType": "video/mp4",
        "sizeBytes": size,
        "duration": 1.0,
    }


def insert_asset(**fields: Any) -> str:
    """直接插一行资产（造草稿用）。

    M2 还没有「生成入库」接口（那是 M3 的 `POST /assets/from-generation`），
    但草稿的采纳 / 驳回 / 恢复回草稿必须现在就测。等接口上线后再改成走接口，
    这个函数就是那一步要删掉的东西。
    """
    from modules.library.models import LibraryAsset

    async def run() -> str:
        from db.session import get_session_factory

        async with get_session_factory()() as session:
            row = LibraryAsset(
                name=fields.get("name", "draft.png"),
                kind=fields.get("kind", "image"),
                origin=fields.get("origin", "generated"),
                mime_type=fields.get("mime_type", "image/png"),
                size_bytes=fields.get("size_bytes", 1024),
                storage_key=fields.get("storage_key", ""),
                cover_key=fields.get("cover_key", ""),
                sha256=fields.get("sha256"),
                width=fields.get("width", 0),
                height=fields.get("height", 0),
                duration=fields.get("duration", 0.0),
                has_audio=fields.get("has_audio", False),
                owner_id=fields["owner_id"],
                visibility=fields.get("visibility", "personal"),
                state=fields.get("state", "draft"),
                state_version=fields.get("state_version", 1),
                source_key=fields.get("source_key"),
                purpose=fields.get("purpose", ""),
            )
            session.add(row)
            await session.commit()
            return row.id

    return asyncio.run(run())


def fetch_asset(asset_id: str) -> dict[str, Any] | None:
    """读回一行资产（断言不变式用：字段是否真的落了盘）。"""
    from sqlalchemy import select

    from modules.library.models import LibraryAsset

    async def run() -> dict[str, Any] | None:
        from db.session import get_session_factory

        async with get_session_factory()() as session:
            row = (
                await session.scalars(
                    select(LibraryAsset).where(LibraryAsset.id == asset_id)
                )
            ).first()
            if row is None:
                return None
            return {
                "state": row.state,
                "visibility": row.visibility,
                "trashed_from_state": row.trashed_from_state,
                "trash_reason": row.trash_reason,
                "deleted_at": row.deleted_at,
                "owner_id": row.owner_id,
                "state_version": row.state_version,
                "kind": row.kind,
                "sha256": row.sha256,
                "storage_key": row.storage_key,
                "cover_key": row.cover_key,
                "purpose": row.purpose,
            }

    return asyncio.run(run())


def fetch_group_rows(asset_id: str) -> list[str]:
    from sqlalchemy import select

    from modules.library.models import LibraryAssetGroup

    async def run() -> list[str]:
        from db.session import get_session_factory

        async with get_session_factory()() as session:
            return list(
                await session.scalars(
                    select(LibraryAssetGroup.group_id).where(
                        LibraryAssetGroup.asset_id == asset_id
                    )
                )
            )

    return asyncio.run(run())


def fetch_share_requests(asset_id: str) -> list[dict[str, Any]]:
    from sqlalchemy import select

    from modules.library.models import LibraryShareRequest

    async def run() -> list[dict[str, Any]]:
        from db.session import get_session_factory

        async with get_session_factory()() as session:
            rows = (
                await session.scalars(
                    select(LibraryShareRequest)
                    .where(LibraryShareRequest.asset_id == asset_id)
                    .order_by(LibraryShareRequest.created_at)
                )
            ).all()
            return [
                {
                    "id": row.id,
                    "action": row.action,
                    "target": row.target,
                    "group_id": row.group_id,
                    "status": row.status,
                    "reviewer_id": row.reviewer_id,
                    "note": row.note,
                }
                for row in rows
            ]

    return asyncio.run(run())


def make_session_asset(*, state: str = "trash", **fields: Any) -> str:
    """造一条任意状态的资产行（GC 用例用：它们不经过 HTTP，不需要登录）。"""
    from core.config import settings

    owner_id = fields.pop("owner_id", settings.demo_user_id)
    return insert_asset(owner_id=owner_id, state=state, **fields)


def expire_trash(asset_id: str) -> None:
    """把回收站条目的过期时间调到过去，用来测 GC（不想等 30 天）。"""
    from datetime import UTC, datetime, timedelta

    from sqlalchemy import update

    from modules.library.models import LibraryAsset

    async def run() -> None:
        from db.session import get_session_factory

        async with get_session_factory()() as session:
            await session.execute(
                update(LibraryAsset)
                .where(LibraryAsset.id == asset_id)
                .values(trash_expires_at=datetime.now(UTC) - timedelta(days=1))
            )
            await session.commit()

    asyncio.run(run())


def set_visibility(asset_id: str, visibility: str) -> None:
    """直接把可见性改成 group / team，跳过申请单与审批。

    「共享后别人能不能读」是判定用例的主角，而审批流程本身另有专属用例；
    为了测前者去走一遍申请单，只会让用例失败时分不清是判定错了还是流程错了。
    """
    from sqlalchemy import update

    from modules.library.models import LibraryAsset

    async def run() -> None:
        from db.session import get_session_factory

        async with get_session_factory()() as session:
            await session.execute(
                update(LibraryAsset)
                .where(LibraryAsset.id == asset_id)
                .values(visibility=visibility)
            )
            await session.commit()

    asyncio.run(run())


def insert_download_job(asset_id: str) -> str:
    """造一条打包下载任务：用来验证「被下载任务引用 → 彻底删除被拒」。

    引用检查的两个来源里，封装那支已随「素材封装」下线（2026-11-16），
    剩下的是下载任务 —— 它挡的是不可逆删除，所以这条闸必须仍然可测。
    """
    from modules.library.models import LibraryDownloadJob, LibraryDownloadJobAsset

    async def run() -> str:
        from db.session import get_session_factory

        async with get_session_factory()() as session:
            job = LibraryDownloadJob(
                owner_id="system",
                asset_count=1,
                status="queued",
            )
            session.add(job)
            await session.flush()
            session.add(
                LibraryDownloadJobAsset(job_id=job.id, asset_id=asset_id, position=0)
            )
            await session.commit()
            return job.id

    return asyncio.run(run())


#: 资产库写操作的基础权限集合。用例按需增删，别在用例里手抄这一串。
LIB_RW = [
    "library:read",
    "library:create",
    "library:update",
    "library:delete",
    "library:share",
]


def put_blob(key: str, data: bytes, mime: str = "image/png") -> str:
    """直接往对象存储写一份字节，模拟「生成结果已经落在存储里」。

    生成入库的用例不能拿「刚上传的那张图」当来源：同一份字节已经登记在这个
    owner 的库里了，入库会走内容去重（`created=false`），测不到新建路径。
    """
    from infra import get_storage

    async def run() -> None:
        await get_storage().put(key, data, mime)

    asyncio.run(run())
    return key


def blob_exists(key: str) -> bool:
    """对象存储里这个 key 还在不在（断言「字节真被删掉 / 别人那份没动」用）。"""
    from infra import get_storage

    if not key:
        return False
    return asyncio.run(get_storage().exists(key))


def build_download_job(job_id: str) -> None:
    """同步执行一次打包（测试里没有常驻 worker）。

    `build_download` 只处理 `queued`，所以重复调用是安全的；用例里调两次不会把
    同一个包压两遍，也不会把状态从 succeeded 改回去。
    """
    from modules.library.downloads import build_download

    asyncio.run(build_download(job_id))


def backdate_download(
    job_id: str, *, expires_days: float = 1, updated_days: float = 0
) -> None:
    """把打包任务的过期时间 / 更新时间调到过去，用来测 GC（不想等 24 小时）。"""
    from datetime import UTC, datetime, timedelta

    from sqlalchemy import update

    from modules.library.models import LibraryDownloadJob

    async def run() -> None:
        from db.session import get_session_factory

        now = datetime.now(UTC)
        values: dict[str, Any] = {
            "expires_at": now - timedelta(days=expires_days),
        }
        if updated_days:
            values["updated_at"] = now - timedelta(days=updated_days)
        async with get_session_factory()() as session:
            await session.execute(
                update(LibraryDownloadJob)
                .where(LibraryDownloadJob.id == job_id)
                .values(**values)
            )
            await session.commit()

    asyncio.run(run())


def fetch_download_job(job_id: str) -> dict[str, Any] | None:
    from modules.library.models import LibraryDownloadJob, LibraryDownloadJobAsset

    async def run() -> dict[str, Any] | None:
        from sqlalchemy import select

        from db.session import get_session_factory

        async with get_session_factory()() as session:
            row = await session.get(LibraryDownloadJob, job_id)
            if row is None:
                return None
            asset_ids = (
                await session.execute(
                    select(LibraryDownloadJobAsset.asset_id)
                    .where(LibraryDownloadJobAsset.job_id == job_id)
                    .order_by(LibraryDownloadJobAsset.position)
                )
            ).scalars().all()
            return {
                "status": row.status,
                "storage_key": row.storage_key,
                "size_bytes": row.size_bytes,
                "asset_ids": [str(asset_id) for asset_id in asset_ids],
                "error": row.error,
            }

    return asyncio.run(run())

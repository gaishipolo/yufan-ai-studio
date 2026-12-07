"""任务卡上的「所用素材标签」：出参里带的是素材的标签**短名**。

钉住四件事：

1. **短名**：卡上摆的是「产品」，不是「产品 / 3030」，也不带素材名；
2. **只给当前账号还能读的素材**：别人的私有素材不进别人的任务卡；
3. **只给还在库里的素材**：进了回收站的素材已经被删掉，它的分类不该继续出现；
4. **一页一次批量**：标签查询不能退化成「每条任务一次数据库往返」。

这四条都是「显示什么」的决定，所以钉在接口出参上：前端拿到什么就摆什么。
"""

from __future__ import annotations

import json
import uuid
from collections.abc import AsyncIterator

import pytest
from fastapi.testclient import TestClient
from tests_template_helpers import ADMIN, API

from db.session import get_session_factory
from generation.spec import STATUS_SUCCEEDED
from modules.image.models import ImageJob
from modules.library.models import LibraryAsset, LibraryAssetTag, LibraryTag
from modules.task.enums import TaskStatus
from modules.task.models import VideoTask

# 名字带随机后缀：库里还留着别的用例造的标签与素材，同名会撞唯一索引。
_MARK = uuid.uuid4().hex[:6]
TAG_MINE = f"标签甲{_MARK}"
TAG_FOREIGN = f"标签乙{_MARK}"
TAG_TRASH = f"标签丙{_MARK}"


@pytest.fixture
async def tagged_tasks() -> AsyncIterator[dict[str, str]]:
    """三条任务 + 三张素材：自己的、别人的、回收站里的。

    三条任务引用同一批素材：批量口径要靠「三条任务只查一次标签」钉住。
    """
    from sqlalchemy import delete

    mine = uuid.uuid4().hex
    foreign = uuid.uuid4().hex
    trashed = uuid.uuid4().hex
    tag_mine = uuid.uuid4().hex
    tag_foreign = uuid.uuid4().hex
    tag_trash = uuid.uuid4().hex
    task_ids = [uuid.uuid4().hex for _ in range(3)]
    image_id = uuid.uuid4().hex

    async with get_session_factory()() as session:
        session.add_all(
            [
                LibraryTag(id=tag_mine, name=TAG_MINE, parent_id="", created_by=ADMIN),
                LibraryTag(
                    id=tag_foreign, name=TAG_FOREIGN, parent_id="", created_by="u_999"
                ),
                LibraryTag(id=tag_trash, name=TAG_TRASH, parent_id="", created_by=ADMIN),
                LibraryAsset(
                    id=mine,
                    name="自己的参考图.png",
                    kind="image",
                    origin="upload",
                    mime_type="image/png",
                    size_bytes=1024,
                    storage_key="media/mine.png",
                    owner_id=ADMIN,
                    visibility="personal",
                    state="active",
                ),
                LibraryAsset(
                    id=foreign,
                    name="别人的参考图.png",
                    kind="image",
                    origin="upload",
                    mime_type="image/png",
                    size_bytes=1024,
                    storage_key="media/foreign.png",
                    owner_id="u_999",
                    visibility="personal",
                    state="active",
                ),
                LibraryAsset(
                    id=trashed,
                    name="回收站里的参考图.png",
                    kind="image",
                    origin="upload",
                    mime_type="image/png",
                    size_bytes=1024,
                    storage_key="media/trash.png",
                    owner_id=ADMIN,
                    visibility="personal",
                    state="trash",
                    trashed_from_state="active",
                ),
                LibraryAssetTag(id=uuid.uuid4().hex, asset_id=mine, tag_id=tag_mine),
                LibraryAssetTag(
                    id=uuid.uuid4().hex, asset_id=foreign, tag_id=tag_foreign
                ),
                LibraryAssetTag(
                    id=uuid.uuid4().hex, asset_id=trashed, tag_id=tag_trash
                ),
            ]
        )
        for index, task_id in enumerate(task_ids):
            session.add(
                VideoTask(
                    id=task_id,
                    title=f"素材标签测试{index}",
                    prompt="素材标签测试",
                    status=TaskStatus.COMPLETED.value,
                    model="Seedance 2.5",
                    author_id=ADMIN,
                    author_name="聚合测试",
                    reference_library_ids=[mine, foreign, trashed],
                )
            )
        # 生图那一路也引用同一张素材：标签回填是两路共用的。
        session.add(
            ImageJob(
                id=image_id,
                name="素材标签测试生图",
                prompt="素材标签测试",
                status=STATUS_SUCCEEDED,
                output_url="images/tagged.png",
                owner_id=ADMIN,
                reference_json=json.dumps(
                    [{"assetId": mine, "storageKey": "media/mine.png", "mimeType": "image/png"}]
                ),
            )
        )
        await session.commit()

    yield {"first": task_ids[0], "image": image_id}

    async with get_session_factory()() as session:
        await session.execute(delete(VideoTask).where(VideoTask.id.in_(task_ids)))
        await session.execute(delete(ImageJob).where(ImageJob.id == image_id))
        await session.execute(
            delete(LibraryAssetTag).where(
                LibraryAssetTag.asset_id.in_([mine, foreign, trashed])
            )
        )
        await session.execute(
            delete(LibraryAsset).where(LibraryAsset.id.in_([mine, foreign, trashed]))
        )
        await session.execute(
            delete(LibraryTag).where(LibraryTag.id.in_([tag_mine, tag_foreign, tag_trash]))
        )
        await session.commit()


def _feed_items(client: TestClient) -> list[dict]:
    data = client.get(
        f"{API}/tasks/feed", params={"keyword": "素材标签测试", "pageSize": 50}
    ).json()["data"]
    return data["items"]


async def test_feed_shows_only_readable_active_material_tags(
    client: TestClient, tagged_tasks: dict[str, str]
) -> None:
    """卡上摆的是自己的素材的标签；别人的与回收站里的不给。"""
    items = _feed_items(client)
    tags = {
        item["video"]["id"]: item["video"]["materialTags"]
        for item in items
        if item.get("video")
    }

    assert tags[tagged_tasks["first"]] == [TAG_MINE]
    assert len(tags) == 3, "三条任务都要在"
    assert all(value == [TAG_MINE] for value in tags.values())


async def test_task_detail_carries_material_tags(
    client: TestClient, tagged_tasks: dict[str, str]
) -> None:
    """详情与列表同一口径：详情也带素材标签。"""
    detail = client.get(f"{API}/tasks/{tagged_tasks['first']}").json()["data"]

    assert detail["materialTags"] == [TAG_MINE]


async def test_feed_image_source_carries_material_tags(
    client: TestClient, tagged_tasks: dict[str, str]
) -> None:
    """生图卡也要有素材标签：视频与生图是同一批标签查询出来的。"""
    items = _feed_items(client)
    image_items = [item["image"] for item in items if item.get("image")]

    assert [item["id"] for item in image_items] == [tagged_tasks["image"]]
    assert image_items[0]["materialTags"] == [TAG_MINE]


async def test_material_tags_are_fetched_once_per_page(
    client: TestClient,
    tagged_tasks: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """一页三条任务只查一次标签：逐条查就是 48 张卡 48 次数据库往返。"""
    from modules.library import lookup as lookup_module

    calls: list[int] = []
    original = lookup_module.lookup.tag_names

    async def counting(session, asset_ids, **kwargs):
        calls.append(len(asset_ids))
        return await original(session, asset_ids, **kwargs)

    monkeypatch.setattr(lookup_module.lookup, "tag_names", counting)
    _feed_items(client)

    assert len(calls) == 1, f"一页只该查一次标签，实际 {len(calls)} 次"


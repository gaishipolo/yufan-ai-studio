"""任务中心按「任务引用素材的标签」筛选视频任务 + 标签选项接口。

口径（已裁决，不重开）：

- 标签 = 任务引用素材身上的标签；只覆盖视频任务，生图不参与；
- 单选一个二级取值（或孤立一级叶子）；
- 选项只列**当前账号可见视频任务实际用到**的标签，配置维度只收窄一级维度；
- 派生任务/回收站素材/他人不可读素材都不参与。

每条断言都对应一处实现：去掉 `base_query` 的标签条件、`feed_service` 跳过生图、
选项的配置收窄或「只列 used」，测试会红。
"""

from __future__ import annotations

import asyncio
import json
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from identity_support import bearer as _bearer
from sqlalchemy import delete
from tests_template_helpers import ADMIN, API

from core.runtime_keys import TASK_CARD_TAG_DIMENSIONS
from db.runtime_settings import RuntimeSetting
from db.session import get_session_factory
from generation.spec import STATUS_SUCCEEDED
from infra.runtime_settings import store
from infra.runtime_settings.resolve import get_resolver
from modules.image.models import ImageJob
from modules.library.models import (
    LibraryAsset,
    LibraryAssetTag,
    LibraryPackItem,
    LibraryTag,
)
from modules.task.enums import TaskStatus
from modules.task.models import VideoTask

_MARK = uuid.uuid4().hex[:6]
DIM_PRODUCT = f"产品{_MARK}"
DIM_ROLE = f"角色{_MARK}"
TAG_A = f"标签甲{_MARK}"
TAG_B = f"标签乙{_MARK}"
TAG_ROLE_FOREIGN = f"角色词{_MARK}"
TAG_SOLO = f"音乐{_MARK}"
TAG_IMAGE_ONLY = f"生图词{_MARK}"


def _asset(
    asset_id: str,
    name: str,
    *,
    owner: str = ADMIN,
    state: str = "active",
) -> LibraryAsset:
    return LibraryAsset(
        id=asset_id,
        name=name,
        kind="image",
        origin="upload",
        mime_type="image/png",
        size_bytes=1024,
        storage_key=f"media/{asset_id}.png",
        owner_id=owner,
        visibility="personal",
        state=state,
    )


def _task(
    title: str,
    status: TaskStatus,
    asset_ids: list[str],
    *,
    author: str = ADMIN,
    derived_from: str | None = None,
    task_id: str | None = None,
) -> VideoTask:
    return VideoTask(
        id=task_id,
        title=title,
        prompt=title,
        status=status.value,
        model="Seedance 2.5",
        author_id=author,
        author_name=author,
        reference_library_ids=asset_ids,
        derived_from_task_id=derived_from,
        variant="subtitle_erased" if derived_from else "original",
        created_at=datetime(2030, 6, 1, tzinfo=UTC),
    )


async def _configure(dimension_ids: list[str]) -> None:
    async with get_session_factory()() as session:
        await store.write(
            session,
            {TASK_CARD_TAG_DIMENSIONS: ",".join(dimension_ids)},
            secret_keys=set(),
            actor="test",
        )
    await get_resolver().refresh(force=True)


async def _clear_config() -> None:
    async with get_session_factory()() as session:
        await session.execute(
            delete(RuntimeSetting).where(RuntimeSetting.key == TASK_CARD_TAG_DIMENSIONS)
        )
        await session.commit()
    await get_resolver().refresh(force=True)


@pytest.fixture
async def tagged_tasks() -> AsyncIterator[dict[str, str]]:
    """视频任务 + 素材 + 标签的现场：

    - t1 引用 A（tagA + 孤立一级），t2 引用 B（tagB）；
    - t3 引用回收站素材，t4 引用他人私有素材；
    - 派生任务引用与 t1 相同的 A；
    - 生图任务只引用一张带「生图词」的素材，且用于 source=* 回归。
    """
    ids = {key: uuid.uuid4().hex for key in (
        "assetA", "assetB", "assetTrash", "assetForeign", "assetImageOnly",
        "dimProduct", "dimRole", "tagA", "tagB", "tagRole", "tagSolo", "tagImage",
        "t1", "t2", "t3", "t4", "derived", "imageJob", "imageAsset",
        "assetPackMember", "pack", "tagPack", "taskPack",
        "assetHiddenMember", "hiddenPack", "tagHidden", "taskHidden",
    )}
    async with get_session_factory()() as session:
        session.add_all(
            [
                LibraryTag(
                    id=ids["dimProduct"], name=DIM_PRODUCT, parent_id="", created_by=ADMIN
                ),
                LibraryTag(
                    id=ids["dimRole"], name=DIM_ROLE, parent_id="", created_by=ADMIN
                ),
                LibraryTag(
                    id=ids["tagA"], name=TAG_A, parent_id=ids["dimProduct"], created_by=ADMIN
                ),
                LibraryTag(
                    id=ids["tagB"], name=TAG_B, parent_id=ids["dimProduct"], created_by=ADMIN
                ),
                LibraryTag(
                    id=ids["tagRole"],
                    name=TAG_ROLE_FOREIGN,
                    parent_id=ids["dimRole"],
                    created_by=ADMIN,
                ),
                LibraryTag(
                    id=ids["tagSolo"], name=TAG_SOLO, parent_id="", created_by=ADMIN
                ),
                LibraryTag(
                    id=ids["tagImage"],
                    name=TAG_IMAGE_ONLY,
                    parent_id=ids["dimProduct"],
                    created_by=ADMIN,
                ),
                _asset(ids["assetA"], "筛选素材A.png"),
                _asset(ids["assetB"], "筛选素材B.png"),
                _asset(ids["assetTrash"], "筛选回收站.png", state="trash"),
                _asset(ids["assetForeign"], "筛选他人.png", owner="u_999"),
                _asset(ids["imageAsset"], "生图素材.png"),
                LibraryAssetTag(id=uuid.uuid4().hex, asset_id=ids["assetA"], tag_id=ids["tagA"]),
                LibraryAssetTag(id=uuid.uuid4().hex, asset_id=ids["assetA"], tag_id=ids["tagSolo"]),
                LibraryAssetTag(id=uuid.uuid4().hex, asset_id=ids["assetB"], tag_id=ids["tagB"]),
                LibraryAssetTag(
                    id=uuid.uuid4().hex, asset_id=ids["assetTrash"], tag_id=ids["tagA"]
                ),
                LibraryAssetTag(
                    id=uuid.uuid4().hex, asset_id=ids["assetForeign"], tag_id=ids["tagA"]
                ),
                LibraryAssetTag(
                    id=uuid.uuid4().hex,
                    asset_id=ids["assetForeign"],
                    tag_id=ids["tagRole"],
                ),
                LibraryAssetTag(
                    id=uuid.uuid4().hex, asset_id=ids["imageAsset"], tag_id=ids["tagImage"]
                ),
                # 私有成员 + 对 admin 可见的封装：materialTags 能读，标签筛选也必须能命中
                _asset(ids["assetPackMember"], "封装成员.png", owner="u_777"),
                LibraryAsset(
                    id=ids["pack"],
                    name="可见封装",
                    kind="pack",
                    origin="upload",
                    mime_type="application/octet-stream",
                    size_bytes=0,
                    storage_key="",
                    owner_id=ADMIN,
                    visibility="personal",
                    state="active",
                ),
                LibraryPackItem(
                    id=uuid.uuid4().hex,
                    pack_id=ids["pack"],
                    asset_id=ids["assetPackMember"],
                    position=0,
                ),
                LibraryTag(
                    id=ids["tagPack"],
                    name=f"封装词{_MARK}",
                    parent_id=ids["dimProduct"],
                    created_by=ADMIN,
                ),
                LibraryAssetTag(
                    id=uuid.uuid4().hex,
                    asset_id=ids["assetPackMember"],
                    tag_id=ids["tagPack"],
                ),
                # 私有成员 + 他人私有封装：admin 读不到，筛选/选项都不该出现
                _asset(ids["assetHiddenMember"], "不可见成员.png", owner="u_777"),
                LibraryAsset(
                    id=ids["hiddenPack"],
                    name="他人封装",
                    kind="pack",
                    origin="upload",
                    mime_type="application/octet-stream",
                    size_bytes=0,
                    storage_key="",
                    owner_id="u_777",
                    visibility="personal",
                    state="active",
                ),
                LibraryPackItem(
                    id=uuid.uuid4().hex,
                    pack_id=ids["hiddenPack"],
                    asset_id=ids["assetHiddenMember"],
                    position=0,
                ),
                LibraryTag(
                    id=ids["tagHidden"],
                    name=f"隐藏词{_MARK}",
                    parent_id=ids["dimProduct"],
                    created_by=ADMIN,
                ),
                LibraryAssetTag(
                    id=uuid.uuid4().hex,
                    asset_id=ids["assetHiddenMember"],
                    tag_id=ids["tagHidden"],
                ),
                _task(f"标签筛选{_MARK}", TaskStatus.COMPLETED, [ids["assetA"]], task_id=ids["t1"]),
                _task(f"标签筛选{_MARK}", TaskStatus.FAILED, [ids["assetB"]], task_id=ids["t2"]),
                _task(
                    f"标签筛选{_MARK}",
                    TaskStatus.QUEUED,
                    [ids["assetTrash"]],
                    task_id=ids["t3"],
                ),
                _task(
                    f"标签筛选{_MARK}",
                    TaskStatus.COMPLETED,
                    [ids["assetForeign"]],
                    task_id=ids["t4"],
                ),
                _task(
                    f"标签筛选{_MARK}",
                    TaskStatus.COMPLETED,
                    [ids["assetPackMember"]],
                    task_id=ids["taskPack"],
                ),
                _task(
                    f"标签筛选{_MARK}",
                    TaskStatus.COMPLETED,
                    [ids["assetHiddenMember"]],
                    task_id=ids["taskHidden"],
                ),
                _task(
                    f"标签筛选{ids['derived']}",
                    TaskStatus.COMPLETED,
                    [ids["assetA"]],
                    derived_from=ids["t1"],
                    task_id=ids["derived"],
                ),
                ImageJob(
                    name=f"标签筛选生图{_MARK}",
                    prompt="标签筛选",
                    size="1024x1024",
                    count=1,
                    status=STATUS_SUCCEEDED,
                    model="生图模型",
                    owner_id=ADMIN,
                    output_url="images/tag-filter.png",
                    cover_url="images/cover.png",
                    reference_json=json.dumps([{"assetId": ids["imageAsset"]}]),
                    created_at=datetime(2030, 6, 2, tzinfo=UTC),
                ),
            ]
        )
        await session.commit()

    yield ids

    async with get_session_factory()() as session:
        from sqlalchemy import delete

        await session.execute(
            delete(VideoTask).where(VideoTask.id.in_(
                [
                    ids["t1"], ids["t2"], ids["t3"], ids["t4"], ids["derived"],
                    ids["taskPack"], ids["taskHidden"],
                ]
            ))
        )
        await session.execute(
            delete(ImageJob).where(ImageJob.name == f"标签筛选生图{_MARK}")
        )
        await session.execute(
            delete(LibraryPackItem).where(
                LibraryPackItem.pack_id.in_([ids["pack"], ids["hiddenPack"]])
            )
        )
        await session.execute(
            delete(LibraryAssetTag).where(
                LibraryAssetTag.asset_id.in_(
                    [
                        ids["assetA"],
                        ids["assetB"],
                        ids["assetTrash"],
                        ids["assetForeign"],
                        ids["imageAsset"], ids["assetPackMember"], ids["assetHiddenMember"],
                        ids["pack"], ids["hiddenPack"],
                    ]
                )
            )
        )
        await session.execute(
            delete(LibraryAsset).where(
                LibraryAsset.id.in_(
                    [
                        ids["assetA"],
                        ids["assetB"],
                        ids["assetTrash"],
                        ids["assetForeign"],
                        ids["imageAsset"], ids["assetPackMember"], ids["assetHiddenMember"],
                        ids["pack"], ids["hiddenPack"],
                    ]
                )
            )
        )
        await session.execute(
            delete(LibraryTag).where(
                LibraryTag.id.in_(
                    [
                        ids["dimProduct"],
                        ids["dimRole"],
                        ids["tagA"],
                        ids["tagB"],
                        ids["tagRole"],
                        ids["tagSolo"],
                        ids["tagImage"], ids["tagPack"], ids["tagHidden"],
                    ]
                )
            )
        )
        await session.commit()
    await _clear_config()


def _feed(client: TestClient, **params: str) -> dict:
    response = client.get(f"{API}/tasks/feed", params=params)
    assert response.status_code == 200, response.text
    return response.json()["data"]


def _list(client: TestClient, **params: str) -> dict:
    response = client.get(f"{API}/tasks", params=params)
    assert response.status_code == 200, response.text
    return response.json()["data"]


def _options(client: TestClient, headers: dict[str, str] | None = None) -> dict:
    response = client.get(
        f"{API}/tasks/feed/tag-options",
        params={"scope": "mine"},
        headers=headers,
    )
    assert response.status_code == 200, response.text
    return response.json()["data"]


async def test_feed_filters_by_tag_and_narrows_stats(
    client: TestClient, tagged_tasks: dict[str, str]
) -> None:
    data = _feed(
        client,
        source="video",
        tagId=tagged_tasks["tagA"],
        keyword="标签筛选",
        pageSize="100",
    )

    assert [item["id"] for item in data["items"]] == [tagged_tasks["t1"]]
    assert data["total"] == 1
    assert data["stats"]["all"] == 1, "统计也要按标签收窄，不能沿用未筛选的 2"
    assert data["stats"]["completed"] == 1


async def test_solo_root_tag_is_filterable(
    client: TestClient, tagged_tasks: dict[str, str]
) -> None:
    data = _feed(client, source="video", tagId=tagged_tasks["tagSolo"], keyword="标签筛选")
    assert [item["id"] for item in data["items"]] == [tagged_tasks["t1"]]


async def test_derived_trashed_and_unreadable_are_excluded(
    client: TestClient, tagged_tasks: dict[str, str]
) -> None:
    desired = _feed(client, source="video", tagId=tagged_tasks["tagA"], keyword="标签筛选")
    ids = [item["id"] for item in desired["items"]]

    assert tagged_tasks["derived"] not in ids, "派生任务不进列表"
    assert tagged_tasks["t3"] not in ids, "回收站素材的标签不参与"
    assert tagged_tasks["t4"] not in ids, "他人私有素材的标签不参与"
    assert len(ids) == 1


async def test_plain_tasks_list_uses_the_same_tag_filter(
    client: TestClient, tagged_tasks: dict[str, str]
) -> None:
    data = _list(client, tagId=tagged_tasks["tagA"], keyword="标签筛选")
    assert [item["id"] for item in data["items"]] == [tagged_tasks["t1"]]
    assert data["total"] == 1
    assert data["stats"]["all"] == 1, "列表 stats 同样按标签收窄"
    assert data["stats"]["completed"] == 1


async def test_unknown_tag_is_empty_not_error(
    client: TestClient, tagged_tasks: dict[str, str]
) -> None:
    data = _feed(client, source="video", tagId="not-a-real-tag", keyword="标签筛选")
    assert data["items"] == []
    assert data["total"] == 0


async def test_empty_tag_id_is_treated_as_no_filter(
    client: TestClient, tagged_tasks: dict[str, str]
) -> None:
    data = _feed(client, source="video", tagId="", keyword="标签筛选", pageSize="100")
    assert data["total"] >= 2, "空串 = 不传，不按标签过滤"
    assert {item["id"] for item in data["items"]} >= {
        tagged_tasks["t1"],
        tagged_tasks["t2"],
    }


async def test_overlong_tag_id_is_rejected(
    client: TestClient, tagged_tasks: dict[str, str]
) -> None:
    response = client.get(
        f"{API}/tasks/feed",
        params={"tagId": "x" * 33, "keyword": "标签筛选"},
    )
    assert response.status_code == 422, response.text


async def test_source_image_with_tag_is_empty_not_error(
    client: TestClient, tagged_tasks: dict[str, str]
) -> None:
    data = _feed(client, source="image", tagId=tagged_tasks["tagA"], keyword="标签筛选")

    assert data["items"] == []
    assert data["total"] == 0
    assert data["stats"] == {
        "all": 0,
        "running": 0,
        "completed": 0,
        "failed": 0,
        "attention": 0,
        "cancelled": 0,
    }
    assert data["warnings"] == []


async def test_source_all_with_tag_skips_images(
    client: TestClient, tagged_tasks: dict[str, str]
) -> None:
    data = _feed(client, source="all", tagId=tagged_tasks["tagA"], keyword="标签筛选")
    assert {item["source"] for item in data["items"]} == {"video"}
    assert [item["id"] for item in data["items"]] == [tagged_tasks["t1"]]


async def test_without_tag_feed_still_returns_both_sources(
    client: TestClient, tagged_tasks: dict[str, str]
) -> None:
    data = _feed(client, source="all", keyword="标签筛选", pageSize="100")
    sources = {item["source"] for item in data["items"]}
    assert sources == {"video", "image"}, "不传 tagId 时行为必须不变"


async def test_tag_options_only_lists_used_video_tags(
    client: TestClient, tagged_tasks: dict[str, str]
) -> None:
    await _clear_config()
    body = _options(client)
    dimensions = {item["id"]: item for item in body["dimensions"]}

    product = dimensions[tagged_tasks["dimProduct"]]
    assert sorted(value["id"] for value in product["values"]) == sorted(
        [tagged_tasks["tagA"], tagged_tasks["tagB"], tagged_tasks["tagPack"]]
    )
    solo = dimensions[tagged_tasks["tagSolo"]]
    assert solo["values"] == [], "孤立一级以空 values 返回，它自己就是可筛值"
    assert tagged_tasks["dimRole"] not in dimensions, "只有他人任务用到的维度不出现"
    assert tagged_tasks["tagImage"] not in {
        value["id"] for value in product["values"]
    }, "只有生图用到的标签不出现"


async def test_visible_pack_member_is_filterable_and_listed(
    client: TestClient, tagged_tasks: dict[str, str]
) -> None:
    """通过可见封装才能读的私有成员：任务卡能显示标签，筛选/选项也必须同源。"""
    data = _feed(
        client,
        source="video",
        tagId=tagged_tasks["tagPack"],
        keyword="标签筛选",
    )
    assert [item["id"] for item in data["items"]] == [tagged_tasks["taskPack"]]

    await _clear_config()
    body = _options(client)
    product = next(
        item for item in body["dimensions"] if item["id"] == tagged_tasks["dimProduct"]
    )
    assert tagged_tasks["tagPack"] in {value["id"] for value in product["values"]}


async def test_invisible_pack_member_is_not_filterable_or_listed(
    client: TestClient, tagged_tasks: dict[str, str]
) -> None:
    """他人私有的封装成员：materialTags 读不到，筛选/选项也不能出现。"""
    data = _feed(
        client,
        source="video",
        tagId=tagged_tasks["tagHidden"],
        keyword="标签筛选",
    )
    assert data["items"] == []
    assert data["total"] == 0

    await _clear_config()
    body = _options(client)
    all_value_ids = {
        value["id"] for item in body["dimensions"] for value in item["values"]
    }
    assert tagged_tasks["tagHidden"] not in all_value_ids


async def test_tag_options_respects_configured_dimensions(
    client: TestClient, tagged_tasks: dict[str, str]
) -> None:
    await _configure([tagged_tasks["dimProduct"]])
    body = _options(client)
    assert [item["id"] for item in body["dimensions"]] == [tagged_tasks["dimProduct"]]

    await _configure([tagged_tasks["dimRole"]])
    body = _options(client)
    assert body["dimensions"] == [], "配了但没有 used 的维度不出现"

    await _configure([tagged_tasks["tagSolo"]])
    body = _options(client)
    assert [item["id"] for item in body["dimensions"]] == [tagged_tasks["tagSolo"]]


async def test_tag_options_ignore_status_and_keyword(
    client: TestClient, tagged_tasks: dict[str, str]
) -> None:
    await _clear_config()
    body = _options(client)
    dims = {item["id"]: item for item in body["dimensions"]}
    values = {value["id"] for value in dims[tagged_tasks["dimProduct"]]["values"]}
    assert {tagged_tasks["tagA"], tagged_tasks["tagB"]} <= values, (
        "选项不按状态/关键词收窄：四条可见任务用到的标签都要在"
    )


def test_tag_options_do_not_leak_without_read_all(client: TestClient) -> None:
    """scope=all 但无 task:read:all 时按 mine 降级：

    viewer 自己有一条带标签的任务、管理员也有一条带另一标签的任务；
    结果只能出现 viewer 自己的标签（既能区分「降级」与「无数据」，也能证明没泄露）。
    """
    viewer = _bearer(client, f"tag-viewer-{_MARK}", permissions=("task:read",))
    viewer_id = client.get(f"{API}/identity/me", headers=viewer).json()["data"]["id"]
    ids = asyncio.run(_seed_scope_tasks(viewer_id))
    try:
        response = client.get(
            f"{API}/tasks/feed/tag-options",
            params={"scope": "all"},
            headers=viewer,
        )
        assert response.status_code == 200, response.text
        dimensions = response.json()["data"]["dimensions"]
        # 孤立一级的可用值就是维度自身（values 为空）
        value_ids = {
            value["id"] for item in dimensions for value in item["values"]
        } | {
            item["id"] for item in dimensions if not item["values"]
        }
        assert value_ids == {ids["viewerTag"]}, "只出现自己的标签"
        assert ids["adminTag"] not in value_ids, "不得泄露他人任务的标签"
    finally:
        asyncio.run(_cleanup_scope_tasks(ids))


async def _seed_scope_tasks(viewer_id: str) -> dict[str, str]:
    ids = {key: uuid.uuid4().hex for key in (
        "viewerAsset", "viewerTag", "viewerTask",
        "adminAsset", "adminTag", "adminTask",
    )}
    async with get_session_factory()() as session:
        session.add_all(
            [
                LibraryTag(
                    id=ids["viewerTag"], name=f"自己的词{_MARK}", parent_id="", created_by=viewer_id
                ),
                LibraryTag(
                    id=ids["adminTag"], name=f"他人的词{_MARK}", parent_id="", created_by=ADMIN
                ),
                _asset(ids["viewerAsset"], "自己的素材.png", owner=viewer_id),
                _asset(ids["adminAsset"], "他人的素材.png"),
                LibraryAssetTag(
                    id=uuid.uuid4().hex,
                    asset_id=ids["viewerAsset"],
                    tag_id=ids["viewerTag"],
                ),
                LibraryAssetTag(
                    id=uuid.uuid4().hex,
                    asset_id=ids["adminAsset"],
                    tag_id=ids["adminTag"],
                ),
                _task(
                    f"自己的任务{_MARK}",
                    TaskStatus.COMPLETED,
                    [ids["viewerAsset"]],
                    author=viewer_id,
                    task_id=ids["viewerTask"],
                ),
                _task(
                    f"他人的任务{_MARK}",
                    TaskStatus.COMPLETED,
                    [ids["adminAsset"]],
                    task_id=ids["adminTask"],
                ),
            ]
        )
        await session.commit()
    return ids


async def _cleanup_scope_tasks(ids: dict[str, str]) -> None:
    async with get_session_factory()() as session:
        from sqlalchemy import delete

        await session.execute(
            delete(VideoTask).where(VideoTask.id.in_([ids["viewerTask"], ids["adminTask"]]))
        )
        await session.execute(
            delete(LibraryAssetTag).where(
                LibraryAssetTag.asset_id.in_([ids["viewerAsset"], ids["adminAsset"]])
            )
        )
        await session.execute(
            delete(LibraryAsset).where(
                LibraryAsset.id.in_([ids["viewerAsset"], ids["adminAsset"]])
            )
        )
        await session.execute(
            delete(LibraryTag).where(LibraryTag.id.in_([ids["viewerTag"], ids["adminTag"]]))
        )
        await session.commit()
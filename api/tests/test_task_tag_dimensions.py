"""任务卡上的素材标签受全局配置控制：配了哪些一级维度，卡上就只显示那些维度下的二级标签。

钉住五件事：

1. **没配置 = 全给**：这一项是收窄工具，不是开关 —— 配之前卡片显示的就是全部标签；
2. **配了一级维度 = 只给它下面的二级取值**；
3. **孤立的一级（没有下级）= 配了它就给它自己**：它本身就是个能打标的词；
4. **写错要报错**：写一个不存在的一级标签必须 400，否则卡片会悄悄不再显示标签，
   而没人知道是配置错了；
5. **环境变量优先**：由环境变量提供时页面改不动，写入要明确拒绝，不假装保存成功。
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete
from tests_template_helpers import ADMIN, API

from core.runtime_keys import TASK_CARD_TAG_DIMENSIONS
from db.runtime_settings import RuntimeSetting
from db.session import get_session_factory
from infra.runtime_settings import store
from infra.runtime_settings.resolve import get_resolver
from modules.library.models import LibraryAsset, LibraryAssetTag, LibraryTag
from modules.task.enums import TaskStatus
from modules.task.models import VideoTask

# 名字带随机后缀：库里还留着别的用例造的标签与素材，同名会撞唯一索引。
_MARK = uuid.uuid4().hex[:6]
DIM_PRODUCT = f"产品{_MARK}"
DIM_ROLE = f"角色{_MARK}"
TAG_3030 = f"3030{_MARK}"
TAG_T35 = f"T35{_MARK}"
TAG_CAICAI = f"菜菜{_MARK}"
# 孤立的一级：没有下级，本身就是个能直接打在素材上的词。
TAG_SOLO = f"音乐{_MARK}"


@pytest.fixture
async def tagged_task() -> AsyncIterator[dict[str, str]]:
    """一条任务 + 一张素材：素材上挂着「产品 / 3030」「角色 / 菜菜」与一个孤立的一级。

    三个维度正好覆盖三条规则：二级取值（3030）、另一个维度下的二级（菜菜）、
    以及没有下级的一级（音乐）。
    """
    asset_id = uuid.uuid4().hex
    task_id = uuid.uuid4().hex
    dim_product = uuid.uuid4().hex
    dim_role = uuid.uuid4().hex
    tag_3030 = uuid.uuid4().hex
    tag_t35 = uuid.uuid4().hex
    tag_caicai = uuid.uuid4().hex
    tag_solo = uuid.uuid4().hex

    async with get_session_factory()() as session:
        session.add_all(
            [
                LibraryTag(id=dim_product, name=DIM_PRODUCT, parent_id="", created_by=ADMIN),
                LibraryTag(id=dim_role, name=DIM_ROLE, parent_id="", created_by=ADMIN),
                LibraryTag(
                    id=tag_3030, name=TAG_3030, parent_id=dim_product, created_by=ADMIN
                ),
                LibraryTag(
                    id=tag_t35, name=TAG_T35, parent_id=dim_product, created_by=ADMIN
                ),
                LibraryTag(
                    id=tag_caicai, name=TAG_CAICAI, parent_id=dim_role, created_by=ADMIN
                ),
                LibraryTag(id=tag_solo, name=TAG_SOLO, parent_id="", created_by=ADMIN),
                LibraryAsset(
                    id=asset_id,
                    name="维度配置参考图.png",
                    kind="image",
                    origin="upload",
                    mime_type="image/png",
                    size_bytes=1024,
                    storage_key="media/dimension.png",
                    owner_id=ADMIN,
                    visibility="personal",
                    state="active",
                ),
                LibraryAssetTag(id=uuid.uuid4().hex, asset_id=asset_id, tag_id=tag_3030),
                LibraryAssetTag(id=uuid.uuid4().hex, asset_id=asset_id, tag_id=tag_caicai),
                LibraryAssetTag(id=uuid.uuid4().hex, asset_id=asset_id, tag_id=tag_solo),
                VideoTask(
                    id=task_id,
                    title=f"维度配置测试{_MARK}",
                    prompt="维度配置测试",
                    status=TaskStatus.COMPLETED.value,
                    model="Seedance 2.5",
                    author_id=ADMIN,
                    author_name="维度配置",
                    reference_library_ids=[asset_id],
                ),
            ]
        )
        await session.commit()

    yield {
        "task": task_id,
        "dimProduct": dim_product,
        "dimRole": dim_role,
        "tagSolo": tag_solo,
        "tag3030": tag_3030,
    }

    async with get_session_factory()() as session:
        await session.execute(delete(VideoTask).where(VideoTask.id == task_id))
        await session.execute(
            delete(LibraryAssetTag).where(LibraryAssetTag.asset_id == asset_id)
        )
        await session.execute(
            delete(LibraryAsset).where(LibraryAsset.id == asset_id)
        )
        await session.execute(
            delete(LibraryTag).where(
                LibraryTag.id.in_(
                    [dim_product, dim_role, tag_3030, tag_t35, tag_caicai, tag_solo]
                )
            )
        )
        await session.execute(
            delete(RuntimeSetting).where(RuntimeSetting.key == TASK_CARD_TAG_DIMENSIONS)
        )
        await session.commit()
    await get_resolver().refresh(force=True)


async def _configure(dimension_ids: list[str]) -> None:
    """写全局配置（走真实的存储路径：落库 + 刷新进程内快照）。"""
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


def _material_tags(client: TestClient, task_id: str) -> list[str]:
    data = client.get(
        f"{API}/tasks/feed", params={"keyword": "维度配置测试", "pageSize": 50}
    ).json()["data"]
    for item in data["items"]:
        video = item.get("video")
        if video and video["id"] == task_id:
            return list(video["materialTags"])
    return []


async def test_unconfigured_shows_every_material_tag(
    client: TestClient, tagged_task: dict[str, str]
) -> None:
    """没配 = 全给：这一项是收窄工具，不能把卡片上的标签清空。"""
    await _clear_config()

    # 顺序跟着关联表的物理顺序走（不是「素材上挂的先后」），所以比集合：
    # 这里要钉的是「三个都在」，不是「谁在前」。
    assert sorted(_material_tags(client, tagged_task["task"])) == sorted(
        [TAG_3030, TAG_CAICAI, TAG_SOLO]
    )


async def test_configured_dimension_limits_tags_to_its_children(
    client: TestClient, tagged_task: dict[str, str]
) -> None:
    """配了「产品」就只显示产品下面那些二级取值。"""
    await _configure([tagged_task["dimProduct"]])

    assert _material_tags(client, tagged_task["task"]) == [TAG_3030]


async def test_configured_isolated_root_shows_itself(
    client: TestClient, tagged_task: dict[str, str]
) -> None:
    """孤立的一级（没有下级）本身就是能打标的词：配了它就显示它自己。"""
    await _configure([tagged_task["tagSolo"]])

    assert _material_tags(client, tagged_task["task"]) == [TAG_SOLO]


async def test_ops_endpoint_lists_dimensions_and_saves_choice(
    client: TestClient, tagged_task: dict[str, str]
) -> None:
    """运维端点：能列出词表里的一级维度，勾选后能存下来。"""
    await _clear_config()

    response = client.get(f"{API}/model-driver/tag-dimensions")
    assert response.status_code == 200, response.text
    body = response.json()["data"]
    dimensions = {item["id"]: item for item in body["dimensions"]}
    assert tagged_task["dimProduct"] in dimensions
    assert dimensions[tagged_task["dimProduct"]]["name"] == DIM_PRODUCT
    # 顺序不作断言：取值按 (created_at, id) 排，而同一批创建的标签 created_at
    # 相同 → 退化成按随机 id 排。顺序不是这个端点的契约，写死顺序就是写了个
    # 靠运气过的用例（换一批 uuid 就会红）。
    values = dimensions[tagged_task["dimProduct"]]["values"]
    assert sorted(value["name"] for value in values) == sorted([TAG_3030, TAG_T35])
    assert body["configured"] == []

    response = client.put(
        f"{API}/model-driver/tag-dimensions",
        json={"dimensionIds": [tagged_task["dimProduct"]]},
    )
    assert response.status_code == 200, response.text
    assert response.json()["data"]["configured"] == [tagged_task["dimProduct"]]

    response = client.get(f"{API}/model-driver/tag-dimensions")
    assert response.json()["data"]["configured"] == [tagged_task["dimProduct"]]


async def test_ops_endpoint_rejects_unknown_dimension(
    client: TestClient, tagged_task: dict[str, str]
) -> None:
    """写一个不存在的一级标签要 400：写进去卡片就悄悄不再显示标签了。"""
    response = client.put(
        f"{API}/model-driver/tag-dimensions",
        json={"dimensionIds": ["not-a-real-dimension"]},
    )

    assert response.status_code == 400, response.text


async def test_env_provided_config_cannot_be_written(
    client: TestClient,
    tagged_task: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """环境变量优先：页面改不动，写入要明确拒绝而不是「保存成功但不生效」。"""
    monkeypatch.setenv(TASK_CARD_TAG_DIMENSIONS, tagged_task["dimProduct"])

    response = client.put(
        f"{API}/model-driver/tag-dimensions",
        json={"dimensionIds": [tagged_task["dimRole"]]},
    )

    assert response.status_code == 400, response.text
    assert "环境变量" in response.text


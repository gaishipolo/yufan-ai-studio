"""AI 分类建议的应用：人工编辑、冲突跳过、审计与计数一致性。

这里不走模型也不跑 worker：先把任务与建议直接推到「已完成」状态（模拟 worker
已经产出结论），再从 HTTP 接口应用。断言的是外部行为：素材最终类别/标签、
建议状态与应用信息、逐条跳过原因、任务汇总与审计。

为什么冲突不让整批失败：审核弹窗里一条素材可能刚好被人工整理过，另外九条仍然
应该能应用；因此「跳过」是正常结果，不是 HTTP 错误。
"""

from __future__ import annotations

import asyncio
import json
import uuid
from collections.abc import Iterator
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient
from library_support import insert_asset, make_user, put_blob
from sqlalchemy import delete, select

from core import audit
from db.session import get_session_factory
from modules.mixcut import classification_config
from modules.mixcut.classification_settings import CLASSIFICATION_SETTINGS_KEY
from modules.mixcut.models import (
    MixcutAsset,
    MixcutAssetTag,
    MixcutClassificationSuggestion,
    MixcutClassificationTask,
    MixcutTag,
)

API = "/api/v1"
PROVIDER = "clstask"
VIDEO_MODEL = f"{PROVIDER}/vlm"
VIDEO_BYTES = b"\x00\x00\x00\x18ftypmp42fake-video-payload-for-apply"

#: 本文件创建的素材引用 / 标签 / 任务：用例结束后清掉，别把未分类计数和词表
#: 留给别的文件（`test_mixcut_assets.py` 有绝对计数断言）。
_CREATED_REFERENCES: list[str] = []
_CREATED_TAG_IDS: list[str] = []
_CREATED_TASK_IDS: list[str] = []


# --------------------------------------------------------------------------- #
# 夹具与助手
# --------------------------------------------------------------------------- #
def _admin(client: TestClient) -> tuple[dict[str, str], str]:
    response = client.post(
        f"{API}/identity/login",
        json={"username": "admin", "password": "admin@12345"},
    )
    assert response.status_code == 200, response.text
    body = response.json()["data"]
    return {"Authorization": f"Bearer {body['accessToken']}"}, str(body["user"]["id"])


def _install_provider(monkeypatch: pytest.MonkeyPatch) -> None:
    values = {
        f"LLM_{PROVIDER.upper()}_BASE_URL": "https://llm.example.com/v1",
        f"LLM_{PROVIDER.upper()}_API_KEY": "sk-test",
        f"LLM_{PROVIDER.upper()}_MODELS": json.dumps(
            [{"id": VIDEO_MODEL, "upstream": "vlm", "capabilities": ["text", "video"]}]
        ),
    }
    monkeypatch.setattr(
        classification_config,
        "get_resolver",
        lambda: SimpleNamespace(values=lambda: values),
    )


async def _clear_settings() -> None:
    async with get_session_factory()() as session:
        from db.app_meta import AppMeta

        await session.execute(
            delete(AppMeta).where(AppMeta.key == CLASSIFICATION_SETTINGS_KEY)
        )
        await session.commit()


@pytest.fixture(autouse=True)
def _isolated_settings() -> Iterator[None]:
    asyncio.run(_clear_settings())
    yield
    asyncio.run(_clear_settings())


@pytest.fixture(autouse=True)
def _cleanup_rows() -> Iterator[None]:
    yield
    references = list(_CREATED_REFERENCES)
    tags = list(_CREATED_TAG_IDS)
    tasks = list(_CREATED_TASK_IDS)
    _CREATED_REFERENCES[:] = []
    _CREATED_TAG_IDS[:] = []
    _CREATED_TASK_IDS[:] = []
    if not (references or tags or tasks):
        return

    async def run() -> None:
        async with get_session_factory()() as session:
            if references:
                await session.execute(
                    delete(MixcutAssetTag).where(
                        MixcutAssetTag.mixcut_asset_id.in_(references)
                    )
                )
                await session.execute(
                    delete(MixcutAsset).where(MixcutAsset.id.in_(references))
                )
            if tags:
                await session.execute(delete(MixcutTag).where(MixcutTag.id.in_(tags)))
            if tasks:
                await session.execute(
                    delete(MixcutClassificationSuggestion).where(
                        MixcutClassificationSuggestion.task_id.in_(tasks)
                    )
                )
                await session.execute(
                    delete(MixcutClassificationTask).where(
                        MixcutClassificationTask.id.in_(tasks)
                    )
                )
            await session.commit()

    asyncio.run(run())


@pytest.fixture
def captured_audit() -> Iterator[list[audit.AuditEntry]]:
    from db.audit_sink import write

    entries: list[audit.AuditEntry] = []

    async def sink(entry: audit.AuditEntry) -> None:
        entries.append(entry)

    audit.set_audit_sink(sink)
    yield entries
    audit.set_audit_sink(write)


def _save_settings(client: TestClient, headers: dict[str, str]) -> None:
    response = client.put(
        f"{API}/mixcut/classification/settings",
        json={
            "model": VIDEO_MODEL,
            "systemPrompt": "应用测试提示词",
            "temperature": 0.4,
            "maxTokens": 512,
            "timeoutSec": 60,
            "budgetSec": 90,
        },
        headers=headers,
    )
    assert response.status_code == 200, response.text


def _video_reference(
    client: TestClient, headers: dict[str, str], owner_id: str
) -> str:
    key = put_blob(f"mixcut-classify-apply/{owner_id}/{uuid.uuid4().hex}.mp4", VIDEO_BYTES)
    library_asset_id = insert_asset(
        owner_id=owner_id,
        state="active",
        kind="video",
        mime_type="video/mp4",
        storage_key=key,
        duration=12.0,
        size_bytes=len(VIDEO_BYTES),
        name="待应用素材.mp4",
    )
    added = client.post(
        f"{API}/mixcut/assets",
        json={"libraryAssetIds": [library_asset_id]},
        headers=headers,
    )
    assert added.status_code == 201, added.text
    items = client.get(
        f"{API}/mixcut/assets",
        params={"libraryAssetId": library_asset_id},
        headers=headers,
    ).json()["data"]["items"]
    assert len(items) == 1, items
    reference_id = str(items[0]["id"])
    _CREATED_REFERENCES.append(reference_id)
    return reference_id


def _create_tag(
    client: TestClient, headers: dict[str, str], category_id: str, label: str
) -> str:
    response = client.post(
        f"{API}/mixcut/tags",
        json={"name": f"{label}-{uuid.uuid4().hex[:8]}", "categoryId": category_id},
        headers=headers,
    )
    assert response.status_code == 201, response.text
    tag_id = str(response.json()["data"]["id"])
    _CREATED_TAG_IDS.append(tag_id)
    return tag_id


def _create_task(
    client: TestClient, headers: dict[str, str], asset_ids: list[str]
) -> str:
    response = client.post(
        f"{API}/mixcut/classification/tasks",
        json={"assetIds": asset_ids},
        headers=headers,
    )
    assert response.status_code == 201, response.text
    task_id = str(response.json()["data"]["id"])
    _CREATED_TASK_IDS.append(task_id)
    return task_id


def _complete_task(
    task_id: str, results: dict[str, tuple[str | None, list[str]]]
) -> None:
    """模拟 worker 完成：任务置「完成」，逐条建议置「成功」并带类别/标签。"""

    async def run() -> None:
        async with get_session_factory()() as session:
            task = await session.get(MixcutClassificationTask, task_id)
            assert task is not None
            task.status = "completed"
            rows = (
                await session.scalars(
                    select(MixcutClassificationSuggestion).where(
                        MixcutClassificationSuggestion.task_id == task_id
                    )
                )
            ).all()
            assert len(rows) == len(results)
            for row in rows:
                category_id, tag_ids = results[row.asset_id]
                row.status = "succeeded"
                row.category_id = category_id
                row.tag_ids = tag_ids
                row.confidence = 0.8
                row.reason = "模型理由正文-不应进审计"
                row.raw_response = "原始回复正文-不应进审计"
                row.error = ""
            await session.commit()

    asyncio.run(run())


def _suggestion_rows(task_id: str) -> dict[str, dict[str, Any]]:
    async def run() -> dict[str, dict[str, Any]]:
        async with get_session_factory()() as session:
            rows = (
                await session.scalars(
                    select(MixcutClassificationSuggestion).where(
                        MixcutClassificationSuggestion.task_id == task_id
                    )
                )
            ).all()
            return {
                row.asset_id: {
                    "id": row.id,
                    "status": row.status,
                    "error": row.error,
                    "applied_by": row.applied_by,
                    "applied_at": row.applied_at,
                    "applied_category_id": row.applied_category_id,
                    "applied_tag_ids": list(row.applied_tag_ids or []),
                }
                for row in rows
            }

    return asyncio.run(run())


def _asset_row(reference_id: str) -> dict[str, Any]:
    async def run() -> dict[str, Any]:
        async with get_session_factory()() as session:
            row = await session.get(MixcutAsset, reference_id)
            assert row is not None
            return {
                "category_id": row.category_id,
                "classification_version": row.classification_version,
            }

    return asyncio.run(run())


def _asset_tags(reference_id: str) -> list[str]:
    async def run() -> list[str]:
        async with get_session_factory()() as session:
            return list(
                await session.scalars(
                    select(MixcutAssetTag.tag_id).where(
                        MixcutAssetTag.mixcut_asset_id == reference_id
                    )
                )
            )

    return asyncio.run(run())


def _set_asset_version(reference_id: str, version: int) -> None:
    """模拟人工改过分类状态又清空：素材仍未分类，但版本已前进。"""

    async def run() -> None:
        async with get_session_factory()() as session:
            row = await session.get(MixcutAsset, reference_id)
            assert row is not None
            row.classification_version = version
            await session.commit()

    asyncio.run(run())


def _suggestion_id(task_id: str, reference_id: str) -> str:
    return str(_suggestion_rows(task_id)[reference_id]["id"])


def _apply(
    client: TestClient, headers: dict[str, str], task_id: str, items: list[dict[str, Any]]
):
    return client.post(
        f"{API}/mixcut/classification/tasks/{task_id}/apply",
        json={"items": items},
        headers=headers,
    )


# --------------------------------------------------------------------------- #
# 成功应用：人工编辑后的类别/标签真正写入素材
# --------------------------------------------------------------------------- #
def test_apply_edited_category_and_tags_writes_asset(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    captured_audit: list[audit.AuditEntry],
) -> None:
    headers, owner_id = _admin(client)
    _install_provider(monkeypatch)
    _save_settings(client, headers)
    reference_id = _video_reference(client, headers, owner_id)
    tag_front = _create_tag(client, headers, "cat_front", "前段标签")
    tag_mid = _create_tag(client, headers, "cat_mid", "中段标签")

    task_id = _create_task(client, headers, [reference_id])
    _complete_task(task_id, {reference_id: ("cat_front", [tag_front])})
    suggestion_id = _suggestion_id(task_id, reference_id)

    response = _apply(
        client,
        headers,
        task_id,
        [
            {
                "suggestionId": suggestion_id,
                "categoryId": "cat_mid",
                "tagIds": [tag_mid],
            }
        ],
    )

    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["applied"] == 1
    assert data["skipped"] == 0
    assert data["results"] == [
        {
            "suggestionId": suggestion_id,
            "assetId": reference_id,
            "status": "applied",
            "categoryId": "cat_mid",
            "tagIds": [tag_mid],
            "reason": "",
        }
    ]
    # 返回刷新后的任务：建议已是 applied，成功数把 applied 计入。
    assert data["task"]["succeededCount"] == 1
    assert data["task"]["failedCount"] == 0
    suggestion = data["task"]["suggestions"][0]
    assert suggestion["status"] == "applied"
    assert suggestion["appliedBy"] == owner_id
    assert suggestion["appliedCategoryId"] == "cat_mid"
    assert suggestion["appliedTagIds"] == [tag_mid]
    assert suggestion["appliedAt"] is not None

    # 素材类别/标签被原子写入，分类版本 +1（发起快照是 0）。
    asset = _asset_row(reference_id)
    assert asset == {"category_id": "cat_mid", "classification_version": 1}
    assert _asset_tags(reference_id) == [tag_mid]

    # 审计：应用与任务汇总各一条；写实际写入的类别/标签，不写模型正文。
    applies = [
        entry
        for entry in captured_audit
        if entry.action == "mixcut.classification.suggestion.apply"
    ]
    assert len(applies) == 1
    entry = applies[0]
    assert entry.actor_id == owner_id
    assert entry.target_id == suggestion_id
    assert entry.detail == {
        "task_id": task_id,
        "asset_id": reference_id,
        "library_asset_id": _asset_library_id(reference_id),
        "status": "applied",
        "applied_category_id": "cat_mid",
        "applied_tag_ids": [tag_mid],
        "reason": "",
        "asset_version_before": 0,
        "asset_version_after": 1,
    }
    assert "模型理由正文" not in json.dumps(entry.detail, ensure_ascii=False)
    summaries = [
        entry
        for entry in captured_audit
        if entry.action == "mixcut.classification.task.apply"
    ]
    assert len(summaries) == 1
    assert summaries[0].detail == {
        "model": VIDEO_MODEL,
        "applied": 1,
        "skipped": 0,
        "total_count": 1,
    }


def _asset_library_id(reference_id: str) -> str:
    async def run() -> str:
        async with get_session_factory()() as session:
            row = await session.get(MixcutAsset, reference_id)
            assert row is not None
            return row.library_asset_id

    return asyncio.run(run())


def test_apply_category_only_leaves_tags_empty(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    headers, owner_id = _admin(client)
    _install_provider(monkeypatch)
    _save_settings(client, headers)
    reference_id = _video_reference(client, headers, owner_id)
    tag_front = _create_tag(client, headers, "cat_front", "前段标签")

    task_id = _create_task(client, headers, [reference_id])
    _complete_task(task_id, {reference_id: ("cat_front", [tag_front])})
    suggestion_id = _suggestion_id(task_id, reference_id)

    response = _apply(
        client,
        headers,
        task_id,
        [{"suggestionId": suggestion_id, "categoryId": "cat_mid", "tagIds": []}],
    )
    assert response.status_code == 200, response.text
    assert response.json()["data"]["applied"] == 1
    assert _asset_row(reference_id) == {
        "category_id": "cat_mid",
        "classification_version": 1,
    }
    assert _asset_tags(reference_id) == []


# --------------------------------------------------------------------------- #
# 跳过：标签跨类别、素材冲突、版本变化、明确不采纳
# --------------------------------------------------------------------------- #
def test_tag_from_another_category_stays_retryable(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    captured_audit: list[audit.AuditEntry],
) -> None:
    headers, owner_id = _admin(client)
    _install_provider(monkeypatch)
    _save_settings(client, headers)
    reference_id = _video_reference(client, headers, owner_id)
    tag_front = _create_tag(client, headers, "cat_front", "前段标签")
    tag_back = _create_tag(client, headers, "cat_back", "后段标签")

    task_id = _create_task(client, headers, [reference_id])
    _complete_task(task_id, {reference_id: ("cat_front", [tag_front])})
    suggestion_id = _suggestion_id(task_id, reference_id)

    response = _apply(
        client,
        headers,
        task_id,
        [
            {
                "suggestionId": suggestion_id,
                "categoryId": "cat_mid",
                "tagIds": [tag_front],
            }
        ],
    )

    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["applied"] == 0
    assert data["skipped"] == 1
    result = data["results"][0]
    assert result["status"] == "skipped"
    assert "不属于所选类别" in result["reason"]
    assert result["categoryId"] is None
    assert result["tagIds"] == []
    # 素材保持未分类、没有标签、版本不动。
    assert _asset_row(reference_id) == {
        "category_id": None,
        "classification_version": 0,
    }
    assert _asset_tags(reference_id) == []
    # 标签写错是**这次提交**的问题，不是对这条建议的定案：建议仍是成功了，
    # 任务里既没有失败也没有跳过，改对标签后再应用一次即可。
    suggestion = _suggestion_row(task_id, reference_id)
    assert suggestion["status"] == "succeeded"
    assert suggestion["error"] == ""
    assert data["task"]["succeededCount"] == 1
    assert data["task"]["failedCount"] == 0
    assert data["task"]["skippedCount"] == 0
    applies = [
        entry
        for entry in captured_audit
        if entry.action == "mixcut.classification.suggestion.apply"
    ]
    assert applies[0].detail["status"] == "skipped"
    assert "不属于所选类别" in applies[0].detail["reason"]

    # 换成新类别词表里的标签再应用：这次写得进去。
    corrected = _apply(
        client,
        headers,
        task_id,
        [
            {
                "suggestionId": suggestion_id,
                "categoryId": "cat_back",
                "tagIds": [tag_back],
            }
        ],
    )
    assert corrected.status_code == 200, corrected.text
    corrected_data = corrected.json()["data"]
    assert corrected_data["applied"] == 1
    assert corrected_data["skipped"] == 0
    assert corrected_data["task"]["succeededCount"] == 1
    assert corrected_data["task"]["skippedCount"] == 0
    assert _asset_row(reference_id) == {
        "category_id": "cat_back",
        "classification_version": 1,
    }
    assert _asset_tags(reference_id) == [tag_back]
    assert _suggestion_row(task_id, reference_id)["status"] == "applied"


def _suggestion_row(task_id: str, reference_id: str) -> dict[str, Any]:
    return _suggestion_rows(task_id)[reference_id]


def test_apply_skips_conflict_and_applies_the_rest(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    headers, owner_id = _admin(client)
    _install_provider(monkeypatch)
    _save_settings(client, headers)
    first = _video_reference(client, headers, owner_id)
    second = _video_reference(client, headers, owner_id)
    tag_front = _create_tag(client, headers, "cat_front", "前段标签")
    tag_back = _create_tag(client, headers, "cat_back", "后段标签")

    task_id = _create_task(client, headers, [first, second])
    _complete_task(
        task_id,
        {first: ("cat_front", [tag_front]), second: ("cat_front", [tag_front])},
    )
    first_suggestion = _suggestion_id(task_id, first)
    second_suggestion = _suggestion_id(task_id, second)

    # 人工先把第二条改成「中段」：应用时应该跳过它，但不影响第一条。
    patched = client.patch(
        f"{API}/mixcut/assets/{second}",
        json={"categoryId": "cat_mid"},
        headers=headers,
    )
    assert patched.status_code == 200, patched.text

    response = _apply(
        client,
        headers,
        task_id,
        [
            {
                "suggestionId": first_suggestion,
                "categoryId": "cat_back",
                "tagIds": [tag_back],
            },
            {
                "suggestionId": second_suggestion,
                "categoryId": "cat_back",
                "tagIds": [],
            },
        ],
    )

    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["applied"] == 1
    assert data["skipped"] == 1
    by_suggestion = {item["suggestionId"]: item for item in data["results"]}
    assert by_suggestion[first_suggestion]["status"] == "applied"
    second_result = by_suggestion[second_suggestion]
    assert second_result["status"] == "skipped"
    assert "已经有类别" in second_result["reason"]

    # 第一条被写成 cat_back；第二条保持人工的 cat_mid，版本仍是人工那次的 1。
    assert _asset_row(first) == {
        "category_id": "cat_back",
        "classification_version": 1,
    }
    assert _asset_tags(first) == [tag_back]
    assert _asset_row(second) == {
        "category_id": "cat_mid",
        "classification_version": 1,
    }
    assert _asset_tags(second) == []

    # 建议状态与任务计数一致：应用 1 + 跳过 1，没有失败；跳过的那条已定案。
    assert _suggestion_row(task_id, first)["status"] == "applied"
    assert _suggestion_row(task_id, second)["status"] == "skipped"
    assert data["task"]["succeededCount"] == 1
    assert data["task"]["failedCount"] == 0
    assert data["task"]["skippedCount"] == 1

    # 历史列表的跳过口径与详情/应用响应一致：同一页一次分组查询现算，
    # 不会出现「详情跳过 1、列表跳过 0」这种按入口变化的两个数。
    history = client.get(
        f"{API}/mixcut/classification/tasks",
        params={"pageSize": 100},
        headers=headers,
    )
    assert history.status_code == 200, history.text
    row = next(
        item for item in history.json()["data"]["items"] if item["id"] == task_id
    )
    assert row["status"] == "completed"
    assert row["succeededCount"] == 1
    assert row["failedCount"] == 0
    assert row["skippedCount"] == 1


def test_version_change_without_category_stays_retryable(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    headers, owner_id = _admin(client)
    _install_provider(monkeypatch)
    _save_settings(client, headers)
    reference_id = _video_reference(client, headers, owner_id)

    task_id = _create_task(client, headers, [reference_id])
    _complete_task(task_id, {reference_id: ("cat_front", [])})
    suggestion_id = _suggestion_id(task_id, reference_id)

    # 模拟：人工改过类别又清空——素材仍未分类，但版本已经前进（发起快照是 0）。
    _set_asset_version(reference_id, 2)

    response = _apply(
        client,
        headers,
        task_id,
        [{"suggestionId": suggestion_id, "categoryId": "cat_front", "tagIds": []}],
    )

    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["applied"] == 0
    assert data["skipped"] == 1
    assert "分类状态已变化" in data["results"][0]["reason"]
    assert _asset_row(reference_id) == {
        "category_id": None,
        "classification_version": 2,
    }
    # 版本变化是环境变化而不是这条建议的结论：建议保持成功，不被定案成跳过。
    suggestion = _suggestion_row(task_id, reference_id)
    assert suggestion["status"] == "succeeded"
    assert suggestion["error"] == ""
    assert data["task"]["succeededCount"] == 1
    assert data["task"]["skippedCount"] == 0


def test_empty_category_explicitly_skips_and_keeps_unclassified(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    headers, owner_id = _admin(client)
    _install_provider(monkeypatch)
    _save_settings(client, headers)
    reference_id = _video_reference(client, headers, owner_id)

    task_id = _create_task(client, headers, [reference_id])
    _complete_task(task_id, {reference_id: ("cat_front", [])})
    suggestion_id = _suggestion_id(task_id, reference_id)

    response = _apply(
        client,
        headers,
        task_id,
        [{"suggestionId": suggestion_id, "categoryId": None, "tagIds": []}],
    )

    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["applied"] == 0
    assert data["skipped"] == 1
    assert "没有选择类别" in data["results"][0]["reason"]
    # 「判不出就保持未分类」：素材不动，建议记为已跳过（这是操作人的明确决定）。
    assert _asset_row(reference_id) == {
        "category_id": None,
        "classification_version": 0,
    }
    assert _suggestion_row(task_id, reference_id)["status"] == "skipped"
    assert data["task"]["succeededCount"] == 0
    assert data["task"]["skippedCount"] == 1


def test_classified_asset_reports_conflict_before_missing_category(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """素材早就有类别时，原因必须说「素材已经有类别」，而不是「没有选择类别」。"""
    headers, owner_id = _admin(client)
    _install_provider(monkeypatch)
    _save_settings(client, headers)
    reference_id = _video_reference(client, headers, owner_id)

    task_id = _create_task(client, headers, [reference_id])
    _complete_task(task_id, {reference_id: ("cat_front", [])})
    suggestion_id = _suggestion_id(task_id, reference_id)
    # 人工先给它定了类别（版本随之前进），然后审核弹窗里这条没勾类别。
    patched = client.patch(
        f"{API}/mixcut/assets/{reference_id}",
        json={"categoryId": "cat_back"},
        headers=headers,
    )
    assert patched.status_code == 200, patched.text

    response = _apply(
        client,
        headers,
        task_id,
        [{"suggestionId": suggestion_id, "categoryId": None, "tagIds": []}],
    )

    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["skipped"] == 1
    reason = data["results"][0]["reason"]
    assert "已经有类别" in reason
    assert "没有选择类别" not in reason
    # 人工结果不被覆盖，建议定案为跳过（素材已被人工处理）。
    assert _asset_row(reference_id)["category_id"] == "cat_back"
    assert _suggestion_row(task_id, reference_id)["status"] == "skipped"
    assert data["task"]["skippedCount"] == 1


def test_deleted_asset_is_skipped_and_settled(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """素材引用已被删除：就算操作人没勾类别，原因也得说「已删除」并定案。"""
    headers, owner_id = _admin(client)
    _install_provider(monkeypatch)
    _save_settings(client, headers)
    reference_id = _video_reference(client, headers, owner_id)

    task_id = _create_task(client, headers, [reference_id])
    _complete_task(task_id, {reference_id: ("cat_front", [])})
    suggestion_id = _suggestion_id(task_id, reference_id)
    removed = client.delete(f"{API}/mixcut/assets/{reference_id}", headers=headers)
    assert removed.status_code == 200, removed.text

    response = _apply(
        client,
        headers,
        task_id,
        [{"suggestionId": suggestion_id, "categoryId": None, "tagIds": []}],
    )

    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["applied"] == 0
    assert data["skipped"] == 1
    reason = data["results"][0]["reason"]
    assert "已被删除" in reason
    assert "没有选择类别" not in reason
    # 历史保留、建议定案：素材没了，这条建议不可能再应用。
    assert _suggestion_row(task_id, reference_id)["status"] == "skipped"
    assert data["task"]["skippedCount"] == 1


def test_unknown_tag_and_category_stay_retryable(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    headers, owner_id = _admin(client)
    _install_provider(monkeypatch)
    _save_settings(client, headers)
    reference_id = _video_reference(client, headers, owner_id)

    task_id = _create_task(client, headers, [reference_id])
    _complete_task(task_id, {reference_id: ("cat_front", [])})
    suggestion_id = _suggestion_id(task_id, reference_id)

    missing_category = _apply(
        client,
        headers,
        task_id,
        [{"suggestionId": suggestion_id, "categoryId": "no-such-category"}],
    )
    assert missing_category.status_code == 200, missing_category.text
    assert "类别不存在" in missing_category.json()["data"]["results"][0]["reason"]
    # 类别写错不定案：建议仍是成功，换一个存在的类别就能应用。
    assert _suggestion_row(task_id, reference_id)["status"] == "succeeded"
    assert missing_category.json()["data"]["task"]["skippedCount"] == 0

    missing_tag = _apply(
        client,
        headers,
        task_id,
        [
            {
                "suggestionId": suggestion_id,
                "categoryId": "cat_front",
                "tagIds": ["no-such-tag"],
            }
        ],
    )
    assert missing_tag.status_code == 200, missing_tag.text
    assert "标签不存在" in missing_tag.json()["data"]["results"][0]["reason"]
    assert _asset_row(reference_id) == {
        "category_id": None,
        "classification_version": 0,
    }

    corrected = _apply(
        client,
        headers,
        task_id,
        [{"suggestionId": suggestion_id, "categoryId": "cat_front", "tagIds": []}],
    )
    assert corrected.status_code == 200, corrected.text
    corrected_data = corrected.json()["data"]
    assert corrected_data["applied"] == 1
    assert corrected_data["task"]["succeededCount"] == 1
    assert corrected_data["task"]["skippedCount"] == 0
    assert _asset_row(reference_id) == {
        "category_id": "cat_front",
        "classification_version": 1,
    }


# --------------------------------------------------------------------------- #
# 已处理 / 失败 / 未完成：不改写历史，逐条给原因
# --------------------------------------------------------------------------- #
def test_already_applied_suggestion_is_skipped_without_rewrite(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    headers, owner_id = _admin(client)
    _install_provider(monkeypatch)
    _save_settings(client, headers)
    reference_id = _video_reference(client, headers, owner_id)

    task_id = _create_task(client, headers, [reference_id])
    _complete_task(task_id, {reference_id: ("cat_front", [])})
    suggestion_id = _suggestion_id(task_id, reference_id)
    item = {"suggestionId": suggestion_id, "categoryId": "cat_front", "tagIds": []}

    first = _apply(client, headers, task_id, [item])
    assert first.status_code == 200, first.text
    first_at = first.json()["data"]["task"]["suggestions"][0]["appliedAt"]
    assert first_at

    second = _apply(client, headers, task_id, [item])
    assert second.status_code == 200, second.text
    data = second.json()["data"]
    assert data["applied"] == 0
    assert data["skipped"] == 1
    assert "已经应用过" in data["results"][0]["reason"]
    # 素材与建议都是第一次应用后的样子，版本不会再前进。
    assert _asset_row(reference_id) == {
        "category_id": "cat_front",
        "classification_version": 1,
    }
    suggestion = _suggestion_row(task_id, reference_id)
    assert suggestion["status"] == "applied"
    assert (
        data["task"]["suggestions"][0]["appliedAt"] == first_at
    )  # 未被第二次覆盖
    assert data["task"]["succeededCount"] == 1


def test_failed_and_pending_suggestions_are_skipped(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    headers, owner_id = _admin(client)
    _install_provider(monkeypatch)
    _save_settings(client, headers)
    failed_ref = _video_reference(client, headers, owner_id)
    pending_ref = _video_reference(client, headers, owner_id)

    task_id = _create_task(client, headers, [failed_ref, pending_ref])
    _complete_task(
        task_id,
        {failed_ref: ("cat_front", []), pending_ref: ("cat_front", [])},
    )
    _force_status(task_id, failed_ref, "failed")
    _force_status(task_id, pending_ref, "pending")

    response = _apply(
        client,
        headers,
        task_id,
        [
            {
                "suggestionId": _suggestion_id(task_id, failed_ref),
                "categoryId": "cat_front",
                "tagIds": [],
            },
            {
                "suggestionId": _suggestion_id(task_id, pending_ref),
                "categoryId": "cat_front",
                "tagIds": [],
            },
        ],
    )

    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["applied"] == 0
    assert data["skipped"] == 2
    reasons = [item["reason"] for item in data["results"]]
    assert any("分类失败" in reason for reason in reasons)
    assert any("还没有分类结果" in reason for reason in reasons)
    # 失败与待处理都保持原状态，不被应用改写成「已跳过」；任务汇总里也没有跳过。
    assert _suggestion_row(task_id, failed_ref)["status"] == "failed"
    assert _suggestion_row(task_id, pending_ref)["status"] == "pending"
    assert _asset_row(failed_ref)["category_id"] is None
    assert _asset_row(pending_ref)["category_id"] is None
    assert data["task"]["skippedCount"] == 0


def _force_status(task_id: str, reference_id: str, status: str) -> None:
    async def run() -> None:
        async with get_session_factory()() as session:
            row = await session.scalar(
                select(MixcutClassificationSuggestion).where(
                    MixcutClassificationSuggestion.task_id == task_id,
                    MixcutClassificationSuggestion.asset_id == reference_id,
                )
            )
            assert row is not None
            row.status = status
            await session.commit()

    asyncio.run(run())


# --------------------------------------------------------------------------- #
# 请求校验 / 权限 / 不存在
# --------------------------------------------------------------------------- #
def test_apply_is_rejected_while_task_is_still_active(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    captured_audit: list[audit.AuditEntry],
) -> None:
    """排队/运行中的任务整批 422，一条都不写：此时工作线程还在落结论。"""
    headers, owner_id = _admin(client)
    _install_provider(monkeypatch)
    _save_settings(client, headers)
    reference_id = _video_reference(client, headers, owner_id)

    task_id = _create_task(client, headers, [reference_id])
    suggestion_id = _suggestion_id(task_id, reference_id)
    assert _suggestion_row(task_id, reference_id)["status"] == "pending"

    response = _apply(
        client,
        headers,
        task_id,
        [{"suggestionId": suggestion_id, "categoryId": "cat_front", "tagIds": []}],
    )
    assert response.status_code == 422, response.text
    assert "分类结束后" in response.json()["message"]
    # 没有写入：素材仍未分类，建议还是待处理，也没有应用审计。
    assert _asset_row(reference_id) == {
        "category_id": None,
        "classification_version": 0,
    }
    assert _suggestion_row(task_id, reference_id)["status"] == "pending"
    assert [
        entry
        for entry in captured_audit
        if entry.action
        in {"mixcut.classification.suggestion.apply", "mixcut.classification.task.apply"}
    ] == []

    # 任务落定之后同一条请求就能应用：拦的是任务状态，不是建议本身。
    _complete_task(task_id, {reference_id: ("cat_front", [])})
    applied = _apply(
        client,
        headers,
        task_id,
        [{"suggestionId": suggestion_id, "categoryId": "cat_front", "tagIds": []}],
    )
    assert applied.status_code == 200, applied.text
    assert applied.json()["data"]["applied"] == 1
    assert _asset_row(reference_id)["category_id"] == "cat_front"


def test_foreign_or_unknown_suggestion_is_rejected(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    headers, owner_id = _admin(client)
    _install_provider(monkeypatch)
    _save_settings(client, headers)
    first = _video_reference(client, headers, owner_id)
    second = _video_reference(client, headers, owner_id)

    task_a = _create_task(client, headers, [first])
    task_b = _create_task(client, headers, [second])
    _complete_task(task_a, {first: ("cat_front", [])})
    _complete_task(task_b, {second: ("cat_front", [])})
    foreign_id = _suggestion_id(task_b, second)

    foreign = _apply(
        client,
        headers,
        task_a,
        [{"suggestionId": foreign_id, "categoryId": "cat_front"}],
    )
    assert foreign.status_code == 422, foreign.text
    assert "不属于该分类任务" in foreign.json()["message"]

    unknown = _apply(
        client,
        headers,
        task_a,
        [{"suggestionId": "no-such-suggestion", "categoryId": "cat_front"}],
    )
    assert unknown.status_code == 422, unknown.text
    assert "不存在" in unknown.json()["message"]

    missing_task = _apply(
        client,
        headers,
        "no-such-task",
        [{"suggestionId": _suggestion_id(task_a, first), "categoryId": "cat_front"}],
    )
    assert missing_task.status_code == 404, missing_task.text


def test_apply_request_shape_is_validated(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    headers, owner_id = _admin(client)
    _install_provider(monkeypatch)
    _save_settings(client, headers)
    reference_id = _video_reference(client, headers, owner_id)
    task_id = _create_task(client, headers, [reference_id])
    _complete_task(task_id, {reference_id: ("cat_front", [])})
    suggestion_id = _suggestion_id(task_id, reference_id)

    empty = _apply(client, headers, task_id, [])
    assert empty.status_code == 422, empty.text
    assert "至少选择一条" in empty.json()["message"]

    duplicated = _apply(
        client,
        headers,
        task_id,
        [
            {"suggestionId": suggestion_id, "categoryId": "cat_front"},
            {"suggestionId": suggestion_id, "categoryId": "cat_front"},
        ],
    )
    assert duplicated.status_code == 422, duplicated.text
    assert "重复" in duplicated.json()["message"]

    too_many = _apply(
        client,
        headers,
        task_id,
        [{"suggestionId": f"ref-{index}", "categoryId": "cat_front"} for index in range(11)],
    )
    assert too_many.status_code == 422, too_many.text
    assert "最多应用 10 条" in too_many.json()["message"]


def test_apply_requires_classify_permission(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    headers, owner_id = _admin(client)
    _install_provider(monkeypatch)
    _save_settings(client, headers)
    reference_id = _video_reference(client, headers, owner_id)
    task_id = _create_task(client, headers, [reference_id])
    _complete_task(task_id, {reference_id: ("cat_front", [])})
    suggestion_id = _suggestion_id(task_id, reference_id)

    _, reader = make_user(client, headers, ["mixcut:asset:read"])
    denied = _apply(
        client,
        reader,
        task_id,
        [{"suggestionId": suggestion_id, "categoryId": "cat_front"}],
    )
    assert denied.status_code == 403, denied.text
    assert "mixcut:asset:classify" in denied.json()["message"]
    # 没有发出写入：素材仍未分类。
    assert _asset_row(reference_id)["category_id"] is None

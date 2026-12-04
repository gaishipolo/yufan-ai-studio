"""AI 分类任务历史与详情追溯：分页倒序、可见范围、谁/何时/用了什么。

这里同样**不调用模型**：任务与建议直接推到指定状态（模拟 worker 已经跑完），
断言的是 HTTP 外部行为——历史列表回答「哪几条任务、谁发起、几成几败」，
详情回答「每条素材建议了什么、实际写了什么、谁在何时写的、为什么跳过」。

历史列表只回汇总、不回逐条建议：一页 20 条 × 最多 10 条建议全带上就是 200 行，
而这一屏只用来挑一条任务重新打开。
"""

from __future__ import annotations

import asyncio
import json
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient
from library_support import insert_asset, make_user, put_blob
from sqlalchemy import delete, select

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
VIDEO_BYTES = b"\x00\x00\x00\x18ftypmp42fake-video-payload-for-history"

#: 本文件造的行：用例结束后清掉，别把未分类计数、词表和历史列表留给别的文件
#: （`test_mixcut_assets.py` 有绝对计数断言，历史列表按「全部任务」返回）。
_CREATED_REFERENCES: list[str] = []
_CREATED_TASK_IDS: list[str] = []
_CREATED_TAG_IDS: list[str] = []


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


def _display_name(client: TestClient, headers: dict[str, str]) -> str:
    response = client.get(f"{API}/identity/me", headers=headers)
    assert response.status_code == 200, response.text
    return str(response.json()["data"]["displayName"])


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
    from db.app_meta import AppMeta

    async with get_session_factory()() as session:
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
    task_ids = list(_CREATED_TASK_IDS)
    tag_ids = list(_CREATED_TAG_IDS)
    _CREATED_REFERENCES[:] = []
    _CREATED_TASK_IDS[:] = []
    _CREATED_TAG_IDS[:] = []
    if not (references or task_ids or tag_ids):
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
            if task_ids:
                await session.execute(
                    delete(MixcutClassificationSuggestion).where(
                        MixcutClassificationSuggestion.task_id.in_(task_ids)
                    )
                )
                await session.execute(
                    delete(MixcutClassificationTask).where(
                        MixcutClassificationTask.id.in_(task_ids)
                    )
                )
            if tag_ids:
                await session.execute(delete(MixcutTag).where(MixcutTag.id.in_(tag_ids)))
            await session.commit()

    asyncio.run(run())


def _save_settings(client: TestClient, headers: dict[str, str]) -> None:
    response = client.put(
        f"{API}/mixcut/classification/settings",
        json={
            "model": VIDEO_MODEL,
            "systemPrompt": "生产分类提示词-不得出现在接口出参里",
            "temperature": 0.4,
            "maxTokens": 512,
            "timeoutSec": 60,
            "budgetSec": 90,
        },
        headers=headers,
    )
    assert response.status_code == 200, response.text


def _video_reference(client: TestClient, headers: dict[str, str], owner_id: str) -> str:
    """造一条未分类视频引用，返回引用 id。"""
    key = put_blob(f"mixcut-classify-history/{owner_id}/{uuid.uuid4().hex}.mp4", VIDEO_BYTES)
    library_asset_id = insert_asset(
        owner_id=owner_id,
        state="active",
        kind="video",
        mime_type="video/mp4",
        storage_key=key,
        duration=12.0,
        size_bytes=len(VIDEO_BYTES),
        name="历史用例素材.mp4",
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


def _create_task(client: TestClient, headers: dict[str, str], asset_ids: list[str]) -> str:
    response = client.post(
        f"{API}/mixcut/classification/tasks",
        json={"assetIds": asset_ids},
        headers=headers,
    )
    assert response.status_code == 201, response.text
    task_id = str(response.json()["data"]["id"])
    _CREATED_TASK_IDS.append(task_id)
    return task_id


def _settle_task(
    task_id: str,
    *,
    status: str,
    suggestion_status: str,
    succeeded: int = 0,
    failed: int = 0,
    error: str = "",
    timed: bool = True,
) -> None:
    """模拟 worker 收口：任务状态、起止时间、汇总与逐条建议一次性写定。"""

    async def run() -> None:
        async with get_session_factory()() as session:
            task = await session.get(MixcutClassificationTask, task_id)
            assert task is not None
            task.status = status
            task.succeeded_count = succeeded
            task.failed_count = failed
            task.error = error if status == "failed" else ""
            if timed:
                task.started_at = datetime(2026, 12, 4, 10, 0, tzinfo=UTC)
            if timed and status != "queued" and status != "running":
                task.finished_at = datetime(2026, 12, 4, 10, 1, tzinfo=UTC)
            rows = (
                await session.scalars(
                    select(MixcutClassificationSuggestion).where(
                        MixcutClassificationSuggestion.task_id == task_id
                    )
                )
            ).all()
            for row in rows:
                row.status = suggestion_status
                row.error = error
            await session.commit()

    asyncio.run(run())


def _set_suggestion_usage(
    task_id: str,
    *,
    status: str,
    category_id: str | None = None,
    tag_ids: list[str] | None = None,
    tokens: tuple[int, int] = (100, 50),
    elapsed_ms: int = 1234,
) -> None:
    """把逐条建议写成一条有结论、有用量、有模型正文的结果（模拟 worker 落库）。"""

    async def run() -> None:
        async with get_session_factory()() as session:
            rows = (
                await session.scalars(
                    select(MixcutClassificationSuggestion).where(
                        MixcutClassificationSuggestion.task_id == task_id
                    )
                )
            ).all()
            assert rows
            for row in rows:
                row.status = status
                row.category_id = category_id
                row.tag_ids = list(tag_ids or [])
                row.confidence = 0.87
                row.reason = "模型理由正文"
                row.raw_response = "模型原始回复正文"
                row.prompt_tokens, row.completion_tokens = tokens
                row.total_tokens = tokens[0] + tokens[1]
                row.elapsed_ms = elapsed_ms
                row.error = ""
            await session.commit()

    asyncio.run(run())


def _create_tag(client: TestClient, headers: dict[str, str], category_id: str) -> str:
    response = client.post(
        f"{API}/mixcut/tags",
        json={"name": f"历史标签-{uuid.uuid4().hex[:8]}", "categoryId": category_id},
        headers=headers,
    )
    assert response.status_code == 201, response.text
    tag_id = str(response.json()["data"]["id"])
    _CREATED_TAG_IDS.append(tag_id)
    return tag_id


def _suggestion_id(task_id: str) -> str:
    async def run() -> str:
        async with get_session_factory()() as session:
            return str(
                await session.scalar(
                    select(MixcutClassificationSuggestion.id)
                    .where(MixcutClassificationSuggestion.task_id == task_id)
                    .limit(1)
                )
            )

    return asyncio.run(run())


def _history(client: TestClient, headers: dict[str, str], **params: Any):
    return client.get(
        f"{API}/mixcut/classification/tasks", params=params, headers=headers
    )


# --------------------------------------------------------------------------- #
# 历史列表：倒序、汇总、只回汇总
# --------------------------------------------------------------------------- #
def test_history_lists_newest_first_with_summaries(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    admin, owner_id = _admin(client)
    _install_provider(monkeypatch)
    _save_settings(client, admin)
    admin_name = _display_name(client, admin)
    references = [_video_reference(client, admin, owner_id) for _ in range(3)]

    completed = _create_task(client, admin, [references[0]])
    cancelled = _create_task(client, admin, [references[1]])
    queued = _create_task(client, admin, [references[2]])
    _settle_task(
        completed, status="completed", suggestion_status="succeeded", succeeded=1
    )
    _settle_task(
        cancelled,
        status="cancelled",
        suggestion_status="skipped",
        error="任务已取消，这条素材没有开始处理",
    )

    response = _history(client, admin, pageSize=20)

    assert response.status_code == 200, response.text
    page = response.json()["data"]
    assert page["total"] >= 3
    items = page["items"]
    # 发起时间倒序：本用例刚建的三条排在最前；同一微秒用 id 兜底，顺序稳定。
    assert [item["id"] for item in items[:3]] == [queued, cancelled, completed]
    stamps = [item["createdAt"] for item in items[:3]]
    assert stamps == sorted(stamps, reverse=True)

    newest = items[0]
    assert newest["status"] == "queued"
    assert newest["createdBy"] == owner_id
    # 发起人显示名按当前昵称现取（不是发起时的快照，也不是一串 u_xxx）。
    assert newest["createdByName"] == admin_name
    assert newest["model"] == VIDEO_MODEL
    assert newest["promptVersion"] == "2026-12-04.1"
    assert newest["totalCount"] == 1
    assert newest["succeededCount"] == 0
    assert newest["failedCount"] == 0
    assert newest["skippedCount"] == 0
    assert newest["error"] == ""
    assert newest["startedAt"] is None
    assert newest["finishedAt"] is None
    # 历史列表只回汇总：逐条建议点进详情再看。
    assert "suggestions" not in newest
    assert "settings" not in newest

    mid = items[1]
    assert mid["status"] == "cancelled"
    assert mid["skippedCount"] == 1
    assert mid["startedAt"] is not None
    assert mid["finishedAt"] is not None

    old = items[2]
    assert old["status"] == "completed"
    assert old["succeededCount"] == 1
    assert old["finishedAt"] is not None


def test_history_paginates_without_overlap(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    admin, owner_id = _admin(client)
    _install_provider(monkeypatch)
    _save_settings(client, admin)
    references = [_video_reference(client, admin, owner_id) for _ in range(3)]
    oldest = _create_task(client, admin, [references[0]])
    middle = _create_task(client, admin, [references[1]])
    newest = _create_task(client, admin, [references[2]])

    first = _history(client, admin, page=1, pageSize=2).json()["data"]
    second = _history(client, admin, page=2, pageSize=2).json()["data"]

    assert first["page"] == 1
    assert first["pageSize"] == 2
    assert [item["id"] for item in first["items"][:2]] == [newest, middle]
    # 上一页最后一条不重复出现在下一页开头。
    assert second["items"][0]["id"] == oldest
    assert second["total"] == first["total"]
    ids = [item["id"] for item in first["items"] + second["items"]]
    assert len(ids) == len(set(ids))


# --------------------------------------------------------------------------- #
# 权限：classify 才能看历史；范围是全部任务，不按发起人过滤
# --------------------------------------------------------------------------- #
def test_history_requires_classify_and_shows_tasks_from_others(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    admin, owner_id = _admin(client)
    _install_provider(monkeypatch)
    _save_settings(client, admin)
    reference = _video_reference(client, admin, owner_id)
    task_id = _create_task(client, admin, [reference])

    # 只有素材读权限：历史入口属于发起/审核工作流，直接 403 并点名缺哪个权限。
    _, reader = make_user(client, admin, ["mixcut:asset:read"])
    denied = _history(client, reader)
    assert denied.status_code == 403, denied.text
    assert "mixcut:asset:classify" in denied.json()["message"]

    # 另一个有 classify 的人（不是发起人）能看到这条任务：范围是全部任务。
    _, classifier = make_user(client, admin, ["mixcut:asset:classify"])
    allowed = _history(client, classifier, pageSize=100)
    assert allowed.status_code == 200, allowed.text
    ids = [item["id"] for item in allowed.json()["data"]["items"]]
    assert task_id in ids
    assert allowed.json()["data"]["total"] >= 1


# --------------------------------------------------------------------------- #
# 详情：谁、何时、什么模型/提示词版本、建议了什么、实际写了什么、用量
# --------------------------------------------------------------------------- #
def test_detail_traces_who_when_and_what_was_applied(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    admin, owner_id = _admin(client)
    _install_provider(monkeypatch)
    _save_settings(client, admin)
    reference = _video_reference(client, admin, owner_id)
    task_id = _create_task(client, admin, [reference])

    # 用默认词表（测试库已种 cat_front..cat_back）：自造类别会破坏别的文件对
    # 「默认类别只有这三条」的绝对断言。
    category_id = "cat_front"
    tag_id = _create_tag(client, admin, category_id)
    _settle_task(task_id, status="completed", suggestion_status="succeeded", succeeded=1)
    _set_suggestion_usage(
        task_id,
        status="succeeded",
        category_id=category_id,
        tag_ids=[tag_id],
        tokens=(321, 45),
        elapsed_ms=2345,
    )

    editor, editor_headers = make_user(client, admin, ["mixcut:asset:classify"])
    applied = client.post(
        f"{API}/mixcut/classification/tasks/{task_id}/apply",
        json={
            "items": [
                {
                    "suggestionId": _suggestion_id(task_id),
                    "categoryId": category_id,
                    "tagIds": [tag_id],
                }
            ]
        },
        headers=editor_headers,
    )
    assert applied.status_code == 200, applied.text

    # 默认不返回模型原始回复（可能几 KB/条）；带 includeRaw 才回。
    detail = client.get(f"{API}/mixcut/classification/tasks/{task_id}", headers=admin)
    assert detail.status_code == 200, detail.text
    task = detail.json()["data"]
    assert task["createdBy"] == owner_id
    assert task["createdByName"] == _display_name(client, admin)
    assert task["model"] == VIDEO_MODEL
    assert task["promptVersion"] == "2026-12-04.1"
    assert task["status"] == "completed"
    assert task["startedAt"] is not None
    assert task["finishedAt"] is not None
    assert task["succeededCount"] == 1
    # 冻结的设置快照只回参数，不把 system prompt 全文发给前端。
    assert "systemPrompt" not in task["settings"]
    assert "生产分类提示词" not in json.dumps(task, ensure_ascii=False)

    suggestion = task["suggestions"][0]
    assert suggestion["assetId"] == reference
    # 建议（模型判断）与实际写入（人工确认）分列保存，事后能对照。
    assert suggestion["categoryId"] == category_id
    assert suggestion["tagIds"] == [tag_id]
    assert suggestion["confidence"] == 0.87
    assert suggestion["reason"] == "模型理由正文"
    assert suggestion["status"] == "applied"
    assert suggestion["appliedCategoryId"] == category_id
    assert suggestion["appliedTagIds"] == [tag_id]
    assert suggestion["appliedBy"] == editor["id"]
    assert suggestion["appliedByName"] == editor["displayName"]
    assert suggestion["appliedAt"] is not None
    # 用量与耗时：对账回答「这次花了多少、慢了多久」。
    assert suggestion["promptTokens"] == 321
    assert suggestion["completionTokens"] == 45
    assert suggestion["totalTokens"] == 366
    assert suggestion["elapsedMs"] == 2345
    assert suggestion["rawResponse"] == ""

    with_raw = client.get(
        f"{API}/mixcut/classification/tasks/{task_id}",
        params={"includeRaw": "true"},
        headers=admin,
    )
    assert with_raw.status_code == 200, with_raw.text
    assert with_raw.json()["data"]["suggestions"][0]["rawResponse"] == "模型原始回复正文"


def test_detail_explains_skipped_suggestions(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    admin, owner_id = _admin(client)
    _install_provider(monkeypatch)
    _save_settings(client, admin)
    reference = _video_reference(client, admin, owner_id)
    task_id = _create_task(client, admin, [reference])

    # 取消后未开始的建议：状态 skipped + 原因写进 error，详情能回答「为什么没做」。
    cancelled = client.post(
        f"{API}/mixcut/classification/tasks/{task_id}/cancel", headers=admin
    )
    assert cancelled.status_code == 200, cancelled.text

    detail = client.get(f"{API}/mixcut/classification/tasks/{task_id}", headers=admin)
    assert detail.status_code == 200, detail.text
    task = detail.json()["data"]
    assert task["status"] == "cancelled"
    assert task["skippedCount"] == 1
    suggestion = task["suggestions"][0]
    assert suggestion["status"] == "skipped"
    assert "取消" in suggestion["error"]
    assert suggestion["appliedBy"] == ""
    assert suggestion["appliedAt"] is None

    history = _history(client, admin, pageSize=100).json()["data"]
    row = next(item for item in history["items"] if item["id"] == task_id)
    assert row["status"] == "cancelled"
    assert row["skippedCount"] == 1
"""分类任务超时巡检：卡在 `running` 的任务与建议必须能被收口。

启动恢复只在进程启动时跑一次。队列驱动重启丢 job、job 被队列超时取消但收尾没
写完，这两种「进程还活着但任务不再前进」的形状只有周期巡检能处理。用例只断言
外部可观察的结果：

1. 超时的建议判失败——素材因此**可以被重新分类**（部分唯一索引不再占着它）；
2. 超时的任务收口成 `failed`——审核可以进入、失败条目可以手动重试；
3. 正常在途（阈值之内）的一条都不许动：判死一条正在等模型的记录，等于把那次
   已计费的调用白花掉。
"""

from __future__ import annotations

import asyncio
import json
import uuid
from collections.abc import Iterator
from datetime import timedelta
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient
from library_support import insert_asset, put_blob
from sqlalchemy import delete, select

from core import audit
from db.base import utcnow
from db.session import get_session_factory
from modules.mixcut import classification_config, classification_worker
from modules.mixcut.classification_settings import CLASSIFICATION_SETTINGS_KEY
from modules.mixcut.models import (
    MixcutAsset,
    MixcutAssetTag,
    MixcutClassificationSuggestion,
    MixcutClassificationTask,
)

API = "/api/v1"
PROVIDER = "clssweep"
VIDEO_MODEL = f"{PROVIDER}/vlm"
VIDEO_BYTES = b"\x00\x00\x00\x18ftypmp42fake-video-payload-for-sweep"

#: 本文件造的剪辑素材引用与任务：用例结束删掉，别把未分类计数留给别的文件。
_CREATED_REFERENCES: list[str] = []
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
    from db.app_meta import AppMeta

    async with get_session_factory()() as session:
        await session.execute(delete(AppMeta).where(AppMeta.key == CLASSIFICATION_SETTINGS_KEY))
        await session.commit()


@pytest.fixture(autouse=True)
def _isolated_settings() -> Iterator[None]:
    asyncio.run(_clear_settings())
    yield
    asyncio.run(_clear_settings())


@pytest.fixture(autouse=True)
def _cleanup_rows() -> Iterator[None]:
    yield
    references, task_ids = list(_CREATED_REFERENCES), list(_CREATED_TASK_IDS)
    _CREATED_REFERENCES[:] = []
    _CREATED_TASK_IDS[:] = []
    if not (references or task_ids):
        return

    async def run() -> None:
        async with get_session_factory()() as session:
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
            if references:
                await session.execute(
                    delete(MixcutAssetTag).where(MixcutAssetTag.mixcut_asset_id.in_(references))
                )
                await session.execute(delete(MixcutAsset).where(MixcutAsset.id.in_(references)))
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
    """预算 90 秒：单条超时 150 秒、两条的整批超时 240 秒。"""
    response = client.put(
        f"{API}/mixcut/classification/settings",
        json={
            "model": VIDEO_MODEL,
            "systemPrompt": "巡检测试提示词",
            "temperature": 0.4,
            "maxTokens": 512,
            "timeoutSec": 60,
            "budgetSec": 90,
        },
        headers=headers,
    )
    assert response.status_code == 200, response.text


def _video_reference(client: TestClient, headers: dict[str, str], owner_id: str) -> str:
    key = put_blob(f"mixcut-classify-sweep/{uuid.uuid4().hex}.mp4", VIDEO_BYTES)
    library_asset_id = insert_asset(
        owner_id=owner_id,
        state="active",
        kind="video",
        mime_type="video/mp4",
        storage_key=key,
        duration=12.0,
        size_bytes=len(VIDEO_BYTES),
        name=f"巡检素材-{uuid.uuid4().hex[:6]}.mp4",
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


def _create(client: TestClient, headers: dict[str, str], asset_ids: list[str]) -> str:
    response = client.post(
        f"{API}/mixcut/classification/tasks",
        json={"assetIds": asset_ids},
        headers=headers,
    )
    assert response.status_code == 201, response.text
    task_id = str(response.json()["data"]["id"])
    _CREATED_TASK_IDS.append(task_id)
    return task_id


def _task(client: TestClient, headers: dict[str, str], task_id: str) -> dict[str, Any]:
    response = client.get(f"{API}/mixcut/classification/tasks/{task_id}", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()["data"]


def _set_task(task_id: str, *, status: str | None = None, age_sec: int = 0) -> None:
    """改任务状态，并把 `updated_at` 拨旧（`age_sec=0` 表示保持现在）。"""

    async def run() -> None:
        async with get_session_factory()() as session:
            row = await session.get(MixcutClassificationTask, task_id)
            assert row is not None
            if status is not None:
                row.status = status
            if age_sec:
                row.updated_at = utcnow() - timedelta(seconds=age_sec)
            await session.commit()

    asyncio.run(run())


def _set_suggestion(task_id: str, position: int, status: str, *, age_sec: int = 0) -> str:
    """把任务里第 `position` 条建议改成指定状态；`age_sec` 把 `updated_at` 拨旧。"""
    suggestion_id = ""

    async def run() -> None:
        nonlocal suggestion_id
        async with get_session_factory()() as session:
            row = await session.scalar(
                select(MixcutClassificationSuggestion)
                .where(
                    MixcutClassificationSuggestion.task_id == task_id,
                    MixcutClassificationSuggestion.position == position,
                )
                .limit(1)
            )
            assert row is not None
            row.status = status
            row.error = ""
            if age_sec:
                row.updated_at = utcnow() - timedelta(seconds=age_sec)
            await session.commit()
            suggestion_id = row.id

    asyncio.run(run())
    return suggestion_id


def _sweep() -> None:
    asyncio.run(classification_worker.sweep_stale_classifications())


def _finishes(entries: list[audit.AuditEntry]) -> list[audit.AuditEntry]:
    return [entry for entry in entries if entry.action == "mixcut.classification.suggestion.finish"]


# --------------------------------------------------------------------------- #
# 装配：巡检必须是「已注册的周期任务」，且在 ModuleSpec 里声明过
# --------------------------------------------------------------------------- #
def test_sweep_is_a_declared_periodic_job() -> None:
    """只写装饰器不声明，`app modules` 看不到它；装配守卫会在启动期报缺口。"""
    from api.discovery import discover_modules
    from core.scheduler import periodic_jobs

    assert "mixcut.classify.sweep" in {job.name for job in periodic_jobs()}
    mixcut = next(spec for spec in discover_modules() if spec.name == "mixcut")
    assert "mixcut.classify.sweep" in mixcut.periodic


# --------------------------------------------------------------------------- #
# 建议级：释放素材，但不碰阈值内的在途条目
# --------------------------------------------------------------------------- #
def test_sweep_fails_a_stale_running_suggestion_and_releases_the_asset(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    captured_audit: list[audit.AuditEntry],
) -> None:
    """`running` 会占住素材的唯一索引：不收口，这条素材永远无法再分类。"""
    headers, owner_id = _admin(client)
    _install_provider(monkeypatch)
    _save_settings(client, headers)
    first = _video_reference(client, headers, owner_id)
    second = _video_reference(client, headers, owner_id)
    task_id = _create(client, headers, [first, second])
    _set_task(task_id, status="running")
    # 单条超时是 90 + 60 = 150 秒：1000 秒前的算超时，10 秒前的还在正常在途。
    stale_id = _set_suggestion(task_id, 0, "running", age_sec=1000)
    fresh_id = _set_suggestion(task_id, 1, "running", age_sec=10)

    _sweep()

    suggestions = {row["id"]: row for row in _task(client, headers, task_id)["suggestions"]}
    assert suggestions[stale_id]["status"] == "failed"
    assert "超时" in suggestions[stale_id]["error"]
    assert "手动重试" in suggestions[stale_id]["error"]
    # 阈值之内的一条原样保留：它可能正在等模型，判死会白花那次调用。
    assert suggestions[fresh_id]["status"] == "running"
    assert suggestions[fresh_id]["error"] == ""

    # 素材不再被占用：同一条素材可以重新发起分类。
    again = client.post(
        f"{API}/mixcut/classification/tasks",
        json={"assetIds": [first]},
        headers=headers,
    )
    assert again.status_code == 201, again.text
    _CREATED_TASK_IDS.append(str(again.json()["data"]["id"]))

    finishes = [entry for entry in _finishes(captured_audit) if entry.detail["asset_id"] == first]
    assert len(finishes) == 1
    assert finishes[0].detail["status"] == "failed"
    assert "超时" in finishes[0].detail["error"]


def test_sweep_leaves_fresh_in_flight_work_alone(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    captured_audit: list[audit.AuditEntry],
) -> None:
    """整批与单条都在阈值内：一轮巡检必须是空操作（一条审计都不该有）。"""
    headers, owner_id = _admin(client)
    _install_provider(monkeypatch)
    _save_settings(client, headers)
    reference_id = _video_reference(client, headers, owner_id)
    task_id = _create(client, headers, [reference_id])
    _set_task(task_id, status="running", age_sec=10)
    suggestion_id = _set_suggestion(task_id, 0, "running", age_sec=10)

    _sweep()

    task = _task(client, headers, task_id)
    assert task["status"] == "running"
    assert task["suggestions"][0]["status"] == "running"
    assert task["suggestions"][0]["id"] == suggestion_id
    # 空操作：没有巡检留下的收尾记录（创建任务本身的那条审计不算）。
    assert not [
        entry
        for entry in captured_audit
        if entry.action.startswith("mixcut.classification.")
        and entry.action
        in {
            "mixcut.classification.task.sweep",
            "mixcut.classification.task.complete",
            "mixcut.classification.suggestion.finish",
        }
    ]


def test_sweep_leaves_a_queued_task_that_is_still_waiting_its_turn(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """排队中的 job 可能排在一条长渲染后面：给足宽限，不能当成「队列丢了」。"""
    headers, owner_id = _admin(client)
    _install_provider(monkeypatch)
    _save_settings(client, headers)
    reference_id = _video_reference(client, headers, owner_id)
    task_id = _create(client, headers, [reference_id])
    # 500 秒 < 900 秒排队宽限（整批 job 超时只有 240 秒）。
    _set_task(task_id, status="queued", age_sec=500)

    _sweep()

    task = _task(client, headers, task_id)
    assert task["status"] == "queued"
    assert [row["status"] for row in task["suggestions"]] == ["pending"]


def test_sweep_fails_a_stale_queued_task_whose_job_is_gone(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """队列驱动重启会丢 job：`queued` 任务永远没人取，素材被 `pending` 一直占着。"""
    headers, owner_id = _admin(client)
    _install_provider(monkeypatch)
    _save_settings(client, headers)
    reference_id = _video_reference(client, headers, owner_id)
    task_id = _create(client, headers, [reference_id])
    _set_task(task_id, status="queued", age_sec=1000)

    _sweep()

    task = _task(client, headers, task_id)
    assert task["status"] == "failed"
    assert [row["status"] for row in task["suggestions"]] == ["failed"]

    # 素材立刻可以重新发起（`pending` 不再占着唯一索引）。
    again = client.post(
        f"{API}/mixcut/classification/tasks",
        json={"assetIds": [reference_id]},
        headers=headers,
    )
    assert again.status_code == 201, again.text
    _CREATED_TASK_IDS.append(str(again.json()["data"]["id"]))


# --------------------------------------------------------------------------- #
# 任务级：收口成 failed，之后能应用、能重试
# --------------------------------------------------------------------------- #
def test_sweep_fails_a_stale_task_and_its_remaining_suggestions(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    captured_audit: list[audit.AuditEntry],
) -> None:
    """任务停在 `running` 就永远不是终态：审核进不去，失败条目也不能重试。"""
    headers, owner_id = _admin(client)
    _install_provider(monkeypatch)
    _save_settings(client, headers)
    first = _video_reference(client, headers, owner_id)
    second = _video_reference(client, headers, owner_id)
    task_id = _create(client, headers, [first, second])
    _set_task(task_id, status="running", age_sec=1000)
    # 一条已出结论、一条还没开始：前者保留，后者一并判失败。
    _set_suggestion(task_id, 0, "succeeded")
    _set_suggestion(task_id, 1, "pending")

    _sweep()

    task = _task(client, headers, task_id)
    assert task["status"] == "failed"
    assert "执行时限" in task["error"]
    assert "手动重试" in task["error"]
    assert task["finishedAt"] is not None
    assert [row["status"] for row in task["suggestions"]] == ["succeeded", "failed"]
    assert task["succeededCount"] == 1
    assert task["failedCount"] == 1
    # 已经出结论的那一条不被改写：它可能已经计费，结论仍然可应用。
    assert task["suggestions"][0]["error"] == ""

    # 终态之后：成功建议可以应用（未分类素材 + 版本一致），失败建议可以重试。
    suggestion_id = task["suggestions"][0]["id"]
    applied = client.post(
        f"{API}/mixcut/classification/tasks/{task_id}/apply",
        json={"items": [{"suggestionId": suggestion_id, "categoryId": "cat_front", "tagIds": []}]},
        headers=headers,
    )
    assert applied.status_code == 200, applied.text
    assert applied.json()["data"]["applied"] == 1

    retry = client.post(
        f"{API}/mixcut/classification/tasks/{task_id}/suggestions/"
        f"{task['suggestions'][1]['id']}/retry",
        headers=headers,
    )
    assert retry.status_code == 200, retry.text
    assert retry.json()["data"]["status"] == "running"

    actions = [entry.action for entry in captured_audit]
    assert "mixcut.classification.task.sweep" in actions
    assert "mixcut.classification.task.complete" in actions
    finished = [entry for entry in _finishes(captured_audit)]
    assert [entry.detail["status"] for entry in finished] == ["failed"]
    assert finished[0].detail["asset_id"] == second

# --------------------------------------------------------------------------- #
# T3 · 任务级阈值按「批数 × 单批超时」算
# --------------------------------------------------------------------------- #
def test_sweep_task_timeout_uses_batch_count_for_fifty_items(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """50 条任务阈值 = 5 × 960 = 4800 秒；旧的 90×50+60（4560）会提前判死。"""
    from modules.mixcut.classification_config import (
        CLASSIFY_BATCH_SIZE,
        classify_job_timeout_sec,
        classify_task_timeout_sec,
    )

    assert classify_task_timeout_sec(90, 50) == 5 * classify_job_timeout_sec(
        90, CLASSIFY_BATCH_SIZE
    )
    assert classify_task_timeout_sec(90, 50) == 4800

    headers, owner_id = _admin(client)
    _install_provider(monkeypatch)
    _save_settings(client, headers)
    reference_id = _video_reference(client, headers, owner_id)
    task_id = _create(client, headers, [reference_id])

    async def set_total_count() -> None:
        async with get_session_factory()() as session:
            row = await session.get(MixcutClassificationTask, task_id)
            assert row is not None
            row.total_count = 50
            await session.commit()

    asyncio.run(set_total_count())

    # 4700 秒 > 旧阈值 4560、< 新阈值 4800：巡检不能动它。
    _set_task(task_id, status="running", age_sec=4700)
    _sweep()
    task = _task(client, headers, task_id)
    assert task["status"] == "running"
    assert [row["status"] for row in task["suggestions"]] == ["pending"]

    # 4900 秒 > 新阈值：收口成 failed。
    _set_task(task_id, age_sec=4900)
    _sweep()
    task = _task(client, headers, task_id)
    assert task["status"] == "failed"
    assert [row["status"] for row in task["suggestions"]] == ["failed"]

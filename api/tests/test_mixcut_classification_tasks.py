"""AI 分类任务：发起校验、逐条建议占位、读取、取消、权限与审计。

这里**不调用模型**（这张工单不实现执行）：断言的是 HTTP 外部行为 + 落库的行，
以及"发起时就该拦住"的那些条件——它们比一次付费调用更早决定成败。

批量分类的校验顺序刻意固定：选中的那批素材（条数/重复/已分类/已占用）→ 模型
（配置里必须已存一个视频模型）→ 原片（可读/视频/50MB/30 秒）。所以下面的用例
大多只满足前一步就会拿到明确错误，不需要造 10 条真实视频。
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Iterator
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient
from library_support import insert_asset, make_user, put_blob
from sqlalchemy import delete, select

from core import audit
from db.app_meta import AppMeta
from db.session import get_session_factory
from modules.mixcut import classification_config
from modules.mixcut.classification_settings import CLASSIFICATION_SETTINGS_KEY
from modules.mixcut.models import (
    MixcutAsset,
    MixcutAssetTag,
    MixcutClassificationSuggestion,
    MixcutClassificationTask,
)

API = "/api/v1"
PROVIDER = "clstask"
VIDEO_MODEL = f"{PROVIDER}/vlm"
TEXT_MODEL = f"{PROVIDER}/text"
VIDEO_BYTES = b"\x00\x00\x00\x18ftypmp42fake-video-payload-for-classification"

#: 本文件创建的剪辑素材引用 id，用例结束后删掉。
#:
#: 为什么必须清：`test_mixcut_assets.py` 里有几条**绝对值**断言（「未归属产品的
#: cat_front 只有 2 条」、「全站未分类 = 1」），它们只在别的文件没留下未分类 /
#: 未归属引用时成立。这个文件几乎每条用例都造未分类引用，不清理就让那些断言
#: 取决于执行顺序（单跑这个文件再跑素材用例就红）。素材库原片不动：本文件关心
#: 的是剪辑引用，且原片行不会被素材用例计数。
_CREATED_REFERENCES: list[str] = []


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
            [
                {"id": VIDEO_MODEL, "upstream": "vlm", "capabilities": ["text", "video"]},
                {"id": TEXT_MODEL, "upstream": "text-small", "capabilities": ["text"]},
            ]
        ),
    }
    monkeypatch.setattr(
        classification_config,
        "get_resolver",
        lambda: SimpleNamespace(values=lambda: values),
    )


async def _clear_settings() -> None:
    async with get_session_factory()() as session:
        await session.execute(
            delete(AppMeta).where(AppMeta.key == CLASSIFICATION_SETTINGS_KEY)
        )
        await session.commit()


@pytest.fixture(autouse=True)
def _isolated_settings() -> Iterator[None]:
    """生产配置是全局键：每个用例前后清掉，别继承上一条用例留下的模型。"""
    asyncio.run(_clear_settings())
    yield
    asyncio.run(_clear_settings())


@pytest.fixture(autouse=True)
def _cleanup_references() -> Iterator[None]:
    """用例结束后删掉本文件造的素材引用，别把「未分类 / 未归属」计数留给别的文件。"""
    yield
    reference_ids, _CREATED_REFERENCES[:] = list(_CREATED_REFERENCES), []
    if not reference_ids:
        return

    async def run() -> None:
        async with get_session_factory()() as session:
            await session.execute(
                delete(MixcutAssetTag).where(
                    MixcutAssetTag.mixcut_asset_id.in_(reference_ids)
                )
            )
            await session.execute(
                delete(MixcutAsset).where(MixcutAsset.id.in_(reference_ids))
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


def _save_settings(client: TestClient, headers: dict[str, str], **overrides: Any) -> dict:
    body: dict[str, Any] = {
        "model": VIDEO_MODEL,
        "systemPrompt": "生产分类提示词",
        "temperature": 0.4,
        "maxTokens": 512,
        "timeoutSec": 60,
        "budgetSec": 90,
        "extraParams": {"top_p": 0.9},
    }
    body.update(overrides)
    response = client.put(
        f"{API}/mixcut/classification/settings", json=body, headers=headers
    )
    assert response.status_code == 200, response.text
    return response.json()["data"]


def _video_reference(
    client: TestClient,
    headers: dict[str, str],
    owner_id: str,
    *,
    duration: float = 12.0,
    size_bytes: int | None = None,
    kind: str = "video",
    mime_type: str = "video/mp4",
    category_id: str | None = None,
) -> str:
    """造一条剪辑素材引用，返回引用 id（默认未分类）。"""
    key = put_blob(f"mixcut-classify-task/{owner_id}/{kind}.mp4", VIDEO_BYTES, mime_type)
    library_asset_id = insert_asset(
        owner_id=owner_id,
        state="active",
        kind=kind,
        mime_type=mime_type,
        storage_key=key,
        duration=duration,
        size_bytes=len(VIDEO_BYTES) if size_bytes is None else size_bytes,
        name=f"待分类素材-{owner_id[-4:]}.mp4",
    )
    payload: dict[str, Any] = {"libraryAssetIds": [library_asset_id]}
    if category_id:
        payload["categoryId"] = category_id
    added = client.post(f"{API}/mixcut/assets", json=payload, headers=headers)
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


def _create(client: TestClient, headers: dict[str, str], asset_ids: list[str]):
    return client.post(
        f"{API}/mixcut/classification/tasks",
        json={"assetIds": asset_ids},
        headers=headers,
    )


def _asset_row(reference_id: str) -> dict[str, Any]:
    async def run() -> dict[str, Any]:
        async with get_session_factory()() as session:
            row = await session.get(MixcutAsset, reference_id)
            assert row is not None
            return {
                "category_id": row.category_id,
                "state_version": row.state_version,
            }

    return asyncio.run(run())


def _set_suggestion_raw(task_id: str, text: str) -> None:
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
                row.raw_response = text
            await session.commit()

    asyncio.run(run())


def _force_task_status(task_id: str, status: str) -> None:
    async def run() -> None:
        async with get_session_factory()() as session:
            row = await session.get(MixcutClassificationTask, task_id)
            assert row is not None
            row.status = status
            await session.commit()

    asyncio.run(run())


def _seed_pending_suggestion(reference_id: str, library_asset_id: str) -> None:
    """直接插一条「待处理」建议：模拟另一个任务已经占用这条素材。"""

    async def run() -> None:
        async with get_session_factory()() as session:
            task = MixcutClassificationTask(
                created_by="someone",
                status="queued",
                model=VIDEO_MODEL,
                prompt_version="test",
                settings={"model": VIDEO_MODEL},
                total_count=1,
            )
            session.add(task)
            await session.flush()
            session.add(
                MixcutClassificationSuggestion(
                    task_id=task.id,
                    asset_id=reference_id,
                    library_asset_id=library_asset_id,
                    status="pending",
                )
            )
            await session.commit()

    asyncio.run(run())


# --------------------------------------------------------------------------- #
# 发起成功：任务排队 + 逐条建议占位
# --------------------------------------------------------------------------- #
def test_create_task_queues_task_and_pending_suggestions(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    headers, owner_id = _admin(client)
    _install_provider(monkeypatch)
    _save_settings(client, headers)
    first = _video_reference(client, headers, owner_id)
    second = _video_reference(client, headers, owner_id)

    response = _create(client, headers, [first, second])

    assert response.status_code == 201, response.text
    data = response.json()["data"]
    assert data["status"] == "queued"
    assert data["createdBy"] == owner_id
    assert data["model"] == VIDEO_MODEL
    # 提示词版本是内置任务说明/JSON schema 的版本，不是可配的 system prompt。
    assert data["promptVersion"] == "2026-12-04.1"
    assert data["totalCount"] == 2
    assert data["succeededCount"] == 0
    assert data["failedCount"] == 0
    assert data["error"] == ""
    assert data["startedAt"] is None
    assert data["finishedAt"] is None
    # 设置快照是发起时冻结的：前端确认弹窗里的参数就是执行方将来用的参数。
    assert data["settings"] == {
        "model": VIDEO_MODEL,
        "temperature": 0.4,
        "maxTokens": 512,
        "timeoutSec": 60.0,
        "budgetSec": 90.0,
        "extraParams": {"top_p": 0.9},
    }
    assert "systemPrompt" not in data["settings"]

    suggestions = data["suggestions"]
    assert [item["assetId"] for item in suggestions] == [first, second]
    for item in suggestions:
        assert item["status"] == "pending"
        assert item["categoryId"] is None
        assert item["tagIds"] == []
        assert item["confidence"] is None
        assert item["reason"] == ""
        assert item["error"] == ""
        assert item["totalTokens"] == 0
        assert item["appliedCategoryId"] is None
        assert item["appliedTagIds"] == []
        # 发起时的素材版本：应用建议时用它判断素材是否已被人工改过。
        assert item["assetVersion"] == 0
        # 原始回复默认不返回（还没跑，这里至少为空串而不是 null）。
        assert item["rawResponse"] == ""

    # 读取同一个任务：状态、汇总与逐条建议都在。
    detail = client.get(
        f"{API}/mixcut/classification/tasks/{data['id']}", headers=headers
    )
    assert detail.status_code == 200, detail.text
    assert detail.json()["data"]["id"] == data["id"]
    assert len(detail.json()["data"]["suggestions"]) == 2


def test_create_task_is_audited_without_prompt_or_media(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, captured_audit: list[audit.AuditEntry]
) -> None:
    headers, owner_id = _admin(client)
    _install_provider(monkeypatch)
    _save_settings(client, headers)
    reference_id = _video_reference(client, headers, owner_id)

    created = _create(client, headers, [reference_id])
    assert created.status_code == 201, created.text
    task_id = created.json()["data"]["id"]

    entries = [
        entry
        for entry in captured_audit
        if entry.action == "mixcut.classification.task.create"
    ]
    assert len(entries) == 1
    entry = entries[0]
    assert entry.actor_id == owner_id
    assert entry.target_type == "mixcut_classification_task"
    assert entry.target_id == task_id
    # 只记「谁、什么模型、几版提示词、多少条」：提示词全文与视频都不进审计。
    assert entry.detail == {
        "model": VIDEO_MODEL,
        "prompt_version": "2026-12-04.1",
        "asset_count": 1,
    }
    assert "生产分类提示词" not in json.dumps(entry.detail, ensure_ascii=False)


# --------------------------------------------------------------------------- #
# 发起校验：选中的那批素材
# --------------------------------------------------------------------------- #
def test_batch_size_limit_is_enforced(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    headers, _ = _admin(client)
    _install_provider(monkeypatch)
    _save_settings(client, headers)

    too_many = [f"ref{i}" for i in range(11)]
    response = _create(client, headers, too_many)
    assert response.status_code == 422, response.text
    assert "最多分类 10 条" in response.json()["message"]

    empty = _create(client, headers, [])
    assert empty.status_code == 422, empty.text
    assert "至少选择一条" in empty.json()["message"]


def test_duplicate_assets_are_rejected(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    """静默去重会让确认弹窗的条数和真正执行的条数不一致。"""
    headers, owner_id = _admin(client)
    _install_provider(monkeypatch)
    _save_settings(client, headers)
    reference_id = _video_reference(client, headers, owner_id)

    response = _create(client, headers, [reference_id, reference_id])
    assert response.status_code == 422, response.text
    assert "重复" in response.json()["message"]


def test_missing_reference_is_rejected(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    headers, _ = _admin(client)
    _install_provider(monkeypatch)
    _save_settings(client, headers)

    response = _create(client, headers, ["no-such-reference"])
    assert response.status_code == 404, response.text
    assert response.json()["code"] == 40493


def test_classified_assets_are_rejected(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    headers, owner_id = _admin(client)
    _install_provider(monkeypatch)
    _save_settings(client, headers)
    reference_id = _video_reference(client, headers, owner_id, category_id="cat_front")

    response = _create(client, headers, [reference_id])
    assert response.status_code == 422, response.text
    assert "已经有类别" in response.json()["message"]


def test_asset_already_in_another_task_is_rejected(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    headers, owner_id = _admin(client)
    _install_provider(monkeypatch)
    _save_settings(client, headers)
    reference_id = _video_reference(client, headers, owner_id)
    _seed_pending_suggestion(reference_id, f"lib-{reference_id}")

    response = _create(client, headers, [reference_id])
    assert response.status_code == 422, response.text
    assert "已经在另一次分类任务里" in response.json()["message"]


# --------------------------------------------------------------------------- #
# 发起校验：模型与原片
# --------------------------------------------------------------------------- #
def test_missing_model_is_rejected(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    """还没保存生产配置时不能发起：否则执行方拿不到模型，付费调用无从谈起。"""
    headers, owner_id = _admin(client)
    _install_provider(monkeypatch)
    reference_id = _video_reference(client, headers, owner_id)

    response = _create(client, headers, [reference_id])
    assert response.status_code == 422, response.text
    assert "还没有配置" in response.json()["message"]


def test_unknown_model_is_rejected(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    headers, owner_id = _admin(client)
    _install_provider(monkeypatch)
    # 直接写一份「库里存着但供应商表里没有」的配置：模拟模型被下线。
    async def seed() -> None:
        async with get_session_factory()() as session:
            session.add(
                AppMeta(
                    key=CLASSIFICATION_SETTINGS_KEY,
                    value=json.dumps(
                        {
                            "model": "gone/model",
                            "system_prompt": "生产分类提示词",
                            "temperature": 0.2,
                            "max_tokens": 256,
                            "timeout_sec": 30,
                            "budget_sec": 60,
                            "extra_params": {},
                        },
                        ensure_ascii=False,
                    ),
                    updated_by="test",
                )
            )
            await session.commit()

    asyncio.run(seed())
    reference_id = _video_reference(client, headers, owner_id)

    response = _create(client, headers, [reference_id])
    assert response.status_code == 422, response.text
    # 文案来自 `infra.llm`：供应商没配置，问题指向它而不是这里。
    assert "gone" in response.json()["message"]


def test_non_video_asset_is_rejected(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    headers, owner_id = _admin(client)
    _install_provider(monkeypatch)
    _save_settings(client, headers)
    reference_id = _video_reference(
        client, headers, owner_id, kind="image", mime_type="image/png"
    )

    response = _create(client, headers, [reference_id])
    assert response.status_code == 400, response.text
    assert "只支持视频素材" in response.json()["message"]


def test_oversize_and_overlong_assets_are_rejected(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    headers, owner_id = _admin(client)
    _install_provider(monkeypatch)
    _save_settings(client, headers)
    huge = _video_reference(
        client, headers, owner_id, size_bytes=50 * 1024 * 1024 + 1
    )
    long_one = _video_reference(client, headers, owner_id, duration=31.0)

    oversized = _create(client, headers, [huge])
    assert oversized.status_code == 400, oversized.text
    assert "上限" in oversized.json()["message"]

    too_long = _create(client, headers, [long_one])
    assert too_long.status_code == 400, too_long.text
    assert "上限" in too_long.json()["message"]


# --------------------------------------------------------------------------- #
# 读取：原始回复按需返回
# --------------------------------------------------------------------------- #
def test_raw_response_is_hidden_until_requested(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    headers, owner_id = _admin(client)
    _install_provider(monkeypatch)
    _save_settings(client, headers)
    reference_id = _video_reference(client, headers, owner_id)
    task_id = _create(client, headers, [reference_id]).json()["data"]["id"]
    _set_suggestion_raw(task_id, '{"categoryId": "cat_front"}')

    plain = client.get(
        f"{API}/mixcut/classification/tasks/{task_id}", headers=headers
    )
    assert plain.status_code == 200, plain.text
    assert plain.json()["data"]["suggestions"][0]["rawResponse"] == ""

    with_raw = client.get(
        f"{API}/mixcut/classification/tasks/{task_id}",
        params={"includeRaw": True},
        headers=headers,
    )
    assert with_raw.status_code == 200, with_raw.text
    assert (
        with_raw.json()["data"]["suggestions"][0]["rawResponse"]
        == '{"categoryId": "cat_front"}'
    )


def test_unknown_task_is_404(client: TestClient) -> None:
    headers, _ = _admin(client)
    response = client.get(
        f"{API}/mixcut/classification/tasks/no-such-task", headers=headers
    )
    assert response.status_code == 404, response.text


# --------------------------------------------------------------------------- #
# 取消：任务落状态、未开始的建议置为「已跳过」
# --------------------------------------------------------------------------- #
def test_cancel_marks_task_and_skips_pending_suggestions(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    headers, owner_id = _admin(client)
    _install_provider(monkeypatch)
    _save_settings(client, headers)
    first = _video_reference(client, headers, owner_id)
    second = _video_reference(client, headers, owner_id)
    task_id = _create(client, headers, [first, second]).json()["data"]["id"]

    cancelled = client.post(
        f"{API}/mixcut/classification/tasks/{task_id}/cancel", headers=headers
    )
    assert cancelled.status_code == 200, cancelled.text
    data = cancelled.json()["data"]
    assert data["status"] == "cancelled"
    assert data["finishedAt"] is not None
    # 任务状态与建议状态一致：没开始的都成了「已跳过」，不是「待处理」。
    assert [item["status"] for item in data["suggestions"]] == ["skipped", "skipped"]
    assert all("取消" in item["error"] for item in data["suggestions"])

    again = client.post(
        f"{API}/mixcut/classification/tasks/{task_id}/cancel", headers=headers
    )
    assert again.status_code == 422, again.text
    assert "不能再取消" in again.json()["message"]


def test_cancel_finished_task_is_rejected(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    headers, owner_id = _admin(client)
    _install_provider(monkeypatch)
    _save_settings(client, headers)
    reference_id = _video_reference(client, headers, owner_id)
    task_id = _create(client, headers, [reference_id]).json()["data"]["id"]
    _force_task_status(task_id, "completed")

    response = client.post(
        f"{API}/mixcut/classification/tasks/{task_id}/cancel", headers=headers
    )
    assert response.status_code == 422, response.text
    assert "完成" in response.json()["message"]


# --------------------------------------------------------------------------- #
# 权限：发起、读取、取消都归 `mixcut:asset:classify`
# --------------------------------------------------------------------------- #
def test_classify_permission_gates_every_task_endpoint(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    admin, owner_id = _admin(client)
    _install_provider(monkeypatch)
    _save_settings(client, admin)
    reference_id = _video_reference(client, admin, owner_id)
    task_id = _create(client, admin, [reference_id]).json()["data"]["id"]

    _, reader = make_user(client, admin, ["mixcut:asset:read"])
    create = _create(client, reader, [reference_id])
    assert create.status_code == 403, create.text
    read = client.get(f"{API}/mixcut/classification/tasks/{task_id}", headers=reader)
    assert read.status_code == 403, read.text
    cancel = client.post(
        f"{API}/mixcut/classification/tasks/{task_id}/cancel", headers=reader
    )
    assert cancel.status_code == 403, cancel.text

    # 有权限的另一个用户能看到同一个任务（分类结果是共享的，不是发起人的私产）。
    _, classifier = make_user(client, admin, ["mixcut:asset:read", "mixcut:asset:classify"])
    allowed = client.get(f"{API}/mixcut/classification/tasks/{task_id}", headers=classifier)
    assert allowed.status_code == 200, allowed.text


# --------------------------------------------------------------------------- #
# 素材版本：改了分类状态就要 +1，否则「发起时版本」形同虚设
# --------------------------------------------------------------------------- #
def test_asset_version_bumps_on_classification_writes(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    headers, owner_id = _admin(client)
    _install_provider(monkeypatch)
    _save_settings(client, headers)
    reference_id = _video_reference(client, headers, owner_id)
    assert _asset_row(reference_id)["state_version"] == 0

    patched = client.patch(
        f"{API}/mixcut/assets/{reference_id}",
        json={"categoryId": "cat_front"},
        headers=headers,
    )
    assert patched.status_code == 200, patched.text
    assert _asset_row(reference_id)["state_version"] == 1

    bulk = client.post(
        f"{API}/mixcut/assets/bulk",
        json={"assetIds": [reference_id], "action": "setCategory", "categoryId": "cat_mid"},
        headers=headers,
    )
    assert bulk.status_code == 200, bulk.text
    row = _asset_row(reference_id)
    assert row["category_id"] == "cat_mid"
    assert row["state_version"] == 2

    # 只改位置（不属于分类状态）不动版本：否则每次移动都会让在途建议「过期」。
    moved = client.post(
        f"{API}/mixcut/assets/bulk",
        json={"assetIds": [reference_id], "action": "setProduct", "productId": ""},
        headers=headers,
    )
    assert moved.status_code == 200, moved.text
    assert _asset_row(reference_id)["state_version"] == 2
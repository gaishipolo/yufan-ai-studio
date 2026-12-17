"""口播预转写 prepare：开关、并集、cap、provider、幂等与重试。"""

from __future__ import annotations

import asyncio
import uuid

import pytest
from auth_support import admin_headers
from fastapi.testclient import TestClient
from library_support import insert_asset, make_user
from sqlalchemy import func, select

from core.config import settings
from db.session import get_session_factory
from infra import get_queue
from infra.asr import ASR_MODEL_NAME, AsrStatus
from modules.mixcut import orders as orders_module
from modules.mixcut import transcripts
from modules.mixcut.models import MixcutAssetTranscript
from modules.mixcut.orders import MixcutOrderService

API = "/api/v1"
VERSION = "fw-prepare-test-v1"
LANG = "zh"


def _available() -> AsrStatus:
    return AsrStatus(
        provider="local",
        available=True,
        reason="",
        model=ASR_MODEL_NAME,
        model_version=VERSION,
        language=LANG,
    )


def _suffix() -> str:
    return uuid.uuid4().hex[:8]


def _product(client: TestClient, headers: dict[str, str]) -> str:
    response = client.post(
        f"{API}/mixcut/products",
        json={"name": f"口播产品-{_suffix()}", "sortOrder": 0},
        headers=headers,
    )
    assert response.status_code == 201, response.text
    return str(response.json()["data"]["id"])


def _asset(*, has_audio: bool = True, owner_id: str = "u_001") -> str:
    return insert_asset(
        name=f"asr-{_suffix()}.mp4",
        kind="video",
        mime_type="video/mp4",
        owner_id=owner_id,
        state="active",
        visibility="personal",
        size_bytes=1024,
        duration=2.0,
        width=64,
        height=64,
        has_audio=has_audio,
    )


def _add(
    client: TestClient,
    headers: dict[str, str],
    product: str,
    asset_ids: list[str],
) -> None:
    response = client.post(
        f"{API}/mixcut/assets",
        json={
            "libraryAssetIds": asset_ids,
            "categoryId": "cat_front",
            "productId": product,
        },
        headers=headers,
    )
    assert response.status_code == 201, response.text


def _config(
    *,
    voiceover: str | bool = "standard",
    segments: list[dict] | None = None,
    subtitle: dict | None = None,
) -> dict:
    config: dict = {
        "segments": segments
        or [
            {
                "key": "s1",
                "categoryId": "cat_front",
                "tagIds": [],
                "folderIds": [],
                "includeAssetIds": [],
                "excludeAssetIds": [],
            }
        ],
        "limits": {"assetMaxUsesPerOrder": 1},
        "dedupe": {"overlap": "none", "visual": False, "voiceover": voiceover},
    }
    if subtitle is not None:
        config["subtitle"] = subtitle
    return config


def _prepare(
    client: TestClient,
    headers: dict[str, str],
    product: str,
    *,
    voiceover: str | bool = "standard",
    retry_failed: bool = False,
    segments: list[dict] | None = None,
    subtitle: dict | None = None,
):
    return client.post(
        f"{API}/mixcut/orders/voiceover-prepare",
        json={
            "productId": product,
            "config": _config(
                voiceover=voiceover, segments=segments, subtitle=subtitle
            ),
            "retryFailed": retry_failed,
        },
        headers=headers,
    )


async def _set_status(asset_id: str, status: str) -> None:
    async with get_session_factory()() as session:
        await transcripts.write_transcript(
            session,
            asset_id=asset_id,
            model=ASR_MODEL_NAME,
            model_version=VERSION,
            language=LANG,
            status=status,
            text="已转写" if status == "succeeded" else "",
        )
        await session.commit()


async def _row_count(asset_ids: list[str]) -> int:
    async with get_session_factory()() as session:
        return int(
            await session.scalar(
                select(func.count())
                .select_from(MixcutAssetTranscript)
                .where(MixcutAssetTranscript.library_asset_id.in_(asset_ids))
            )
            or 0
        )


@pytest.mark.parametrize("voiceover", ["off", False])
def test_voiceover_off_returns_disabled_without_parsing_pools(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, voiceover: str | bool
) -> None:
    headers = admin_headers(client)
    product = _product(client, headers)

    async def boom(*_: object, **__: object) -> None:
        raise AssertionError("voiceover=off 不应解析池")

    monkeypatch.setattr(MixcutOrderService, "_pools", boom)
    response = _prepare(client, headers, product, voiceover=voiceover)

    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["enabled"] is False
    assert data["enqueued"] == 0
    assert data["total"] == 0


@pytest.mark.parametrize("voiceover", ["standard", "strict", True])
def test_prepare_enabled_for_every_active_mode(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, voiceover: str | bool
) -> None:
    """standard/strict 与旧 bool true 都按同一条 prepare 路径入队。"""
    headers = admin_headers(client)
    product = _product(client, headers)
    asset_id = _asset()
    _add(client, headers, product, [asset_id])
    monkeypatch.setattr(orders_module, "get_asr_status", _available)

    response = _prepare(client, headers, product, voiceover=voiceover)

    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["enabled"] is True
    assert data["total"] == 1
    assert data["pending"] == 1
    assert data["enqueued"] == 1


def test_prepare_counts_and_is_idempotent(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    headers = admin_headers(client)
    product = _product(client, headers)
    audio_ok = _asset()
    audio_missing = _asset()
    silent = _asset(has_audio=False)
    _add(client, headers, product, [audio_ok, audio_missing, silent])
    asyncio.run(_set_status(audio_ok, "succeeded"))
    monkeypatch.setattr(orders_module, "get_asr_status", _available)

    first = _prepare(client, headers, product)
    assert first.status_code == 200, first.text
    data = first.json()["data"]
    assert data["enabled"] is True
    assert data["total"] == 3
    assert data["succeeded"] == 1
    assert data["pending"] == 1
    assert data["noAudio"] == 1
    assert data["failed"] == 0
    assert data["ready"] is False
    assert data["enqueued"] == 1
    assert data["model"] == ASR_MODEL_NAME
    assert data["modelVersion"] == VERSION
    assert data["language"] == LANG
    assert asyncio.run(_row_count([audio_ok, audio_missing, silent])) == 2, (
        "无音轨不应插转写行"
    )

    second = _prepare(client, headers, product)
    assert second.status_code == 200, second.text
    assert second.json()["data"]["enqueued"] == 0, "重复调用不应重复入队"
    assert asyncio.run(_row_count([audio_ok, audio_missing, silent])) == 2


def test_duplicate_asset_across_segments_is_counted_once(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    headers = admin_headers(client)
    product = _product(client, headers)
    asset_id = _asset()
    _add(client, headers, product, [asset_id])
    monkeypatch.setattr(orders_module, "get_asr_status", _available)
    segments = [
        {
            "key": "s1",
            "categoryId": "cat_front",
            "tagIds": [],
            "folderIds": [],
            "includeAssetIds": [],
            "excludeAssetIds": [],
        },
        {
            "key": "s2",
            "categoryId": "cat_front",
            "tagIds": [],
            "folderIds": [],
            "includeAssetIds": [],
            "excludeAssetIds": [],
        },
    ]

    response = _prepare(client, headers, product, segments=segments)

    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["total"] == 1
    assert data["pending"] == 1
    assert data["enqueued"] == 1


def test_cap_exceeded_returns_400_without_rows_or_jobs(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    headers = admin_headers(client)
    product = _product(client, headers)
    asset_ids = [_asset(), _asset()]
    _add(client, headers, product, asset_ids)
    monkeypatch.setattr(settings, "mixcut_voiceover_max_assets", 1)
    monkeypatch.setattr(orders_module, "get_asr_status", _available)

    response = _prepare(client, headers, product)

    assert response.status_code == 400, response.text
    details = response.json()["details"]
    assert details["count"] == 2
    assert details["max"] == 1
    assert "上限" in details["reason"]
    assert asyncio.run(_row_count(asset_ids)) == 0


def test_provider_off_returns_503_without_rows(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    headers = admin_headers(client)
    product = _product(client, headers)
    asset_ids = [_asset()]
    _add(client, headers, product, asset_ids)
    monkeypatch.setattr(settings, "asr_provider", "off")

    response = _prepare(client, headers, product)

    assert response.status_code == 503, response.text
    assert "off" in response.json()["details"]["reason"]
    assert asyncio.run(_row_count(asset_ids)) == 0


def test_provider_unavailable_returns_503_without_rows(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    headers = admin_headers(client)
    product = _product(client, headers)
    asset_ids = [_asset()]
    _add(client, headers, product, asset_ids)
    monkeypatch.setattr(
        orders_module,
        "get_asr_status",
        lambda: AsrStatus(
            provider="local",
            available=False,
            reason="未安装 faster-whisper/av",
            model=ASR_MODEL_NAME,
            model_version=VERSION,
            language=LANG,
        ),
    )

    response = _prepare(client, headers, product)

    assert response.status_code == 503, response.text
    assert "faster-whisper" in response.json()["details"]["reason"]
    assert asyncio.run(_row_count(asset_ids)) == 0


def test_failed_retry_and_truncated_failed_ids(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    headers = admin_headers(client)
    product = _product(client, headers)
    asset_ids = [_asset() for _ in range(3)]
    _add(client, headers, product, asset_ids)
    monkeypatch.setattr(orders_module, "get_asr_status", _available)
    monkeypatch.setattr(orders_module, "VOICEOVER_FAILED_IDS_LIMIT", 2)

    first = _prepare(client, headers, product)
    assert first.status_code == 200, first.text
    assert first.json()["data"]["enqueued"] == 3
    for asset_id in asset_ids:
        asyncio.run(_set_status(asset_id, "failed"))
    # 真实链路里 job 失败后幂等键会释放；这里直接把测试队列里的在途键清掉，
    # 模拟「failed 行 + 已结束的 job」。
    queue = orders_module.get_queue()
    for asset_id in asset_ids:
        queue._by_key.pop(  # type: ignore[attr-defined]
            f"mixcut.transcribe:{asset_id}:{VERSION}:{LANG}", None
        )

    failed = _prepare(client, headers, product)
    assert failed.status_code == 200, failed.text
    data = failed.json()["data"]
    assert data["failed"] == 3
    assert data["pending"] == 0
    assert len(data["failedAssetIds"]) == 2
    assert data["failedTruncated"] is True

    retried = _prepare(client, headers, product, retry_failed=True)
    assert retried.status_code == 200, retried.text
    data = retried.json()["data"]
    assert data["failed"] == 0
    assert data["pending"] == 3
    assert data["enqueued"] == 3

    async def statuses() -> dict[str, str]:
        async with get_session_factory()() as session:
            rows = (
                await session.execute(
                    select(
                        MixcutAssetTranscript.library_asset_id,
                        MixcutAssetTranscript.status,
                    ).where(MixcutAssetTranscript.library_asset_id.in_(asset_ids))
                )
            ).all()
            return {str(asset_id): str(status) for asset_id, status in rows}

    assert set(asyncio.run(statuses()).values()) == {"pending"}


def test_prepare_requires_order_create_permission(client: TestClient) -> None:
    admin = admin_headers(client)
    product = _product(client, admin)
    _, headers = make_user(client, admin, ["mixcut:asset:read"])

    response = _prepare(client, headers, product)

    assert response.status_code == 403, response.text
    assert "mixcut:order:create" in response.text

def test_estimate_reads_voiceover_cache_without_enqueue(client: TestClient) -> None:
    headers = admin_headers(client)
    product = _product(client, headers)
    asset_id = _asset()
    _add(client, headers, product, [asset_id])

    async def queue_size() -> int:
        return await get_queue().size()

    before = asyncio.run(queue_size())
    response = client.post(
        f"{API}/mixcut/orders/estimate",
        json={
            "productId": product,
            "config": _config(voiceover="strict"),
            "cutCount": 1,
            "previewSeed": "estimate-seed",
        },
        headers=headers,
    )
    after = asyncio.run(queue_size())

    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["maxCuts"] == 0
    assert data["voiceover"]["pending"] == 1
    assert after == before, "estimate 不得入队"


def test_mixcut_voiceover_prepare_includes_other_users_assets(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """口播准备不再按资产库可读性跳过：B 也能为 A 的私有原片建转写行并入队。"""
    admin = admin_headers(client)
    owner, owner_headers = make_user(
        client,
        admin,
        ["mixcut:asset:read", "mixcut:asset:manage", "mixcut:order:create"],
    )
    _, other_headers = make_user(
        client,
        admin,
        ["mixcut:asset:read", "mixcut:order:create"],
    )
    product = _product(client, admin)
    asset_id = _asset(owner_id=owner["id"])
    _add(client, owner_headers, product, [asset_id])
    monkeypatch.setattr(orders_module, "get_asr_status", _available)

    other = _prepare(client, other_headers, product)
    assert other.status_code == 200, other.text
    other_data = other.json()["data"]
    assert other_data["total"] == 1
    assert other_data["pending"] == 1
    assert other_data["enqueued"] == 1
    assert asyncio.run(_row_count([asset_id])) == 1

    own = _prepare(client, owner_headers, product)
    assert own.status_code == 200, own.text
    own_data = own.json()["data"]
    assert own_data["total"] == 1
    assert own_data["pending"] == 1


def _order_body(
    product: str,
    *,
    voiceover: str | bool = "standard",
    subtitle: dict | None = None,
    cut_count: int = 1,
    limits: dict | None = None,
) -> dict:
    config = _config(voiceover=voiceover, subtitle=subtitle)
    if limits is not None:
        config["limits"] = limits
    return {"productId": product, "config": config, "cutCount": cut_count}


async def _set_succeeded_text(asset_id: str, text: str) -> None:
    async with get_session_factory()() as session:
        await transcripts.write_transcript(
            session,
            asset_id=asset_id,
            model=ASR_MODEL_NAME,
            model_version=VERSION,
            language=LANG,
            status="succeeded",
            text=text,
            segments=[{"start": 0.0, "end": 1.0, "text": text}],
        )
        await session.commit()


def test_prepare_enabled_when_only_subtitle_auto(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    headers = admin_headers(client)
    product = _product(client, headers)
    asset_id = _asset()
    _add(client, headers, product, [asset_id])
    monkeypatch.setattr(orders_module, "get_asr_status", _available)

    response = _prepare(
        client, headers, product, voiceover="off", subtitle={"mode": "auto"}
    )

    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["enabled"] is True
    assert data["total"] == 1
    assert data["pending"] == 1
    assert data["enqueued"] == 1
    assert asyncio.run(_row_count([asset_id])) == 1


@pytest.mark.parametrize(
    "subtitle",
    [None, {"mode": "manual", "format": "text", "content": "第一行"}],
)
def test_prepare_disabled_when_voiceover_off_and_subtitle_manual_or_off(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    subtitle: dict | None,
) -> None:
    headers = admin_headers(client)
    product = _product(client, headers)

    async def boom(*_: object, **__: object) -> None:
        raise AssertionError("口播与自动字幕都关时不应解析池")

    monkeypatch.setattr(MixcutOrderService, "_pools", boom)
    response = _prepare(client, headers, product, voiceover="off", subtitle=subtitle)

    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["enabled"] is False
    assert data["enqueued"] == 0
    assert data["total"] == 0


def test_subtitle_auto_prepare_unavailable_returns_503(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    headers = admin_headers(client)
    product = _product(client, headers)
    asset_id = _asset()
    _add(client, headers, product, [asset_id])
    monkeypatch.setattr(settings, "asr_provider", "off")

    response = _prepare(
        client, headers, product, voiceover="off", subtitle={"mode": "auto"}
    )

    assert response.status_code == 503, response.text
    assert "off" in response.json()["details"]["reason"]
    assert asyncio.run(_row_count([asset_id])) == 0


def test_voiceover_and_subtitle_auto_share_one_transcription(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    headers = admin_headers(client)
    product = _product(client, headers)
    asset_id = _asset()
    _add(client, headers, product, [asset_id])
    monkeypatch.setattr(orders_module, "get_asr_status", _available)

    first = _prepare(
        client,
        headers,
        product,
        voiceover="standard",
        subtitle={"mode": "auto"},
    )
    assert first.status_code == 200, first.text
    data = first.json()["data"]
    assert data["enabled"] is True
    assert data["total"] == 1
    assert data["pending"] == 1
    assert data["enqueued"] == 1
    assert asyncio.run(_row_count([asset_id])) == 1

    second = _prepare(
        client,
        headers,
        product,
        voiceover="standard",
        subtitle={"mode": "auto"},
    )
    assert second.status_code == 200, second.text
    assert second.json()["data"]["enqueued"] == 0
    assert asyncio.run(_row_count([asset_id])) == 1

    estimate = client.post(
        f"{API}/mixcut/orders/estimate",
        json=_order_body(product, voiceover="standard", subtitle={"mode": "auto"}),
        headers=headers,
    )
    assert estimate.status_code == 200, estimate.text
    assert estimate.json()["data"]["voiceover"]["total"] == 1


def test_estimate_reports_voiceover_status_when_only_subtitle_auto(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    headers = admin_headers(client)
    product = _product(client, headers)
    asset_id = _asset()
    _add(client, headers, product, [asset_id])
    monkeypatch.setattr(orders_module, "get_asr_status", _available)

    before = client.post(
        f"{API}/mixcut/orders/estimate",
        json=_order_body(product, voiceover="off", subtitle={"mode": "auto"}),
        headers=headers,
    )
    assert before.status_code == 200, before.text
    status = before.json()["data"]["voiceover"]
    assert status["enabled"] is True
    assert status["pending"] >= 1
    assert status["ready"] is False

    asyncio.run(_set_status(asset_id, "succeeded"))
    after = client.post(
        f"{API}/mixcut/orders/estimate",
        json=_order_body(product, voiceover="off", subtitle={"mode": "auto"}),
        headers=headers,
    )
    assert after.status_code == 200, after.text
    ready = after.json()["data"]["voiceover"]
    assert ready["enabled"] is True
    assert ready["ready"] is True
    assert ready["pending"] == 0


def test_create_auto_subtitle_filters_untranscribed_audio_assets(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from modules.mixcut.errors import MixcutInsufficientAssets

    headers = admin_headers(client)
    product = _product(client, headers)
    asset_id = _asset()
    _add(client, headers, product, [asset_id])
    monkeypatch.setattr(orders_module, "get_asr_status", _available)
    body = _order_body(product, voiceover="off", subtitle={"mode": "auto"})

    estimate = client.post(f"{API}/mixcut/orders/estimate", json=body, headers=headers)
    assert estimate.status_code == 200, estimate.text
    estimate_data = estimate.json()["data"]
    assert estimate_data["segments"][0]["candidateCount"] == 0
    assert "语音转写" in estimate_data["shortages"][0]["reason"]

    blocked = client.post(f"{API}/mixcut/orders", json=body, headers=headers)
    assert blocked.status_code == 409, blocked.text
    assert blocked.json()["code"] == MixcutInsufficientAssets.code
    assert "语音转写" in blocked.json()["details"]["reason"]

    asyncio.run(_set_status(asset_id, "succeeded"))
    created = client.post(f"{API}/mixcut/orders", json=body, headers=headers)
    assert created.status_code == 201, created.text


def test_create_auto_subtitle_keeps_no_audio_assets(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    headers = admin_headers(client)
    product = _product(client, headers)
    asset_id = _asset(has_audio=False)
    _add(client, headers, product, [asset_id])
    monkeypatch.setattr(orders_module, "get_asr_status", _available)
    body = _order_body(product, voiceover="off", subtitle={"mode": "auto"})

    created = client.post(f"{API}/mixcut/orders", json=body, headers=headers)
    assert created.status_code == 201, created.text
    order = created.json()["data"]
    picks = [pick for cut in order["cuts"] for pick in cut["picks"]]
    assert any(pick["assetId"] == asset_id for pick in picks)

    estimate = client.post(f"{API}/mixcut/orders/estimate", json=body, headers=headers)
    assert estimate.status_code == 200, estimate.text
    voiceover = estimate.json()["data"]["voiceover"]
    assert voiceover["noAudio"] == 1
    assert voiceover["ready"] is True


def test_auto_subtitle_does_not_enable_voiceover_dedupe(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    headers = admin_headers(client)
    product = _product(client, headers)
    first_id, second_id = _asset(), _asset()
    _add(client, headers, product, [first_id, second_id])
    sentence = "今天天气很好我们一起去公园散步吧"
    asyncio.run(_set_succeeded_text(first_id, sentence))
    asyncio.run(_set_succeeded_text(second_id, sentence))
    monkeypatch.setattr(orders_module, "get_asr_status", _available)
    limits = {"assetMaxUsesPerOrder": 0}

    created = client.post(
        f"{API}/mixcut/orders",
        json=_order_body(
            product,
            voiceover="off",
            subtitle={"mode": "auto"},
            cut_count=2,
            limits=limits,
        ),
        headers=headers,
    )
    assert created.status_code == 201, created.text
    cuts = created.json()["data"]["cuts"]
    assert len(cuts) == 2
    used = {pick["assetId"] for cut in cuts for pick in cut["picks"]}
    assert used == {first_id, second_id}

    conflicted = client.post(
        f"{API}/mixcut/orders",
        json=_order_body(
            product,
            voiceover="standard",
            subtitle={"mode": "auto"},
            cut_count=2,
            limits=limits,
        ),
        headers=headers,
    )
    assert conflicted.status_code == 409, conflicted.text

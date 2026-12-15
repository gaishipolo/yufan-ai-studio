"""M3 字幕/配乐配置：结构校验、语义校验、列表剥离、框架不携带（ADR-0006）。"""

from __future__ import annotations

import asyncio
import uuid

import pytest
from auth_support import admin_headers
from fastapi.testclient import TestClient
from library_support import insert_asset, upload_mixcut_video

from db.session import get_session_factory
from infra.asr import ASR_MODEL_NAME, AsrStatus
from modules.mixcut import orders as orders_module
from modules.mixcut import transcripts
from modules.mixcut.models import MixcutOrder

API = "/api/v1"
VERSION = "fw-media-test-v1"
VERSION2 = "fw-media-test-v2"
LANG = "zh"
LANG2 = "zh-cn"


def _asr_status(*, model_version: str = VERSION, language: str = LANG) -> AsrStatus:
    return AsrStatus(
        provider="local",
        available=True,
        reason="",
        model=ASR_MODEL_NAME,
        model_version=model_version,
        language=language,
    )


def _product_with_video_asset(
    client: TestClient, headers: dict[str, str]
) -> tuple[str, str]:
    suffix = uuid.uuid4().hex[:8]
    product = client.post(
        f"{API}/mixcut/products",
        json={"name": f"媒体产品-{suffix}", "sortOrder": 0},
        headers=headers,
    )
    assert product.status_code == 201, product.text
    product_id = product.json()["data"]["id"]
    video = upload_mixcut_video(client, API, headers, name=f"media-{suffix}.mp4")
    added = client.post(
        f"{API}/mixcut/assets",
        json={
            "libraryAssetIds": [video["id"]],
            "categoryId": "cat_front",
            "productId": product_id,
        },
        headers=headers,
    )
    assert added.status_code == 201, added.text
    return str(product_id), str(video["id"])


def _write_succeeded(
    asset_id: str, *, model_version: str = VERSION, language: str = LANG
) -> None:
    async def run() -> None:
        async with get_session_factory()() as session:
            await transcripts.write_transcript(
                session,
                asset_id=asset_id,
                model=ASR_MODEL_NAME,
                model_version=model_version,
                language=language,
                status="succeeded",
                text="已转写",
            )
            await session.commit()

    asyncio.run(run())


def _stored_subtitle(order_id: str) -> dict:
    async def run() -> dict:
        async with get_session_factory()() as session:
            order = await session.get(MixcutOrder, order_id)
            assert order is not None
            return dict(order.config["subtitle"])

    return asyncio.run(run())


def _product_with_video(client: TestClient, headers: dict[str, str]) -> str:
    suffix = uuid.uuid4().hex[:8]
    product = client.post(
        f"{API}/mixcut/products",
        json={"name": f"媒体产品-{suffix}", "sortOrder": 0},
        headers=headers,
    )
    assert product.status_code == 201, product.text
    product_id = product.json()["data"]["id"]
    video = upload_mixcut_video(
        client, API, headers, name=f"media-{suffix}.mp4"
    )
    added = client.post(
        f"{API}/mixcut/assets",
        json={
            "libraryAssetIds": [video["id"]],
            "categoryId": "cat_front",
            "productId": product_id,
        },
        headers=headers,
    )
    assert added.status_code == 201, added.text
    return str(product_id)


def _config(**media: object) -> dict:
    config: dict = {
        "segments": [{"key": "s1", "categoryId": "cat_front", "tagIds": []}],
        "limits": {"assetMaxUsesPerOrder": 1},
    }
    config.update(media)
    return config


def _audio_asset() -> str:
    return insert_asset(
        name="bgm.mp3",
        kind="audio",
        mime_type="audio/mpeg",
        owner_id="u_001",
        state="active",
        storage_key="tests/bgm.mp3",
        size_bytes=1024,
        duration=10.0,
    )


SRT = "1\n00:00:00,000 --> 00:00:01,000\n你好"


def test_text_subtitle_is_accepted_and_srt_content_is_validated(
    client: TestClient,
) -> None:
    headers = admin_headers(client)
    product = _product_with_video(client, headers)

    ok = client.post(
        f"{API}/mixcut/orders",
        json={
            "productId": product,
            "cutCount": 1,
            "config": _config(
                subtitle={"format": "text", "content": "第一行\n第二行", "name": "a.txt"}
            ),
        },
        headers=headers,
    )
    assert ok.status_code == 201, ok.text

    invalid = client.post(
        f"{API}/mixcut/orders",
        json={
            "productId": product,
            "cutCount": 1,
            "config": _config(subtitle={"format": "srt", "content": "没有时间轴"}),
        },
        headers=headers,
    )
    assert invalid.status_code == 400, invalid.text
    assert "时间轴" in invalid.json()["details"]["reason"]


def test_oversized_subtitle_is_rejected_by_schema(client: TestClient) -> None:
    headers = admin_headers(client)
    product = _product_with_video(client, headers)

    response = client.post(
        f"{API}/mixcut/orders",
        json={
            "productId": product,
            "cutCount": 1,
            "config": _config(
                subtitle={"format": "text", "content": "x" * 200_001}
            ),
        },
        headers=headers,
    )
    assert response.status_code == 422, response.text


def test_music_must_be_a_readable_active_audio_asset(client: TestClient) -> None:
    headers = admin_headers(client)
    product = _product_with_video(client, headers)

    missing = client.post(
        f"{API}/mixcut/orders",
        json={
            "productId": product,
            "cutCount": 1,
            "config": _config(music={"assetId": "asset_missing", "volume": 0.3}),
        },
        headers=headers,
    )
    assert missing.status_code == 400, missing.text
    assert missing.json()["details"]["assetId"] == "asset_missing"

    image_id = insert_asset(
        name="not-audio.png",
        kind="image",
        mime_type="image/png",
        owner_id="u_001",
        state="active",
    )
    wrong_kind = client.post(
        f"{API}/mixcut/orders",
        json={
            "productId": product,
            "cutCount": 1,
            "config": _config(music={"assetId": image_id, "volume": 0.3}),
        },
        headers=headers,
    )
    assert wrong_kind.status_code == 400, wrong_kind.text
    assert wrong_kind.json()["details"]["assetId"] == image_id

    accepted = client.post(
        f"{API}/mixcut/orders",
        json={
            "productId": product,
            "cutCount": 1,
            "config": _config(
                music={"assetId": _audio_asset(), "name": "bgm", "volume": 0.3}
            ),
        },
        headers=headers,
    )
    assert accepted.status_code == 201, accepted.text
    assert accepted.json()["data"]["config"]["music"]["assetId"]


def test_update_draft_validates_media_too(client: TestClient) -> None:
    headers = admin_headers(client)
    product = _product_with_video(client, headers)
    draft = client.post(
        f"{API}/mixcut/orders",
        json={"productId": product, "cutCount": 1, "config": _config()},
        headers=headers,
    ).json()["data"]

    bad = client.patch(
        f"{API}/mixcut/orders/{draft['id']}",
        json={"config": _config(subtitle={"format": "srt", "content": "bad"})},
        headers=headers,
    )
    assert bad.status_code == 400, bad.text


def test_list_strips_subtitle_content_but_detail_keeps_it(
    client: TestClient,
) -> None:
    headers = admin_headers(client)
    product = _product_with_video(client, headers)
    order = client.post(
        f"{API}/mixcut/orders",
        json={
            "productId": product,
            "cutCount": 1,
            "config": _config(
                subtitle={"format": "srt", "content": SRT, "name": "字幕.srt"}
            ),
        },
        headers=headers,
    ).json()["data"]

    listed = client.get(
        f"{API}/mixcut/orders", params={"page": 1, "pageSize": 50}, headers=headers
    ).json()["data"]["items"]
    row = next(item for item in listed if item["id"] == order["id"])
    assert row["config"]["subtitle"]["content"] is None
    assert row["config"]["subtitle"]["format"] == "srt"
    assert row["config"]["subtitle"]["name"] == "字幕.srt"

    detail = client.get(f"{API}/mixcut/orders/{order['id']}", headers=headers)
    assert detail.json()["data"]["config"]["subtitle"]["content"] == SRT


def test_framework_config_does_not_carry_media(client: TestClient) -> None:
    headers = admin_headers(client)
    suffix = uuid.uuid4().hex[:8]
    response = client.post(
        f"{API}/mixcut/frameworks",
        json={
            "name": f"框架-{suffix}",
            "config": {
                "segments": [{"key": "s1", "categoryId": "cat_front", "tagIds": []}],
                "subtitle": {"format": "text", "content": "x"},
                "music": {"assetId": "a", "volume": 0.3},
            },
        },
        headers=headers,
    )
    assert response.status_code == 201, response.text
    config = response.json()["data"]["config"]
    assert "subtitle" not in config
    assert "music" not in config

def test_plain_text_converts_to_srt_evenly() -> None:
    from modules.mixcut.subtitle import is_valid_srt, text_to_srt

    srt = text_to_srt("第一行\n第二行", 4.0)

    assert is_valid_srt(srt)
    assert "00:00:00,000 --> 00:00:02,000" in srt
    assert "00:00:02,000 --> 00:00:04,000" in srt
    assert "第一行" in srt and "第二行" in srt


# --------------------------------------------------------------------------- #
# 字幕按 UTF-8 字节限制 200KB（字符 max_length 保留，但中文每字 3 字节）
# --------------------------------------------------------------------------- #


def _create_with_subtitle(client: TestClient, headers, product: str, content: str):
    return client.post(
        f"{API}/mixcut/orders",
        json={
            "productId": product,
            "cutCount": 1,
            "config": _config(subtitle={"format": "text", "content": content}),
        },
        headers=headers,
    )


def test_subtitle_byte_limit_rejects_chinese_over_200kb(client: TestClient) -> None:
    headers = admin_headers(client)
    product = _product_with_video(client, headers)

    for size in (68_000, 80_000):
        response = _create_with_subtitle(client, headers, product, "字" * size)
        assert response.status_code == 422, (size, response.text)
        body = response.json()
        message = str(body)
        assert "200KB" in message
        assert str(size * 3) in message or "字节" in message


def test_subtitle_byte_limit_rejects_single_byte_over_limit(client: TestClient) -> None:
    headers = admin_headers(client)
    product = _product_with_video(client, headers)

    response = _create_with_subtitle(client, headers, product, "x" * 200_001)

    assert response.status_code == 422, response.text


def test_subtitle_byte_limit_allows_exact_200kb(client: TestClient) -> None:
    headers = admin_headers(client)
    product = _product_with_video(client, headers)

    response = _create_with_subtitle(client, headers, product, "x" * 200_000)

    assert response.status_code == 201, response.text


def test_subtitle_byte_limit_also_applies_to_update_draft(client: TestClient) -> None:
    headers = admin_headers(client)
    product = _product_with_video(client, headers)
    draft = client.post(
        f"{API}/mixcut/orders",
        json={"productId": product, "cutCount": 1, "config": _config()},
        headers=headers,
    ).json()["data"]

    response = client.patch(
        f"{API}/mixcut/orders/{draft['id']}",
        json={"config": _config(subtitle={"format": "text", "content": "字" * 68_000})},
        headers=headers,
    )

    assert response.status_code == 422, response.text


# --------------------------------------------------------------------------- #
# 自动字幕（ADR-0016）：mode 缺省 manual、auto 拒 content、服务端固化 asr pins
# --------------------------------------------------------------------------- #


def test_subtitle_defaults_to_manual_and_legacy_payload_still_accepted(
    client: TestClient,
) -> None:
    headers = admin_headers(client)
    product = _product_with_video(client, headers)
    created = client.post(
        f"{API}/mixcut/orders",
        json={
            "productId": product,
            "cutCount": 1,
            "config": _config(
                subtitle={"format": "text", "content": "第一行\n第二行", "name": "a.txt"}
            ),
        },
        headers=headers,
    )
    assert created.status_code == 201, created.text
    order = created.json()["data"]
    subtitle = order["config"]["subtitle"]
    assert subtitle["mode"] == "manual"
    assert subtitle["format"] == "text"
    assert subtitle["content"] == "第一行\n第二行"
    assert subtitle["name"] == "a.txt"
    assert subtitle["asrModelVersion"] is None
    assert subtitle["asrLanguage"] is None

    listed = client.get(
        f"{API}/mixcut/orders", params={"page": 1, "pageSize": 50}, headers=headers
    ).json()["data"]["items"]
    row = next(item for item in listed if item["id"] == order["id"])
    assert row["config"]["subtitle"]["mode"] == "manual"
    assert row["config"]["subtitle"]["content"] is None
    assert row["config"]["subtitle"]["name"] == "a.txt"

    detail = client.get(f"{API}/mixcut/orders/{order['id']}", headers=headers)
    assert detail.json()["data"]["config"]["subtitle"]["content"] == "第一行\n第二行"


def test_auto_subtitle_rejects_non_empty_content(client: TestClient) -> None:
    headers = admin_headers(client)
    product = _product_with_video(client, headers)
    response = client.post(
        f"{API}/mixcut/orders",
        json={
            "productId": product,
            "cutCount": 1,
            "config": _config(subtitle={"mode": "auto", "content": "x"}),
        },
        headers=headers,
    )
    assert response.status_code == 400, response.text
    body = response.json()
    assert body["message"] == "自动字幕不接受人工字幕文本"
    assert "自动字幕" in body["details"]["reason"]


def test_auto_subtitle_pins_server_version_and_clears_content(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    headers = admin_headers(client)
    product, video_id = _product_with_video_asset(client, headers)
    _write_succeeded(video_id)
    monkeypatch.setattr(orders_module, "get_asr_status", _asr_status)
    response = client.post(
        f"{API}/mixcut/orders",
        json={
            "productId": product,
            "cutCount": 1,
            "config": _config(
                subtitle={
                    "mode": "auto",
                    "name": "x",
                    "format": "text",
                    "asrModelVersion": "forged",
                    "asrLanguage": "en",
                }
            ),
        },
        headers=headers,
    )
    assert response.status_code == 201, response.text
    order = response.json()["data"]
    assert order["config"]["subtitle"] == {
        "mode": "auto",
        "format": "srt",
        "content": None,
        "name": "",
        "asrModelVersion": VERSION,
        "asrLanguage": LANG,
    }
    assert _stored_subtitle(order["id"]) == {
        "mode": "auto",
        "format": "srt",
        "content": None,
        "name": "",
        "asr_model_version": VERSION,
        "asr_language": LANG,
    }


def test_manual_subtitle_clears_forged_asr_pins(client: TestClient) -> None:
    headers = admin_headers(client)
    product = _product_with_video(client, headers)
    response = client.post(
        f"{API}/mixcut/orders",
        json={
            "productId": product,
            "cutCount": 1,
            "config": _config(
                subtitle={
                    "format": "text",
                    "content": "第一行",
                    "asrModelVersion": "forged",
                    "asrLanguage": "en",
                }
            ),
        },
        headers=headers,
    )
    assert response.status_code == 201, response.text
    subtitle = response.json()["data"]["config"]["subtitle"]
    assert subtitle["mode"] == "manual"
    assert subtitle["asrModelVersion"] is None
    assert subtitle["asrLanguage"] is None


def test_update_draft_auto_subtitle_repins_current_version(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    headers = admin_headers(client)
    product, video_id = _product_with_video_asset(client, headers)
    _write_succeeded(video_id)
    monkeypatch.setattr(orders_module, "get_asr_status", _asr_status)
    created = client.post(
        f"{API}/mixcut/orders",
        json={
            "productId": product,
            "cutCount": 1,
            "config": _config(subtitle={"mode": "auto"}),
        },
        headers=headers,
    )
    assert created.status_code == 201, created.text
    order = created.json()["data"]
    assert order["config"]["subtitle"]["asrModelVersion"] == VERSION

    _write_succeeded(video_id, model_version=VERSION2, language=LANG2)
    monkeypatch.setattr(
        orders_module,
        "get_asr_status",
        lambda: _asr_status(model_version=VERSION2, language=LANG2),
    )
    patched = client.patch(
        f"{API}/mixcut/orders/{order['id']}",
        json={"title": f"改标题-{uuid.uuid4().hex[:6]}"},
        headers=headers,
    )
    assert patched.status_code == 200, patched.text
    subtitle = patched.json()["data"]["config"]["subtitle"]
    assert subtitle["mode"] == "auto"
    assert subtitle["asrModelVersion"] == VERSION2
    assert subtitle["asrLanguage"] == LANG2

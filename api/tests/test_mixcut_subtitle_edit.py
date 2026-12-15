"""审片字幕文本接口：GET/PATCH /mixcut/cuts/{cut_id}/subtitle（ADR-0017）。"""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import Iterator
from datetime import datetime

import pytest
from auth_support import admin_headers
from fastapi.testclient import TestClient
from library_support import make_user

from core import audit
from core.exceptions import BadRequest
from db.session import get_session_factory
from modules.mixcut.errors import MixcutOrderState

API = "/api/v1"
STATE_CODE = MixcutOrderState.code


def _config(subtitle: dict | None) -> dict:
    config: dict = {
        "schemaVersion": 2,
        "segments": [{"key": "s1", "categoryId": "cat_front", "tagIds": []}],
        "limits": {"assetMaxUsesPerOrder": 1},
    }
    if subtitle is not None:
        config["subtitle"] = subtitle
    return config


AUTO = {"mode": "auto"}
MANUAL = {"mode": "manual", "format": "text", "content": "第一行"}


def _cues() -> list[dict]:
    return [
        {"start": 0.0, "end": 1.5, "text": "第一句"},
        {"start": 1.5, "end": 3.0, "text": "第二句"},
    ]


async def _insert_order_and_cut(
    *,
    owner_id: str,
    reviewer_id: str,
    config: dict,
    cut_status: str = "pending_review",
    cues: list[dict] | None = None,
    version: int = 0,
    edited_by: str = "",
    edited_at: datetime | None = None,
) -> tuple[str, str]:
    from modules.mixcut.models import MixcutCut, MixcutOrder

    order_id = uuid.uuid4().hex
    cut_id = uuid.uuid4().hex
    async with get_session_factory()() as session:
        session.add(
            MixcutOrder(
                id=order_id,
                title=f"字幕审片-{order_id[:6]}",
                owner_id=owner_id,
                reviewer_id=reviewer_id,
                framework_id="",
                product_id="",
                config=config,
                cut_count=1,
                seed="subtitle-edit-seed",
                status="pending_review",
                error="",
                state_version=0,
            )
        )
        session.add(
            MixcutCut(
                id=cut_id,
                order_id=order_id,
                index=0,
                status=cut_status,
                seed="subtitle-edit-seed:0",
                picks=[],
                subtitle_cues=cues,
                subtitle_version=version,
                subtitle_edited_by=edited_by,
                subtitle_edited_at=edited_at,
            )
        )
        await session.commit()
    return order_id, cut_id


async def _set_cut_status(cut_id: str, status: str) -> None:
    from modules.mixcut.models import MixcutCut

    async with get_session_factory()() as session:
        cut = await session.get(MixcutCut, cut_id)
        assert cut is not None
        cut.status = status
        await session.commit()


async def _load_cut(cut_id: str) -> dict:
    from modules.mixcut.models import MixcutCut

    async with get_session_factory()() as session:
        cut = await session.get(MixcutCut, cut_id)
        assert cut is not None
        return {
            "cues": cut.subtitle_cues,
            "version": cut.subtitle_version,
            "edited_by": cut.subtitle_edited_by,
            "edited_at": cut.subtitle_edited_at,
        }


@pytest.fixture
def captured_audit() -> Iterator[list[audit.AuditEntry]]:
    from db.audit_sink import write

    entries: list[audit.AuditEntry] = []

    async def sink(entry: audit.AuditEntry) -> None:
        entries.append(entry)

    audit.set_audit_sink(sink)
    yield entries
    audit.set_audit_sink(write)


def _user_with(client: TestClient, admin: dict[str, str], permissions: list[str]):
    return make_user(client, admin, permissions)


def test_get_cut_subtitle_permission_matrix(client: TestClient) -> None:
    admin = admin_headers(client)
    owner, owner_headers = _user_with(
        client, admin, ["mixcut:order:read", "mixcut:order:update"]
    )
    reviewer, reviewer_headers = _user_with(client, admin, ["mixcut:review"])
    _any, any_headers = _user_with(client, admin, ["mixcut:order:read:any"])
    _other, other_reviewer_headers = _user_with(client, admin, ["mixcut:review"])
    _reader, reader_headers = _user_with(client, admin, ["mixcut:order:read"])
    _nobody, nobody_headers = _user_with(client, admin, ["mixcut:asset:read"])

    _order_id, cut_id = asyncio.run(
        _insert_order_and_cut(
            owner_id=owner["id"],
            reviewer_id=reviewer["id"],
            config=_config(AUTO),
            cues=_cues(),
        )
    )
    path = f"{API}/mixcut/cuts/{cut_id}/subtitle"

    for headers in (reviewer_headers, owner_headers, any_headers):
        response = client.get(path, headers=headers)
        assert response.status_code == 200, response.text

    for headers in (other_reviewer_headers, reader_headers, nobody_headers):
        response = client.get(path, headers=headers)
        assert response.status_code == 403, response.text


def test_get_cut_subtitle_shape_and_editable(client: TestClient) -> None:
    admin = admin_headers(client)
    owner, _ = _user_with(client, admin, ["mixcut:order:read"])
    reviewer, reviewer_headers = _user_with(client, admin, ["mixcut:review"])

    order_id, cut_id = asyncio.run(
        _insert_order_and_cut(
            owner_id=owner["id"],
            reviewer_id=reviewer["id"],
            config=_config(AUTO),
            cues=_cues(),
        )
    )
    path = f"{API}/mixcut/cuts/{cut_id}/subtitle"
    response = client.get(path, headers=reviewer_headers)
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["cutId"] == cut_id
    assert data["orderId"] == order_id
    assert data["mode"] == "auto"
    assert data["editable"] is True
    assert data["version"] == 0
    assert data["editedBy"] == ""
    assert data["editedAt"] is None
    assert data["cues"] == [
        {"startSec": 0.0, "endSec": 1.5, "text": "第一句"},
        {"startSec": 1.5, "endSec": 3.0, "text": "第二句"},
    ]

    asyncio.run(_set_cut_status(cut_id, "approved"))
    approved = client.get(path, headers=reviewer_headers).json()["data"]
    assert approved["editable"] is False
    assert len(approved["cues"]) == 2

    _manual_order, manual_cut = asyncio.run(
        _insert_order_and_cut(
            owner_id=owner["id"],
            reviewer_id=reviewer["id"],
            config=_config(MANUAL),
            cues=None,
        )
    )
    manual = client.get(
        f"{API}/mixcut/cuts/{manual_cut}/subtitle", headers=reviewer_headers
    ).json()["data"]
    assert manual["mode"] == "manual"
    assert manual["cues"] == []
    assert manual["editable"] is False

    _none_order, none_cut = asyncio.run(
        _insert_order_and_cut(
            owner_id=owner["id"],
            reviewer_id=reviewer["id"],
            config=_config(None),
            cues=None,
        )
    )
    none = client.get(
        f"{API}/mixcut/cuts/{none_cut}/subtitle", headers=reviewer_headers
    ).json()["data"]
    assert none["mode"] == "none"
    assert none["cues"] == []
    assert none["editable"] is False


def test_patch_cut_subtitle_updates_text_keeps_times_and_bumps_version(
    client: TestClient,
) -> None:
    admin = admin_headers(client)
    owner, _ = _user_with(client, admin, ["mixcut:order:read"])
    reviewer, reviewer_headers = _user_with(client, admin, ["mixcut:review"])
    cues = [
        {"start": 0.25, "end": 1.75, "text": "旧一"},
        {"start": 1.75, "end": 3.5, "text": "旧二"},
    ]
    order_id, cut_id = asyncio.run(
        _insert_order_and_cut(
            owner_id=owner["id"],
            reviewer_id=reviewer["id"],
            config=_config(AUTO),
            cues=cues,
        )
    )
    path = f"{API}/mixcut/cuts/{cut_id}/subtitle"

    response = client.patch(
        path,
        json={"expectedVersion": 0, "texts": ["  新一  ", ""]},
        headers=reviewer_headers,
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["version"] == 1
    assert data["editedBy"] == reviewer["id"]
    assert data["editedAt"]
    assert data["editable"] is True
    assert data["cues"] == [
        {"startSec": 0.25, "endSec": 1.75, "text": "新一"},
        {"startSec": 1.75, "endSec": 3.5, "text": ""},
    ]

    again = client.get(path, headers=reviewer_headers).json()["data"]
    assert again["cues"] == data["cues"]
    assert again["version"] == 1
    assert again["editedBy"] == reviewer["id"]

    stored = asyncio.run(_load_cut(cut_id))
    assert stored["cues"] == [
        {"start": 0.25, "end": 1.75, "text": "新一"},
        {"start": 1.75, "end": 3.5, "text": ""},
    ]
    assert stored["version"] == 1
    assert stored["edited_by"] == reviewer["id"]
    assert stored["edited_at"] is not None

    # cues 不进入 MixcutOrderOut；MixcutRenderOut 带 kind。
    detail = client.get(f"{API}/mixcut/orders/{order_id}", headers=admin_headers(client))
    assert detail.status_code == 200, detail.text
    cut_json = detail.json()["data"]["cuts"][0]
    assert "subtitleCues" not in cut_json
    assert "cues" not in cut_json


def test_patch_cut_subtitle_accepts_owner_without_review_permission(
    client: TestClient,
) -> None:
    admin = admin_headers(client)
    owner, owner_headers = _user_with(
        client, admin, ["mixcut:order:read", "mixcut:order:update"]
    )
    reviewer, _ = _user_with(client, admin, ["mixcut:review"])
    _order_id, cut_id = asyncio.run(
        _insert_order_and_cut(
            owner_id=owner["id"],
            reviewer_id=reviewer["id"],
            config=_config(AUTO),
            cues=_cues(),
        )
    )

    response = client.patch(
        f"{API}/mixcut/cuts/{cut_id}/subtitle",
        json={"expectedVersion": 0, "texts": ["改一", "改二"]},
        headers=owner_headers,
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["version"] == 1
    assert data["editedBy"] == owner["id"]


def test_patch_cut_subtitle_rejects_stale_version(client: TestClient) -> None:
    admin = admin_headers(client)
    owner, _ = _user_with(client, admin, ["mixcut:order:read"])
    reviewer, reviewer_headers = _user_with(client, admin, ["mixcut:review"])
    _order_id, cut_id = asyncio.run(
        _insert_order_and_cut(
            owner_id=owner["id"],
            reviewer_id=reviewer["id"],
            config=_config(AUTO),
            cues=_cues(),
            version=2,
        )
    )

    response = client.patch(
        f"{API}/mixcut/cuts/{cut_id}/subtitle",
        json={"expectedVersion": 1, "texts": ["改一", "改二"]},
        headers=reviewer_headers,
    )
    assert response.status_code == 409, response.text
    body = response.json()
    assert body["code"] == STATE_CODE
    assert "刷新" in body["details"]["reason"]
    stored = asyncio.run(_load_cut(cut_id))
    assert stored["version"] == 2
    assert [cue["text"] for cue in stored["cues"]] == ["第一句", "第二句"]


def test_patch_cut_subtitle_rejects_length_mismatch(client: TestClient) -> None:
    admin = admin_headers(client)
    owner, _ = _user_with(client, admin, ["mixcut:order:read"])
    reviewer, reviewer_headers = _user_with(client, admin, ["mixcut:review"])
    _order_id, cut_id = asyncio.run(
        _insert_order_and_cut(
            owner_id=owner["id"],
            reviewer_id=reviewer["id"],
            config=_config(AUTO),
            cues=_cues(),
        )
    )

    response = client.patch(
        f"{API}/mixcut/cuts/{cut_id}/subtitle",
        json={"expectedVersion": 0, "texts": ["只有一句"]},
        headers=reviewer_headers,
    )
    assert response.status_code == 400, response.text
    assert response.json()["code"] == BadRequest.code


@pytest.mark.parametrize(
    "extra",
    [{"cues": []}, {"start": 0}, {"end": 1}],
)
def test_patch_cut_subtitle_rejects_unknown_fields(
    client: TestClient, extra: dict
) -> None:
    admin = admin_headers(client)
    owner, _ = _user_with(client, admin, ["mixcut:order:read"])
    reviewer, reviewer_headers = _user_with(client, admin, ["mixcut:review"])
    _order_id, cut_id = asyncio.run(
        _insert_order_and_cut(
            owner_id=owner["id"],
            reviewer_id=reviewer["id"],
            config=_config(AUTO),
            cues=_cues(),
        )
    )

    response = client.patch(
        f"{API}/mixcut/cuts/{cut_id}/subtitle",
        json={"expectedVersion": 0, "texts": ["一", "二"], **extra},
        headers=reviewer_headers,
    )
    assert response.status_code == 422, response.text


def test_patch_cut_subtitle_rejects_too_long_text(client: TestClient) -> None:
    admin = admin_headers(client)
    owner, _ = _user_with(client, admin, ["mixcut:order:read"])
    reviewer, reviewer_headers = _user_with(client, admin, ["mixcut:review"])
    _order_id, cut_id = asyncio.run(
        _insert_order_and_cut(
            owner_id=owner["id"],
            reviewer_id=reviewer["id"],
            config=_config(AUTO),
            cues=[{"start": 0.0, "end": 1.0, "text": "旧"}],
        )
    )

    response = client.patch(
        f"{API}/mixcut/cuts/{cut_id}/subtitle",
        json={"expectedVersion": 0, "texts": ["字" * 201]},
        headers=reviewer_headers,
    )
    assert response.status_code == 422, response.text


@pytest.mark.parametrize(
    "status", ["queued", "rendering", "approved", "discarded", "failed"]
)
def test_patch_cut_subtitle_rejects_non_pending_status(
    client: TestClient, status: str
) -> None:
    admin = admin_headers(client)
    owner, _ = _user_with(client, admin, ["mixcut:order:read"])
    reviewer, reviewer_headers = _user_with(client, admin, ["mixcut:review"])
    _order_id, cut_id = asyncio.run(
        _insert_order_and_cut(
            owner_id=owner["id"],
            reviewer_id=reviewer["id"],
            config=_config(AUTO),
            cut_status=status,
            cues=_cues(),
        )
    )

    response = client.patch(
        f"{API}/mixcut/cuts/{cut_id}/subtitle",
        json={"expectedVersion": 0, "texts": ["改一", "改二"]},
        headers=reviewer_headers,
    )
    assert response.status_code == 409, response.text
    assert response.json()["code"] == STATE_CODE
    assert "待审" in response.json()["details"]["reason"]


@pytest.mark.parametrize("subtitle", [MANUAL, AUTO])
def test_patch_cut_subtitle_rejects_manual_or_legacy_without_cues(
    client: TestClient, subtitle: dict
) -> None:
    admin = admin_headers(client)
    owner, _ = _user_with(client, admin, ["mixcut:order:read"])
    reviewer, reviewer_headers = _user_with(client, admin, ["mixcut:review"])
    _order_id, cut_id = asyncio.run(
        _insert_order_and_cut(
            owner_id=owner["id"],
            reviewer_id=reviewer["id"],
            config=_config(subtitle),
            cues=None,
        )
    )

    response = client.patch(
        f"{API}/mixcut/cuts/{cut_id}/subtitle",
        json={"expectedVersion": 0, "texts": []},
        headers=reviewer_headers,
    )
    assert response.status_code == 409, response.text
    assert response.json()["code"] == STATE_CODE
    assert "识别文本" in response.json()["details"]["reason"]


def test_patch_cut_subtitle_forbids_unassigned_reviewer_and_reader(
    client: TestClient,
) -> None:
    admin = admin_headers(client)
    owner, _ = _user_with(client, admin, ["mixcut:order:read"])
    reviewer, _ = _user_with(client, admin, ["mixcut:review"])
    _other, other_reviewer_headers = _user_with(client, admin, ["mixcut:review"])
    _reader, reader_headers = _user_with(client, admin, ["mixcut:order:read"])
    _order_id, cut_id = asyncio.run(
        _insert_order_and_cut(
            owner_id=owner["id"],
            reviewer_id=reviewer["id"],
            config=_config(AUTO),
            cues=_cues(),
        )
    )

    for headers in (other_reviewer_headers, reader_headers):
        response = client.patch(
            f"{API}/mixcut/cuts/{cut_id}/subtitle",
            json={"expectedVersion": 0, "texts": ["改一", "改二"]},
            headers=headers,
        )
        assert response.status_code == 403, response.text


def test_patch_cut_subtitle_writes_audit(
    client: TestClient, captured_audit: list[audit.AuditEntry]
) -> None:
    admin = admin_headers(client)
    owner, _ = _user_with(client, admin, ["mixcut:order:read"])
    reviewer, reviewer_headers = _user_with(client, admin, ["mixcut:review"])
    order_id, cut_id = asyncio.run(
        _insert_order_and_cut(
            owner_id=owner["id"],
            reviewer_id=reviewer["id"],
            config=_config(AUTO),
            cues=_cues(),
        )
    )

    response = client.patch(
        f"{API}/mixcut/cuts/{cut_id}/subtitle",
        json={"expectedVersion": 0, "texts": ["第一句", "改过的第二句"]},
        headers=reviewer_headers,
    )
    assert response.status_code == 200, response.text
    entries = [entry for entry in captured_audit if entry.action == "mixcut.subtitle.edit"]
    assert len(entries) == 1
    entry = entries[0]
    assert entry.actor_id == reviewer["id"]
    assert entry.target_type == "mixcut_cut"
    assert entry.target_id == cut_id
    assert entry.detail == {"orderId": order_id, "version": 1, "changed": 1}


@pytest.mark.parametrize(
    "dirty",
    [
        [{"text": "缺 start 和 end"}],
        [{"start": 0.0, "text": "缺 end"}],
        [{"start": "bad", "end": 1.5, "text": "start 非法"}],
        [{"start": 0.0, "end": 0.0, "text": "end <= start"}],
        [{"start": 0.0, "end": 1.5, "text": "好句"}, {"text": "缺时间"}],
        "not-a-list",
        5,
        True,
        1.5,
    ],
)
def test_patch_cut_subtitle_rejects_dirty_cues_json_without_500(
    client: TestClient, dirty: object
) -> None:
    """脏 subtitle_cues JSON（缺键/非法值/非数组）PATCH 返回 409 而不是 500。"""
    admin = admin_headers(client)
    owner, _ = _user_with(client, admin, ["mixcut:order:read"])
    reviewer, reviewer_headers = _user_with(client, admin, ["mixcut:review"])
    _order_id, cut_id = asyncio.run(
        _insert_order_and_cut(
            owner_id=owner["id"],
            reviewer_id=reviewer["id"],
            config=_config(AUTO),
            cues=dirty,  # type: ignore[arg-type]
        )
    )

    response = client.patch(
        f"{API}/mixcut/cuts/{cut_id}/subtitle",
        json={"expectedVersion": 0, "texts": ["改一"]},
        headers=reviewer_headers,
    )
    assert response.status_code == 409, response.text
    body = response.json()
    assert body["code"] == STATE_CODE
    assert "数据异常" in body["details"]["reason"]
    assert "刷新" in body["details"]["reason"]
    stored = asyncio.run(_load_cut(cut_id))
    assert stored["cues"] == dirty
    assert stored["version"] == 0

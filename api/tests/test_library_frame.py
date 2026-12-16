"""资产库视频截帧端点：`GET /library/assets/{id}/frame?timeSec=`。

模板封装的「截帧换元素」与模板库帧源预览共用这一条界面：只读可读资产，
只收视频，返回 JPEG，并按时间点做范围与权限校验。
"""

from __future__ import annotations

from typing import Any

from auth_support import admin_headers, suffix
from fastapi.testclient import TestClient
from httpx import Response
from library_support import LIB_RW, make_user, upload_image
from tests_template_helpers import upload, upload_shared, video_bytes

API = "/api/v1"


def _frame(
    client: TestClient,
    headers: dict[str, str],
    asset_id: str,
    time_sec: float = 1.0,
) -> Response:
    return client.get(
        f"{API}/library/assets/{asset_id}/frame",
        params={"timeSec": time_sec},
        headers=headers,
    )


def _video(client: TestClient, headers: dict[str, str], *, shared: bool = False) -> dict[str, Any]:
    content = video_bytes(2, audio=False)
    name = f"clip-{suffix()}.mp4"
    if shared:
        return upload_shared(client, name, "source", content, headers=headers)
    return upload(client, name, "source", content, headers=headers)


def test_owner_gets_jpeg_frame_with_cache_headers(client: TestClient) -> None:
    admin = admin_headers(client)
    _, owner_h = make_user(client, admin, LIB_RW)
    video = _video(client, owner_h)

    response = _frame(client, owner_h, video["id"], 1.0)

    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("image/jpeg")
    assert "private" in response.headers["cache-control"]
    assert "max-age=300" in response.headers["cache-control"]
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.content.startswith(b"\xff\xd8")


def test_shared_video_is_readable_by_another_user(client: TestClient) -> None:
    admin = admin_headers(client)
    _, owner_h = make_user(client, admin, LIB_RW)
    _, other_h = make_user(client, admin, LIB_RW)
    video = _video(client, owner_h, shared=True)

    response = _frame(client, other_h, video["id"], 1.0)

    assert response.status_code == 200, response.text
    assert response.content.startswith(b"\xff\xd8")


def test_private_video_is_not_readable_by_another_user(client: TestClient) -> None:
    admin = admin_headers(client)
    _, owner_h = make_user(client, admin, LIB_RW)
    _, other_h = make_user(client, admin, LIB_RW)
    video = _video(client, owner_h)

    denied = _frame(client, other_h, video["id"], 1.0)

    assert denied.status_code == 404, denied.text


def test_non_video_asset_is_rejected(client: TestClient) -> None:
    admin = admin_headers(client)
    _, owner_h = make_user(client, admin, LIB_RW)
    image = upload_image(client, API, owner_h, color="skyblue")

    response = _frame(client, owner_h, image["id"], 0.0)

    assert response.status_code == 400, response.text
    assert "只有视频" in response.json()["message"]


def test_time_out_of_range_is_rejected(client: TestClient) -> None:
    admin = admin_headers(client)
    _, owner_h = make_user(client, admin, LIB_RW)
    video = _video(client, owner_h)

    response = _frame(client, owner_h, video["id"], 10.0)

    assert response.status_code == 400, response.text
    assert "超出视频时长" in response.json()["message"]


def test_negative_time_sec_is_422(client: TestClient) -> None:
    admin = admin_headers(client)
    _, owner_h = make_user(client, admin, LIB_RW)
    video = _video(client, owner_h)

    response = _frame(client, owner_h, video["id"], -1.0)

    assert response.status_code == 422, response.text


def test_trashed_video_is_not_served(client: TestClient) -> None:
    admin = admin_headers(client)
    _, owner_h = make_user(client, admin, LIB_RW)
    video = _video(client, owner_h)
    deleted = client.delete(f"{API}/library/assets/{video['id']}", headers=owner_h)
    assert deleted.status_code == 200, deleted.text

    response = _frame(client, owner_h, video["id"], 1.0)

    assert response.status_code == 404, response.text


def test_missing_asset_is_404(client: TestClient) -> None:
    admin = admin_headers(client)
    _, owner_h = make_user(client, admin, LIB_RW)

    missing = _frame(client, owner_h, "asset-does-not-exist", 0.0)

    assert missing.status_code == 404, missing.text

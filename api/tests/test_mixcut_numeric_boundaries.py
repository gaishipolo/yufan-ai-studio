"""混剪数值边界矩阵（T4，外加 T4b 的 Infinity 最小修补）。

范围 = 现有请求模型里的数值字段（不做帧级打点，用户 2026-12-14 决策）：
- 段字段：`clipDurationSec`(gt=0，**无上限**；T4b 已加 `allow_inf_nan=False`) /
  `speed`(0.5–2) / `volume`(0–2)；
- 工单级：`cutCount`(1–50)、`limits.cutMaxDurationSec`(gt=0, ≤3600)、
  `music.volume`(0–1)、`subtitle.content`(UTF-8 ≤200,000 字节)、
  `segments`(1–20)；
- 素材入库：`libraryAssetIds`(1–200)。

断言口径：
- 负数 / 零 / 越界 / NaN / Infinity → 422，且 `details[].field` 指向出问题的字段；
- 边界值（0.5 / 2 / 0 / 1 / 运维全局上限 …）必须被接受；
- 超大值（1e6 / 1e12 / 1e308）只做**现状记录**（characterization）：产品上限仍未批准，
  不补 `le=`；`Infinity` 已在 T4b 按授权补 `allow_inf_nan=False`（422 且不落单），
  回退该参数时 `test_clip_duration_infinity_is_422` 会变红。实测结论写在实施报告里。
"""

from __future__ import annotations

import asyncio
import json
import uuid
from typing import Any

import pytest
from auth_support import admin_headers
from fastapi.testclient import TestClient
from library_support import insert_asset
from sqlalchemy import func, select

API = "/api/v1"
SHORTAGE_CODE = 40995  # MixcutInsufficientAssets：409 * 100 + 9 * 10 + 5


def _suffix() -> str:
    return uuid.uuid4().hex[:8]


def _video(duration: float | None = 1.0) -> str:
    """素材库视频行。`duration=None` 用于「原片时长未知」的探测分支。"""
    return insert_asset(
        name=f"numeric-{_suffix()}.mp4",
        kind="video",
        mime_type="video/mp4",
        owner_id="u_001",
        state="active",
        visibility="personal",
        size_bytes=1024,
        duration=duration,
        width=64,
        height=64,
        has_audio=False,
    )


def _audio() -> str:
    return insert_asset(
        name=f"numeric-bgm-{_suffix()}.mp3",
        kind="audio",
        mime_type="audio/mpeg",
        owner_id="u_001",
        state="active",
        visibility="personal",
        size_bytes=1024,
        duration=3.0,
    )


def _product(client: TestClient, headers: dict[str, str]) -> str:
    response = client.post(
        f"{API}/mixcut/products",
        json={"name": f"数值边界-{_suffix()}", "sortOrder": 0},
        headers=headers,
    )
    assert response.status_code == 201, response.text
    return str(response.json()["data"]["id"])


def _add(
    client: TestClient,
    headers: dict[str, str],
    library_ids: list[str],
    *,
    product_id: str,
) -> None:
    response = client.post(
        f"{API}/mixcut/assets",
        json={
            "libraryAssetIds": library_ids,
            "categoryId": "cat_front",
            "productId": product_id,
        },
        headers=headers,
    )
    assert response.status_code == 201, response.text


def _prepare(client: TestClient, headers: dict[str, str], *, duration: float | None = 1.0) -> str:
    product_id = _product(client, headers)
    _add(client, headers, [_video(duration)], product_id=product_id)
    return product_id


def _segment(*, key: str = "s1", **overrides: Any) -> dict[str, Any]:
    segment: dict[str, Any] = {"key": key, "categoryId": "cat_front", "tagIds": []}
    segment.update(overrides)
    return segment


def _payload(
    product_id: str,
    *,
    segment: dict[str, Any] | None = None,
    segments: list[dict[str, Any]] | None = None,
    limits: dict[str, Any] | None = None,
    music: dict[str, Any] | None = None,
    subtitle: dict[str, Any] | None = None,
    cut_count: int = 1,
) -> dict[str, Any]:
    config: dict[str, Any] = {
        "segments": segments if segments is not None else [segment or _segment()]
    }
    if limits is not None:
        config["limits"] = limits
    if music is not None:
        config["music"] = music
    if subtitle is not None:
        config["subtitle"] = subtitle
    return {"productId": product_id, "cutCount": cut_count, "config": config}


def _post_order(client: TestClient, headers: dict[str, str], payload: dict[str, Any]) -> Any:
    """原始 JSON 发送：httpx 的 `json=` 会用 allow_nan=False 编码，发不出 NaN/Infinity。

    服务端 `json.loads` 默认接受这两个字面量，先探测服务端真实反应再决定口径。
    """
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    return client.post(
        f"{API}/mixcut/orders",
        content=body,
        headers={**headers, "Content-Type": "application/json"},
    )


def _assert_422(response: Any, field_fragment: str) -> None:
    assert response.status_code == 422, response.text
    fields = [item["field"] for item in response.json().get("details", [])]
    assert any(field_fragment in field for field in fields), (field_fragment, fields)


# --------------------------------------------------------------------------- #
# 段字段：负数 / 零 / 越界 → 422
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("clipDurationSec", -1),
        ("clipDurationSec", 0),
        ("clipDurationSec", float("nan")),
        ("speed", -0.1),
        ("speed", 0.0),
        ("speed", 0.49),
        ("speed", 2.01),
        ("speed", float("inf")),
        ("volume", -0.1),
        ("volume", 2.01),
        ("volume", float("inf")),
    ],
)
def test_segment_numeric_out_of_range_is_422(
    client: TestClient, field: str, value: float
) -> None:
    admin = admin_headers(client)
    product_id = _prepare(client, admin)

    response = _post_order(
        client, admin, _payload(product_id, segment=_segment(**{field: value}))
    )
    _assert_422(response, f"segments.0.{field}")


@pytest.mark.parametrize(
    ("kind", "value", "field"),
    [
        ("music", -0.1, "music.volume"),
        ("music", 1.1, "music.volume"),
        ("limits", -1, "limits.cutMaxDurationSec"),
        ("limits", 0, "limits.cutMaxDurationSec"),
        ("limits", 3601, "limits.cutMaxDurationSec"),
        ("limits", 1e308, "limits.cutMaxDurationSec"),
        ("limits", float("inf"), "limits.cutMaxDurationSec"),
    ],
)
def test_order_level_numeric_out_of_range_is_422(
    client: TestClient, kind: str, value: float, field: str
) -> None:
    admin = admin_headers(client)
    product_id = _prepare(client, admin)
    if kind == "music":
        payload = _payload(
            product_id,
            # 结构校验先于「配乐素材存在」校验；假 id 足够测 422。
            music={"assetId": "a_missing", "volume": value},
        )
    else:
        payload = _payload(product_id, limits={"cutMaxDurationSec": value})

    _assert_422(_post_order(client, admin, payload), field)


@pytest.mark.parametrize("cut_count", [-1, 0, 51])
def test_cut_count_out_of_range_is_422(client: TestClient, cut_count: int) -> None:
    admin = admin_headers(client)
    product_id = _prepare(client, admin)

    response = _post_order(client, admin, _payload(product_id, cut_count=cut_count))
    _assert_422(response, "cutCount")


def test_cut_count_upper_bound_passes_schema(client: TestClient) -> None:
    """`cutCount=50` 是合法上界：过了 Pydantic，因素材不足停在业务 409（不是 422）。"""
    admin = admin_headers(client)
    product_id = _prepare(client, admin)

    response = _post_order(client, admin, _payload(product_id, cut_count=50))
    assert response.status_code == 409, response.text
    assert response.json()["code"] == SHORTAGE_CODE, response.text


# --------------------------------------------------------------------------- #
# 列表长度：segments / libraryAssetIds
# --------------------------------------------------------------------------- #


def test_segments_empty_is_422(client: TestClient) -> None:
    admin = admin_headers(client)
    product_id = _prepare(client, admin)

    response = _post_order(client, admin, _payload(product_id, segments=[]))
    _assert_422(response, "segments")


def test_segments_over_limit_is_422(client: TestClient) -> None:
    admin = admin_headers(client)
    product_id = _prepare(client, admin)
    segments = [_segment(key=f"s{index}") for index in range(21)]

    response = _post_order(client, admin, _payload(product_id, segments=segments))
    _assert_422(response, "segments")


def test_segments_at_limit_is_accepted(client: TestClient) -> None:
    """`segments` 上界 20 可被接受：一条成片 20 段，每段各选一条不同原片。"""
    admin = admin_headers(client)
    product_id = _product(client, admin)
    # 一条成片里同一原片只出现一次 → 20 段需要 20 条不同原片。
    _add(client, admin, [_video() for _ in range(20)], product_id=product_id)
    segments = [_segment(key=f"s{index}") for index in range(20)]

    response = _post_order(client, admin, _payload(product_id, segments=segments))
    assert response.status_code == 201, response.text
    assert len(response.json()["data"]["cuts"][0]["picks"]) == 20


@pytest.mark.parametrize("count", [0, 201])
def test_library_asset_ids_length_out_of_range_is_422(
    client: TestClient, count: int
) -> None:
    admin = admin_headers(client)
    product_id = _product(client, admin)
    ids = [f"lib_{index:04d}" for index in range(count)]

    response = client.post(
        f"{API}/mixcut/assets",
        json={
            "libraryAssetIds": ids,
            "categoryId": "cat_front",
            "productId": product_id,
        },
        headers=admin,
    )
    _assert_422(response, "libraryAssetIds")


def test_library_asset_ids_single_item_is_accepted(client: TestClient) -> None:
    admin = admin_headers(client)
    product_id = _product(client, admin)
    response = client.post(
        f"{API}/mixcut/assets",
        json={
            "libraryAssetIds": [_video()],
            "categoryId": "cat_front",
            "productId": product_id,
        },
        headers=admin,
    )
    assert response.status_code == 201, response.text


# --------------------------------------------------------------------------- #
# 字幕：UTF-8 字节上限 200,000
# --------------------------------------------------------------------------- #


def test_subtitle_utf8_byte_limit(client: TestClient) -> None:
    admin = admin_headers(client)
    product_id = _prepare(client, admin)

    too_big_ascii = _post_order(
        client,
        admin,
        _payload(product_id, subtitle={"format": "text", "content": "a" * 200_001}),
    )
    _assert_422(too_big_ascii, "subtitle.content")

    # 中文 3 字节/字：66,667 字 = 200,001 字节，字符数没超 max_length 但字节超限。
    too_big_cjk = _post_order(
        client,
        admin,
        _payload(product_id, subtitle={"format": "text", "content": "汉" * 66_667}),
    )
    _assert_422(too_big_cjk, "subtitle.content")

    exact_limit = _post_order(
        client,
        admin,
        _payload(
            product_id,
            subtitle={"format": "text", "content": "汉" * 66_666 + "aa"},
        ),
    )
    assert exact_limit.status_code == 201, exact_limit.text


# --------------------------------------------------------------------------- #
# 边界值必须被接受
# --------------------------------------------------------------------------- #


def test_boundary_values_are_accepted(client: TestClient) -> None:
    admin = admin_headers(client)
    product_id = _prepare(client, admin)
    audio_id = _audio()
    # 成片时长上限是「只能收紧」的双层闸：schema 允许到 3600，业务再卡运维全局值。
    from modules.mixcut.scope_config import get_scope_limits

    global_limit = float(get_scope_limits().cut_max_duration_sec)

    low = _post_order(
        client,
        admin,
        _payload(
            product_id,
            segment=_segment(clipDurationSec=0.1, speed=0.5, volume=0),
            limits={"assetMaxUsesPerOrder": 1, "cutMaxDurationSec": 1},
            music={"assetId": audio_id, "volume": 0, "name": "bgm"},
        ),
    )
    assert low.status_code == 201, low.text

    high = _post_order(
        client,
        admin,
        _payload(
            product_id,
            segment=_segment(clipDurationSec=1.0, speed=2.0, volume=2),
            limits={"assetMaxUsesPerOrder": 1, "cutMaxDurationSec": global_limit},
            music={"assetId": audio_id, "volume": 1, "name": "bgm"},
        ),
    )
    assert high.status_code == 201, high.text
    picks = high.json()["data"]["cuts"][0]["picks"]
    assert picks[0]["durationSec"] == pytest.approx(0.5), "1s 原片 2× 速 = 0.5s"


def test_cut_max_duration_above_global_is_business_400_not_422(
    client: TestClient,
) -> None:
    """schema 上界（3600）与业务护栏（运维全局 90s）是两道独立的闸。

    `cutMaxDurationSec=3600` 过了 Pydantic，却超过运维全局上限 → 400（BadRequest）。
    这不是缺陷：`_check_cut_max_duration` 刻意报错而不是静默收紧。
    """
    admin = admin_headers(client)
    product_id = _prepare(client, admin)

    response = _post_order(
        client,
        admin,
        _payload(product_id, limits={"cutMaxDurationSec": 3600}),
    )
    assert response.status_code == 400, response.text
    details = response.json()["details"]
    assert details["cutMaxDurationSec"] == 3600.0
    assert details["globalCutMaxDurationSec"] < 3600


# --------------------------------------------------------------------------- #
# 超大值 / Infinity 探测（只记录现状，不改产品上限）
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize("clip", [1e6, 1e12, 1e308])
def test_huge_clip_is_clamped_by_known_source_duration(
    client: TestClient, clip: float
) -> None:
    """原片时长已知（1s）时 `min(clip, total)` 夹取：超大 clip 不放大渲染。

    现状（实测）：201 接受，config 原样保存 clip 值，picks.durationSec=1.0。
    """
    admin = admin_headers(client)
    product_id = _prepare(client, admin)

    response = _post_order(
        client, admin, _payload(product_id, segment=_segment(clipDurationSec=clip))
    )
    assert response.status_code == 201, response.text
    data = response.json()["data"]
    assert data["config"]["segments"][0]["clipDurationSec"] == clip
    assert data["cuts"][0]["picks"][0]["durationSec"] == pytest.approx(1.0)


def test_huge_clip_with_unknown_duration_stops_at_shortage(client: TestClient) -> None:
    """原片时长未知时 `source=clip`，但选材先按单段时长上限过滤 → 409 素材不足。

    现状（实测）：不会把 1e12 写进 picks；停在业务 409（40995）。
    """
    admin = admin_headers(client)
    product_id = _prepare(client, admin, duration=None)

    response = _post_order(
        client, admin, _payload(product_id, segment=_segment(clipDurationSec=1e12))
    )
    assert response.status_code == 409, response.text
    assert response.json()["code"] == SHORTAGE_CODE, response.text


@pytest.mark.parametrize("value", [float("inf"), float("-inf")])
def test_clip_duration_infinity_is_422(client: TestClient, value: float) -> None:
    """`clipDurationSec` 不接受非有限值（T4b 最小修补的回归锚点）。

    修复前（实测 2026-12-14）：Infinity 穿过 `gt=0` → 工单 201 创建、DB 存 Infinity、
    回显被序列化成 null。修复后：422 且**不落单**。回退 `allow_inf_nan=False`
    这条用例会重新变红。
    """
    admin = admin_headers(client)
    product_id = _prepare(client, admin)

    response = _post_order(
        client,
        admin,
        _payload(product_id, segment=_segment(clipDurationSec=value)),
    )
    _assert_422(response, "segments.0.clipDurationSec")

    from db.session import get_session_factory
    from modules.mixcut.models import MixcutOrder

    async def count_orders() -> int:
        async with get_session_factory()() as session:
            return int(
                await session.scalar(
                    select(func.count())
                    .select_from(MixcutOrder)
                    .where(MixcutOrder.product_id == product_id)
                )
                or 0
            )

    assert asyncio.run(count_orders()) == 0, "422 之后不允许有工单落库"


def test_clip_duration_nan_is_422(client: TestClient) -> None:
    """NaN 与任何数比较都不成立：`gt=0` 直接 422（不会进业务层）。"""
    admin = admin_headers(client)
    product_id = _prepare(client, admin)

    response = _post_order(
        client,
        admin,
        _payload(product_id, segment=_segment(clipDurationSec=float("nan"))),
    )
    _assert_422(response, "segments.0.clipDurationSec")

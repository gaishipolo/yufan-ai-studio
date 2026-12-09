"""估算接口的时长区间：片段是完整原片（ADR-0001），时长只能给上下界。

钉住三件事：

- 区间量的是**用进成片的长度**（`_segment_duration_sec`），不是原片长度 ——
  设了片段时长后按片段时长算，设了之后长原片也照样可选；
- 超过单段上限的素材选不上，就不该出现在区间里；
- 估出来的区间必须罩住实际选出来的每一条 pick —— 两条口径一旦分叉就会红。
"""

from __future__ import annotations

import uuid

import pytest
from auth_support import admin_headers
from fastapi.testclient import TestClient
from library_support import insert_asset

from modules.mixcut import scope_config as sc

API = "/api/v1"


def _suffix() -> str:
    return uuid.uuid4().hex[:8]


def _product(client: TestClient, headers: dict[str, str], label: str = "产品") -> str:
    response = client.post(
        f"{API}/mixcut/products",
        json={"name": f"{label}-{_suffix()}", "sortOrder": 0},
        headers=headers,
    )
    assert response.status_code == 201, response.text
    return str(response.json()["data"]["id"])


def _videos(durations: list[float]) -> list[str]:
    """造一批时长各不相同的原片（素材库行）。

    上传接口会探针出真实时长，这里要的是"不同的秒数"，直接造行最省事；
    引用仍然走 `POST /mixcut/assets` —— 要验的是估算口径，不是上传。
    """
    return [
        insert_asset(
            name=f"dur-{index}-{_suffix()}.mp4",
            kind="video",
            mime_type="video/mp4",
            owner_id="u_001",
            state="active",
            visibility="personal",
            size_bytes=1024,
            duration=duration,
            width=64,
            height=64,
            has_audio=True,
        )
        for index, duration in enumerate(durations)
    ]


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
            "folderId": "",
            "tagIds": [],
        },
        headers=headers,
    )
    assert response.status_code == 201, response.text


def _segment(key: str = "s1", *, clip: float | None = None) -> dict:
    segment: dict = {
        "key": key,
        "categoryId": "cat_front",
        "tagIds": [],
        "folderIds": [],
        "includeAssetIds": [],
        "excludeAssetIds": [],
    }
    if clip is not None:
        segment["clipDurationSec"] = clip
    return segment


def _order_body(
    product_id: str,
    segments: list[dict],
    *,
    cut_count: int = 1,
    limits: dict | None = None,
) -> dict:
    return {
        "productId": product_id,
        "config": {
            "segments": segments,
            "limits": limits or {"assetMaxUsesPerOrder": 1},
        },
        "cutCount": cut_count,
    }


def _estimate(
    client: TestClient,
    headers: dict[str, str],
    product_id: str,
    segments: list[dict],
    *,
    cut_count: int = 1,
    limits: dict | None = None,
) -> dict:
    response = client.post(
        f"{API}/mixcut/orders/estimate",
        json=_order_body(product_id, segments, cut_count=cut_count, limits=limits),
        headers=headers,
    )
    assert response.status_code == 200, response.text
    return response.json()["data"]


def _create(
    client: TestClient,
    headers: dict[str, str],
    product_id: str,
    segments: list[dict],
    *,
    cut_count: int = 1,
    limits: dict | None = None,
) -> dict:
    response = client.post(
        f"{API}/mixcut/orders",
        json=_order_body(product_id, segments, cut_count=cut_count, limits=limits),
        headers=headers,
    )
    assert response.status_code == 201, response.text
    return response.json()["data"]


def _picks(client: TestClient, headers: dict[str, str], order_id: str) -> list[dict]:
    response = client.get(f"{API}/mixcut/orders/{order_id}", headers=headers)
    assert response.status_code == 200, response.text
    cuts = response.json()["data"]["cuts"]
    return list(cuts[0]["picks"])


def test_estimate_reports_the_duration_range_of_the_candidates(
    client: TestClient,
) -> None:
    headers = admin_headers(client)
    product = _product(client, headers, "时长区间")
    _add(client, headers, _videos([4.0, 6.0, 10.0]), product_id=product)

    estimate = _estimate(client, headers, product, [_segment()])

    assert estimate["segments"][0]["minDurationSec"] == 4.0
    assert estimate["segments"][0]["maxDurationSec"] == 10.0
    assert estimate["minDurationSec"] == 4.0
    assert estimate["maxDurationSec"] == 10.0


def test_asset_over_the_single_limit_is_left_out_of_the_range(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """60 秒的原片过不了单段上限（30 秒），它选不上就不该抬高区间上界。

    候选数仍然算它 —— 候选是"范围里有多少"，可选是"选材时能不能用上"，
    两件事。
    """
    monkeypatch.setenv(sc.ASSET_DURATION_KEY, "30")
    headers = admin_headers(client)
    product = _product(client, headers, "超上限")
    _add(client, headers, _videos([10.0, 60.0]), product_id=product)

    estimate = _estimate(client, headers, product, [_segment()])

    assert estimate["segments"][0]["candidateCount"] == 2, "两条都是候选"
    assert estimate["segments"][0]["minDurationSec"] == 10.0
    assert estimate["segments"][0]["maxDurationSec"] == 10.0, "超上限的不参与区间"


def test_range_follows_the_clip_duration(client: TestClient) -> None:
    """设了片段时长后，区间量的是片段时长，不是原片长度。

    40 秒的原片只取 2 秒：单段上限 30 秒也该选它（`test_mixcut_duration_limits`
    钉的是同一件事），区间也该是 2 秒。
    """
    headers = admin_headers(client)
    product = _product(client, headers, "片段时长")
    _add(client, headers, _videos([4.0, 40.0]), product_id=product)

    estimate = _estimate(client, headers, product, [_segment(clip=2.0)])

    assert estimate["segments"][0]["minDurationSec"] == 2.0
    assert estimate["segments"][0]["maxDurationSec"] == 2.0


def test_clip_longer_than_the_source_is_capped_by_the_source(
    client: TestClient,
) -> None:
    headers = admin_headers(client)
    product = _product(client, headers, "片段比原片长")
    _add(client, headers, _videos([1.5, 4.0]), product_id=product)

    estimate = _estimate(client, headers, product, [_segment(clip=5.0)])

    assert estimate["segments"][0]["minDurationSec"] == 1.5
    assert estimate["segments"][0]["maxDurationSec"] == 4.0


def test_total_range_is_capped_by_the_cut_limit(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """两段各 30 秒、成片上限 45 秒：上界是 45，不是 60。

    选材时凑不出的组合不会真的渲出来，区间不能报一个渲不出来的数。
    """
    monkeypatch.setenv(sc.ASSET_DURATION_KEY, "30")
    monkeypatch.setenv(sc.CUT_DURATION_KEY, "45")
    headers = admin_headers(client)
    product = _product(client, headers, "成片上限")
    _add(client, headers, _videos([30.0, 20.0, 10.0]), product_id=product)

    estimate = _estimate(client, headers, product, [_segment("s1"), _segment("s2")])

    assert estimate["minDurationSec"] == 20.0, "下界按各段最短之和算"
    assert estimate["maxDurationSec"] == 45.0, "上界压到单条成片的时长上限"


def test_unknown_duration_asset_is_left_out_of_the_range(
    client: TestClient,
) -> None:
    """时长未知（duration 为空）的原片不参与区间 —— 它不参与算，就不猜它多长。"""
    headers = admin_headers(client)
    product = _product(client, headers, "未知时长")
    _add(client, headers, _videos([0.0, 5.0]), product_id=product)

    estimate = _estimate(client, headers, product, [_segment()])

    assert estimate["segments"][0]["minDurationSec"] == 5.0
    assert estimate["segments"][0]["maxDurationSec"] == 5.0
    assert estimate["minDurationSec"] == 5.0


def test_order_level_limit_tightens_this_order(client: TestClient) -> None:
    """工单级上限能收紧这一单：15 秒的上限把 25 秒那条候选压下去。

    片段是完整原片（ADR-0001）时，成片长度由素材决定；用户能自己拧的旋钮
    就是「这一单更短」（贴合平台要求）。
    """
    headers = admin_headers(client)
    product = _product(client, headers, "工单级上限")
    _add(client, headers, _videos([10.0, 25.0]), product_id=product)
    limits = {"assetMaxUsesPerOrder": 1, "cutMaxDurationSec": 15}

    estimate = _estimate(client, headers, product, [_segment()], limits=limits)

    assert estimate["cutMaxDurationSec"] == 15.0, "生效的上限就是这一单设的"
    assert estimate["maxDurationSec"] == 15.0, "上界按这一单的上限压"
    assert estimate["minDurationSec"] == 10.0
    assert (
        estimate["segments"][0]["maxDurationSec"] == 15.0
    ), "一段不可能比整条成片还长"

    order = _create(client, headers, product, [_segment()], limits=limits)
    picks = _picks(client, headers, order["id"])
    assert picks[0]["durationSec"] == 10.0, "25 秒那条超上限，选不上"


def test_a_segment_longer_than_the_order_limit_has_no_range(
    client: TestClient,
) -> None:
    """这一段放不进去时，区间要空着，不能是倒挂的「20s–15s」。

    两条候选都比这一单的上限长 —— 这一段根本进不了成片，时长区间无从说起。
    """
    headers = admin_headers(client)
    product = _product(client, headers, "整段超限")
    _add(client, headers, _videos([20.0, 25.0]), product_id=product)

    estimate = _estimate(
        client,
        headers,
        product,
        [_segment()],
        limits={"assetMaxUsesPerOrder": 1, "cutMaxDurationSec": 15},
    )

    assert estimate["segments"][0]["minDurationSec"] is None
    assert estimate["segments"][0]["maxDurationSec"] is None
    assert estimate["minDurationSec"] is None
    assert estimate["maxDurationSec"] is None


def test_order_level_limit_cannot_exceed_the_ops_limit(
    client: TestClient,
) -> None:
    """运维那个键是护栏，不是默认值：工单级上限只能收紧，不能放宽。

    越界要报错，别静默收紧 —— 静默收紧会让人以为自己设的更长时间生效了。
    """
    headers = admin_headers(client)
    product = _product(client, headers, "越界上限")
    _add(client, headers, _videos([10.0]), product_id=product)

    response = client.post(
        f"{API}/mixcut/orders/estimate",
        json=_order_body(
            product,
            [_segment()],
            limits={"assetMaxUsesPerOrder": 1, "cutMaxDurationSec": 120},
        ),
        headers=headers,
    )

    assert response.status_code == 400, response.text
    details = response.json()["details"]
    assert details["globalCutMaxDurationSec"] == 90.0, "运维全局上限 90 秒"
    assert "90" in details["reason"]


def test_framework_cannot_save_a_limit_over_the_global_one(
    client: TestClient,
) -> None:
    """闸只有一道：框架保存与下单共用同一个校验。

    只在下单时才报错的话，用户会存下一个根本用不了的配方。
    """
    headers = admin_headers(client)

    response = client.post(
        f"{API}/mixcut/frameworks",
        json={
            "name": "越界配方",
            "config": {
                "schemaVersion": 2,
                "segments": [
                    {"key": "s1", "categoryId": "cat_front", "tagIds": []}
                ],
                "limits": {
                    "assetMaxUsesPerOrder": 1,
                    "cutMaxDurationSec": 120,
                },
            },
        },
        headers=headers,
    )

    assert response.status_code == 400, response.text
    assert response.json()["details"]["globalCutMaxDurationSec"] == 90.0


def test_without_the_order_level_limit_it_inherits_the_ops_limit(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """不填就继承运维全局，而且改运维配置即时生效。"""
    monkeypatch.setenv(sc.CUT_DURATION_KEY, "60")
    headers = admin_headers(client)
    product = _product(client, headers, "继承全局")
    _add(client, headers, _videos([10.0, 25.0]), product_id=product)

    estimate = _estimate(client, headers, product, [_segment()])

    assert estimate["cutMaxDurationSec"] == 60.0
    assert estimate["maxDurationSec"] == 25.0, "候选最长 25 秒，没到上限"


def test_every_pick_falls_inside_the_estimated_range(client: TestClient) -> None:
    """估出来的区间必须罩住实际选出来的每一条 pick。

    这条是"口径分叉"的守卫：区间与选材一旦各说各话（估 10 秒、渲 4 秒），
    这里就会红。
    """
    headers = admin_headers(client)
    product = _product(client, headers, "选材对齐")
    _add(client, headers, _videos([4.0, 6.0, 10.0, 25.0]), product_id=product)

    for segments in ([_segment("s1"), _segment("s2")], [_segment("s1", clip=3.0)]):
        estimate = _estimate(client, headers, product, segments)
        bounds = {
            item["segmentKey"]: (item["minDurationSec"], item["maxDurationSec"])
            for item in estimate["segments"]
        }
        order = _create(client, headers, product, segments)
        picks = _picks(client, headers, order["id"])

        assert picks, "这一单要选得出材"
        total = 0.0
        for pick in picks:
            low, high = bounds[pick["segmentKey"]]
            duration = pick["durationSec"]
            assert low <= duration <= high, (
                f"{pick['segmentKey']} 选出 {duration} 秒，区间是 {low}–{high}"
            )
            total += duration
        assert estimate["minDurationSec"] <= total <= estimate["maxDurationSec"], (
            f"成片 {total} 秒，区间是 {estimate['minDurationSec']}–"
            f"{estimate['maxDurationSec']}"
        )


def test_estimate_reports_the_ops_global_limit_separately_from_the_override(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """预估要同时给「这一单的生效上限」与「运维全局上限」。

    全局 120、这一单填 60：生效值是 60，但输入框的上界必须是 120——把生效值
    当全局上界会让用户先填 60 之后再也填不到 80（单向棘轮）。
    """
    monkeypatch.setenv(sc.CUT_DURATION_KEY, "120")
    headers = admin_headers(client)
    product = _product(client, headers, "全局与生效分开")
    _add(client, headers, _videos([10.0, 25.0]), product_id=product)

    first = _estimate(
        client,
        headers,
        product,
        [_segment()],
        limits={"assetMaxUsesPerOrder": 1, "cutMaxDurationSec": 60},
    )
    assert first["cutMaxDurationSec"] == 60.0, "生效值 = min(这一单, 全局)"
    assert first["globalCutMaxDurationSec"] == 120.0, "全局值不随这一单变"

    second = _estimate(
        client,
        headers,
        product,
        [_segment()],
        limits={"assetMaxUsesPerOrder": 1, "cutMaxDurationSec": 80},
    )
    assert second["cutMaxDurationSec"] == 80.0
    assert second["globalCutMaxDurationSec"] == 120.0


def test_speed_halves_the_estimate_range_and_picks(client: TestClient) -> None:
    """2x：估算区间与 picks 时长都按输出算（ADR-0005）。"""
    headers = admin_headers(client)
    product = _product(client, headers, "倍速区间")
    _add(client, headers, _videos([4.0, 10.0]), product_id=product)
    segment = _segment()
    segment["speed"] = 2

    estimate = _estimate(client, headers, product, [segment])

    assert estimate["segments"][0]["minDurationSec"] == 2.0
    assert estimate["segments"][0]["maxDurationSec"] == 5.0
    assert estimate["minDurationSec"] == 2.0
    assert estimate["maxDurationSec"] == 5.0

    order = _create(client, headers, product, [segment])
    pick = _picks(client, headers, order["id"])[0]
    assert pick["durationSec"] in {2.0, 5.0}
    assert pick["speed"] == 2.0

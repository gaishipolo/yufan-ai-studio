"""脚本库写作参考：段落句子索引的抽取、同步与检索（任务 06）。"""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from typing import Any

import pytest
from auth_support import admin_headers, login, suffix
from fastapi.testclient import TestClient
from sqlalchemy import delete, func, select

from core.ports.yyt_metrics import (
    YytDailyPoint,
    YytVideoMetrics,
    YytVideoProfile,
    get_yyt_metrics_source,
    register_yyt_metrics_source,
    reset_yyt_metrics_source,
)
from db.session import get_session_factory
from modules.teardown.builtin import builtin_template_spec
from modules.teardown.models import (
    TeardownCreativeScript,
    TeardownItem,
    TeardownReport,
    TeardownScriptSegment,
    TeardownScriptSentence,
    TeardownScriptVideo,
    TeardownSegmentModule,
)
from modules.teardown.script_modules import extract_report_modules
from modules.teardown.script_reference import (
    extract_report_index,
    rebuild_all_script_index,
    rebuild_report_index,
)
from modules.teardown.service import TeardownService
from modules.teardown.speech_features import sentence_function

API = "/api/v1/teardown/script-reference"
SCRIPT_API = "/api/v1/teardown/creative-scripts"
ITEM_PREFIX = "slrefitem"
REPORT_PREFIX = "slrefrep"


def _metrics(
    video_id: str, cost: float, pay: float, rate_3s: float, plays: int = 1000
) -> YytVideoMetrics:
    return YytVideoMetrics(
        video_id=video_id,
        days=10,
        cost=cost,
        pay=pay,
        orders=10,
        shows=1000,
        clicks=50,
        converts=10,
        plays=plays,
        play_over=5,
        likes=1,
        comments=1,
        follows=1,
        rate_2s=rate_3s + 5.0,
        rate_3s=rate_3s,
        rate_5s=rate_3s - 8.0,
        rate_10s=rate_3s - 15.0,
    )


class _FakeSource:
    def __init__(self) -> None:
        self.metrics: dict[str, YytVideoMetrics] = {}

    async def aggregate_videos(
        self, *, video_ids: list[str], start_date: str, end_date: str
    ) -> dict[str, YytVideoMetrics]:
        wanted = set(video_ids)
        return {k: v for k, v in self.metrics.items() if k in wanted}

    async def get_profiles(self, *, video_ids: list[str]) -> dict[str, YytVideoProfile]:
        return {}

    async def get_daily_series(
        self, *, video_ids: list[str], start_date: str, end_date: str
    ) -> dict[str, list[YytDailyPoint]]:
        return {}


@pytest.fixture()
def fake_yyt() -> Iterator[_FakeSource]:
    src = _FakeSource()
    try:
        original = get_yyt_metrics_source()
    except Exception:  # noqa: BLE001 - 未装配时没有可还原的实现
        original = None
    reset_yyt_metrics_source()
    register_yyt_metrics_source(src)
    try:
        yield src
    finally:
        reset_yyt_metrics_source()
        if original is not None:
            register_yyt_metrics_source(original)


def _result(
    *,
    segments: list[dict[str, Any]],
    shots: list[dict[str, Any]],
    tags: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    return {
        "transcript_language": "zh",
        "translated": True,
        "transcript_segments": [],
        "shots": shots,
        "structure_segments": segments,
        "video_fields": [],
        "video_tags": tags or [],
        "warnings": [],
    }


def _shot(
    index: int,
    shot_id: str,
    segment_index: int,
    transcript: str,
    functions: list[str] | None = None,
) -> dict[str, Any]:
    return {
        "index": index,
        "shot_id": shot_id,
        "segment_index": segment_index,
        "start_sec": float(index - 1),
        "end_sec": float(index),
        "transcript_zh": transcript,
        "function_tags": [{"tag_id": f"f{i}", "name": n} for i, n in enumerate(functions or [])],
    }


def _seed(
    item_id: str,
    report_id: str,
    result: dict[str, Any],
    *,
    yyt_video_id: str = "",
    title: str = "参考视频",
) -> None:
    async def run() -> None:
        async with get_session_factory()() as session:
            session.add(
                TeardownItem(id=item_id, title=title, yyt_video_id=yyt_video_id)
            )
            session.add(
                TeardownReport(
                    id=report_id,
                    item_id=item_id,
                    template_id="builtin",
                    template_revision=1,
                    template_name="参考图式创意拆解",
                    template_snapshot=builtin_template_spec(),
                    status="succeeded",
                    result=result,
                )
            )
            await rebuild_report_index(
                session, report_id=report_id, item_id=item_id, result=result
            )
            await session.commit()

    asyncio.run(run())


def _wipe_item(item_id: str) -> None:
    async def run() -> None:
        async with get_session_factory()() as session:
            for table in (
                TeardownScriptSegment,
                TeardownScriptSentence,
                TeardownSegmentModule,
            ):
                await session.execute(delete(table).where(table.item_id == item_id))
            await session.execute(delete(TeardownReport).where(TeardownReport.item_id == item_id))
            await session.execute(delete(TeardownItem).where(TeardownItem.id == item_id))
            await session.commit()

    asyncio.run(run())


@pytest.fixture()
def clean_index() -> Iterator[None]:
    async def wipe() -> None:
        async with get_session_factory()() as session:
            item_ids = (
                await session.scalars(
                    select(TeardownItem.id).where(TeardownItem.id.like(ITEM_PREFIX + "%"))
                )
            ).all()
            for table in (
                TeardownScriptSegment,
                TeardownScriptSentence,
                TeardownSegmentModule,
            ):
                await session.execute(
                    delete(table).where(table.item_id.like(ITEM_PREFIX + "%"))
                )
            await session.execute(
                delete(TeardownReport).where(TeardownReport.item_id.like(ITEM_PREFIX + "%"))
            )
            if item_ids:
                await session.execute(
                    delete(TeardownItem).where(TeardownItem.id.in_(list(item_ids)))
                )
            await session.commit()

    asyncio.run(wipe())
    try:
        yield
    finally:
        asyncio.run(wipe())


def _make_script(
    client: TestClient, headers: dict[str, str], shots: list[dict[str, Any]]
) -> str:
    resp = client.post(
        SCRIPT_API,
        json={"title": "对照脚本-" + suffix(), "body": {"shots": shots}},
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    return str(resp.json()["data"]["id"])


def _wipe_scripts(script_ids: list[str]) -> None:
    async def run() -> None:
        async with get_session_factory()() as session:
            if script_ids:
                await session.execute(
                    delete(TeardownScriptVideo).where(
                        TeardownScriptVideo.script_id.in_(script_ids)
                    )
                )
                await session.execute(
                    delete(TeardownCreativeScript).where(
                        TeardownCreativeScript.id.in_(script_ids)
                    )
                )
                await session.commit()

    asyncio.run(run())


def _user_headers(client: TestClient, admin: dict[str, str], perms: list[str]) -> dict[str, str]:
    code = "slrefrole" + suffix()
    role = client.post(
        "/api/v1/identity/roles",
        json={"code": code, "name": code, "permissions": perms},
        headers=admin,
    )
    assert role.status_code == 201, role.text
    role_id = role.json()["data"]["id"]
    created = client.post(
        "/api/v1/identity/users",
        json={
            "username": code,
            "password": "pass-12345",
            "displayName": code,
            "roleIds": [role_id],
        },
        headers=admin,
    )
    assert created.status_code == 201, created.text
    return login(client, code, "pass-12345")


def test_extract_report_index_segments_sentences_and_features() -> None:
    result = _result(
        segments=[
            {"index": 0, "label": "痛点共情", "stage": "opening", "start_sec": 0, "end_sec": 3},
            {"index": 1, "label": "价格福利", "stage": "ending", "start_sec": 3, "end_sec": 10},
        ],
        shots=[
            _shot(1, "sh-a", 0, "喂完奶胸型回不去？真的绝了！", ["痛点"]),
            _shot(2, "sh-b", 1, "到手价只要99元。赶紧下单吧。", ["价格", "引导"]),
        ],
        tags=[
            {"group_name": "手法·开头", "tags": [{"tag_id": "x", "name": "悬念"}]},
            {"group_name": "手法·中段", "tags": [{"tag_id": "y", "name": "实测"}]},
            {"group_name": "创意形式", "tags": [{"tag_id": "z", "name": "口播"}]},
        ],
    )
    segments, sentences = extract_report_index(result, report_id="r1", item_id="i1")
    assert [
        (s["segment_index"], s["label"], s["stage"], s["shot_count"]) for s in segments
    ] == [(0, "痛点共情", "opening", 1), (1, "价格福利", "ending", 1)]
    assert [s["text"] for s in sentences] == [
        "喂完奶胸型回不去？",
        "真的绝了！",
        "到手价只要99元。",
        "赶紧下单吧。",
    ]
    first, second, third, fourth = sentences
    assert (first["shot_index"], first["shot_id"], first["shot_sentence_index"]) == (1, "sh-a", 0)
    assert (first["segment_label"], first["stage"]) == ("痛点共情", "opening")
    assert [s["sentence_index"] for s in sentences] == [0, 1, 2, 3]
    assert (first["shot_sentence_index"], second["shot_sentence_index"]) == (0, 1)
    assert (third["shot_sentence_index"], fourth["shot_sentence_index"]) == (0, 1)
    assert first["sentence_type"] == "question" and first["is_question"] is True
    assert second["sentence_type"] == "exclamation"
    assert third["sentence_type"] == "statement" and third["has_price"] is True
    assert fourth["sentence_type"] == "imperative"
    assert third["segment_label"] == "价格福利"
    assert third["function_tags"] == ["价格", "引导"]
    assert first["techniques"] == ["悬念", "实测"]
    assert third["techniques"] == ["悬念", "实测"]
    assert "真的" in second["emotion_words"] and "绝了" in second["emotion_words"]
    assert first["function"] == "pain" and second["function"] == "pain"
    assert third["function"] == "price"
    assert fourth["function"] == "guide"
    assert (
        sentence_function(
            "这是一段普通描述。", has_price_value=False, sentence_type_value="statement"
        )
        == ""
    )
    assert extract_report_index(None, report_id="r", item_id="i") == ([], [])


def _seed_three(clean_index: None) -> tuple[str, str, str, str, str, str]:
    token = suffix()
    item_a, item_b, item_c = (
        f"{ITEM_PREFIX}a{token}",
        f"{ITEM_PREFIX}b{token}",
        f"{ITEM_PREFIX}c{token}",
    )
    rep_a, rep_b, rep_c = (
        f"{REPORT_PREFIX}a{token}",
        f"{REPORT_PREFIX}b{token}",
        f"{REPORT_PREFIX}c{token}",
    )
    _seed(
        item_a,
        rep_a,
        _result(
            segments=[
                {"index": 0, "label": "痛点共情", "stage": "opening", "end_sec": 2},
                {"index": 1, "label": "卖点强化", "stage": "middle", "end_sec": 5},
            ],
            shots=[
                _shot(1, "a1", 0, "喂完奶胸型回不去？", ["痛点"]),
                _shot(2, "a2", 1, "这款真的太好穿了！", ["卖点"]),
            ],
            tags=[{"group_name": "手法·开头", "tags": [{"name": "悬念"}]}],
        ),
        yyt_video_id="v-a",
        title="痛点口播",
    )
    _seed(
        item_b,
        rep_b,
        _result(
            segments=[{"index": 0, "label": "价格福利", "stage": "ending", "end_sec": 6}],
            shots=[_shot(1, "b1", 0, "到手价只要99元。", ["价格"])],
            tags=[{"group_name": "手法·结尾", "tags": [{"name": "限时"}]}],
        ),
        yyt_video_id="v-b",
        title="价格逼单",
    )
    _seed(
        item_c,
        rep_c,
        _result(
            segments=[{"index": 0, "label": "痛点共情", "stage": "opening", "end_sec": 4}],
            shots=[_shot(1, "c1", 0, "你还在为胸型烦恼吗？", ["痛点"])],
        ),
        yyt_video_id="v-missing",
        title="无投放数据",
    )
    return item_a, item_b, item_c, rep_a, rep_b, rep_c


def test_search_filters_effect_sort_and_pagination(
    client: TestClient, clean_index: None, fake_yyt: _FakeSource
) -> None:
    fake_yyt.metrics = {
        "v-a": _metrics("v-a", 2000.0, 12000.0, 60.0),
        "v-b": _metrics("v-b", 500.0, 1000.0, 30.0),
    }
    item_a, item_b, item_c, rep_a, _, _ = _seed_three(clean_index)
    headers = admin_headers(client)

    listed = client.get(f"{API}/sentences", headers=headers)
    assert listed.status_code == 200, listed.text
    body = listed.json()["data"]
    assert body["total"] == 4
    assert body["sort"] == "cost" and body["page"] == 1 and body["pageSize"] == 20
    assert body["startDate"] and body["endDate"] and body["startDate"] <= body["endDate"]
    ids = [it["itemId"] for it in body["items"]]
    assert ids == [item_a, item_a, item_b, item_c]
    first = body["items"][0]
    assert first["text"] == "喂完奶胸型回不去？" and first["itemTitle"] == "痛点口播"
    assert first["reportId"] == rep_a and first["shotId"] == "a1"
    assert first["matched"] is True and first["cost"] == 2000.0
    assert first["rate3s"] == 60.0 and first["passed"] is True
    second = body["items"][1]
    assert second["sentenceType"] == "exclamation" and second["matched"] is True
    price_row = body["items"][2]
    assert price_row["hasPrice"] is True and price_row["passed"] is False
    assert price_row["cost"] == 500.0 and price_row["rate3s"] == 30.0
    unmatched = body["items"][3]
    assert unmatched["itemId"] == item_c
    assert unmatched["matched"] is False and unmatched["cost"] == 0.0
    assert unmatched["rate3s"] is None and unmatched["passed"] is None

    # 换播放率排序：B 高于 A，消耗排序仍是 A 在前
    fake_yyt.metrics = {
        "v-a": _metrics("v-a", 2000.0, 12000.0, 20.0),
        "v-b": _metrics("v-b", 500.0, 1000.0, 40.0),
    }
    by_rate = client.get(
        f"{API}/sentences", params={"sort": "rate3s"}, headers=headers
    ).json()["data"]
    assert [it["itemId"] for it in by_rate["items"]] == [item_b, item_a, item_a, item_c]
    assert by_rate["items"][0]["rate3s"] == 40.0
    by_cost = client.get(
        f"{API}/sentences", params={"sort": "cost"}, headers=headers
    ).json()["data"]
    assert by_cost["items"][0]["itemId"] == item_a

    # 各维度过滤
    def total(**params: Any) -> int:
        resp = client.get(f"{API}/sentences", params=params, headers=headers)
        assert resp.status_code == 200, resp.text
        return int(resp.json()["data"]["total"])

    assert total(segment="痛点共情") == 2
    assert total(stage="ending") == 1
    assert total(isQuestion="true") == 2
    assert total(hasPrice="true") == 1
    assert total(sentenceType="exclamation") == 1
    assert total(technique="悬念") == 2
    assert total(functionTag="价格") == 1
    assert total(emotion="真的") == 1
    assert total(q="99元") == 1
    assert total(segment="痛点共情", isQuestion="true") == 2
    assert total(segment="不存在的段落") == 0

    # 非法取值由契约拦下
    assert (
        client.get(f"{API}/sentences", params={"sort": "roi"}, headers=headers).status_code
        == 422
    )
    assert (
        client.get(f"{API}/sentences", params={"stage": "nope"}, headers=headers).status_code
        == 422
    )

    # 分页
    paged = client.get(
        f"{API}/sentences", params={"pageSize": 1, "page": 2}, headers=headers
    ).json()["data"]
    assert paged["total"] == 4 and len(paged["items"]) == 1
    assert paged["items"][0]["text"] == "这款真的太好穿了！"
    assert paged["page"] == 2 and paged["pageSize"] == 1
    assert paged["items"][0]["itemId"] == item_a and paged["items"][0]["shotId"] == "a2"


def test_facets_and_rebuild_replaces_old_sentences(
    client: TestClient, clean_index: None, fake_yyt: _FakeSource
) -> None:
    fake_yyt.metrics = {"v-a": _metrics("v-a", 2000.0, 12000.0, 60.0)}
    item_a, _, _, rep_a, _, _ = _seed_three(clean_index)
    headers = admin_headers(client)

    facets = client.get(f"{API}/facets", headers=headers)
    assert facets.status_code == 200, facets.text
    data = facets.json()["data"]
    assert {"痛点共情", "卖点强化", "价格福利"} <= set(data["segments"])
    assert data["stages"][:3] == ["opening", "middle", "ending"]
    assert "悬念" in data["techniques"] and "限时" in data["techniques"]
    assert "痛点" in data["functionTags"] and "价格" in data["functionTags"]
    assert "question" in data["sentenceTypes"] and "imperative" not in data["sentenceTypes"]
    assert "真的" in data["emotions"]

    # 报告重拆：同一份报告换了一句话，旧句子必须被替换
    resplit = _result(
        segments=[{"index": 0, "label": "痛点共情", "stage": "opening", "end_sec": 4}],
        shots=[_shot(1, "a-new", 0, "重拆后的新句子？", ["痛点"])],
    )

    async def apply() -> None:
        async with get_session_factory()() as session:
            # 模拟重拆成功：报告落新 result，同事务重建这一份报告的索引
            report = await session.get(TeardownReport, rep_a)
            assert report is not None
            report.result = resplit
            await rebuild_report_index(
                session, report_id=rep_a, item_id=item_a, result=resplit
            )
            await session.commit()

    asyncio.run(apply())
    old = client.get(f"{API}/sentences", params={"q": "喂完奶"}, headers=headers).json()["data"]
    assert old["total"] == 0
    fresh = client.get(f"{API}/sentences", params={"q": "重拆后的"}, headers=headers).json()["data"]
    assert fresh["total"] == 1, fresh

    async def count_rows() -> tuple[int, int]:
        async with get_session_factory()() as session:
            segs = int(
                (
                    await session.execute(
                        select(func.count())
                        .select_from(TeardownScriptSegment)
                        .where(TeardownScriptSegment.item_id == item_a)
                    )
                ).scalar_one()
            )
            sents = int(
                (
                    await session.execute(
                        select(func.count())
                        .select_from(TeardownScriptSentence)
                        .where(TeardownScriptSentence.item_id == item_a)
                    )
                ).scalar_one()
            )
            return segs, sents

    assert asyncio.run(count_rows()) == (1, 1)

    # 全量重建：所有成功报告按 result 重算，旧索引不残留
    async def rebuild_all() -> None:
        async with get_session_factory()() as session:
            reports, sentences = await rebuild_all_script_index(session)
            assert reports >= 3 and sentences >= 3
            await session.commit()

    asyncio.run(rebuild_all())
    after_all = client.get(
        f"{API}/sentences", params={"q": "重拆后的"}, headers=headers
    ).json()["data"]
    assert after_all["total"] == 1
    stale = client.get(f"{API}/sentences", params={"q": "喂完奶"}, headers=headers)
    assert stale.json()["data"]["total"] == 0


def test_function_samples_groups_and_excludes_unclassified(
    client: TestClient, clean_index: None, fake_yyt: _FakeSource
) -> None:
    fake_yyt.metrics = {"v-d": _metrics("v-d", 800.0, 4000.0, 45.0)}
    token = suffix()
    item_id, report_id = f"{ITEM_PREFIX}d{token}", f"{REPORT_PREFIX}d{token}"
    _seed(
        item_id,
        report_id,
        _result(
            segments=[
                {"index": 0, "label": "信任背书", "stage": "middle", "end_sec": 5},
                {"index": 1, "label": "随便写写", "stage": "ending", "end_sec": 9},
            ],
            shots=[
                _shot(1, "d1", 0, "实测了三天，效果看得见。", ["证据"]),
                _shot(2, "d2", 1, "这是一句普通的话。", []),
                _shot(3, "d3", 0, "赶紧点个关注。", []),
            ],
        ),
        yyt_video_id="v-d",
        title="证据与引导视频",
    )
    headers = admin_headers(client)

    resp = client.get(f"{API}/patterns", headers=headers)
    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    assert data["startDate"] and data["endDate"]
    assert [g["function"] for g in data["groups"]] == [
        "pain",
        "selling",
        "proof",
        "price",
        "guide",
    ]
    groups = {g["function"]: g for g in data["groups"]}
    assert groups["proof"]["label"] == "证据" and groups["proof"]["total"] == 1
    sample = groups["proof"]["samples"][0]
    assert sample["text"] == "实测了三天，效果看得见。"
    assert sample["itemTitle"] == "证据与引导视频"
    assert sample["matched"] is True and sample["cost"] == 800.0
    assert groups["guide"]["total"] == 1
    assert groups["guide"]["samples"][0]["text"] == "赶紧点个关注。"
    assert groups["pain"]["total"] == 0 and groups["pain"]["samples"] == []
    # 未归类那句不进任何分组，但检索仍能搜到
    assert sum(g["total"] for g in data["groups"]) == 2
    plain = client.get(f"{API}/sentences", params={"q": "普通的话"}, headers=headers)
    assert plain.json()["data"]["total"] == 1
    assert plain.json()["data"]["items"][0]["function"] == ""

    # 句子功能过滤 + 每组条数上限
    only_proof = client.get(
        f"{API}/sentences", params={"function": "proof"}, headers=headers
    ).json()["data"]
    assert only_proof["total"] == 1
    limited = client.get(
        f"{API}/patterns", params={"limit": 1}, headers=headers
    ).json()["data"]
    assert all(len(g["samples"]) <= 1 for g in limited["groups"])

    # 非法功能值由契约拦下；无 teardown:read 的账号读不到
    admin = headers
    assert (
        client.get(f"{API}/sentences", params={"function": "nope"}, headers=admin).status_code
        == 422
    )
    no_perm = _user_headers(client, admin, [])
    assert client.get(f"{API}/patterns", headers=no_perm).status_code == 403


def test_formulas_sorted_by_effect_with_segments(
    client: TestClient, clean_index: None, fake_yyt: _FakeSource
) -> None:
    fake_yyt.metrics = {
        "v-a": _metrics("v-a", 1000.0, 6000.0, 50.0),
        "v-b": _metrics("v-b", 500.0, 1000.0, 30.0),
        "v-c": _metrics("v-c", 300.0, 3000.0, 70.0),
    }
    token = suffix()
    item_a, item_b, item_c, item_d = (f"{ITEM_PREFIX}f{n}{token}" for n in "abcd")
    rep_a, rep_b, rep_c, rep_d = (f"{REPORT_PREFIX}f{n}{token}" for n in "abcd")

    def segs(first: str, second: str, d1: float, d2: float) -> list[dict[str, Any]]:
        return [
            {"index": 0, "label": first, "stage": "opening", "start_sec": 0, "end_sec": d1},
            {
                "index": 1,
                "label": second,
                "stage": "middle",
                "start_sec": d1,
                "end_sec": d1 + d2,
            },
        ]

    _seed(
        item_a,
        rep_a,
        _result(
            segments=segs("痛点共情", "卖点强化", 4, 6),
            shots=[
                _shot(1, "a1", 0, "句子一。"),
                _shot(2, "a2", 1, "句子二。"),
                _shot(3, "a3", 1, "句子三。"),
            ],
        ),
        yyt_video_id="v-a",
        title="公式A",
    )
    _seed(
        item_b,
        rep_b,
        _result(
            segments=segs("痛点共情", "卖点强化", 6, 3),
            shots=[_shot(1, "b1", 0, "句子四。"), _shot(2, "b2", 1, "句子五。")],
        ),
        yyt_video_id="v-b",
        title="公式B",
    )
    _seed(
        item_c,
        rep_c,
        _result(
            segments=segs("痛点共情", "价格福利", 3, 7),
            shots=[_shot(1, "c1", 0, "句子六。"), _shot(2, "c2", 1, "到手价99元。")],
        ),
        yyt_video_id="v-c",
        title="公式C",
    )
    _seed(
        item_d,
        rep_d,
        _result(
            segments=[
                {"index": 0, "label": "", "stage": "", "start_sec": 0, "end_sec": 5}
            ],
            shots=[_shot(1, "d1", 0, "句子七。")],
        ),
        title="未标段落公式",
    )
    headers = admin_headers(client)

    resp = client.get(f"{API}/formulas", headers=headers)
    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    assert data["total"] == 3 and data["sort"] == "cost"
    assert data["startDate"] and data["endDate"]
    items = data["items"]
    assert [it["formula"] for it in items] == [
        "痛点共情 → 卖点强化",
        "痛点共情 → 价格福利",
        "未标段落",
    ]
    first = items[0]
    assert first["videoCount"] == 2 and first["matchedCount"] == 2
    assert first["cost"] == 1500.0 and first["rate3s"] == 40.0
    assert first["passed"] == 1 and first["passBase"] == 2
    assert first["verified"] is True
    assert [
        (s["label"], s["stage"], s["avgDurationSec"], s["avgShotCount"])
        for s in first["segments"]
    ] == [("痛点共情", "opening", 5.0, 1.0), ("卖点强化", "middle", 4.5, 1.5)]
    second = items[1]
    assert second["videoCount"] == 1 and second["cost"] == 300.0
    assert second["rate3s"] == 70.0 and second["verified"] is False
    assert second["passed"] == 1 and second["passBase"] == 1
    third = items[2]
    assert third["matchedCount"] == 0 and third["cost"] == 0.0
    assert third["verified"] is False
    assert third["segments"][0]["label"] == "未标段落"

    # 按播放率排序：C(70) 在 AB(40) 前；未匹配仍排最后
    by_rate = client.get(
        f"{API}/formulas", params={"sort": "rate3s"}, headers=headers
    ).json()["data"]
    assert [it["formula"] for it in by_rate["items"]] == [
        "痛点共情 → 价格福利",
        "痛点共情 → 卖点强化",
        "未标段落",
    ]
    limited = client.get(
        f"{API}/formulas", params={"limit": 1}, headers=headers
    ).json()["data"]
    assert limited["total"] == 3 and len(limited["items"]) == 1
    assert client.get(f"{API}/formulas", params={"sort": "roi"}, headers=headers).status_code == 422
    no_perm = _user_headers(client, headers, [])
    assert client.get(f"{API}/formulas", headers=no_perm).status_code == 403


def test_comparison_winner_diff_and_no_sample_states(
    client: TestClient, clean_index: None, fake_yyt: _FakeSource
) -> None:
    fake_yyt.metrics = {
        "v-mine": _metrics("v-mine", 1000.0, 3000.0, 42.0),
        "v-win": _metrics("v-win", 2000.0, 10000.0, 60.0),
        "v-low": _metrics("v-low", 100.0, 900.0, 90.0),
        "v-other": _metrics("v-other", 5000.0, 20000.0, 80.0),
    }
    token = suffix()
    w_item, w_rep = f"{ITEM_PREFIX}w{token}", f"{REPORT_PREFIX}w{token}"
    l_item, l_rep = f"{ITEM_PREFIX}l{token}", f"{REPORT_PREFIX}l{token}"
    o_item, o_rep = f"{ITEM_PREFIX}o{token}", f"{REPORT_PREFIX}o{token}"

    def two(first: str, second: str) -> list[dict[str, Any]]:
        return [
            {"index": 0, "label": first, "stage": "opening", "start_sec": 0, "end_sec": 3},
            {"index": 1, "label": second, "stage": "middle", "start_sec": 3, "end_sec": 8},
        ]

    _seed(
        w_item,
        w_rep,
        _result(
            segments=two("痛点共情", "卖点强化"),
            shots=[
                _shot(1, "w1", 0, "你是不是也有这个烦恼？"),
                _shot(2, "w2", 1, "实测很好用。"),
            ],
        ),
        yyt_video_id="v-win",
        title="赢家视频",
    )
    _seed(
        l_item,
        l_rep,
        _result(
            segments=two("痛点共情", "卖点强化"),
            shots=[_shot(1, "l1", 0, "小消耗的开头？")],
        ),
        yyt_video_id="v-low",
        title="小消耗同结构",
    )
    _seed(
        o_item,
        o_rep,
        _result(
            segments=two("痛点共情", "价格福利"),
            shots=[_shot(1, "o1", 0, "别的结构开头？")],
        ),
        yyt_video_id="v-other",
        title="别的结构",
    )
    headers = admin_headers(client)
    script_ids: list[str] = []
    try:
        sid = _make_script(
            client,
            headers,
            [
                {"index": 1, "segment": "痛点共情", "voiceover": "我的开头句？"},
                {"index": 2, "segment": "卖点强化", "voiceover": "卖点句。"},
            ],
        )
        script_ids.append(sid)
        async def link() -> None:
            async with get_session_factory()() as session:
                session.add(
                    TeardownScriptVideo(script_id=sid, video_id="v-mine", created_by="x")
                )
                await session.commit()

        asyncio.run(link())
        resp = client.get(f"{SCRIPT_API}/{sid}/comparison", headers=headers)
        assert resp.status_code == 200, resp.text
        data = resp.json()["data"]
        assert data["status"] == "ok"
        assert data["mineText"] == "我的开头句？" and data["mineSegment"] == "痛点共情"
        assert data["mineMatched"] is True and data["mineRate3s"] == 42.0
        winner = data["winner"]
        assert winner["reportId"] == w_rep and winner["itemTitle"] == "赢家视频"
        assert winner["text"] == "你是不是也有这个烦恼？"
        assert winner["segmentLabel"] == "痛点共情"
        assert winner["cost"] == 2000.0 and winner["rate3s"] == 60.0
        assert data["diff3s"] == -18.0
        assert data["startDate"] and data["endDate"]

        # 没关联成片：仍并排开头，但没有差值
        unlinked = _make_script(
            client,
            headers,
            [
                {"index": 1, "segment": "痛点共情", "voiceover": "另一条开头"},
                {"index": 2, "segment": "卖点强化", "voiceover": "卖点。"},
            ],
        )
        script_ids.append(unlinked)
        d2 = client.get(f"{SCRIPT_API}/{unlinked}/comparison", headers=headers).json()["data"]
        assert d2["status"] == "ok" and d2["mineRate3s"] is None and d2["diff3s"] is None
        assert d2["mineMatched"] is False and d2["winner"]["reportId"] == w_rep

        # 没选段落 → no_structure；有段落但没有同结构样本 → no_sample，不编造
        empty = _make_script(
            client, headers, [{"index": 1, "segment": "", "voiceover": "没标段落"}]
        )
        script_ids.append(empty)
        no_structure = client.get(
            f"{SCRIPT_API}/{empty}/comparison", headers=headers
        ).json()["data"]
        assert no_structure["status"] == "no_structure" and no_structure["winner"] is None
        stranger = _make_script(
            client, headers, [{"index": 1, "segment": "结尾收束", "voiceover": "无关"}]
        )
        script_ids.append(stranger)
        no_sample = client.get(
            f"{SCRIPT_API}/{stranger}/comparison", headers=headers
        ).json()["data"]
        assert no_sample["status"] == "no_sample"
        assert no_sample["winner"] is None and no_sample["diff3s"] is None

        no_perm = _user_headers(client, headers, [])
        assert (
            client.get(f"{SCRIPT_API}/{sid}/comparison", headers=no_perm).status_code
            == 403
        )
    finally:
        _wipe_scripts(script_ids)


def test_extract_report_modules_stage_fields_and_techs() -> None:
    result = _result(
        segments=[
            {"index": 0, "label": "痛点共情", "stage": "opening", "start_sec": 0, "end_sec": 3},
            {"index": 1, "label": "价格福利", "stage": "ending", "start_sec": 3, "end_sec": 9},
            {"index": 2, "label": "", "stage": "", "start_sec": 9, "end_sec": 12},
        ],
        shots=[
            {
                **_shot(1, "sh-a", 0, "喂完奶胸型回不去？", ["痛点"]),
                "on_screen_text": ["全场最低"],
                "fields": {"visual": "近景"},
            },
            _shot(2, "sh-b", 1, "到手价只要99元。"),
            _shot(3, "sh-c", 2, "普通的一句。"),
        ],
        tags=[
            {"group_name": "手法·开头", "tags": [{"name": "悬念"}]},
            {"group_name": "手法·中段", "tags": [{"name": "实测"}]},
            {"group_name": "手法·结尾", "tags": [{"name": "限时"}]},
        ],
    )
    result["video_fields"] = [
        {"key": "hook_5s", "label": "前 5 秒钩子", "value": "钩子文本"},
        {"key": "core_selling_points", "label": "核心卖点", "value": ["聚拢", "透气"]},
        {"key": "price_mechanism", "label": "价格机制", "value": "只要 99 元"},
        {"key": "ending_guide", "label": "结尾引导", "value": "点关注"},
    ]
    segments, sentences = extract_report_index(result, report_id="r1", item_id="i1")
    modules = extract_report_modules(
        result, report_id="r1", item_id="i1", segments=segments, sentences=sentences
    )
    assert [m["label"] for m in modules] == ["痛点共情", "价格福利", ""]
    opening, ending, unlabeled = modules
    assert opening["stage"] == "opening" and opening["shot_count"] == 1
    shot = opening["shots"][0]
    assert shot["shot_id"] == "sh-a" and shot["transcript"] == "喂完奶胸型回不去？"
    assert shot["on_screen_text"] == ["全场最低"] and shot["fields"] == {"visual": "近景"}
    assert shot["function_tags"] == ["痛点"]
    assert [s["text"] for s in opening["sentences"]] == ["喂完奶胸型回不去？"]
    assert opening["sentences"][0]["function"] == "pain"
    # 阶段映射：开头只带开头手法与开头字段
    assert opening["techniques"] == ["悬念"]
    assert [f["key"] for f in opening["fields"]] == ["hook_5s"]
    assert ending["techniques"] == ["限时"]
    assert [f["key"] for f in ending["fields"]] == ["price_mechanism", "ending_guide"]
    # 未标阶段不硬套映射：三组手法与全部整条字段
    assert unlabeled["techniques"] == ["悬念", "实测", "限时"]
    assert {f["key"] for f in unlabeled["fields"]} == {
        "hook_5s",
        "core_selling_points",
        "price_mechanism",
        "ending_guide",
    }


def test_modules_search_unlabeled_facets_and_resplit(
    client: TestClient, clean_index: None, fake_yyt: _FakeSource
) -> None:
    fake_yyt.metrics = {
        "v-a": _metrics("v-a", 1000.0, 6000.0, 25.0),
        "v-b": _metrics("v-b", 200.0, 300.0, 60.0),
    }
    token = suffix()
    item_a, rep_a = f"{ITEM_PREFIX}ma{token}", f"{REPORT_PREFIX}ma{token}"
    item_b, rep_b = f"{ITEM_PREFIX}mb{token}", f"{REPORT_PREFIX}mb{token}"
    _seed(
        item_a,
        rep_a,
        _result(
            segments=[
                {"index": 0, "label": "痛点共情", "stage": "opening", "end_sec": 4}
            ],
            shots=[_shot(1, "a1", 0, "喂完奶胸型回不去？", ["痛点"])],
            tags=[{"group_name": "手法·开头", "tags": [{"name": "悬念"}]}],
        ),
        yyt_video_id="v-a",
        title="模块A",
    )
    _seed(
        item_b,
        rep_b,
        _result(
            segments=[{"index": 0, "label": "", "stage": "", "end_sec": 5}],
            shots=[_shot(1, "b1", 0, "无标签段落的一句话？")],
            tags=[{"group_name": "手法·中段", "tags": [{"name": "实测"}]}],
        ),
        yyt_video_id="v-b",
        title="模块B未标",
    )
    headers = admin_headers(client)
    url = f"{API}/modules"

    listed = client.get(url, headers=headers).json()["data"]
    assert listed["total"] == 2 and listed["sort"] == "cost"
    assert [it["itemId"] for it in listed["items"]] == [item_a, item_b]
    first = listed["items"][0]
    assert first["label"] == "痛点共情" and first["unlabeled"] is False
    assert first["durationSec"] == 4.0 and first["shotCount"] == 1
    assert first["matched"] is True and first["cost"] == 1000.0
    assert first["rate3s"] == 25.0
    assert first["shots"][0]["shotId"] == "a1"
    assert first["sentences"][0]["text"] == "喂完奶胸型回不去？"
    assert first["techniques"] == ["悬念"]
    second = listed["items"][1]
    assert second["unlabeled"] is True and second["label"] == ""
    assert second["matched"] is True and second["cost"] == 200.0
    assert second["techniques"] == ["实测"]

    # 按播放率排序：B(60) 在 A(25) 前
    by_rate = client.get(url, params={"sort": "rate3s"}, headers=headers).json()["data"]
    assert [it["itemId"] for it in by_rate["items"]] == [item_b, item_a]

    def items_for(**params: Any) -> list[str]:
        resp = client.get(url, params=params, headers=headers)
        assert resp.status_code == 200, resp.text
        return [it["itemId"] for it in resp.json()["data"]["items"]]

    assert items_for(segment="痛点共情") == [item_a]
    ending = client.get(url, params={"stage": "ending"}, headers=headers).json()["data"]
    assert ending["total"] == 0
    assert items_for(stage="opening") == [item_a]
    assert items_for(technique="实测") == [item_b]
    assert items_for(unlabeled="true") == [item_b]
    assert items_for(unlabeled="false") == [item_a]
    paged = client.get(url, params={"pageSize": 1, "page": 2}, headers=headers).json()["data"]
    assert paged["total"] == 2 and [it["itemId"] for it in paged["items"]] == [item_b]

    facets = client.get(f"{url}/facets", headers=headers).json()["data"]
    assert facets["segments"] == ["痛点共情"]
    assert facets["stages"] == ["opening"]
    assert set(facets["techniques"]) == {"悬念", "实测"}

    # 报告重拆换段落名与阶段：该报告的模块被替换
    resplit = _result(
        segments=[{"index": 0, "label": "卖点强化", "stage": "middle", "end_sec": 3}],
        shots=[_shot(1, "a-new", 0, "重拆后的句子？")],
    )

    async def apply() -> None:
        async with get_session_factory()() as session:
            report = await session.get(TeardownReport, rep_a)
            assert report is not None
            report.result = resplit
            await rebuild_report_index(
                session, report_id=rep_a, item_id=item_a, result=resplit
            )
            await session.commit()

    asyncio.run(apply())
    old = client.get(url, params={"segment": "痛点共情"}, headers=headers).json()["data"]
    assert old["total"] == 0
    fresh = client.get(url, params={"segment": "卖点强化"}, headers=headers).json()["data"]
    assert fresh["total"] == 1 and fresh["items"][0]["shots"][0]["shotId"] == "a-new"

    # 删除条目后模块一起清掉
    async def remove() -> None:
        async with get_session_factory()() as session:
            await TeardownService(session).delete_item(item_a)

    asyncio.run(remove())
    gone = client.get(url, params={"segment": "卖点强化"}, headers=headers).json()["data"]
    assert gone["total"] == 0


def test_tag_update_hook_refreshes_index_and_delete_cleans(
    client: TestClient, clean_index: None
) -> None:
    headers = admin_headers(client)
    token = suffix()
    item_id = f"{ITEM_PREFIX}t{token}"
    report_id = f"{REPORT_PREFIX}t{token}"
    _seed(
        item_id,
        report_id,
        _result(
            segments=[
                {
                    "index": 0,
                    "tag_id": "t-04",
                    "label": "引出产品",
                    "stage": "opening",
                    "start_sec": 0.0,
                    "end_sec": 5.0,
                }
            ],
            shots=[_shot(1, "t1", 0, "这是待改标签的句子。", ["产品展示"])],
        ),
        title="改标签的参考视频",
    )
    sentence = f"{API}/sentences"
    before = client.get(sentence, params={"q": "待改标签"}, headers=headers).json()["data"]
    assert before["total"] == 1
    assert before["items"][0]["segmentLabel"] == "引出产品"

    updated = client.put(
        f"/api/v1/teardown/reports/{report_id}/tags",
        json={
            "segmentTags": [{"segmentIndex": 0, "tagId": "t-05"}],
            "shotFunctionTags": [{"shotIndex": 1, "tagIds": ["t-34", "t-35"]}],
        },
        headers=headers,
    )
    assert updated.status_code == 200, updated.text
    after = client.get(sentence, params={"q": "待改标签"}, headers=headers).json()["data"]
    assert after["total"] == 1
    row = after["items"][0]
    assert row["segmentLabel"] == "实测演示" and row["stage"] == "middle"
    assert row["functionTags"] == ["产品展示", "使用演示"]

    # 删除条目：索引随报告一起清理
    async def remove() -> None:
        async with get_session_factory()() as session:
            await TeardownService(session).delete_item(item_id)

    asyncio.run(remove())
    gone = client.get(sentence, params={"q": "待改标签"}, headers=headers).json()["data"]
    assert gone["total"] == 0


def test_reference_permissions(
    client: TestClient, clean_index: None, fake_yyt: _FakeSource
) -> None:
    admin = admin_headers(client)
    reader = _user_headers(client, admin, ["teardown:read", "page:teardown-scripts"])
    # 只拿页面码的账号不等于拥有读权限：team 基础里的 teardown:read 会被页面门控挡住
    no_perm = _user_headers(client, admin, [])
    assert client.get(f"{API}/sentences", headers=reader).status_code == 200
    assert client.get(f"{API}/facets", headers=reader).status_code == 200
    assert client.get(f"{API}/sentences", headers=no_perm).status_code == 403
    other = _user_headers(client, admin, ["yyt:read", "page:yyt-reports"])
    assert client.get(f"{API}/sentences", headers=other).status_code == 403

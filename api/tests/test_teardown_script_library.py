"""脚本库（编导成稿）接口：增改查、列表筛选排序、复制改写与权限（任务 01）。"""

from __future__ import annotations

import asyncio
from collections.abc import Iterator

import pytest
from auth_support import admin_headers, login, suffix
from fastapi.testclient import TestClient
from sqlalchemy import delete, select

from core.ports.yyt_metrics import (
    YytDailyPoint,
    YytVideoMetrics,
    YytVideoProfile,
    get_yyt_metrics_source,
    register_yyt_metrics_source,
    reset_yyt_metrics_source,
)
from db.session import get_session_factory
from modules.teardown.models import (
    TeardownCreativeScript,
    TeardownItem,
    TeardownReport,
    TeardownScriptComment,
    TeardownScriptStatusLog,
    TeardownScriptTask,
    TeardownScriptTaskLog,
    TeardownScriptVideo,
)

API = "/api/v1/teardown/creative-scripts"
TITLE_PREFIX = "sl-test-"


def _body(*lines: str) -> dict:
    return {
        "shots": [
            {
                "index": i + 1,
                "segment": "痛点共情" if i == 0 else "卖点强化",
                "durationSec": 5,
                "speaker": "模特",
                "voiceover": line,
                "visualPrompt": "中景",
            }
            for i, line in enumerate(lines)
        ]
    }


@pytest.fixture()
def clean_scripts() -> Iterator[None]:
    async def wipe() -> None:
        async with get_session_factory()() as session:
            ids = list(
                await session.scalars(
                    select(TeardownCreativeScript.id).where(
                        TeardownCreativeScript.title.like(TITLE_PREFIX + "%")
                    )
                )
            )
            if ids:
                for table in (
                    TeardownScriptVideo,
                    TeardownScriptComment,
                    TeardownScriptStatusLog,
                    TeardownScriptTaskLog,
                    TeardownScriptTask,
                ):
                    await session.execute(delete(table).where(table.script_id.in_(ids)))
                await session.execute(
                    delete(TeardownCreativeScript).where(TeardownCreativeScript.id.in_(ids))
                )
            await session.commit()

    asyncio.run(wipe())
    try:
        yield
    finally:
        asyncio.run(wipe())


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


def _profile(video_id: str) -> YytVideoProfile:
    return YytVideoProfile(
        video_id=video_id,
        file_name=f"{video_id}.mp4",
        team_id="63",
        team_name="内容团队",
        group_id="154",
        group_name="A 中台组",
        author_id="2523",
        author_name="丁丽楠",
        cate1="成片",
        cate2="官方号",
        cate3="2611（紫霞仙子）",
        launch_status_text="投放中",
        first_seen_date="2026-12-01",
        last_seen_date="2026-12-27",
        tags=(("口播", "丁慧"),),
    )


class _FakeSource:
    def __init__(self) -> None:
        self.metrics: dict[str, YytVideoMetrics] = {}
        self.profiles: dict[str, YytVideoProfile] = {}

    async def aggregate_videos(
        self, *, video_ids: list[str], start_date: str, end_date: str
    ) -> dict[str, YytVideoMetrics]:
        wanted = set(video_ids)
        return {k: v for k, v in self.metrics.items() if k in wanted}

    async def get_profiles(self, *, video_ids: list[str]) -> dict[str, YytVideoProfile]:
        wanted = set(video_ids)
        return {k: v for k, v in self.profiles.items() if k in wanted}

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


def _user_headers(client: TestClient, admin: dict[str, str], perms: list[str]) -> dict[str, str]:
    code = "slrole" + suffix()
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


def test_create_get_update_roundtrip(client: TestClient, clean_scripts: None) -> None:
    headers = admin_headers(client)
    created = client.post(
        API,
        json={
            "title": f"{TITLE_PREFIX}哺乳期胸型",
            "category": "口播",
            "body": _body("第一句", "第二句"),
            "references": [
                {
                    "reportId": "r-1",
                    "itemId": "i-1",
                    "kind": "segment",
                    "segmentIndex": 0,
                    "label": "痛点共情",
                    "excerpt": "摘录",
                }
            ],
        },
        headers=headers,
    )
    assert created.status_code == 201, created.text
    data = created.json()["data"]
    script_id = data["id"]
    assert data["status"] == "draft"
    assert data["body"]["shots"][0]["voiceover"] == "第一句"
    assert data["body"]["shots"][0]["durationSec"] == 5
    assert data["references"][0]["label"] == "痛点共情"

    got = client.get(f"{API}/{script_id}", headers=headers)
    assert got.status_code == 200, got.text
    assert got.json()["data"]["title"] == f"{TITLE_PREFIX}哺乳期胸型"

    updated = client.put(
        f"{API}/{script_id}",
        json={"title": f"{TITLE_PREFIX}改过的标题", "body": _body("改过的第一句")},
        headers=headers,
    )
    assert updated.status_code == 200, updated.text
    payload = updated.json()["data"]
    assert payload["title"] == f"{TITLE_PREFIX}改过的标题"
    assert len(payload["body"]["shots"]) == 1
    assert payload["body"]["shots"][0]["voiceover"] == "改过的第一句"
    # 没传的字段不动
    assert payload["category"] == "口播"
    assert payload["references"][0]["label"] == "痛点共情"


def test_list_default_fix_priority_and_filters(
    client: TestClient, clean_scripts: None
) -> None:
    headers = admin_headers(client)

    def mk(name: str, lines: list[str]) -> str:
        resp = client.post(
            API, json={"title": TITLE_PREFIX + name, "body": _body(*lines)}, headers=headers
        )
        assert resp.status_code == 201, resp.text
        return resp.json()["data"]["id"]

    pending = mk("待审的", ["钢圈勒一天"])
    fix = mk("需改的", ["痛点开口"])
    draft = mk("草稿的", ["另一条"])

    async def tweak() -> None:
        async with get_session_factory()() as session:
            row = await session.get(TeardownCreativeScript, fix)
            assert row is not None
            row.status = "changes_requested"
            await session.flush()
            row2 = await session.get(TeardownCreativeScript, pending)
            assert row2 is not None
            row2.status = "pending_review"
            await session.flush()
            session.add(TeardownScriptVideo(script_id=fix, video_id="v-sl-1", created_by="x"))
            await session.commit()

    asyncio.run(tweak())

    listed = client.get(API, params={"q": TITLE_PREFIX}, headers=headers)
    assert listed.status_code == 200, listed.text
    body = listed.json()["data"]
    assert body["total"] == 3
    assert body["items"][0]["id"] == fix  # 需改优先
    assert body["items"][0]["videoCount"] == 1

    only_fix = client.get(
        API, params={"q": TITLE_PREFIX, "status": "changes_requested"}, headers=headers
    ).json()["data"]
    assert [it["id"] for it in only_fix["items"]] == [fix]

    with_videos = client.get(
        API, params={"q": TITLE_PREFIX, "hasVideos": "true"}, headers=headers
    ).json()["data"]
    assert [it["id"] for it in with_videos["items"]] == [fix]
    without = client.get(
        API, params={"q": TITLE_PREFIX, "hasVideos": "false"}, headers=headers
    ).json()["data"]
    assert {it["id"] for it in without["items"]} == {pending, draft}

    by_line = client.get(API, params={"q": "钢圈勒一天"}, headers=headers).json()["data"]
    assert [it["id"] for it in by_line["items"]] == [pending]

    mine = client.get(
        API, params={"q": TITLE_PREFIX, "scope": "mine"}, headers=headers
    ).json()["data"]
    assert mine["total"] == 3
    assert (
        client.get(API, params={"q": TITLE_PREFIX, "sort": "time"}, headers=headers).status_code
        == 200
    )
    assert client.get(API, params={"status": "nope"}, headers=headers).status_code == 400
    assert client.get(API, params={"sort": "roi"}, headers=headers).status_code == 422


def test_copy_creates_draft(client: TestClient, clean_scripts: None) -> None:
    headers = admin_headers(client)
    src = client.post(
        API,
        json={"title": TITLE_PREFIX + "原稿", "category": "剧情", "body": _body("原句")},
        headers=headers,
    ).json()["data"]
    copied = client.post(f"{API}/{src['id']}/copy", json={}, headers=headers)
    assert copied.status_code == 201, copied.text
    data = copied.json()["data"]
    assert data["id"] != src["id"]
    assert data["title"] == f"{TITLE_PREFIX}原稿 · 改写"
    assert data["status"] == "draft"
    assert data["category"] == "剧情"
    assert data["body"]["shots"][0]["voiceover"] == "原句"


def test_permissions_and_owner_edit(client: TestClient, clean_scripts: None) -> None:
    admin = admin_headers(client)
    src = client.post(
        API, json={"title": TITLE_PREFIX + "权限", "body": _body("句")}, headers=admin
    ).json()["data"]

    reader = _user_headers(client, admin, ["teardown:read", "page:teardown-scripts"])
    assert client.get(API, params={"q": TITLE_PREFIX}, headers=reader).status_code == 200
    assert client.post(API, json={"title": TITLE_PREFIX + "x"}, headers=reader).status_code == 403

    other_editor = _user_headers(
        client,
        admin,
        ["teardown:read", "teardown:manage", "teardown:analyze", "page:teardown-scripts"],
    )
    # 别人的脚本不能直接改（管理权也不行 —— 审核走 03 的独立接口）
    assert (
        client.put(f"{API}/{src['id']}", json={"title": "x"}, headers=other_editor).status_code
        == 403
    )
    assert (
        client.post(API, json={"title": TITLE_PREFIX + "他建的"}, headers=other_editor).status_code
        == 201
    )

    no_page = _user_headers(client, admin, ["teardown:read"])
    assert client.get(API, params={"q": TITLE_PREFIX}, headers=no_page).status_code in (401, 403)

def test_link_videos_aggregate_effect_and_sort(
    client: TestClient, clean_scripts: None, fake_yyt: _FakeSource
) -> None:
    admin = admin_headers(client)
    fake_yyt.metrics = {
        "v-1": _metrics("v-1", 1000.0, 6000.0, 58.0),   # 达标
        "v-2": _metrics("v-2", 1000.0, 2000.0, 42.0),   # 不达标
    }
    fake_yyt.profiles = {v: _profile(v) for v in ("v-1", "v-2", "v-3")}  # v-3 无投放数据

    a = client.post(
        API, json={"title": TITLE_PREFIX + "A", "body": _body("a")}, headers=admin
    ).json()["data"]
    b = client.post(
        API, json={"title": TITLE_PREFIX + "B", "body": _body("b")}, headers=admin
    ).json()["data"]

    linked = client.post(
        f"{API}/{a['id']}/videos", json={"videoIds": ["v-1", "v-2", "v-3"]}, headers=admin
    )
    assert linked.status_code == 200, linked.text
    detail = linked.json()["data"]
    eff = detail["effect"]
    assert eff["videoCount"] == 3
    assert eff["matchedCount"] == 2
    assert eff["cost"] == 2000.0
    assert eff["pay"] == 8000.0
    assert eff["roi"] == 4.0
    assert eff["rate3s"] == 50.0
    assert eff["passed"] == 1 and eff["passBase"] == 2
    assert eff["startDate"] and eff["endDate"]
    vids = {v["videoId"]: v for v in detail["videos"]}
    assert vids["v-1"]["passed"] is True
    assert vids["v-1"]["fileName"] == "v-1.mp4"
    assert vids["v-2"]["passed"] is False
    assert vids["v-3"]["matched"] is False

    # 重复关联幂等
    again = client.post(f"{API}/{a['id']}/videos", json={"videoIds": ["v-1"]}, headers=admin)
    assert again.status_code == 200
    assert again.json()["data"]["effect"]["videoCount"] == 3

    client.post(f"{API}/{b['id']}/videos", json={"videoIds": ["v-2"]}, headers=admin)

    # 效果排序：消耗降序 A(2000) 在 B(1000) 前；3s 播放率 A(50) 在 B(42) 前
    window = {"q": TITLE_PREFIX, "startDate": "2026-12-01", "endDate": "2026-12-27"}
    by_cost = client.get(API, params={**window, "sort": "cost"}, headers=admin).json()["data"]
    assert [it["id"] for it in by_cost["items"]] == [a["id"], b["id"]]
    by_rate = client.get(API, params={**window, "sort": "rate3s"}, headers=admin).json()["data"]
    assert [it["id"] for it in by_rate["items"]] == [a["id"], b["id"]]

    # 解除关联
    unlinked = client.delete(f"{API}/{a['id']}/videos/v-3", headers=admin)
    assert unlinked.status_code == 200
    assert unlinked.json()["data"]["effect"]["videoCount"] == 2
    assert client.delete(f"{API}/{a['id']}/videos/v-3", headers=admin).status_code == 404

    # 找不到的成片 / 非法区间
    assert (
        client.post(
            f"{API}/{a['id']}/videos", json={"videoIds": ["nope"]}, headers=admin
        ).status_code
        == 400
    )
    assert (
        client.get(
            API,
            params={"startDate": "2026-12-27", "endDate": "2026-12-01"},
            headers=admin,
        ).status_code
        == 400
    )

    # 无管理权限不能关联
    reader = _user_headers(client, admin, ["teardown:read", "page:teardown-scripts"])
    assert (
        client.post(
            f"{API}/{a['id']}/videos", json={"videoIds": ["v-1"]}, headers=reader
        ).status_code
        == 403
    )


def test_effect_defaults_when_no_videos(client: TestClient, clean_scripts: None) -> None:
    admin = admin_headers(client)
    made = client.post(
        API, json={"title": TITLE_PREFIX + "空效果", "body": _body("句")}, headers=admin
    ).json()["data"]
    eff = made["effect"]
    assert eff["videoCount"] == 0 and eff["matchedCount"] == 0 and eff["cost"] == 0.0
    assert eff["startDate"] and eff["endDate"] and eff["startDate"] <= eff["endDate"]

def test_submit_review_comments_and_auto_revert(client: TestClient, clean_scripts: None) -> None:
    admin = admin_headers(client)
    made = client.post(
        API, json={"title": TITLE_PREFIX + "审核", "body": _body("第一句", "第二句")}, headers=admin
    ).json()["data"]
    sid = made["id"]

    # 草稿不能直接审核
    assert (
        client.post(f"{API}/{sid}/review", json={"action": "approve"}, headers=admin).status_code
        == 409
    )

    # 提交审核 → 待审
    sub = client.post(f"{API}/{sid}/submit", headers=admin)
    assert sub.status_code == 200, sub.text
    assert sub.json()["data"]["status"] == "pending_review"
    assert sub.json()["data"]["statusLogs"][-1]["toStatus"] == "pending_review"

    # 需改 + 批注落到第 2 镜
    rev = client.post(
        f"{API}/{sid}/review",
        json={
            "action": "request_changes",
            "comments": [{"shotIndex": 2, "text": "这句太硬，改口语"}],
            "note": "改完再提",
        },
        headers=admin,
    )
    assert rev.status_code == 200, rev.text
    data = rev.json()["data"]
    assert data["status"] == "changes_requested"
    assert data["comments"][0]["shotIndex"] == 2
    assert data["comments"][0]["text"] == "这句太硬，改口语"
    assert data["comments"][0]["authorName"]
    assert data["statusLogs"][-1]["note"] == "改完再提"

    # 再提交 → 通过
    assert client.post(f"{API}/{sid}/submit", headers=admin).status_code == 200
    ok = (
        client.post(f"{API}/{sid}/review", json={"action": "approve"}, headers=admin).json()["data"]
    )
    assert ok["status"] == "approved"
    assert len(ok["statusLogs"]) == 4

    # 只改标题 / 追加引用不算改正文：已通过状态保持不变、不写退回流水
    kept = client.put(
        f"{API}/{sid}", json={"title": TITLE_PREFIX + "审核改标题"}, headers=admin
    )
    assert kept.status_code == 200, kept.text
    assert kept.json()["data"]["status"] == "approved"
    kept_detail = client.get(f"{API}/{sid}", headers=admin).json()["data"]
    assert len(kept_detail["statusLogs"]) == 4

    # 通过后再改正文 → 自动退回待审
    upd = client.put(f"{API}/{sid}", json={"body": _body("改过的句子")}, headers=admin)
    assert upd.status_code == 200
    assert upd.json()["data"]["status"] == "pending_review"
    detail = client.get(f"{API}/{sid}", headers=admin).json()["data"]
    assert detail["statusLogs"][-1]["fromStatus"] == "approved"
    assert detail["statusLogs"][-1]["toStatus"] == "pending_review"


def test_submit_and_review_permissions(client: TestClient, clean_scripts: None) -> None:
    admin = admin_headers(client)
    perms = ["teardown:read", "teardown:analyze", "teardown:manage", "page:teardown-scripts"]
    owner = _user_headers(client, admin, perms)
    other = _user_headers(client, admin, perms)
    reader = _user_headers(client, admin, ["teardown:read", "page:teardown-scripts"])
    made = client.post(
        API, json={"title": TITLE_PREFIX + "权限审核", "body": _body("句")}, headers=owner
    ).json()["data"]
    sid = made["id"]
    assert client.post(f"{API}/{sid}/submit", headers=other).status_code == 403
    assert client.post(f"{API}/{sid}/submit", headers=reader).status_code == 403
    assert client.post(f"{API}/{sid}/submit", headers=owner).status_code == 200
    assert (
        client.post(f"{API}/{sid}/review", json={"action": "approve"}, headers=reader).status_code
        == 403
    )
    assert (
        client.post(f"{API}/{sid}/review", json={"action": "approve"}, headers=other).status_code
        == 200
    )

def test_shot_reference_flag_roundtrip(client: TestClient, clean_scripts: None) -> None:
    headers = admin_headers(client)
    created = client.post(
        API,
        json={
            "title": TITLE_PREFIX + "参考行",
            "body": {
                "shots": [
                    {
                        "index": 1,
                        "segment": "痛点共情",
                        "voiceover": "参考句",
                        "reference": True,
                    },
                    {"index": 2, "segment": "卖点强化", "voiceover": "自己写的"},
                ]
            },
        },
        headers=headers,
    )
    assert created.status_code == 201, created.text
    data = created.json()["data"]
    assert data["body"]["shots"][0]["reference"] is True
    assert data["body"]["shots"][1]["reference"] is False
    detail = client.get(f"{API}/{data['id']}", headers=headers).json()["data"]
    assert detail["body"]["shots"][0]["reference"] is True


def test_shot_reference_source_roundtrip(client: TestClient, clean_scripts: None) -> None:
    headers = admin_headers(client)
    source = {
        "reportId": "rep-1",
        "itemId": "item-1",
        "kind": "shot",
        "shotId": "shot-b",
        "shotIndex": 2,
        "segmentIndex": 1,
        "label": "镜 2",
        "excerpt": "喂完奶胸型回不去？",
    }
    created = client.post(
        API,
        json={
            "title": TITLE_PREFIX + "参考来源",
            "body": {
                "shots": [
                    {
                        "index": 1,
                        "segment": "痛点共情",
                        "voiceover": "",
                        "referenceSource": source,
                    }
                ]
            },
        },
        headers=headers,
    )
    assert created.status_code == 201, created.text
    data = created.json()["data"]
    assert data["body"]["shots"][0]["referenceSource"] == source
    sid = data["id"]
    detail = client.get(f"{API}/{sid}", headers=headers).json()["data"]
    assert detail["body"]["shots"][0]["referenceSource"] == source
    cleared = client.put(
        f"{API}/{sid}",
        json={
            "body": {
                "shots": [
                    {
                        "index": 1,
                        "segment": "痛点共情",
                        "voiceover": "",
                        "referenceSource": None,
                    }
                ]
            }
        },
        headers=headers,
    )
    assert cleared.status_code == 200, cleared.text
    assert cleared.json()["data"]["body"]["shots"][0].get("referenceSource") is None


def test_reference_stale_and_item_title(client: TestClient, clean_scripts: None) -> None:
    admin = admin_headers(client)
    item_id = "sl-item-" + suffix()
    report_id = "sl-rep-" + suffix()

    async def seed() -> None:
        async with get_session_factory()() as session:
            session.add(TeardownItem(id=item_id, title="菜菜开箱原视频静"))
            session.add(
                TeardownReport(
                    id=report_id,
                    item_id=item_id,
                    template_id="builtin",
                    template_snapshot={},
                    status="succeeded",
                    result={
                        "shots": [
                            {"index": 1, "shot_id": "shot-a", "start_sec": 0, "end_sec": 4},
                            {"index": 2, "shot_id": "shot-b", "start_sec": 4, "end_sec": 9},
                        ],
                        "structure_segments": [
                            {"index": 0, "label": "痛点共情", "start_sec": 0, "end_sec": 4},
                            {"index": 1, "label": "卖点强化", "start_sec": 4, "end_sec": 9},
                        ],
                    },
                )
            )
            await session.commit()

    asyncio.run(seed())
    try:
        created = client.post(
            API,
            json={
                "title": TITLE_PREFIX + "引用",
                "body": _body("句"),
                "references": [
                    {
                        "reportId": report_id,
                        "itemId": item_id,
                        "kind": "shot",
                        "shotId": "shot-a",
                        "segmentIndex": 1,
                        "label": "镜 1",
                        "excerpt": "第一句",
                    },
                    {
                        "reportId": report_id,
                        "itemId": item_id,
                        "kind": "segment",
                        "segmentIndex": 1,
                        "label": "卖点强化",
                    },
                    {"reportId": "nope-report", "itemId": item_id, "kind": "shot", "shotId": "x"},
                ],
            },
            headers=admin,
        ).json()["data"]
        datum = client.get(f"{API}/{created['id']}", headers=admin).json()["data"]
        refs = datum["references"]
        assert refs[0]["stale"] is False
        assert refs[0]["itemTitle"] == "菜菜开箱原视频静"
        assert refs[1]["stale"] is False
        assert refs[2]["stale"] is True

        async def resplit() -> None:
            async with get_session_factory()() as session:
                rep = await session.get(TeardownReport, report_id)
                assert rep is not None
                rep.result = {
                    "shots": [{"index": 1, "shot_id": "shot-new", "start_sec": 0, "end_sec": 9}],
                    "structure_segments": [{"index": 0, "label": "痛点共情"}],
                }
                await session.commit()

        # 报告重拆后镜头编号对不上 → 引用失效
        asyncio.run(resplit())
        after = client.get(f"{API}/{created['id']}", headers=admin).json()["data"]
        assert after["references"][0]["stale"] is True
        assert after["references"][1]["stale"] is True
    finally:
        async def cleanup() -> None:
            async with get_session_factory()() as session:
                rep = await session.get(TeardownReport, report_id)
                if rep is not None:
                    await session.delete(rep)
                it = await session.get(TeardownItem, item_id)
                if it is not None:
                    await session.delete(it)
                await session.commit()

        asyncio.run(cleanup())


def test_dispatch_task_flow(client: TestClient, clean_scripts: None) -> None:
    admin = admin_headers(client)
    perms = ["teardown:read", "teardown:analyze", "teardown:manage", "page:teardown-scripts"]
    owner = _user_headers(client, admin, perms)
    reader = _user_headers(client, admin, ["teardown:read", "page:teardown-scripts"])
    owner_id = client.get("/api/v1/identity/me", headers=owner).json()["data"]["id"]

    made = client.post(
        API, json={"title": TITLE_PREFIX + "派发", "body": _body("句")}, headers=owner
    ).json()["data"]
    sid = made["id"]
    payload = {"kind": "shoot", "dueDate": "2027-01-10", "note": "先拍口播"}

    # 草稿 / 待审不能派发
    assert client.post(f"{API}/{sid}/tasks", json=payload, headers=owner).status_code == 409
    assert client.post(f"{API}/{sid}/submit", headers=owner).status_code == 200
    assert client.post(f"{API}/{sid}/tasks", json=payload, headers=owner).status_code == 409
    assert (
        client.post(f"{API}/{sid}/review", json={"action": "approve"}, headers=admin).status_code
        == 200
    )

    # 非法执行方 / 非法日期 / 越权都不能派发
    assert (
        client.post(
            f"{API}/{sid}/tasks", json={**payload, "kind": "dance"}, headers=owner
        ).status_code
        == 422
    )
    assert (
        client.post(
            f"{API}/{sid}/tasks", json={**payload, "dueDate": "2027/01/10"}, headers=owner
        ).status_code
        == 400
    )
    assert client.post(f"{API}/{sid}/tasks", json=payload, headers=reader).status_code == 403

    created = client.post(f"{API}/{sid}/tasks", json=payload, headers=owner)
    assert created.status_code == 200, created.text
    task = created.json()["data"]["tasks"][0]
    assert task["kind"] == "shoot"
    assert task["status"] == "queued" and task["dueDate"] == "2027-01-10"
    assert task["note"] == "先拍口播" and task["createdBy"] == owner_id
    assert task["logs"][0]["fromStatus"] == "" and task["logs"][0]["toStatus"] == "queued"
    assert task["logs"][0]["actorName"]

    # 拍摄与剪辑都可以派，按派发先后列出
    both = client.post(
        f"{API}/{sid}/tasks", json={"kind": "edit", "dueDate": "", "note": ""}, headers=owner
    ).json()["data"]["tasks"]
    assert [(t["kind"], t["status"]) for t in both] == [("shoot", "queued"), ("edit", "queued")]

    # 状态流转写流水
    moved = client.patch(
        f"{API}/{sid}/tasks/{task['id']}",
        json={"status": "in_progress", "note": "已开机"},
        headers=owner,
    )
    assert moved.status_code == 200, moved.text
    t2 = moved.json()["data"]["tasks"][0]
    assert t2["status"] == "in_progress"
    assert len(t2["logs"]) == 2
    assert t2["logs"][-1]["fromStatus"] == "queued" and t2["logs"][-1]["toStatus"] == "in_progress"
    assert t2["logs"][-1]["note"] == "已开机"

    # 只改截止 / 备注：不产生状态流水
    patched = client.patch(
        f"{API}/{sid}/tasks/{task['id']}",
        json={"dueDate": "2027-01-15", "note": "改期"},
        headers=owner,
    ).json()["data"]["tasks"][0]
    assert patched["dueDate"] == "2027-01-15" and patched["note"] == "改期"
    assert len(patched["logs"]) == 2

    # 非法状态 / 找不到任务 / 跨脚本 / 越权
    assert (
        client.patch(
            f"{API}/{sid}/tasks/{task['id']}", json={"status": "done"}, headers=owner
        ).status_code
        == 422
    )
    assert (
        client.patch(
            f"{API}/{sid}/tasks/nope", json={"status": "submitted"}, headers=owner
        ).status_code
        == 404
    )
    other_sid = client.post(
        API, json={"title": TITLE_PREFIX + "另一条", "body": _body("句")}, headers=owner
    ).json()["data"]["id"]
    assert (
        client.patch(
            f"{API}/{other_sid}/tasks/{task['id']}", json={"status": "cancelled"}, headers=owner
        ).status_code
        == 404
    )
    assert (
        client.patch(
            f"{API}/{sid}/tasks/{task['id']}", json={"status": "cancelled"}, headers=reader
        ).status_code
        == 403
    )

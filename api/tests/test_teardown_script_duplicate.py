"""实时查重（任务 12）：库内脚本分镜 / 拆解报告句子的相似匹配与阈值口径。"""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from typing import Any

import pytest
from auth_support import admin_headers, login, suffix
from fastapi.testclient import TestClient
from sqlalchemy import delete

from db.session import get_session_factory
from modules.teardown.models import (
    TeardownCreativeScript,
    TeardownItem,
    TeardownReport,
    TeardownScriptStatusLog,
    TeardownScriptVideo,
    TeardownSegmentModule,
)
from modules.teardown.script_duplicate import check_duplicates
from modules.teardown.script_library_schema import DuplicateCheckIn, DuplicateCheckLineIn
from modules.teardown.script_reference import rebuild_report_index
from modules.teardown.similarity import TEXT_MIN_SIMILARITY, text_fingerprint, text_similarity

API = "/api/v1/teardown/creative-scripts"
CHECK = API + "/duplicate-check"
ITEM_PREFIX = "dupitem"
REPORT_PREFIX = "duprep"


def _seed_ref(label: str, transcript: str, title: str = "参考视频") -> None:
    token = suffix()
    item_id = f"{ITEM_PREFIX}{token}"
    report_id = f"{REPORT_PREFIX}{token}"
    result: dict[str, Any] = {
        "transcript_language": "zh",
        "translated": True,
        "transcript_segments": [],
        "shots": [
            {
                "index": 1,
                "shot_id": "sh-1",
                "segment_index": 0,
                "start_sec": 0.0,
                "end_sec": 4.0,
                "transcript_zh": transcript,
                "on_screen_text": [],
                "function_tags": [],
                "fields": {},
            }
        ],
        "structure_segments": [
            {"index": 0, "label": label, "stage": "opening", "start_sec": 0.0, "end_sec": 4.0}
        ],
        "video_fields": [],
        "video_tags": [],
        "warnings": [],
    }

    async def run() -> None:
        async with get_session_factory()() as session:
            session.add(TeardownItem(id=item_id, title=title))
            session.add(
                TeardownReport(
                    id=report_id,
                    item_id=item_id,
                    template_id="builtin",
                    template_snapshot={"name": "参考图式创意拆解"},
                    status="succeeded",
                    result=result,
                )
            )
            await rebuild_report_index(
                session, report_id=report_id, item_id=item_id, result=result
            )
            await session.commit()

    asyncio.run(run())


def _wipe_refs() -> None:
    async def run() -> None:
        async with get_session_factory()() as session:
            await session.execute(
                delete(TeardownSegmentModule).where(
                    TeardownSegmentModule.item_id.like(ITEM_PREFIX + "%")
                )
            )
            await session.execute(
                delete(TeardownReport).where(TeardownReport.item_id.like(ITEM_PREFIX + "%"))
            )
            await session.execute(
                delete(TeardownItem).where(TeardownItem.id.like(ITEM_PREFIX + "%"))
            )
            await session.commit()

    asyncio.run(run())


@pytest.fixture()
def clean_duplicate() -> Iterator[None]:
    _wipe_refs()
    try:
        yield
    finally:
        _wipe_refs()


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
                    delete(TeardownScriptStatusLog).where(
                        TeardownScriptStatusLog.script_id.in_(script_ids)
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
    code = "dup" + suffix()
    role = client.post(
        "/api/v1/identity/roles",
        json={"code": code, "name": code, "permissions": perms},
        headers=admin,
    )
    assert role.status_code == 201, role.text
    created = client.post(
        "/api/v1/identity/users",
        json={
            "username": code,
            "password": "pass-12345",
            "displayName": code,
            "roleIds": [role.json()["data"]["id"]],
        },
        headers=admin,
    )
    assert created.status_code == 201, created.text
    return login(client, code, "pass-12345")


def test_duplicate_check_matches_script_and_sentence(
    client: TestClient, clean_duplicate: None
) -> None:
    admin = admin_headers(client)
    _seed_ref("痛点共情", "喂完奶胸型回不去吗？")
    _seed_ref("卖点强化", "完全无关的一句话")
    created: list[str] = []
    try:
        s1 = client.post(
            API,
            json={
                "title": "撞车脚本",
                "body": {
                    "shots": [
                        {
                            "index": 1,
                            "segment": "痛点共情",
                            "voiceover": "喂完奶胸型回不去",
                        },
                        {"index": 2, "segment": "卖点强化", "voiceover": "今天天气不错适合散步"},
                    ]
                },
            },
            headers=admin,
        )
        assert s1.status_code == 201, s1.text
        s1_id = s1.json()["data"]["id"]
        created.append(s1_id)
        s2 = client.post(
            API,
            json={
                "title": "独有台词",
                "body": {"shots": [{"index": 1, "voiceover": "这是一句独有的台词呀"}]},
            },
            headers=admin,
        )
        assert s2.status_code == 201, s2.text
        s2_id = s2.json()["data"]["id"]
        created.append(s2_id)

        resp = client.post(
            CHECK,
            json={
                "lines": [
                    {"shotIndex": 1, "segment": "痛点共情", "voiceover": "喂完奶胸型回不去"},
                    {"shotIndex": 2, "voiceover": "保温杯轻巧便携"},
                    {"shotIndex": 3, "voiceover": "好"},
                ]
            },
            headers=admin,
        )
        assert resp.status_code == 200, resp.text
        items = resp.json()["data"]["items"]
        assert [it["shotIndex"] for it in items] == [1, 2, 3]
        first = items[0]["matches"]
        kinds = {(m["kind"], m["scriptId"] or m["reportId"]) for m in first}
        assert ("script", s1_id) in kinds
        assert any(m["kind"] == "sentence" for m in first)
        script_match = next(m for m in first if m["kind"] == "script" and m["scriptId"] == s1_id)
        assert script_match["similarity"] == 1.0
        assert script_match["scriptTitle"] == "撞车脚本" and script_match["shotIndex"] == 1
        sent_match = next(m for m in first if m["kind"] == "sentence")
        expected = round(
            text_similarity(
                text_fingerprint("喂完奶胸型回不去"),
                text_fingerprint("喂完奶胸型回不去吗？"),
            ),
            4,
        )
        assert sent_match["similarity"] == expected
        assert sent_match["similarity"] >= TEXT_MIN_SIMILARITY
        assert sent_match["itemTitle"] == "参考视频"
        assert sent_match["segmentLabel"] == "痛点共情"
        assert sent_match["text"] == "喂完奶胸型回不去吗？"
        # 顺序按相似度降序
        assert [m["similarity"] for m in first] == sorted(
            [m["similarity"] for m in first], reverse=True
        )
        # 无撞车 / 太短的行不给候选
        assert items[1]["matches"] == []
        assert items[2]["matches"] == []

        # 排除自己：查自己脚本的台词不报这条脚本
        own = client.post(
            CHECK,
            json={
                "scriptId": s2_id,
                "lines": [{"shotIndex": 1, "voiceover": "这是一句独有的台词呀"}],
            },
            headers=admin,
        )
        assert own.status_code == 200, own.text
        own_matches = own.json()["data"]["items"][0]["matches"]
        assert all(m["scriptId"] != s2_id for m in own_matches)

        # 权限：有读权限能查，没有读权限 403
        reader = _user_headers(client, admin, ["teardown:read", "page:teardown-scripts"])
        body = {"lines": [{"shotIndex": 1, "voiceover": "喂完奶胸型回不去"}]}
        assert client.post(CHECK, json=body, headers=reader).status_code == 200
        no_perm = _user_headers(client, admin, [])
        assert client.post(CHECK, json=body, headers=no_perm).status_code == 403
        assert client.post(CHECK, json={"lines": []}, headers=admin).json()["data"]["items"] == []
    finally:
        _wipe_scripts(created)


def test_duplicate_check_service_direct_returns_empty_for_short_lines(
    clean_duplicate: None,
) -> None:
    async def run() -> None:
        async with get_session_factory()() as session:
            out = await check_duplicates(
                session,
                DuplicateCheckIn(
                    lines=[
                        DuplicateCheckLineIn(shot_index=1, voiceover="  "),
                        DuplicateCheckLineIn(shot_index=2, voiceover="好的"),
                    ]
                ),
            )
            assert [it.shot_index for it in out.items] == [1, 2]
            assert all(it.matches == [] for it in out.items)

    asyncio.run(run())

"""拼装生成（任务 11）：卡审规则、脱敏、语速/合规重试与落草稿。"""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from types import SimpleNamespace
from typing import Any

import pytest
from auth_support import admin_headers, login, suffix
from fastapi.testclient import TestClient
from sqlalchemy import delete, func, select

from db.session import get_session_factory
from modules.teardown.models import (
    TeardownCompetitor,
    TeardownCreativeScript,
    TeardownItem,
    TeardownProduct,
    TeardownReport,
    TeardownScriptStatusLog,
    TeardownSegmentModule,
)
from modules.teardown.script_audit import audit_messages, audit_script_shots
from modules.teardown.script_reference import rebuild_report_index

API = "/api/v1/teardown/creative-scripts"
ITEM_PREFIX = "asmitem"
REPORT_PREFIX = "asmrep"
COMPETITOR = "某某品牌"
OWN_PRODUCT = "暖暖杯"


def _result(label: str, transcript: str) -> dict[str, Any]:
    return {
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
                "function_tags": [{"tag_id": "f1", "name": "痛点"}],
                "fields": {},
            }
        ],
        "structure_segments": [
            {"index": 0, "label": label, "stage": "opening", "start_sec": 0.0, "end_sec": 4.0}
        ],
        "video_fields": [{"key": "hook_5s", "label": "前 5 秒钩子", "value": "旧钩子"}],
        "video_tags": [{"group_name": "手法·开头", "tags": [{"tag_id": "t1", "name": "悬念"}]}],
        "warnings": [],
    }


def _seed_module(
    *,
    suffix_text: str,
    label: str,
    transcript: str,
    title: str = "参考视频",
) -> str:
    token = suffix()
    item_id = f"{ITEM_PREFIX}{suffix_text}{token}"
    report_id = f"{REPORT_PREFIX}{suffix_text}{token}"
    result = _result(label, transcript)

    async def run() -> str:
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
            module_id = await session.scalar(
                select(TeardownSegmentModule.id).where(
                    TeardownSegmentModule.report_id == report_id
                )
            )
            assert module_id
            return str(module_id)

    return asyncio.run(run())


@pytest.fixture()
def clean_assemble() -> Iterator[None]:
    async def wipe() -> None:
        async with get_session_factory()() as session:
            await session.execute(
                delete(TeardownCompetitor).where(TeardownCompetitor.name == COMPETITOR)
            )
            await session.execute(
                delete(TeardownProduct).where(
                    TeardownProduct.name.in_([OWN_PRODUCT, "雨范" + OWN_PRODUCT])
                )
            )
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

    asyncio.run(wipe())
    try:
        yield
    finally:
        asyncio.run(wipe())


def _wipe_scripts(script_ids: list[str]) -> None:
    async def run() -> None:
        async with get_session_factory()() as session:
            if script_ids:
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


def _count_scripts() -> int:
    async def run() -> int:
        async with get_session_factory()() as session:
            return int(
                (
                    await session.execute(
                        select(func.count()).select_from(TeardownCreativeScript)
                    )
                ).scalar_one()
            )

    return asyncio.run(run())


def _setup_llm(monkeypatch: pytest.MonkeyPatch, outputs: list[Any]) -> dict[str, Any]:
    """替换 LLM 配置与调用：按顺序返回 outputs，记录每次 messages。"""
    from modules.teardown import script_assemble

    state: dict[str, Any] = {"calls": []}
    cfg = SimpleNamespace(
        model="test/text",
        system_prompt="system",
        user_prompt_template=script_assemble.defaults_for("assemble").user_prompt_template,
        temperature=0.0,
        max_tokens=2000,
        fallbacks=(),
        fallback_model="",
    )

    async def fake_call(model: str, messages: list[Any], **kwargs: Any) -> tuple[Any, int]:
        state["calls"].append(list(messages))
        item = outputs[min(len(state["calls"]) - 1, len(outputs) - 1)]
        if isinstance(item, Exception):
            raise item
        return item, 0

    monkeypatch.setattr(script_assemble, "runtime_config", lambda *a, **k: cfg)
    monkeypatch.setattr(script_assemble, "saved_model", lambda *a, **k: "test/text")
    monkeypatch.setattr(script_assemble, "_call_json_retry", fake_call)

    async def states(_session: Any) -> dict[str, Any]:
        return {}

    monkeypatch.setattr(script_assemble, "read_all_feature_states", states)
    return state


def _parsed(shots: list[dict[str, Any]], title: str = "拼装-脚本") -> dict[str, Any]:
    return {"title": title, "summary": "拼装", "shots": shots}


def _shot(
    index: int, segment: str, duration: float, voiceover: str, visual: str = "产品静物摆拍"
) -> dict[str, Any]:
    return {
        "index": index,
        "segment": segment,
        "durationSec": duration,
        "speaker": "女声",
        "voiceover": voiceover,
        "visualPrompt": visual,
    }


def _user_headers(client: TestClient, admin: dict[str, str], perms: list[str]) -> dict[str, str]:
    code = "asmrole" + suffix()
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


def test_audit_rules_cover_card_review_points() -> None:
    shots = [
        {
            "index": 1,
            "voiceover": "小A都聚出B罩杯，收副乳还能久穿塑形",
            "visualPrompt": "真人模特贴身展示产品",
        },
        {
            "index": 2,
            "voiceover": "到手价只要99元，顶级好物，加微信领券",
            "visualPrompt": "俯拍胸部特写",
        },
        {"index": 3, "voiceover": "今天天气不错，适合出门散步。", "visualPrompt": "产品静物摆拍"},
    ]
    hits = audit_script_shots(shots)
    rule_ids = {h["ruleId"] for h in hits}
    for expected in (
        "cup_upgrade",
        "reshape_claim",
        "real_person_underwear",
        "extreme_word",
        "traffic_diversion",
        "low_angle_body",
    ):
        assert expected in rule_ids
    assert all(h["shotIndex"] in (1, 2) for h in hits)
    assert all(h["suggestion"] for h in hits)
    text = audit_messages(hits)
    assert "第1镜" in text and "建议：" in text
    # 未命中干净句子
    assert not [h for h in hits if h["shotIndex"] == 3]

    # 品牌词：自家产品/旧品牌落在 allow_terms 里放行；竞品名命中
    hits2 = audit_script_shots(
        [{"index": 1, "voiceover": "雨范暖暖杯比某某品牌好用"}],
        brand_terms=["某某品牌"],
        allow_terms=["雨范暖暖杯"],
    )
    brand_hits = [h for h in hits2 if h["ruleId"] == "brand"]
    assert [h["matched"] for h in brand_hits] == ["某某品牌"]


def test_assemble_brief_length_limits_are_enforced() -> None:
    from pydantic import ValidationError

    from modules.teardown.script_library_schema import CreativeScriptAssembleIn

    ok = CreativeScriptAssembleIn.model_validate(
        {"moduleIds": ["m1"], "brief": {"productName": "x" * 80}}
    )
    assert ok.brief.product_name == "x" * 80
    with pytest.raises(ValidationError):
        CreativeScriptAssembleIn.model_validate(
            {"moduleIds": ["m1"], "brief": {"productName": "x" * 81}}
        )
    with pytest.raises(ValidationError):
        CreativeScriptAssembleIn.model_validate(
            {"moduleIds": ["m1"], "brief": {"insightNotes": ["n"] * 21}}
        )


def test_creative_body_truncates_oversized_shot_text() -> None:
    from modules.teardown.script_assemble import _creative_body

    parsed = {
        "shots": [
            {
                "segment": "开头",
                "durationSec": 5,
                "speaker": "主播",
                "voiceover": "台" * 2500,
                "visualPrompt": "画" * 2600,
            }
        ]
    }
    normalized = {"shots": [{"voiceover": "台" * 2500, "visual_prompt": "画" * 2600}]}
    body = _creative_body(parsed, normalized, allowed_labels={"开头"})
    shot = body["shots"][0]
    assert shot["segment"] == "开头"
    assert len(shot["voiceover"]) == 2000
    assert len(shot["visualPrompt"]) == 2000


def test_assemble_generates_sanitized_draft_with_references(
    client: TestClient, clean_assemble: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    headers = admin_headers(client)
    competitor = TeardownCompetitor(name=COMPETITOR, status="active")
    product = TeardownProduct(name=OWN_PRODUCT)

    async def seed_names() -> None:
        async with get_session_factory()() as session:
            session.add(competitor)
            session.add(product)
            await session.commit()

    asyncio.run(seed_names())
    m1 = _seed_module(
        suffix_text="a",
        label="痛点共情",
        transcript="文胸只要99元真的舒服吗？",
        title="参考A",
    )
    m2 = _seed_module(suffix_text="b", label="卖点强化", transcript="赶紧下单吧。", title="参考B")
    state = _setup_llm(
        monkeypatch,
        [
            _parsed(
                [
                    _shot(1, "痛点共情", 4, "喝水也能有仪式感吗？", "产品静物摆拍在木桌上"),
                    _shot(2, "卖点强化", 4, "轻巧便携，出门带着很方便。", "手持产品走在街头"),
                ],
                title="拼装-保温杯口播",
            )
        ],
    )
    created: list[str] = []
    try:
        resp = client.post(
            f"{API}/assemble",
            json={
                "moduleIds": [m1, m2],
                "brief": {
                    "productName": OWN_PRODUCT,
                    "sellingPoints": "轻巧\n保温",
                    "audience": "上班族",
                    "durationSec": 0,
                },
            },
            headers=headers,
        )
        assert resp.status_code == 201, resp.text
        data = resp.json()["data"]
        created.append(data["id"])
        assert data["title"] == "拼装-保温杯口播" and data["status"] == "draft"
        shots = data["body"]["shots"]
        assert [s["segment"] for s in shots] == ["痛点共情", "卖点强化"]
        assert shots[0]["voiceover"] == "喝水也能有仪式感吗？"
        assert shots[0]["visualPrompt"] == "产品静物摆拍在木桌上"
        assert shots[0]["reference"] is False
        refs = data["references"]
        assert len(refs) == 2
        assert {r["label"] for r in refs} == {"痛点共情", "卖点强化"}
        assert refs[0]["stale"] is False and refs[0]["itemTitle"]
        # 参考素材脱敏：旧品牌/旧内衣词/旧价格不进提示词
        assert len(state["calls"]) == 1
        user_content = state["calls"][0][-1].content
        assert "文胸" not in user_content
        assert "只要99元" not in user_content
        assert "\"label\": \"痛点共情\"" in user_content
        # 自家产品名放行：brief 用带旧品牌的自家产品名也合规
        m3 = _seed_module(suffix_text="c", label="痛点共情", transcript="普通一句。")
        state2 = _setup_llm(
            monkeypatch,
            [_parsed([_shot(1, "痛点共情", 3, "雨范暖暖杯用着很舒服。", "产品静物摆拍")])],
        )
        own = client.post(
            f"{API}/assemble",
            json={"moduleIds": [m3], "brief": {"productName": "雨范" + OWN_PRODUCT}},
            headers=headers,
        )
        assert own.status_code == 201, own.text
        created.append(own.json()["data"]["id"])
        assert len(state2["calls"]) == 1
    finally:
        _wipe_scripts(created)


def test_assemble_speech_retry_then_success_and_over_15s(
    client: TestClient, clean_assemble: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    headers = admin_headers(client)
    module_id = _seed_module(suffix_text="d", label="痛点共情", transcript="普通一句。")
    state = _setup_llm(
        monkeypatch,
        [
            _parsed([_shot(1, "痛点共情", 2, "这一句台词特别特别长根本念不完的样子")]),
            _parsed(
                [
                    _shot(1, "痛点共情", 4, "短句一。", "产品静物摆拍"),
                    _shot(2, "痛点共情", 4, "短句二。", "手持产品展示"),
                ]
            ),
        ],
    )
    created: list[str] = []
    try:
        # 未指定目标时长：2 秒镜 18 字超语速 → 带提示重试一次，取第二版
        resp = client.post(
            f"{API}/assemble",
            json={"moduleIds": [module_id], "brief": {"productName": OWN_PRODUCT}},
            headers=headers,
        )
        assert resp.status_code == 201, resp.text
        data = resp.json()["data"]
        created.append(data["id"])
        assert len(state["calls"]) == 2
        retry_msg = state["calls"][1][-1].content
        assert "口播语速超出 5 字/秒" in retry_msg
        assert [s["voiceover"] for s in data["body"]["shots"]] == ["短句一。", "短句二。"]

        # 目标时长 32 秒超过同款复刻的 15 秒上限：整条脚本不受它限制
        state2 = _setup_llm(
            monkeypatch,
            [
                _parsed(
                    [
                        _shot(1, "痛点共情", 4, "短句一。", "产品静物摆拍"),
                        _shot(2, "痛点共情", 4, "短句二。", "手持产品展示"),
                    ]
                )
            ],
        )
        long_resp = client.post(
            f"{API}/assemble",
            json={
                "moduleIds": [module_id],
                "brief": {"productName": OWN_PRODUCT, "durationSec": 32},
            },
            headers=headers,
        )
        assert long_resp.status_code == 201, long_resp.text
        long_data = long_resp.json()["data"]
        created.append(long_data["id"])
        assert len(state2["calls"]) == 1
        durations = [s["durationSec"] for s in long_data["body"]["shots"]]
        assert abs(sum(durations) - 32.0) < 0.11
        assert max(durations) > 15
    finally:
        _wipe_scripts(created)


def test_assemble_compliance_block_and_permissions(
    client: TestClient, clean_assemble: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    headers = admin_headers(client)
    module_id = _seed_module(suffix_text="e", label="痛点共情", transcript="普通一句。")

    async def seed_competitor() -> None:
        async with get_session_factory()() as session:
            session.add(TeardownCompetitor(name=COMPETITOR, status="active"))
            await session.commit()

    asyncio.run(seed_competitor())
    # 两版都违规：第一版极限词 + 导流，第二版竞品名，重试后仍命中 → 400 不落草稿
    state = _setup_llm(
        monkeypatch,
        [
            _parsed([_shot(1, "痛点共情", 6, "顶级好物，加微信领券")]),
            _parsed([_shot(1, "痛点共情", 6, "某某品牌用着不错。")]),
        ],
    )
    before = _count_scripts()
    resp = client.post(
        f"{API}/assemble",
        json={"moduleIds": [module_id], "brief": {"productName": OWN_PRODUCT}},
        headers=headers,
    )
    assert resp.status_code == 400, resp.text
    message = resp.json()["message"]
    assert "未保存草稿" in message
    assert "某某品牌" in message
    assert len(state["calls"]) == 2
    assert "合规/卡审风险" in state["calls"][1][-1].content
    assert _count_scripts() == before
    # 未选模块 / 不存在的模块 / 无拆解权限
    assert (
        client.post(
            f"{API}/assemble", json={"moduleIds": [], "brief": {}}, headers=headers
        ).status_code
        == 422
    )
    missing = client.post(
        f"{API}/assemble",
        json={"moduleIds": ["nope"], "brief": {"productName": OWN_PRODUCT}},
        headers=headers,
    )
    assert missing.status_code == 400 and "模块不存在" in missing.json()["message"]
    reader = _user_headers(client, headers, ["teardown:read", "page:teardown-scripts"])
    denied = client.post(
        f"{API}/assemble",
        json={"moduleIds": [module_id], "brief": {"productName": OWN_PRODUCT}},
        headers=reader,
    )
    assert denied.status_code == 403

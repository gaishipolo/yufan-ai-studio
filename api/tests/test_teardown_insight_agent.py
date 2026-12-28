"""AI 洞察 Agent：工具只读性、引用校验、范围隔离、限额与接口流程测试。"""

from __future__ import annotations

import asyncio
import copy
import json
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select

from db.session import get_session_factory


def _llm_values() -> dict[str, str]:
    return {
        "LLM_TDTEST_BASE_URL": "https://example.com/v1",
        "LLM_TDTEST_API_KEY": "test-key",
        "LLM_TDTEST_MODELS": json.dumps(
            [{"id": "tdtest/text", "upstream": "t", "capabilities": ["text"]}]
        ),
        "LLM_MODEL_CHAIN": json.dumps(["tdtest/text"]),
    }


def _report_result(title: str = "视频") -> dict[str, Any]:
    return {
        "video_fields": [
            {"label": "5秒钩子", "value": "开头抛痛点"},
            {"label": "价格机制", "value": ["限时价", "直播间"]},
        ],
        "video_tags": [
            {
                "group_id": "g-form",
                "group_name": "创意形式",
                "tags": [{"tag_id": "t-14", "name": "口播"}],
            }
        ],
        "structure_segments": [
            {
                "index": 0,
                "label": "开头钩子",
                "stage": "opening",
                "start_sec": 0.0,
                "end_sec": 3.0,
                "tag_id": "t-04",
            },
            {
                "index": 1,
                "label": "卖点举证",
                "stage": "middle",
                "start_sec": 3.0,
                "end_sec": 10.0,
                "tag_id": "t-05",
            },
        ],
        "shots": [
            {
                "index": 1,
                "segment_index": 0,
                "start_sec": 0.0,
                "end_sec": 3.0,
                "transcript_zh": title + "开头台词",
                "transcript_original": "orig-1",
                "proven_selling_points": "夜间看得清",
                "on_screen_text": ["限时"],
                "function_tags": [{"tag_id": "t-34", "name": "产品展示"}],
                "fields": {"visual": "近景"},
            },
            {
                "index": 2,
                "segment_index": 1,
                "start_sec": 3.0,
                "end_sec": 10.0,
                "transcript_zh": title + "卖点台词",
                "transcript_original": "orig-2",
                "proven_selling_points": "实测对比",
                "on_screen_text": [],
                "function_tags": [{"tag_id": "t-36", "name": "效果对比"}],
                "fields": {"visual": "全景"},
            },
        ],
        "warnings": [],
    }


def _scope() -> Any:
    from modules.teardown.insights_agent import AgentScope

    vocab = {
        "tags": {
            "t-04": {"name": "开头钩子", "stage": "opening", "group_id": "g-structure"},
            "t-14": {"name": "口播", "stage": None, "group_id": "g-form"},
            "t-34": {"name": "产品展示", "stage": None, "group_id": "g-shot"},
            "t-36": {"name": "效果对比", "stage": None, "group_id": "g-shot"},
        },
        "groups": {"g-form": "创意形式", "g-structure": "结构段落", "g-shot": "镜头功能"},
    }
    return AgentScope(
        product_id="prod-1",
        competitor_id="",
        ownership_kind="",
        videos=[
            {
                "item_id": "it-a",
                "report_id": "repA",
                "title": "夜钓实测",
                "duration_sec": 10.0,
                "ownership_kind": "self",
                "product_id": "prod-1",
                "competitor_id": "",
                "updated_at": "2026-12-20T00:00:00+00:00",
                "result": _report_result("A"),
            },
            {
                "item_id": "it-b",
                "report_id": "repB",
                "title": "露营开箱",
                "duration_sec": 10.0,
                "ownership_kind": "competitor",
                "product_id": "prod-1",
                "competitor_id": "comp-1",
                "updated_at": "2026-12-21T00:00:00+00:00",
                "result": {
                    **_report_result("B"),
                    "video_tags": [],
                },
            },
        ],
        vocab=vocab,
    )


def test_agent_tools_are_read_only_and_return_program_numbers() -> None:
    from modules.teardown.insights_agent import (
        TOOL_DEFS,
        AgentTurnContext,
        build_agent_tools,
    )

    scope = _scope()
    before = copy.deepcopy(scope.videos)
    ctx = AgentTurnContext(scope=scope)
    tools, handlers = build_agent_tools(ctx)
    names = [t["function"]["name"] for t in TOOL_DEFS]
    assert names == [
        "list_videos",
        "read_breakdown",
        "tag_stats",
        "find_segments",
        "compare_groups",
        "compare_videos",
        "save_insight",
    ]
    assert [t["function"]["name"] for t in tools] == names
    assert set(handlers) == set(names)
    # 独立副本：修改返回值不会影响工具定义本身
    tools[0]["function"]["name"] = "mutated"
    assert TOOL_DEFS[0]["function"]["name"] == "list_videos"

    listed = handlers["list_videos"]({"limit": 10})
    assert listed["scope_total"] == 2 and listed["matched"] == 2 and listed["listed"] == 2
    rows = {v["id"]: v for v in listed["videos"]}
    assert rows["repA"]["cite"] == "[[repA]]"
    assert rows["repA"]["tagged"] is True and rows["repB"]["tagged"] is False
    assert rows["repA"]["formula"] == "开头钩子 → 卖点举证"
    assert listed["untagged_total"] == 1
    assert handlers["list_videos"]({"keyword": "露营"})["matched"] == 1
    assert handlers["list_videos"]({"report_ids": ["repB"]})["listed"] == 1
    assert handlers["list_videos"]({"limit": 1})["listed"] == 1

    detail = handlers["read_breakdown"]({"report_ids": ["repA", "missing"], "with_shots": True})
    assert len(detail["breakdowns"]) == 1 and detail["missing"] == ["missing"]
    assert "别编造" in detail["note"]
    b0 = detail["breakdowns"][0]
    assert b0["cite"] == "[[repA]]" and len(b0["shots"]) == 2
    assert b0["shots"][0]["transcript"] == "A开头台词"
    assert b0["shots"][0]["function_tags"] == ["产品展示"]
    assert b0["video_fields"][1]["value"] == "限时价、直播间"
    compact = handlers["read_breakdown"]({"report_ids": ["repA"], "with_shots": False})
    assert "shots" not in compact["breakdowns"][0]
    with pytest.raises(ValueError, match="report_ids 不能为空"):
        handlers["read_breakdown"]({})

    stats = handlers["tag_stats"]({})
    assert stats["count"] == 2 and stats["tagged"] == 1 and stats["untagged"] == 1
    assert stats["report_ids"] == ["repA", "repB"]
    assert stats["stats"]["total_videos"] == 2 and "videos" not in stats["stats"]
    assert stats["stats"]["function_tags"][0]["count"] == 2
    assert handlers["tag_stats"]({"keyword": "露营"})["count"] == 1
    assert handlers["tag_stats"]({"limit": 1})["count"] == 1
    with pytest.raises(ValueError, match="没有视频可统计"):
        handlers["tag_stats"]({"keyword": "不存在的词"})

    clips = handlers["find_segments"]({"stage": "opening"})
    assert clips["matched"] == 2 and len(clips["clips"]) == 2
    clip = clips["clips"][0]
    assert clip["cite"] == "[[repA#1]]" and clip["segment_label"] == "开头钩子"
    assert clip["transcript"] == "A开头台词" and clip["shot_from"] == 1
    assert handlers["find_segments"]({"segment_label": "卖点"})["matched"] == 2
    assert handlers["find_segments"]({"function_tag": "效果对比"})["clips"][0]["cite"] == (
        "[[repA#2]]"
    )
    assert handlers["find_segments"]({"keyword": "实测对比"})["matched"] == 2
    assert handlers["find_segments"]({"limit": 1})["shown"] == 1
    with pytest.raises(ValueError, match="stage 只能是"):
        handlers["find_segments"]({"stage": "bad"})

    groups = handlers["compare_groups"](
        {
            "a": {"label": "我方", "report_ids": ["repA"]},
            "b": {"label": "竞品", "report_ids": ["repB"]},
        }
    )
    assert groups["a"]["count"] == 1 and groups["a"]["tagged"] == 1
    assert groups["b"]["count"] == 1 and groups["b"]["untagged"] == 1
    assert groups["a"]["durations"]["avg"] == 10.0
    assert groups["diff"]["segments"] and groups["diff"]["video_tags"]
    assert groups["diff"]["durations"] == {"a_avg": 10.0, "b_avg": 10.0}
    assert groups["a"]["label"] == "我方"

    compared = handlers["compare_videos"]({"report_ids": ["repA", "repB"]})
    assert len(compared["sources"]) == 2
    src_a = compared["sources"][0]
    assert src_a["report_id"] == "repA" and src_a["blocks"]
    assert src_a["stats"]["total_duration_sec"] == 10.0
    assert src_a["blocks"][0]["shots"][0]["index"] == 1
    assert "不能作效果归因" in compared["note"]
    with pytest.raises(ValueError, match="两条不同视频"):
        handlers["compare_videos"]({"report_ids": ["repA", "repA"]})
    with pytest.raises(ValueError, match="两条不同视频"):
        handlers["compare_videos"]({"report_ids": ["repA"]})
    with pytest.raises(ValueError, match="不在当前筛选范围"):
        handlers["compare_videos"]({"report_ids": ["repA", "missing"]})

    with pytest.raises(ValueError, match="title 不能为空"):
        handlers["save_insight"]({"title": "   "})
    saved = handlers["save_insight"]({"title": "  我方口播共性  "})
    assert saved == {"saved": True, "title": "我方口播共性"}
    assert ctx.saved_title == "我方口播共性"
    # 所有工具调用后报告快照（只读）未被修改
    assert scope.videos == before


def test_validate_citations_keeps_valid_and_strips_invalid_markers() -> None:
    from modules.teardown.insights_agent import validate_citations

    scope = _scope()
    answer = "\n".join(
        [
            "- 共性：开头先抛痛点 [[repA#1]]。",
            "- 整条参考 [[repA]]。",
            "- 中段连续举证 [[repB#1-2]]。",
            "- 同一个引用不重复出卡 [[repA#1]]。",
            "- 编造编号 [[nope#1]]、镜头越界 [[repA#99]]、倒序 [[repA#2-1]]、格式错 [[repA#x]]、"
            "无视频 [[#1]]、中文名 [[视频名#1]]、空引用 [[]]。",
        ]
    )
    cleaned, cards, bad, warnings = validate_citations(answer, scope.videos)
    assert "[[repA#1]]" in cleaned and "[[repA]]" in cleaned and "[[repB#1-2]]" in cleaned
    for marker in (
        "[[nope#1]]",
        "[[repA#99]]",
        "[[repA#2-1]]",
        "[[repA#x]]",
        "[[#1]]",
        "[[视频名#1]]",
        "[[]]",
    ):
        assert marker not in cleaned
        assert marker in bad
        assert warnings == [f"已剔除无效引用：{m}" for m in bad]
    assert len(cards) == 3
    by_marker = {c["marker"]: c for c in cards}
    shot = by_marker["[[repA#1]]"]
    assert shot["report_id"] == "repA" and shot["item_id"] == "it-a"
    assert shot["from_shot"] == 1 and shot["to_shot"] == 1
    assert shot["start_sec"] == 0.0 and shot["end_sec"] == 3.0
    assert "A开头台词" in shot["transcript"]
    assert shot["proven_selling_points"] == "夜间看得清"
    assert shot["on_screen_text"] == "限时"
    assert "共性" in shot["reason"]
    whole = by_marker["[[repA]]"]
    assert whole["from_shot"] is None and whole["to_shot"] is None
    assert whole["end_sec"] == 10.0 and whole["ownership_kind"] == "self"
    rng = by_marker["[[repB#1-2]]"]
    assert rng["from_shot"] == 1 and rng["to_shot"] == 2
    assert rng["end_sec"] == 10.0 and "B卖点台词" in rng["transcript"]
    # 没有引用的回答原样返回（只去首尾空白）
    assert validate_citations("  没用引用  ", scope.videos) == ("没用引用", [], [], [])


@pytest.mark.asyncio
async def test_run_agent_turn_uses_tool_loop_and_validates_citations(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from infra.llm import LlmToolCall, LlmUsage
    from infra.llm.tool_loop import ToolLoopResult
    from modules.teardown import insights_agent, llm_settings
    from modules.teardown.insights_agent import run_agent_turn
    from modules.teardown.llm_settings import FeatureSettings, FeatureState

    monkeypatch.setattr(
        llm_settings, "get_resolver", lambda: SimpleNamespace(values=lambda: _llm_values())
    )
    scope = _scope()
    captured: dict[str, Any] = {}

    async def fake_loop(request: Any, **kwargs: Any) -> ToolLoopResult:
        captured["request"] = request
        captured["kwargs"] = kwargs
        handlers = kwargs["handlers"]
        handlers["save_insight"]({"title": " 存下来的洞察 "})
        handlers["list_videos"]({})
        return ToolLoopResult(
            text="共 2 条：开头都用痛点。[[repA#1]] 另有编造 [[bad#9]]",
            messages=(),
            model="tdtest/text",
            finish_reason="stop",
            usage=LlmUsage(10, 20, 30),
            rounds=2,
            tool_calls=(
                LlmToolCall("c1", "list_videos", '{"limit": 2}'),
                LlmToolCall("c2", "save_insight", '{"title":"存下来的洞察"}'),
                LlmToolCall("c3", "nope_tool", "{}"),
            ),
        )

    monkeypatch.setattr(insights_agent, "run_tool_loop", fake_loop)
    states = {
        "insight_agent": FeatureState(
            FeatureSettings(
                model="tdtest/text",
                system_prompt="SYS-AGENT",
                user_prompt_template=llm_settings.defaults_for(
                    "insight_agent"
                ).user_prompt_template,
            ),
            True,
        )
    }
    result = await run_agent_turn(
        scope=scope,
        history=[("上一问", "上一答")],
        question="这批视频有什么共性？",
        llm_settings=states,
    )
    assert captured["kwargs"]["max_rounds"] == insights_agent.AGENT_MAX_LLM_CALLS
    assert captured["kwargs"]["max_total_tokens"] == insights_agent.AGENT_MAX_TOTAL_TOKENS
    assert len(captured["kwargs"]["tools"]) == 7
    request = captured["request"]
    assert request.model == "tdtest/text"
    assert request.params["temperature"] == 0.2 and request.params["max_tokens"] == 6000
    assert [m.role for m in request.messages] == ["system", "user", "assistant", "user"]
    assert request.messages[0].content == "SYS-AGENT"
    assert "上一问" in str(request.messages[1].content)
    assert request.messages[2].content == "上一答"
    last_user = str(request.messages[3].content)
    assert "这批视频有什么共性？" in last_user and '"totalVideos": 2' in last_user

    assert result.answer == "共 2 条：开头都用痛点。[[repA#1]] 另有编造"
    assert [c["marker"] for c in result.cards] == ["[[repA#1]]"]
    assert result.bad_cites == ["[[bad#9]]"]
    assert result.warnings == ["已剔除无效引用：[[bad#9]]"]
    assert result.saved_title == "存下来的洞察"
    assert result.model == "tdtest/text" and result.llm_calls == 2
    assert result.usage == LlmUsage(10, 20, 30)
    assert [s["name"] for s in result.steps] == ["list_videos", "save_insight", "nope_tool"]
    assert result.steps[0]["label"] == "列视频" and result.steps[0]["state"] == "done"
    assert result.steps[0]["args_brief"] == "条数=2"
    assert result.steps[2]["state"] == "failed"

    # 自动选模型与配置不可用
    async def boom(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("不应调用模型")

    monkeypatch.setattr(insights_agent, "run_tool_loop", boom)
    monkeypatch.setattr(
        insights_agent, "select_models", lambda **kwargs: SimpleNamespace(text="")
    )
    with pytest.raises(ValueError, match="AI 洞察助手配置不可用"):
        await run_agent_turn(scope=scope, history=[], question="q", llm_settings={})
    monkeypatch.setattr(
        insights_agent, "select_models", lambda **kwargs: SimpleNamespace(text="tdtest/text")
    )
    with pytest.raises(AssertionError):
        await run_agent_turn(scope=scope, history=[], question="q", llm_settings={})


# ---------------- 接口 / worker 集成测试 ----------------

def _seed_items(items: list[dict[str, Any]]) -> None:
    from modules.teardown.models import TeardownItem, TeardownReport

    async def run() -> None:
        async with get_session_factory()() as session:
            for row in items:
                session.add(
                    TeardownItem(
                        id=row["item_id"],
                        owner_id="",
                        title=row["title"],
                        duration_sec=10.0,
                        storage_key="teardown/uploads/" + row["item_id"] + ".mp4",
                        cover_seed="seed",
                        ownership_kind=row.get("ownership_kind", ""),
                        product_id=row.get("product_id"),
                        competitor_id=row.get("competitor_id"),
                        import_status="ready",
                    )
                )
                session.add(
                    TeardownReport(
                        id=row["report_id"],
                        item_id=row["item_id"],
                        template_id="builtin",
                        template_revision=1,
                        template_name="模板",
                        template_snapshot={},
                        status="succeeded",
                        stage="done",
                        result=row.get("result") or _report_result(row["title"]),
                        warnings=[],
                    )
                )
            await session.commit()

    asyncio.run(run())


def _cleanup_items(items: list[dict[str, Any]]) -> None:
    from modules.teardown.models import TeardownItem, TeardownReport

    async def run() -> None:
        async with get_session_factory()() as session:
            for row in items:
                await session.execute(
                    delete(TeardownReport).where(TeardownReport.id == row["report_id"])
                )
                await session.execute(
                    delete(TeardownItem).where(TeardownItem.id == row["item_id"])
                )
            await session.commit()

    asyncio.run(run())


def _cleanup_agent(thread_ids: list[str]) -> None:
    from modules.teardown.models import (
        TeardownAgentInsight,
        TeardownAgentMessage,
        TeardownAgentThread,
    )

    async def run() -> None:
        async with get_session_factory()() as session:
            for tid in thread_ids:
                await session.execute(
                    delete(TeardownAgentInsight).where(TeardownAgentInsight.thread_id == tid)
                )
                await session.execute(
                    delete(TeardownAgentMessage).where(TeardownAgentMessage.thread_id == tid)
                )
                await session.execute(
                    delete(TeardownAgentThread).where(TeardownAgentThread.id == tid)
                )
            await session.commit()

    asyncio.run(run())


def _fake_result(
    *,
    answer: str,
    cards: list[dict[str, Any]] | None = None,
    bad_cites: list[str] | None = None,
    warnings: list[str] | None = None,
    saved_title: str = "",
) -> Any:
    from infra.llm import LlmUsage
    from modules.teardown.insights_agent import AgentTurnResult

    return AgentTurnResult(
        answer=answer,
        cards=cards or [],
        bad_cites=bad_cites or [],
        warnings=warnings or [],
        steps=[{"name": "list_videos", "label": "列视频", "args_brief": "", "state": "done"}],
        model="fake/model",
        llm_calls=2,
        usage=LlmUsage(10, 20, 30),
        duration_ms=12,
        saved_title=saved_title,
    )


def test_agent_thread_api_turn_history_saved_insight_and_scope(
    client: TestClient, api: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from infra.queue.base import Job
    from modules.teardown import worker as worker_module

    items = [
        {
            "item_id": "tdagentitem0000000000000001",
            "report_id": "tdagentreport00000000000001",
            "title": "我方夜钓实测",
            "ownership_kind": "self",
            "product_id": "prod-agent-1",
            "competitor_id": None,
        },
        {
            "item_id": "tdagentitem0000000000000002",
            "report_id": "tdagentreport00000000000002",
            "title": "竞品露营开箱",
            "ownership_kind": "competitor",
            "product_id": "prod-agent-1",
            "competitor_id": "comp-agent-1",
        },
    ]
    _seed_items(items)
    thread_ids: list[str] = []
    seen: list[dict[str, Any]] = []

    async def fake_turn(*, scope: Any, history: Any, question: str, llm_settings: Any) -> Any:
        seen.append(
            {
                "report_ids": [v["report_id"] for v in scope.videos],
                "history": list(history),
                "question": question,
                "ownership": [v["ownership_kind"] for v in scope.videos],
            }
        )
        if question == "这批视频有什么共性？":
            return _fake_result(
                answer="共性：开头先抛痛点 [[tdagentreport00000000000001#1]]",
                cards=[
                    {
                        "key": "[[tdagentreport00000000000001#1]]",
                        "marker": "[[tdagentreport00000000000001#1]]",
                        "report_id": "tdagentreport00000000000001",
                        "item_id": "tdagentitem0000000000000001",
                        "title": "我方夜钓实测",
                        "from_shot": 1,
                        "to_shot": 1,
                        "start_sec": 0.0,
                        "end_sec": 3.0,
                        "reason": "共性",
                    }
                ],
                bad_cites=["[[bad#1]]"],
                warnings=["已剔除无效引用：[[bad#1]]"],
                saved_title="夜钓共性",
            )
        return _fake_result(answer="继续回答 [[tdagentreport00000000000001]]")

    monkeypatch.setattr(worker_module, "run_agent_turn", fake_turn)
    try:
        r = client.post(
            api + "/teardown/insights/threads",
            json={
                "productId": "prod-agent-1",
                "ownershipKind": "self",
                "question": "这批视频有什么共性？",
            },
        )
        assert r.status_code == 200, r.text
        thread = r.json()["data"]
        thread_ids.append(thread["id"])
        assert thread["title"] == "这批视频有什么共性？"
        assert thread["scopeProductId"] == "prod-agent-1"
        assert thread["scopeOwnershipKind"] == "self"
        assert len(thread["messages"]) == 1
        msg = thread["messages"][0]
        assert msg["status"] == "running" and msg["turnIndex"] == 1
        assert msg["question"] == "这批视频有什么共性？"

        # 跑 worker：只看到 self 范围内的视频
        asyncio.run(
            worker_module.insight_agent_turn(
                Job(name="teardown.insight_agent", payload={"messageId": msg["id"]})
            )
        )
        assert seen[-1]["report_ids"] == ["tdagentreport00000000000001"]
        assert seen[-1]["ownership"] == ["self"]
        assert seen[-1]["history"] == []

        got = client.get(api + f"/teardown/insights/threads/{thread['id']}")
        assert got.status_code == 200, got.text
        detail = got.json()["data"]
        done = detail["messages"][0]
        assert done["status"] == "succeeded"
        assert done["answer"].startswith("共性：")
        assert done["cards"][0]["fromShot"] == 1 and done["cards"][0]["endSec"] == 3.0
        assert done["badCites"] == ["[[bad#1]]"]
        assert done["warnings"] == ["已剔除无效引用：[[bad#1]]"]
        assert done["steps"][0]["label"] == "列视频"
        assert done["model"] == "fake/model" and done["llmCalls"] == 2
        assert done["usage"] == {"promptTokens": 10, "completionTokens": 20, "totalTokens": 30}
        assert done["durationMs"] == 12 and done["finishedAt"] is not None

        listed = client.get(api + "/teardown/insights/threads").json()["data"]
        summary = next(t for t in listed if t["id"] == thread["id"])
        assert summary["turnCount"] == 1 and summary["running"] is False

        saved = client.get(api + "/teardown/insights/saved").json()["data"]
        insight = next(s for s in saved if s["threadId"] == thread["id"])
        assert insight["title"] == "夜钓共性"
        assert insight["messageId"] == msg["id"]
        assert insight["content"].startswith("共性：")
        assert insight["cards"][0]["marker"] == "[[tdagentreport00000000000001#1]]"
        assert insight["scopeProductId"] == "prod-agent-1"
        assert insight["scopeOwnershipKind"] == "self"

        # 第二轮：带上一轮问答历史
        r2 = client.post(
            api + f"/teardown/insights/threads/{thread['id']}/messages",
            json={"question": "那竞品呢？"},
        )
        assert r2.status_code == 200, r2.text
        msg2 = r2.json()["data"]
        assert msg2["turnIndex"] == 2 and msg2["status"] == "running"
        asyncio.run(
            worker_module.insight_agent_turn(
                Job(name="teardown.insight_agent", payload={"messageId": msg2["id"]})
            )
        )
        assert seen[-1]["question"] == "那竞品呢？"
        assert len(seen[-1]["history"]) == 1
        assert seen[-1]["history"][0][0] == "这批视频有什么共性？"
        assert seen[-1]["history"][0][1].startswith("共性：")
        after = client.get(api + f"/teardown/insights/threads/{thread['id']}").json()["data"]
        assert [m["turnIndex"] for m in after["messages"]] == [1, 2]
        assert after["messages"][1]["status"] == "succeeded"
        # 第二轮未调用 save_insight，不新增已存洞察
        saved2 = client.get(api + "/teardown/insights/saved").json()["data"]
        assert sum(1 for s in saved2 if s["threadId"] == thread["id"]) == 1

        # 不指定归属的范围包含两条（我方 + 竞品）
        r3 = client.post(
            api + "/teardown/insights/threads",
            json={"productId": "prod-agent-1", "question": "全部有什么共性？"},
        )
        assert r3.status_code == 200, r3.text
        thread3 = r3.json()["data"]
        thread_ids.append(thread3["id"])
        asyncio.run(
            worker_module.insight_agent_turn(
                Job(
                    name="teardown.insight_agent",
                    payload={"messageId": thread3["messages"][0]["id"]},
                )
            )
        )
        assert sorted(seen[-1]["report_ids"]) == [
            "tdagentreport00000000000001",
            "tdagentreport00000000000002",
        ]

        # 不存在的线程 / 不存在的范围
        assert client.get(api + "/teardown/insights/threads/nope").status_code == 404
        missing = client.post(
            api + "/teardown/insights/threads",
            json={"productId": "no-such-product", "question": "有数据吗"},
        )
        assert missing.status_code == 400
        assert "没有已拆解视频" in missing.json()["message"]
    finally:
        _cleanup_agent(thread_ids)
        _cleanup_items(items)


def test_agent_ask_validation_and_limits(client: TestClient, api: str) -> None:
    items = [
        {
            "item_id": "tdagentitem0000000000000003",
            "report_id": "tdagentreport00000000000003",
            "title": "限额测试视频",
            "ownership_kind": "self",
            "product_id": "prod-agent-limit",
            "competitor_id": None,
        }
    ]
    _seed_items(items)
    thread_ids: list[str] = []
    try:
        created = client.post(
            api + "/teardown/insights/threads",
            json={"productId": "prod-agent-limit"},
        )
        assert created.status_code == 200, created.text
        empty_thread = created.json()["data"]
        thread_ids.append(empty_thread["id"])
        assert empty_thread["messages"] == []
        assert empty_thread["title"] == ""

        # 空白问题被拒；超长由 schema 拦截
        blank = client.post(
            api + f"/teardown/insights/threads/{empty_thread['id']}/messages",
            json={"question": "   "},
        )
        assert blank.status_code in (400, 422)
        too_long = client.post(
            api + f"/teardown/insights/threads/{empty_thread['id']}/messages",
            json={"question": "长" * 2001},
        )
        assert too_long.status_code == 422

        # 两个问题同时在答时，第三个被并发限额拒绝；同一线程不能重复追问
        t1 = client.post(
            api + "/teardown/insights/threads",
            json={"productId": "prod-agent-limit", "question": "第一个问题"},
        ).json()["data"]
        t2 = client.post(
            api + "/teardown/insights/threads",
            json={"productId": "prod-agent-limit", "question": "第二个问题"},
        ).json()["data"]
        thread_ids.extend([t1["id"], t2["id"]])
        again_same = client.post(
            api + f"/teardown/insights/threads/{t1['id']}/messages",
            json={"question": "同线程追问"},
        )
        assert again_same.status_code == 400
        assert "上一个问题还没答完" in again_same.json()["message"]
        third = client.post(
            api + f"/teardown/insights/threads/{empty_thread['id']}/messages",
            json={"question": "第三个问题"},
        )
        assert third.status_code == 400
        assert "同时在答 2 个问题" in third.json()["message"]
        third_new = client.post(
            api + "/teardown/insights/threads",
            json={"productId": "prod-agent-limit", "question": "新线程的第三个问题"},
        )
        assert third_new.status_code == 400
        assert "同时在答 2 个问题" in third_new.json()["message"]

        # 删除范围内视频后，该线程也不能再问
        _cleanup_items(items)
        items = []
        gone = client.post(
            api + "/teardown/insights/threads",
            json={"productId": "prod-agent-limit", "question": "还有数据吗"},
        )
        assert gone.status_code == 400 and "没有已拆解视频" in gone.json()["message"]

        # 只读账号可读不可问
        from library_support import make_user

        login = client.post(
            f"{api}/identity/login",
            json={"username": "admin", "password": "admin@12345"},
        )
        admin_headers = {
            "Authorization": "Bearer " + login.json()["data"]["accessToken"]
        }
        _viewer, viewer_headers = make_user(
            client, admin_headers, ["teardown:read"]
        )
        listed_viewer = client.get(api + "/teardown/insights/threads", headers=viewer_headers)
        assert listed_viewer.status_code == 200
        assert (
            client.get(
                api + f"/teardown/insights/threads/{empty_thread['id']}",
                headers=viewer_headers,
            ).status_code
            == 200
        )
        assert (
            client.post(
                api + f"/teardown/insights/threads/{empty_thread['id']}/messages",
                json={"question": "只读用户能问吗"},
                headers=viewer_headers,
            ).status_code
            == 403
        )
    finally:
        if items:
            _cleanup_items(items)
        _cleanup_agent(thread_ids)


class _MaxTurnRaceSession:
    """A 的会话代理：读到「当前最大轮次为空」时，让 B 抢先插入第 1 轮并提交。"""

    def __init__(self, inner: Any, on_max_turn: Any) -> None:
        self._inner = inner
        self._on_max_turn = on_max_turn
        self._fired = False

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)

    async def scalar(self, statement: Any, *args: Any, **kwargs: Any) -> Any:
        result = await self._inner.scalar(statement, *args, **kwargs)
        text = str(statement).lower()
        if (
            not self._fired
            and result is None
            and "max" in text
            and "teardown_agent_messages" in text
        ):
            self._fired = True
            await self._on_max_turn()
        return result


def test_agent_ask_concurrent_same_turn_returns_readable_conflict(
    client: TestClient, api: str
) -> None:
    """审查 P2-10：同一线程并发追问撞 turn_index 唯一约束，要 400 而不是 500。"""
    from core.exceptions import BadRequest
    from modules.teardown.models import TeardownAgentMessage
    from modules.teardown.schema import TeardownAgentAskIn
    from modules.teardown.service import TeardownService

    items = [
        {
            "item_id": "tdagentitem0000000000000091",
            "report_id": "tdagentreport00000000000091",
            "title": "并发追问测试视频",
            "ownership_kind": "self",
            "product_id": "prod-agent-race",
            "competitor_id": None,
        }
    ]
    _seed_items(items)
    thread_ids: list[str] = []
    try:
        created = client.post(
            api + "/teardown/insights/threads",
            json={"productId": "prod-agent-race"},
        )
        assert created.status_code == 200, created.text
        thread_id = created.json()["data"]["id"]
        thread_ids.append(thread_id)

        async def scenario() -> None:
            factory = get_session_factory()

            async def competitor_commits_turn_one() -> None:
                async with factory() as other:
                    other.add(
                        TeardownAgentMessage(
                            id="race-turn-one",
                            thread_id=thread_id,
                            turn_index=1,
                            question="抢先提交的第一问",
                            status="running",
                        )
                    )
                    await other.commit()

            async with factory() as session:
                proxy = _MaxTurnRaceSession(session, competitor_commits_turn_one)
                service = TeardownService(proxy)  # type: ignore[arg-type]
                with pytest.raises(BadRequest, match="上一个问题还没答完"):
                    await service.ask_agent_thread(
                        thread_id, TeardownAgentAskIn(question="并发追问")
                    )

        asyncio.run(scenario())
    finally:
        _cleanup_items(items)
        _cleanup_agent(thread_ids)


def test_agent_enqueue_checks_run_under_locks() -> None:
    """审查 P2-10：限流检查与入队要在全局 advisory 锁 + 线程行锁内完成。"""
    import ast
    from pathlib import Path

    path = (
        Path(__file__).resolve().parents[2]
        / "apps/creative/api/src/modules/teardown/service.py"
    )
    tree = ast.parse(path.read_text(encoding="utf-8"))
    funcs = {
        node.name: node
        for node in ast.walk(tree)
        if isinstance(node, ast.AsyncFunctionDef)
    }
    helper = funcs["_lock_agent_enqueue"]
    helper_src = ast.unparse(helper)
    assert "pg_advisory_xact_lock" in helper_src
    assert "with_for_update" in helper_src

    def _first_line(node: ast.AST, attr: str) -> int:
        lines = [
            call.lineno
            for call in ast.walk(node)
            if isinstance(call, ast.Call)
            and isinstance(call.func, ast.Attribute)
            and call.func.attr == attr
        ]
        assert lines, f"没有调用 {attr}"
        return min(lines)

    for name in ("ask_agent_thread", "create_agent_thread"):
        fn = funcs[name]
        lock_line = _first_line(fn, "_lock_agent_enqueue")
        enqueue_line = _first_line(fn, "_enqueue_agent_message")
        assert lock_line < enqueue_line, f"{name} 在锁外入队"
    ask = funcs["ask_agent_thread"]
    lock_line = _first_line(ask, "_lock_agent_enqueue")
    count_lines = [
        call.lineno
        for call in ast.walk(ask)
        if isinstance(call, ast.Call)
        and isinstance(call.func, ast.Attribute)
        and call.func.attr == "_running_agent_count"
    ]
    assert count_lines and min(count_lines) > lock_line, "ask 的全局计数在锁外检查"


def test_agent_worker_marks_failed_on_limit_error_and_cancel(
    client: TestClient, api: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from infra.llm import LlmUsage
    from infra.llm.tool_loop import ToolLoopLimitError
    from infra.queue.base import Job
    from modules.teardown import worker as worker_module
    from modules.teardown.models import (
        TeardownAgentInsight,
        TeardownAgentMessage,
        TeardownAgentThread,
    )

    items = [
        {
            "item_id": "tdagentitem0000000000000004",
            "report_id": "tdagentreport00000000000004",
            "title": "失败测试视频",
            "ownership_kind": "self",
            "product_id": "prod-agent-fail",
            "competitor_id": None,
        }
    ]
    _seed_items(items)
    thread_ids: list[str] = []

    async def seed_thread(tid: str, question: str, turn: int = 1) -> str:
        mid = "tdagentmsg" + tid[-16:] + f"-{turn}"
        async with get_session_factory()() as session:
            if await session.get(TeardownAgentThread, tid) is None:
                session.add(
                    TeardownAgentThread(
                        id=tid,
                        title="失败测试",
                        scope_product_id="prod-agent-fail",
                        scope_competitor_id="",
                        scope_ownership_kind="",
                    )
                )
            session.add(
                TeardownAgentMessage(
                    id=mid,
                    thread_id=tid,
                    turn_index=turn,
                    question=question,
                    answer="",
                    status="running",
                    error_message="",
                    model="",
                    cards=[],
                    bad_cites=[],
                    warnings=[],
                    steps=[],
                    llm_calls=0,
                    prompt_tokens=0,
                    completion_tokens=0,
                    total_tokens=0,
                    duration_ms=0,
                )
            )
            await session.commit()
        return mid

    try:
        tid = "tdagentthreadfail000000000001"
        thread_ids.append(tid)
        mid = asyncio.run(seed_thread(tid, "问个会超限的问题"))

        async def raise_limit(*args: Any, **kwargs: Any) -> Any:
            raise ToolLoopLimitError(
                "工具调用超过最大轮次（14 轮模型调用）",
                reason="max_rounds",
                usage=LlmUsage(1, 2, 3),
                rounds=14,
                messages=(),
            )

        monkeypatch.setattr(worker_module, "run_agent_turn", raise_limit)
        asyncio.run(
            worker_module.insight_agent_turn(
                Job(name="teardown.insight_agent", payload={"messageId": mid})
            )
        )
        got = client.get(api + f"/teardown/insights/threads/{tid}").json()["data"]
        msg = got["messages"][0]
        assert msg["status"] == "failed"
        assert "查了 14 轮还没查完" in msg["errorMessage"]
        assert msg["llmCalls"] == 14
        assert msg["usage"]["totalTokens"] == 3
        assert msg["finishedAt"] is not None

        async def read_insights() -> list[Any]:
            async with get_session_factory()() as session:
                return list(
                    await session.scalars(
                        select(TeardownAgentInsight).where(
                            TeardownAgentInsight.thread_id == tid
                        )
                    )
                )

        assert asyncio.run(read_insights()) == []

        # 通用异常：落 failed
        mid2 = asyncio.run(seed_thread(tid, "再问一个", turn=2))

        async def raise_other(*args: Any, **kwargs: Any) -> Any:
            raise RuntimeError("模型挂了")

        monkeypatch.setattr(worker_module, "run_agent_turn", raise_other)
        asyncio.run(
            worker_module.insight_agent_turn(
                Job(name="teardown.insight_agent", payload={"messageId": mid2})
            )
        )
        msgs = client.get(api + f"/teardown/insights/threads/{tid}").json()["data"]["messages"]
        assert msgs[1]["status"] == "failed" and "模型挂了" in msgs[1]["errorMessage"]

        # 取消：消息落 failed 且异常继续抛出
        tid_cancel = "tdagentthreadcancel0000000001"
        thread_ids.append(tid_cancel)
        mid3 = asyncio.run(seed_thread(tid_cancel, "被中断的问题"))

        async def raise_cancel(*args: Any, **kwargs: Any) -> Any:
            raise asyncio.CancelledError()

        monkeypatch.setattr(worker_module, "run_agent_turn", raise_cancel)
        with pytest.raises(asyncio.CancelledError):
            asyncio.run(
                worker_module.insight_agent_turn(
                    Job(name="teardown.insight_agent", payload={"messageId": mid3})
                )
            )
        got_cancel = client.get(
            api + f"/teardown/insights/threads/{tid_cancel}"
        ).json()["data"]["messages"][0]
        assert got_cancel["status"] == "failed"
        assert "中断" in got_cancel["errorMessage"]

        # 进程恢复：running 的消息落 failed
        tid_recover = "tdagentthreadrecover000000001"
        thread_ids.append(tid_recover)
        asyncio.run(seed_thread(tid_recover, "恢复测试"))
        asyncio.run(worker_module.recover_interrupted())
        got_recover = client.get(
            api + f"/teardown/insights/threads/{tid_recover}"
        ).json()["data"]["messages"][0]
        assert got_recover["status"] == "failed"
        assert "中断" in got_recover["errorMessage"]
    finally:
        _cleanup_agent(thread_ids)
        _cleanup_items(items)

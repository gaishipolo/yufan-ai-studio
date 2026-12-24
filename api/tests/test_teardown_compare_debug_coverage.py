"""覆盖率补充：拆片对比生成与 LLM 调试台各功能手填/报错分支。"""

from __future__ import annotations

import asyncio
import base64
import json
from types import SimpleNamespace
from typing import Any

import pytest

from core.exceptions import BadRequest
from db.session import get_session_factory


def _llm_values() -> dict[str, str]:
    return {
        "LLM_TDTEST_BASE_URL": "https://example.com/v1",
        "LLM_TDTEST_API_KEY": "test-key",
        "LLM_TDTEST_MODELS": json.dumps(
            [
                {"id": "tdtest/text", "upstream": "t", "capabilities": ["text"]},
                {"id": "tdtest/vision", "upstream": "v", "capabilities": ["text", "image"]},
            ]
        ),
        "LLM_MODEL_CHAIN": json.dumps(["tdtest/text"]),
    }


def _run_session(fn: Any) -> Any:
    async def run() -> Any:
        async with get_session_factory()() as session:
            return await fn(session)

    return asyncio.run(run())


def test_compare_generate_conclusion_and_string_helpers(monkeypatch: pytest.MonkeyPatch) -> None:
    from modules.teardown import compare, llm_settings
    from modules.teardown.llm_settings import FeatureSettings, FeatureState

    monkeypatch.setattr(
        llm_settings, "get_resolver", lambda: SimpleNamespace(values=lambda: _llm_values())
    )
    monkeypatch.setattr(
        compare, "select_models", lambda **kwargs: SimpleNamespace(text="tdtest/text")
    )
    captured: dict[str, Any] = {}

    async def fake_call(model: str, messages: Any, **kwargs: Any) -> tuple[dict[str, Any], int]:
        captured.update({"model": model, "messages": messages, "kwargs": kwargs})
        return (
            {
                "summary": "总结",
                "differences": [
                    {"aBlockId": "a-1", "bBlockId": "b-1", "diff": "开头更抓人"},
                    {"aBlockId": "a-99", "diff": "无效 id"},
                    {"aBlockId": "a-2", "bBlockId": None, "diff": "  "},
                    {"aBlockId": None, "bBlockId": "b-2", "diff": "只有右侧"},
                    "oops",
                ],
                "learnings": "保留钩子",
                "suggestions": ["迁移技法"],
            },
            12,
        )

    monkeypatch.setattr(compare, "_call_json_retry", fake_call)

    result = {
        "video_fields": [
            {"label": "产品", "value": ["A", "B"]},
            {"label": "单值", "value": "x"},
        ],
        "video_tags": [{"tags": [{"name": "标签1"}, {"name": ""}]}],
        "structure_segments": [
            {"index": 0, "label": "开头段", "stage": "opening", "start_sec": 0, "end_sec": 3},
            {"index": 1, "stage": "opening", "start_sec": 3, "end_sec": 4},
        ],
        "shots": [
            {
                "index": 1,
                "segment_index": 0,
                "start_sec": 0,
                "end_sec": 3,
                "transcript_zh": "中文台词",
                "transcript_original": "orig",
                "proven_selling_points": "卖点",
                "function_tags": [{"name": "展示"}],
            },
            {
                "index": 2,
                "segment_index": 0,
                "start_sec": 3,
                "end_sec": 5,
                "transcript_original": "原文",
                "function_tags": [],
            },
            {"index": 3, "segment_index": 0, "start_sec": 5, "end_sec": 6, "function_tags": []},
        ],
    }
    states = {
        "compare": FeatureState(
            FeatureSettings(
                model="tdtest/text",
                system_prompt="SYS",
                user_prompt_template=llm_settings.defaults_for("compare").user_prompt_template,
            ),
            True,
        )
    }
    parsed, model = asyncio.run(
        compare.generate_conclusion(
            left_title="左",
            left_result=result,
            right_title="右",
            right_result={"shots": [], "structure_segments": []},
            llm_settings=states,
        )
    )
    assert model == "tdtest/text" and parsed["summary"] == "总结"
    assert captured["model"] == "tdtest/text"
    assert captured["kwargs"]["max_tokens"] == llm_settings.defaults_for("compare").max_tokens
    assert [b["id"] for b in parsed["blocks_a"]] == ["a-1", "a-2"]
    assert parsed["blocks_b"] == []
    assert parsed["stats_a"]["block_count"] == 2
    assert parsed["stats_a"]["total_duration_sec"] == 6.0
    # B 没有任何块：b-1 无效被清空、仅右侧的 b-2 也因无效被丢弃
    assert parsed["differences"] == [
        {"a_block_id": "a-1", "b_block_id": None, "diff": "开头更抓人"}
    ]
    assert parsed["learnings"] == ["保留钩子"] and parsed["suggestions"] == ["迁移技法"]

    parsed2, model2 = asyncio.run(
        compare.generate_conclusion(
            left_title="左",
            left_result=result,
            right_title="右",
            right_result=result,
            llm_settings={},
        )
    )
    assert model2 == "tdtest/text"
    assert [b["id"] for b in parsed2["blocks_b"]] == ["b-1", "b-2"]
    assert parsed2["differences"] == [
        {"a_block_id": "a-1", "b_block_id": "b-1", "diff": "开头更抓人"},
        {"a_block_id": None, "b_block_id": "b-2", "diff": "只有右侧"},
    ]

    monkeypatch.setattr(compare, "select_models", lambda **kwargs: SimpleNamespace(text=""))
    with pytest.raises(ValueError, match="拆片对比配置不可用"):
        asyncio.run(
            compare.generate_conclusion(
                left_title="l", left_result={}, right_title="r", right_result={}
            )
        )

    assert compare._strings(None) == []
    assert compare._strings([" a ", "", "b"]) == ["a", "b"]
    assert compare._strings(" 单条 ") == ["单条"]
    assert compare._strings(123) == []
    blocks, stats = compare.build_blocks({"shots": "oops", "structure_segments": "bad"}, "x")
    assert blocks == [] and stats["total_duration_sec"] == 0.0
    assert compare._merged_duration([(0, 2), (1, 3), (5, 6)]) == 4.0


def test_llm_debug_decode_and_json_helpers(monkeypatch: pytest.MonkeyPatch) -> None:
    from modules.teardown import llm_debug

    assert llm_debug._json_dict('{"a": 1}', "x") == {"a": 1}
    assert llm_debug._json_list("[1, 2]", "x") == [1, 2]
    with pytest.raises(BadRequest, match="不是合法 JSON"):
        llm_debug._json_value("{bad", "字段")
    with pytest.raises(BadRequest, match="必须是 JSON 对象"):
        llm_debug._json_dict("[1]", "字段")
    with pytest.raises(BadRequest, match="必须是 JSON 数组"):
        llm_debug._json_list("{}", "字段")

    with pytest.raises(BadRequest, match="请上传一张图片"):
        llm_debug._decode_image_base64("   ")
    with pytest.raises(BadRequest, match="格式不支持"):
        llm_debug._decode_image_base64("data:image/png;xxx")
    with pytest.raises(BadRequest, match="仅支持"):
        llm_debug._decode_image_base64("data:image/gif;base64,AAAA")
    with pytest.raises(BadRequest, match="不是合法的 base64"):
        llm_debug._decode_image_base64("!!!")
    with pytest.raises(BadRequest, match="图片内容为空"):
        llm_debug._decode_image_base64("data:image/png;base64,")
    encoded = base64.b64encode(b"abc").decode()
    data, media_type = llm_debug._decode_image_base64("data:image/jpg;base64," + encoded)
    assert data == b"abc" and media_type == "image/jpeg"
    data2, media_type2 = llm_debug._decode_image_base64(encoded)
    assert data2 == b"abc" and media_type2 == "image/jpeg"
    monkeypatch.setattr(llm_debug, "MAX_DEBUG_IMAGE_BYTES", 2)
    with pytest.raises(BadRequest, match="图片太大"):
        llm_debug._decode_image_base64(encoded)


def test_llm_debug_render_split_and_resolve_helpers(monkeypatch: pytest.MonkeyPatch) -> None:
    from infra.llm import LlmImagePart, LlmMessage, LlmTextPart
    from modules.teardown import llm_debug, llm_settings

    assert llm_debug._render_content("abc") == ("abc", False)
    parts = [LlmTextPart(text="说明"), LlmImagePart(data=b"1234", media_type="image/png")]
    text, has_img = llm_debug._render_content(parts)
    assert has_img is True and "说明" in text and "[图片 image/png · 4 字节]" in text
    assert llm_debug._render_content(123) == ("123", False)

    msgs = [
        LlmMessage(role="system", content="S1"),
        LlmMessage(role="system", content="S2"),
        LlmMessage(role="user", content="U1"),
        LlmMessage(role="user", content="U2"),
        LlmMessage(role="assistant", content="A"),
    ]
    system_prompt, user_prompt, has_image = llm_debug._split_prompts(msgs)
    assert system_prompt == "S1" and user_prompt == "U1" and has_image is False

    monkeypatch.setattr(
        llm_settings, "get_resolver", lambda: SimpleNamespace(values=lambda: _llm_values())
    )
    monkeypatch.setattr(
        llm_debug,
        "select_models",
        lambda require_image=False: SimpleNamespace(text="tdtest/text", vision="tdtest/vision"),
    )
    assert llm_debug._resolve_debug_model("translate", "") == "tdtest/text"
    assert llm_debug._resolve_debug_model("visual", "auto") == "tdtest/vision"
    assert llm_debug._resolve_debug_model("translate", "tdtest/vision") == "tdtest/vision"
    with pytest.raises(BadRequest):
        llm_debug._resolve_debug_model("visual", "tdtest/text")

    def bad_select(require_image: bool = False) -> Any:
        raise llm_debug.PipelineError("no model")

    monkeypatch.setattr(llm_debug, "select_models", bad_select)
    with pytest.raises(BadRequest, match="no model"):
        llm_debug._resolve_debug_model("translate", "auto")


def test_llm_debug_brief_and_macro_shots_helpers() -> None:
    from modules.teardown import llm_debug

    result = {
        "shots": [
            {"index": 1, "start_sec": 0, "end_sec": 2},
            {"index": 2, "start_sec": 2, "end_sec": 5},
            {"index": 3, "start_sec": 5, "end_sec": 6},
            {"index": 4, "start_sec": 6, "end_sec": 30},
        ]
    }
    brief = llm_debug.ScriptBriefIn(
        product_name="  ",
        selling_points="轻便、防水;耐用",
        audience="",
        duration_sec=5,
        shot_indices=[1],
        insight_notes=[" 笔记 ", "", "x" * 400],
    )
    product, points, audience, extra, duration, notes, shot_indices = llm_debug._brief_values(
        brief, result
    )
    assert product == "我们的产品" and audience == "目标人群" and extra == "" and duration == 5.0
    assert points == ["轻便", "防水", "耐用"]
    assert notes[0] == "笔记" and len(notes[1]) == 300
    assert shot_indices == [1]
    # 未填目标时长时默认取所选镜头原时长合计
    default_brief = llm_debug.ScriptBriefIn(shot_indices=[2, 3])
    _, _, _, _, duration2, notes2, shot_indices2 = llm_debug._brief_values(default_brief, result)
    assert duration2 == 4.0 and notes2 == [] and shot_indices2 == [2, 3]
    with pytest.raises(BadRequest, match="请选择要复刻的镜头"):
        llm_debug._brief_values(None, result)
    with pytest.raises(BadRequest, match="超过"):
        llm_debug._brief_values(llm_debug.ScriptBriefIn(shot_indices=[4]), result)
    with pytest.raises(BadRequest, match="目标时长"):
        llm_debug._brief_values(
            llm_debug.ScriptBriefIn(shot_indices=[1], duration_sec=16), result
        )

    shots = llm_debug._macro_shots_from(
        [
            "bad",
            {
                "index": 1,
                "start_sec": 0,
                "end_sec": 2.5,
                "transcript_original": "orig",
                "fields": {"a": 1},
                "function_tags": [{"name": "标签"}, "x", {"name": ""}],
            },
            {"index": 2, "function_tags": "not-list", "fields": [], "on_screen_text": "x"},
        ]
    )
    assert len(shots) == 2
    assert shots[0]["time"] == "0.0-2.5s"
    assert shots[0]["functionTags"] == ["标签"] and shots[0]["fields"] == {"a": 1}
    assert shots[1]["functionTags"] == [] and shots[1]["fields"] == {}
    assert shots[1]["onScreenText"] == []


def test_llm_debug_manual_builders_and_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    from modules.teardown import llm_debug, llm_settings
    from modules.teardown.models import TeardownItem, TeardownReport
    from modules.teardown.schema import ScriptBriefIn, TeardownLlmDebugIn

    monkeypatch.setattr(
        llm_settings, "get_resolver", lambda: SimpleNamespace(values=lambda: _llm_values())
    )

    def build(session: Any, feature: str, **kwargs: Any) -> Any:
        payload = TeardownLlmDebugIn(
            feature=feature,
            system_prompt="S",
            user_prompt_template=llm_settings.defaults_for(feature).user_prompt_template,
            **kwargs,
        )
        return llm_debug._BUILDERS[feature](session, payload)

    async def flow(session: Any) -> None:
        image_b64 = "data:image/png;base64," + base64.b64encode(b"img").decode()

        # 视觉分析（手填）
        msgs = await build(
            session, "visual", image_base64=image_b64, transcript="台词", duration_sec=5
        )
        _, prompt, has_image = llm_debug._split_prompts(msgs)
        assert has_image is True and "台词" in prompt

        # 种子：拆解条目 + 报告（关键帧缺失）
        item_id = "tdcovitem0000000000000000001"
        report_id = "tdcovreport00000000000000001"
        session.add(
            TeardownItem(
                id=item_id,
                title="测试视频",
                duration_sec=10.0,
                storage_key="teardown/uploads/x.mp4",
                cover_seed="seed",
                import_status="ready",
            )
        )
        session.add(
            TeardownReport(
                id=report_id,
                item_id=item_id,
                template_id="builtin",
                template_revision=1,
                template_name="模板",
                template_snapshot={},
                status="succeeded",
                stage="done",
                result={
                    "shots": [
                        {
                            "index": 1,
                            "start_sec": 0,
                            "end_sec": 2,
                            "keyframe_key": "missing/key.jpg",
                            "transcript_original": "原台词",
                            "function_tags": [],
                        }
                    ],
                    "structure_segments": [],
                },
                warnings=[],
            )
        )
        no_shot_report = "tdcovreport00000000000000002"
        session.add(
            TeardownReport(
                id=no_shot_report,
                item_id=item_id,
                template_id="builtin",
                template_revision=1,
                template_name="模板",
                template_snapshot={},
                status="succeeded",
                stage="done",
                result={"shots": [], "structure_segments": []},
                warnings=[],
            )
        )
        failed_report = "tdcovreport00000000000000003"
        session.add(
            TeardownReport(
                id=failed_report,
                item_id=item_id,
                template_id="builtin",
                template_revision=1,
                template_name="模板",
                template_snapshot={},
                status="failed",
                stage="done",
                result=None,
                warnings=[],
            )
        )
        orphan_report = "tdcovreport00000000000000004"
        session.add(
            TeardownReport(
                id=orphan_report,
                item_id="tdcovitem_missing_000000000000",
                template_id="builtin",
                template_revision=1,
                template_name="模板",
                template_snapshot={},
                status="succeeded",
                stage="done",
                result={"shots": [], "structure_segments": []},
                warnings=[],
            )
        )
        await session.commit()

        with pytest.raises(BadRequest, match="没有镜头数据"):
            await build(session, "visual", report_id=no_shot_report, image_base64=image_b64)
        with pytest.raises(BadRequest, match="没有可用关键帧"):
            await build(session, "visual", report_id=report_id)
        with pytest.raises(BadRequest, match="没有第 9 个镜头"):
            await build(
                session, "visual", report_id=report_id, shot_index=9, image_base64=image_b64
            )
        msgs = await build(session, "visual", report_id=report_id, image_base64=image_b64)
        _, prompt, _ = llm_debug._split_prompts(msgs)
        assert "原台词" in prompt
        msgs = await build(
            session, "visual", report_id=report_id, image_base64=image_b64, transcript="  "
        )
        _, prompt, _ = llm_debug._split_prompts(msgs)
        assert "原台词" in prompt

        # 报告读取辅助
        report, title = await llm_debug._load_report(session, report_id)
        assert report.id == report_id and title == "测试视频"
        _, orphan_title = await llm_debug._load_report(session, orphan_report)
        assert orphan_title == "参考视频"
        with pytest.raises(BadRequest, match="拆解报告不存在"):
            await llm_debug._load_report(session, "nope")
        with pytest.raises(BadRequest, match="尚未完成"):
            await llm_debug._load_report(session, failed_report)
        spec = await llm_debug._template_spec(session, "")
        assert spec
        with pytest.raises(BadRequest, match="拆解模板不存在"):
            await llm_debug._template_spec(session, "nope")

        # 整条综合（手填 + 报告）
        shot_payload = json.dumps(
            [{"index": 1, "start_sec": 0, "end_sec": 2, "function_tags": [{"name": "展示"}]}]
        )
        with pytest.raises(BadRequest, match="请选择拆解报告"):
            await build(session, "macro")
        with pytest.raises(BadRequest, match="视频总时长"):
            await build(session, "macro", shots_json="[]")
        with pytest.raises(BadRequest, match="没有可用于整条综合的镜头数据"):
            await build(session, "macro", shots_json="[]", duration_sec=5)
        await build(session, "macro", shots_json=shot_payload, duration_sec=10)
        await build(session, "macro", report_id=report_id)

        # 拆片对比（手填）
        with pytest.raises(BadRequest, match="请选择两份拆解报告"):
            await build(session, "compare")
        empty_result = json.dumps({"shots": [], "structure_segments": []})
        await build(
            session,
            "compare",
            left_result_json=empty_result,
            right_result_json=empty_result,
            left_title="左视频",
        )
        await build(
            session,
            "compare",
            left_report_id=report_id,
            right_report_id=report_id,
        )

        # AI 洞察（手填 + report_id 回退）
        video = {
            "item_id": item_id,
            "report_id": report_id,
            "title": "测试视频",
            "duration_sec": 10,
            "result": {"shots": [], "structure_segments": []},
        }
        with pytest.raises(BadRequest, match="请选择已有拆解报告"):
            await build(session, "insight")
        with pytest.raises(BadRequest, match="不能为空"):
            await build(session, "insight", videos_json="[]")
        await build(session, "insight", videos_json=json.dumps([video]))
        await build(
            session,
            "insight",
            videos_json=json.dumps([video]),
            stats_json=json.dumps(
                {
                    "total_videos": 1,
                    "total_shots": 0,
                    "total_segments": 0,
                    "stage_counts": [],
                    "segments": [],
                    "video_tags": [],
                    "function_tags": [],
                    "structures": [],
                }
            ),
        )
        await build(session, "insight", report_id=report_id)

        # 同款脚本（手填 + brief 缺失）
        brief = ScriptBriefIn(
            product_name="产品",
            selling_points="轻便、防水",
            duration_sec=10,
            shot_indices=[1],
        )
        script_result = json.dumps(
            {"shots": [{"index": 1, "start_sec": 0, "end_sec": 2}], "structure_segments": []}
        )
        with pytest.raises(BadRequest, match="请选择参考拆解报告"):
            await build(session, "script")
        with pytest.raises(BadRequest, match="请选择要复刻的镜头"):
            await build(session, "script", result_json="{}")
        with pytest.raises(BadRequest, match="核心卖点"):
            await build(
                session,
                "script",
                report_id=report_id,
                brief=ScriptBriefIn(shot_indices=[1], duration_sec=3),
            )
        await build(
            session,
            "script",
            result_json=script_result,
            brief=brief,
            item_title="我的视频",
        )
        await build(session, "script", report_id=report_id, brief=brief)

        # 分镜提示词（手填 + 报告 + 脚本草稿）
        script_body = {
            "title": "脚本",
            "summary": "说明",
            "shots": [
                {"index": 1, "durationSec": 3, "voiceover": "口播", "visualPrompt": "画面"}
            ],
        }
        with pytest.raises(BadRequest, match="请选择已有脚本草稿"):
            await build(session, "prompt")
        with pytest.raises(BadRequest, match="请选择参考拆解报告"):
            await build(session, "prompt", script_json=json.dumps(script_body))
        with pytest.raises(BadRequest, match="脚本草稿不存在"):
            await build(session, "prompt", script_id="nope")
        await build(
            session,
            "prompt",
            script_json=json.dumps(script_body),
            result_json=script_result,
            brief=brief,
        )
        await build(
            session,
            "prompt",
            script_json=json.dumps(script_body),
            report_id=report_id,
            brief=brief,
        )

        from modules.teardown.models import TeardownScript

        script_id = "tdcovscript000000000000000001"
        session.add(
            TeardownScript(
                id=script_id,
                report_id=report_id,
                item_id=item_id,
                brief=brief.model_dump(),
                script=script_body,
                model="",
                status="succeeded",
            )
        )
        odd_script_id = "tdcovscript000000000000000002"
        session.add(
            TeardownScript(
                id=odd_script_id,
                report_id=report_id,
                item_id=item_id,
                brief={},
                script="oops",
                model="",
                status="succeeded",
            )
        )
        failed_script_id = "tdcovscript000000000000000003"
        session.add(
            TeardownScript(
                id=failed_script_id,
                report_id=report_id,
                item_id=item_id,
                brief={},
                script={},
                model="",
                status="failed",
            )
        )
        await session.commit()
        msgs = await build(session, "prompt", script_id=script_id)
        _, prompt, _ = llm_debug._split_prompts(msgs)
        assert "脚本" in prompt

        # 调试台样例列表（含脚本样例）
        options = await llm_debug.debug_options(session)
        assert any(s.id == script_id and s.title == "脚本" for s in options.scripts)
        assert any(s.title == "未命名脚本" for s in options.scripts)
        assert all(s.id != failed_script_id for s in options.scripts)
        assert any(r.id == report_id and r.title == "测试视频" for r in options.reports)
        assert any(r.id == orphan_report and r.title == "未命名视频" for r in options.reports)

        # run_debug：模型调用抛异常作为测试结果返回
        async def boom(request: Any, *, timeout_sec: float = 0.0) -> Any:
            raise RuntimeError("模型挂了")

        monkeypatch.setattr(llm_debug, "llm_complete", boom)
        payload = TeardownLlmDebugIn(
            feature="translate",
            model="tdtest/text",
            system_prompt="S",
            user_prompt_template=llm_settings.defaults_for("translate").user_prompt_template,
            lines=["hello"],
        )
        out = await llm_debug.run_debug(session, payload)
        assert out.ok is False and "模型挂了" in out.error and out.user_prompt

        # save_feature 包装
        settings_in = llm_debug.TeardownLlmSettingsIn(
            model="tdtest/text",
            system_prompt="SYS",
            user_prompt_template=llm_settings.defaults_for("translate").user_prompt_template,
            temperature=0.3,
            max_tokens=1000,
        )
        saved = await llm_debug.save_feature(session, "translate", settings_in, actor="tester")
        assert saved.customized is True and saved.model == "tdtest/text"

    try:
        _run_session(flow)
    finally:
        async def cleanup() -> None:
            from sqlalchemy import delete

            from db.app_meta import AppMeta
            from modules.teardown import llm_settings
            from modules.teardown.models import TeardownScript

            async with get_session_factory()() as session:
                await session.execute(
                    delete(AppMeta).where(
                        AppMeta.key == llm_settings.feature_meta_key("translate")
                    )
                )
                await session.execute(
                    delete(TeardownScript).where(
                        TeardownScript.id.in_(
                            [
                                "tdcovscript000000000000000001",
                                "tdcovscript000000000000000002",
                                "tdcovscript000000000000000003",
                            ]
                        )
                    )
                )
                await session.commit()

        asyncio.run(cleanup())

"""单镜头重新拆解与稳定镜头编号（shot_id）测试。"""

from __future__ import annotations

import asyncio
import copy
import json
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete

from db.session import get_session_factory
from modules.teardown.models import (
    TeardownItem,
    TeardownItemFeature,
    TeardownReport,
    TeardownReportEvidence,
    TeardownReportOriginal,
    TeardownScript,
)
from modules.teardown.shot_identity import ensure_shot_ids
from modules.teardown.usage import build_usage_run


def _add_item(item_id: str) -> None:
    async def run() -> None:
        async with get_session_factory()() as session:
            session.add(
                TeardownItem(
                    id=item_id,
                    title="测试视频",
                    duration_sec=15.0,
                    storage_key=f"teardown/uploads/{item_id}.mp4",
                    cover_seed=f"up-{item_id[:8]}",
                    import_status="ready",
                )
            )
            await session.commit()

    asyncio.run(run())


def _add_report(
    report_id: str, item_id: str, *, status: str = "succeeded", result: dict[str, Any] | None
) -> None:
    async def run() -> None:
        async with get_session_factory()() as session:
            session.add(
                TeardownReport(
                    id=report_id,
                    item_id=item_id,
                    template_id="builtin",
                    template_revision=1,
                    template_name="测试模板",
                    template_snapshot=_spec(),
                    status=status,
                    stage="done",
                    result=result,
                    warnings=[],
                )
            )
            await session.commit()

    asyncio.run(run())


def _cleanup(item_id: str, report_id: str, script_ids: list[str] | None = None) -> None:
    async def run() -> None:
        async with get_session_factory()() as session:
            if script_ids:
                await session.execute(
                    delete(TeardownScript).where(TeardownScript.id.in_(script_ids))
                )
            await session.execute(
                delete(TeardownReportOriginal).where(
                    TeardownReportOriginal.report_id == report_id
                )
            )
            await session.execute(
                delete(TeardownReportEvidence).where(
                    TeardownReportEvidence.report_id == report_id
                )
            )
            await session.execute(delete(TeardownReport).where(TeardownReport.id == report_id))
            await session.execute(delete(TeardownItem).where(TeardownItem.id == item_id))
            await session.commit()

    asyncio.run(run())


def _tag_groups() -> list[dict[str, Any]]:
    return [
        {
            "id": "g-structure",
            "name": "结构段落名",
            "purpose": "structure",
            "selection_mode": "single",
            "ai_selectable": True,
            "tags": [
                {"id": "t-01", "name": "场景钩子", "stage": "opening", "active": True},
                {"id": "t-02", "name": "产品展示", "stage": "middle", "active": True},
            ],
        },
        {
            "id": "g-function",
            "name": "功能标签",
            "purpose": "shot",
            "selection_mode": "multi",
            "ai_selectable": True,
            "tags": [{"id": "t-34", "name": "产品展示", "stage": None, "active": True}],
        },
        {
            "id": "g-form",
            "name": "创意形式",
            "purpose": "video",
            "selection_mode": "multi",
            "ai_selectable": True,
            "tags": [{"id": "t-14", "name": "口播", "stage": None, "active": True}],
        },
    ]


def _spec() -> dict[str, Any]:
    return {
        "name": "测试模板",
        "analysis_guidance": "",
        "structure_instruction": "",
        "shot_fields": [{"key": "visual", "label": "画面", "type": "text", "instruction": "x"}],
        "video_fields": [
            {
                "key": "hook_5s",
                "label": "5秒钩子",
                "type": "text",
                "source": "text",
                "instruction": "x",
            }
        ],
        "video_tag_group_ids": ["g-form"],
        "shot_tag_group_id": "g-function",
    }


def _make_shot(
    index: int,
    shot_id: str,
    start: float,
    end: float,
    visual: str,
    *,
    segment_index: int = 0,
) -> dict[str, Any]:
    return {
        "index": index,
        "shot_id": shot_id,
        "start_sec": start,
        "end_sec": end,
        "segment_index": segment_index,
        "transcript_original": "",
        "transcript_zh": "",
        "on_screen_text": [],
        "proven_selling_points": "",
        "function_tags": [{"tag_id": "t-34", "name": "产品展示"}],
        "fields": {"visual": visual},
        "elements": {},
        "evidence_refs": [],
        "keyframe_seed": f"up-1-s{index}",
        "keyframe_key": f"teardown/frames/r/shot-{index}.jpg",
    }


def _sample_result(
    *,
    explicit_ids: bool = True,
    manual: bool = False,
) -> dict[str, Any]:
    shots = [
        _make_shot(1, "s1", 0.0, 5.0, "人工画面1" if manual else "画面1", segment_index=0),
        _make_shot(2, "s2", 5.0, 10.0, "人工占位2" if manual else "画面2", segment_index=0),
        _make_shot(3, "s3", 10.0, 15.0, "人工画面3" if manual else "画面3", segment_index=0),
    ]
    if not explicit_ids:
        for shot in shots:
            shot.pop("shot_id", None)
    result: dict[str, Any] = {
        "transcript_language": "zh",
        "translated": True,
        "asr": {
            "status": "ok",
            "provider": "local",
            "model": "small",
            "model_version": "",
            "degraded": False,
            "error": "",
        },
        "transcript_segments": [
            {
                "start_sec": 0.0,
                "end_sec": 5.0,
                "original": "第一句",
                "zh": "第一句",
                "speaker": "S1",
                "voice": "女声",
                "speaker_label": "女声A",
            },
            {
                "start_sec": 5.0,
                "end_sec": 7.5,
                "original": "第二句上",
                "zh": "第二句上",
                "speaker": "S2",
                "voice": "男声",
                "speaker_label": "男声A",
            },
            {
                "start_sec": 7.5,
                "end_sec": 10.0,
                "original": "第二句下",
                "zh": "第二句下",
                "speaker": "S2",
                "voice": "男声",
                "speaker_label": "男声A",
            },
            {
                "start_sec": 10.0,
                "end_sec": 15.0,
                "original": "第三句",
                "zh": "第三句",
                "speaker": "S1",
                "voice": "女声",
                "speaker_label": "女声A",
            },
        ],
        "shots": shots,
        "structure_segments": [
            {
                "index": 0,
                "start_sec": 0.0,
                "end_sec": 10.0,
                "tag_id": "t-01",
                "label": "场景钩子",
                "stage": "opening",
            },
            {
                "index": 1,
                "start_sec": 10.0,
                "end_sec": 15.0,
                "tag_id": "t-02",
                "label": "产品展示",
                "stage": "middle",
            },
        ],
        "video_fields": [
            {
                "key": "hook_5s",
                "label": "5秒钩子",
                "type": "text",
                "source": "text",
                "badge": "manual" if manual else "ai_guess",
                "value": "人工钩子" if manual else "旧AI",
            }
        ],
        "video_tags": [
            {
                "group_id": "g-form",
                "group_name": "创意形式",
                "selection_mode": "multi",
                "ai_selectable": True,
                "tags": [{"tag_id": "t-14", "name": "口播"}],
            }
        ],
        "warnings": [],
    }
    if manual:
        result["manual_edits"] = {
            "at": "2026-12-28T00:00:00Z",
            "by": "tester",
            "video_fields": ["hook_5s"],
            "shots": [
                {
                    "index": 1,
                    "fields": ["visual"],
                    "proven_selling_points": False,
                    "on_screen_text": False,
                    "segment_index": False,
                    "transcript_speakers": [],
                },
                {
                    "index": 2,
                    "fields": ["visual"],
                    "proven_selling_points": False,
                    "on_screen_text": False,
                    "segment_index": False,
                    "transcript_speakers": [],
                },
                {
                    "index": 3,
                    "fields": ["visual"],
                    "proven_selling_points": False,
                    "on_screen_text": False,
                    "segment_index": True,
                    "transcript_speakers": [],
                },
            ],
        }
    return result


def _resplit_originals() -> list[dict[str, Any]]:
    return [
        {"kind": "video_field", "target_key": "hook_5s", "value": "旧AI", "badge": "ai_guess"},
        {"kind": "shot_field", "target_key": "1:visual", "value": "AI画面1", "badge": ""},
        {"kind": "shot_field", "target_key": "2:visual", "value": "AI占位2", "badge": ""},
        {"kind": "shot_field", "target_key": "3:visual", "value": "AI画面3", "badge": ""},
        {"kind": "shot_segment", "target_key": "3", "value": 1, "badge": ""},
        {"kind": "shot_transcript_speaker", "target_key": "2:0", "value": "女声A", "badge": ""},
    ]


def test_normalize_breakpoints_validation() -> None:
    from modules.teardown.resplit import normalize_breakpoints

    shot = {"start_sec": 5.0, "end_sec": 10.0}
    assert normalize_breakpoints(shot, [7.504, 6.2]) == [6.2, 7.5]
    with pytest.raises(ValueError, match="至少设置 1 个断点"):
        normalize_breakpoints(shot, [])
    with pytest.raises(ValueError, match="最多设置 4 个断点"):
        normalize_breakpoints(shot, [5.5, 6.5, 7.5, 8.5, 9.5])
    with pytest.raises(ValueError, match="时间范围内"):
        normalize_breakpoints(shot, [4.9])
    with pytest.raises(ValueError, match="至少间隔"):
        normalize_breakpoints(shot, [7.5, 7.55])
    with pytest.raises(ValueError, match="镜头太短"):
        normalize_breakpoints({"start_sec": 0.0, "end_sec": 0.15}, [0.07])


def test_shot_identity_backfills_legacy_ids_and_script_selection() -> None:
    from modules.teardown.script_gen import script_selection_state, validate_shot_selection

    result = _sample_result(explicit_ids=False)
    ensure_shot_ids(result)
    assert [s["shot_id"] for s in result["shots"]] == ["legacy-1", "legacy-2", "legacy-3"]
    ensure_shot_ids(result)
    assert [s["shot_id"] for s in result["shots"]] == ["legacy-1", "legacy-2", "legacy-3"]

    result = _sample_result()
    indices, ids, total = validate_shot_selection(result, shot_ids=["s2", "s3"])
    assert (indices, ids, total) == ([2, 3], ["s2", "s3"], 10.0)
    # 编号与序号不一致时以编号为准
    indices, ids, _ = validate_shot_selection(
        result, shot_ids=["s3"], shot_indices=[1]
    )
    assert indices == [3] and ids == ["s3"]
    with pytest.raises(ValueError, match="该镜头已重新拆解，请重新选择镜头"):
        validate_shot_selection(result, shot_ids=["gone"])
    assert script_selection_state(result, {"shot_ids": ["s1"]}) == (False, "")
    assert script_selection_state(result, {"shot_indices": [1, 2]}) == (False, "")

    split_result = copy.deepcopy(result)
    split_result["shots"] = [
        _make_shot(1, "s1", 0.0, 5.0, "画面1"),
        _make_shot(2, "newA", 5.0, 7.5, "新A"),
        _make_shot(3, "newB", 7.5, 10.0, "新B"),
        _make_shot(4, "s3", 10.0, 15.0, "画面3"),
    ]
    split_result["split_shots"] = [
        {
            "parent_shot_id": "s2",
            "parent_index": 2,
            "shot_ids": ["newA", "newB"],
            "breakpoints": [7.5],
        }
    ]
    stale = (True, "该镜头已重新拆解，请重新选择镜头")
    assert script_selection_state(split_result, {"shot_ids": ["s1", "s2"]}) == stale
    assert script_selection_state(split_result, {"shot_indices": [1, 2]}) == stale
    # 引用未拆镜头的脚本按编号仍有效，序号跟随更新
    assert script_selection_state(split_result, {"shot_ids": ["s3"]}) == (False, "")
    idx, sid, total = validate_shot_selection(split_result, shot_ids=["s3"])
    assert (idx, sid, total) == ([4], ["s3"], 5.0)


def _llm_states() -> dict[str, Any]:
    from modules.teardown.llm_settings import FeatureSettings, FeatureState

    return {
        "visual": FeatureState(
            FeatureSettings(model="tdtest/vision", system_prompt="S", max_tokens=100), True
        ),
        "macro": FeatureState(
            FeatureSettings(model="tdtest/text", system_prompt="M", max_tokens=100), True
        ),
    }


def test_resplit_pipeline_runs_only_new_shots_and_preserves_other_edits(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Any
) -> None:
    from modules.teardown import llm_settings
    from modules.teardown import resplit as resplit_module
    from modules.teardown.resplit import run_resplit_pipeline

    values = {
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
    monkeypatch.setattr(
        llm_settings, "get_resolver", lambda: SimpleNamespace(values=lambda: values)
    )
    video = tmp_path / "v.mp4"
    video.write_bytes(b"fake-video")

    visual_calls: list[tuple[float, float, str]] = []

    async def fake_visual(video_path: Any, span: Any, root: Any, **kwargs: Any) -> Any:
        label = "A" if span.start_sec < 7.5 else "B"
        visual_calls.append((span.start_sec, span.end_sec, kwargs["transcript"]))
        sink = kwargs.get("usage_sink")
        if sink is not None:
            sink.append(
                {
                    "stage": "visual",
                    "shot_index": span.index,
                    "requested_model": kwargs["visual_cfg"].model,
                    "model": kwargs["visual_cfg"].model,
                    "prompt_tokens": 3,
                    "completion_tokens": 2,
                    "total_tokens": 5,
                    "cost": 0.0001,
                    "ok": True,
                    "fallback": False,
                }
            )
        shot = _make_shot(
            span.index, f"new{label}", span.start_sec, span.end_sec, f"新画面{label}"
        )
        shot.pop("keyframe_key", None)
        shot["on_screen_text"] = [f"字幕{label}"]
        shot["proven_selling_points"] = f"卖点{label}"
        return (
            shot,
            True,
            f"frame-{label}".encode(),
            5,
            f"strip-{label}".encode(),
            (0.15, 0.5, 0.85),
            [
                {
                    "text": f"OCR{label}",
                    "confidence": 0.9,
                    "frameIndex": 0,
                    "timeSec": span.start_sec,
                }
            ],
        )

    macro_calls: list[str] = []

    async def fake_call(model: str, messages: Any, **kwargs: Any) -> tuple[dict[str, Any], int]:
        macro_calls.append(kwargs.get("stage", ""))
        parsed = {
            "structureSegments": [
                {"startSec": 0, "endSec": 7.5, "tagId": "t-01"},
                {"startSec": 7.5, "endSec": 15, "tagId": "t-02"},
            ],
            "videoFields": {"hook_5s": "新AI钩子"},
            "videoTags": {"g-form": ["t-14"]},
        }
        sink = kwargs.get("usage_sink")
        if sink is not None:
            sink.append(
                {
                    "stage": "macro",
                    "shot_index": None,
                    "requested_model": model,
                    "model": model,
                    "prompt_tokens": 2,
                    "completion_tokens": 2,
                    "total_tokens": 4,
                    "cost": 0.0001,
                    "ok": True,
                    "fallback": False,
                }
            )
        return parsed, 4

    monkeypatch.setattr(resplit_module, "analyze_visual_shot", fake_visual)
    monkeypatch.setattr(resplit_module, "_call_json_retry", fake_call)

    outcome = asyncio.run(
        run_resplit_pipeline(
            video,
            existing_result=_sample_result(manual=True),
            template_spec=_spec(),
            tag_groups=_tag_groups(),
            shot_id="s2",
            breakpoints=[7.5],
            llm_settings=_llm_states(),
            coverage_id="up-1",
            existing_originals=_resplit_originals(),
        )
    )
    assert macro_calls == ["macro"]
    assert len(visual_calls) == 2
    assert visual_calls[0][:2] == (5.0, 7.5)
    assert visual_calls[1][:2] == (7.5, 10.0)
    assert "第二句上" in visual_calls[0][2]
    assert "第二句下" in visual_calls[1][2]

    shots = outcome.result["shots"]
    assert [s["index"] for s in shots] == [1, 2, 3, 4]
    assert [s["shot_id"] for s in shots] == ["s1", "newA", "newB", "s3"]
    assert [s["fields"]["visual"] for s in shots] == [
        "人工画面1",
        "新画面A",
        "新画面B",
        "人工画面3",
    ]
    # 未动镜头的段落人工修订保留（旧镜 3 人工设为 0，宏综合本会改成 1）
    assert shots[3]["segment_index"] == 0
    assert shots[3]["keyframe_key"] == "teardown/frames/r/shot-3.jpg"
    assert shots[1].pop("keyframe_key", None) is None
    # 新镜头台词按重叠切分并保留说话人标签
    assert shots[1]["transcript_original"] == "第二句上"
    assert shots[2]["transcript_zh"] == "第二句下"
    assert shots[1]["transcript_lines"][0]["speaker_label"] == "男声A"

    split = outcome.result["split_shots"]
    assert split and split[-1]["parent_shot_id"] == "s2"
    assert split[-1]["parent_index"] == 2
    assert split[-1]["shot_ids"] == ["newA", "newB"]
    assert split[-1]["breakpoints"] == [7.5]

    manual = outcome.result["manual_edits"]
    assert manual["video_fields"] == ["hook_5s"]
    assert [e["index"] for e in manual["shots"]] == [1, 4]
    assert manual["shots"][1]["segment_index"] is True
    # 整条字段人工值保留，原值表更新为新 AI 值
    assert outcome.result["video_fields"][0]["value"] == "人工钩子"
    assert outcome.result["video_fields"][0]["badge"] == "manual"
    originals = {(row["kind"], row["target_key"]): row for row in outcome.originals}
    assert originals[("video_field", "hook_5s")]["value"] == "新AI钩子"
    assert originals[("shot_field", "1:visual")]["value"] == "AI画面1"
    assert originals[("shot_field", "4:visual")]["value"] == "AI画面3"
    assert ("shot_field", "2:visual") not in originals
    assert ("shot_transcript_speaker", "2:0") not in originals
    assert originals[("shot_segment", "4")]["value"] == 1

    assert set(outcome.keyframes) == {"newA", "newB"}
    assert set(outcome.strips) == {"newA", "newB"}
    assert set(outcome.strip_meta) == {"newA", "newB"}
    assert set(outcome.ocr_by_id) == {"newA", "newB"}
    assert outcome.usage == 14
    assert outcome.usage_run["kind"] == "resplit"


def _fake_resplit_outcome() -> Any:
    from modules.teardown.resplit import ResplitOutcome

    result = _sample_result(manual=True)
    shots = result["shots"]
    shots[1] = _make_shot(2, "newA", 5.0, 7.5, "新画面A")
    shots[1].pop("keyframe_key", None)
    shots.insert(2, _make_shot(3, "newB", 7.5, 10.0, "新画面B"))
    shots[3].pop("keyframe_key", None)
    for pos, shot in enumerate(shots, start=1):
        shot["index"] = pos
    result["split_shots"] = [
        {
            "parent_shot_id": "s2",
            "parent_index": 2,
            "shot_ids": ["newA", "newB"],
            "breakpoints": [7.5],
        }
    ]
    result["manual_edits"]["shots"] = [
        {
            "index": 1,
            "fields": ["visual"],
            "proven_selling_points": False,
            "on_screen_text": False,
            "segment_index": False,
            "transcript_speakers": [],
        },
        {
            "index": 4,
            "fields": ["visual"],
            "proven_selling_points": False,
            "on_screen_text": False,
            "segment_index": True,
            "transcript_speakers": [],
        },
    ]
    return ResplitOutcome(
        result=result,
        models="视觉：tdtest/vision · 文本：tdtest/text",
        usage=9,
        usage_run=build_usage_run(
            "resplit",
            [
                {
                    "stage": "macro",
                    "shot_index": None,
                    "requested_model": "tdtest/text",
                    "model": "tdtest/text",
                    "prompt_tokens": 5,
                    "completion_tokens": 4,
                    "total_tokens": 9,
                    "cost": 0.0002,
                    "ok": True,
                    "fallback": False,
                }
            ],
        ),
        keyframes={"newA": b"frame-a", "newB": b"frame-b"},
        strips={},
        strip_meta={},
        ocr_by_id={},
        new_shot_ids=("newA", "newB"),
        originals=[
            {"kind": "shot_field", "target_key": "1:visual", "value": "AI画面1", "badge": ""},
            {"kind": "shot_field", "target_key": "4:visual", "value": "AI画面3", "badge": ""},
        ],
    )


def test_resplit_api_worker_persists_result_and_keeps_original_on_failure(
    client: TestClient, api: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from infra import get_storage
    from infra.queue.base import Job
    from modules.teardown import worker as worker_module
    from modules.teardown.resplit import ResplitOutcome

    item_id = "tdtestitem00000000000000000401"
    report_id = "tdtestreport000000000000000401"
    failed_id = "tdtestreport000000000000000402"
    _add_item(item_id)
    _add_report(report_id, item_id, result=_sample_result(manual=True))
    _add_report(failed_id, item_id, status="failed", result=None)

    async def seed() -> None:
        await get_storage().put(f"teardown/uploads/{item_id}.mp4", b"video", "video/mp4")
        async with get_session_factory()() as session:
            row = await session.get(TeardownReport, report_id)
            assert row is not None
            row.usage = 10
            session.add(
                TeardownReportOriginal(
                    report_id=report_id,
                    kind="shot_field",
                    target_key="2:visual",
                    value="AI占位2",
                )
            )
            session.add(
                TeardownItemFeature(
                    item_id=item_id,
                    yyt_video_id="",
                    report_id="stale-resplit",
                    template_revision=0,
                )
            )
            await session.commit()

    asyncio.run(seed())
    url = api + f"/teardown/reports/{report_id}/resplit"
    assert client.post(url, json={"shotId": "s2", "breakpoints": []}).status_code == 400
    many = client.post(url, json={"shotId": "s2", "breakpoints": [5.5, 6.5, 7.5, 8.5, 9.5]})
    assert many.status_code == 400 and "最多设置 4 个断点" in many.text
    outside = client.post(url, json={"shotId": "s2", "breakpoints": [4.0]})
    assert outside.status_code == 400 and "时间范围内" in outside.text
    unknown = client.post(url, json={"shotId": "nope", "breakpoints": [7.5]})
    assert unknown.status_code == 400 and "不存在或已重新拆解" in unknown.text
    body = {"shotId": "s2", "breakpoints": [7.5]}
    failed_resp = client.post(api + f"/teardown/reports/{failed_id}/resplit", json=body)
    assert failed_resp.status_code == 400
    assert client.post(api + "/teardown/reports/nope/resplit", json=body).status_code == 404

    queued = client.post(url, json={"shotId": "s2", "breakpoints": [7.5]})
    assert queued.status_code == 200, queued.text
    data = queued.json()["data"]
    assert data["status"] == "queued" and data["stage"] == "resplit"
    assert data["shotsTotal"] == 2
    assert [s["shotId"] for s in data["result"]["shots"]] == ["s1", "s2", "s3"]
    assert client.post(url, json={"shotId": "s2", "breakpoints": [7.5]}).status_code == 409

    seen: list[dict[str, Any]] = []
    outcome = _fake_resplit_outcome()

    async def fake_resplit(video_path: Any, **kwargs: Any) -> ResplitOutcome:
        seen.append(kwargs)
        return outcome

    monkeypatch.setattr(worker_module, "run_resplit_pipeline", fake_resplit)
    asyncio.run(
        worker_module.analyze_report(
            Job(
                name="teardown.analyze",
                payload={"reportId": report_id, "resplit": {"shotId": "s2", "breakpoints": [7.5]}},
            )
        )
    )
    assert seen and seen[-1]["shot_id"] == "s2"
    assert seen[-1]["breakpoints"] == [7.5]
    assert len(seen[-1]["existing_originals"]) == 1
    done = client.get(api + f"/teardown/reports/{report_id}").json()["data"]
    assert done["status"] == "succeeded" and done["stage"] == "done"
    assert done["usage"] == 19
    assert [r["kind"] for r in done["usageDetail"]["runs"]] == ["resplit"]
    shots = done["result"]["shots"]
    assert [s["index"] for s in shots] == [1, 2, 3, 4]
    assert [s["shotId"] for s in shots] == ["s1", "newA", "newB", "s3"]
    assert shots[1]["keyframeUrl"] is not None
    assert done["result"]["splitShots"][0]["parentShotId"] == "s2"

    # 重拆成功要重建该条目的成片级特征：report_id 从旧值刷成当前报告
    async def feature_row() -> TeardownItemFeature | None:
        async with get_session_factory()() as session:
            return await session.get(TeardownItemFeature, item_id)

    feature = asyncio.run(feature_row())
    assert feature is not None
    assert feature.report_id == report_id

    # 原值表整体重写：旧的 2:visual 已删，只保留 outcome.originals 两行
    async def originals() -> list[tuple[str, str]]:
        async with get_session_factory()() as session:
            rows = list(
                (
                    await session.execute(
                        TeardownReportOriginal.__table__.select().where(
                            TeardownReportOriginal.report_id == report_id
                        )
                    )
                ).all()
            )
            return [(row.kind, row.target_key) for row in rows]

    assert sorted(asyncio.run(originals())) == [
        ("shot_field", "1:visual"),
        ("shot_field", "4:visual"),
    ]

    # 失败：保留原成功报告并追加「重新拆解失败：」warning（换一个仍在的镜头 s3）
    queued2 = client.post(url, json={"shotId": "s3", "breakpoints": [12.5]})
    assert queued2.status_code == 200, queued2.text

    async def broken(video_path: Any, **kwargs: Any) -> Any:
        raise RuntimeError("镜头重新拆解失败：视觉分析未成功，请稍后重试")

    monkeypatch.setattr(worker_module, "run_resplit_pipeline", broken)
    asyncio.run(
        worker_module.analyze_report(
            Job(
                name="teardown.analyze",
                payload={"reportId": report_id, "resplit": {"shotId": "s3", "breakpoints": [12.5]}},
            )
        )
    )
    kept = client.get(api + f"/teardown/reports/{report_id}").json()["data"]
    assert kept["status"] == "succeeded"
    assert [s["shotId"] for s in kept["result"]["shots"]] == ["s1", "newA", "newB", "s3"]
    assert kept["usage"] == 19
    assert any(w.startswith("重新拆解失败：") for w in kept["warnings"])
    assert any(w.startswith("重新拆解失败：") for w in kept["result"]["warnings"])

    async def drop_feature() -> None:
        async with get_session_factory()() as session:
            row = await session.get(TeardownItemFeature, item_id)
            if row is not None:
                await session.delete(row)
                await session.commit()

    asyncio.run(drop_feature())
    _cleanup(item_id, report_id)
    _cleanup(item_id, failed_id)


def test_scripts_use_stable_shot_ids_and_old_scripts_become_stale(
    client: TestClient, api: str, monkeypatch: pytest.MonkeyPatch
) -> None:

    item_id = "tdtestitem00000000000000000411"
    report_id = "tdtestreport000000000000000411"
    _add_item(item_id)
    _add_report(report_id, item_id, result=_sample_result())
    legacy_id = "tdtestscript000000000000000411"
    script_ids: list[str] = [legacy_id]

    async def seed_legacy() -> None:
        async with get_session_factory()() as session:
            session.add(
                TeardownScript(
                    id=legacy_id,
                    report_id=report_id,
                    item_id=item_id,
                    brief={
                        "product_name": "产品",
                        "selling_points": "轻便",
                        "audience": "人群",
                        "extra": "",
                        "duration_sec": 10,
                        "shot_indices": [1, 2],
                    },
                    script={"title": "旧脚本", "summary": "", "shots": []},
                    model="",
                    status="succeeded",
                    error_message="",
                )
            )
            await session.commit()

    asyncio.run(seed_legacy())
    url = api + f"/teardown/reports/{report_id}/scripts"
    created = client.post(
        url,
        json={"productName": "产品", "sellingPoints": "轻便", "shotIds": ["s3"], "durationSec": 5},
    )
    assert created.status_code == 201, created.text
    created_data = created.json()["data"]
    new_id = created_data["id"]
    script_ids.append(new_id)
    assert created_data["brief"]["shotIds"] == ["s3"]
    assert created_data["brief"]["shotIndices"] == [3]
    assert created_data["selectionStale"] is False

    async def finish_new_script() -> None:
        async with get_session_factory()() as session:
            row = await session.get(TeardownScript, new_id)
            assert row is not None
            row.status = "succeeded"
            await session.commit()

    asyncio.run(finish_new_script())

    # 重拆进行中：旧脚本打开即提示重新选择镜头，重试也直接给出同一提示
    async def mark_resplitting() -> None:
        async with get_session_factory()() as session:
            row = await session.get(TeardownReport, report_id)
            assert row is not None
            row.status = "queued"
            row.stage = "resplit"
            await session.commit()

    asyncio.run(mark_resplitting())
    tasks_running = client.get(api + "/teardown/scripts").json()["data"]
    running_by_id = {t["id"]: t for t in tasks_running}
    assert running_by_id[legacy_id]["selectionStale"] is True
    assert running_by_id[legacy_id]["selectionError"] == "该镜头已重新拆解，请重新选择镜头"
    retry_running = client.post(api + f"/teardown/scripts/{legacy_id}/retry")
    assert retry_running.status_code == 400
    assert "该镜头已重新拆解，请重新选择镜头" in retry_running.text

    # 把报告模拟成 s2 已重新拆成 newA/newB 后的结果（s3 顺延到 4）
    async def apply_resplit() -> None:
        async with get_session_factory()() as session:
            row = await session.get(TeardownReport, report_id)
            assert row is not None
            row.status = "succeeded"
            row.stage = "done"
            result = _sample_result()
            result["shots"] = [
                _make_shot(1, "s1", 0.0, 5.0, "画面1"),
                _make_shot(2, "newA", 5.0, 7.5, "新A"),
                _make_shot(3, "newB", 7.5, 10.0, "新B"),
                _make_shot(4, "s3", 10.0, 15.0, "画面3"),
            ]
            result["split_shots"] = [
                {
                    "parent_shot_id": "s2",
                    "parent_index": 2,
                    "shot_ids": ["newA", "newB"],
                    "breakpoints": [7.5],
                }
            ]
            row.result = result
            await session.commit()

    asyncio.run(apply_resplit())

    tasks = client.get(api + "/teardown/scripts").json()["data"]
    by_id = {t["id"]: t for t in tasks}
    old = by_id[legacy_id]
    assert old["selectionStale"] is True
    assert old["selectionError"] == "该镜头已重新拆解，请重新选择镜头"
    assert old["shots"] == []
    fresh = by_id[new_id]
    assert fresh["selectionStale"] is False
    assert [s["index"] for s in fresh["shots"]] == [4]
    assert fresh["brief"]["shotIndices"] == [4]

    by_report = client.get(url).json()["data"]
    report_by_id = {s["id"]: s for s in by_report}
    assert report_by_id[legacy_id]["selectionStale"] is True
    assert report_by_id[new_id]["selectionStale"] is False

    retry_old = client.post(api + f"/teardown/scripts/{legacy_id}/retry")
    assert retry_old.status_code == 400
    assert "该镜头已重新拆解，请重新选择镜头" in retry_old.text
    retry_old2 = client.post(api + f"/teardown/scripts/{legacy_id}/retry")
    assert retry_old2.status_code == 400

    missing = client.post(
        url,
        json={"productName": "产品", "sellingPoints": "轻便", "shotIds": ["s2"], "durationSec": 5},
    )
    assert missing.status_code == 400
    assert "该镜头已重新拆解，请重新选择镜头" in missing.text

    # 拆分前已排队的旧脚本：worker 生成时也按失效处理，不按顺延序号静默生成
    from infra.queue.base import Job
    from modules.teardown import worker as worker_module

    queued_id = "tdtestscript000000000000000412"
    script_ids.append(queued_id)

    async def seed_queued() -> None:
        async with get_session_factory()() as session:
            session.add(
                TeardownScript(
                    id=queued_id,
                    report_id=report_id,
                    item_id=item_id,
                    brief={
                        "product_name": "产品",
                        "selling_points": "轻便",
                        "audience": "人群",
                        "extra": "",
                        "duration_sec": 5,
                        "shot_indices": [1],
                    },
                    script={},
                    model="",
                    status="queued",
                    error_message="",
                )
            )
            await session.commit()

    asyncio.run(seed_queued())
    asyncio.run(
        worker_module.generate_script_draft(
            Job(name="teardown.script", payload={"scriptId": queued_id})
        )
    )
    failed_script = client.get(api + f"/teardown/scripts/{queued_id}").json()["data"]
    assert failed_script["status"] == "failed"
    assert failed_script["errorMessage"] == "该镜头已重新拆解，请重新选择镜头"

    # 清理脚本行与报告
    async def drop_scripts() -> None:
        async with get_session_factory()() as session:
            await session.execute(delete(TeardownScript).where(TeardownScript.id.in_(script_ids)))
            await session.commit()

    asyncio.run(drop_scripts())
    _cleanup(item_id, report_id)

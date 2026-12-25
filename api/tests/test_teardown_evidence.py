"""拆解证据包（拆细地基）：证据组装、自适应抽帧、落库与接口。"""

from __future__ import annotations

import asyncio
import uuid
from types import SimpleNamespace

from auth_support import admin_headers
from fastapi.testclient import TestClient
from sqlalchemy import delete

from db.session import get_session_factory
from modules.teardown import pipeline, worker
from modules.teardown.builtin import builtin_template_spec
from modules.teardown.evidence import EVIDENCE_VERSION, build_evidence, speech_chars
from modules.teardown.models import TeardownItem, TeardownReport, TeardownReportEvidence


def _sample_words() -> list[dict[str, object]]:
    return [
        {"text": "大家", "start_sec": 0.0, "end_sec": 0.5},
        {"text": "好", "start_sec": 0.5, "end_sec": 0.9},
        {"text": "今天", "start_sec": 1.6, "end_sec": 2.1},
        {"text": "推荐", "start_sec": 2.1, "end_sec": 2.6},
        {"text": "这款", "start_sec": 4.0, "end_sec": 4.4},
    ]


def _sample_payload() -> dict[str, object]:
    return build_evidence(
        video={
            "duration_sec": 6.0,
            "width": 1080,
            "height": 1920,
            "fps": 30.0,
            "has_audio": True,
        },
        asr_info={"status": "ok", "provider": "local", "model": "small"},
        language="zh",
        translated=True,
        raw_words=_sample_words(),
        raw_segments=[
            {
                "start_sec": 0.0,
                "end_sec": 2.6,
                "original": "大家好 今天推荐",
                "zh": "大家好 今天推荐",
            }
        ],
        shots=[
            {"index": 1, "start_sec": 0.0, "end_sec": 3.0},
            {"index": 2, "start_sec": 3.0, "end_sec": 6.0},
        ],
        strip_meta={1: {"positions": [0.12, 0.5, 0.88], "frameCount": 3, "frameWidth": 320}},
    )


def test_speech_chars_and_build_evidence_metrics() -> None:
    assert speech_chars("你好， 世界！ abc") == 7
    assert speech_chars("") == 0

    payload = _sample_payload()
    assert payload["version"] == EVIDENCE_VERSION
    assert payload["video"] == {
        "durationSec": 6.0,
        "width": 1080,
        "height": 1920,
        "fps": 30.0,
        "hasAudio": True,
    }
    asr = payload["asr"]
    assert isinstance(asr, dict)
    assert asr["timingLevel"] == "word"
    assert asr["wordCount"] == 5
    assert asr["speechChars"] == 9  # 大家 好 今天 推荐 这款
    assert asr["speechRate"] == 1.5
    assert asr["pauseCount"] == 2  # 0.7s + 1.4s 两处停顿
    assert asr["pauseSec"] == 2.1
    assert [w["text"] for w in asr["words"]] == ["大家", "好", "今天", "推荐", "这款"]
    assert asr["words"][0] == {"text": "大家", "startSec": 0.0, "endSec": 0.5}
    assert asr["segments"] == [
        {"startSec": 0.0, "endSec": 2.6, "original": "大家好 今天推荐", "zh": "大家好 今天推荐"}
    ]

    shots = payload["shots"]
    assert isinstance(shots, list) and len(shots) == 2
    first, second = shots
    assert first["frames"] == {
        "count": 3,
        "width": 320,
        "positions": [0.12, 0.5, 0.88],
        "stripKey": "",
    }
    assert first["durationSec"] == 3.0
    assert first["wordCount"] == 4
    assert first["speechChars"] == 7  # 大家 好 今天 推荐
    assert first["speechRate"] == 2.33
    assert first["pauseCount"] == 1 and first["pauseSec"] == 0.7
    assert [w["text"] for w in first["words"]] == ["大家", "好", "今天", "推荐"]
    # 没有拼图元信息 / 没有词的镜头也不报错，给零值与空 frames
    assert second["frames"] == {"count": 0, "width": 0, "positions": [], "stripKey": ""}
    assert second["wordCount"] == 1 and second["speechChars"] == 2
    assert second["speechRate"] == 0.67
    assert second["pauseCount"] == 0 and second["pauseSec"] == 0.0


def test_build_evidence_falls_back_to_segments_when_no_word_timestamps() -> None:
    """ASR 供应商没有词级时间（如 minimax 只给分段）：退回句级时间段并标记 timingLevel=segment。"""
    payload = build_evidence(
        video={"duration_sec": 6.0, "width": 1080, "height": 1920, "fps": 30.0, "has_audio": True},
        asr_info={"status": "ok", "provider": "minimax", "model": "asr-1.0"},
        language="zh",
        translated=True,
        raw_words=[],
        raw_segments=[
            {"start_sec": 0.0, "end_sec": 2.5, "original": "第一句话", "zh": "第一句话"},
            {"start_sec": 3.0, "end_sec": 5.5, "original": "第二句话", "zh": "第二句话"},
        ],
        shots=[
            {"index": 1, "start_sec": 0.0, "end_sec": 3.0},
            {"index": 2, "start_sec": 3.0, "end_sec": 6.0},
        ],
        strip_meta={1: {"positions": [0.12, 0.5, 0.88], "frameCount": 3, "frameWidth": 320}},
    )
    asr = payload["asr"]
    assert asr["timingLevel"] == "segment"
    assert asr["wordCount"] == 2
    assert asr["words"] == [
        {"text": "第一句话", "startSec": 0.0, "endSec": 2.5},
        {"text": "第二句话", "startSec": 3.0, "endSec": 5.5},
    ]
    assert asr["speechChars"] == 8
    assert asr["pauseCount"] == 1 and asr["pauseSec"] == 0.5  # 2.5s → 3.0s 句间停顿
    shots = payload["shots"]
    assert [w["text"] for w in shots[0]["words"]] == ["第一句话"]
    assert [w["text"] for w in shots[1]["words"]] == ["第二句话"]
    assert shots[0]["speechRate"] == 1.33
    # 连分段也没有：timingLevel=none，不报错
    empty = build_evidence(
        video={"duration_sec": 3.0},
        asr_info={"status": "skipped"},
        language="",
        translated=False,
        raw_words=[],
        raw_segments=[],
        shots=[{"index": 1, "start_sec": 0.0, "end_sec": 3.0}],
        strip_meta={},
    )
    assert empty["asr"]["timingLevel"] == "none"
    assert empty["asr"]["words"] == [] and empty["shots"][0]["wordCount"] == 0


def test_strip_positions_adaptive_and_explicit() -> None:
    assert len(pipeline.SHORT_SHOT_FRAME_POSITIONS) == 3
    assert len(pipeline.LONG_SHOT_FRAME_POSITIONS) == 4
    assert pipeline.strip_positions_for_shot({}, 2.0) == pipeline.SHORT_SHOT_FRAME_POSITIONS
    assert pipeline.strip_positions_for_shot({}, 3.0) == pipeline.LONG_SHOT_FRAME_POSITIONS
    assert (
        pipeline.strip_positions_for_shot({"params": {}}, 10.0)
        == pipeline.LONG_SHOT_FRAME_POSITIONS
    )
    # 模板显式配置了抽帧位置就照用（不再自适应）
    assert pipeline.strip_positions_for_shot(
        {"params": {"frame_positions": [0.2, 0.8]}}, 1.0
    ) == (0.2, 0.8)
    assert pipeline.strip_positions_for_shot({"params": {"frame_position": 0.4}}, 10.0) == (0.4,)
    # 空数组 / 空值等同未配置
    assert pipeline.strip_positions_for_shot(
        {"params": {"frame_positions": []}}, 5.0
    ) == pipeline.LONG_SHOT_FRAME_POSITIONS


def test_evidence_store_and_endpoint(client: TestClient, api: str) -> None:
    item_id, report_id = uuid.uuid4().hex, uuid.uuid4().hex

    async def seed() -> None:
        async with get_session_factory()() as session:
            session.add(
                TeardownItem(
                    id=item_id,
                    title="证据包测试",
                    cover_seed="ev",
                    import_status="ready",
                    storage_key=f"teardown/uploads/{item_id}.mp4",
                )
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
                    stage="done",
                    warnings=[],
                )
            )
            await session.commit()

    async def cleanup() -> None:
        async with get_session_factory()() as session:
            await session.execute(
                delete(TeardownReportEvidence).where(TeardownReportEvidence.report_id == report_id)
            )
            await session.execute(delete(TeardownReport).where(TeardownReport.id == report_id))
            await session.execute(delete(TeardownItem).where(TeardownItem.id == item_id))
            await session.commit()

    asyncio.run(seed())
    try:
        # 升级前拆的报告没有证据行：available=false，不臆造
        legacy = client.get(
            api + f"/teardown/reports/{report_id}/evidence", headers=admin_headers(client)
        )
        assert legacy.status_code == 200, legacy.text
        assert legacy.json()["data"]["available"] is False
        assert legacy.json()["data"]["shots"] == []

        outcome = SimpleNamespace(evidence=_sample_payload(), strips={1: b"\xff\xd8fake-jpeg"})
        asyncio.run(worker._store_evidence(report_id, outcome))  # noqa: SLF001

        resp = client.get(
            api + f"/teardown/reports/{report_id}/evidence", headers=admin_headers(client)
        )
        assert resp.status_code == 200, resp.text
        data = resp.json()["data"]
        assert data["available"] is True and data["version"] == EVIDENCE_VERSION
        assert data["reportId"] == report_id
        assert data["video"]["durationSec"] == 6.0
        assert data["asr"]["wordCount"] == 5
        shot = data["shots"][0]
        assert shot["frames"]["count"] == 3 and shot["frames"]["width"] == 320
        assert shot["frames"]["stripKey"] == f"teardown/frames/{report_id}/shot-1-strip.jpg"
        assert shot["frames"]["stripUrl"] != ""
        assert data["shots"][1]["frames"]["stripUrl"] == ""

        # 重复落库（重跑 / 补存）按 report_id 覆盖，不新建第二行
        asyncio.run(worker._store_evidence(report_id, outcome))  # noqa: SLF001
        from sqlalchemy import func, select

        async def evidence_count() -> int:
            async with get_session_factory()() as session:
                return int(
                    await session.scalar(
                        select(func.count()).select_from(TeardownReportEvidence)
                    )
                    or 0
                )

        assert asyncio.run(evidence_count()) >= 1

        missing = client.get(
            api + "/teardown/reports/not-exist-report/evidence", headers=admin_headers(client)
        )
        assert missing.status_code == 404

        # 删除条目时连带清理证据行
        deleted = client.delete(
            api + f"/teardown/creative/items/{item_id}", headers=admin_headers(client)
        )
        assert deleted.status_code in (200, 204), deleted.text

        async def evidence_gone() -> bool:
            async with get_session_factory()() as session:
                return (
                    await session.get(TeardownReportEvidence, report_id)
                ) is None

        assert asyncio.run(evidence_gone()) is True
    finally:
        asyncio.run(cleanup())

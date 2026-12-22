"""拆解结果记录实际使用的 ASR：流水线信息整理与结果 Schema 兼容。"""

from __future__ import annotations

from types import SimpleNamespace

from modules.teardown import pipeline
from modules.teardown.schema import ReportResultOut


def test_整理实际ASR信息() -> None:
    transcript = SimpleNamespace(
        provider="minimax",
        upstream_model="asr-1.0",
        model_version="http-minimax-asr-1.0-abcd1234",
        degraded=True,
    )
    assert pipeline._asr_info(transcript, status="ok") == {
        "status": "ok",
        "provider": "minimax",
        "model": "asr-1.0",
        "model_version": "http-minimax-asr-1.0-abcd1234",
        "degraded": True,
        "error": "",
    }


def test_旧式转写对象按model字段推断供应商() -> None:
    local = SimpleNamespace(model="faster-whisper", model_version="fw-1")
    assert pipeline._asr_info(local, status="ok")["provider"] == "local"
    cloud = SimpleNamespace(model="minimax", model_version="v")
    assert pipeline._asr_info(cloud, status="ok")["provider"] == "minimax"


def test_失败与跳过状态() -> None:
    failed = pipeline._asr_info(status="failed", error="口播转写失败：超时")
    assert failed["status"] == "failed" and failed["provider"] == ""
    assert "超时" in failed["error"]
    skipped = pipeline._asr_info(status="skipped")
    assert skipped["status"] == "skipped"


def test_报告结果Schema保留ASR字段且兼容旧结果() -> None:
    old = ReportResultOut.model_validate({"transcript_language": "zh"}).model_dump()
    assert old["asr"]["status"] == "unknown"
    new = ReportResultOut.model_validate(
        {
            "transcript_language": "zh",
            "asr": {
                "status": "ok",
                "provider": "minimax",
                "model": "asr-1.0",
                "model_version": "v",
                "degraded": False,
                "error": "",
            },
        }
    ).model_dump(by_alias=True)
    assert new["asr"]["provider"] == "minimax"
    assert new["asr"]["modelVersion"] == "v"


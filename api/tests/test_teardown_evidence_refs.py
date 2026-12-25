"""拆细 Phase 3：结论回指校验（evidenceRefs / fieldEvidence）与拆准指标。"""

from __future__ import annotations

from modules.teardown.evidence_refs import (
    evaluate_grounding,
    normalize_evidence_refs,
    normalize_field_evidence,
)


def test_normalize_evidence_refs_verifies_ocr_transcript_and_frame() -> None:
    raw = [
        {"claim": "卖点：价格", "source": "ocr", "quote": "价格 ¥99", "frameIndex": 2},
        {"claim": "编造", "source": "ocr", "quote": "不存在的字"},
        {"claim": "口播承诺", "source": "transcript", "quote": "今天推荐"},
        {"claim": "口播编造", "source": "transcript", "quote": "没说过的"},
        {"claim": "画面细节", "source": "frame", "quote": "手持产品展示", "frameIndex": 9},
        {"claim": "坏来源", "source": "audio", "quote": "x"},
        {"claim": "空引用", "source": "ocr", "quote": "  "},
    ]
    kept, dropped = normalize_evidence_refs(
        raw,
        ocr_texts=["价格¥99", "限时"],
        transcript="大家好 今天推荐",
        frame_count=3,
    )
    assert dropped == 4
    assert len(kept) == 3
    # OCR 引用：去空白子串命中 → verified=True
    assert kept[0] == {
        "claim": "卖点：价格",
        "source": "ocr",
        "quote": "价格 ¥99",
        "frameIndex": 0,
        "verified": True,
    }
    # 口播引用命中
    assert kept[1]["source"] == "transcript" and kept[1]["verified"] is True
    # 画面引用保留但无法自动核对；帧号夹到有效范围
    assert kept[2]["source"] == "frame"
    assert kept[2]["verified"] is False and kept[2]["frameIndex"] == 2


def test_normalize_evidence_refs_dedupes_caps_and_handles_bad_input() -> None:
    texts = ["一", "二", "三", "四", "五", "六", "七", "八", "九", "十"]
    raw = [{"claim": "c", "source": "ocr", "quote": t} for t in texts]
    raw.append({"claim": "c", "source": "ocr", "quote": "一"})  # 重复
    kept, dropped = normalize_evidence_refs(raw, ocr_texts=texts, frame_count=3)
    assert len(kept) == 8  # 上限 8 条
    assert dropped == 3  # 重复 1 + 超出 2
    assert normalize_evidence_refs(None, ocr_texts=texts) == ([], 0)
    assert normalize_evidence_refs("not-a-list", ocr_texts=texts) == ([], 0)
    assert normalize_evidence_refs({"claim": "x"}, ocr_texts=texts) == ([], 0)


def test_normalize_field_evidence_filters_shots() -> None:
    raw = {
        "hook_5s": [1, 2, 2, 99, "x", True, 0],
        "audience": "1,2",
        "empty": [],
        "mid": [3],
    }
    out = normalize_field_evidence(raw, shot_count=2)
    assert out == {"hook_5s": [1, 2]}
    out3 = normalize_field_evidence(raw, shot_count=3)
    assert out3 == {"hook_5s": [1, 2], "mid": [3]}
    assert normalize_field_evidence(raw, shot_count=0) == {}
    assert normalize_field_evidence(None, shot_count=3) == {}
    many = {"hook_5s": list(range(1, 20))}
    assert normalize_field_evidence(many, shot_count=30)["hook_5s"] == list(range(1, 13))


def test_evaluate_grounding_metrics() -> None:
    result = {
        "shots": [
            {
                "index": 1,
                "evidence_refs": [
                    {"claim": "a", "source": "ocr", "quote": "x", "verified": True},
                    {"claim": "b", "source": "frame", "quote": "y", "verified": False},
                ],
                "evidence_refs_dropped": 1,
            },
            {"index": 2, "vision_failed": True, "evidence_refs": []},
        ],
        "video_fields": [
            {"key": "hook_5s", "value": "前三秒强钩子", "evidence_shots": [1, 2]},
            {"key": "audience", "value": "未体现", "evidence_shots": []},
        ],
    }
    metrics = evaluate_grounding(result)
    assert metrics["shotsTotal"] == 2
    assert metrics["shotsWithRefs"] == 1 and metrics["shotsWithRefsRatio"] == 0.5
    assert metrics["visionFailedShots"] == 1
    assert metrics["refsTotal"] == 2
    assert metrics["refsVerified"] == 1
    assert metrics["refsFrame"] == 1
    assert metrics["refsDropped"] == 1
    assert metrics["refsVerifiedRatio"] == 0.5
    assert metrics["fieldsTotal"] == 2
    assert metrics["fieldsWithEvidence"] == 1 and metrics["fieldsWithEvidenceRatio"] == 0.5
    assert metrics["fieldLinks"] == 2
    assert metrics["uncertainFields"] == 1
    empty = evaluate_grounding(None)
    assert empty["shotsTotal"] == 0 and empty["refsVerifiedRatio"] is None

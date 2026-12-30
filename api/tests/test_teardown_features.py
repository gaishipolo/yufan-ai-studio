"""成片级内容特征抽取（纯函数，无数据库依赖）。"""

from __future__ import annotations

from typing import Any

from modules.teardown.features import build_item_feature


def _report(**overrides: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "video_tags": [
            {
                "group_id": "g-form",
                "group_name": "创意形式",
                "tags": [{"tag_id": "t-14", "name": "口播"}],
            },
            {
                "group_id": "g-tech-open",
                "group_name": "手法·开头",
                "tags": [{"tag_id": "t-26", "name": "痛点提问"}],
            },
            {
                "group_id": "g-custom",
                "group_name": "自定义",
                "tags": [{"tag_id": "t-99", "name": "不进表"}],
            },
        ],
        "video_fields": [
            {"key": "hook_5s", "value": "两位主播手持内衣展示"},
            {"key": "content_direction", "value": "剧情种草+卖点演示"},
            {"key": "core_selling_points", "value": ["聚拢挺拔", "改善胸型"]},
            {"key": "mid_selling_points", "value": ["聚拢效果"]},
            {"key": "audience", "value": "30岁以上女性", "badge": "ai_guess"},
            {"key": "unknown_field", "value": "词表外字段"},
        ],
        "structure_segments": [
            {
                "index": 0,
                "start_sec": 0.0,
                "end_sec": 5.1,
                "label": "引出产品",
                "stage": "opening",
            },
            {
                "index": 1,
                "start_sec": 5.1,
                "end_sec": 23.9,
                "label": "痛点共情",
                "stage": "opening",
            },
            {
                "index": 2,
                "start_sec": 23.9,
                "end_sec": 61.1,
                "label": "引出产品",
                "stage": "middle",
            },
        ],
        "shots": [
            {"index": 1, "start_sec": 0.0, "end_sec": 2.5},
            {"index": 2, "start_sec": 2.5, "end_sec": 5.1},
            {"index": 3, "start_sec": 5.1, "end_sec": 12.0},
        ],
    }
    base.update(overrides)
    return base


def test_extracts_tags_fields_structure_and_rhythm() -> None:
    payload = build_item_feature(
        item_id="i1",
        yyt_video_id="v1",
        report_id="r1",
        template_revision=5,
        duration_sec=61.1,
        result=_report(),
    )
    assert payload["item_id"] == "i1"
    assert payload["yyt_video_id"] == "v1"
    assert payload["template_revision"] == 5
    assert payload["form_tags"] == ["口播"]
    assert payload["open_tags"] == ["痛点提问"]
    assert payload["mid_tags"] == []
    assert payload["end_tags"] == []
    assert payload["hook_5s"] == "两位主播手持内衣展示"
    assert payload["content_direction"] == "剧情种草+卖点演示"
    assert payload["core_selling_points"] == ["聚拢挺拔", "改善胸型"]
    assert payload["mid_selling_points"] == ["聚拢效果"]
    assert payload["audience"] == "30岁以上女性"
    assert "unknown_field" not in payload
    # 段落标签去重且保持出现顺序
    assert payload["segment_labels"] == ["引出产品", "痛点共情"]
    assert len(payload["segment_seq"]) == 3
    assert payload["segment_seq"][0] == {
        "label": "引出产品",
        "stage": "opening",
        "start_sec": 0.0,
        "end_sec": 5.1,
    }
    # 节奏：前 3 秒窗口按镜头起点算
    assert payload["shot_count"] == 3
    assert payload["first3_shot_count"] == 2
    assert payload["avg_shot_sec"] == 4.0


def test_missing_result_gives_empty_row() -> None:
    payload = build_item_feature(
        item_id="i1",
        yyt_video_id="",
        report_id="r1",
        template_revision=0,
        duration_sec=0.0,
        result=None,
    )
    assert payload["form_tags"] == []
    assert payload["hook_5s"] == ""
    assert payload["core_selling_points"] == []
    assert payload["segment_labels"] == []
    assert payload["segment_seq"] == []
    assert payload["shot_count"] == 0
    assert payload["first3_shot_count"] == 0
    assert payload["avg_shot_sec"] == 0.0


def test_old_template_keeps_absent_fields_empty() -> None:
    """旧模板只有 6 个整条字段：缺的字段留空，不臆造、不回填。"""
    payload = build_item_feature(
        item_id="i1",
        yyt_video_id="v1",
        report_id="r1",
        template_revision=4,
        duration_sec=10.0,
        result=_report(
            video_fields=[{"key": "hook_5s", "value": "钩子"}],
            video_tags=[],
        ),
    )
    assert payload["template_revision"] == 4
    assert payload["hook_5s"] == "钩子"
    assert payload["content_direction"] == ""
    assert payload["core_selling_points"] == []
    assert payload["form_tags"] == []


def test_duplicate_tag_names_are_deduped() -> None:
    """同一标签组里重复的名称只落一次，避免复盘维度把同一条成片重复计数。"""
    payload = build_item_feature(
        item_id="i1",
        yyt_video_id="v1",
        report_id="r1",
        template_revision=5,
        duration_sec=10.0,
        result=_report(
            video_tags=[
                {
                    "group_id": "g-tech-open",
                    "group_name": "手法·开头",
                    "tags": [
                        {"tag_id": "t-26", "name": "痛点提问"},
                        {"tag_id": "t-27", "name": "痛点提问"},
                    ],
                }
            ]
        ),
    )
    assert payload["open_tags"] == ["痛点提问"]

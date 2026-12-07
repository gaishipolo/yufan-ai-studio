"""JSON 围栏剥离的共享行为：随机改写与素材分类共用同一实现。"""

from __future__ import annotations

import pytest

from infra.llm.json_fence import strip_json_fence


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ('{"a": 1}', '{"a": 1}'),
        ('```json\n{"a": 1}\n```', '{"a": 1}'),
        ('```\n{"a": 1}\n```', '{"a": 1}'),
        ('  ```JSON\n{"a": 1}\n```  ', '{"a": 1}'),
        ('```json\n{"a": 1}', '{"a": 1}'),
        ('```\n```', ''),
    ],
)
def test_strip_json_fence(raw: str, expected: str) -> None:
    assert strip_json_fence(raw) == expected
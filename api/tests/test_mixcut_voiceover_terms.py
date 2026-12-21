"""口播词表只读端点：静态内容、权限 any-of，以及「不参与判重」。"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest
from auth_support import admin_headers
from fastapi.testclient import TestClient
from library_support import make_user

from modules.mixcut.voiceover_terms import VOICEOVER_TERMS

API = "/api/v1"
URL = f"{API}/mixcut/voiceover-terms"
SRC = Path(__file__).resolve().parents[1] / "src"

BRAND_WRONG = "羽饭 / 羽泛 / 羽范 / 羽繁 / 雨饭 / 与范"
AMBIGUOUS_WRONGS = ("重粉", "充粉", "塑性", "巨龙 / 驻玉龙")


def test_terms_are_static_and_complete() -> None:
    assert VOICEOVER_TERMS
    wrongs = [term.wrong for term in VOICEOVER_TERMS]
    assert len(set(wrongs)) == len(wrongs), "词表不能有重复的错误形式"

    for term in VOICEOVER_TERMS:
        assert term.wrong.strip()
        assert term.correct.strip()
        assert isinstance(term.note, str)

    by_wrong = {term.wrong: term for term in VOICEOVER_TERMS}
    assert by_wrong[BRAND_WRONG].correct == "雨范"
    assert "双截大醋" in by_wrong
    for wrong in AMBIGUOUS_WRONGS:
        assert wrong in by_wrong
        assert "待确认" in by_wrong[wrong].note, f"{wrong} 的歧义必须写成「待确认」"


def test_endpoint_returns_read_only_three_column_rows(client: TestClient) -> None:
    headers = admin_headers(client)

    response = client.get(URL, headers=headers)

    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert isinstance(data, list) and data
    assert all({"wrong", "correct", "note"} <= set(item) for item in data)
    assert any("待确认" in item["note"] for item in data)

    # 只读：重复调用内容一致（handler 没有可变状态/写副作用）
    again = client.get(URL, headers=headers)
    assert again.status_code == 200
    assert again.json()["data"] == data


def test_endpoint_requires_one_of_the_declared_permissions(client: TestClient) -> None:
    admin = admin_headers(client)
    _, unrelated = make_user(client, admin, ["library:read"])

    response = client.get(URL, headers=unrelated)

    assert response.status_code == 403, response.text


@pytest.mark.parametrize(
    "permission",
    ["mixcut:framework:read", "mixcut:order:create", "model_driver:config:read"],
)
def test_any_of_permissions_can_read(client: TestClient, permission: str) -> None:
    admin = admin_headers(client)
    _, headers = make_user(client, admin, [permission])

    response = client.get(URL, headers=headers)

    assert response.status_code == 200, response.text
    assert response.json()["data"]


def test_judging_code_does_not_import_the_terms_table() -> None:
    """词表只展示：判重链路（transcripts/orders）不得 import 或读取它。"""
    banned = "modules.mixcut.voiceover_terms"
    for name in ("transcripts.py", "orders.py"):
        path = (
            Path(__file__).resolve().parents[2]
            / "apps" / "creative" / "api" / "src" / "modules" / "mixcut" / name
        )
        tree = ast.parse(path.read_text(encoding="utf-8"))
        imported: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module:
                imported.add(node.module)
            elif isinstance(node, ast.Import):
                imported.update(alias.name for alias in node.names)
        assert banned not in imported, f"{name} 不应 import 口播词表"
        assert "voiceover_terms" not in path.read_text(encoding="utf-8")
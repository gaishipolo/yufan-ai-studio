"""runtime_settings 必须被模型注册表与 Alembic 看到。"""

from __future__ import annotations

from db.registry import metadata_tables


def test_runtime_settings_is_registered() -> None:
    assert "runtime_settings" in metadata_tables()

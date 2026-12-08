"""混剪成片来源回填迁移：只认 `library_asset_generation.source_module='mixcut'`。

口径（项目负责人拍板）：

- 只回填「由混剪创建」的资产，即存在 `source_module='mixcut'` 的 generation 行；
- **不能**用 `mixcut_renders.library_asset_id`：那条链可能指向「同内容秒传」
  复用的既有资产（用户原有的上传/生成素材），会被误标；
- `source_key LIKE 'mixcut:%'` 只做人工交叉核对，不参与条件。

用带数据的 sqlite 库验证：先升到回填迁移的上一版，塞入不同来源的资产，再升到
head，断言只有「generated + mixcut 来源」的那一行被改。重复 upgrade 结果不变。
"""

from __future__ import annotations

from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine

API_ROOT = Path(__file__).resolve().parents[1]
PREVIOUS_REVISION = "89b21d4ac5ee"


def _config() -> Config:
    cfg = Config(str(API_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(API_ROOT / "migrations"))
    return cfg


@pytest.fixture()
def migrated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """迁到回填迁移的上一版，返回 sqlite 文件路径。"""
    from core.config import reload_settings
    from db import session as db_session

    db_file = tmp_path / "mixcut-origin.db"
    monkeypatch.setenv("DB_URL", f"sqlite+aiosqlite:///{db_file.as_posix()}")
    reload_settings()
    db_session.reset_state_for_tests()
    try:
        command.upgrade(_config(), PREVIOUS_REVISION)
        yield db_file
    finally:
        reload_settings()
        db_session.reset_state_for_tests()


ASSETS = [
    {
        "id": "a-mixcut",
        "name": "混剪成片.mp4",
        "kind": "video",
        "origin": "generated",
        "owner_id": "u1",
        "source_key": "mixcut:order:cut:render",
    },
    {
        # 来源前缀像混剪、但 generation 是生图：不能被 source_key 误导
        "id": "b-image",
        "name": "生图.png",
        "kind": "image",
        "origin": "generated",
        "owner_id": "u1",
        "source_key": "mixcut:not-really",
    },
    {
        "id": "c-upload",
        "name": "上传.mp4",
        "kind": "video",
        "origin": "upload",
        "owner_id": "u1",
        "source_key": None,
    },
    {
        "id": "d-already",
        "name": "已是混剪.mp4",
        "kind": "video",
        "origin": "mixcut",
        "owner_id": "u1",
        "source_key": None,
    },
    {
        "id": "e-no-gen",
        "name": "无生成记录.mp4",
        "kind": "video",
        "origin": "generated",
        "owner_id": "u1",
        "source_key": None,
    },
]

GENERATIONS = [
    {"asset_id": "a-mixcut", "source_module": "mixcut", "source_task_id": "cut-1"},
    {"asset_id": "b-image", "source_module": "image", "source_task_id": "job-1"},
    {"asset_id": "c-upload", "source_module": "mixcut", "source_task_id": "cut-2"},
    {"asset_id": "d-already", "source_module": "image", "source_task_id": "job-2"},
]


def _seed(db_file: Path) -> None:
    from db import registry
    from db.base import Base

    registry.load_all_models()
    assets = Base.metadata.tables["library_assets"]
    generations = Base.metadata.tables["library_asset_generation"]
    engine = create_engine(f"sqlite:///{db_file.as_posix()}")
    try:
        with engine.begin() as conn:
            conn.execute(assets.insert(), ASSETS)
            conn.execute(generations.insert(), GENERATIONS)
    finally:
        engine.dispose()


def _origins(db_file: Path) -> dict[str, str]:
    engine = create_engine(f"sqlite:///{db_file.as_posix()}")
    try:
        with engine.connect() as conn:
            rows = conn.exec_driver_sql("SELECT id, origin FROM library_assets").fetchall()
    finally:
        engine.dispose()
    return {row[0]: row[1] for row in rows}


def test_only_mixcut_created_assets_are_backfilled(migrated: Path) -> None:
    _seed(migrated)
    command.upgrade(_config(), "head")

    origins = _origins(migrated)
    assert origins["a-mixcut"] == "mixcut", "混剪创建的资产要回填"
    assert origins["b-image"] == "generated", "生图来源的资产不能改（source_key 不参与判断）"
    assert origins["c-upload"] == "upload", "用户上传的资产不能改，即使它有 mixcut 来源行"
    assert origins["d-already"] == "mixcut", "已经是 mixcut 的保持不变"
    assert origins["e-no-gen"] == "generated", "没有生成来源的资产不能改"


def test_upgrade_is_idempotent(migrated: Path) -> None:
    """数据迁移反复执行结果不变：downgrade 是空实现，回滚后重跑 upgrade 仍一致。"""
    _seed(migrated)
    config = _config()
    command.upgrade(config, "head")
    first = _origins(migrated)

    command.downgrade(config, PREVIOUS_REVISION)
    # downgrade 不能把刚回填的 mixcut 无差别改回 generated（会误伤回填后新建的混剪资产）。
    assert _origins(migrated) == first

    command.upgrade(config, "head")
    second = _origins(migrated)

    assert second == first
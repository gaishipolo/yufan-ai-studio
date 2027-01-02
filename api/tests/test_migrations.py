"""迁移与模型的一致性守卫（数据线第一道闸）。

## 为什么必须有这条测试

开发与测试建表走 `Base.metadata.create_all`（`db/session.py`），生产走 Alembic。
**两条路径从来没有被对齐验证过**：加一列、忘了写迁移，测试照样全绿，
生产启动后第一条查询就 `no such column`。这类故障的修复成本极高
（要停服、补迁移、对已经写坏的数据做判断），而提前发现只需要一条测试。

## 它验什么

1. 空库能一路 `upgrade head`（迁移链没有断点、没有依赖历史数据）；
2. 升到 head 之后，`compare_metadata` 与模型零差异（没人改模型不改迁移）；
3. 只有一个 head（分叉的迁移在 `upgrade head` 时会报错，但报错信息很难读）。

测试用**临时 sqlite 文件**而不是内存库：迁移里的 `batch_alter_table`
会重建表，需要真实的文件语义才和落盘行为一致。
"""

from __future__ import annotations

from pathlib import Path

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine

API_ROOT = Path(__file__).resolve().parents[1]


def _config() -> Config:
    cfg = Config(str(API_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(API_ROOT / "migrations"))
    return cfg


@pytest.fixture()
def migrated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """把库迁到 head，返回 sqlite 文件路径；用例结束后把配置与引擎还原。"""
    from core.config import reload_settings
    from db import session as db_session

    db_file = tmp_path / "migrated.db"
    monkeypatch.setenv("DB_URL", f"sqlite+aiosqlite:///{db_file.as_posix()}")
    reload_settings()
    db_session.reset_state_for_tests()
    try:
        command.upgrade(_config(), "head")
        yield db_file
    finally:
        reload_settings()
        db_session.reset_state_for_tests()


def test_single_head() -> None:
    """迁移链只能有一个 head：分叉后 `upgrade head` 失败，而报错指向的是文件而不是原因。"""
    heads = ScriptDirectory.from_config(_config()).get_heads()
    assert len(heads) == 1, f"迁移出现分叉：{heads}"


# `sa.DATETIME` / `sa.TIME` / `sa.DATE` 是 **sqlite 方言专有**类型
# （`sqlalchemy.dialects.sqlite`），通用类型是 `sa.DateTime` / `sa.Time` / `sa.Date`。
# 它们进迁移的唯一途径是 autogenerate 对着一个 **sqlite 库**做反射。
_SQLITE_ONLY_TYPES = (
    "sa.DATETIME(",
    "sa.TIME(",
    "sa.DATE(",
    "from sqlalchemy.dialects.sqlite",
    "from sqlalchemy.dialects import sqlite",
)


def test_migrations_do_not_use_sqlite_only_types() -> None:
    """迁移必须能在 PostgreSQL 上执行：sqlite 专有类型在 PG 上是 `type does not exist`。

    这条守卫的由来：`df546efef239` 的 `downgrade()` 用 `sa.DATETIME()` 重建
    `video_templates`，那是对着 sqlite 反射出来的。upgrade 能过（新表都用通用类型），
    但 `alembic downgrade base` 在 PG 上报 `type "datetime" does not exist`
    —— **回滚部署这条路是断的**，而 sqlite 上一切正常，本地永远测不出来。

    CI 的 PG job 从 run 40 起一直红就是这个（观察期 continue-on-error，
    所以没人被挡住，也就没人发现）。

    纯文本扫描，不需要数据库：本仓的 sqlite 测试跑不到 PG 方言。
    """
    offenders: list[str] = []
    for path in sorted((API_ROOT / "migrations" / "versions").glob("*.py")):
        text = path.read_text(encoding="utf-8")
        for needle in _SQLITE_ONLY_TYPES:
            if needle in text:
                offenders.append(f"{path.name}: {needle}")

    assert not offenders, (
        "迁移里出现了 sqlite 专有类型，PG 上会失败（改用 sa.DateTime / sa.Time / sa.Date）：\n  "
        + "\n  ".join(offenders)
    )


def test_every_migration_defines_downgrade() -> None:
    """每个迁移都要有 `downgrade()`：没有它，出事时回滚不了。

    空实现是允许的（数据迁移常常无法逆向），但**函数必须存在**——
    缺了它 alembic 到这一步会直接 `NotImplementedError`，而发现时机是
    「生产要回滚」的那一刻。
    """
    missing = [
        path.name
        for path in sorted((API_ROOT / "migrations" / "versions").glob("*.py"))
        if "def downgrade(" not in path.read_text(encoding="utf-8")
    ]
    assert not missing, "缺少 downgrade()：" + ", ".join(missing)


def test_migrations_apply_to_empty_database(migrated: Path) -> None:
    """空库能升到 head。这条同时保证「新部署」这条路是通的。"""
    from db import registry

    registry.load_all_models()
    engine = create_engine(f"sqlite:///{migrated.as_posix()}")
    try:
        with engine.connect() as conn:
            version = conn.exec_driver_sql("SELECT version_num FROM alembic_version").scalar()
    finally:
        engine.dispose()
    assert version, "迁移执行后 alembic_version 应当有值"


def test_models_match_migrations(migrated: Path) -> None:
    """模型与迁移零差异。

    出现差异说明有人改了 ORM 却没生成迁移——测试环境（create_all）看不出来，
    生产（Alembic）会缺列缺表。修复方式：`alembic revision --autogenerate`。
    """
    from db import registry
    from db.base import Base

    registry.load_all_models()
    engine = create_engine(f"sqlite:///{migrated.as_posix()}")
    try:
        with engine.connect() as conn:
            context = MigrationContext.configure(conn, opts={"compare_type": True})
            diff = compare_metadata(context, Base.metadata)
    finally:
        engine.dispose()

    assert diff == [], _render_diff(diff)


def test_upgrade_keeps_existing_rows(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """**带数据的库**也要能升上来。

    空库跑迁移是一条几乎不会失败的路径，而事故都发生在有数据的库上：sqlite 的
    batch 模式重建表时，`INSERT ... SELECT` 只带**原有**列，新加列的值全靠它自己的
    `server_default`。若「加列 + 去默认值」写在同一个 batch 块里，重建时那一列
    已经没有默认值，而 SELECT 又不带它 → `NOT NULL constraint failed`。
    本仓库刚踩过一次（`app_meta.version`），空库绿、开发库一升就炸。

    做法：升到 `app_meta` 建表那一版 → 手工塞一行 → 升到 head → 数据还在、新列有值。
    """
    import sqlite3

    from core.config import reload_settings
    from db import session as db_session

    db_file = tmp_path / "seeded.db"
    monkeypatch.setenv("DB_URL", f"sqlite+aiosqlite:///{db_file.as_posix()}")
    reload_settings()
    db_session.reset_state_for_tests()
    try:
        config = _config()
        command.upgrade(config, "dbbea50e7828")
        # 显式 close：`with sqlite3.connect(...)` 只提交不关闭，连接留给 GC 回收时
        # 会在别的线程里抛异常，变成一条与用例无关的 PytestUnhandledThreadException
        conn = sqlite3.connect(db_file)
        try:
            conn.execute(
                "INSERT INTO app_meta (key, value, created_at, updated_at)"
                " VALUES (?, ?, ?, ?)",
                (
                    "permissions.catalog",
                    '["asset:read"]',
                    "2026-01-01 00:00:00.000000",
                    "2026-01-01 00:00:00.000000",
                ),
            )
            conn.commit()
        finally:
            conn.close()
        command.upgrade(config, "head")
        conn = sqlite3.connect(db_file)
        try:
            rows = conn.execute(
                "SELECT key, value, version, updated_by FROM app_meta"
            ).fetchall()
        finally:
            conn.close()
    finally:
        reload_settings()
        db_session.reset_state_for_tests()

    assert rows == [("permissions.catalog", '["asset:read"]', 1, "")], (
        "升级把已有数据弄丢/弄坏：" + repr(rows)
    )


def test_inflight_jobs_survive_the_lease_token_migration(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """加 `lease_token` 会重建 `queued_jobs` 表，在途任务一条都不能丢。

    丢一行的后果不是「少了个任务」：那一行是用户点下去的那次生成的唯一凭证，
    行没了就再也没人会去跑它，页面永远转圈。所以这条用例盯的是「行还在」，
    而不是「列加上了」——后者 `compare_metadata` 已经管了。
    """
    import sqlite3

    from core.config import reload_settings
    from db import session as db_session

    db_file = tmp_path / "jobs.db"
    monkeypatch.setenv("DB_URL", f"sqlite+aiosqlite:///{db_file.as_posix()}")
    reload_settings()
    db_session.reset_state_for_tests()
    try:
        config = _config()
        command.upgrade(config, "a1c4e7f2b930")  # 加列之前的最后一版
        conn = sqlite3.connect(db_file)
        try:
            conn.execute(
                "INSERT INTO queued_jobs (id, name, payload, status, run_at, attempts,"
                " max_attempts, trace_id, last_error, created_at, updated_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    "job-under-upgrade",
                    "image.poll",
                    '{"task": "t-1"}',
                    "running",
                    "2026-01-01 00:00:00.000000",
                    1,
                    3,
                    "trace-1",
                    "",
                    "2026-01-01 00:00:00.000000",
                    "2026-01-01 00:00:00.000000",
                ),
            )
            conn.commit()
        finally:
            conn.close()

        command.upgrade(config, "head")
        conn = sqlite3.connect(db_file)
        try:
            rows = conn.execute(
                "SELECT id, name, status, attempts, lease_token FROM queued_jobs"
            ).fetchall()
        finally:
            conn.close()
    finally:
        reload_settings()
        db_session.reset_state_for_tests()

    assert rows == [("job-under-upgrade", "image.poll", "running", 1, None)], (
        "升级把在途任务弄丢/弄坏了：" + repr(rows)
    )


def test_call_chain_upgrade_preserves_queued_jobs(tmp_path, monkeypatch) -> None:
    """跨多个 revision 的升级不能弄丢在途队列。

    **`replacement_runs` 那一半已经不需要守了**（2026-11-14 P3）：`b8e4c1f90d27`
    会把这张表连同替换链一起删掉，所以「升级后已付费任务还在」从「必须成立」
    变成了「明确不做」。仍在守的是另一件事：队列与在途作业跨 revision 升级后
    必须原样可继续（`queued_jobs` 是执行层的命脉，丢了就是静默停摆）。
    """
    import sqlite3

    from core.config import reload_settings
    from db import session as db_session

    db_file = tmp_path / "call-chain.db"
    monkeypatch.setenv("DB_URL", f"sqlite+aiosqlite:///{db_file.as_posix()}")
    reload_settings()
    db_session.reset_state_for_tests()
    try:
        config = _config()
        command.upgrade(config, "e8f1a3c6b290")
        conn = sqlite3.connect(db_file)
        try:
            conn.execute(
                "INSERT INTO queued_jobs (id,name,payload,status,run_at,attempts,max_attempts,"
                "trace_id,last_error,created_at,updated_at) VALUES "
                "('poll-job','generation.poll','{}','pending','2026-11-11',0,1,"
                "'trace','', '2026-11-11','2026-11-11')"
            )
            conn.commit()
        finally:
            conn.close()
        command.upgrade(config, "head")
        conn = sqlite3.connect(db_file)
        try:
            assert conn.execute(
                "SELECT status, next_job FROM queued_jobs WHERE id='poll-job'"
            ).fetchone() == ("pending", None)
        finally:
            conn.close()
    finally:
        reload_settings()
        db_session.reset_state_for_tests()


def test_mixcut_classification_upgrade_keeps_assets_and_tags(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """分类迁移在**有数据的库**上：素材与标签一行不少，新版本列默认 0。

    这条守的是 `mixcut_assets` 加 `classification_version` 的那一步：sqlite 用
    batch 模式重建表，`INSERT ... SELECT` 只带原有列，新列必须靠自己的
    `server_default` 落值。空库跑一百遍也发现不了「有数据时炸」——本仓已经踩过。

    做法：升到分类迁移之前那一版（`a7c3e9f12b84`，已允许未分类）→ 手工塞一条
    未分类素材 + 一条标签 → 升到 head → 行、标签都在，`classification_version=0`。
    """
    import sqlite3

    from core.config import reload_settings
    from db import session as db_session

    db_file = tmp_path / "mixcut-classified.db"
    monkeypatch.setenv("DB_URL", f"sqlite+aiosqlite:///{db_file.as_posix()}")
    reload_settings()
    db_session.reset_state_for_tests()
    try:
        config = _config()
        command.upgrade(config, "a7c3e9f12b84")
        conn = sqlite3.connect(db_file)
        try:
            conn.execute(
                "INSERT INTO mixcut_tags (id, category_id, name, sort_order,"
                " created_at, updated_at)"
                " VALUES ('tag_up', 'cat_front', '升级标签', 1, '2026-01-01', '2026-01-01')"
            )
            conn.execute(
                "INSERT INTO mixcut_assets (id, library_asset_id, product_id, folder_id,"
                " category_id, created_by, created_at, updated_at)"
                " VALUES ('ref_up', 'lib_up', '', '', NULL, 'u1', '2026-01-01', '2026-01-01')"
            )
            conn.execute(
                "INSERT INTO mixcut_asset_tags (id, mixcut_asset_id, tag_id)"
                " VALUES ('mtag_up', 'ref_up', 'tag_up')"
            )
            conn.commit()
        finally:
            conn.close()

        command.upgrade(config, "head")

        conn = sqlite3.connect(db_file)
        try:
            assets = conn.execute(
                "SELECT id, category_id, classification_version FROM mixcut_assets"
            ).fetchall()
            tags = conn.execute(
                "SELECT mixcut_asset_id, tag_id FROM mixcut_asset_tags"
            ).fetchall()
            columns = [
                row[1] for row in conn.execute("PRAGMA table_info(mixcut_assets)")
            ]
        finally:
            conn.close()
    finally:
        reload_settings()
        db_session.reset_state_for_tests()

    assert assets == [("ref_up", None, 0)], assets
    assert tags == [("ref_up", "tag_up")], tags
    assert "classification_version" in columns, columns
    assert "state_version" not in columns, columns


def test_mixcut_unclassified_downgrade_backfills_the_first_category(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """把 `category_id` 收回 NOT NULL 前，未分类行必须先回填到「排序最靠前」的类别。

    `a7c3e9f12b84` 的 `downgrade()` 是唯一会**写业务数据**的迁移路径（升级不写）。
    没有用例钉住它，回退时就只能靠读代码猜：未分类行会被设成哪个类别、已有类别
    的行会不会被一起改掉。这里用真实 sqlite 文件跑 `downgrade`，断言三件事：
    未分类行回填到排第一的类别、已分类行原样保留、列重新变回 NOT NULL。
    """
    import sqlite3

    from core.config import reload_settings
    from db import session as db_session

    db_file = tmp_path / "mixcut-unclassified-backfill.db"
    monkeypatch.setenv("DB_URL", f"sqlite+aiosqlite:///{db_file.as_posix()}")
    reload_settings()
    db_session.reset_state_for_tests()
    try:
        config = _config()
        command.upgrade(config, "a7c3e9f12b84")
        conn = sqlite3.connect(db_file)
        try:
            # 迁移链会在早期版本塞默认类别：先清空，回填结果只由本用例的行决定。
            conn.execute("DELETE FROM mixcut_categories")
            # 排序与插入顺序相反：回填必须按 sort_order，不是按插入顺序。
            conn.execute(
                "INSERT INTO mixcut_categories (id, name, sort_order,"
                " created_at, updated_at) VALUES ('cat_late', '后段', 9,"
                " '2026-01-01', '2026-01-01')"
            )
            conn.execute(
                "INSERT INTO mixcut_categories (id, name, sort_order,"
                " created_at, updated_at) VALUES ('cat_front', '前段', 1,"
                " '2026-01-01', '2026-01-01')"
            )
            conn.execute(
                "INSERT INTO mixcut_assets (id, library_asset_id, product_id, folder_id,"
                " category_id, created_by, created_at, updated_at)"
                " VALUES ('ref_unclassified', 'lib_u', '', '', NULL, 'u1',"
                " '2026-01-01', '2026-01-01')"
            )
            conn.execute(
                "INSERT INTO mixcut_assets (id, library_asset_id, product_id, folder_id,"
                " category_id, created_by, created_at, updated_at)"
                " VALUES ('ref_late', 'lib_l', '', '', 'cat_late', 'u1',"
                " '2026-01-01', '2026-01-01')"
            )
            conn.commit()
        finally:
            conn.close()

        command.downgrade(config, "f6a1c8d2e940")  # a7c3 的父版本

        conn = sqlite3.connect(db_file)
        try:
            rows = conn.execute(
                "SELECT id, category_id FROM mixcut_assets ORDER BY id"
            ).fetchall()
            columns = {
                row[1]: row for row in conn.execute("PRAGMA table_info(mixcut_assets)")
            }
        finally:
            conn.close()
    finally:
        reload_settings()
        db_session.reset_state_for_tests()

    assert rows == [("ref_late", "cat_late"), ("ref_unclassified", "cat_front")], rows
    assert columns["category_id"][3] == 1, "回退后 category_id 必须重新是 NOT NULL"


def test_mixcut_unclassified_downgrade_creates_the_front_category(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """一条类别都没有时，回退要兜底建 `cat_front`（与 `f6a1c8d2e940` 同一取舍）。

    否则 NOT NULL 收紧会失败，整个回退卡在半路——库停在「可空」状态而没人知道。
    """
    import sqlite3

    from core.config import reload_settings
    from db import session as db_session

    db_file = tmp_path / "mixcut-unclassified-default.db"
    monkeypatch.setenv("DB_URL", f"sqlite+aiosqlite:///{db_file.as_posix()}")
    reload_settings()
    db_session.reset_state_for_tests()
    try:
        config = _config()
        command.upgrade(config, "a7c3e9f12b84")
        conn = sqlite3.connect(db_file)
        try:
            conn.execute("DELETE FROM mixcut_categories")
            conn.execute(
                "INSERT INTO mixcut_assets (id, library_asset_id, product_id, folder_id,"
                " category_id, created_by, created_at, updated_at)"
                " VALUES ('ref_unclassified', 'lib_u', '', '', NULL, 'u1',"
                " '2026-01-01', '2026-01-01')"
            )
            conn.commit()
        finally:
            conn.close()

        command.downgrade(config, "f6a1c8d2e940")

        conn = sqlite3.connect(db_file)
        try:
            categories = conn.execute(
                "SELECT id, name FROM mixcut_categories ORDER BY id"
            ).fetchall()
            rows = conn.execute(
                "SELECT id, category_id FROM mixcut_assets"
            ).fetchall()
        finally:
            conn.close()
    finally:
        reload_settings()
        db_session.reset_state_for_tests()

    assert categories == [("cat_front", "前段")], categories
    assert rows == [("ref_unclassified", "cat_front")], rows


def _render_diff(diff: list) -> str:
    lines = ["模型与迁移不一致（生产会用迁移建表，缺的列/表只会在生产炸）："]
    for item in diff:
        # compare_metadata 的返回是「元组或元组列表」，两种都要能读
        entries = item if isinstance(item, list) else [item]
        for entry in entries:
            if not isinstance(entry, tuple):
                lines.append(f"  - {entry}")
                continue
            kind = entry[0]
            if kind == "add_table":
                lines.append(f"  - 迁移缺表：{entry[1].name}")
            elif kind == "remove_table":
                lines.append(f"  - 迁移里多出表：{entry[1].name}")
            elif kind == "add_column":
                lines.append(f"  - 迁移缺列：{entry[2]} . {entry[3].name}")
            elif kind == "remove_column":
                lines.append(f"  - 迁移里多出列：{entry[2]} . {entry[3].name}")
            else:
                lines.append(f"  - {kind}: {entry[1:]}")
    return "\n".join(lines)


def test_slot_source_is_folded_into_type_with_data(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`source` 并进 `type` 的那一刀，**带数据的库**也要能升上来。

    两处要改：`template_spec_slots.source = 'pack'` 的行要变成 `type = 'pack'`，
    草稿 JSON（`template_specs.draft`）里的 `"source": "pack"` 要并进去再删键。
    后者尤其容易漏 —— 它是 JSON，`compare_metadata` 看不见它，空库跑一百遍也不会
    报错；而漏了之后 `SpecSlotIn` 的 `extra="forbid"` 会让那份草稿**一打开就 422**。

    顺带守「加列 + 去默认值写在同一批 batch 里会炸」这个坑（见上一条用例）：
    新列 `tag_id` 是 NOT NULL、最后还要去掉 server_default，重排表时不能丢值。
    """
    import json
    import sqlite3

    from core.config import reload_settings
    from db import session as db_session

    db_file = tmp_path / "slots.db"
    monkeypatch.setenv("DB_URL", f"sqlite+aiosqlite:///{db_file.as_posix()}")
    reload_settings()
    db_session.reset_state_for_tests()
    try:
        config = _config()
        command.upgrade(config, "f4b8d2a61c07")
        draft = {
            "key": "fold-demo",
            "name": "合并演示",
            "model": "agnes-video-2.5-flash",
            "params": {},
            "prompt": "把 {{slot:source}} 换成 {{slot:views*}}",
            "slots": [
                {
                    "key": "source",
                    "type": "video",
                    "source": "asset",
                    "binding": "fixed",
                    "assetId": "v1",
                    "position": 0,
                },
                {
                    "key": "views",
                    "type": "image",
                    "source": "pack",
                    "binding": "user",
                    "position": 1,
                },
            ],
        }
        conn = sqlite3.connect(db_file)
        try:
            conn.execute(
                "INSERT INTO template_specs (id, spec_key, name, description, owner_id,"
                " status, draft, revision, fingerprint, current_version)"
                " VALUES (?, ?, ?, '', 'u1', 'published', ?, 1, '', 1)",
                ("spec-1", "fold-demo", "合并演示", json.dumps(draft, ensure_ascii=False)),
            )
            for slot_key, slot_type, source, position in (
                ("source", "video", "asset", 0),
                ("views", "image", "pack", 1),
            ):
                conn.execute(
                    "INSERT INTO template_spec_slots (id, version_id, slot_key, type,"
                    " source, binding, ref_mode, min_count, max_count, label,"
                    " usage_text, asset_id, pack_id, position)"
                    " VALUES (?, 'ver-1', ?, ?, ?, 'user', 'mixed', 1, 1, '', '',"
                    " NULL, NULL, ?)",
                    (f"slot-{position}", slot_key, slot_type, source, position),
                )
            conn.commit()
        finally:
            conn.close()

        command.upgrade(config, "head")

        conn = sqlite3.connect(db_file)
        try:
            stored = json.loads(
                conn.execute(
                    "SELECT draft FROM template_specs WHERE id = 'spec-1'"
                ).fetchone()[0]
            )
            rows = conn.execute(
                "SELECT slot_key, type, tag_id FROM template_spec_slots ORDER BY position"
            ).fetchall()
            columns = [row[1] for row in conn.execute("PRAGMA table_info(template_spec_slots)")]
        finally:
            conn.close()
    finally:
        reload_settings()
        db_session.reset_state_for_tests()

    # 草稿 JSON：`source` 键整体消失（不是留个空壳）；封装槽位随后被撤成
    # **空的图片槽位**（`c3d8e1f04a7b`：素材封装下线，槽位类型已没有 pack）
    assert [slot["type"] for slot in stored["slots"]] == ["video", "image"]
    assert all("source" not in slot for slot in stored["slots"]), stored["slots"]
    # 槽位行：同上，且新列有默认值
    assert rows == [("source", "video", ""), ("views", "image", "")]
    assert "source" not in columns


def test_download_job_manifest_moves_to_the_link_table(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """下载任务的资产清单从 JSON 列搬到关联表，**带数据的库**也要搬对。

    搬错的后果分两种，两样都**不会报错**：

    - 漏搬 → 引用检查查不到 → 判成「没人引用」→ 不可逆删除放行；
    - 顺序丢了 → 包内文件序号乱（序号来自清单顺序）。

    所以这两条都要钉住：关联表里有几行、行序如何、计数列有没有回填、
    JSON 列是不是真的没了。

    做法：升到搬迁之前那一版 → 手工塞一条带 3 个资产的任务 → 升到 head。
    """
    import json
    import sqlite3

    from core.config import reload_settings
    from db import session as db_session

    db_file = tmp_path / "downloads.db"
    monkeypatch.setenv("DB_URL", f"sqlite+aiosqlite:///{db_file.as_posix()}")
    reload_settings()
    db_session.reset_state_for_tests()
    try:
        config = _config()
        command.upgrade(config, "c4f1a82e7b60")  # 搬迁之前那一版
        conn = sqlite3.connect(db_file)
        try:
            conn.execute(
                "INSERT INTO library_download_jobs (id, owner_id, asset_ids, status,"
                " storage_key, size_bytes, error, created_at, updated_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    "job-1",
                    "u1",
                    json.dumps(["a1", "a2", "a3"]),
                    "succeeded",
                    "library/downloads/x.zip",
                    0,
                    "",
                    "2026-01-01 00:00:00.000000",
                    "2026-01-01 00:00:00.000000",
                ),
            )
            conn.commit()
        finally:
            conn.close()

        command.upgrade(config, "head")

        conn = sqlite3.connect(db_file)
        try:
            rows = conn.execute(
                "SELECT job_id, asset_id, position FROM library_download_job_assets"
                " ORDER BY job_id, position"
            ).fetchall()
            counts = conn.execute(
                "SELECT id, asset_count FROM library_download_jobs"
            ).fetchall()
            columns = [
                row[1] for row in conn.execute("PRAGMA table_info(library_download_jobs)")
            ]
        finally:
            conn.close()
    finally:
        reload_settings()
        db_session.reset_state_for_tests()

    # 清单搬过来了，顺序不变
    assert rows == [("job-1", "a1", 0), ("job-1", "a2", 1), ("job-1", "a3", 2)], rows
    # 冗余的个数回填了（列表页显示「几个文件」靠它）
    assert counts == [("job-1", 3)], counts
    # 旧 JSON 列真的没了
    assert "asset_ids" not in columns, columns


def test_mixcut_reference_rows_upgrade_keeps_assets_and_tags(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """剪辑素材改成「引用一行」时，**带数据的库**不能丢素材也不能丢标签。

    老库里 `library_asset_id` 就是主键，一条素材一条标签行。升级后：

    - 每条老素材要拿到一条新的引用 id（且稳定、非空、互不相同）；
    - 原片 id 降级成普通列，产品/文件夹落到空串哨兵（未归属 / 未归档）；
    - 标签改挂引用 id，标签数一条不少。

    迁移写错的表现不是报错，而是「标签静默消失」或「素材打不开」——
    两种都要等到上线后才发现，所以这里连标签行数一起钉。
    """
    import sqlite3

    from core.config import reload_settings
    from db import session as db_session

    db_file = tmp_path / "mixcut-refs.db"
    monkeypatch.setenv("DB_URL", f"sqlite+aiosqlite:///{db_file.as_posix()}")
    reload_settings()
    db_session.reset_state_for_tests()
    try:
        config = _config()
        command.upgrade(config, "c3d4e5f6a7b8")  # 引用行之前那一版
        conn = sqlite3.connect(db_file)
        try:
            conn.execute(
                "INSERT INTO mixcut_tags (id, name, sort_order, created_at, updated_at)"
                " VALUES ('tag_up', '升级标签', 1, '2026-01-01', '2026-01-01')"
            )
            for asset_id, category in (
                ("lib-asset-a", "cat_front"),
                ("lib-asset-b", "cat_back"),
            ):
                conn.execute(
                    "INSERT INTO mixcut_assets"
                    " (library_asset_id, category_id, created_by, created_at, updated_at)"
                    " VALUES (?, ?, 'u1', '2026-01-01', '2026-01-01')",
                    (asset_id, category),
                )
            conn.execute(
                "INSERT INTO mixcut_asset_tags (id, library_asset_id, tag_id)"
                " VALUES ('mtag-1', 'lib-asset-a', 'tag_up')"
            )
            conn.commit()
        finally:
            conn.close()

        command.upgrade(config, "head")

        conn = sqlite3.connect(db_file)
        try:
            rows = conn.execute(
                "SELECT id, library_asset_id, product_id, folder_id, category_id"
                " FROM mixcut_assets ORDER BY library_asset_id"
            ).fetchall()
            tags = conn.execute(
                "SELECT mat.id, ma.library_asset_id, mat.tag_id"
                " FROM mixcut_asset_tags AS mat"
                " JOIN mixcut_assets AS ma ON ma.id = mat.mixcut_asset_id"
            ).fetchall()
            tables = {
                row[0]
                for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
            }
        finally:
            conn.close()
    finally:
        reload_settings()
        db_session.reset_state_for_tests()

    assert [(row[1], row[2], row[3], row[4]) for row in rows] == [
        ("lib-asset-a", "", "", "cat_front"),
        ("lib-asset-b", "", "", "cat_back"),
    ], rows
    reference_ids = [row[0] for row in rows]
    assert all(reference_ids), "每条老素材都要补上引用 id"
    assert len(set(reference_ids)) == len(reference_ids), "引用 id 不能重复"
    assert tags == [("mtag-1", "lib-asset-a", "tag_up")], "标签要跟着引用搬过去"
    assert {"mixcut_products", "mixcut_folders"} <= tables


def test_mixcut_asset_location_unique_merge_keeps_earliest_and_tags(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """加「同产品+同文件夹+同原片」唯一约束前，先把重复引用合并掉。

    策略（与 ticket 03 约定一致）：保留最早一条（`created_at`，再按 `id`），
    类别取最早那条，标签取并集；被删掉的重复引用不能再在列表里出现。
    合并完再加唯一约束——有旧重复数据的库也要能一次升级成功。
    """
    import sqlite3

    from core.config import reload_settings
    from db import session as db_session

    db_file = tmp_path / "mixcut-location-unique.db"
    monkeypatch.setenv("DB_URL", f"sqlite+aiosqlite:///{db_file.as_posix()}")
    reload_settings()
    db_session.reset_state_for_tests()
    try:
        config = _config()
        command.upgrade(config, "a7c9e1b3d5f2")  # 唯一约束之前那一版
        conn = sqlite3.connect(db_file)
        try:
            conn.execute(
                "INSERT INTO mixcut_products (id, name, sort_order, archived, created_by,"
                " created_at, updated_at) VALUES ('prod_1', '产品一', 1, 0, 'u1',"
                " '2026-01-01', '2026-01-01')"
            )
            conn.execute(
                "INSERT INTO mixcut_folders (id, product_id, parent_id, name, sort_order,"
                " created_at, updated_at) VALUES ('fold_1', 'prod_1', '', '目录', 1,"
                " '2026-01-01', '2026-01-01')"
            )
            for tag_id in ("tag_a", "tag_b"):
                conn.execute(
                    "INSERT INTO mixcut_tags (id, name, sort_order, created_at, updated_at)"
                    f" VALUES ('{tag_id}', '{tag_id}', 1, '2026-01-01', '2026-01-01')"
                )
            rows = (
                ("ref_old", "cat_front", "2026-01-01"),
                ("ref_new", "cat_back", "2026-02-01"),
            )
            for reference_id, category, created in rows:
                conn.execute(
                    "INSERT INTO mixcut_assets (id, library_asset_id, product_id, folder_id,"
                    " category_id, created_by, created_at, updated_at)"
                    " VALUES (?, 'lib_1', 'prod_1', 'fold_1', ?, 'u1', ?, ?)",
                    (reference_id, category, created, created),
                )
            conn.execute(
                "INSERT INTO mixcut_asset_tags (id, mixcut_asset_id, tag_id)"
                " VALUES ('t1', 'ref_old', 'tag_a')"
            )
            conn.execute(
                "INSERT INTO mixcut_asset_tags (id, mixcut_asset_id, tag_id)"
                " VALUES ('t2', 'ref_new', 'tag_b')"
            )
            conn.execute(
                "INSERT INTO mixcut_asset_tags (id, mixcut_asset_id, tag_id)"
                " VALUES ('t3', 'ref_new', 'tag_a')"
            )
            # 另一个位置上的同一原片：不同文件夹，不算重复
            conn.execute(
                "INSERT INTO mixcut_assets (id, library_asset_id, product_id, folder_id,"
                " category_id, created_by, created_at, updated_at)"
                " VALUES ('ref_other', 'lib_1', 'prod_1', '', 'cat_front', 'u1',"
                " '2026-03-01', '2026-03-01')"
            )
            conn.commit()
        finally:
            conn.close()

        command.upgrade(config, "head")
        command.downgrade(config, "a7c9e1b3d5f2")
        command.upgrade(config, "head")

        conn = sqlite3.connect(db_file)
        try:
            kept = conn.execute(
                "SELECT id, category_id FROM mixcut_assets WHERE folder_id = 'fold_1'"
            ).fetchall()
            tags = conn.execute(
                "SELECT mixcut_asset_id, tag_id FROM mixcut_asset_tags"
                " WHERE mixcut_asset_id = 'ref_old' ORDER BY tag_id"
            ).fetchall()
            indexes = conn.execute("PRAGMA index_list('mixcut_assets')").fetchall()
            unique_columns = []
            for index_row in indexes:
                if not index_row[2]:
                    continue
                unique_columns.append(
                    tuple(
                        info[2]
                        for info in conn.execute(
                            f"PRAGMA index_info('{index_row[1]}')"
                        ).fetchall()
                    )
                )
            duplicate_error = None
            try:
                conn.execute(
                    "INSERT INTO mixcut_assets (id, library_asset_id, product_id, folder_id,"
                    " category_id, created_by, created_at, updated_at)"
                    " VALUES ('ref_dup', 'lib_1', 'prod_1', 'fold_1', 'cat_front', 'u1',"
                    " '2026-04-01', '2026-04-01')"
                )
            except sqlite3.IntegrityError as error:  # pragma: no cover - 断言用
                duplicate_error = str(error)
        finally:
            conn.close()
    finally:
        reload_settings()
        db_session.reset_state_for_tests()

    assert kept == [("ref_old", "cat_front")], "保留最早一条，类别取最早那条"
    assert tags == [("ref_old", "tag_a"), ("ref_old", "tag_b")], "标签取并集"
    assert duplicate_error is not None, "唯一约束要真的落到库上"
    assert ("product_id", "folder_id", "library_asset_id") in unique_columns, unique_columns


def test_scene_boundaries_table_upgrades_and_downgrades(migrated: Path) -> None:
    """镜头边界缓存表：upgrade 建表、downgrade 回退到上一版时删表（空表可逆）。"""
    import sqlite3

    config = _config()
    parent_rev = "c4f8a1d29b60"

    def table_exists() -> bool:
        conn = sqlite3.connect(migrated)
        try:
            row = conn.execute(
                "SELECT name FROM sqlite_master"
                " WHERE type='table' AND name='mixcut_scene_boundaries'"
            ).fetchone()
        finally:
            conn.close()
        return row is not None

    assert table_exists(), "升到 head 后应有镜头边界缓存表"

    command.downgrade(config, parent_rev)
    assert not table_exists(), "回退到上一版应删掉新表"

    command.upgrade(config, "head")
    assert table_exists()
    heads = ScriptDirectory.from_config(config).get_heads()
    assert heads == ["d2a6c9e4f1b7"], heads


def test_cut_effects_column_is_nullable_and_old_rows_stay_null(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """B 的 effects 列：升级后旧行必须是 NULL（= 不扰动），且列可空。"""
    import sqlite3

    from core.config import reload_settings
    from db import session as db_session

    db_file = tmp_path / "effects.db"
    monkeypatch.setenv("DB_URL", f"sqlite+aiosqlite:///{db_file.as_posix()}")
    reload_settings()
    db_session.reset_state_for_tests()
    try:
        config = _config()
        command.upgrade(config, "d5a9b3c7e104")
        conn = sqlite3.connect(db_file)
        try:
            conn.execute(
                "INSERT INTO mixcut_cuts"
                ' (id, order_id, "index", status, seed, picks, created_at, updated_at)'
                " VALUES ('cut_legacy', 'order_legacy', 0, 'queued', 'seed', '[]',"
                " '2026-01-01 00:00:00.000000', '2026-01-01 00:00:00.000000')"
            )
            conn.commit()
        finally:
            conn.close()

        command.upgrade(config, "head")
        conn = sqlite3.connect(db_file)
        try:
            effects = conn.execute(
                "SELECT effects FROM mixcut_cuts WHERE id = 'cut_legacy'"
            ).fetchone()
            columns = {
                row[1]: row[3]
                for row in conn.execute("PRAGMA table_info('mixcut_cuts')").fetchall()
            }
        finally:
            conn.close()
    finally:
        reload_settings()
        db_session.reset_state_for_tests()

    assert effects == (None,), "旧数据升级后 effects 必须是 NULL"
    assert columns["effects"] == 0, "effects 必须允许 NULL"


def test_asset_transcripts_table_has_composite_key_and_status_index(
    migrated: Path,
) -> None:
    """语音转写缓存：四列复合主键 + status 索引，升级后可直接查。"""
    import sqlite3

    conn = sqlite3.connect(migrated)
    try:
        columns = conn.execute("PRAGMA table_info('mixcut_asset_transcripts')").fetchall()
        indexes = conn.execute(
            "PRAGMA index_list('mixcut_asset_transcripts')"
        ).fetchall()
    finally:
        conn.close()

    assert [row[1] for row in columns] == [
        "library_asset_id",
        "model",
        "model_version",
        "language",
        "status",
        "text",
        "segments",
        "error",
        "computed_at",
        "created_at",
        "updated_at",
    ]
    primary_key = [
        row[1]
        for row in sorted(columns, key=lambda item: item[5])
        if row[5]
    ]
    assert primary_key == [
        "library_asset_id",
        "model",
        "model_version",
        "language",
    ]
    assert any(
        row[1] == "ix_mixcut_asset_transcripts_status" for row in indexes
    )


def test_render_error_detail_column_is_nullable_and_old_rows_stay_null(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """批次2：升级后旧 render 的 error_detail 必须是 NULL，且列可空。"""
    import sqlite3

    from core.config import reload_settings
    from db import session as db_session

    db_file = tmp_path / "render-error-detail.db"
    monkeypatch.setenv("DB_URL", f"sqlite+aiosqlite:///{db_file.as_posix()}")
    reload_settings()
    db_session.reset_state_for_tests()
    try:
        config = _config()
        command.upgrade(config, "c1a7d4e92b60")
        conn = sqlite3.connect(db_file)
        try:
            conn.execute(
                "INSERT INTO mixcut_renders"
                " (id, cut_id, order_id, attempt, status, progress, temp_key,"
                " temp_size_bytes, duration, error_code, error, library_asset_id,"
                " created_at, updated_at)"
                " VALUES ('r_old', 'c_old', 'o_old', 1, 'failed', 0, '', 0, NULL,"
                " 'RENDER_FAILED', '旧失败', '', '2026-01-01 00:00:00.000000',"
                " '2026-01-01 00:00:00.000000')"
            )
            conn.commit()
        finally:
            conn.close()

        command.upgrade(config, "head")
        conn = sqlite3.connect(db_file)
        try:
            detail = conn.execute(
                "SELECT error_detail FROM mixcut_renders WHERE id = 'r_old'"
            ).fetchone()
            columns = {
                row[1]: row[3]
                for row in conn.execute("PRAGMA table_info('mixcut_renders')").fetchall()
            }
        finally:
            conn.close()
    finally:
        reload_settings()
        db_session.reset_state_for_tests()

    assert detail == (None,), "旧数据升级后 error_detail 必须是 NULL"
    assert columns["error_detail"] == 0, "error_detail 必须允许 NULL"


def test_template_first_published_at_backfill_and_downgrade(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """模板 `first_published_at`：加列、回填、降级删列、再升级恢复。

    回填口径：仅有公开发布过历史的行（`published_at IS NOT NULL AND
    current_version > 0`）才填；值为「所有版本里最早的 published_at」，
    没有版本行时退回 head 的 published_at。仅测试中 / 草稿必须保持 NULL。
    """
    import sqlite3

    from core.config import reload_settings
    from db import session as db_session

    db_file = tmp_path / "first-published.db"
    monkeypatch.setenv("DB_URL", f"sqlite+aiosqlite:///{db_file.as_posix()}")
    reload_settings()
    db_session.reset_state_for_tests()
    parent = "b8f3c1d2e4a5"
    expected = {
        "spec-a": "2026-11-20",
        "spec-b": "2026-12-01",
        "spec-c": None,
        "spec-d": "2026-12-02",
        "spec-e": None,
    }
    try:
        config = _config()
        command.upgrade(config, parent)

        conn = sqlite3.connect(db_file)
        try:
            before_columns = [
                row[1] for row in conn.execute("PRAGMA table_info(template_specs)")
            ]
            assert "first_published_at" not in before_columns

            specs = [
                # (id, key, status, current_version, published_at)
                ("spec-a", "spec-a", "published", 2, "2026-12-05 00:00:00.000000"),
                ("spec-b", "spec-b", "testing", 1, "2026-12-01 00:00:00.000000"),
                ("spec-c", "spec-c", "testing", 1, None),
                ("spec-d", "spec-d", "published", 1, "2026-12-02 00:00:00.000000"),
                ("spec-e", "spec-e", "draft", 0, None),
            ]
            for spec_id, spec_key, status, current_version, published_at in specs:
                conn.execute(
                    "INSERT INTO template_specs (id, spec_key, name, description,"
                    " owner_id, status, draft, revision, fingerprint, current_version,"
                    " published_at, tag_ids)"
                    " VALUES (?, ?, ?, '', 'u1', ?, '{}', 1, '', ?, ?, '[]')",
                    (
                        spec_id,
                        spec_key,
                        spec_key,
                        status,
                        current_version,
                        published_at,
                    ),
                )

            versions = [
                ("ver-a1", "spec-a", 1, "2026-11-20 00:00:00.000000"),
                ("ver-a2", "spec-a", 2, "2026-12-05 00:00:00.000000"),
                ("ver-b1", "spec-b", 1, "2026-12-01 00:00:00.000000"),
                ("ver-c1", "spec-c", 1, "2026-12-10 00:00:00.000000"),
                # spec-d 没有任何版本行：COALESCE 回退到 head.published_at
            ]
            for version_id, spec_id, version, published_at in versions:
                conn.execute(
                    "INSERT INTO template_spec_versions (id, spec_id, version, model,"
                    " allowed_models, params, prompt, random_prompt, demo_asset_id,"
                    " fingerprint, published_by, published_at)"
                    " VALUES (?, ?, ?, 'm', '[]', '{}', '', '', NULL, '', 'u1', ?)",
                    (version_id, spec_id, version, published_at),
                )
            conn.commit()
        finally:
            conn.close()

        command.upgrade(config, "head")
        conn = sqlite3.connect(db_file)
        try:
            rows = dict(
                conn.execute(
                    "SELECT spec_key, first_published_at FROM template_specs"
                ).fetchall()
            )
            after_columns = [
                row[1] for row in conn.execute("PRAGMA table_info(template_specs)")
            ]
        finally:
            conn.close()

        def check_rows(values: dict[str, str | None]) -> None:
            assert set(values) == set(expected), values
            for spec_key, prefix in expected.items():
                if prefix is None:
                    assert values[spec_key] is None, (spec_key, values[spec_key])
                else:
                    assert values[spec_key] is not None, spec_key
                    assert values[spec_key].startswith(prefix), (
                        spec_key,
                        values[spec_key],
                    )

        assert "first_published_at" in after_columns
        check_rows(rows)

        command.downgrade(config, parent)
        conn = sqlite3.connect(db_file)
        try:
            downgraded_columns = [
                row[1] for row in conn.execute("PRAGMA table_info(template_specs)")
            ]
        finally:
            conn.close()
        assert "first_published_at" not in downgraded_columns

        command.upgrade(config, "head")
        conn = sqlite3.connect(db_file)
        try:
            restored_columns = [
                row[1] for row in conn.execute("PRAGMA table_info(template_specs)")
            ]
            restored_rows = dict(
                conn.execute(
                    "SELECT spec_key, first_published_at FROM template_specs"
                ).fetchall()
            )
        finally:
            conn.close()
        assert "first_published_at" in restored_columns
        check_rows(restored_rows)
    finally:
        reload_settings()
        db_session.reset_state_for_tests()


def test_template_frame_columns_upgrade_and_downgrade(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """B1 帧槽列：旧行升级后 frame NULL / count 3 / model ''，降级删列、再升级恢复。"""
    import sqlite3

    from core.config import reload_settings
    from db import session as db_session

    db_file = tmp_path / "template-frame-columns.db"
    monkeypatch.setenv("DB_URL", f"sqlite+aiosqlite:///{db_file.as_posix()}")
    reload_settings()
    db_session.reset_state_for_tests()
    parent = "9e4b7c2f1a6d"
    try:
        config = _config()
        command.upgrade(config, parent)
        conn = sqlite3.connect(db_file)
        try:
            version_cols = [
                row[1] for row in conn.execute("PRAGMA table_info(template_spec_versions)")
            ]
            slot_cols = [
                row[1] for row in conn.execute("PRAGMA table_info(template_spec_slots)")
            ]
            assert "frame_candidate_count" not in version_cols
            assert "frame_image_model" not in version_cols
            assert "frame" not in slot_cols
            conn.execute(
                "INSERT INTO template_spec_versions (id, spec_id, version, model,"
                " allowed_models, params, prompt, random_prompt, demo_asset_id,"
                " fingerprint, published_by, published_at)"
                " VALUES ('ver-old', 'spec-old', 1, 'm', '[]', '{}', 'p', '', NULL,"
                " '', 'u1', '2026-01-01 00:00:00.000000')"
            )
            conn.execute(
                "INSERT INTO template_spec_slots (id, version_id, slot_key, type,"
                " binding, ref_mode, group_key, group_label, min_count, max_count,"
                " label, asset_id, tag_ids, tag_id, filled_text, empty_text,"
                " empty_text_from_anchor, position)"
                " VALUES ('slot-old', 'ver-old', 'hero', 'image', 'user', 'mixed',"
                " '', '', 1, 1, '主图', NULL, '[]', '', '', '', 0, 0)"
            )
            conn.commit()
        finally:
            conn.close()

        command.upgrade(config, "head")
        conn = sqlite3.connect(db_file)
        try:
            version_row = conn.execute(
                "SELECT frame_candidate_count, frame_image_model"
                " FROM template_spec_versions WHERE id = 'ver-old'"
            ).fetchone()
            slot_row = conn.execute(
                "SELECT frame FROM template_spec_slots WHERE id = 'slot-old'"
            ).fetchone()
            version_cols = [
                row[1] for row in conn.execute("PRAGMA table_info(template_spec_versions)")
            ]
            slot_cols = [
                row[1] for row in conn.execute("PRAGMA table_info(template_spec_slots)")
            ]
        finally:
            conn.close()
        assert version_row == (3, "")
        assert slot_row == (None,)
        assert "frame_candidate_count" in version_cols
        assert "frame_image_model" in version_cols
        assert "frame" in slot_cols

        command.downgrade(config, parent)
        conn = sqlite3.connect(db_file)
        try:
            downgraded_version_cols = [
                row[1] for row in conn.execute("PRAGMA table_info(template_spec_versions)")
            ]
            downgraded_slot_cols = [
                row[1] for row in conn.execute("PRAGMA table_info(template_spec_slots)")
            ]
        finally:
            conn.close()
        assert "frame_candidate_count" not in downgraded_version_cols
        assert "frame_image_model" not in downgraded_version_cols
        assert "frame" not in downgraded_slot_cols

        command.upgrade(config, "head")
        conn = sqlite3.connect(db_file)
        try:
            version_row = conn.execute(
                "SELECT frame_candidate_count, frame_image_model"
                " FROM template_spec_versions WHERE id = 'ver-old'"
            ).fetchone()
            slot_row = conn.execute(
                "SELECT frame FROM template_spec_slots WHERE id = 'slot-old'"
            ).fetchone()
            restored_version_cols = [
                row[1] for row in conn.execute("PRAGMA table_info(template_spec_versions)")
            ]
            restored_slot_cols = [
                row[1] for row in conn.execute("PRAGMA table_info(template_spec_slots)")
            ]
        finally:
            conn.close()
        assert version_row == (3, "")
        assert slot_row == (None,)
        assert "frame_candidate_count" in restored_version_cols
        assert "frame_image_model" in restored_version_cols
        assert "frame" in restored_slot_cols
    finally:
        reload_settings()
        db_session.reset_state_for_tests()


def test_template_frame_batches_columns_upgrade_and_downgrade(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """B2 帧候选表与列：旧行默认 purpose='user' / frame_refs_json=''，降级删表删列。"""
    import sqlite3

    from core.config import reload_settings
    from db import session as db_session

    db_file = tmp_path / "template-frame-batches.db"
    monkeypatch.setenv("DB_URL", f"sqlite+aiosqlite:///{db_file.as_posix()}")
    reload_settings()
    db_session.reset_state_for_tests()
    parent = "b1f3a7c9d2e4"
    try:
        config = _config()
        command.upgrade(config, parent)
        conn = sqlite3.connect(db_file)
        try:
            video_cols = [r[1] for r in conn.execute("PRAGMA table_info(video_tasks)")]
            image_cols = [r[1] for r in conn.execute("PRAGMA table_info(image_jobs)")]
            tables = {
                r[0]
                for r in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                )
            }
            assert "frame_refs_json" not in video_cols
            assert "purpose" not in image_cols
            assert "template_frame_batches" not in tables
            assert "template_frame_candidates" not in tables
            conn.execute(
                "INSERT INTO video_tasks (id, title, prompt, status, model,"
                " duration_sec, aspect_ratio, progress, cover_url, author_id,"
                " author_name, downloadable, billing_mode, params_json,"
                " created_at, updated_at)"
                " VALUES ('task-old', '旧任务', 'p', 'completed', 'm', 5, '9:16', 100,"
                " '', 'u1', '作者', 1, 'free', '', '2026-01-01 00:00:00',"
                " '2026-01-01 00:00:00')"
            )
            conn.execute(
                "INSERT INTO image_jobs (id, name, prompt, size, cover_url, owner_id,"
                " created_at, updated_at)"
                " VALUES ('img-old', '旧生图', 'p', '1024x1024', '', 'u1',"
                " '2026-01-01 00:00:00', '2026-01-01 00:00:00')"
            )
            conn.commit()
        finally:
            conn.close()

        command.upgrade(config, "head")
        conn = sqlite3.connect(db_file)
        try:
            task_row = conn.execute(
                "SELECT frame_refs_json FROM video_tasks WHERE id = 'task-old'"
            ).fetchone()
            image_row = conn.execute(
                "SELECT purpose FROM image_jobs WHERE id = 'img-old'"
            ).fetchone()
            tables = {
                r[0]
                for r in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                )
            }
            batch_cols = [
                r[1] for r in conn.execute("PRAGMA table_info(template_frame_batches)")
            ]
            candidate_cols = [
                r[1]
                for r in conn.execute("PRAGMA table_info(template_frame_candidates)")
            ]
        finally:
            conn.close()
        assert task_row == ("",)
        assert image_row == ("user",)
        assert {"template_frame_batches", "template_frame_candidates"} <= tables
        assert {"inputs_json", "selections_json", "expires_at"} <= set(batch_cols)
        assert {"storage_key", "image_job_id", "attempts"} <= set(candidate_cols)

        command.downgrade(config, parent)
        conn = sqlite3.connect(db_file)
        try:
            video_cols = [r[1] for r in conn.execute("PRAGMA table_info(video_tasks)")]
            image_cols = [r[1] for r in conn.execute("PRAGMA table_info(image_jobs)")]
            tables = {
                r[0]
                for r in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                )
            }
        finally:
            conn.close()
        assert "frame_refs_json" not in video_cols
        assert "purpose" not in image_cols
        assert "template_frame_batches" not in tables
        assert "template_frame_candidates" not in tables

        command.upgrade(config, "head")
        conn = sqlite3.connect(db_file)
        try:
            task_row = conn.execute(
                "SELECT frame_refs_json FROM video_tasks WHERE id = 'task-old'"
            ).fetchone()
            image_row = conn.execute(
                "SELECT purpose FROM image_jobs WHERE id = 'img-old'"
            ).fetchone()
        finally:
            conn.close()
        assert task_row == ("",)
        assert image_row == ("user",)
    finally:
        reload_settings()
        db_session.reset_state_for_tests()


def test_compliance_rules_seeded_on_migration(migrated: Path) -> None:
    """卡审台迁移：建 5 张表，并把旧 script_audit 的 12 条规则种子写入 K 表。"""
    import json
    import sqlite3

    conn = sqlite3.connect(migrated)
    try:
        tables = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }
        rows = conn.execute(
            "SELECT code, risk_level, match_type, field_scope, source_channel, source_ref,"
            " terms FROM teardown_compliance_rules ORDER BY code"
        ).fetchall()
        k_sequence = conn.execute(
            "SELECT next_value FROM teardown_object_sequences WHERE kind = 'K'"
        ).fetchone()
    finally:
        conn.close()
    assert {
        "teardown_object_sequences",
        "teardown_compliance_rules",
        "teardown_compliance_checks",
        "teardown_compliance_hits",
        "teardown_card_submissions",
    } <= tables
    assert len(rows) == 12
    assert [row[0] for row in rows] == [f"K-{i:04d}" for i in range(1, 13)]
    assert all(row[1] in ("high", "medium", "low") for row in rows)
    assert all(row[2] == "regex" for row in rows)
    assert all(row[4] == "historical" for row in rows)
    visual = [row for row in rows if "visual_prompt" in row[3]]
    assert len(visual) == 4
    assert all("visual_prompt" not in row[3] for row in rows if row not in visual)
    assert rows[7][0] == "K-0008" and rows[7][5] == "extreme_word"
    assert any("最低价" in term for term in json.loads(rows[7][6]))
    # 种子占用 K-0001..K-0012，序列必须推进到 13，后续取号才不会撞唯一约束
    assert k_sequence == (13,)


def test_repair_migration_heals_legacy_c9e_db(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """模拟旧版迁移升到 c9e 的库：缺 K 序列、缺审稿 version 列与在途唯一索引，修复迁移全部补齐。"""
    import asyncio
    import sqlite3

    from core.config import reload_settings
    from db import session as db_session

    db_file = tmp_path / "k-seq-repair.db"
    monkeypatch.setenv("DB_URL", f"sqlite+aiosqlite:///{db_file.as_posix()}")
    reload_settings()
    db_session.reset_state_for_tests()
    try:
        config = _config()
        command.upgrade(config, "c9e4f1a7d2b6")
        conn = sqlite3.connect(db_file)
        try:
            conn.execute("DELETE FROM teardown_object_sequences WHERE kind = 'K'")
            # 旧版 a7c3 / f4d2 迁移没有这两项（原地修正只影响新库），先删掉模拟旧库结构
            conn.execute("DROP INDEX IF EXISTS uq_teardown_work_orders_active_version")
            conn.execute("ALTER TABLE teardown_review_orders DROP COLUMN version")
            conn.commit()
        finally:
            conn.close()
        command.upgrade(config, "head")
        conn = sqlite3.connect(db_file)
        try:
            seq = conn.execute(
                "SELECT next_value FROM teardown_object_sequences WHERE kind = 'K'"
            ).fetchone()
            rule_count = conn.execute(
                "SELECT COUNT(*) FROM teardown_compliance_rules"
            ).fetchone()[0]
            review_version = next(
                (
                    row
                    for row in conn.execute("PRAGMA table_info(teardown_review_orders)")
                    if row[1] == "version"
                ),
                None,
            )
            wo_index = next(
                (
                    row
                    for row in conn.execute("PRAGMA index_list(teardown_work_orders)")
                    if row[1] == "uq_teardown_work_orders_active_version"
                ),
                None,
            )
            wo_index_sql = conn.execute(
                "SELECT sql FROM sqlite_master WHERE type = 'index' "
                "AND name = 'uq_teardown_work_orders_active_version'"
            ).fetchone()
        finally:
            conn.close()
        from modules.teardown.object_code import next_object_code

        async def take() -> str:
            async with db_session.get_session_factory()() as session:
                code = await next_object_code(session, "K")
                await session.rollback()
                return code

        issued = asyncio.run(take())
    finally:
        reload_settings()
        db_session.reset_state_for_tests()

    assert rule_count == 12
    assert seq == (13,)
    assert issued == "K-0013"
    assert review_version is not None
    assert review_version[3] == 1
    assert str(review_version[4]).strip("'") == "0"
    assert wo_index is not None and wo_index[2] == 1 and wo_index[4] == 1
    assert wo_index_sql is not None and "status != 'cancelled'" in wo_index_sql[0]

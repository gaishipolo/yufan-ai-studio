"""混剪范围限制的运维配置：默认值、校验、热刷新、页面与访问器一致性。

守卫的是四件事：

- 默认值写在代码里（5000 / 500 / 8 / true），没有数据库行时访问器与页面都这么说；
- 非法值（零、负数、超范围、非整数、非布尔）在接口层被拒并说明原因，一个字都不落库；
- 写库后本副本立刻生效，其它副本靠 revision 轮询收敛；
- 页面「当前值」与运行时一致：env 写成 `yes` 这类合法别名要归一成生效值，
  非法值要回落默认值并把原因告诉页面；
- 页面清单与 `modules.mixcut.scope_config` 的声明不漂移（键名 / 默认值 / 区间）。
"""

from __future__ import annotations

import logging

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete

from core.config import get_settings
from db.runtime_settings import RuntimeSetting
from db.session import get_session_factory
from infra.runtime_settings import store
from infra.runtime_settings.resolve import get_resolver, reset_resolver
from modules.mixcut import scope_config as sc
from modules.model_driver import runtime_config as rc

GROUP = "混剪"
SCOPE_KEYS = (
    sc.POOL_KEY,
    sc.MANUAL_KEY,
    sc.ASSET_DURATION_KEY,
    sc.CUT_DURATION_KEY,
    sc.DEPTH_KEY,
    sc.DESCENDANTS_KEY,
)


async def _wipe() -> None:
    async with get_session_factory()() as session:
        await session.execute(
            delete(RuntimeSetting).where(RuntimeSetting.key.in_(list(SCOPE_KEYS)))
        )
        await session.commit()


@pytest.fixture(autouse=True)
async def clean(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "config_secret_key", "test-master-key")
    for key in SCOPE_KEYS:
        monkeypatch.delenv(key, raising=False)
    await _wipe()
    reset_resolver()
    sc._warned.clear()
    yield
    reset_resolver()
    sc._warned.clear()
    await _wipe()


async def _apply(values: dict[str, str], actor: str = "t") -> rc.ConfigUpdate:
    async with get_session_factory()() as session:
        return await rc.apply_updates(session, values, actor=actor)


async def _stored(key: str) -> RuntimeSetting | None:
    async with get_session_factory()() as session:
        return await session.get(RuntimeSetting, key)


async def _items() -> dict[str, rc.ConfigItem]:
    await get_resolver().refresh(force=True)
    return {item.key: item for item in rc.list_items()}


# --------------------------------------------------------------------------- #
# 默认值：代码声明，页面如实展示
# --------------------------------------------------------------------------- #
async def test_defaults_match_the_design() -> None:
    limits = sc.get_scope_limits()

    assert limits.max_pool == 5000
    assert limits.max_manual == 500
    assert limits.asset_max_duration_sec == 30
    assert limits.cut_max_duration_sec == 45
    assert limits.folder_max_depth == 8
    assert limits.folder_include_descendants is True


async def test_page_shows_value_default_and_source() -> None:
    """页面要能同时说清「现在是多少」「默认多少」「这个值从哪来」。"""
    items = await _items()

    for key in SCOPE_KEYS:
        item = items[key]
        assert item.group == GROUP
        assert item.source == "default"
        assert item.value == item.default
        assert item.editable is True
        assert item.secret is False

    assert items[sc.POOL_KEY].value == "5000"
    assert items[sc.MANUAL_KEY].value == "500"
    assert items[sc.ASSET_DURATION_KEY].value == "30"
    assert items[sc.CUT_DURATION_KEY].value == "45"
    assert items[sc.DEPTH_KEY].value == "8"
    # 布尔项出参统一 true / false，页面开关直接比较这个字符串
    assert items[sc.DESCENDANTS_KEY].value == "true"

    pool = items[sc.POOL_KEY]
    assert (pool.input_type, pool.minimum, pool.maximum) == ("integer", 1, 1_000_000)
    asset_duration = items[sc.ASSET_DURATION_KEY]
    assert (asset_duration.minimum, asset_duration.maximum) == (1, 3600)
    cut_duration = items[sc.CUT_DURATION_KEY]
    assert (cut_duration.minimum, cut_duration.maximum) == (1, 3600)
    assert (items[sc.DEPTH_KEY].minimum, items[sc.DEPTH_KEY].maximum) == (1, 32)
    assert items[sc.DESCENDANTS_KEY].input_type == "boolean"


async def test_page_default_survives_a_database_override() -> None:
    """默认值不是「当前值」的别名：库里改了之后，默认值仍是代码里那个。"""
    await _apply({sc.POOL_KEY: "9000"})

    item = (await _items())[sc.POOL_KEY]
    assert (item.value, item.source, item.default) == ("9000", "database", "5000")


# --------------------------------------------------------------------------- #
# 校验：零、负数、超范围、非整数、非布尔一律拒绝并说明原因
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize(
    ("key", "value", "reason"),
    [
        (sc.POOL_KEY, "0", "1–1000000"),
        (sc.POOL_KEY, "-5", "整数"),
        (sc.POOL_KEY, "1000001", "1–1000000"),
        (sc.POOL_KEY, "8.5", "整数"),
        (sc.POOL_KEY, "1e3", "整数"),
        (sc.POOL_KEY, "many", "整数"),
        (sc.MANUAL_KEY, "0", "1–1000000"),
        (sc.MANUAL_KEY, "1000001", "1–1000000"),
        (sc.ASSET_DURATION_KEY, "0", "1–3600"),
        (sc.ASSET_DURATION_KEY, "3601", "1–3600"),
        (sc.CUT_DURATION_KEY, "0", "1–3600"),
        (sc.CUT_DURATION_KEY, "3601", "1–3600"),
        (sc.DEPTH_KEY, "0", "1–32"),
        (sc.DEPTH_KEY, "33", "1–32"),
        (sc.DESCENDANTS_KEY, "maybe", "true / false"),
    ],
)
async def test_invalid_values_are_rejected_with_reason(
    key: str, value: str, reason: str
) -> None:
    with pytest.raises(ValueError) as excinfo:
        await _apply({key: value})

    assert reason in str(excinfo.value), "拒绝时必须说清合法范围"
    assert await _stored(key) is None, "校验失败不能落库"


async def test_valid_values_are_normalized() -> None:
    await _apply({sc.POOL_KEY: " 12 ", sc.DESCENDANTS_KEY: "no", sc.DEPTH_KEY: "032"})

    assert (await _stored(sc.POOL_KEY)).value == "12"
    assert (await _stored(sc.DESCENDANTS_KEY)).value == "false"
    assert (await _stored(sc.DEPTH_KEY)).value == "32"


@pytest.mark.parametrize(
    ("key", "value"),
    [
        (sc.POOL_KEY, "1"),
        (sc.POOL_KEY, "1000000"),
        (sc.MANUAL_KEY, "1"),
        (sc.MANUAL_KEY, "1000000"),
        (sc.ASSET_DURATION_KEY, "1"),
        (sc.ASSET_DURATION_KEY, "3600"),
        (sc.CUT_DURATION_KEY, "1"),
        (sc.CUT_DURATION_KEY, "3600"),
        (sc.DEPTH_KEY, "1"),
        (sc.DEPTH_KEY, "32"),
    ],
)
async def test_interval_boundaries_are_usable(key: str, value: str) -> None:
    """区间两端本身就是可用值，不只是错误文案里的两个数字。

    这条钉的是「写入校验 / 页面属性 / 访问器区间」三处会不会一起改小：只断言
    错误文案里含 `1–1000000`，单改闭包会红、单改属性会红，但两边一起改就全绿
    —— 页面放行 1000000、写入路径照收，访问器却把它判成非法并静默回落默认值
    （2026-12-04 评审 M2）。边界必须真的写得进去、读得出来。
    """
    await _apply({key: value})
    assert (await _stored(key)).value == value

    await get_resolver().refresh(force=True)
    limits = sc.get_scope_limits()
    actual = {
        sc.POOL_KEY: limits.max_pool,
        sc.MANUAL_KEY: limits.max_manual,
        sc.ASSET_DURATION_KEY: limits.asset_max_duration_sec,
        sc.CUT_DURATION_KEY: limits.cut_max_duration_sec,
        sc.DEPTH_KEY: limits.folder_max_depth,
    }[key]
    assert actual == int(value)


# --------------------------------------------------------------------------- #
# 热刷新：本副本立刻生效，其它副本靠 revision 轮询收敛
# --------------------------------------------------------------------------- #
async def test_change_takes_effect_without_restart() -> None:
    assert sc.get_scope_limits().max_pool == 5000

    await _apply({sc.POOL_KEY: "700", sc.DESCENDANTS_KEY: "false"})

    limits = sc.get_scope_limits()
    assert limits.max_pool == 700
    assert limits.folder_include_descendants is False


async def test_other_replica_converges_after_polling() -> None:
    """绕过页面直接写库 = 别的副本刚保存：本副本要等 revision 轮询才看到新值。"""
    async with get_session_factory()() as session:
        await store.write(
            session, {sc.DEPTH_KEY: "5"}, secret_keys=set(), actor="other-replica"
        )

    assert sc.get_scope_limits().folder_max_depth == 8, "还没轮询到，不能提前变"

    await get_resolver().refresh()  # 轮询任务发现 revision 前进
    assert sc.get_scope_limits().folder_max_depth == 5


# --------------------------------------------------------------------------- #
# 来源优先级：环境变量 > 数据库 > 默认值
# --------------------------------------------------------------------------- #
async def test_environment_value_wins_and_is_read_only(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(sc.DEPTH_KEY, "5")

    assert sc.get_scope_limits().folder_max_depth == 5
    item = (await _items())[sc.DEPTH_KEY]
    assert (item.source, item.editable, item.value) == ("environment", False, "5")

    result = await _apply({sc.DEPTH_KEY: "9"})
    assert result.skipped == (sc.DEPTH_KEY,)
    assert await _stored(sc.DEPTH_KEY) is None


async def test_environment_values_are_displayed_as_the_effective_value(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """页面「当前值」必须是运行时会用的值，不是 env 原文。

    `=yes` 是校验器明确接受并归一成 `true` 的写法：原文透传会让开关显示「关闭」
    而运行时是开启 —— 显示态与运行态相反，比少一位数更容易让人做错判断
    （2026-12-04 评审 I1）。整数的 ` 8 ` 同理，页面应该显示归一后的 `8`。
    """
    monkeypatch.setenv(sc.DESCENDANTS_KEY, "yes")
    monkeypatch.setenv(sc.DEPTH_KEY, " 08 ")

    items = await _items()
    descendants = items[sc.DESCENDANTS_KEY]
    assert (descendants.value, descendants.source) == ("true", "environment")
    assert descendants.warning == "", "合法的别名不是配置错误，不该报警"
    depth = items[sc.DEPTH_KEY]
    assert depth.value == "8", "首尾空格与前导零都该在展示前去掉"
    assert depth.warning == ""

    limits = sc.get_scope_limits()
    assert limits.folder_include_descendants is True
    assert limits.folder_max_depth == 8


async def test_existing_boolean_switch_gets_the_same_treatment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """正向外溢：免费队列开关也是布尔项，`=on` 同样必须显示成开启。

    `list_items` 的归一按 `input_type` 走，不区分是不是本 ticket 新增的键 ——
    这条用例把这个「顺带修好」的效果钉住，免得将来只给混剪四项开后门。
    """
    key = "LIBTV_FREE_QUEUE_ENABLED"
    assert key in {field.key for field in rc.FIELDS}, f"{key} 没被发现，用例会空转"
    monkeypatch.setenv(key, "on")

    item = (await _items())[key]
    assert (item.value, item.input_type) == ("true", "boolean")


async def test_invalid_environment_value_is_explained_to_the_page(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """非法 env 不能只给一个「看起来正常」的值：页面要说清按默认值生效了。"""
    monkeypatch.setenv(sc.POOL_KEY, "abc")

    item = (await _items())[sc.POOL_KEY]
    assert (item.value, item.source, item.editable) == ("5000", "environment", False)
    assert "环境变量值非法" in item.warning
    assert "默认值 5000" in item.warning
    # 说的是同一个数：展示值 = 访问器真正用的值
    assert sc.get_scope_limits().max_pool == 5000


async def test_invalid_environment_boolean_is_explained_to_the_page(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(sc.DESCENDANTS_KEY, "maybe")

    item = (await _items())[sc.DESCENDANTS_KEY]
    assert (item.value, item.default) == ("true", "true")
    assert "只接受 true / false" in item.warning
    assert "默认值 true" in item.warning
    assert sc.get_scope_limits().folder_include_descendants is True


async def test_empty_environment_value_is_not_shown_as_off(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """env 写成空串也是「配错了」，不能显示成关闭。

    `.env` 里留着 `KEY=` 是运维最常犯的写法之一：访问器把它当非法值回落默认值
    （true），页面若把空串直接映射成 `false`，开关显示关闭、运行时却开启 ——
    与 I1 同一条反例，只差一个字符（2026-12-04 复评 F1）。
    """
    monkeypatch.setenv(sc.DESCENDANTS_KEY, "")

    item = (await _items())[sc.DESCENDANTS_KEY]
    assert (item.value, item.source, item.editable) == ("true", "environment", False)
    assert "环境变量值非法" in item.warning
    assert "默认值 true" in item.warning
    assert sc.get_scope_limits().folder_include_descendants is True


async def test_empty_environment_integer_uses_the_default(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(sc.DEPTH_KEY, "")

    item = (await _items())[sc.DEPTH_KEY]
    assert (item.value, item.source) == ("8", "environment")
    assert "默认值 8" in item.warning
    assert sc.get_scope_limits().folder_max_depth == 8


async def test_invalid_environment_value_falls_back_and_warns_once(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """环境变量写成 `abc` 时不抛异常：候选池请求不该因为一条 env 全 500。"""
    monkeypatch.setenv(sc.POOL_KEY, "abc")

    with caplog.at_level(logging.WARNING):
        assert sc.get_scope_limits().max_pool == 5000
    assert any(sc.POOL_KEY in record.getMessage() for record in caplog.records)

    caplog.clear()
    with caplog.at_level(logging.WARNING):
        assert sc.get_scope_limits().max_pool == 5000
    assert not [r for r in caplog.records if sc.POOL_KEY in r.getMessage()], (
        "同一个坏值不该把日志刷爆"
    )


async def test_out_of_range_database_row_falls_back(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """手改库绕过页面时（`store.write` 不做校验）也要回到默认值而不是崩。"""
    async with get_session_factory()() as session:
        await store.write(session, {sc.DEPTH_KEY: "99"}, secret_keys=set(), actor="t")

    assert sc.get_scope_limits().folder_max_depth == 8


# --------------------------------------------------------------------------- #
# 清单边界：只收声明过的范围键；业务数据不进配置页
# --------------------------------------------------------------------------- #
async def test_group_exposes_only_declared_scope_keys() -> None:
    items = await _items()
    grouped = [item for item in items.values() if item.group == GROUP]

    assert {item.key for item in grouped} == set(SCOPE_KEYS)
    # 产品 / 文件夹是业务数据，走自己的管理页
    assert all(item.key.startswith("MIXCUT_") for item in grouped)
    assert not {item.key for item in grouped} & {"product", "folder", "MIXCUT_PRODUCT"}


async def test_page_declaration_matches_accessor() -> None:
    """键名 / 默认值 / 区间在两处声明，这条守卫把两边钉死。"""
    declared = {field.key: field for field in rc.FIELDS if field.group == GROUP}
    accessible = {field.key: field for field in sc.SCOPE_FIELDS}

    assert set(declared) == set(accessible)

    for key, source_of_truth in accessible.items():
        page = declared[key]
        assert page.default == source_of_truth.default, f"{key} 默认值漂移"
        assert (page.minimum, page.maximum) == (
            source_of_truth.minimum,
            source_of_truth.maximum,
        ), f"{key} 区间漂移"
        assert page.input_type == source_of_truth.kind, f"{key} 控件类型漂移"
        assert page.secret is False and page.required is False


async def test_only_declared_keys_can_be_written() -> None:
    """新增配置键要发版：拼错的键名不能被当成「新配置」收进来。"""
    with pytest.raises(ValueError, match="不支持编辑"):
        await _apply({"MIXCUT_SCOPE_MAX_POOLS": "10"})


# --------------------------------------------------------------------------- #
# HTTP：页面走的路由 + 权限沿用 OPS 页
# --------------------------------------------------------------------------- #
def test_http_round_trip_reads_and_writes(client: TestClient, api: str) -> None:
    response = client.put(
        f"{api}/model-driver/config",
        json={"values": {sc.POOL_KEY: "1200"}},
    )
    assert response.status_code == 200, response.text
    assert response.json()["data"]["updated"] == [sc.POOL_KEY]

    body = client.get(f"{api}/model-driver/config").json()["data"]
    item = next(entry for entry in body["items"] if entry["key"] == sc.POOL_KEY)
    assert (item["value"], item["source"], item["default"]) == ("1200", "database", "5000")
    assert item["group"] == GROUP
    assert (item["minimum"], item["maximum"]) == (1, 1_000_000)
    assert GROUP in body["groups"]


def test_http_rejects_out_of_range_with_reason(client: TestClient, api: str) -> None:
    for value, reason in (("0", "1–32"), ("-1", "整数"), ("33", "1–32")):
        response = client.put(
            f"{api}/model-driver/config",
            json={"values": {sc.DEPTH_KEY: value}},
        )
        assert response.status_code == 400, response.text
        assert reason in response.json()["message"]


def test_http_requires_the_ops_config_permission(
    client: TestClient, api: str
) -> None:
    from auth_support import admin_headers
    from library_support import make_user

    admin = admin_headers(client)
    # 只有混剪素材权限：页面能看素材库，但改不了运维配置
    _asset_user, asset_headers = make_user(client, admin, ["mixcut:asset:read"])

    response = client.get(f"{api}/model-driver/config", headers=asset_headers)
    assert response.status_code == 403, response.text
    response = client.put(
        f"{api}/model-driver/config",
        json={"values": {sc.POOL_KEY: "1"}},
        headers=asset_headers,
    )
    assert response.status_code == 403, response.text

    # 沿用 OPS 配置权限的账号照常可写
    _ops_user, ops_headers = make_user(
        client, admin, ["model_driver:config:read", "model_driver:config:write"]
    )
    response = client.put(
        f"{api}/model-driver/config",
        json={"values": {sc.POOL_KEY: "1"}},
        headers=ops_headers,
    )
    assert response.status_code == 200, response.text
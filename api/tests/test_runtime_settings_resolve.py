"""resolver：优先级、revision 刷新、驱动 Settings 覆盖、库不可用时的降级。"""

from __future__ import annotations

import pytest

from core.config import get_settings
from db.runtime_settings import RuntimeSetting
from db.session import get_session_factory
from infra.runtime_settings import store
from infra.runtime_settings.resolve import ConfigUnavailable, get_resolver, reset_resolver
from infra.runtime_settings.store import write


@pytest.fixture(autouse=True)
async def clean(monkeypatch: pytest.MonkeyPatch) -> None:
    from sqlalchemy import delete

    monkeypatch.setattr(get_settings(), "config_secret_key", "test-master-key")

    async def wipe() -> None:
        async with get_session_factory()() as session:
            await session.execute(delete(RuntimeSetting))
            await session.commit()

    await wipe()
    reset_resolver()
    yield
    reset_resolver()
    # 收尾也要清：留下按「测试主密钥」加密的行，后面任何一次用真实（空的）
    # 主密钥启动的应用都会在启动加载时炸掉——现场还看不出是这个用例留下的。
    await wipe()


async def test_env_beats_database_and_default(monkeypatch: pytest.MonkeyPatch) -> None:
    async with get_session_factory()() as session:
        await write(
            session,
            {"AGNES_BASE_URL": "https://db"},
            secret_keys=set(),
            actor="t",
        )
    resolver = get_resolver()
    await resolver.refresh(force=True)

    monkeypatch.setenv("AGNES_BASE_URL", "https://env")
    assert resolver.effective("AGNES_BASE_URL") == ("https://env", "environment")
    monkeypatch.delenv("AGNES_BASE_URL")
    assert resolver.effective("AGNES_BASE_URL") == ("https://db", "database")
    assert resolver.effective("MISSING_KEY", "x") == ("x", "default")


async def test_refresh_picks_up_new_revision() -> None:
    resolver = get_resolver()
    await resolver.refresh(force=True)
    assert resolver.effective("AGNES_BASE_URL", "")[0] == ""

    async with get_session_factory()() as session:
        await write(
            session, {"AGNES_BASE_URL": "https://new"}, secret_keys=set(), actor="t"
        )
    await resolver.refresh()
    assert resolver.values()["AGNES_BASE_URL"] == "https://new"


async def test_vendor_settings_takes_database_overrides(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """驱动 Settings 的构造参数来自数据库快照，环境变量仍然压过它。

    这是整条链路的落点：写进库里的值要真的进到 `GrsaiSettings(...)` 这类实例，
    而不只是躺在 resolver 里；反过来，容器注入的环境变量不能被库里的旧值盖住。
    """
    from pydantic_settings import BaseSettings, SettingsConfigDict

    from infra.env_settings import clear_cache, vendor_settings

    class DemoSettings(BaseSettings):
        model_config = SettingsConfigDict(env_prefix="AGNES_", extra="ignore")

        api_key: str = ""
        base_url: str = ""

    for key in ("AGNES_API_KEY", "AGNES_BASE_URL"):
        monkeypatch.delenv(key, raising=False)
    async with get_session_factory()() as session:
        await write(
            session,
            {"AGNES_BASE_URL": "https://db", "AGNES_API_KEY": "sk-db"},
            secret_keys={"AGNES_API_KEY"},
            actor="t",
        )
    resolver = get_resolver()
    await resolver.refresh(force=True)

    clear_cache()
    config = vendor_settings(DemoSettings, env_prefix="AGNES")()
    assert config.base_url == "https://db"
    assert config.api_key == "sk-db"  # 密钥解密后进实例

    monkeypatch.setenv("AGNES_BASE_URL", "https://env")
    clear_cache()
    assert vendor_settings(DemoSettings, env_prefix="AGNES")().base_url == "https://env"


async def test_vendor_settings_covers_aliased_fields(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """声明了 `validation_alias` 的字段同样吃数据库覆盖。

    `LibTvSettings.node` 是 `AliasChoices("NODE_BINARY", "LIBTV_NODE")`：pydantic
    默认**只认别名当构造参数**，`node=...` 会被 `extra="ignore"` 当未知参数丢掉
    （连报错都没有）。而 resolver 只能按字段名把覆盖值交出去，于是库里配的
    `LIBTV_NODE` 永远进不了实例 —— 运维页写着「已生效」，实际跑的还是默认值。
    修法是驱动配置打开 `validate_by_name`（见 `infra.driver_config`）。
    """
    from pydantic import AliasChoices, Field

    from infra import driver_config as driver_config_module
    from infra.driver_config import DriverSettings, driver_config
    from infra.env_settings import clear_cache, vendor_settings

    # 本地定义的子类会被 `__init_subclass__` 登记进巡检表。先换成副本再定义，
    # 用例结束后 monkeypatch 换回原列表：这个假类不在 `.env.example` 里，留着会让
    # `test_config_guard` 的「示例必须列全每个键」判失败。
    monkeypatch.setattr(
        driver_config_module, "_REGISTRY", list(driver_config_module._REGISTRY)
    )

    class AliasedSettings(DriverSettings):
        model_config = driver_config("ALIASED")

        node: str = Field(
            "node", validation_alias=AliasChoices("NODE_BINARY", "ALIASED_NODE")
        )

    for key in ("ALIASED_NODE", "NODE_BINARY"):
        monkeypatch.delenv(key, raising=False)
    async with get_session_factory()() as session:
        await write(
            session,
            {"ALIASED_NODE": "/opt/tools/node"},
            secret_keys=set(),
            actor="t",
        )
    resolver = get_resolver()
    await resolver.refresh(force=True)

    clear_cache()
    getter = vendor_settings(AliasedSettings, env_prefix="ALIASED")
    assert getter().node == "/opt/tools/node"


async def test_vendor_settings_env_alias_beats_database(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """环境变量用**别名**提供时，库里的同名配置不能再压过它。

    优先级是 env > DB，而 resolver 按「前缀 + 字段名」收覆盖值：库里的
    `ALIASED_ENV_NODE` 会被交给 `AliasedSettings(node=...)`，而环境里配的是
    旧别名 `LEGACY_NODE_BINARY`。pydantic 的 **init 参数优先于环境变量**，
    于是环境变量静默失效 —— 而页面读 `effective(key)` 看的是别名，显示
    「环境变量生效」。丢掉「环境里已有候选名」的字段即可让 env 真正赢。
    """
    from pydantic import AliasChoices, Field

    from infra import driver_config as driver_config_module
    from infra.driver_config import DriverSettings, driver_config
    from infra.env_settings import clear_cache, vendor_settings

    # 同 `test_vendor_settings_covers_aliased_fields`：假类不能留在巡检表里。
    monkeypatch.setattr(
        driver_config_module, "_REGISTRY", list(driver_config_module._REGISTRY)
    )

    class AliasedSettings(DriverSettings):
        model_config = driver_config("ALIASED_ENV")

        node: str = Field(
            "node", validation_alias=AliasChoices("LEGACY_NODE_BINARY", "ALIASED_ENV_NODE")
        )

    for key in ("LEGACY_NODE_BINARY", "ALIASED_ENV_NODE"):
        monkeypatch.delenv(key, raising=False)
    async with get_session_factory()() as session:
        await write(
            session,
            {"ALIASED_ENV_NODE": "/db/tools/node"},
            secret_keys=set(),
            actor="t",
        )
    resolver = get_resolver()
    await resolver.refresh(force=True)

    clear_cache()
    getter = vendor_settings(AliasedSettings, env_prefix="ALIASED_ENV")
    # 环境里没配：库里的值照样进实例
    assert getter().node == "/db/tools/node"

    monkeypatch.setenv("LEGACY_NODE_BINARY", "/env/tools/node")
    clear_cache()
    assert getter().node == "/env/tools/node"


async def test_refresh_failure_keeps_last_good_snapshot(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """库连不上时沿用最后一次成功的快照，且不抛。

    读配置是同步热路径（每个请求、每次提交都走）：一次数据库抖动不能变成一串
    500，也不能把已有快照清空（清空 = 所有「库里配了的值」看起来都像没配，
    症状要到第一个任务才出现）。
    """

    async def unavailable(*_args: object, **_kwargs: object) -> object:
        raise RuntimeError("database is gone")

    async with get_session_factory()() as session:
        await write(
            session, {"AGNES_BASE_URL": "https://db"}, secret_keys=set(), actor="t"
        )
    resolver = get_resolver()
    await resolver.refresh(force=True)
    revision = resolver.revision()

    monkeypatch.setattr(store, "read_revision", unavailable)
    monkeypatch.setattr(store, "load_snapshot", unavailable)

    await resolver.refresh()  # 不抛
    await resolver.refresh(force=True)  # 强制重读也走同一条降级路径
    assert resolver.effective("AGNES_BASE_URL") == ("https://db", "database")
    assert dict(resolver.values())["AGNES_BASE_URL"] == "https://db"
    assert resolver.revision() == revision


async def test_refresh_failure_without_snapshot_raises(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """从未成功加载过时的失败必须显式抛 `ConfigUnavailable`。

    悄悄返回空快照是最坏的形态：启动看起来正常，之后所有密钥配置都像没配，
    报错要到第一个任务才出现，而且看起来像「配置丢了」。
    """

    async def unavailable(*_args: object, **_kwargs: object) -> object:
        raise RuntimeError("database is gone")

    monkeypatch.setattr(store, "read_revision", unavailable)
    resolver = get_resolver()  # fixture 已 reset：没有任何快照
    with pytest.raises(ConfigUnavailable):
        await resolver.refresh()
    assert resolver.values() == {}

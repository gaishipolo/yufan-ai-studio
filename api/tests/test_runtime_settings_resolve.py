"""resolver：优先级、revision 刷新、驱动 Settings 覆盖、库不可用时的降级。"""

from __future__ import annotations

from pathlib import Path
from typing import ClassVar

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


async def test_prod_guard_accepts_database_only_required_field(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """生产守卫的判据是**生效值**（env > DB > 默认），不是一份只看 .env 的 `cls()`。

    发布清单第 5 步会清掉 `.env` 里已迁移的键。只按 env/.env 判的话，清理之后
    每个「库里配好了」的必填项都会被判成缺失 —— 生产直接起不来，而后台页面
    明明显示得清清楚楚。
    """
    from infra import driver_config as dc
    from infra.driver_config import DriverSettings, driver_config

    # 本地子类会被 `__init_subclass__` 登记进巡检表。先换成副本再定义，
    # 用例结束后 monkeypatch 换回原列表：这个假类不在 `.env.example` 里，
    # 留着会让 test_config_guard 的「示例必须列全每个键」判失败。
    monkeypatch.setattr(dc, "_REGISTRY", list(dc._REGISTRY))

    class GuardSettings(DriverSettings):
        model_config = driver_config("GUARD")
        prod_required_fields: ClassVar[tuple[str, ...]] = ("allowed_hosts",)

        allowed_hosts: str = ""

    # 只查这一个假类：真驱动（成图 / 入库白名单）各有自己的必填项，
    # 混在一起既测不准也测不稳。
    monkeypatch.setattr(dc, "registered_driver_settings", lambda: (GuardSettings,))
    monkeypatch.delenv("GUARD_ALLOWED_HOSTS", raising=False)

    # 环境里没有、库里也没有 → 依旧必须炸（不许退回代码兜底）
    with pytest.raises(RuntimeError, match="GuardSettings.allowed_hosts"):
        dc.ensure_prod_driver_settings("prod")

    async with get_session_factory()() as session:
        await write(
            session,
            {"GUARD_ALLOWED_HOSTS": "cos.example.com"},
            secret_keys=set(),
            actor="t",
        )
    await get_resolver().refresh(force=True)

    # 库里配好了 → 放过。这就是「清了 .env 之后生产还能起来」的那条路径。
    assert dc.ensure_prod_driver_settings("prod") is None


async def test_fingerprint_reflects_database_values(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """指纹必须算**生效值**（env > DB）：`.env` 清理后它仍要跟着库里的改变。

    只按 `cls()` 算时，库里改了值指纹纹丝不动 —— 而「掩码/指纹与导入前一致」
    正是发布验收里用来对账的一项，指错了等于验收本身失效。
    """
    from infra import driver_config as dc
    from infra.driver_config import DriverSettings, driver_config
    from infra.env_settings import config_fingerprint, driver_overrides

    monkeypatch.setattr(dc, "_REGISTRY", list(dc._REGISTRY))

    class FingerprintSettings(DriverSettings):
        model_config = driver_config("FP")

        allowed_hosts: str = ""
        node: str = "default-node"

    monkeypatch.delenv("FP_ALLOWED_HOSTS", raising=False)
    before = config_fingerprint(FingerprintSettings)

    async with get_session_factory()() as session:
        await write(
            session, {"FP_ALLOWED_HOSTS": "cos.example.com"}, secret_keys=set(), actor="t"
        )
    await get_resolver().refresh(force=True)

    after = config_fingerprint(FingerprintSettings)
    assert driver_overrides(FingerprintSettings) == {"allowed_hosts": "cos.example.com"}
    assert after != before, "库里的值变了，指纹却不动 —— 运维看不出生效配置换了一版"

    # 环境变量仍然压过库值：两边的指纹不该重合（env > DB）
    monkeypatch.setenv("FP_ALLOWED_HOSTS", "env.example.com")
    assert config_fingerprint(FingerprintSettings) != after


async def test_second_resolver_sees_a_write_from_another_instance() -> None:
    """多副本收敛：A 写库 + 刷新后，B 的 `refresh()` 靠 revision 看到新值。

    这是「页面保存后所有副本约 1–2 秒内生效」的最小验证点：两个 resolver 各自
    持有快照（= 两个副本），中间只有数据库这一条通道。轮询周期由 lifespan 起，
    这里直接调 `refresh()` 验的是「下一次轮询会拿到什么」。
    """
    from infra.runtime_settings.resolve import RuntimeSettingsResolver

    instance_a = RuntimeSettingsResolver()
    instance_b = RuntimeSettingsResolver()
    await instance_a.refresh(force=True)
    await instance_b.refresh(force=True)

    async with get_session_factory()() as session:
        await write(
            session, {"AGNES_BASE_URL": "https://multi"}, secret_keys=set(), actor="t"
        )
    await instance_a.refresh(force=True)

    assert instance_a.effective("AGNES_BASE_URL") == ("https://multi", "database")
    # 非 force 的 `refresh()` 就是轮询走的那条：revision 变了才整表重载
    await instance_b.refresh()
    assert instance_b.values()["AGNES_BASE_URL"] == "https://multi"
    assert instance_b.revision() == instance_a.revision()


async def test_database_row_beats_dotenv_for_a_migrated_driver_key(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """迁移后的驱动键：库里有一行就压过 `.env`，删掉行又回落到 `.env`。

    这不是「还能从 `.env` 读」的承诺，而是**过渡期**的准确描述：`env_file` 还在
    （bootstrap 键与驱动调优参数仍从那里来），于是库里没有行的已迁移键会被
    pydantic-settings 从 `.env` 拾起。两个后果都要写进发布清单：

    - 库里的行优先（构造参数 > dotenv），所以页面保存的值是真的生效；
    - `.env` 是**最低优先级的兜底**，只对「还没清理的键」存在 —— 留着它既是误导
      （改它「看起来」有效），也是「库里删了行、旧值悄悄回来」的来源。
    """
    from pydantic_settings import BaseSettings, SettingsConfigDict

    from infra.env_settings import clear_cache, vendor_settings

    env_file = tmp_path / "prod.env"
    env_file.write_text(
        "AGNES_BASE_URL=https://dotenv.example.com\nAGNES_API_KEY=sk-dotenv\n",
        encoding="utf-8",
    )

    class DemoSettings(BaseSettings):
        model_config = SettingsConfigDict(
            env_prefix="AGNES_",
            env_file=(env_file,),
            env_file_encoding="utf-8",
            case_sensitive=False,
            extra="ignore",
            validate_by_name=True,
        )

        api_key: str = ""
        base_url: str = ""

    for key in ("AGNES_API_KEY", "AGNES_BASE_URL"):
        monkeypatch.delenv(key, raising=False)
    getter = vendor_settings(DemoSettings, env_prefix="AGNES")

    # 1) 库里没有行 → 回落到 `.env`（清理完成之前的行为）
    await get_resolver().refresh(force=True)
    clear_cache()
    assert getter().base_url == "https://dotenv.example.com"

    # 2) 库里有一行 → 压过 `.env`
    async with get_session_factory()() as session:
        await write(
            session,
            {"AGNES_BASE_URL": "https://db.example.com", "AGNES_API_KEY": "sk-db"},
            secret_keys={"AGNES_API_KEY"},
            actor="t",
        )
    await get_resolver().refresh(force=True)
    clear_cache()
    config = getter()
    assert config.base_url == "https://db.example.com"
    assert config.api_key == "sk-db"

    # 3) 删掉行 → 又回落到 `.env`。清理之后就什么都没有 = 驱动默认值，
    #    这正是「清理是发布必做步骤」的原因：兜底只能兜到清理为止。
    async with get_session_factory()() as session:
        await write(
            session,
            {},
            secret_keys=set(),
            actor="t",
            removals=("AGNES_BASE_URL", "AGNES_API_KEY"),
        )
    await get_resolver().refresh(force=True)
    clear_cache()
    assert getter().base_url == "https://dotenv.example.com"
    assert getter().api_key == "sk-dotenv"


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

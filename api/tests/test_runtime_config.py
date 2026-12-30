"""运维页运行时配置：脱敏、密钥落库、环境变量只读、必填拒空。

守卫的是这次事故的根源（白名单漏配后任务成功却进不了草稿箱），以及这轮迁移
本身的风险：页面写入必须落到 `runtime_settings`（加密行 + revision），而不是
继续写某个副本工作目录下的 `.env`。
"""

from __future__ import annotations

import asyncio
from decimal import Decimal
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete

from core.config import ENV_FILE, get_settings
from db.runtime_settings import RuntimeSetting
from db.session import get_session_factory
from infra.runtime_settings import store
from infra.runtime_settings.crypto import SecretKeyMissing
from infra.runtime_settings.resolve import ConfigUnavailable, get_resolver, reset_resolver
from infra.runtime_settings.store import RuntimeConflict, read_revision
from modules.model_driver import runtime_config as rc


async def _wipe() -> None:
    async with get_session_factory()() as session:
        await session.execute(delete(RuntimeSetting))
        await session.commit()


@pytest.fixture(autouse=True)
async def clean(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "config_secret_key", "test-master-key")
    await _wipe()
    reset_resolver()
    yield
    reset_resolver()
    # 收尾也要清：留下按「测试主密钥」加密的行，后面用真实（空的）主密钥启动的
    # 应用会在启动加载时炸掉，而现场看不出是这个用例留下的。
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


async def _revision() -> int:
    async with get_session_factory()() as session:
        return await read_revision(session)


async def test_libtv_queue_pool_labels_are_distinguished() -> None:
    """运维页两个「队列账号池」展示名必须不同：用「免费 / 积分」前缀区分。

    `credits_browser_urls` 也包含 `browser_urls`；按元组顺序取第一个命中会把
    积分池错标成同名的「队列账号池」，用户分不清哪个是哪个。
    """
    items = await _items()
    assert items["LIBTV_BROWSER_URLS"].label == "LIBTV 免费队列账号池"
    assert items["LIBTV_CREDITS_BROWSER_URLS"].label == "LIBTV 积分队列账号池"
    assert items["LIBTV_CREDITS_BROWSER_URL"].label == "LIBTV 积分队列账号"
    assert items["LIBTV_BROWSER_URL"].label == "LIBTV 兜底队列账号"


# --------------------------------------------------------------------------- #
# 密钥：落库加密、出参只有掩码与指纹
# --------------------------------------------------------------------------- #
async def test_llm_keys_belong_to_the_llm_page() -> None:
    """运维页不再自动收 LLM 的旧默认供应商键（LLM 页管具名供应商）。"""
    keys = {field.key for field in rc.FIELDS}
    assert not {key for key in keys if key.startswith("LLM_")}


async def test_secret_is_masked_and_encrypted() -> None:
    async with get_session_factory()() as session:
        await rc.apply_updates(session, {"GRSAI_API_KEY": "super-secret-value"}, actor="t")
    await get_resolver().refresh(force=True)

    items = {item.key: item for item in rc.list_items()}
    key = items["GRSAI_API_KEY"]
    assert key.secret is True
    assert key.value == ""
    assert key.masked == "su***ue"
    assert "super-secret-value" not in str(items)

    async with get_session_factory()() as session:
        raw = await session.get(RuntimeSetting, "GRSAI_API_KEY")
        assert raw is not None and raw.value.startswith("v1:")


async def test_short_secret_is_fully_masked() -> None:
    """短到不足以遮住中间时全遮，否则掩码等于明文。"""
    from modules.model_driver.runtime_config import _mask

    assert _mask("short") == "*****"
    assert _mask("") == ""
    assert _mask("123456789") == "12***89"


async def test_secret_empty_value_means_no_change() -> None:
    """页面上的密码框留空提交不能把现有密钥清掉（也不该删行）。"""
    await _apply({"GRSAI_API_KEY": "sk-keep-me"})
    before = (await _stored("GRSAI_API_KEY")).value

    result = await _apply({"GRSAI_API_KEY": ""})

    assert result.updated == (), "留空不是修改"
    assert result.skipped == (), "留空是「不改」，不是「被环境变量挡住」"
    assert (await _stored("GRSAI_API_KEY")).value == before


# --------------------------------------------------------------------------- #
# 来源：环境变量优先且只读
# --------------------------------------------------------------------------- #
async def test_env_provided_key_is_skipped(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GRSAI_API_KEY", "from-env")
    async with get_session_factory()() as session:
        result = await rc.apply_updates(session, {"GRSAI_API_KEY": "page"}, actor="t")
    assert result.skipped == ("GRSAI_API_KEY",)
    assert result.updated == ()
    assert await _stored("GRSAI_API_KEY") is None, "环境变量提供时不能落库"


async def test_environment_variable_source_is_readonly(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("IMAGE_ASSET_ALLOWED_HOSTS", "from-process.example.com")
    item = (await _items())["IMAGE_ASSET_ALLOWED_HOSTS"]

    assert item.source == "environment"
    assert item.editable is False
    assert item.value == "from-process.example.com"

    result = await _apply({"IMAGE_ASSET_ALLOWED_HOSTS": "ignored.example.com"})
    assert result.skipped == ("IMAGE_ASSET_ALLOWED_HOSTS",)
    assert await _stored("IMAGE_ASSET_ALLOWED_HOSTS") is None


async def test_database_value_wins_over_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("LIBRARY_INGEST_ALLOWED_HOSTS", raising=False)
    assert (await _items())["LIBRARY_INGEST_ALLOWED_HOSTS"].source == "default"

    await _apply({"LIBRARY_INGEST_ALLOWED_HOSTS": "ingest.example.com"})

    item = (await _items())["LIBRARY_INGEST_ALLOWED_HOSTS"]
    assert item.source == "database"
    assert item.editable is True
    assert item.value == "ingest.example.com"


# --------------------------------------------------------------------------- #
# 必填拒空 / 空值语义
# --------------------------------------------------------------------------- #
async def test_required_allowlist_rejects_empty() -> None:
    async with get_session_factory()() as session:
        with pytest.raises(ValueError, match="必填"):
            await rc.apply_updates(session, {"IMAGE_ASSET_ALLOWED_HOSTS": ""}, actor="t")

    assert await _stored("IMAGE_ASSET_ALLOWED_HOSTS") is None, "校验失败不能落库"


async def test_required_allowlist_rejects_separator_only() -> None:
    """只有分隔符、没有域名：host 校验归一成空串，同样等于清空白名单。"""
    with pytest.raises(ValueError, match="必填"):
        await _apply({"LIBRARY_INGEST_ALLOWED_HOSTS": " , "})

    assert await _stored("LIBRARY_INGEST_ALLOWED_HOSTS") is None


async def test_non_required_field_is_cleared_by_removing_the_row() -> None:
    """可选非密钥置空 = 删除行，回落默认值（而不是在库里留一个空串）。"""
    await _apply({"GRSAI_BASE_URL": "https://grsaiapi.com"})
    assert await _stored("GRSAI_BASE_URL") is not None

    result = await _apply({"GRSAI_BASE_URL": ""})

    assert result.updated == ("GRSAI_BASE_URL",)
    assert await _stored("GRSAI_BASE_URL") is None
    item = (await _items())["GRSAI_BASE_URL"]
    assert item.value == ""
    assert item.source == "default"


async def test_optional_boolean_is_cleared_back_to_default(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """开关清空同样走删除行：回落默认值，而不是把 `true/false` 校验砸在页面上。"""
    monkeypatch.delenv("LIBTV_FREE_QUEUE_ENABLED", raising=False)
    await _apply({"LIBTV_FREE_QUEUE_ENABLED": "true"})

    result = await _apply({"LIBTV_FREE_QUEUE_ENABLED": ""})

    assert result.updated == ("LIBTV_FREE_QUEUE_ENABLED",)
    assert await _stored("LIBTV_FREE_QUEUE_ENABLED") is None
    assert (await _items())["LIBTV_FREE_QUEUE_ENABLED"].value == "false"


# --------------------------------------------------------------------------- #
# 计费：运维页写的比例 → `infra.billing.rates` 读到同一个键
# --------------------------------------------------------------------------- #
def _a_rate_field() -> rc.ConfigField:
    """从清单里取一个计费比例项，不写死供应商名。"""
    from infra.billing.rates import RATE_KEY_PREFIX

    fields = [field for field in rc.FIELDS if field.key.startswith(RATE_KEY_PREFIX)]
    assert fields, "至少一个已加载驱动应有比例项"
    return fields[0]


async def test_rate_written_from_ops_page_is_read_by_billing() -> None:
    """端到端钉住键形状：页面写 `BILLING_CREDIT_CNY_RATE_<NAME>`，计费读得到。"""
    from infra.billing.rates import RATE_KEY_PREFIX, credit_rate

    field = _a_rate_field()
    provider = field.key.removeprefix(RATE_KEY_PREFIX).lower()

    result = await _apply({field.key: "0.05"})

    assert result.updated == (field.key,)
    assert await _stored(field.key) is not None
    assert credit_rate(provider) == Decimal("0.05")


async def test_cleared_rate_removes_row_and_reads_as_unset() -> None:
    """留空 = 删除该行 = 未配置：不能留空串，也不能被当成 0（「免费」）。"""
    from infra.billing.rates import RATE_KEY_PREFIX, credit_rate

    field = _a_rate_field()
    provider = field.key.removeprefix(RATE_KEY_PREFIX).lower()
    await _apply({field.key: "0.05"})

    result = await _apply({field.key: ""})

    assert result.updated == (field.key,)
    assert await _stored(field.key) is None
    assert credit_rate(provider) is None


# --------------------------------------------------------------------------- #
# 校验：键白名单与值格式
# --------------------------------------------------------------------------- #
async def test_unknown_key_is_rejected() -> None:
    with pytest.raises(ValueError, match="不支持编辑"):
        await _apply({"STORAGE_DRIVER": "s3"})


async def test_host_whitelist_rejects_urls_and_paths() -> None:
    with pytest.raises(ValueError, match="不能带 http"):
        await _apply({"IMAGE_ASSET_ALLOWED_HOSTS": "https://evil.example.com/path"})

    assert await _stored("IMAGE_ASSET_ALLOWED_HOSTS") is None


async def test_host_whitelist_accepts_suffix_wildcard() -> None:
    result = await _apply(
        {"IMAGE_ASSET_ALLOWED_HOSTS": "*.aitohumanize.com,cos-platform-outputs.agnes-ai.cn"}
    )
    assert "IMAGE_ASSET_ALLOWED_HOSTS" in result.updated
    assert (await _stored("IMAGE_ASSET_ALLOWED_HOSTS")) is not None
    with pytest.raises(ValueError, match="白名单"):
        await _apply({"IMAGE_ASSET_ALLOWED_HOSTS": "*"})

async def test_base_url_cannot_point_to_internal_address() -> None:
    """网关地址是**带着 API Key 出网**的地址：指向内网 = 把密钥发过去。"""
    for url in (
        "http://169.254.169.254/latest/meta-data/",
        "http://127.0.0.1:8080",
        "http://10.1.2.3",
        "http://192.168.0.10",
        "http://localhost:8000",
        "http://metadata.google.internal/",
    ):
        with pytest.raises(ValueError, match="不能指向内网"):
            await _apply({"GRSAI_BASE_URL": url})

    assert await _stored("GRSAI_BASE_URL") is None


async def test_public_base_url_is_accepted() -> None:
    result = await _apply({"GRSAI_BASE_URL": "https://grsai.dakka.com.cn"})

    assert result.updated == ("GRSAI_BASE_URL",)
    assert (await _stored("GRSAI_BASE_URL")).value == "https://grsai.dakka.com.cn"


async def test_browser_url_may_stay_on_loopback() -> None:
    """浏览器调试地址默认就是本机端口（127.0.0.1:9226），不能被网关那条规则误伤。"""
    await _apply({"LIBTV_BROWSER_URL": "http://127.0.0.1:9226"})

    assert (await _stored("LIBTV_BROWSER_URL")).value == "http://127.0.0.1:9226"


async def test_whitelist_change_takes_effect_without_restart() -> None:
    """getter 走 revision 缓存：落库后 resolver 前进一格，下一次读就是新值。"""
    from modules.library.ingest import get_ingest_download_settings

    before = get_ingest_download_settings().allowed_hosts
    await _apply({"LIBRARY_INGEST_ALLOWED_HOSTS": "file2.example.com"})
    after = get_ingest_download_settings().allowed_hosts

    assert before != after
    assert after == "file2.example.com"


async def test_unchanged_value_does_not_bump_revision() -> None:
    """值没变就不该写库：revision 一涨，所有副本都要重读解密一遍。"""
    await _apply({"GRSAI_BASE_URL": "https://grsaiapi.com"})
    revision = await _revision()

    result = await _apply({"GRSAI_BASE_URL": "https://grsaiapi.com"})

    assert result.updated == ()
    assert result.unchanged == ("GRSAI_BASE_URL",)
    assert await _revision() == revision


async def test_discovered_fields_cover_vendor_connections() -> None:
    """新增供应商只要声明 api_key / base_url，就自动进运维页。"""
    keys = {field.key for field in rc.FIELDS}
    assert "IMAGE_ASSET_ALLOWED_HOSTS" in keys
    assert "LIBRARY_INGEST_ALLOWED_HOSTS" in keys
    assert any(key.endswith("_API_KEY") for key in keys)
    assert any(key.endswith("_BASE_URL") for key in keys)


async def test_libtv_free_queue_switch_is_editable(monkeypatch: pytest.MonkeyPatch) -> None:
    """运维页能关/开免费队列；值统一归一成 true/false。"""
    # 测试环境由 conftest 用进程环境变量打开；页面编辑验证的是数据库路径。
    monkeypatch.delenv("LIBTV_FREE_QUEUE_ENABLED", raising=False)
    field = (await _items())["LIBTV_FREE_QUEUE_ENABLED"]
    assert field.group == "功能开关"
    assert field.secret is False

    result = await _apply({"LIBTV_FREE_QUEUE_ENABLED": "yes"})
    assert "LIBTV_FREE_QUEUE_ENABLED" in result.updated
    item = (await _items())["LIBTV_FREE_QUEUE_ENABLED"]
    assert item.value == "true"
    assert item.source == "database"

    with pytest.raises(ValueError, match="true / false"):
        await _apply({"LIBTV_FREE_QUEUE_ENABLED": "sometimes"})


# --------------------------------------------------------------------------- #
# 供导入命令复用的校验入口
# --------------------------------------------------------------------------- #
async def test_validate_value_rejects_unknown_key() -> None:
    with pytest.raises(ValueError, match="不支持编辑"):
        rc.validate_value("STORAGE_DRIVER", "s3")


async def test_validate_value_matches_page_rules() -> None:
    assert rc.validate_value("IMAGE_ASSET_ALLOWED_HOSTS", " A.example.com , b.example.com ") == (
        "a.example.com,b.example.com"
    )
    assert rc.validate_value("LIBTV_FREE_QUEUE_ENABLED", "yes") == "true"
    with pytest.raises(ValueError, match="必填"):
        rc.validate_value("IMAGE_ASSET_ALLOWED_HOSTS", "")


# --------------------------------------------------------------------------- #
# 路由：读写数据库 + 错误映射
# --------------------------------------------------------------------------- #
def test_put_then_get_reads_database(client: TestClient, api: str) -> None:
    response = client.put(
        f"{api}/model-driver/config",
        json={"values": {"LIBRARY_INGEST_ALLOWED_HOSTS": "db.example.com"}},
    )
    assert response.status_code == 200, response.text
    assert response.json()["data"]["updated"] == ["LIBRARY_INGEST_ALLOWED_HOSTS"]

    response = client.get(f"{api}/model-driver/config")
    assert response.status_code == 200, response.text
    body = response.json()["data"]
    assert body["envFile"] == ENV_FILE, "envFile 暂时保留给旧前端"
    item = next(
        i for i in body["items"] if i["key"] == "LIBRARY_INGEST_ALLOWED_HOSTS"
    )
    assert item["source"] == "database"
    assert item["value"] == "db.example.com"


def test_get_maps_unavailable_config_to_503(
    client: TestClient, api: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def unavailable(_self: object, *, force: bool = False) -> None:
        raise ConfigUnavailable("运行时配置暂不可用")

    monkeypatch.setattr(type(get_resolver()), "refresh", unavailable)

    response = client.get(f"{api}/model-driver/config")

    assert response.status_code == 503, response.text
    assert response.json()["code"] // 100 == 503


def test_put_still_succeeds_when_post_write_refresh_is_unavailable(
    client: TestClient, api: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """写入已经落库，本地快照刷新失败不该变成 500。

    快照从未加载成功（启动时库还不可用）而写完这次读又失败时，`refresh` 抛
    `ConfigUnavailable` —— 那是「本地还没跟上」，不是「没保存」。把它映射成 500
    会诱导用户再点一次「保存」，而第二次因为值没变会被当成 unchanged。
    """

    async def unavailable(_self: object, *, force: bool = False) -> None:
        raise ConfigUnavailable("运行时配置暂不可用")

    monkeypatch.setattr(type(get_resolver()), "refresh", unavailable)

    response = client.put(
        f"{api}/model-driver/config",
        json={"values": {"LIBRARY_INGEST_ALLOWED_HOSTS": "db.example.com"}},
    )

    assert response.status_code == 200, response.text
    assert response.json()["data"]["updated"] == ["LIBRARY_INGEST_ALLOWED_HOSTS"]


def test_put_maps_cas_conflict_to_409(
    client: TestClient, api: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def conflict(*_args: object, **_kwargs: object) -> None:
        raise RuntimeConflict("配置写入冲突，请稍后重试")

    monkeypatch.setattr(store, "write", conflict)

    response = client.put(
        f"{api}/model-driver/config",
        json={"values": {"GRSAI_BASE_URL": "https://grsai.dakka.com.cn"}},
    )

    assert response.status_code == 409, response.text
    assert response.json()["code"] // 100 == 409


def test_put_maps_missing_master_key_to_400(
    client: TestClient, api: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def missing_key(*_args: object, **_kwargs: object) -> None:
        raise SecretKeyMissing("未配置 CONFIG_SECRET_KEY，无法加解密密钥类配置")

    monkeypatch.setattr(store, "write", missing_key)

    response = client.put(
        f"{api}/model-driver/config",
        json={"values": {"GRSAI_API_KEY": "sk-1"}},
    )

    assert response.status_code == 400, response.text
    assert "CONFIG_SECRET_KEY" in response.json()["message"]


def test_put_maps_invalid_value_to_400(client: TestClient, api: str) -> None:
    response = client.put(
        f"{api}/model-driver/config",
        json={"values": {"IMAGE_ASSET_ALLOWED_HOSTS": "https://evil.example.com/path"}},
    )

    assert response.status_code == 400, response.text
    assert "不能带 http" in response.json()["message"]


# --------------------------------------------------------------------------- #
# 自检：配置库能不能读、.env 里是否还留着已迁移的键
# --------------------------------------------------------------------------- #
async def test_doctor_reports_runtime_settings_revision() -> None:
    """自检要能回答「库里的配置读出来了吗、是第几版」。

    这条是迁移后的第一条排查线索：配置「看起来没配」时，先看能不能解密整表。
    """
    from api.diagnostics import DoctorReport, _check_runtime_settings

    await _apply({"IMAGE_ASSET_ALLOWED_HOSTS": "cos.example.com"})
    report = DoctorReport()
    await _check_runtime_settings(report)

    check = report.checks[-1]
    assert (check.name, check.level) == ("runtime.config", "PASS")
    assert str(await _revision()) in check.message
    assert "1 项" in check.message


async def test_doctor_fails_when_master_key_missing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """缺主密钥必须 FAIL：密钥行解不开，运行时会像「整份配置都没了」。"""
    from api.diagnostics import DoctorReport, _check_runtime_settings

    async with get_session_factory()() as session:
        await store.write(
            session, {"AGNES_API_KEY": "sk-x"}, secret_keys={"AGNES_API_KEY"}, actor="t"
        )
    monkeypatch.setattr(get_settings(), "config_secret_key", "")

    report = DoctorReport()
    await _check_runtime_settings(report)

    check = report.checks[-1]
    assert (check.name, check.level) == ("runtime.config", "FAIL")
    assert "密钥" in check.message


async def test_doctor_warns_when_master_key_missing_and_table_empty(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """空表 + 缺主密钥 → WARN（不是 PASS）：这台机器现在**写不了**任何密钥。

    「表里没有密钥行」不等于没问题：`store.write` 会因为缺主密钥直接拒绝，
    用户是在点保存时才吃到 400。自检必须提前把「要配 CONFIG_SECRET_KEY」
    说出来，而不是给一条绿色的「0 项」让人以为配置库万事俱备。
    """
    from api.diagnostics import DoctorReport, _check_runtime_settings

    monkeypatch.setattr(get_settings(), "config_secret_key", "")

    report = DoctorReport()
    await _check_runtime_settings(report)

    check = report.checks[-1]
    assert (check.name, check.level) == ("runtime.config", "WARN")
    assert "CONFIG_SECRET_KEY" in check.message
    assert "拒绝" in check.message


def _env_with_migrated_keys(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """一份含「已迁移键 + bootstrap 键」的 `.env`，两个模块自检共用。"""
    env_file = tmp_path / "prod.env"
    env_file.write_text(
        "IMAGE_ASSET_ALLOWED_HOSTS=cos.example.com\n"
        "LLM_PRIMARY_API_KEY=sk-x\n"
        "LLM_ALLOWED_HOSTS=localhost\n"
        "DB_URL=sqlite+aiosqlite:///x.db\n",
        encoding="utf-8",
    )
    monkeypatch.setattr("core.config.ENV_FILE", env_file)
    monkeypatch.setattr("modules.llm_config.health.ENV_FILE", env_file)
    return env_file


def test_module_health_warns_about_leftover_keys_already_imported(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """库里已有行 + `.env` 还留着 → 「可清理」；bootstrap 键不能出现在这条里。

    `LLM_ALLOWED_HOSTS` 是 bootstrap 级（不能搬进库），提示「可清理」等于教人
    把私网网关白名单删掉。
    """
    from api.diagnostics import DoctorReport
    from modules.llm_config import health as llm_health
    from modules.model_driver import health as driver_health

    _env_with_migrated_keys(tmp_path, monkeypatch)
    asyncio.run(
        _seed_rows(
            {
                "IMAGE_ASSET_ALLOWED_HOSTS": "cos.example.com",
                "LLM_PRIMARY_API_KEY": "sk-x",
            }
        )
    )

    report = DoctorReport()
    asyncio.run(driver_health.check(report))
    asyncio.run(llm_health.check(report))

    checks = {item.name: item for item in report.checks}
    driver_check = checks["model_driver.env_leftover"]
    assert driver_check.level == "WARN"
    assert "IMAGE_ASSET_ALLOWED_HOSTS" in driver_check.message
    assert "DB_URL" not in driver_check.message

    llm_check = checks["llm_config.env_leftover"]
    assert llm_check.level == "WARN"
    assert "LLM_PRIMARY_API_KEY" in llm_check.message
    assert "LLM_ALLOWED_HOSTS" not in llm_check.message

    # 已经导过的不该再说「尚未导入」：那句话的下一步动作是「先导入」，方向相反
    assert "model_driver.env_pending_import" not in checks
    assert "llm_config.env_pending_import" not in checks


def test_module_health_warns_about_keys_never_imported(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """`.env` 有、库里没有 → 「尚未导入」，**不能**说成「可清理」。

    反过来的误报更贵：运行时已经只读数据库，照着「可清理」删掉 `.env` 等于把
    白名单和供应商配置一起删了（白名单退回黑名单兜底、LLM 页零供应商）。
    """
    from api.diagnostics import DoctorReport
    from modules.llm_config import health as llm_health
    from modules.model_driver import health as driver_health

    _env_with_migrated_keys(tmp_path, monkeypatch)

    report = DoctorReport()
    asyncio.run(driver_health.check(report))
    asyncio.run(llm_health.check(report))

    checks = {item.name: item for item in report.checks}
    driver_check = checks["model_driver.env_pending_import"]
    assert driver_check.level == "WARN"
    assert "IMAGE_ASSET_ALLOWED_HOSTS" in driver_check.message
    assert "尚未导入" in driver_check.message
    assert "app config import-env" in driver_check.message
    assert "可清理" not in driver_check.message

    llm_check = checks["llm_config.env_pending_import"]
    assert llm_check.level == "WARN"
    assert "LLM_PRIMARY_API_KEY" in llm_check.message
    assert "尚未导入" in llm_check.message
    assert "LLM_ALLOWED_HOSTS" not in llm_check.message

    assert "model_driver.env_leftover" not in checks
    assert "llm_config.env_leftover" not in checks


def test_workbench_base_url_accepts_lan_http_url() -> None:
    """AI 工作台地址走普通 URL 校验：允许局域网地址，要求 http(s)。"""
    assert (
        rc.validate_value("WORKBENCH_BASE_URL", " http://192.168.77.47:8080 ")
        == "http://192.168.77.47:8080"
    )
    assert rc.validate_value("WORKBENCH_BASE_URL", "") == ""
    with pytest.raises(ValueError, match="http"):
        rc.validate_value("WORKBENCH_BASE_URL", "192.168.77.47:8080")


async def _seed_rows(values: dict[str, str]) -> None:
    async with get_session_factory()() as session:
        await store.write(
            session,
            values,
            secret_keys={"LLM_PRIMARY_API_KEY"},
            actor="tester",
        )


# --------------------------------------------------------------------------- #
# 生成编排（GENERATION_*）：运维页可改、保存即生效、跨字段预算校验
# --------------------------------------------------------------------------- #
async def test_generation_fields_are_listed_in_ops_panel() -> None:
    items = await _items()
    keys = {
        "GENERATION_TIMEOUT_SEC",
        "GENERATION_POLL_INTERVAL_SEC",
        "GENERATION_MAX_POLLS",
        "GENERATION_MAX_WALL_CLOCK_SEC",
        "GENERATION_PERSIST_TIMEOUT_SEC",
        "GENERATION_THROTTLE_DELAYS",
    }
    assert keys <= set(items)
    assert all(items[key].group == "生成编排" for key in keys)
    assert items["GENERATION_TIMEOUT_SEC"].default == "3600"
    assert items["GENERATION_TIMEOUT_SEC"].input_type == "integer"
    assert items["GENERATION_POLL_INTERVAL_SEC"].default == "10"


async def test_generation_timeout_saved_in_ops_applies_to_settings(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """保存即生效：写进 runtime_settings，resolver 刷新后 Settings 单例拿到新值；
    留空（删除覆盖行）则回落默认值 —— 生成 runner 读的就是这个单例。
    """
    monkeypatch.delenv("GENERATION_TIMEOUT_SEC", raising=False)
    settings = get_settings()
    monkeypatch.setattr(settings, "generation_timeout_sec", 3600)

    result = await _apply({"GENERATION_TIMEOUT_SEC": "4400"})
    assert result.updated == ("GENERATION_TIMEOUT_SEC",)
    assert settings.generation_timeout_sec == 4400

    cleaned = await _apply({"GENERATION_TIMEOUT_SEC": ""})
    assert "GENERATION_TIMEOUT_SEC" in cleaned.updated
    assert settings.generation_timeout_sec == 3600


async def test_generation_timeout_raise_requires_matching_poll_budget(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """超时改到 1.5 小时但次数/间隔没跟上：拒绝保存（与启动期守卫同口径）。"""
    monkeypatch.delenv("GENERATION_TIMEOUT_SEC", raising=False)
    with pytest.raises(ValueError, match="轮询预算不足"):
        await _apply({"GENERATION_TIMEOUT_SEC": "5400"})
    # 同步把次数上限提上去（540 × 10 = 5400 ≥ 5400 × 0.8）就能存
    result = await _apply(
        {"GENERATION_TIMEOUT_SEC": "5400", "GENERATION_MAX_POLLS": "540"}
    )
    assert set(result.updated) == {"GENERATION_TIMEOUT_SEC", "GENERATION_MAX_POLLS"}


async def test_generation_poll_interval_too_slow_is_rejected(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("GENERATION_POLL_INTERVAL_SEC", raising=False)
    with pytest.raises(ValueError, match="轮询间隔过慢"):
        await _apply({"GENERATION_POLL_INTERVAL_SEC": "1500"})


async def test_generation_field_validators_reject_bad_values() -> None:
    with pytest.raises(ValueError):
        await _apply({"GENERATION_MAX_POLLS": "0"})
    with pytest.raises(ValueError, match="轮询间隔"):
        await _apply({"GENERATION_POLL_INTERVAL_SEC": "abc"})
    with pytest.raises(ValueError, match="限流重投"):
        await _apply({"GENERATION_THROTTLE_DELAYS": "10,-5"})
    assert rc.validate_value("GENERATION_POLL_INTERVAL_SEC", " 2.5 ") == "2.5"
    assert rc.validate_value("GENERATION_THROTTLE_DELAYS", "10, 20, 30") == "10,20,30"


async def test_generation_throttle_delays_can_be_cleared_to_disable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """留空 = 不排队直接失败：空串要按合法值落库并热生效，而不是删行回落默认表。"""
    monkeypatch.delenv("GENERATION_THROTTLE_DELAYS", raising=False)
    settings = get_settings()
    monkeypatch.setattr(settings, "generation_throttle_delays", "10,20,30,60,90,120,180,240")

    result = await _apply({"GENERATION_THROTTLE_DELAYS": ""})
    assert "GENERATION_THROTTLE_DELAYS" in result.updated
    stored = await _stored("GENERATION_THROTTLE_DELAYS")
    assert stored is not None and stored.value == ""
    items = await _items()
    assert items["GENERATION_THROTTLE_DELAYS"].value == ""
    assert items["GENERATION_THROTTLE_DELAYS"].source == "database"
    assert settings.generation_throttle_delays == ""

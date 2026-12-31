"""导入命令：范围、跳过 env、dry-run、幂等、密钥加密；导出脱敏与主密钥生成。

这组用例守的是**发布闸门**：`.env` 里那些 `LLM_<NAME>_*` 与 `LLM_MODEL_CHAIN`
在运行时改读数据库之后，只有这条命令能把它们搬进库。导入范围漏一个键、
密钥按明文落库、或者由环境变量提供的键被写进库，都是「页面上看起来正常、
运行时读到的却是另一份配置」这一类事故。
"""

from __future__ import annotations

import base64
import os
import subprocess
import sys
from pathlib import Path

import pytest
from sqlalchemy import delete, select

from core.config import get_settings
from db.runtime_settings import RuntimeSetting
from db.session import get_session_factory
from infra.runtime_settings import store
from infra.runtime_settings.crypto import SecretKeyMissing
from infra.runtime_settings.resolve import reset_resolver
from runtime_config_cli import collect_import_keys, export_env, gen_key, import_env

API_ROOT = Path(__file__).resolve().parents[1]


async def _rows() -> dict[str, store.StoredSetting]:
    async with get_session_factory()() as session:
        return await store.read_rows(session)


async def _raw_keys() -> list[str]:
    """不经过解密直接看落库的键（缺主密钥时 `read_rows` 会抛）。"""
    async with get_session_factory()() as session:
        return sorted((await session.scalars(select(RuntimeSetting.key))).all())


async def _wipe() -> None:
    async with get_session_factory()() as session:
        await session.execute(delete(RuntimeSetting))
        await session.commit()


@pytest.fixture(autouse=True)
async def clean(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "config_secret_key", "test-master-key")
    reset_resolver()
    await _wipe()
    yield
    await _wipe()
    # 快照是进程单例：留着上一场的值，后面的用例会读到「库里没有、内存里有」。
    reset_resolver()


def _env_file(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, text: str) -> Path:
    path = tmp_path / "prod.env"
    path.write_text(text, encoding="utf-8")
    monkeypatch.setattr("runtime_config_cli.ENV_FILE", path)
    return path


def _run(*args: str, extra_env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    """起一个真 CLI 进程：退出码是发布脚本唯一看得懂的东西。"""
    env = {**os.environ, "PYTHONIOENCODING": "utf-8", **(extra_env or {})}
    return subprocess.run(
        [sys.executable, "-m", "cli", *args],
        cwd=API_ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
        timeout=180,
        check=False,
    )


async def test_dry_run_writes_nothing(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _env_file(
        monkeypatch,
        tmp_path,
        "IMAGE_ASSET_ALLOWED_HOSTS=cdn.example.com\nGRSAI_API_KEY=sk-old\n",
    )

    report = await import_env(dry_run=True, overwrite=False)
    assert "IMAGE_ASSET_ALLOWED_HOSTS" in report.keys
    assert await _rows() == {}


async def test_import_encrypts_and_is_idempotent(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _env_file(
        monkeypatch,
        tmp_path,
        "IMAGE_ASSET_ALLOWED_HOSTS=cdn.example.com\nGRSAI_API_KEY=sk-old\n",
    )
    monkeypatch.delenv("GRSAI_API_KEY", raising=False)

    await import_env(dry_run=False, overwrite=False)
    await import_env(dry_run=False, overwrite=False)

    rows = await _rows()
    async with get_session_factory()() as session:
        raw = await session.get(RuntimeSetting, "GRSAI_API_KEY")
    assert rows["GRSAI_API_KEY"].value == "sk-old"
    assert rows["GRSAI_API_KEY"].updated_by == "cli:config-import"
    assert raw is not None and raw.value.startswith("v1:")


async def test_env_provided_keys_are_skipped_even_with_overwrite(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """env > DB：这类键写进库也不生效，导入了只会让人以为「已经搬过来了」。"""
    _env_file(
        monkeypatch,
        tmp_path,
        "IMAGE_ASSET_ALLOWED_HOSTS=cdn.example.com\nGRSAI_API_KEY=sk-old\n",
    )
    monkeypatch.setenv("GRSAI_API_KEY", "sk-from-env")

    report = await import_env(dry_run=False, overwrite=True)

    assert "GRSAI_API_KEY" in report.skipped_env
    rows = await _rows()
    assert "GRSAI_API_KEY" not in rows
    assert rows["IMAGE_ASSET_ALLOWED_HOSTS"].value == "cdn.example.com"


async def test_bootstrap_keys_are_out_of_scope(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """主密钥、白名单、DSN 是「能不能连上库」的前提，进库等于自锁。"""
    _env_file(
        monkeypatch,
        tmp_path,
        "CONFIG_SECRET_KEY=zzz\n"
        "DB_URL=sqlite+aiosqlite:///./var/x.db\n"
        "LLM_ALLOWED_HOSTS=10.0.0.5\n"
        "LLM_PRIMARY_BASE_URL=https://api.example.com/v1\n"
        "LLM_PRIMARY_API_KEY=sk-primary\n"
        "LLM_PRIMARY_MODELS=[{\"id\":\"primary/fast\",\"upstream\":\"fast-1\"}]\n"
        "LLM_PRIMARY_TIMEOUT_SEC=60\n"
        "LLM_MODEL_CHAIN=[\"primary/fast\"]\n"
        "SOME_UNRELATED_KEY=nope\n",
    )

    report = await import_env(dry_run=True, overwrite=False)

    assert set(report.keys) == {
        "LLM_PRIMARY_BASE_URL",
        "LLM_PRIMARY_API_KEY",
        "LLM_PRIMARY_MODELS",
        "LLM_PRIMARY_TIMEOUT_SEC",
        "LLM_MODEL_CHAIN",
    }
    assert await _rows() == {}


async def test_stale_env_copy_cannot_block_the_import(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """`.env` 里那份是「等着清理的残留」：环境变量已提供时，它坏掉也不该挡住发布。"""
    _env_file(
        monkeypatch,
        tmp_path,
        "LLM_PRIMARY_BASE_URL=http://127.0.0.1:8000/v1\nGRSAI_API_KEY=sk-old\n",
    )
    monkeypatch.setenv("LLM_PRIMARY_BASE_URL", "https://api.example.com/v1")

    report = await import_env(dry_run=False, overwrite=False)

    assert "LLM_PRIMARY_BASE_URL" in report.skipped_env
    assert (await _rows())["GRSAI_API_KEY"].value == "sk-old"


def test_collect_import_keys_keeps_only_the_scope() -> None:
    values = {
        "IMAGE_ASSET_ALLOWED_HOSTS": "cdn.example.com",
        "GRSAI_API_KEY": "sk-old",
        "LLM_MODEL_CHAIN": '["primary/fast"]',
        "LLM_ALPHA_BASE_URL": "https://alpha.example.com/v1",
        "LLM_ALLOWED_HOSTS": "10.0.0.5",
        "CONFIG_SECRET_KEY": "zzz",
    }

    assert set(collect_import_keys(values)) == {
        "IMAGE_ASSET_ALLOWED_HOSTS",
        "GRSAI_API_KEY",
        "LLM_MODEL_CHAIN",
        "LLM_ALPHA_BASE_URL",
    }


async def test_blank_values_count_as_absent(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """`KEY=` / `KEY=   ` 等于「这次没配」，不能当成一个空值去写库。

    `.env.example` 的样板就是「键在、值留空」。空值照原样走校验与写库会出三种事故：
    空的白名单按必填挡住整次导入、空密钥在 `--overwrite` 下把已有密文清成空串、
    空的可选项凭空造一行（页面从此显示已配置且默认值失效）。
    """
    _env_file(
        monkeypatch,
        tmp_path,
        "IMAGE_ASSET_ALLOWED_HOSTS=\n"
        "LIBRARY_INGEST_ALLOWED_HOSTS=   \n"
        "LIBTV_FREE_QUEUE_ENABLED=\n"
        "GRSAI_API_KEY=sk-old\n",
    )

    report = await import_env(dry_run=False, overwrite=False)

    # 空值不进范围，也不挡必填校验
    assert report.keys == ("GRSAI_API_KEY",)
    assert report.to_write == ("GRSAI_API_KEY",)
    rows = await _rows()
    assert set(rows) == {"GRSAI_API_KEY"}
    assert rows["GRSAI_API_KEY"].value == "sk-old"


async def test_blank_secret_does_not_clear_an_existing_key(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """空密钥 + `--overwrite` 必须保留原密文：清空 key 是页面上的动作，不是导入的副作用。"""
    async with get_session_factory()() as session:
        await store.write(
            session, {"GRSAI_API_KEY": "sk-keep"}, secret_keys={"GRSAI_API_KEY"}, actor="t"
        )
    async with get_session_factory()() as session:
        before = await session.get(RuntimeSetting, "GRSAI_API_KEY")
    assert before is not None
    ciphertext = before.value

    _env_file(monkeypatch, tmp_path, "GRSAI_API_KEY=\n")

    report = await import_env(dry_run=False, overwrite=True)

    assert report.keys == ()
    async with get_session_factory()() as session:
        after = await session.get(RuntimeSetting, "GRSAI_API_KEY")
    assert after is not None and after.value == ciphertext
    assert (await _rows())["GRSAI_API_KEY"].value == "sk-keep"


def test_all_blank_env_file_fails_the_release_gate(tmp_path: Path) -> None:
    """整份 `.env` 都是空值 → 与「文件不存在」同样处理：非 0 退出。"""
    env_file = tmp_path / "prod.env"
    env_file.write_text(
        "IMAGE_ASSET_ALLOWED_HOSTS=\nGRSAI_API_KEY=   \n", encoding="utf-8"
    )

    result = _run("config", "import-env", extra_env={"SETTINGS_ENV_FILE": str(env_file)})

    assert result.returncode == 1, result.stdout + result.stderr
    assert "没有可导入的键" in result.stderr


async def test_existing_keys_need_overwrite(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    async with get_session_factory()() as session:
        await store.write(
            session,
            {"IMAGE_ASSET_ALLOWED_HOSTS": "old.example.com"},
            secret_keys=set(),
            actor="tester",
        )
    _env_file(monkeypatch, tmp_path, "IMAGE_ASSET_ALLOWED_HOSTS=new.example.com\n")

    first = await import_env(dry_run=False, overwrite=False)
    assert first.skipped_existing == ("IMAGE_ASSET_ALLOWED_HOSTS",)
    assert (await _rows())["IMAGE_ASSET_ALLOWED_HOSTS"].value == "old.example.com"

    await import_env(dry_run=False, overwrite=True)
    assert (await _rows())["IMAGE_ASSET_ALLOWED_HOSTS"].value == "new.example.com"


async def test_import_does_not_overwrite_a_concurrent_page_write(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """导入期间页面改了同一个键 → 页面值不被 `.env` 静默覆盖。

    旧实现是「先读库里已有的键 → 剔掉 → 再写」：读与写之间的窗口里，页面
    把那个键改了，`.env` 的值就会把它盖回去 —— 用户刚在页面上改好的配置被
    一次发布悄悄改回去，而且没有任何报错。

    「不覆盖」的判定必须下推到 SQL（`ON CONFLICT DO NOTHING`），这条用例
    正是把那个窗口**确定性地**造出来：读完之后、写之前，页面改了同一个键。
    """
    import runtime_config_cli

    _env_file(monkeypatch, tmp_path, "IMAGE_ASSET_ALLOWED_HOSTS=cdn.example.com\n")
    original = runtime_config_cli._stored_keys

    async def stored_keys_then_page_write() -> set[str]:
        # 先读（此刻库里还没有这个键）
        keys = await original()
        # 再写：模拟「读完之后、写入之前」页面上改了同一个键
        async with get_session_factory()() as session:
            await store.write(
                session,
                {"IMAGE_ASSET_ALLOWED_HOSTS": "page.example.com"},
                secret_keys=set(),
                actor="page",
            )
        return keys

    monkeypatch.setattr(runtime_config_cli, "_stored_keys", stored_keys_then_page_write)

    report = await import_env(dry_run=False, overwrite=False)

    rows = await _rows()
    assert (
        rows["IMAGE_ASSET_ALLOWED_HOSTS"].value == "page.example.com"
    ), "页面上刚改的值被 .env 覆盖了"
    assert report.to_write == (), "没写进去的键不该报成写成功了"


async def test_import_report_does_not_claim_skipped_secret_was_written(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """并发窗口里密钥被页面抢先写入时，报告不能把「0 个写入」说成写了密钥（审查 P3-5）。"""
    import runtime_config_cli

    _env_file(monkeypatch, tmp_path, "GRSAI_API_KEY=sk-imported\n")
    original = runtime_config_cli._stored_keys

    async def stored_keys_then_page_write() -> set[str]:
        keys = await original()
        async with get_session_factory()() as session:
            await store.write(
                session,
                {"GRSAI_API_KEY": "sk-page"},
                secret_keys={"GRSAI_API_KEY"},
                actor="page",
            )
        return keys

    monkeypatch.setattr(runtime_config_cli, "_stored_keys", stored_keys_then_page_write)

    report = await import_env(dry_run=False, overwrite=False)

    assert report.to_write == ()
    assert report.secret == (), "一个密钥都没写进去，不能报成已写入密钥"


async def test_bad_values_are_rejected_before_writing(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """写进库的坏值没有第二道闸：运行时只会「读到就报错」，页面还显示已配置。"""
    _env_file(
        monkeypatch,
        tmp_path,
        "LLM_PRIMARY_BASE_URL=http://127.0.0.1:8000/v1\nLLM_PRIMARY_API_KEY=sk-p\n",
    )
    with pytest.raises(ValueError):
        await import_env(dry_run=False, overwrite=False)

    _env_file(
        monkeypatch,
        tmp_path,
        "LLM_PRIMARY_BASE_URL=https://api.example.com/v1\nLLM_PRIMARY_TIMEOUT_SEC=oops\n",
    )
    with pytest.raises(ValueError):
        await import_env(dry_run=False, overwrite=False)

    # 密钥走页面的 `validate_env_value`：超长/带换行的值写进库，运行时发请求时才炸。
    _env_file(
        monkeypatch,
        tmp_path,
        f"LLM_PRIMARY_BASE_URL=https://api.example.com/v1\nLLM_PRIMARY_API_KEY={'k' * 2100}\n",
    )
    with pytest.raises(ValueError):
        await import_env(dry_run=False, overwrite=False)

    assert await _rows() == {}


async def test_model_id_must_carry_the_provider_prefix(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """无前缀的 id 在运行时路由不到任何供应商：页面会拒，导入也得拒。"""
    _env_file(
        monkeypatch,
        tmp_path,
        "LLM_PRIMARY_BASE_URL=https://api.example.com/v1\n"
        'LLM_PRIMARY_MODELS=[{"id":"fast","upstream":"fast-1"}]\n',
    )

    with pytest.raises(ValueError, match="primary/"):
        await import_env(dry_run=False, overwrite=False)

    assert await _rows() == {}


async def test_duplicate_model_id_is_rejected(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """同一个平台 id 映射到两个上游名时，运行时只会随机命中其中一个。"""
    _env_file(
        monkeypatch,
        tmp_path,
        "LLM_PRIMARY_BASE_URL=https://api.example.com/v1\n"
        'LLM_PRIMARY_MODELS=[{"id":"primary/fast","upstream":"fast-1"},'
        '{"id":"primary/fast","upstream":"fast-2"}]\n',
    )

    with pytest.raises(ValueError, match="重复"):
        await import_env(dry_run=False, overwrite=False)

    assert await _rows() == {}


async def test_chain_member_must_exist_in_the_import_or_the_database(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """链里指向一个谁都没有的模型 = 页面显示默认模型、运行时 400。"""
    _env_file(
        monkeypatch,
        tmp_path,
        "LLM_PRIMARY_BASE_URL=https://api.example.com/v1\n"
        'LLM_PRIMARY_MODELS=[{"id":"primary/fast","upstream":"fast-1"}]\n'
        'LLM_MODEL_CHAIN=["primary/slow"]\n',
    )
    with pytest.raises(ValueError, match="primary/slow"):
        await import_env(dry_run=False, overwrite=False)

    # 库里已有的模型也算数：分成两次发布导入（先供应商、后链）是正常操作。
    async with get_session_factory()() as session:
        await store.write(
            session,
            {"LLM_PRIMARY_MODELS": '[{"id":"primary/slow","upstream":"slow-1"}]'},
            secret_keys=set(),
            actor="tester",
        )
    _env_file(monkeypatch, tmp_path, 'LLM_MODEL_CHAIN=["primary/slow"]\n')

    await import_env(dry_run=False, overwrite=False)
    assert (await _rows())["LLM_MODEL_CHAIN"].value == '["primary/slow"]'


async def test_models_and_chain_are_stored_in_canonical_form(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """入库形状与页面写入的一致：JSON 收紧、上游名去空格、前缀补齐。"""
    _env_file(
        monkeypatch,
        tmp_path,
        "LLM_PRIMARY_BASE_URL=https://api.example.com/v1\n"
        'LLM_PRIMARY_MODELS=[ { "id" : "primary/fast" , "upstream" : " fast-1 " } ]\n'
        'LLM_MODEL_CHAIN=[ "primary/fast" ]\n',
    )

    await import_env(dry_run=False, overwrite=False)

    rows = await _rows()
    assert (
        rows["LLM_PRIMARY_MODELS"].value
        == '[{"id":"primary/fast","upstream":"fast-1"}]'
    )
    assert rows["LLM_MODEL_CHAIN"].value == '["primary/fast"]'


async def test_missing_master_key_refuses_to_import_secrets(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """宁可不导入，也不能把密钥按明文落库（store 的密钥不可降级同一条底线）。"""
    monkeypatch.setattr(get_settings(), "config_secret_key", "")
    _env_file(monkeypatch, tmp_path, "GRSAI_API_KEY=sk-old\n")

    with pytest.raises(SecretKeyMissing):
        await import_env(dry_run=False, overwrite=False)

    assert await _raw_keys() == []


async def test_export_masks_secrets_unless_asked(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    async with get_session_factory()() as session:
        await store.write(
            session,
            {"IMAGE_ASSET_ALLOWED_HOSTS": "cdn.example.com", "GRSAI_API_KEY": "sk-secret"},
            secret_keys={"GRSAI_API_KEY"},
            actor="tester",
        )
    masked = tmp_path / "dump.env"
    plain = tmp_path / "rollback.env"

    assert await export_env(str(masked), include_secrets=False) == 2
    text = masked.read_text(encoding="utf-8")
    assert "# GRSAI_API_KEY=<masked>" in text
    assert "sk-secret" not in text
    assert "IMAGE_ASSET_ALLOWED_HOSTS=cdn.example.com" in text

    await export_env(str(plain), include_secrets=True)
    assert "GRSAI_API_KEY=sk-secret" in plain.read_text(encoding="utf-8")


def test_gen_key_is_32_bytes_base64() -> None:
    raw = base64.b64decode(gen_key(), validate=True)
    assert len(raw) == 32


async def test_export_refuses_to_overwrite_the_live_env_file(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """把快照写回 `.env` 之后，下次启动与 `import-env` 读到的都是导出内容。"""
    live = tmp_path / ".env"
    live.write_text("GRSAI_API_KEY=sk-live\n", encoding="utf-8")
    monkeypatch.setattr("runtime_config_cli.ENV_FILE", live)
    async with get_session_factory()() as session:
        await store.write(
            session,
            {"IMAGE_ASSET_ALLOWED_HOSTS": "cdn.example.com"},
            secret_keys=set(),
            actor="tester",
        )

    with pytest.raises(ValueError, match="--force"):
        await export_env(str(live), include_secrets=False)
    assert live.read_text(encoding="utf-8") == "GRSAI_API_KEY=sk-live\n"

    assert await export_env(str(live), include_secrets=False, force=True) == 1
    assert "IMAGE_ASSET_ALLOWED_HOSTS=cdn.example.com" in live.read_text(encoding="utf-8")


def test_cli_export_refuses_the_live_env_file_with_a_non_zero_exit(tmp_path: Path) -> None:
    """退出码要非 0：发布脚本不会读中文提示。"""
    live = tmp_path / ".env"
    live.write_text("GRSAI_API_KEY=sk-live\n", encoding="utf-8")

    result = _run(
        "config",
        "export-env",
        "--out",
        str(live),
        extra_env={"SETTINGS_ENV_FILE": str(live)},
    )

    assert result.returncode == 1, result.stdout + result.stderr
    assert "--force" in result.stderr
    assert live.read_text(encoding="utf-8") == "GRSAI_API_KEY=sk-live\n"


def test_empty_import_scope_fails_the_release_gate() -> None:
    """0 个键 ≠ 成功：最可能是 `ENV_FILE` 指向了不存在的文件（相对路径按 cwd 解析）。"""
    result = _run(
        "config", "import-env", extra_env={"SETTINGS_ENV_FILE": "no-such.env"}
    )

    assert result.returncode == 1, result.stdout + result.stderr
    assert "没有可导入的键" in result.stderr


def test_import_twice_exits_zero_when_nothing_needs_writing(tmp_path: Path) -> None:
    """幂等重跑不是失败：键都在、只是不必再写，发布脚本要能连跑两次。"""
    env_file = tmp_path / "prod.env"
    env_file.write_text("IMAGE_ASSET_ALLOWED_HOSTS=cdn.example.com\n", encoding="utf-8")
    extra_env = {"SETTINGS_ENV_FILE": str(env_file)}

    first = _run("config", "import-env", extra_env=extra_env)
    assert first.returncode == 0, first.stdout + first.stderr

    second = _run("config", "import-env", extra_env=extra_env)
    assert second.returncode == 0, second.stdout + second.stderr
    assert "已写入 0 个" in second.stdout


def test_cli_config_gen_key_is_registered() -> None:
    """子进程跑一次：`app config gen-key` 真挂在 CLI 上，不是只有函数没入口。"""
    result = subprocess.run(
        [sys.executable, "-m", "cli", "config", "gen-key"],
        cwd=API_ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env={**os.environ, "PYTHONIOENCODING": "utf-8"},
        timeout=180,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    assert len(base64.b64decode(result.stdout.strip(), validate=True)) == 32


async def test_import_env_generation_budget_sees_stored_poll_count(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """预算校验要用「库里已存的生效值 + 本次导入值」，不能只看默认值。"""
    for key in (
        "GENERATION_TIMEOUT_SEC",
        "GENERATION_MAX_POLLS",
        "GENERATION_POLL_INTERVAL_SEC",
    ):
        monkeypatch.delenv(key, raising=False)
    # 先写入一组自洽的非默认值：TIMEOUT=1200、MAX_POLLS=100（100×10=1000 ≥ 960）
    _env_file(
        monkeypatch,
        tmp_path,
        "GENERATION_TIMEOUT_SEC=1200\nGENERATION_MAX_POLLS=100\n",
    )
    await import_env(dry_run=False, overwrite=False)

    # 只改超时到 3600：按默认 400 次算会通过，按库里已存的 100 次算必须被拒
    _env_file(monkeypatch, tmp_path, "GENERATION_TIMEOUT_SEC=3600\n")
    with pytest.raises(ValueError, match="轮询预算不足"):
        await import_env(dry_run=False, overwrite=True)
    rows = await _rows()
    assert rows["GENERATION_TIMEOUT_SEC"].value == "1200"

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

    assert await _rows() == {}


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
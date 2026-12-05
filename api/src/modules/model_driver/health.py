"""模型驱动模块自检：驱动文件是否都成功载入。

放在模块里而不是 `api/diagnostics.py`，是因为「哪些文件算驱动、校验口径是什么」
只有本模块知道；诊断层反向 import 业务模块会让删模块变成 doctor 崩溃。
"""

from __future__ import annotations

from api.module import DoctorReportLike

__all__ = ["check"]


async def check(report: DoctorReportLike) -> None:
    from modules.model_driver.registry import driver_summaries, load_errors

    infos = driver_summaries()
    errors = load_errors()
    ok = [item for item in infos if item.loaded]
    if errors:
        report.add(
            "model_driver.drivers",
            "WARN",
            f"{len(ok)} 个驱动已载入，{len(errors)} 处问题：" + "；".join(errors[:3]),
        )
    elif not ok:
        report.add("model_driver.drivers", "WARN", "drivers/ 下没有可用的模型驱动")
    else:
        report.add(
            "model_driver.drivers",
            "PASS",
            f"自动载入 {len(ok)} 个驱动：" + "、".join(item.name for item in ok),
        )
    _report_config_fingerprints(report)
    await _report_migrated_env_keys(report)


async def _stored_keys() -> set[str] | None:
    """库里已有的键名；读不到返回 None（自检要报告，不该崩）。

    只要键名：分类「已导入 / 还没导入」不需要解密整表，缺主密钥时这条检查
    照样能跑——「有没有搬过来」看的是行在不在，不是能不能解开。
    """
    from sqlalchemy import select

    from db.runtime_settings import RuntimeSetting
    from db.session import get_session_factory

    try:
        async with get_session_factory()() as session:
            return set((await session.scalars(select(RuntimeSetting.key))).all())
    except Exception:  # noqa: BLE001 - 库不可用由 runtime.config 那条报
        return None


def _leftover_keys() -> list[str]:
    """`.env` 里出现的、已迁移到数据库的运维页键（排序后）。

    同步函数而不是写在 `check` 里：读文件是阻塞 IO，放在 `async def` 里会占住
    事件循环（ruff 的 ASYNC240），而这份文件只有几十行、只在 `app doctor` 跑一次。
    """
    from pathlib import Path

    from core.config import ENV_FILE
    from infra.llm.providers.source import LINE_RE
    from modules.model_driver.runtime_config import FIELDS

    path = Path(ENV_FILE)
    if not path.exists():
        return []
    present = {
        match.group(1)
        for match in (
            LINE_RE.match(line)
            for line in path.read_text(encoding="utf-8").splitlines()
        )
        if match is not None
    }
    return sorted({field.key for field in FIELDS} & present)


async def _report_migrated_env_keys(report: DoctorReportLike) -> None:
    """`.env` 里的运维页配置分两种处置，报的都是 WARN（不 FAIL）。

    - **库里已有行**：迁移完成，`.env` 里那份是等着清理的残留。留着只会让下一个
      人以为「改这里有用」；清理属于发布收尾，不该让自检红着上线。
    - **库里没有行**：还没导入。这时清理 `.env` 才是真事故 —— 运行时读的是库，
      清完这些配置就等于被删了（白名单退回兜底、供应商零配置）。所以这一档
      单独点名、单独给动作：**先跑导入命令，再清理**。

    两档分开的理由是它们的下一步动作完全相反，合成一条「可清理」会教人做错事。
    """
    leftover = _leftover_keys()
    if not leftover:
        return
    stored = await _stored_keys()
    if stored is None:
        # 库读不到：分类无从谈起，按旧口径提醒「已迁移、可清理」会误导
        # （万一根本没导入过）。只说「.env 里还留着这些键」。
        report.add(
            "model_driver.env_leftover",
            "WARN",
            ".env 里还留着这些已迁移的配置，但读不到 runtime_settings，"
            "无法判断是否已导入（先看 runtime.config 那条）：" + "、".join(leftover),
        )
        return
    pending = [key for key in leftover if key not in stored]
    imported = [key for key in leftover if key in stored]
    if pending:
        report.add(
            "model_driver.env_pending_import",
            "WARN",
            "这些配置尚未导入，清理前先跑 app config import-env（运行时已只读数据库）："
            + "、".join(pending),
        )
    if imported:
        report.add(
            "model_driver.env_leftover",
            "WARN",
            "这些配置已迁移到数据库，但 .env 里还留着（可清理）："
            + "、".join(imported),
        )


def _report_config_fingerprints(report: DoctorReportLike) -> None:
    """报出各供应商**当前生效**配置的指纹。

    运维要能看出「现在生效的是哪一版配置」——改了 `.env` 之后，指纹要跟着变。
    指纹里**不含密钥明文**（敏感字段只取哈希）：它会进日志、进巡检报告。
    """
    from infra.driver_config import registered_driver_settings
    from modules.model_driver.kit.settings import config_fingerprint

    try:
        classes = registered_driver_settings()
    except Exception as exc:  # noqa: BLE001 - 巡检不该因为读配置失败而崩
        report.add("model_driver.config", "WARN", f"读不到驱动配置：{exc}")
        return
    if not classes:
        return
    parts: list[str] = []
    unreadable: list[str] = []
    for cls in classes:
        fingerprint = config_fingerprint(cls)
        if fingerprint == "invalid":
            unreadable.append(cls.__name__)
        parts.append(f"{cls.__name__}={fingerprint}")
    detail = "，".join(parts)
    if unreadable:
        detail += f"（配置读不出来：{'、'.join(unreadable)}）"
    report.add("model_driver.config", "WARN" if unreadable else "PASS", detail)

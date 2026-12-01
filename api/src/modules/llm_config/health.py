"""LLM 配置模块自检：.env 里的已迁移 `LLM_<NAME>_*` 键分两档处置。

迁移后 LLM 配置的唯一读写口是配置页（`runtime_settings`）；`.env` 里那份不再被
运行时读到（`source.py` 的 `read_lines` 只剩一次性迁移命令在用）。

两种残留的**下一步动作正好相反**，所以分开报：

- 库里已有行 → 迁移完成，`.env` 里是等着清理的残留（留着的话，「按文档改 .env
  却没反应」这类问题排查成本高、页面看起来一切正常）；
- 库里没有行 → 还没导入。这时清理 `.env` 才是真事故：运行时读库，清完这些配置
  就等于被删了（LLM 页零供应商）。要先跑导入命令。

两档都是 WARN 不 FAIL：清理属于发布收尾，不该让自检红着上线。
"""

from __future__ import annotations

from pathlib import Path

from api.module import DoctorReportLike
from core.config import ENV_FILE
from infra.llm.providers.source import LINE_RE

#: 只能用环境变量/`.env` 提供的 bootstrap 键。它们**没有**进数据库（搬进库就成了
#: 自锁：连不上库、发不出请求时就没法把它们改回来），提示「可清理」等于教人
#: 把功能关掉。`LLM_ALLOWED_HOSTS` 是私网网关白名单，另两项是全局改写时限。
_BOOTSTRAP_KEYS = frozenset(
    {
        "LLM_ALLOWED_HOSTS",
        "LLM_REWRITE_CALL_TIMEOUT_SEC",
        "LLM_REWRITE_TOTAL_BUDGET_SEC",
    }
)


async def check(report: DoctorReportLike) -> None:
    keys = _leftover_keys()
    if not keys:
        return
    stored = await _stored_keys()
    if stored is None:
        report.add(
            "llm_config.env_leftover",
            "WARN",
            ".env 里还留着这些已迁移的 LLM 配置，但读不到 runtime_settings，"
            "无法判断是否已导入（先看 runtime.config 那条）：" + "、".join(sorted(keys)),
        )
        return
    pending = sorted(key for key in keys if key not in stored)
    imported = sorted(key for key in keys if key in stored)
    if pending:
        report.add(
            "llm_config.env_pending_import",
            "WARN",
            "这些 LLM 配置尚未导入，清理前先跑 app config import-env"
            "（运行时已只读数据库）：" + "、".join(pending),
        )
    if imported:
        report.add(
            "llm_config.env_leftover",
            "WARN",
            "这些 LLM 配置已迁移到数据库，但 .env 里还留着（可清理）："
            + "、".join(imported),
        )


async def _stored_keys() -> set[str] | None:
    """库里已有的键名；读不到返回 None。

    只要键名：判断「导没导过」不需要解密整表，缺主密钥时这条检查照样能跑。
    """
    from sqlalchemy import select

    from db.runtime_settings import RuntimeSetting
    from db.session import get_session_factory

    try:
        async with get_session_factory()() as session:
            return set((await session.scalars(select(RuntimeSetting.key))).all())
    except Exception:  # noqa: BLE001 - 库不可用由 runtime.config 那条报
        return None


def _leftover_keys() -> set[str]:
    """读 `.env` 里已迁移的 LLM 键。

    同步函数而不是写在 `check` 里：读文件是阻塞 IO，放在 `async def` 里会占住
    事件循环（ruff 的 ASYNC240），而这份文件只有几十行、只在 `app doctor` 跑一次。
    """
    path = Path(ENV_FILE)
    if not path.exists():
        return set()
    return {
        match.group(1)
        for match in (
            LINE_RE.match(line)
            for line in path.read_text(encoding="utf-8").splitlines()
        )
        if match is not None
        and match.group(1).startswith("LLM_")
        and match.group(1) not in _BOOTSTRAP_KEYS
    }
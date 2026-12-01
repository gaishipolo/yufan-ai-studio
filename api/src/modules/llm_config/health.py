"""LLM 配置模块自检：.env 是否残留已迁移的 LLM_<NAME>_* 键。

迁移后 LLM 配置的唯一读写口是配置页（`runtime_settings`）；`.env` 里那份不再被
运行时读到（`source.py` 的 `read_lines` 只剩一次性迁移命令在用）。留着不清理的
代价是「按文档改 .env 却没反应」——这类问题排查成本高、页面看起来一切正常。
只报 WARN：清理属于发布收尾，不该让自检红着上线。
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
    if keys:
        report.add(
            "llm_config.env_leftover",
            "WARN",
            "这些 LLM 配置已迁移到数据库，但 .env 里还留着（可清理）："
            + "、".join(sorted(keys)),
        )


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

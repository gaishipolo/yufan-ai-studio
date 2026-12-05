"""模型回复里的 JSON 围栏剥离。

不同业务提示词都会要求模型“只输出 JSON”，但模型仍可能包一层 Markdown
代码围栏。这里只做这一件事：去掉首尾围栏，不解析、不校验业务字段。
"""

from __future__ import annotations


def strip_json_fence(text: str) -> str:
    candidate = (text or "").strip()
    if not candidate.startswith("```"):
        return candidate
    lines = candidate.splitlines()
    if lines:
        lines = lines[1:]
    if lines and lines[-1].strip() == "```":
        lines = lines[:-1]
    return "\n".join(lines).strip()
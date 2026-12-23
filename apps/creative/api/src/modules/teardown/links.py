"""抖音分享文本/链接解析（只识别，不自动下载）。

分享文本通常是一整段话里夹着短链或视频页链接；按行解析：
- 命中抖音域名的链接收进 ok（批内去重，超出上限的进 rejected 并说明）；
- 行内没有任何抖音链接但有其它 URL → rejected 说明不是抖音链接；
- 连 URL 都没有 → rejected 说明没认出链接。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import urlparse

#: 一次最多登记多少条链接（超出部分进 rejected 并说明）
MAX_LINKS_PER_BATCH = 20

DOUYIN_RE = re.compile(
    r"https?://(?:v\.douyin\.com|(?:www\.)?iesdouyin\.com|(?:www\.)?douyin\.com"
    r"|m\.douyin\.com)/[^\s，。、\"'<>）)]+",
    re.IGNORECASE,
)
ANY_URL_RE = re.compile(r"https?://[^\s，。、\"'<>]+", re.IGNORECASE)


@dataclass(frozen=True, slots=True)
class ParsedLink:
    url: str
    line: str


@dataclass(frozen=True, slots=True)
class RejectedLink:
    input: str
    url: str = ""
    reason: str = ""


def _clean_url(raw: str) -> str:
    return raw.strip().rstrip(".,;!?)]}>\"'")


def is_douyin_url(url: str) -> bool:
    try:
        parsed = urlparse(url)
    except ValueError:
        return False
    if parsed.scheme not in ("http", "https"):
        return False
    host = (parsed.hostname or "").lower()
    return (
        host == "douyin.com"
        or host.endswith(".douyin.com")
        or host == "iesdouyin.com"
        or host.endswith(".iesdouyin.com")
    )


def parse_share_links(
    text: str, *, max_links: int = MAX_LINKS_PER_BATCH
) -> tuple[list[ParsedLink], list[RejectedLink]]:
    ok: list[ParsedLink] = []
    bad: list[RejectedLink] = []
    seen: set[str] = set()
    for raw_line in (text or "").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        matched = [_clean_url(m) for m in DOUYIN_RE.findall(line)]
        matched = [url for url in matched if url and is_douyin_url(url)]
        if matched:
            for url in matched:
                if url in seen:
                    continue
                seen.add(url)
                if len(ok) >= max_links:
                    bad.append(
                        RejectedLink(
                            input=line[:120],
                            url=url[:500],
                            reason=f"一次最多登记 {max_links} 条，多余的未登记",
                        )
                    )
                    continue
                ok.append(ParsedLink(url=url, line=line[:200]))
            continue
        other = [_clean_url(m) for m in ANY_URL_RE.findall(line)]
        if other:
            host = (urlparse(other[0]).hostname or "").lower() or "未知域名"
            bad.append(
                RejectedLink(
                    input=line[:120],
                    url=other[0][:500],
                    reason=f"不是抖音链接（收到 {host}；其它平台请先下载再用「上传视频」）",
                )
            )
        else:
            bad.append(RejectedLink(input=line[:120], reason="没认出链接"))
    return ok, bad


__all__ = [
    "DOUYIN_RE",
    "MAX_LINKS_PER_BATCH",
    "ParsedLink",
    "RejectedLink",
    "is_douyin_url",
    "parse_share_links",
]

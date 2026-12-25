"""抖音分享链接自动下载补片（服务端后台任务）。

免登录路线（开源抖音下载器的常见做法，已在生产服务器实测）：
1. 短链 v.douyin.com/xxx 跟随重定向，认领 19 位 aweme_id；
2. 请求 https://www.iesdouyin.com/share/video/<aweme_id>/（移动端 UA），
   解析页面里的 window._ROUTER_DATA，取标题 / 作者 / 播放地址 / 封面；
3. 分享页的 play_addr 是带水印 playwm 地址，换成 play 即无水印原片；
4. 流式下载后交给 TeardownService.backfill_item_source 入库
   （探测时长、生成封面、必要时转码）。

说明：yt-dlp 的抖音提取器目前要求「新鲜 cookies」，匿名请求直接报错，
所以这里不依赖 yt-dlp。下载失败时条目保持「待补片」并记录 import_error，
重新粘贴链接会再次入队重试，也可以手动上传补片。
"""

from __future__ import annotations

import json
import re
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from core.context import CurrentUser
from core.logging import get_logger
from core.redact import redact_text
from db.base import utcnow
from modules.teardown.links import is_douyin_url
from modules.teardown.models import TeardownItem

logger = get_logger(__name__)

LINK_DOWNLOAD_JOB_NAME = "teardown.link.download"
#: 单条自动下载大小上限（与浏览器采集一致）
MAX_DOWNLOAD_BYTES = 200 * 1024 * 1024
#: 下载中状态超过这个时长仍无结果，重新粘贴同一链接时允许再次入队（任务丢失兜底）
LINK_DOWNLOAD_STALE_SEC = 600
MOBILE_UA = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) "
    "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1"
)
SHARE_URL = "https://www.iesdouyin.com/share/video/{aweme_id}/"
SHARE_HOSTS = ("douyin.com", "iesdouyin.com")
#: 分享页返回的播放地址（aweme.snssdk.com / douyinvod.com / douyinpic.com 等）
MEDIA_HOST_SUFFIXES = (
    "douyin.com",
    "iesdouyin.com",
    "snssdk.com",
    "douyinvod.com",
    "douyinpic.com",
    "byteimg.com",
    "bytecdn.cn",
)

AWEME_ID_RE = re.compile(r"(?:/video/|modal_id=|aweme_id=)(\d{8,20})")
ROUTER_DATA_RE = re.compile(r"window\._ROUTER_DATA\s*=\s*(\{.*?\})\s*</script>", re.S)
DEFAULT_TIMEOUT = httpx.Timeout(connect=10.0, read=60.0, write=30.0, pool=10.0)


class LinkDownloadError(RuntimeError):
    """自动下载失败；message 直接面向用户展示。"""


@dataclass(frozen=True, slots=True)
class DouyinVideo:
    aweme_id: str
    title: str
    author: str
    duration_sec: float
    play_urls: list[str] = field(default_factory=list)
    cover_url: str = ""


def _host_ok(host: str, suffixes: tuple[str, ...]) -> bool:
    value = (host or "").lower()
    return any(value == suffix or value.endswith("." + suffix) for suffix in suffixes)


def extract_aweme_id(url: str) -> str:
    match = AWEME_ID_RE.search(url or "")
    return match.group(1) if match else ""


def _clean_title(text: str) -> str:
    return " ".join((text or "").split())[:120]


def _play_candidates(video: dict[str, Any]) -> list[str]:
    raw: list[str] = []

    def add_addr(addr: Any) -> None:
        if isinstance(addr, dict):
            for url in addr.get("url_list") or []:
                if isinstance(url, str) and url:
                    raw.append(url)

    add_addr(video.get("play_addr"))
    rates = video.get("bit_rate")
    if isinstance(rates, list):
        for rate in rates:
            if isinstance(rate, dict):
                add_addr(rate.get("play_addr"))
    add_addr(video.get("download_addr"))
    out: list[str] = []
    for url in raw:
        if not url.startswith(("http://", "https://")):
            continue
        # 带水印 playwm -> 无水印 play
        clean = re.sub(r"/playwm/", "/play/", url)
        if clean not in out:
            out.append(clean)
    return out


def parse_share_page(html: str, *, fallback_id: str = "") -> DouyinVideo:
    """解析抖音分享页 HTML 里的 window._ROUTER_DATA，取视频元信息与播放地址。"""
    match = ROUTER_DATA_RE.search(html or "")
    if not match:
        raise LinkDownloadError("抖音分享页解析失败：页面结构已变化，请稍后重试")
    try:
        data = json.loads(match.group(1))
    except ValueError as exc:
        raise LinkDownloadError("抖音分享页解析失败：返回内容不是有效 JSON") from exc
    loader = data.get("loaderData") if isinstance(data, dict) else None
    item: dict[str, Any] | None = None
    if isinstance(loader, dict):
        for value in loader.values():
            if not isinstance(value, dict):
                continue
            info = value.get("videoInfoRes")
            if isinstance(info, dict):
                items = info.get("item_list") or []
                if items and isinstance(items[0], dict):
                    item = items[0]
                    break
    if item is None:
        raise LinkDownloadError("没有取到视频信息：链接可能已失效，或作品已删除 / 设为私密")
    raw_video = item.get("video")
    video: dict[str, Any] = raw_video if isinstance(raw_video, dict) else {}
    play_urls = _play_candidates(video)
    if not play_urls:
        raise LinkDownloadError("没有取到可下载的视频地址：作品可能是图文，或需要登录后查看")
    raw_author = item.get("author")
    author: dict[str, Any] = raw_author if isinstance(raw_author, dict) else {}
    raw_cover = video.get("cover")
    cover: dict[str, Any] = raw_cover if isinstance(raw_cover, dict) else {}
    raw_cover_list = cover.get("url_list")
    cover_list: list[Any] = raw_cover_list if isinstance(raw_cover_list, list) else []
    cover_url = next((u for u in cover_list if isinstance(u, str) and u), "")
    duration_ms = video.get("duration")
    try:
        duration_sec = float(duration_ms) / 1000.0 if duration_ms else 0.0
    except (TypeError, ValueError):
        duration_sec = 0.0
    return DouyinVideo(
        aweme_id=str(item.get("aweme_id") or fallback_id or ""),
        title=_clean_title(str(item.get("desc") or "")) or fallback_id or "抖音视频",
        author=str(author.get("nickname") or "")[:80],
        duration_sec=round(duration_sec, 2),
        play_urls=play_urls,
        cover_url=cover_url,
    )


async def resolve_aweme_id(url: str, client: httpx.AsyncClient) -> str:
    """从抖音链接认出视频编号；短链需要跟随重定向，且只允许落在抖音域名。"""
    if not is_douyin_url(url):
        raise LinkDownloadError("不是抖音链接，无法自动下载")
    aweme_id = extract_aweme_id(url)
    if aweme_id:
        return aweme_id
    try:
        resp = await client.get(
            url, headers={"User-Agent": MOBILE_UA}, follow_redirects=True
        )
    except httpx.HTTPError as exc:
        raise LinkDownloadError("打开抖音链接失败，请检查网络后重试") from exc
    if resp.status_code >= 400:
        raise LinkDownloadError(f"打开抖音链接失败（HTTP {resp.status_code}）")
    final_url = str(resp.url)
    host = urlsplit(final_url).hostname or ""
    if not _host_ok(host, SHARE_HOSTS):
        raise LinkDownloadError("链接跳转到了非抖音站点，已停止下载")
    aweme_id = extract_aweme_id(final_url) or extract_aweme_id(resp.text[:20000])
    if not aweme_id:
        raise LinkDownloadError("没有从链接里认出抖音视频编号，请确认是作品分享链接")
    return aweme_id


async def fetch_share_video(aweme_id: str, client: httpx.AsyncClient) -> DouyinVideo:
    url = SHARE_URL.format(aweme_id=aweme_id)
    try:
        resp = await client.get(
            url, headers={"User-Agent": MOBILE_UA}, follow_redirects=True
        )
    except httpx.HTTPError as exc:
        raise LinkDownloadError("打开抖音分享页失败，请检查网络后重试") from exc
    if resp.status_code >= 400:
        raise LinkDownloadError(f"打开抖音分享页失败（HTTP {resp.status_code}）")
    return parse_share_page(resp.text, fallback_id=aweme_id)


async def download_video(
    video: DouyinVideo,
    dest: Path,
    client: httpx.AsyncClient,
    *,
    max_bytes: int = MAX_DOWNLOAD_BYTES,
) -> int:
    """按候选地址依次尝试，成功返回字节数；超过上限抛 LinkDownloadError。"""
    last_error = ""
    for url in video.play_urls:
        host = urlsplit(url).hostname or ""
        if not _host_ok(host, MEDIA_HOST_SUFFIXES):
            last_error = "视频地址来源不受信任"
            continue
        try:
            async with client.stream(
                "GET",
                url,
                headers={"User-Agent": MOBILE_UA, "Referer": "https://www.iesdouyin.com/"},
                follow_redirects=True,
            ) as resp:
                if resp.status_code >= 400:
                    last_error = f"视频地址返回 HTTP {resp.status_code}"
                    continue
                content_type = (resp.headers.get("content-type") or "").lower()
                if content_type.startswith("text/") or "json" in content_type:
                    last_error = "视频地址返回的不是视频文件"
                    continue
                total = 0
                with dest.open("wb") as handle:
                    async for chunk in resp.aiter_bytes(64 * 1024):
                        total += len(chunk)
                        if total > max_bytes:
                            raise LinkDownloadError(
                                f"视频超过 {max_bytes // (1024 * 1024)}MB 上限，无法自动下载"
                            )
                        handle.write(chunk)
                if total == 0:
                    last_error = "视频文件为空"
                    continue
                return total
        except LinkDownloadError:
            raise
        except httpx.HTTPError as exc:
            last_error = f"下载视频失败：{exc.__class__.__name__}"
            continue
    raise LinkDownloadError(last_error or "下载视频失败，请稍后重试")


async def download_douyin_video(
    url: str,
    dest: Path,
    *,
    client: httpx.AsyncClient | None = None,
    max_bytes: int = MAX_DOWNLOAD_BYTES,
) -> DouyinVideo:
    """解析抖音链接并把无水印原片下载到 dest。"""
    owns_client = client is None
    if client is None:
        client = httpx.AsyncClient(timeout=DEFAULT_TIMEOUT)
    try:
        aweme_id = await resolve_aweme_id(url, client)
        video = await fetch_share_video(aweme_id, client)
        await download_video(video, dest, client, max_bytes=max_bytes)
        return video
    finally:
        if owns_client:
            await client.aclose()


def _link_meta(item: TeardownItem) -> dict[str, Any]:
    return dict(item.source_meta) if isinstance(item.source_meta, dict) else {}


def _awaits_link_source(item: TeardownItem) -> bool:
    return item.origin == "link" and not item.storage_key and item.import_status == "pending"


async def process_link_download(session: AsyncSession, payload: dict[str, Any]) -> None:
    """下载 worker 主体：解析分享页 → 下载原片 → 补片入库。

    幂等：条目已补片（或已删除）直接返回；下载失败只记录状态与原因，不向队列抛异常。
    """
    item_id = str(payload.get("itemId") or "").strip()
    item = await session.get(TeardownItem, item_id)
    if item is None or not _awaits_link_source(item):
        return
    meta = _link_meta(item)
    if meta.get("download") == "done":
        return
    url = (item.source_url or str(meta.get("link") or "")).strip()
    if not url:
        meta["download"] = "failed"
        item.source_meta = meta
        item.import_error = "缺少抖音链接，无法自动下载"
        item.updated_at = utcnow()
        await session.commit()
        return
    meta["download"] = "downloading"
    item.source_meta = meta
    item.import_error = ""
    item.updated_at = utcnow()
    await session.commit()

    try:
        with tempfile.TemporaryDirectory(prefix="teardown-link-") as folder:
            dest = Path(folder) / "video.mp4"
            video = await download_douyin_video(url, dest)
            await session.refresh(item)
            if not _awaits_link_source(item):
                # 下载期间用户已手动补片或删除条目：丢弃结果
                return
            actor = CurrentUser(
                id=item.owner_id,
                name=video.author or "",
                roles=(),
                permissions=frozenset(),
            )
            from modules.teardown.service import TeardownService

            service = TeardownService(session)
            await service.backfill_item_source(
                actor,
                item.id,
                local_path=dest,
                file_name=f"douyin-{video.aweme_id or item.id[:12]}.mp4",
                title=video.title,
                content_type="video/mp4",
            )
            meta = _link_meta(item)
            meta.update(
                {
                    "download": "done",
                    "awemeId": video.aweme_id or str(meta.get("awemeId") or ""),
                    "downloadMethod": "分享页免登录下载",
                }
            )
            item.source_meta = meta
            item.import_error = ""
            item.updated_at = utcnow()
            await session.commit()
    except Exception as exc:  # noqa: BLE001 - 失败落状态，不向队列抛异常
        logger.warning("抖音链接下载失败 item=%s: %s", item_id, exc)
        message = redact_text(str(exc) or "视频下载失败，请稍后重试", 300)
        await session.rollback()
        fresh = await session.get(TeardownItem, item_id)
        if fresh is not None and _awaits_link_source(fresh):
            meta = _link_meta(fresh)
            meta["download"] = "failed"
            fresh.source_meta = meta
            fresh.import_error = message
            fresh.updated_at = utcnow()
            await session.commit()


__all__ = [
    "DEFAULT_TIMEOUT",
    "LINK_DOWNLOAD_JOB_NAME",
    "MAX_DOWNLOAD_BYTES",
    "DouyinVideo",
    "LinkDownloadError",
    "download_douyin_video",
    "extract_aweme_id",
    "fetch_share_video",
    "parse_share_page",
    "process_link_download",
    "resolve_aweme_id",
]

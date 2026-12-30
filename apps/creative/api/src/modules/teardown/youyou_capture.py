"""柚柚兔单条采集（Phase 4.1 / 4.2）：详情链接校验、指标归一化、单条批次、原片下载与扩展中转。

来源白名单按 tang `youyou.py` / `service.py` 的口径：
- 详情页仅接受 https://<tenant>.douyoyo.com/videoDetails?key=<视频ID>；
- 媒体地址仅接受同租户 <tenant>[-sucai...].douyoyo.com 的 /sucai/video/**.mp4，
  原片不能是 _transcode.mp4，转码版必须是 _transcode.mp4；
- 服务端下载前解析域名并拒绝内网 / 回环 / 保留地址；内网地址默认由扩展中转，
  只有显式开启 TEARDOWN_YOUYOU_LAN_FETCH 且命中配置的私网 CIDR 才允许直取。
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import ipaddress
import json
import math
import re
import socket
import tempfile
import time
import uuid
from dataclasses import dataclass
from datetime import UTC
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urljoin, urlsplit

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from core.context import CurrentUser
from core.exceptions import BadRequest, Conflict, NotFound
from core.logging import get_logger
from core.redact import redact_text
from db.base import utcnow
from infra import get_queue
from infra.queue.base import Job
from modules.teardown import performance_math  # noqa: F401  (保持模块导入顺序稳定)
from modules.teardown.batches import TeardownBatchesService
from modules.teardown.contracts import batch_contract_digest, snapshot_contract_digest
from modules.teardown.features import sync_item_feature_video_ids
from modules.teardown.limits import get_limits
from modules.teardown.metrics import LINK_HEADER, TeardownMetricsService
from modules.teardown.models import (
    TeardownBatch,
    TeardownBatchEvent,
    TeardownBatchItem,
    TeardownItem,
    TeardownMetricSnapshot,
)
from modules.teardown.schema import (
    TeardownBatchDetailOut,
    TeardownYouyouLinkIn,
    TeardownYouyouSubmitIn,
    TeardownYouyouSubmitOut,
)
from modules.teardown.search import refresh_item_search_text_from_db
from modules.teardown.service import TeardownService

logger = get_logger(__name__)
DOWNLOAD_JOB_NAME = "teardown.youyou.download"
MEDIA_PATH_PREFIX = "/sucai/video/"
TENANT_RE = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.douyoyo\.com", re.ASCII)
VID_RE = re.compile(r"[0-9]{1,20}", re.ASCII)
MIN_DURATION_SEC = 1.0


class DownloadError(RuntimeError):
    def __init__(self, message: str, *, permanent: bool = False) -> None:
        super().__init__(message)
        self.permanent = permanent


class _RangeIgnored(Exception):
    """源站对 Range 请求返回 200（忽略分段）：回退整段流式下载。"""


# --------------------------------------------------------------------------- #
# URL 与来源校验
# --------------------------------------------------------------------------- #
def validate_detail_link(value: Any, vid: str) -> str:
    if not isinstance(value, str) or not VID_RE.fullmatch(vid or ""):
        raise ValueError("详情站点、链接与视频 ID 不一致")
    raw = value.strip()
    if len(raw) > 2000:
        raise ValueError("详情链接过长")
    try:
        parts = urlsplit(raw)
    except ValueError as exc:
        raise ValueError("详情链接格式不正确") from exc
    if (
        parts.scheme != "https"
        or parts.username is not None
        or parts.password is not None
        or parts.fragment
        or parts.path != "/videoDetails"
        or not TENANT_RE.fullmatch(parts.hostname or "")
        or parts.port not in (None, 443)
    ):
        raise ValueError("详情站点、链接与视频 ID 不一致")
    query = dict(pair.split("=", 1) for pair in parts.query.split("&") if "=" in pair)
    if query.get("key") != vid:
        raise ValueError("详情站点、链接与视频 ID 不一致")
    return f"https://{parts.netloc}/videoDetails?key={vid}"


def detail_video_id(value: Any) -> str:
    if not isinstance(value, str):
        raise ValueError("详情链接格式不正确")
    try:
        parts = urlsplit(value.strip())
    except ValueError as exc:
        raise ValueError("详情链接格式不正确") from exc
    if parts.scheme != "https" or parts.path != "/videoDetails" or parts.username:
        raise ValueError("详情站点、链接与视频 ID 不一致")
    params = dict(pair.split("=", 1) for pair in parts.query.split("&") if "=" in pair)
    vid = params.get("key", "")
    validate_detail_link(value, vid)
    return vid


def _media_path_ok(path: str, transcode: bool) -> bool:
    if not path.startswith(MEDIA_PATH_PREFIX) or not path.lower().endswith(".mp4"):
        return False
    for part in path[len(MEDIA_PATH_PREFIX) :].split("/"):
        try:
            clean = unquote(part, errors="strict")
        except UnicodeError:
            return False
        if (
            not clean
            or clean in (".", "..")
            or re.search(r"[\\/?#\x00-\x1f\x7f]|%[a-fA-F0-9]{2}", clean)
        ):
            return False
    return unquote(path).lower().endswith("_transcode.mp4") == transcode


def validate_media_url(value: str, detail_url: str, *, transcode: bool) -> str:
    if not isinstance(value, str) or len(value) > 4096 or any(ch.isspace() for ch in value):
        raise ValueError("媒体地址无效")
    detail = urlsplit(detail_url)
    tenant = (detail.hostname or "").split(".")[0]
    try:
        parts = urlsplit(value)
    except ValueError as exc:
        raise ValueError("媒体地址无效") from exc
    if (
        parts.scheme != "https"
        or parts.username is not None
        or parts.password is not None
        or parts.fragment
        or parts.port not in (None, 443, 50314)
    ):
        raise ValueError("媒体地址来源受限")
    host = (parts.hostname or "").lower()
    allowed = re.fullmatch(
        re.escape(tenant) + r"(?:-sucai[a-z0-9-]*)?\.douyoyo\.com", host, re.ASCII
    )
    if not allowed:
        raise ValueError("媒体地址来源受限")
    if not _media_path_ok(parts.path, transcode):
        raise ValueError(
            "转码参考路径不符合柚柚兔视频格式" if transcode else "原片路径不符合柚柚兔视频格式"
        )
    return value


def is_inner_host(url: str) -> bool:
    host = (urlsplit(url).hostname or "").lower()
    return host.endswith("-inner.douyoyo.com")


def _media_identity(url: str) -> str:
    try:
        parts = urlsplit(url)
        return f"{(parts.hostname or '').lower()}{unquote(parts.path)}"[:500]
    except ValueError:
        return ""


def _safe_media_address(url: str) -> str:
    try:
        parts = urlsplit(url)
        return f"{parts.scheme}://{parts.netloc}{parts.path}"[:2000]
    except ValueError:
        return ""


def _resolve_ips(host: str, port: int) -> set[str]:
    infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    return {str(info[4][0]) for info in infos}


def _private_cidrs(values: tuple[str, ...]) -> list[ipaddress.IPv4Network | ipaddress.IPv6Network]:
    out = []
    for value in values:
        try:
            out.append(ipaddress.ip_network(value, strict=False))
        except ValueError:
            continue
    return out


async def check_host_resolution(
    url: str, *, allow_private: bool, allow_private_cidrs: tuple[str, ...]
) -> set[str]:
    parts = urlsplit(url)
    host = parts.hostname or ""
    port = parts.port or 443
    try:
        ips = await asyncio.to_thread(_resolve_ips, host, port)
    except OSError as exc:
        raise DownloadError("媒体域名解析失败") from exc
    if not ips:
        raise DownloadError("媒体域名没有可用地址")
    networks = _private_cidrs(allow_private_cidrs)
    for raw in ips:
        try:
            ip = ipaddress.ip_address(raw)
        except ValueError as exc:
            raise DownloadError("媒体地址解析异常") from exc
        risky = (
            ip.is_private
            or ip.is_loopback
            or ip.is_link_local
            or ip.is_reserved
            or ip.is_multicast
            or ip.is_unspecified
        )
        if not risky:
            continue
        if allow_private and any(ip in net for net in networks):
            continue
        raise DownloadError("媒体地址解析到内网地址，已拒绝下载")
    return ips


async def _need_relay(media_url: str, detail_url: str) -> bool:
    limits = get_limits()
    if not is_inner_host(media_url):
        await check_host_resolution(media_url, allow_private=False, allow_private_cidrs=())
        return False
    if not limits.youyou_lan_fetch:
        return True
    try:
        await check_host_resolution(
            media_url,
            allow_private=True,
            allow_private_cidrs=limits.youyou_lan_cidrs,
        )
        return False
    except DownloadError:
        return True


# --------------------------------------------------------------------------- #
# 详情页指标归一化
# --------------------------------------------------------------------------- #
_DETAIL_METRIC_MAP = {
    "cost": ("总消耗",),
    "pay": ("GMV(整体成交金额)", "整体成交金额", "实际成交金额"),
    "roi": ("ROI",),
    "converts": ("转化数",),
    "convert_cost": ("总转化成本",),
    "pay_order_cost": ("总成交订单成本",),
    "click_rate": ("点击率(%)", "点击率"),
    "convert_rate": ("转化率(%)", "转化率"),
}


def _detail_number(value: Any) -> float | None:
    if value is None:
        return None
    text = str(value).replace(",", "").replace("¥", "").replace("￥", "").replace("%", "").strip()
    if not text or text in ("-", "—"):
        return None
    try:
        number = float(text)
    except ValueError:
        return None
    return number if math.isfinite(number) else None


def observation_metrics(fields: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, names in _DETAIL_METRIC_MAP.items():
        for name in names:
            if name in fields and fields[name] not in (None, ""):
                out[key] = _detail_number(fields[name])
                break
    cost = out.get("cost")
    pay = out.get("pay")
    if out.get("roi") is None and cost and pay is not None and cost > 0:
        out["roi"] = round(pay / cost, 6)
    return out


# --------------------------------------------------------------------------- #
# 媒体下载器（Range 分段 + 重试 + SSRF 校验）
# --------------------------------------------------------------------------- #
@dataclass(slots=True)
class DownloadedMedia:
    path: Path
    size: int
    sha256: str
    source_version: str


async def _open_media(
    client: httpx.AsyncClient,
    url: str,
    headers: dict[str, str],
    *,
    detail_url: str,
    transcode: bool,
    allow_private: bool,
    allow_private_cidrs: tuple[str, ...],
) -> tuple[httpx.Response, str]:
    current = url
    for _ in range(6):
        current = validate_media_url(current, detail_url, transcode=transcode)
        await check_host_resolution(
            current, allow_private=allow_private, allow_private_cidrs=allow_private_cidrs
        )
        request = client.build_request("GET", current, headers=headers)
        response = await client.send(request, stream=True)
        if response.status_code in (301, 302, 303, 307, 308):
            location = response.headers.get("location") or ""
            await response.aclose()
            if not location:
                raise DownloadError("媒体重定向缺少地址")
            current = urljoin(current, location)
            continue
        return response, current
    raise DownloadError("媒体重定向次数过多")


async def _download_once(
    url: str,
    dest: Path,
    *,
    detail_url: str,
    transcode: bool,
    max_bytes: int,
    transport: httpx.AsyncBaseTransport | None,
    allow_private: bool,
    allow_private_cidrs: tuple[str, ...],
    request_timeout: float,
    segment_bytes: int,
    concurrency: int,
) -> tuple[int, str]:
    headers = {"User-Agent": "yufan-teardown/1.0", "Accept": "*/*"}
    client = httpx.AsyncClient(
        transport=transport,
        timeout=httpx.Timeout(request_timeout),
        follow_redirects=False,
    )
    try:
        response, final_url = await _open_media(
            client,
            url,
            {**headers, "Range": "bytes=0-0"},
            detail_url=detail_url,
            transcode=transcode,
            allow_private=allow_private,
            allow_private_cidrs=allow_private_cidrs,
        )
        total: int | None = None
        if response.status_code == 206:
            content_range = response.headers.get("content-range") or ""
            match = re.search(r"/([0-9]+)$", content_range)
            if match:
                total = int(match.group(1))
            await response.aclose()
        elif response.status_code == 200:
            length = response.headers.get("content-length")
            if length and length.isdigit():
                total = int(length)
            if not total or total <= segment_bytes:
                # 不支持 / 不需要分段：直接流式读取当前响应
                size = 0
                digest = hashlib.sha256()
                with dest.open("wb") as handle:
                    async for chunk in response.aiter_bytes(1024 * 1024):
                        if not chunk:
                            continue
                        size += len(chunk)
                        if size > max_bytes:
                            await response.aclose()
                            raise DownloadError(
                                f"原片超过 {max_bytes // (1024 * 1024)}MB 上限",
                                permanent=True,
                            )
                        digest.update(chunk)
                        handle.write(chunk)
                await response.aclose()
                if size == 0:
                    raise DownloadError("原片为空")
                return size, digest.hexdigest()
            await response.aclose()
        else:
            await response.aclose()
            raise DownloadError(f"原片下载失败（HTTP {response.status_code}）")

        if total is None:
            response, final_url = await _open_media(
                client,
                final_url,
                headers,
                detail_url=detail_url,
                transcode=transcode,
                allow_private=allow_private,
                allow_private_cidrs=allow_private_cidrs,
            )
            if response.status_code != 200:
                await response.aclose()
                raise DownloadError(f"原片下载失败（HTTP {response.status_code}）")
            size = 0
            digest = hashlib.sha256()
            with dest.open("wb") as handle:
                async for chunk in response.aiter_bytes(1024 * 1024):
                    if not chunk:
                        continue
                    size += len(chunk)
                    if size > max_bytes:
                        await response.aclose()
                        raise DownloadError(
                            f"原片超过 {max_bytes // (1024 * 1024)}MB 上限",
                            permanent=True,
                        )
                    digest.update(chunk)
                    handle.write(chunk)
            await response.aclose()
            if size == 0:
                raise DownloadError("原片为空")
            return size, digest.hexdigest()
        if total > max_bytes:
            raise DownloadError(f"原片超过 {max_bytes // (1024 * 1024)}MB 上限", permanent=True)
        if total <= 0:
            raise DownloadError("原片为空")
        part_count = math.ceil(total / segment_bytes)
        semaphore = asyncio.Semaphore(max(1, concurrency))

        async def fetch_part(index: int) -> bytes:
            start = index * segment_bytes
            end = min(total - 1, start + segment_bytes - 1)
            expected = end - start + 1
            async with semaphore:
                last_error: Exception | None = None
                for attempt in range(3):
                    try:
                        part_resp, _ = await _open_media(
                            client,
                            final_url,
                            {**headers, "Range": f"bytes={start}-{end}"},
                            detail_url=detail_url,
                            transcode=transcode,
                            allow_private=allow_private,
                            allow_private_cidrs=allow_private_cidrs,
                        )
                        try:
                            if part_resp.status_code == 200:
                                raise _RangeIgnored()
                            if part_resp.status_code != 206:
                                raise DownloadError(f"分段下载失败（HTTP {part_resp.status_code}）")
                            data = await part_resp.aread()
                        finally:
                            await part_resp.aclose()
                        if len(data) != expected:
                            raise DownloadError("分段长度不一致")
                        return data
                    except (DownloadError, httpx.HTTPError) as exc:
                        last_error = exc
                        if attempt < 2:
                            await asyncio.sleep(0.2 * (attempt + 1))
                raise DownloadError(str(last_error or "分段下载失败"))

        try:
            chunks = await asyncio.gather(*(fetch_part(i) for i in range(part_count)))
        except _RangeIgnored:
            # 源站忽略 Range（200）：退回整段流式下载并重新校验大小上限
            response, _ = await _open_media(
                client,
                final_url,
                headers,
                detail_url=detail_url,
                transcode=transcode,
                allow_private=allow_private,
                allow_private_cidrs=allow_private_cidrs,
            )
            if response.status_code != 200:
                await response.aclose()
                raise DownloadError(f"原片下载失败（HTTP {response.status_code}）") from None
            size = 0
            digest = hashlib.sha256()
            try:
                with dest.open("wb") as handle:
                    async for chunk in response.aiter_bytes(1024 * 1024):
                        if not chunk:
                            continue
                        size += len(chunk)
                        if size > max_bytes:
                            raise DownloadError(
                                f"原片超过 {max_bytes // (1024 * 1024)}MB 上限",
                                permanent=True,
                            ) from None
                        digest.update(chunk)
                        handle.write(chunk)
            finally:
                await response.aclose()
            if size == 0:
                raise DownloadError("原片为空") from None
            return size, digest.hexdigest()
        digest = hashlib.sha256()
        size = 0
        with dest.open("wb") as handle:
            for data in chunks:
                digest.update(data)
                size += len(data)
                handle.write(data)
        if size != total:
            raise DownloadError("下载长度与远端声明不一致")
        return size, digest.hexdigest()
    finally:
        await client.aclose()


async def download_media_file(
    url: str,
    dest: Path,
    *,
    detail_url: str,
    transcode: bool = False,
    max_bytes: int | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
    allow_private: bool = False,
    allow_private_cidrs: tuple[str, ...] = (),
    request_timeout: float = 30.0,
    retries: int = 3,
    segment_bytes: int = 8 * 1024 * 1024,
    concurrency: int = 3,
) -> tuple[int, str]:
    limit = max_bytes or get_limits().youyou_max_bytes
    last_error: Exception | None = None
    for attempt in range(max(1, retries)):
        try:
            return await _download_once(
                url,
                dest,
                detail_url=detail_url,
                transcode=transcode,
                max_bytes=limit,
                transport=transport,
                allow_private=allow_private,
                allow_private_cidrs=allow_private_cidrs,
                request_timeout=request_timeout,
                segment_bytes=segment_bytes,
                concurrency=concurrency,
            )
        except DownloadError as exc:
            last_error = exc
            if exc.permanent:
                raise
        except httpx.HTTPError as exc:
            last_error = DownloadError(f"原片下载失败：{type(exc).__name__}")
            last_error.permanent = False
        if attempt < retries - 1:
            await asyncio.sleep(0.2 * (attempt + 1))
    raise DownloadError(str(last_error or "原片下载失败"))


async def download_with_fallback(
    *,
    original_url: str,
    backup_url: str,
    detail_url: str,
    dest: Path,
    transport: httpx.AsyncBaseTransport | None = None,
) -> DownloadedMedia:
    """先下原片，失败再尝试同编号转码版；返回落盘文件与校验摘要。"""

    limits = get_limits()
    errors: list[str] = []
    candidates: list[tuple[str, bool, str]] = []
    if original_url:
        candidates.append((original_url, False, "原片"))
    if backup_url and backup_url != original_url:
        candidates.append((backup_url, True, "转码版"))
    for url, transcode, version in candidates:
        try:
            size, sha = await download_media_file(
                url,
                dest,
                detail_url=detail_url,
                transcode=transcode,
                max_bytes=limits.youyou_max_bytes,
                transport=transport,
                allow_private=limits.youyou_lan_fetch and is_inner_host(url),
                allow_private_cidrs=limits.youyou_lan_cidrs,
            )
            return DownloadedMedia(path=dest, size=size, sha256=sha, source_version=version)
        except DownloadError as exc:
            errors.append(f"{version}：{exc}")
            logger.warning("柚柚兔%s下载失败：%s", version, exc)
    raise DownloadError("；".join(errors) or "没有可下载的原片地址")


def probe_media_file(path: Path, *, max_duration: float | None = None) -> tuple[float, str]:
    """ffprobe 校验时长并返回 (duration, sha256)。"""

    from modules.teardown.pipeline import VideoMeta, probe_video

    try:
        meta: VideoMeta = probe_video(path)
    except Exception as exc:  # noqa: BLE001
        raise DownloadError(f"下载文件不是可识别的视频：{exc}") from exc
    limit = max_duration if max_duration is not None else get_limits().youyou_max_duration_sec
    if meta.duration_sec < MIN_DURATION_SEC:
        raise DownloadError("视频时长过短，无法拆解")
    if meta.duration_sec > limit:
        raise DownloadError(f"视频时长 {meta.duration_sec:.0f} 秒超过当前上限 {limit:.0f} 秒")
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return float(meta.duration_sec), digest.hexdigest()


# --------------------------------------------------------------------------- #
# 服务
# --------------------------------------------------------------------------- #
class TeardownYouyouService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def _latest_item(self, video_id: str) -> TeardownItem | None:
        return await self.session.scalar(
            select(TeardownItem)
            .where(TeardownItem.yyt_video_id == video_id)
            .order_by(TeardownItem.created_at.desc(), TeardownItem.id.desc())
            .limit(1)
        )

    async def _upsert_page_snapshot(
        self, item: TeardownItem, video_id: str, title: str, fields: dict[str, Any]
    ) -> None:
        existing = await self.session.scalar(
            select(TeardownMetricSnapshot)
            .where(
                TeardownMetricSnapshot.source == "page",
                TeardownMetricSnapshot.batch_id == "",
                TeardownMetricSnapshot.video_id == video_id,
                TeardownMetricSnapshot.source_sheet == "详情页",
                TeardownMetricSnapshot.row_no == 0,
            )
            .order_by(TeardownMetricSnapshot.fetched_at.desc())
            .limit(1)
        )
        metrics = observation_metrics(fields)
        cleaned = {str(k)[:80]: str(v)[:120] for k, v in fields.items() if v is not None}
        if existing is not None:
            existing.title = title[:255]
            existing.fields = cleaned
            existing.metrics = metrics
            existing.contract_digest = snapshot_contract_digest("page", cleaned, metrics)
            existing.fetched_at = utcnow()
            return
        self.session.add(
            TeardownMetricSnapshot(
                source="page",
                batch_id="",
                video_id=video_id,
                title=title[:255],
                period_start="",
                period_end="",
                author_type=0,
                author_id="",
                author_name="",
                row_no=0,
                source_sheet="详情页",
                excluded="",
                contract_digest=snapshot_contract_digest("page", cleaned, metrics),
                fields=cleaned,
                metrics=metrics,
                fetched_at=utcnow(),
                created_by=item.owner_id or "",
            )
        )

    async def create_link_batch(
        self, actor: CurrentUser, payload: TeardownYouyouLinkIn
    ) -> TeardownBatchDetailOut:
        try:
            detail = validate_detail_link(payload.detail_url, detail_video_id(payload.detail_url))
        except ValueError as exc:
            raise BadRequest(str(exc)) from exc
        vid = detail_video_id(detail)
        recent = list(
            await self.session.scalars(
                select(TeardownBatch)
                .where(TeardownBatch.source == "detail")
                .order_by(TeardownBatch.created_at.desc())
                .limit(100)
            )
        )
        for batch in recent:
            plan = batch.plan if isinstance(batch.plan, dict) else {}
            if str(plan.get("detailUrl") or "") == detail and batch.status != "completed":
                return await TeardownMetricsService(self.session).get_batch(batch.id)
        title = (payload.title or f"柚柚兔 {vid}").strip()[:120] or f"柚柚兔 {vid}"
        batch_id = uuid.uuid4().hex
        batch = TeardownBatch(
            id=batch_id,
            name=("柚柚兔 · " + title)[:180],
            source="detail",
            status="pending",
            created_by=actor.id,
            plan={
                "detailUrl": detail,
                "videoId": vid,
                "productId": payload.product_id or "",
            },
            contract_digest=batch_contract_digest(
                {
                    "detailUrl": detail,
                    "videoId": vid,
                    "productId": payload.product_id or "",
                }
            ),
            item_count=1,
        )
        self.session.add(batch)
        self.session.add(
            TeardownBatchItem(
                batch_id=batch_id,
                video_id=vid,
                title=title,
                state="pending",
                item_id="",
                record={
                    "video_id": vid,
                    "source_sheet": "详情页",
                    "fields": {"视频id": vid, "视频名称": title, LINK_HEADER: detail},
                },
            )
        )
        self.session.add(
            TeardownBatchEvent(
                batch_id=batch_id,
                video_id=vid,
                event="detail_link",
                note="单条详情链接建批",
                created_by=actor.id,
            )
        )
        await self.session.commit()
        return await TeardownMetricsService(self.session).get_batch(batch_id)

    async def _batch_item(self, batch_id: str, video_id: str) -> TeardownBatchItem:
        item = await self.session.scalar(
            select(TeardownBatchItem).where(
                TeardownBatchItem.batch_id == batch_id,
                TeardownBatchItem.video_id == video_id,
            )
        )
        if item is None:
            raise NotFound("本批不存在此视频")
        return item

    async def submit_detail(
        self, actor: CurrentUser, payload: TeardownYouyouSubmitIn
    ) -> TeardownYouyouSubmitOut:
        limits = get_limits()
        vid = payload.video_id.strip()
        try:
            detail = validate_detail_link(payload.detail_url, vid)
        except ValueError as exc:
            raise BadRequest(str(exc)) from exc
        observation = payload.observation if isinstance(payload.observation, dict) else {}
        raw_fields = observation.get("fields")
        fields: dict[str, Any] = raw_fields if isinstance(raw_fields, dict) else {}
        title = (
            payload.title.strip() or str(observation.get("title") or "").strip() or f"柚柚兔 {vid}"
        )[:120]
        author = payload.author.strip()[:80]
        media_url = ""
        backup_url = ""
        media_version = "原片"
        try:
            if payload.original_url.strip():
                media_url = validate_media_url(
                    payload.original_url.strip(), detail, transcode=False
                )
                media_version = "原片"
            if payload.backup_url.strip():
                backup_url = validate_media_url(payload.backup_url.strip(), detail, transcode=True)
            if not media_url:
                if backup_url:
                    media_url = backup_url
                    media_version = "转码版"
                else:
                    raise BadRequest("未识别到原片或转码版地址，请刷新详情页重试")
        except ValueError as exc:
            raise BadRequest(str(exc)) from exc
        duration = payload.duration
        if duration is not None and (not math.isfinite(float(duration)) or duration <= 0):
            duration = None
        if duration is not None and float(duration) > limits.youyou_max_duration_sec:
            raise BadRequest(
                f"视频时长 {float(duration):.0f} 秒超过当前上限 "
                f"{limits.youyou_max_duration_sec:.0f} 秒"
            )
        try:
            need_relay = await _need_relay(media_url, detail)
        except DownloadError as exc:
            raise BadRequest(str(exc)) from exc

        existing = await self._latest_item(vid)
        incoming_identity = _media_identity(media_url)
        stored_identity = ""
        if existing is not None and isinstance(existing.source_meta, dict):
            stored_identity = str(existing.source_meta.get("mediaIdentity") or "")
        if (
            existing is not None
            and existing.import_status == "ready"
            and stored_identity
            and incoming_identity
            and stored_identity != incoming_identity
        ):
            existing = None  # 来源标识变化：新条目重下，旧报告保留
        existing_ready = bool(
            existing is not None and existing.import_status == "ready" and existing.storage_key
        )
        if existing is None:
            item = TeardownItem(
                id=uuid.uuid4().hex,
                owner_id=actor.id,
                title=title,
                origin="youyou",
                source_label="柚柚兔详情",
                source_url=detail,
                platform="douyoyo",
                author_name=author,
                source_meta={},
                duration_sec=float(duration or 0.0),
                storage_key="",
                playback_key="",
                playback_status="",
                file_name=f"youyoutou-{vid}.mp4",
                content_type="video/mp4",
                yyt_video_id=vid,
                match_status="manual",
                import_status="pending",
                product_id=payload.product_id or None,
                ownership_kind=(
                    payload.ownership_kind
                    if payload.ownership_kind in ("self", "competitor")
                    else ""
                ),
                competitor_id=(
                    payload.competitor_id
                    if payload.ownership_kind == "competitor" and payload.competitor_id
                    else None
                ),
                cover_seed=f"yy-{uuid.uuid4().hex[:8]}",
            )
            self.session.add(item)
        else:
            item = existing
            if payload.product_id and not item.product_id:
                item.product_id = payload.product_id
            if payload.ownership_kind in ("self", "competitor"):
                item.ownership_kind = payload.ownership_kind
                if payload.ownership_kind == "competitor":
                    item.competitor_id = payload.competitor_id or item.competitor_id
            if not item.title and title:
                item.title = title
            if author and not item.author_name:
                item.author_name = author
            item.yyt_video_id = vid
            item.match_status = "manual"
            await sync_item_feature_video_ids(self.session, {item.id: vid})
        meta = dict(item.source_meta or {}) if isinstance(item.source_meta, dict) else {}
        meta.update(
            {
                "videoId": vid,
                "detailUrl": detail,
                "mediaAddress": _safe_media_address(media_url),
                "mediaIdentity": incoming_identity,
                "mediaVersion": media_version,
                "backupAddress": _safe_media_address(backup_url) if backup_url else "",
                "durationSource": payload.duration_source,
                "capturedAt": payload.captured_at,
                "automaticClicks": payload.switch_clicks,
                "detailSnapshot": {
                    "title": str(observation.get("title") or title)[:120],
                    "published": str(observation.get("published") or "")[:40],
                    "fields": {str(k)[:80]: str(v)[:120] for k, v in fields.items()},
                },
            }
        )
        item.source_meta = meta
        await refresh_item_search_text_from_db(self.session, item)
        if not existing_ready:
            item.import_status = "pending"
            item.import_error = ""
            if duration is not None:
                item.duration_sec = float(duration)
        if fields:
            await self._upsert_page_snapshot(item, vid, title, fields)

        if payload.batch_id.strip():
            batch_id = payload.batch_id.strip()
            batch = await self.session.get(TeardownBatch, batch_id)
            if batch is None:
                raise NotFound("批次不存在")
            batch_item = await self._batch_item(batch.id, vid)
            record = dict(batch_item.record or {}) if isinstance(batch_item.record, dict) else {}
            rec_fields = (
                dict(record.get("fields") or {}) if isinstance(record.get("fields"), dict) else {}
            )
            recorded_link = str(rec_fields.get(LINK_HEADER) or "")
            if recorded_link and recorded_link != detail:
                raise BadRequest("详情链接与批次里的素材不一致")
            if batch_item.report_id and batch_item.state in ("queued", "completed", "reused"):
                await self.session.commit()
                return TeardownYouyouSubmitOut(
                    item_id=batch_item.item_id or item.id,
                    batch_id=batch.id,
                    existing=True,
                    queued=False,
                    message="本批该条已关联报告",
                    title=title,
                )
            if batch_item.state == "claimed":
                if (
                    not payload.lease
                    or batch_item.lease != payload.lease
                    or float(batch_item.after or 0.0) <= time.time()
                ):
                    raise Conflict("领取已过期或租约不匹配，请重新领取")
            elif batch_item.state not in ("pending", "failed"):
                raise BadRequest("当前批次条目状态不能提交")
            batch_item.item_id = item.id
            batch_item.title = title
            rec_fields.update({"视频id": vid, "视频名称": title, LINK_HEADER: detail})
            record["video_id"] = vid
            record["source_sheet"] = "详情页"
            record["fields"] = rec_fields
            batch_item.record = record
            batch_item.error = ""
            batch_plan = batch.plan if isinstance(batch.plan, dict) else {}
            if not batch_plan.get("detailUrl"):
                batch.plan = {**batch_plan, "detailUrl": detail, "videoId": vid}
        else:
            batch_id = uuid.uuid4().hex
            batch = TeardownBatch(
                id=batch_id,
                name=("柚柚兔 · " + title)[:180],
                source="detail",
                status="pending",
                created_by=actor.id,
                plan={
                    "detailUrl": detail,
                    "videoId": vid,
                    "productId": payload.product_id or "",
                },
                contract_digest=batch_contract_digest(
                    {
                        "detailUrl": detail,
                        "videoId": vid,
                        "productId": payload.product_id or "",
                    }
                ),
                item_count=1,
            )
            self.session.add(batch)
            batch_item = TeardownBatchItem(
                batch_id=batch_id,
                video_id=vid,
                title=title,
                state="pending",
                item_id=item.id,
                record={
                    "video_id": vid,
                    "source_sheet": "详情页",
                    "fields": {"视频id": vid, "视频名称": title, LINK_HEADER: detail},
                },
            )
            self.session.add(batch_item)
            self.session.add(
                TeardownBatchEvent(
                    batch_id=batch_id,
                    video_id=vid,
                    event="detail_submit",
                    note="单条详情提交",
                    created_by=actor.id,
                )
            )
        await self.session.commit()
        batches = TeardownBatchesService(self.session)
        if existing_ready:
            await batches.intake_success(batch_id, vid, item.id, actor.id)
            return TeardownYouyouSubmitOut(
                item_id=item.id,
                batch_id=batch_id,
                existing=True,
                queued=True,
                message="已关联已有素材并进入拆解 / 复用",
                title=title,
            )
        if need_relay:
            batch_item.info = {**dict(batch_item.info or {}), "relay": True}
            await self.session.commit()
            return TeardownYouyouSubmitOut(
                item_id=item.id,
                batch_id=batch_id,
                need_relay=True,
                queued=False,
                message="内网原片需要由扩展中转上传",
                title=title,
                max_bytes=limits.youyou_max_bytes,
            )
        batch_item.info = {**dict(batch_item.info or {}), "download": "queued"}
        self.session.add(
            TeardownBatchEvent(
                batch_id=batch_id,
                video_id=vid,
                event="download_queued",
                note="服务端下载原片",
                created_by=actor.id,
            )
        )
        await self.session.commit()
        try:
            await get_queue().enqueue(
                Job(
                    name=DOWNLOAD_JOB_NAME,
                    payload={
                        "itemId": item.id,
                        "batchId": batch_id,
                        "videoId": vid,
                        "detailUrl": detail,
                        "mediaUrl": media_url,
                        "backupUrl": backup_url,
                        "mediaVersion": media_version,
                        "duration": duration,
                        "actorId": actor.id,
                    },
                    max_attempts=1,
                    timeout_sec=1800,
                )
            )
        except Exception as exc:  # noqa: BLE001
            await batches.intake_failure(batch_id, vid, f"下载任务入队失败：{exc}", actor.id)
            raise BadRequest("下载任务入队失败，请稍后重试") from exc
        return TeardownYouyouSubmitOut(
            item_id=item.id,
            batch_id=batch_id,
            queued=True,
            message="已提交服务端下载原片",
            title=title,
            max_bytes=limits.youyou_max_bytes,
        )

    async def attach_relay_video(
        self,
        actor: CurrentUser,
        item_id: str,
        *,
        local_path: Path,
        file_name: str = "",
        video_id: str = "",
        detail_url: str = "",
        batch_id: str = "",
        lease: str = "",
        source_version: str = "原片",
        duration: float | None = None,
    ) -> TeardownYouyouSubmitOut:
        limits = get_limits()
        item = await self.session.get(TeardownItem, item_id)
        if item is None:
            raise NotFound("素材不存在")
        vid = (video_id or item.yyt_video_id or "").strip()
        if not vid:
            raise BadRequest("缺少视频编号")
        if item.yyt_video_id and video_id and video_id.strip() != item.yyt_video_id:
            raise BadRequest("原片与所选素材不匹配")
        if detail_url:
            try:
                detail_url = validate_detail_link(detail_url, vid)
            except ValueError as exc:
                raise BadRequest(str(exc)) from exc
        item_meta = item.source_meta if isinstance(item.source_meta, dict) else {}
        if detail_url and item_meta.get("detailUrl") and item_meta["detailUrl"] != detail_url:
            raise BadRequest("详情链接与素材不匹配")
        if batch_id:
            batch = await self.session.get(TeardownBatch, batch_id)
            if batch is None:
                raise NotFound("批次不存在")
            batch_item = await self._batch_item(batch.id, vid)
            if batch_item.item_id and batch_item.item_id != item.id:
                raise Conflict("批次条目已关联其他素材")
            record = batch_item.record if isinstance(batch_item.record, dict) else {}
            raw_fields = record.get("fields")
            rec_fields = raw_fields if isinstance(raw_fields, dict) else {}
            recorded_link = str(rec_fields.get(LINK_HEADER) or "")
            if recorded_link and detail_url and recorded_link != detail_url:
                raise BadRequest("详情链接与批次里的素材不一致")
            if batch_item.state == "claimed" and (
                not lease
                or batch_item.lease != lease
                or float(batch_item.after or 0.0) <= time.time()
            ):
                raise Conflict("领取已过期或租约不匹配，请重新领取")
        if item.import_status == "ready" and item.storage_key:
            await self.session.commit()
            return TeardownYouyouSubmitOut(
                item_id=item.id,
                batch_id=batch_id,
                existing=True,
                queued=False,
                message="素材已有原片",
                title=item.title,
            )
        try:
            actual_duration, sha = await asyncio.to_thread(probe_media_file, local_path)
        except DownloadError as exc:
            await self._relay_failed(item, batch_id, video_id, str(exc), actor.id)
            raise BadRequest(str(exc)) from exc
        stat_result = await asyncio.to_thread(local_path.stat)
        size = stat_result.st_size
        if size > limits.youyou_max_bytes:
            message = f"原片超过 {limits.youyou_max_bytes // (1024 * 1024)}MB 上限"
            await self._relay_failed(item, batch_id, video_id, message, actor.id)
            raise BadRequest(message)
        analyze_template_id = ""
        if batch_id:
            batch_row = await self.session.get(TeardownBatch, batch_id)
            if batch_row is not None:
                try:
                    batch_template, _ = await TeardownBatchesService(
                        self.session
                    )._resolve_batch_template(batch_row)
                except Exception:  # noqa: BLE001 - 取不到批次模板时回退默认规则
                    batch_template = None
                if batch_template is not None:
                    analyze_template_id = batch_template.id
        service = TeardownService(self.session)
        clean_name = (file_name or f"youyoutou-{vid or item.id}.mp4")[:255]
        await service.backfill_item_source(
            actor,
            item.id,
            local_path=local_path,
            file_name=clean_name,
            title="",
            content_type="video/mp4",
            analyze_template_id=analyze_template_id,
        )
        meta = dict(item.source_meta or {}) if isinstance(item.source_meta, dict) else {}
        meta.update(
            {
                "videoId": vid or meta.get("videoId", ""),
                "detailUrl": detail_url or meta.get("detailUrl", ""),
                "mediaVersion": source_version or "原片",
                "contentSha256": sha,
                "mediaMethod": "插件中转",
                "durationSource": "original_ffprobe",
                "durationSec": round(actual_duration, 2),
            }
        )
        item.source_meta = meta
        item.duration_sec = round(actual_duration, 2)
        item.import_status = "ready"
        item.import_error = ""
        await self.session.commit()
        if batch_id and vid:
            batches = TeardownBatchesService(self.session)
            await batches.intake_success(batch_id, vid, item.id, actor.id)
        return TeardownYouyouSubmitOut(
            item_id=item.id,
            batch_id=batch_id,
            queued=bool(batch_id),
            message="中转原片已入库",
            title=item.title,
        )

    async def _relay_failed(
        self, item: TeardownItem, batch_id: str, video_id: str, error: str, actor_id: str
    ) -> None:
        item.import_error = redact_text(error, 300)
        await self.session.commit()
        if batch_id and (video_id or item.yyt_video_id):
            with contextlib.suppress(NotFound):
                await TeardownBatchesService(self.session).intake_failure(
                    batch_id, video_id or item.yyt_video_id or "", error, actor_id
                )


async def process_youyou_download(session: AsyncSession, payload: dict[str, Any]) -> None:
    """下载 worker 主体：下原片 → 校验 → 入库 → 通知批次进入拆解。"""

    item_id = str(payload.get("itemId") or "").strip()
    batch_id = str(payload.get("batchId") or "").strip()
    video_id = str(payload.get("videoId") or "").strip()
    detail_url = str(payload.get("detailUrl") or "").strip()
    media_url = str(payload.get("mediaUrl") or "").strip()
    backup_url = str(payload.get("backupUrl") or "").strip()
    actor_id = str(payload.get("actorId") or "").strip()
    item = await session.get(TeardownItem, item_id)
    if item is None:
        return
    limits = get_limits()
    batches = TeardownBatchesService(session)
    if batch_id:
        await batches.mark_downloading(batch_id, video_id)

    def fail(message: str) -> None:
        item.import_error = redact_text(message, 300)

    try:
        media_is_transcode = unquote(urlsplit(media_url).path).lower().endswith("_transcode.mp4")
        if validate_media_url(media_url, detail_url, transcode=media_is_transcode) != media_url:
            raise DownloadError("媒体地址无效")
    except ValueError as exc:
        message = str(exc)
        fail(message)
        await session.commit()
        if batch_id:
            await batches.intake_failure(batch_id, video_id, message, actor_id)
        return

    with tempfile.TemporaryDirectory(prefix="teardown-youyou-") as folder:
        dest = Path(folder) / "original.mp4"
        try:
            downloaded = await download_with_fallback(
                original_url="" if media_is_transcode else media_url,
                backup_url=backup_url or (media_url if media_is_transcode else ""),
                detail_url=detail_url,
                dest=dest,
            )
            actual_duration, sha = await asyncio.to_thread(
                probe_media_file,
                dest,
                max_duration=limits.youyou_max_duration_sec,
            )
        except (DownloadError, ValueError, OSError) as exc:
            message = str(exc) or "原片下载失败"
            logger.warning("柚柚兔原片下载失败 item=%s: %s", item_id, message)
            fail(message)
            await session.commit()
            if batch_id:
                await batches.intake_failure(batch_id, video_id, message, actor_id)
            return
        actor = CurrentUser(
            id=actor_id or item.owner_id, name="", roles=(), permissions=frozenset()
        )
        analyze_template_id = ""
        if batch_id:
            batch_row = await session.get(TeardownBatch, batch_id)
            if batch_row is not None:
                try:
                    batch_template, _ = await batches._resolve_batch_template(batch_row)
                except Exception:  # noqa: BLE001 - 取不到批次模板时回退默认规则
                    batch_template = None
                if batch_template is not None:
                    analyze_template_id = batch_template.id
        try:
            service = TeardownService(session)
            await service.backfill_item_source(
                actor,
                item.id,
                local_path=dest,
                file_name=f"youyoutou-{video_id or item.id}.mp4",
                title="",
                content_type="video/mp4",
                analyze_template_id=analyze_template_id,
            )
        except Exception as exc:  # noqa: BLE001
            message = f"原片入库失败：{exc}"
            fail(message)
            await session.commit()
            if batch_id:
                await batches.intake_failure(batch_id, video_id, message, actor_id)
            return
    meta = dict(item.source_meta or {}) if isinstance(item.source_meta, dict) else {}
    meta.update(
        {
            "videoId": video_id or meta.get("videoId", ""),
            "detailUrl": detail_url or meta.get("detailUrl", ""),
            "mediaVersion": downloaded.source_version,
            "contentSha256": sha,
            "mediaMethod": "服务端下载",
            "durationSource": "original_ffprobe",
            "durationSec": round(actual_duration, 2),
        }
    )
    item.source_meta = meta
    item.duration_sec = round(actual_duration, 2)
    item.import_status = "ready"
    item.import_error = ""
    await session.commit()
    if batch_id:
        await batches.intake_success(batch_id, video_id, item.id, actor_id)


def _iso_now() -> str:
    return utcnow().astimezone(UTC).isoformat().replace("+00:00", "Z")


def queued_payload(**kwargs: Any) -> dict[str, Any]:
    return json.loads(json.dumps({**kwargs, "queuedAt": _iso_now()}, ensure_ascii=False))

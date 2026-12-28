"""有米云（有米有数）采集：通过 CDP 读取已登录浏览器 cookie，调用其 GraphQL。

数据流：
- 登录态由本机 CDP Chrome 提供（默认 http://127.0.0.1:9421，环境变量 YOUMI_CDP_URL 可改）；
  从页面 target 调 Network.getAllCookies 取 .youcloud.com 的 cookie 作为请求头。
- 关键词搜索：全局素材搜索 getGlobalMaterialList（keyword），按曝光量降序取前 10。
- 品牌/账号搜索：工作台搜索框联想 ysSearch → 选中账号（Kol）→ 该账号「全局素材」
  getKolGlobalMaterialList（uid），同样按曝光量降序取前 10；按品牌（Brand）走
  getGlobalMaterialList（brandId）。
- 所有列表按 impression_inc_2y（总曝光）从高到低排序后再截取，避免依赖上游 limit。
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import random
import re
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import httpx
import websockets

from core.exceptions import BadRequest
from core.logging import get_logger
from infra import get_storage
from infra.runtime_settings.resolve import get_resolver
from infra.storage.media_url import browser_media_url

logger = get_logger(__name__)

DEFAULT_CDP_URL = "http://127.0.0.1:9421"
GRAPHQL_URL = "https://api.youshu.youcloud.com/graphql"
CONSOLE_ORIGIN = "https://console.youshu.youcloud.com"
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/157.0.0.0 Safari/537.36"
)
#: 采集浏览器真实 UA 的缓存秒数，避免每个 GraphQL 请求都连一次 CDP。
_UA_CACHE_SEC = 300.0
_cached_user_agent: tuple[str, float] = ("", 0.0)
ORDER_EXPOSURE_DESC = "impression_inc_2y_desc"
DATE_WINDOW_DAYS = 179
TOP_N = 10
FETCH_LIMIT = 60
#: 有米云视频（预览缓存 / 素材导入）单文件上限，超限在下载过程中即中止
MAX_VIDEO_BYTES = 500 * 1024 * 1024
#: 封面本地化的大小上限（正常封面远小于此）
MAX_COVER_BYTES = 10 * 1024 * 1024
LOGIN_URL = "https://auth.youcloud.com/login?app_id=youshu"
LOGIN_ATTEMPTS = 3
#: 清旧登录态时保留的功能性 cookie（语言偏好决定登录页文案；清掉会回落英文导致选择器失效）
_KEEP_LOGIN_COOKIES = frozenset({"localeLanguage"})
#: 登录模式切换按钮 / 邮箱页签的文案（中英文页面都可能出现）
_PASSWORD_TAB_RE = "密码登录|password"
_EMAIL_TAB_RE = "邮箱登录|email"
#: 单次搜索的总预算（秒）：前端搜索请求超时要大于它，否则用户只会看到笼统的 axios 超时
SEARCH_BUDGET_SEC = 50.0
#: 搜索时本地化封面的总预算（秒）：超预算的封面直接回退上游原地址，不拖住整个搜索
COVERS_BUDGET_SEC = 8.0

_QUERIES = json.loads(
    (Path(__file__).parent / "youmi_queries.json").read_text(encoding="utf-8")
)

_COMPETITOR_KIND_TO_TYPE = {"账号": "Kol", "品牌": "Brand", "店铺": "Shop", "商品": "Goods"}
_KOL_KEY = "账号"


def _setting(key: str, default: str = "") -> str:
    try:
        value, _source = get_resolver().effective(key, default)
        return (value or "").strip()
    except Exception:  # noqa: BLE001 - 运行时配置不可用时退回默认值
        return default


def cdp_url() -> str:
    env = os.environ.get("YOUMI_CDP_URL")
    if env and env.strip():
        return env.strip().rstrip("/")
    return (_setting("YOUMI_CDP_URL", DEFAULT_CDP_URL) or DEFAULT_CDP_URL).rstrip("/")


def _cdp_client(timeout: float) -> httpx.AsyncClient:
    """CDP 只在 127.0.0.1 回环地址上，绝不能走进程继承的 HTTP_PROXY。

    生产机上 `HTTP_PROXY=http://127.0.0.1:64389` 会把 `http://127.0.0.1:9421`
    也代理掉，探测要等 2~4 秒才拿到 502，状态接口因此从「快照」退化成慢请求；
    关掉环境变量信任后连接失败会立刻返回，status 才能即时可用。
    """
    return httpx.AsyncClient(timeout=timeout, trust_env=False)


@dataclass
class YoumiMaterial:
    external_id: str
    title: str
    duration_sec: float
    author_name: str
    platform: str
    cover_seed: str
    metrics: str
    source_url: str
    video_url: str
    cover_url: str = ""
    #: 按同行/竞品搜索时解析出的竞品名（账号昵称或品牌名）；关键词搜索为空
    competitor_name: str = ""


def _strip_html(value: str) -> str:
    return re.sub(r"<[^>]+>", "", value or "").strip()


def parse_cn_number(value: Any) -> float:
    """把有米云的中文数字（511万 / 82.5万 / 2975）转成数值，用于排序。"""
    text = str(value or "").strip().replace(",", "")
    if not text or text == "-":
        return 0.0
    multiplier = 1.0
    if text.endswith("亿"):
        multiplier, text = 1e8, text[:-1]
    elif text.endswith("万"):
        multiplier, text = 1e4, text[:-1]
    try:
        return float(text) * multiplier
    except ValueError:
        return 0.0


def _date_range() -> tuple[str, str]:
    end = date.today()
    return (end - timedelta(days=DATE_WINDOW_DAYS)).isoformat(), end.isoformat()


async def _read_cookies() -> tuple[bool, list[dict[str, Any]]]:
    """返回 (CDP 是否可达, 浏览器全部 cookie)。"""
    url = cdp_url()
    try:
        async with _cdp_client(4) as client:
            resp = await client.get(url + "/json/list")
            targets = resp.json()
    except Exception as exc:  # noqa: BLE001 - CDP 没起就是 disabled
        logger.debug("有米云 CDP 不可达 url=%s: %s", url, exc)
        return False, []
    pages = [t for t in targets if t.get("type") == "page" and t.get("webSocketDebuggerUrl")]
    preferred = [t for t in pages if "youcloud" in (t.get("url") or "")]
    target = (preferred or pages or [None])[0]
    if target is None:
        return True, []
    try:
        async with websockets.connect(
            target["webSocketDebuggerUrl"], max_size=20_000_000, open_timeout=4
        ) as ws:
            await ws.send(json.dumps({"id": 1, "method": "Network.getAllCookies"}))
            while True:
                msg = json.loads(await asyncio.wait_for(ws.recv(), timeout=6))
                if msg.get("id") == 1:
                    cookies = (msg.get("result") or {}).get("cookies") or []
                    return True, cookies
    except Exception as exc:  # noqa: BLE001
        logger.debug("读取有米云浏览器 cookie 失败: %s", exc)
        return False, []


async def check_status() -> str:
    reachable, cookies = await _read_cookies()
    if not reachable:
        return "disabled"
    yc = [c for c in cookies if "youcloud" in (c.get("domain") or "")]
    if any(c.get("name") == "sessionId" and c.get("value") for c in yc):
        return "connected"
    return "expired"


async def _browser_user_agent() -> str:
    """读取采集浏览器的真实 User-Agent。

    2026-12-17 实测：有米云接口会把会话和 UA 绑定校验。自动登录后浏览器是
    Chrome/158，而这里写死 Chrome/157，同一个 sessionId 用 157 的 UA 请求
    GraphQL 直接返回 05:403005「登录已失效，请重新登录」；换成浏览器真实 UA
    后查询立刻成功。因此优先从浏览器取 UA，取不到再回退常量。
    """
    global _cached_user_agent
    now = asyncio.get_event_loop().time()
    value, cached_at = _cached_user_agent
    if value and now - cached_at < _UA_CACHE_SEC:
        return value
    try:
        async with _cdp_client(3) as client:
            resp = await client.get(cdp_url() + "/json/list")
            targets = resp.json()
        pages = [
            t for t in targets if t.get("type") == "page" and t.get("webSocketDebuggerUrl")
        ]
        preferred = [t for t in pages if "youcloud" in (t.get("url") or "")]
        target = (preferred or pages or [None])[0]
        if target is not None:
            async with websockets.connect(
                target["webSocketDebuggerUrl"], max_size=20_000_000, open_timeout=3
            ) as ws:
                seq = [0]
                ua = str(await _cdp_eval(ws, seq, "navigator.userAgent") or "").strip()
                if ua:
                    _cached_user_agent = (ua, now)
                    return ua
    except Exception as exc:  # noqa: BLE001 - 拿不到 UA 不影响主流程，退回常量
        logger.debug("读取采集浏览器 UA 失败，回退默认 UA: %s", exc)
    return USER_AGENT


async def _gql(
    operation: str, variables: dict[str, Any], *, _retried: bool = False
) -> dict[str, Any]:
    query = _QUERIES.get(operation)
    if not query:
        raise BadRequest("有米云查询模板缺失：" + operation)
    reachable, cookies = await _read_cookies()
    if not reachable:
        raise BadRequest(
            "有米云采集浏览器未启动或无法连接（" + cdp_url() + "），请先启动采集浏览器"
        )
    yc = [c for c in cookies if "youcloud" in (c.get("domain") or "") and c.get("value")]
    if not any(c.get("name") == "sessionId" for c in yc):
        raise BadRequest("有米云登录态已失效，请在采集浏览器重新登录")
    cookie_header = "; ".join(f"{c['name']}={c['value']}" for c in yc)
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json, text/plain, */*",
        "Accept-Language": "zh-CN,zh;q=0.9",
        "Origin": CONSOLE_ORIGIN,
        "Referer": CONSOLE_ORIGIN + "/globalMaterial",
        "User-Agent": await _browser_user_agent(),
        "x-operation-name": operation,
        "Cookie": cookie_header,
    }
    body = {"operationName": operation, "query": query, "variables": variables}
    try:
        async with httpx.AsyncClient(timeout=30) as client:
            resp = await client.post(GRAPHQL_URL, json=body, headers=headers)
    except httpx.TimeoutException as exc:
        raise BadRequest("有米云请求超时，请稍后重试") from exc
    except httpx.HTTPError as exc:
        raise BadRequest("有米云请求失败，请稍后重试") from exc
    if resp.status_code != 200:
        logger.warning("有米云 GraphQL HTTP 异常 op=%s status=%s", operation, resp.status_code)
        raise BadRequest(f"有米云请求失败（{resp.status_code}）")
    payload = resp.json()
    if payload.get("errors"):
        logger.warning(
            "有米云 GraphQL 返回错误 op=%s errors=%s", operation, str(payload["errors"])[:200]
        )
        if not _retried and _has_credentials() and await _force_relogin():
            return await _gql(operation, variables, _retried=True)
        raise BadRequest("有米云接口返回异常，可能登录态已失效，请在采集浏览器重新登录")
    return payload.get("data") or {}


async def _resolve_competitor(query: str, kind: str) -> dict[str, str]:
    """按同行/竞品名称联想，返回选中的账号或品牌（op/参数/作者名）。"""
    want = _COMPETITOR_KIND_TO_TYPE.get(kind or _KOL_KEY)
    if want not in ("Kol", "Brand"):
        raise BadRequest("暂不支持按" + (kind or "该类型") + "搜索，请选择账号或品牌")
    data = await _gql("ysSearch", {"keyword": query})
    groups = data.get("ysSearch") or []
    group = next((g for g in groups if g.get("type") == want), None)
    items = (group or {}).get("list") or []
    if not items:
        raise BadRequest("有米云未找到匹配的" + kind + "：" + query)
    name_key = "nickname" if want == "Kol" else "name"
    id_key = "uid" if want == "Kol" else "id"

    def matches(entry: dict[str, Any]) -> bool:
        info = entry.get("info") or {}
        return str(info.get(name_key) or "").strip() == query.strip()

    chosen = next((e for e in items if matches(e)), items[0])
    info = chosen.get("info") or {}
    ident = str(info.get(id_key) or "").strip()
    name = str(info.get(name_key) or "").strip()
    if not ident:
        raise BadRequest("有米云返回的" + kind + "信息不完整，请换一个名称重试")
    if want == "Kol":
        return {"op": "getKolGlobalMaterialList", "uid": ident, "author": name}
    return {"op": "getGlobalMaterialList", "brandId": ident, "author": name}


async def resolve_competitor_name(query: str, kind: str) -> str:
    """按同行/竞品名称解析出有米云上的准确竞品名（账号昵称或品牌名）。"""
    resolved = await _resolve_competitor(query, kind)
    return str(resolved.get("author") or "").strip()


async def _author_names(materials: list[dict[str, Any]]) -> dict[str, str]:
    uids: set[str] = set()
    for item in materials:
        for uid in (item.get("material") or {}).get("cc_uids") or []:
            if uid:
                uids.add(str(uid))
    if not uids:
        return {}
    try:
        data = await _gql(
            "leafletTalentList", {"ccUid": ",".join(sorted(uids)), "channelId": "105"}
        )
    except Exception as exc:  # noqa: BLE001 - 作者名拿不到不影响列表
        logger.debug("有米云作者名解析失败: %s", exc)
        return {}
    out: dict[str, str] = {}
    for row in data.get("leafletTalentList") or []:
        uid = str(row.get("uid") or "")
        if uid:
            out[uid] = str(row.get("nickname") or "")
    return out


def _metrics_text(material: dict[str, Any]) -> str:
    parts: list[str] = []
    exposure = material.get("impressionInc2yDefinite") or material.get("impression_inc_2y")
    if exposure:
        parts.append(f"曝光 {exposure}")
    social = material.get("socialInfo") or {}
    for key, label in (("like", "点赞"), ("comment", "评论")):
        row = social.get(key) or {}
        value = row.get("valueDefinite") or row.get("value")
        if value and str(value) not in ("0", "null", "None"):
            parts.append(f"{label} {value}")
    return " · ".join(parts)


def _to_material(
    item: dict[str, Any],
    authors: dict[str, str],
    fallback_author: str,
    competitor_name: str = "",
) -> YoumiMaterial | None:
    material = item.get("material") or {}
    ext_id = str(material.get("id") or "").strip()
    if not ext_id:
        return None
    resources = material.get("resource") or []
    video_url = ""
    for res in resources:
        url = str(res.get("url") or "")
        mime = str(res.get("type") or "").lower()
        if url and (mime in ("mp4", "video") or ".mp4" in url.split("?")[0] or "mp4" in url):
            video_url = url
            break
    share = str(material.get("shareUrl") or "")
    if not video_url and resources:
        first_url = str(resources[0].get("url") or "")
        if ".mp4" in first_url or "mp4" in first_url:
            video_url = first_url
    cc_uids = material.get("cc_uids") or []
    author = ""
    if cc_uids:
        author = authors.get(str(cc_uids[0]), "")
    duration = 0.0
    cover_url = ""
    if resources:
        first_res = resources[0]
        duration = float(first_res.get("duration") or 0)
        cover_url = str(first_res.get("poster") or first_res.get("firstFrame") or "")
        if not cover_url:
            res_type = str(first_res.get("type") or "").lower()
            res_url = str(first_res.get("url") or "")
            if res_type in ("jpeg", "jpg", "png", "webp", "image") or any(
                ext in res_url.split("?")[0].lower() for ext in (".jpg", ".jpeg", ".png", ".webp")
            ):
                cover_url = res_url
    if duration <= 0:
        duration = float(material.get("duration") or 0)
    return YoumiMaterial(
        external_id=ext_id,
        title=_strip_html(str(material.get("slogan") or "")) or "有米云素材",
        duration_sec=duration,
        author_name=author or fallback_author or "抖音",
        platform="抖音",
        cover_seed=ext_id,
        metrics=_metrics_text(material),
        source_url=share,
        video_url=video_url,
        cover_url=cover_url,
        competitor_name=competitor_name.strip(),
    )


async def _fetch_list(
    payload: Any,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """按请求模式拉原始列表并返回 (items, 上下文)。"""
    mode = getattr(payload, "mode", "keyword") or "keyword"
    query = (getattr(payload, "query", "") or "").strip()
    kind = getattr(payload, "type", "") or _KOL_KEY
    start_date, end_date = _date_range()
    variables: dict[str, Any] = {
        "startDate": start_date,
        "endDate": end_date,
        "order": ORDER_EXPOSURE_DESC,
        "isExact": False,
        "page": 1,
        "isWord": False,
        "searchField": "all",
        "isSearchAiScene": 0,
        "limit": FETCH_LIMIT,
    }
    context: dict[str, Any] = {"author": "", "competitor": ""}
    category = str(getattr(payload, "category", "") or "").strip()
    if mode == "keyword":
        if not query:
            raise BadRequest("请输入关键词")
        op = "getGlobalMaterialList"
        variables["keyword"] = query
        if category:
            variables["category"] = category
    elif mode == "competitor":
        if not query:
            raise BadRequest("请输入同行/竞品名称")
        resolved = await _resolve_competitor(query, kind)
        op = resolved["op"]
        context["author"] = resolved.get("author", "")
        context["competitor"] = resolved.get("author", "")
        if "uid" in resolved:
            variables["uid"] = resolved["uid"]
        else:
            variables["brandId"] = resolved["brandId"]
    else:
        raise BadRequest("不支持的搜索方式")
    data = await _gql(op, variables)
    listing = data.get("globalMaterialList") or {}
    items = listing.get("data") or []
    context["total"] = listing.get("total") or 0
    return items, context



async def _localize_covers(materials: list[YoumiMaterial]) -> list[str]:
    """把有米云外部封面下载缓存到本地存储，返回同源签名地址（失败保留原地址）。"""
    out = [m.cover_url for m in materials]
    if not any(out):
        return out
    try:
        storage = get_storage()
    except Exception as exc:  # noqa: BLE001
        logger.debug("有米云封面存储不可用: %s", exc)
        return out
    sem = asyncio.Semaphore(5)
    async with httpx.AsyncClient(timeout=15) as client:

        async def one(index: int, material: YoumiMaterial) -> None:
            if not material.cover_url:
                return
            key = f"teardown/youmi-covers/{material.external_id}.jpg"
            try:
                if not await storage.exists(key):
                    async with sem:
                        resp = await client.get(
                            material.cover_url, headers={"User-Agent": USER_AGENT}
                        )
                    if resp.status_code != 200 or not resp.content:
                        return
                    if len(resp.content) > MAX_COVER_BYTES:
                        return
                    await storage.put(key, resp.content, content_type="image/jpeg")
                out[index] = await browser_media_url(
                    key, expires_in=6 * 3600, storage=storage
                )
            except Exception as exc:  # noqa: BLE001 - 封面失败不影响搜索结果
                logger.debug("有米云封面缓存失败 id=%s: %s", material.external_id, exc)

        try:
            await asyncio.wait_for(
                asyncio.gather(*(one(i, m) for i, m in enumerate(materials))),
                timeout=COVERS_BUDGET_SEC,
            )
        except TimeoutError:
            logger.debug(
                "有米云封面缓存超过 %.1fs 预算，未完成的回退原地址", COVERS_BUDGET_SEC
            )
    return out


async def search(payload: Any) -> dict[str, Any]:
    """搜索并按总曝光降序返回前 10 条（每页 10 条，基于上游前 60 条）。

    整次搜索受 SEARCH_BUDGET_SEC 约束（前端超时要大于它）：上游慢时给明确提示，
    不让请求在浏览器侧静默超时。
    """
    try:
        return await asyncio.wait_for(_search(payload), timeout=SEARCH_BUDGET_SEC)
    except TimeoutError as exc:
        raise BadRequest("有米云查询超时，请稍后重试") from exc


async def _search(payload: Any) -> dict[str, Any]:
    items, context = await _fetch_list(payload)
    fallback_author = context.get("author", "")
    # 先按 impression_inc_2y 数值降序（上游数据顺序作为次序稳定）
    indexed = list(enumerate(items))
    indexed.sort(
        key=lambda pair: (
            -parse_cn_number((pair[1].get("material") or {}).get("impression_inc_2y"))
        ),
    )
    sorted_items = [item for _, item in indexed]
    page = max(1, int(getattr(payload, "page", 1) or 1))
    start = (page - 1) * TOP_N
    page_items = sorted_items[start : start + TOP_N]
    authors = await _author_names(page_items)
    results: list[YoumiMaterial] = []
    for item in page_items:
        material = _to_material(
            item,
            authors,
            fallback_author,
            context.get("competitor", ""),
        )
        if material:
            results.append(material)
    total = int(context.get("total") or 0)
    has_more = bool(total > page * TOP_N and len(sorted_items) > page * TOP_N)
    mode = getattr(payload, "mode", "keyword") or "keyword"

    covers = await _localize_covers(results)
    items_out: list[dict[str, Any]] = []
    for index, m in enumerate(results):
        items_out.append(
            {
                "externalId": m.external_id,
                "title": m.title,
                "durationSec": m.duration_sec,
                "authorName": m.author_name,
                "platform": m.platform,
                "coverSeed": m.cover_seed,
                "metrics": m.metrics,
                "sourceUrl": m.source_url,
                "coverUrl": covers[index] if index < len(covers) else m.cover_url,
                "imported": False,
            }
        )
    return {
        "items": items_out,
        "hasMore": has_more,
        "page": page,
        "mode": mode,
    }


async def find_material(payload: Any, external_id: str) -> YoumiMaterial | None:
    """按外部 id 在同样的搜索结果里找回素材详情（导入时用）。"""
    items, context = await _fetch_list(payload)
    target = next(
        (
            it
            for it in items
            if str((it.get("material") or {}).get("id") or "") == external_id
        ),
        None,
    )
    if target is None:
        return None
    authors = await _author_names([target])
    return _to_material(
        target,
        authors,
        context.get("author", ""),
        context.get("competitor", ""),
    )


async def _download_video(url: str) -> bytes:
    async with httpx.AsyncClient(timeout=120, follow_redirects=True) as client:
        resp = await client.get(url, headers={"User-Agent": USER_AGENT, "Referer": CONSOLE_ORIGIN})
        if resp.status_code != 200:
            raise BadRequest(f"下载有米云素材失败（{resp.status_code}）")
        return resp.content


async def fetch_video_bytes(material: YoumiMaterial) -> bytes:
    if not material.video_url:
        raise BadRequest("该素材没有可下载的视频地址")
    try:
        return await _download_video(material.video_url)
    except BadRequest:
        if material.source_url:
            return await _download_video(material.source_url)
        raise


async def download_video_to_path(
    material: YoumiMaterial,
    target: Path,
    *,
    max_bytes: int = MAX_VIDEO_BYTES,
) -> int:
    """流式下载素材视频到本地文件：保留有米云要求的 UA/Referer，边读边写盘。

    先试 video_url，失败（非 200 / 网络错误）再试 source_url；大小超限立即中止并报错，
    不再回退下载。内存占用与文件大小无关。
    """
    urls = [url for url in (material.video_url, material.source_url) if url]
    if not urls:
        raise BadRequest("该素材没有可下载的视频地址")
    headers = {"User-Agent": USER_AGENT, "Referer": CONSOLE_ORIGIN}
    last_error = ""
    for url in urls:
        total = 0
        try:
            async with (
                httpx.AsyncClient(timeout=120, follow_redirects=True) as client,
                client.stream("GET", url, headers=headers) as resp,
            ):
                if resp.status_code != 200:
                    last_error = f"下载有米云素材失败（{resp.status_code}）"
                    continue
                declared = resp.headers.get("content-length")
                if (
                    declared is not None
                    and declared.isdigit()
                    and int(declared) > max_bytes
                ):
                    raise BadRequest(
                        f"该素材视频超过 {max_bytes // (1024 * 1024)}MB 上限"
                    )
                with target.open("wb") as handle:
                    async for chunk in resp.aiter_bytes():
                        if not chunk:
                            continue
                        total += len(chunk)
                        if total > max_bytes:
                            raise BadRequest(
                                f"该素材视频超过 {max_bytes // (1024 * 1024)}MB 上限"
                            )
                        await asyncio.to_thread(handle.write, chunk)
                if total == 0:
                    last_error = "下载有米云素材失败（空文件）"
                    continue
                return total
        except BadRequest:
            raise
        except httpx.HTTPError as exc:
            last_error = f"下载有米云素材失败：{exc}"
            continue
    raise BadRequest((last_error or "下载有米云素材失败")[:300])


async def prepare_preview_url(payload: Any, external_id: str) -> tuple[str, str]:
    """把素材视频流式下载缓存到本地存储（不整段读进内存）并返回同源可播放签名地址。"""
    material = await find_material(payload, external_id)
    if material is None:
        raise BadRequest("有米云未找到该素材")
    if not material.video_url:
        raise BadRequest("该素材没有可播放的视频地址")
    storage = get_storage()
    key = f"teardown/youmi-videos/{material.external_id}.mp4"
    if not await storage.exists(key):
        with tempfile.TemporaryDirectory(prefix="youmi-preview-") as folder:
            target = Path(folder) / "video.mp4"
            await download_video_to_path(material, target)
            await storage.put_file(key, target, "video/mp4")
    url = await browser_media_url(key, expires_in=6 * 3600, storage=storage)
    return url, material.title


def _has_credentials() -> bool:
    return bool(_setting("YOUMI_ACCOUNT") and _setting("YOUMI_PASSWORD"))


def _chrome_path() -> str:
    configured = _setting("YOUMI_CHROME_PATH").strip('"')
    if configured:
        return configured
    if sys.platform != "win32":
        return "google-chrome"
    # 2026-12-17 生产机实测：新版 Chrome 159 从常驻服务拉起后 1 秒内以
    # 0x80000003（内部 CHECK 失败）退出，GPU 开关救不了；Edge 能启动并监听
    # CDP，但页面级 Runtime/Page 命令会 targetCrashed，无法自动登录。生产已
    # 通过 YOUMI_CDP_URL 指向常驻的稳定浏览器（9411），这里只作兜底。
    candidates = [
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    ]
    for path in candidates:
        if Path(path).is_file():
            return path
    return candidates[-1]


def _profile_dir() -> Path:
    default = str(Path(__file__).resolve().parents[3] / "var" / "youmi-chrome-profile")
    return Path(_setting("YOUMI_PROFILE_DIR", default) or default)


def _cdp_port() -> int:
    try:
        port = urlsplit(cdp_url()).port
        if port:
            return int(port)
    except Exception:  # noqa: BLE001
        pass
    return 9421


def _launch_browser() -> bool:
    """CDP 不通时拉起专用浏览器（独立配置目录，复用已保存登录态）。"""
    browser = _chrome_path()
    if not browser or not Path(browser).is_file():
        logger.warning("有米云自动启动失败：未找到浏览器可执行文件 %s", browser)
        return False
    profile = _profile_dir()
    log: Any = None
    try:
        profile.mkdir(parents=True, exist_ok=True)
        args = [
            browser,
            f"--remote-debugging-port={_cdp_port()}",
            "--remote-allow-origins=*",
            f"--user-data-dir={profile}",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-blink-features=AutomationControlled",
            # 生产 2026-12-17 实测：本机 GPU 进程会以 0xC0000005 退出并拖垮
            # 浏览器主进程，禁用硬件加速与软件光栅化后才能稳定存活。
            "--disable-gpu",
            "--disable-software-rasterizer",
            # 崩溃时留下 stderr，避免再次出现「进程秒退但没有任何日志」。
            "--enable-logging=stderr",
            "--v=0",
            "https://console.youshu.youcloud.com/workbench",
        ]
        try:
            log = (profile.parent / "youmi-browser.log").open("ab")
        except OSError:
            log = None
        kwargs: dict[str, Any] = {
            "stdout": log if log is not None else subprocess.DEVNULL,
            "stderr": subprocess.STDOUT if log is not None else subprocess.DEVNULL,
        }
        if sys.platform == "win32":
            # DETACHED_PROCESS | NEW_PROCESS_GROUP
            kwargs["creationflags"] = 0x00000008 | 0x00000200
        subprocess.Popen(args, **kwargs)
        logger.info("有米云采集浏览器已拉起 exe=%s cdp=%s", browser, cdp_url())
        return True
    except Exception as exc:  # noqa: BLE001
        logger.warning("有米云自动启动浏览器失败: %s", exc)
        return False
    finally:
        if log is not None:
            log.close()


async def _cdp_call(
    ws: Any, seq: list[int], method: str, params: dict[str, Any] | None = None
) -> dict[str, Any]:
    seq[0] += 1
    request_id = seq[0]
    await ws.send(json.dumps({"id": request_id, "method": method, "params": params or {}}))
    while True:
        msg = json.loads(await asyncio.wait_for(ws.recv(), timeout=20))
        if msg.get("id") == request_id:
            return msg


async def _cdp_eval(ws: Any, seq: list[int], expression: str) -> Any:
    resp = await _cdp_call(
        ws,
        seq,
        "Runtime.evaluate",
        {"expression": expression, "returnByValue": True, "awaitPromise": True},
    )
    result = (resp.get("result") or {}).get("result") or {}
    return result.get("value")


async def _cdp_send(
    ws: Any, seq: list[int], method: str, params: dict[str, Any] | None = None
) -> None:
    """发送 CDP 命令但不等待回执（WebSocket 保序，用于连续输入事件）。"""
    seq[0] += 1
    await ws.send(json.dumps({"id": seq[0], "method": method, "params": params or {}}))


async def _mouse_move(ws: Any, seq: list[int], x: float, y: float, *, buttons: int = 0) -> None:
    params: dict[str, Any] = {"type": "mouseMoved", "x": round(x, 2), "y": round(y, 2)}
    if buttons:
        params["button"] = "left"
        params["buttons"] = buttons
    await _cdp_send(ws, seq, "Input.dispatchMouseEvent", params)


async def _human_move_to(
    ws: Any, seq: list[int], fx: float, fy: float, tx: float, ty: float
) -> None:
    """带弧线与缓动的鼠标移动。"""
    steps = random.randint(7, 13)
    ctrl_x = (fx + tx) / 2 + random.uniform(-40, 40)
    ctrl_y = (fy + ty) / 2 + random.uniform(-30, 30)
    for i in range(1, steps + 1):
        t = i / steps
        e = t * t * (3 - 2 * t)
        x = (1 - e) ** 2 * fx + 2 * (1 - e) * e * ctrl_x + e**2 * tx
        y = (1 - e) ** 2 * fy + 2 * (1 - e) * e * ctrl_y + e**2 * ty
        await _mouse_move(
            ws, seq, x + random.uniform(-0.8, 0.8), y + random.uniform(-0.8, 0.8)
        )
        await asyncio.sleep(random.uniform(0.008, 0.024))


async def _click_point(ws: Any, seq: list[int], x: float, y: float) -> None:
    await _mouse_move(ws, seq, x + random.uniform(-1.2, 1.2), y + random.uniform(-1.2, 1.2))
    await asyncio.sleep(random.uniform(0.05, 0.12))
    px, py = round(x, 2), round(y, 2)
    await _cdp_send(
        ws,
        seq,
        "Input.dispatchMouseEvent",
        {
            "type": "mousePressed",
            "x": px,
            "y": py,
            "button": "left",
            "buttons": 1,
            "clickCount": 1,
        },
    )
    await asyncio.sleep(random.uniform(0.05, 0.1))
    await _cdp_send(
        ws,
        seq,
        "Input.dispatchMouseEvent",
        {
            "type": "mouseReleased",
            "x": px,
            "y": py,
            "button": "left",
            "buttons": 0,
            "clickCount": 1,
        },
    )
    await asyncio.sleep(0.03)


async def _human_click(ws: Any, seq: list[int], x: float, y: float) -> None:
    await _human_move_to(ws, seq, x - random.uniform(70, 160), y + random.uniform(-55, 55), x, y)
    await asyncio.sleep(random.uniform(0.04, 0.1))
    await _click_point(ws, seq, x, y)


def _key_fields(ch: str) -> tuple[str, str, int]:
    if ch.isdigit():
        return ch, f"Digit{ch}", 48 + int(ch)
    if ch == "@":
        return "@", "Digit2", 50
    if ch == ".":
        return ".", "Period", 190
    if ch.isalpha():
        up = ch.upper()
        return ch, f"Key{up}", ord(up)
    if ch == " ":
        return " ", "Space", 32
    return ch, "", 0


async def _human_type(ws: Any, seq: list[int], text: str) -> None:
    """逐字符派发可信键盘事件输入文本，不打印内容。"""
    for ch in text:
        key, code, vk = _key_fields(ch)
        base: dict[str, Any] = {
            "key": key,
            "code": code,
            "windowsVirtualKeyCode": vk,
            "nativeVirtualKeyCode": vk,
        }
        await _cdp_send(
            ws,
            seq,
            "Input.dispatchKeyEvent",
            {"type": "keyDown", **base, "text": ch, "unmodifiedText": ch},
        )
        await asyncio.sleep(random.uniform(0.02, 0.05))
        await _cdp_send(ws, seq, "Input.dispatchKeyEvent", {"type": "keyUp", **base})
        await asyncio.sleep(random.uniform(0.045, 0.12))
        if random.random() < 0.08:
            await asyncio.sleep(random.uniform(0.15, 0.3))


async def _select_all(ws: Any, seq: list[int]) -> None:
    ctrl: dict[str, Any] = {
        "key": "Control",
        "code": "ControlLeft",
        "windowsVirtualKeyCode": 17,
        "nativeVirtualKeyCode": 17,
    }
    key_a: dict[str, Any] = {
        "key": "a",
        "code": "KeyA",
        "windowsVirtualKeyCode": 65,
        "nativeVirtualKeyCode": 65,
    }
    await _cdp_send(
        ws, seq, "Input.dispatchKeyEvent", {"type": "keyDown", **ctrl, "modifiers": 2}
    )
    await asyncio.sleep(0.03)
    await _cdp_send(
        ws, seq, "Input.dispatchKeyEvent", {"type": "keyDown", **key_a, "modifiers": 2}
    )
    await asyncio.sleep(0.03)
    await _cdp_send(ws, seq, "Input.dispatchKeyEvent", {"type": "keyUp", **key_a, "modifiers": 2})
    await asyncio.sleep(0.03)
    await _cdp_send(ws, seq, "Input.dispatchKeyEvent", {"type": "keyUp", **ctrl})
    await asyncio.sleep(0.04)


_FIELDS_JS = (
    "(() => {"
    " const inputs = Array.from(document.querySelectorAll('input'))"
    ".filter((el) => el.offsetWidth || el.offsetHeight);"
    " const pw = inputs.find((el) => el.type === 'password');"
    " const acct = inputs.find((el) => el.type === 'text'"
    "  && (el.classList.contains('ymc-input__inner')"
    "   || /手机号|邮箱|账号|请输入|phone|email|account/i.test(el.placeholder || '')))"
    "  || inputs.find((el) => el.type === 'text' && !/^\\d{1,4}$/.test((el.value || '').trim()));"
    " if (!pw || !acct) return '';"
    " const c = (el) => { const r = el.getBoundingClientRect();"
    "  return {x: r.x + r.width/2, y: r.y + r.height/2}; };"
    " return JSON.stringify({acct: c(acct), pw: c(pw)});"
    "})()"
)

_AGREE_JS = (
    "(() => {"
    " const boxes = Array.from(document.querySelectorAll('input[type=checkbox]'));"
    " const agree = boxes.find((el) =>"
    "  /协议|agree|agreement|terms|privacy/i.test("
    "   (el.closest('label') || el.parentElement)?.innerText || ''));"
    " if (!agree) return 'none';"
    " if (agree.checked) return 'checked';"
    " const r = agree.getBoundingClientRect();"
    " if (r.width && r.height) {"
    "  return JSON.stringify({x: r.x + r.width/2, y: r.y + r.height/2});"
    " }"
    " const lab = agree.closest('label') || agree.parentElement;"
    " if (!lab) return 'none';"
    " const lr = lab.getBoundingClientRect();"
    " return JSON.stringify({x: lr.x + 10, y: lr.y + lr.height/2});"
    "})()"
)

_AGREE_CHECKED_JS = (
    "(() => { const boxes = Array.from(document.querySelectorAll('input[type=checkbox]'));"
    " const agree = boxes.find((el) =>"
    "  /协议|agree|agreement|terms|privacy/i.test("
    "   (el.closest('label') || el.parentElement)?.innerText || ''));"
    " return !!(agree && agree.checked); })()"
)

_SLIDER_GEOM_JS = (
    "(() => {"
    " const el = document.querySelector('#aliyunCaptcha-sliding-slider');"
    " if (!el || !(el.offsetWidth || el.offsetHeight)) return '';"
    " const body = document.querySelector('#aliyunCaptcha-sliding-body') || el.parentElement;"
    " if (!body) return '';"
    " const r = el.getBoundingClientRect();"
    " const tr = body.getBoundingClientRect();"
    " return JSON.stringify({x: r.x + r.width/2, y: r.y + r.height/2,"
    "  toX: tr.x + tr.width - r.width/2});"
    "})()"
)

_LOGIN_STATE_JS = (
    "(() => {"
    " const body = document.body ? (document.body.innerText || '') : '';"
    " const slider = document.querySelector('#aliyunCaptcha-sliding-slider');"
    " const textEl = document.querySelector('#aliyunCaptcha-sliding-text');"
    " const sliderText = textEl ? (textEl.textContent || '').trim() : '';"
    " return JSON.stringify({"
    "  url: location.href,"
    "  sliderVisible: !!(slider && (slider.offsetWidth || slider.offsetHeight)),"
    "  sliderText,"
    "  failed: /滑块验证不通过|验证失败|请刷新页面重试|请先完成滑块验证"
    "|verification failed|try again|please refresh|complete the verification/i.test(body),"
    "  hasForm: !!document.querySelector('input[type=password]'),"
    "  verifying: /登录中|logging in|signing in/i.test(body)"
    " });"
    "})()"
)


async def _click_text(ws: Any, seq: list[int], selector: str, text: str) -> bool:
    js = (
        "(() => {"
        f" const els = Array.from(document.querySelectorAll({json.dumps(selector)}))"
        ".filter((el) => (el.offsetWidth || el.offsetHeight)"
        f" && (el.textContent || '').trim() === {json.dumps(text)});"
        " const el = els[0]; if (!el) return '';"
        " const r = el.getBoundingClientRect();"
        " return JSON.stringify({x: r.x + r.width/2, y: r.y + r.height/2});"
        "})()"
    )
    val = await _cdp_eval(ws, seq, js)
    if not val:
        return False
    pt = json.loads(str(val))
    await _human_click(ws, seq, pt["x"], pt["y"])
    return True


async def _click_text_match(ws: Any, seq: list[int], selector: str, pattern: str) -> bool:
    """按正则匹配元素文本并真实点击（中英文登录页文案不同，不能写死中文）。"""
    js = (
        "(() => {"
        f" const test = new RegExp({json.dumps(pattern)}, 'i');"
        f" const els = Array.from(document.querySelectorAll({json.dumps(selector)}))"
        ".filter((el) => (el.offsetWidth || el.offsetHeight)"
        " && test.test((el.textContent || '').trim()));"
        " const el = els[0]; if (!el) return '';"
        " const r = el.getBoundingClientRect();"
        " return JSON.stringify({x: r.x + r.width/2, y: r.y + r.height/2});"
        "})()"
    )
    val = await _cdp_eval(ws, seq, js)
    if not val:
        return False
    pt = json.loads(str(val))
    await _human_click(ws, seq, pt["x"], pt["y"])
    return True


async def _wait_login_form(ws: Any, seq: list[int]) -> bool:
    """等待登录页出现密码表单；必要时先切「密码登录」或点「有米有数」。"""
    picked = False
    switched = False
    for _ in range(60):
        st = json.loads(
            str(
                await _cdp_eval(
                    ws,
                    seq,
                    "JSON.stringify({ready: document.readyState,"
                    " form: !!document.querySelector('input[type=password]'),"
                    " items: document.querySelectorAll('.product-list-dialog__list__item')"
                    ".length,"
                    " passwordTab: /密码登录|password/i.test("
                    "  document.body.innerText || '')})",
                )
                or "{}"
            )
        )
        if st.get("form"):
            return True
        if not picked and st.get("ready") == "complete" and int(st.get("items") or 0) >= 2:
            picked = True
            rect = await _cdp_eval(
                ws,
                seq,
                "(() => { const el = Array.from("
                "document.querySelectorAll('.product-list-dialog__list__item'))[1];"
                " if (!el) return ''; const r = el.getBoundingClientRect();"
                " return JSON.stringify({x: r.x + r.width/2, y: r.y + r.height/2}); })()",
            )
            if rect:
                pt = json.loads(str(rect))
                await _click_point(ws, seq, pt["x"], pt["y"])
                await asyncio.sleep(2.0)
                continue
        # 有米云默认停在「微信扫码 / 手机验证码」，密码框尚未挂载；必须先点
        # 「密码登录」，否则 _FIELDS_JS 永远找不到 input[type=password]。
        if not switched and st.get("ready") == "complete" and st.get("passwordTab"):
            switched = await _click_text_match(ws, seq, ".toggle-btn", _PASSWORD_TAB_RE)
            if switched:
                await asyncio.sleep(0.6)
                continue
        await asyncio.sleep(0.35)
    return False


async def _switch_login_mode(ws: Any, seq: list[int], account: str) -> None:
    if await _click_text_match(ws, seq, ".toggle-btn", _PASSWORD_TAB_RE):
        await asyncio.sleep(random.uniform(0.5, 0.9))
    if "@" in account and await _click_text_match(ws, seq, ".tab", _EMAIL_TAB_RE):
        await asyncio.sleep(random.uniform(0.4, 0.8))


async def _fill_credentials(ws: Any, seq: list[int], account: str, password: str) -> bool:
    """真实点击输入框并逐字键入账号密码，再勾选协议。"""
    fields = ""
    for _ in range(14):
        fields = str(await _cdp_eval(ws, seq, _FIELDS_JS) or "")
        if fields:
            break
        await asyncio.sleep(0.35)
    if not fields:
        return False
    pts = json.loads(fields)
    await _human_click(ws, seq, pts["acct"]["x"], pts["acct"]["y"])
    await asyncio.sleep(random.uniform(0.12, 0.25))
    await _select_all(ws, seq)
    await _human_type(ws, seq, account)
    await asyncio.sleep(random.uniform(0.2, 0.45))
    await _human_click(ws, seq, pts["pw"]["x"], pts["pw"]["y"])
    await asyncio.sleep(random.uniform(0.12, 0.25))
    await _select_all(ws, seq)
    await _human_type(ws, seq, password)
    await asyncio.sleep(random.uniform(0.2, 0.4))
    val = await _cdp_eval(ws, seq, _AGREE_JS)
    if val and val not in ("none", "checked"):
        pt = json.loads(str(val))
        await _human_click(ws, seq, pt["x"], pt["y"])
        await asyncio.sleep(0.15)
    if not await _cdp_eval(ws, seq, _AGREE_CHECKED_JS):
        await _cdp_eval(
            ws,
            seq,
            "(() => { const boxes = Array.from(document.querySelectorAll("
            "'input[type=checkbox]'));"
            " const agree = boxes.find((el) =>"
            "  /协议|agree|agreement|terms|privacy/i.test("
            "   (el.closest('label') || el.parentElement)?.innerText || ''));"
            " if (agree && !agree.checked) agree.click(); return true; })()",
        )
    return True


async def _ws_has_session(ws: Any, seq: list[int]) -> bool:
    resp = await _cdp_call(ws, seq, "Network.getAllCookies")
    cookies = (resp.get("result") or {}).get("cookies") or []
    return any(
        c.get("name") == "sessionId"
        and c.get("value")
        and "youcloud" in (c.get("domain") or "")
        for c in cookies
    )


async def _wait_slider_result(ws: Any, seq: list[int], wait_sec: float = 6.0) -> str:
    """松手后等待滑块校验：passed / failed / timeout。"""
    end = asyncio.get_event_loop().time() + wait_sec
    while asyncio.get_event_loop().time() < end:
        st = json.loads(str(await _cdp_eval(ws, seq, _LOGIN_STATE_JS) or "{}"))
        if st.get("failed"):
            return "failed"
        slider_text = str(st.get("sliderText") or "")
        if not st.get("sliderVisible") or re.search(
            r"验证通过|verified|success|通过", slider_text, re.I
        ):
            return "passed"
        await asyncio.sleep(0.12)
    return "timeout"


async def _human_drag_slider(ws: Any, seq: list[int]) -> str:
    """拟人拖动滑块：弧线靠近、缓入缓出、纵向抖动、顶过右墙回正、随机停顿。"""
    geom = ""
    for _ in range(15):
        geom = str(await _cdp_eval(ws, seq, _SLIDER_GEOM_JS) or "")
        if geom:
            break
        await asyncio.sleep(0.3)
    if not geom:
        return "missing"
    g = json.loads(geom)
    sx = g["x"] + random.uniform(-2, 2)
    sy = g["y"] + random.uniform(-2, 2)
    ex = g["toX"]
    fx = sx - random.uniform(120, 240)
    fy = sy + random.uniform(-55, 55)
    await _human_move_to(
        ws, seq, fx - random.uniform(80, 160), fy + random.uniform(-40, 40), fx, fy
    )
    await _human_move_to(ws, seq, fx, fy, sx, sy)
    await asyncio.sleep(random.uniform(0.12, 0.26))
    await _cdp_send(
        ws,
        seq,
        "Input.dispatchMouseEvent",
        {
            "type": "mousePressed",
            "x": round(sx, 2),
            "y": round(sy, 2),
            "button": "left",
            "buttons": 1,
            "clickCount": 1,
        },
    )
    await asyncio.sleep(random.uniform(0.05, 0.11))
    dist = (ex + random.uniform(18, 30)) - sx
    settle = ex + random.uniform(-1.5, 1.5)
    dur = random.uniform(0.8, 1.35)
    pauses = sorted(random.uniform(0.2, 0.8) for _ in range(random.randint(1, 2)))
    paused = [False] * len(pauses)
    elapsed = 0.0
    y = sy
    yv = 0.0
    while elapsed < dur:
        dt = random.uniform(0.006, 0.017)
        if random.random() < 0.07:
            dt += random.uniform(0.012, 0.03)
        elapsed = min(dur, elapsed + dt)
        p = elapsed / dur
        e = 4 * p**3 if p < 0.5 else 1 - ((-2 * p + 2) ** 3) / 2
        x = sx + dist * e + random.uniform(-1.2, 1.2) * (1 - p)
        yv = yv * 0.7 + random.uniform(-0.9, 0.9)
        y = sy + max(-1.7, min(1.7, (y - sy) * 0.8 + yv * 0.35))
        await _mouse_move(ws, seq, x, y, buttons=1)
        await asyncio.sleep(dt)
        for i, at in enumerate(pauses):
            if not paused[i] and p >= at:
                paused[i] = True
                await asyncio.sleep(random.uniform(0.025, 0.065))
    top = sx + dist
    steps = random.randint(4, 7)
    for i in range(1, steps + 1):
        x = top + (settle - top) * i / steps
        await _mouse_move(ws, seq, x, sy + random.uniform(-0.6, 0.6), buttons=1)
        await asyncio.sleep(random.uniform(0.008, 0.02))
    await asyncio.sleep(random.uniform(0.08, 0.17))
    await _cdp_send(
        ws,
        seq,
        "Input.dispatchMouseEvent",
        {
            "type": "mouseReleased",
            "x": round(settle, 2),
            "y": round(sy, 2),
            "button": "left",
            "buttons": 0,
            "clickCount": 1,
        },
    )
    return await _wait_slider_result(ws, seq)


async def _click_login_button(ws: Any, seq: list[int]) -> bool:
    val = await _cdp_eval(
        ws,
        seq,
        "(() => { const els = Array.from(document.querySelectorAll('div, button, span'))"
        ".filter((el) => (el.offsetWidth || el.offsetHeight)"
        " && /^(登录|登 录|log ?in|sign ?in)$/i.test((el.textContent || '').trim())"
        " && el.children.length <= 1);"
        " const el = els[els.length - 1]; if (!el) return '';"
        " const r = el.getBoundingClientRect();"
        " return JSON.stringify({x: r.x + r.width/2, y: r.y + r.height/2}); })()",
    )
    if not val:
        return False
    pt = json.loads(str(val))
    await _human_click(ws, seq, pt["x"], pt["y"])
    return True


async def _finish_login(ws: Any, seq: list[int]) -> bool:
    """滑块通过后等待登录完成；页面未自动提交时点击「登录」。"""
    loop = asyncio.get_event_loop()
    tried = False
    started = loop.time()
    end = started + 15
    while loop.time() < end:
        if await _ws_has_session(ws, seq):
            return True
        st = json.loads(str(await _cdp_eval(ws, seq, _LOGIN_STATE_JS) or "{}"))
        if "console.youshu.youcloud.com" in str(st.get("url") or ""):
            return True
        if st.get("failed"):
            return False
        if (
            not tried
            and st.get("hasForm")
            and not st.get("verifying")
            and loop.time() - started > 1.0
        ):
            tried = True
            await _click_login_button(ws, seq)
        await asyncio.sleep(0.15)
    return False


async def _wait_fresh_document(ws: Any, seq: list[int]) -> None:
    """刷新登录页后等待新文档加载完成（用一次性标记区分旧文档）。"""
    for _ in range(50):
        await asyncio.sleep(0.3)
        raw = await _cdp_eval(
            ws,
            seq,
            "JSON.stringify({mark: typeof window.__ymReload,"
            " ready: document.readyState, url: location.href})",
        )
        try:
            st = json.loads(str(raw or "{}"))
        except ValueError:
            continue
        if (
            st.get("mark") == "undefined"
            and st.get("ready") == "complete"
            and "auth.youcloud.com" in str(st.get("url") or "")
        ):
            return


async def _auto_login() -> bool:
    """打开有米有数登录页，使用配置的账号密码自动登录（拟人输入与滑块拖拽）。"""
    account = _setting("YOUMI_ACCOUNT")
    password = _setting("YOUMI_PASSWORD")
    if not account or not password:
        logger.info("有米云自动登录跳过：未配置账号或密码")
        return False
    target_id = ""
    try:
        async with _cdp_client(15) as client:
            resp = await client.put(cdp_url() + "/json/new?" + LOGIN_URL)
            target = resp.json()
            target_id = str(target.get("id") or "")
            ws_url = str(target.get("webSocketDebuggerUrl") or "")
        if not ws_url:
            return False
        seq = [0]
        async with websockets.connect(ws_url, max_size=20_000_000, open_timeout=10) as ws:
            with contextlib.suppress(Exception):
                await _cdp_call(ws, seq, "Emulation.setFocusEmulationEnabled", {"enabled": True})
            with contextlib.suppress(Exception):
                await _cdp_call(ws, seq, "Page.bringToFront")
            # 先补回中文语言偏好再加载登录页：清旧 cookie 可能连同语言偏好一起清掉，
            # 英文页文案与中文页不同，虽然选择器已兼容双语，仍优先保证页面是中文。
            with contextlib.suppress(Exception):
                await _cdp_call(ws, seq, "Network.enable")
                await _cdp_call(
                    ws,
                    seq,
                    "Network.setCookie",
                    {
                        "name": "localeLanguage",
                        "value": "zh",
                        "domain": ".youcloud.com",
                        "path": "/",
                    },
                )
                await _cdp_call(ws, seq, "Page.navigate", {"url": LOGIN_URL})
                await _wait_fresh_document(ws, seq)
            for attempt in range(1, LOGIN_ATTEMPTS + 1):
                if attempt > 1:
                    with contextlib.suppress(Exception):
                        await _cdp_eval(ws, seq, "window.__ymReload = 1")
                        await _cdp_call(ws, seq, "Page.navigate", {"url": LOGIN_URL})
                    await _wait_fresh_document(ws, seq)
                if not await _wait_login_form(ws, seq):
                    logger.warning("有米云自动登录：第%d次未进入登录页", attempt)
                    continue
                await _switch_login_mode(ws, seq, account)
                if not await _fill_credentials(ws, seq, account, password):
                    logger.warning("有米云自动登录：第%d次未找到账号或密码输入框", attempt)
                    continue
                captcha = await _human_drag_slider(ws, seq)
                if captcha == "missing":
                    logger.warning("有米云自动登录：第%d次未找到滑块", attempt)
                    continue
                if captcha in ("failed", "timeout"):
                    logger.info("有米云自动登录：第%d次滑块未通过（%s），重试", attempt, captcha)
                    continue
                if await _finish_login(ws, seq):
                    logger.info("有米云自动登录成功（第%d次）", attempt)
                    return True
                logger.info("有米云自动登录：第%d次校验未通过，重试", attempt)
            logger.warning("有米云自动登录失败（已重试%d次，可能需要人工验证）", LOGIN_ATTEMPTS)
            return False
    except Exception as exc:  # noqa: BLE001
        logger.warning("有米云自动登录异常: %s", exc, exc_info=True)
        return False
    finally:
        if target_id:
            with contextlib.suppress(Exception):
                async with _cdp_client(5) as client:
                    await client.get(cdp_url() + "/json/close/" + target_id)


async def _clear_youcloud_cookies() -> None:
    """清掉有米云域下旧 cookie，确保登录页显示账号密码表单而不是直接跳工作台。"""
    try:
        async with _cdp_client(8) as client:
            targets = (await client.get(cdp_url() + "/json/list")).json()
        pages = [t for t in targets if t.get("type") == "page" and t.get("webSocketDebuggerUrl")]
        if not pages:
            return
        async with websockets.connect(
            pages[0]["webSocketDebuggerUrl"], max_size=20_000_000, open_timeout=8
        ) as ws:
            seq = [0]
            resp = await _cdp_call(ws, seq, "Network.getAllCookies")
            for cookie in (resp.get("result") or {}).get("cookies") or []:
                if "youcloud" not in (cookie.get("domain") or ""):
                    continue
                if cookie.get("name") in _KEEP_LOGIN_COOKIES:
                    continue
                await _cdp_call(
                    ws,
                    seq,
                    "Network.deleteCookies",
                    {
                        "name": cookie.get("name"),
                        "domain": cookie.get("domain"),
                        "path": cookie.get("path") or "/",
                    },
                )
    except Exception as exc:  # noqa: BLE001
        logger.debug("清理有米云旧 cookie 失败: %s", exc)


async def _force_relogin() -> bool:
    """服务端会话失效时强制自动重登（清旧 cookie + 限频，避免重复触发）。"""
    global _last_login_attempt
    async with _login_lock:
        now = asyncio.get_event_loop().time()
        if now - _last_login_attempt < 20:
            return False
        _last_login_attempt = now
        await _clear_youcloud_cookies()
        return await _auto_login()


_login_lock = asyncio.Lock()
_last_login_attempt = 0.0


async def ensure_session() -> str:
    """保证 CDP 浏览器在线且已登录；浏览器关闭自动拉起，登录态失效自动密码登录。"""
    global _last_login_attempt
    status = await check_status()
    if status == "connected":
        return status
    async with _login_lock:
        status = await check_status()
        if status == "connected":
            return status
        reachable, _cookies = await _read_cookies()
        if not reachable:
            if not _launch_browser():
                return "disabled"
            for _ in range(40):
                await asyncio.sleep(0.5)
                reachable, _cookies = await _read_cookies()
                if reachable:
                    break
            if not reachable:
                return "disabled"
            status = await check_status()
            if status == "connected":
                return status
        if _has_credentials():
            now = asyncio.get_event_loop().time()
            if now - _last_login_attempt >= 20:
                _last_login_attempt = now
                await _auto_login()
        return await check_status()


#: 后台连接任务的重试间隔（秒）。status 前端会轮询，失败后不能每几秒就重新
#: 拉起 / 登录一次；用户点「重新检测」走 force=True 可以立即重试。
SESSION_KICK_INTERVAL_SEC = 60.0
#: 后台连接任务的最长生命周期。拉浏览器 20s + 自动登录最多 3 轮，正常不会
#: 超过 2 分钟；加硬超时防止 CDP/WebSocket 异常时前端永远停在「启动中」。
SESSION_TASK_TIMEOUT_SEC = 180.0
_session_task: asyncio.Task[str] | None = None
_last_session_kick = float("-inf")


async def status_snapshot() -> str:
    """只读当前状态快照：不拉起浏览器、不自动登录，给 status 接口即时返回。"""
    return await check_status()


async def _run_session_task() -> str:
    try:
        return await asyncio.wait_for(
            ensure_session(), timeout=SESSION_TASK_TIMEOUT_SEC
        )
    except TimeoutError:
        logger.warning(
            "有米云后台连接任务超过 %.0fs，强制结束，状态回到快照",
            SESSION_TASK_TIMEOUT_SEC,
        )
        return "disabled"
    except Exception as exc:  # noqa: BLE001
        logger.warning("有米云后台连接任务异常: %s", exc)
        return "disabled"


def _on_session_task_done(task: asyncio.Task[str]) -> None:
    global _session_task
    if _session_task is task:
        _session_task = None
    if task.cancelled():
        return
    exc = task.exception()
    if exc is not None:
        logger.warning("有米云后台连接任务失败: %s", exc)


def session_busy() -> bool:
    """后台连接任务是否还在跑（浏览器拉起 / 自动登录中）。"""
    return _session_task is not None and not _session_task.done()


def kick_session(*, force: bool = False) -> bool:
    """后台单飞地跑 ensure_session()；已有任务在跑或冷却中不重复触发。

    返回是否真的新建了任务。浏览器拉起与自动登录可能耗时几十秒，不能放在
    status 请求里等；这里只把它丢到后台，由前端轮询看结果。
    """
    global _session_task, _last_session_kick
    if session_busy():
        return False
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return False
    now = loop.time()
    if not force and now - _last_session_kick < SESSION_KICK_INTERVAL_SEC:
        return False
    _last_session_kick = now
    task = loop.create_task(_run_session_task())
    _session_task = task
    task.add_done_callback(_on_session_task_done)
    return True

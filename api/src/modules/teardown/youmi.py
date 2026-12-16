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
import json
import os
import re
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import httpx
import websockets

from core.exceptions import BadRequest
from core.logging import get_logger
from infra import get_storage

logger = get_logger(__name__)

DEFAULT_CDP_URL = "http://127.0.0.1:9421"
GRAPHQL_URL = "https://api.youshu.youcloud.com/graphql"
CONSOLE_ORIGIN = "https://console.youshu.youcloud.com"
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/157.0.0.0 Safari/537.36"
)
ORDER_EXPOSURE_DESC = "impression_inc_2y_desc"
DATE_WINDOW_DAYS = 179
TOP_N = 10
FETCH_LIMIT = 60

_QUERIES = json.loads(
    (Path(__file__).parent / "youmi_queries.json").read_text(encoding="utf-8")
)

_COMPETITOR_KIND_TO_TYPE = {"账号": "Kol", "品牌": "Brand", "店铺": "Shop", "商品": "Goods"}
_KOL_KEY = "账号"


def cdp_url() -> str:
    return os.environ.get("YOUMI_CDP_URL", DEFAULT_CDP_URL).rstrip("/")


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
        async with httpx.AsyncClient(timeout=4) as client:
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


async def _gql(operation: str, variables: dict[str, Any]) -> dict[str, Any]:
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
        "User-Agent": USER_AGENT,
        "x-operation-name": operation,
        "Cookie": cookie_header,
    }
    body = {"operationName": operation, "query": query, "variables": variables}
    try:
        async with httpx.AsyncClient(timeout=30) as client:
            resp = await client.post(GRAPHQL_URL, json=body, headers=headers)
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
    item: dict[str, Any], authors: dict[str, str], fallback_author: str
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
    )


async def _fetch_list(
    payload: Any,
) -> tuple[list[dict[str, Any]], dict[str, str]]:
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
    context = {"author": ""}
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
                    await storage.put(key, resp.content, content_type="image/jpeg")
                out[index] = await storage.presigned_download_url(key, expires_in=6 * 3600)
            except Exception as exc:  # noqa: BLE001 - 封面失败不影响搜索结果
                logger.debug("有米云封面缓存失败 id=%s: %s", material.external_id, exc)

        await asyncio.gather(*(one(i, m) for i, m in enumerate(materials)))
    return out


async def search(payload: Any) -> dict[str, Any]:
    """搜索并按总曝光降序返回前 10 条（每页 10 条，基于上游前 60 条）。"""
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
    results: list[dict[str, Any]] = []
    for item in page_items:
        material = _to_material(item, authors, fallback_author)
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
    return _to_material(target, authors, context.get("author", ""))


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


async def prepare_preview_url(payload: Any, external_id: str) -> tuple[str, str]:
    """把素材视频下载缓存到本地存储并返回同源可播放签名地址。"""
    material = await find_material(payload, external_id)
    if material is None:
        raise BadRequest("有米云未找到该素材")
    if not material.video_url:
        raise BadRequest("该素材没有可播放的视频地址")
    storage = get_storage()
    key = f"teardown/youmi-videos/{material.external_id}.mp4"
    if not await storage.exists(key):
        data = await fetch_video_bytes(material)
        if len(data) > 500 * 1024 * 1024:
            raise BadRequest("该素材视频超过 500MB，暂不支持在线预览")
        await storage.put(key, data, content_type="video/mp4")
    url = await storage.presigned_download_url(key, expires_in=6 * 3600)
    return url, material.title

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
import re
import subprocess
import sys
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


def _has_credentials() -> bool:
    return bool(_setting("YOUMI_ACCOUNT") and _setting("YOUMI_PASSWORD"))


def _chrome_path() -> str:
    chrome_default = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
    default = chrome_default if sys.platform == "win32" else "google-chrome"
    return _setting("YOUMI_CHROME_PATH", default).strip('"')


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
    """CDP 不通时拉起专用 Chrome（独立配置目录，复用已保存登录态）。"""
    chrome = _chrome_path()
    if not chrome or not Path(chrome).is_file():
        logger.warning("有米云自动启动失败：未找到 Chrome 可执行文件 %s", chrome)
        return False
    profile = _profile_dir()
    try:
        profile.mkdir(parents=True, exist_ok=True)
        args = [
            chrome,
            f"--remote-debugging-port={_cdp_port()}",
            "--remote-allow-origins=*",
            f"--user-data-dir={profile}",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-blink-features=AutomationControlled",
            "https://console.youshu.youcloud.com/workbench",
        ]
        kwargs: dict[str, Any] = {"stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
        if sys.platform == "win32":
            # DETACHED_PROCESS | NEW_PROCESS_GROUP
            kwargs["creationflags"] = 0x00000008 | 0x00000200
        subprocess.Popen(args, **kwargs)
        return True
    except Exception as exc:  # noqa: BLE001
        logger.warning("有米云自动启动浏览器失败: %s", exc)
        return False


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


async def _click_point(ws: Any, seq: list[int], x: float, y: float) -> None:
    await _cdp_call(
        ws, seq, "Input.dispatchMouseEvent", {"type": "mouseMoved", "x": x, "y": y}
    )
    await asyncio.sleep(0.08)
    await _cdp_call(
        ws,
        seq,
        "Input.dispatchMouseEvent",
        {"type": "mousePressed", "x": x, "y": y, "button": "left", "buttons": 1, "clickCount": 1},
    )
    await asyncio.sleep(0.06)
    await _cdp_call(
        ws,
        seq,
        "Input.dispatchMouseEvent",
        {"type": "mouseReleased", "x": x, "y": y, "button": "left", "buttons": 0, "clickCount": 1},
    )


async def _auto_login() -> bool:
    """打开有米有数登录页，使用配置的账号密码自动登录（支持滑块拖动）。"""
    account = _setting("YOUMI_ACCOUNT")
    password = _setting("YOUMI_PASSWORD")
    if not account or not password:
        logger.info("有米云自动登录跳过：未配置账号或密码")
        return False
    target_id = ""
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            resp = await client.put(
                cdp_url() + "/json/new?https://auth.youcloud.com/login?app_id=youshu"
            )
            target = resp.json()
            target_id = str(target.get("id") or "")
            ws_url = str(target.get("webSocketDebuggerUrl") or "")
        if not ws_url:
            return False
        seq = [0]
        async with websockets.connect(ws_url, max_size=20_000_000, open_timeout=10) as ws:
            for _ in range(30):
                if await _cdp_eval(ws, seq, "document.readyState") == "complete":
                    break
                await asyncio.sleep(0.4)
            has_form = await _cdp_eval(ws, seq, "!!document.querySelector('input[type=password]')")
            if not has_form:
                for _ in range(20):
                    cnt = await _cdp_eval(
                        ws,
                        seq,
                        "document.querySelectorAll('.product-list-dialog__list__item').length",
                    )
                    if cnt and int(cnt) >= 2:
                        break
                    await asyncio.sleep(0.4)
                rect_val = await _cdp_eval(
                    ws,
                    seq,
                    "(() => { const el = Array.from("
                    "document.querySelectorAll('.product-list-dialog__list__item'))[1];"
                    " if (!el) return ''; const r = el.getBoundingClientRect();"
                    " return JSON.stringify({x: r.x + r.width/2, y: r.y + r.height/2}); })()",
                )
                if rect_val:
                    pt = json.loads(str(rect_val))
                    await _click_point(ws, seq, pt["x"], pt["y"])
                    await asyncio.sleep(2.5)
            clicked = await _cdp_eval(
                ws,
                seq,
                "(() => { const els = Array.from(document.querySelectorAll('.toggle-btn'))"
                ".filter((e) => (e.textContent||'').trim() === '密码登录');"
                " if (els.length) { els[0].click(); return true; } return false; })()",
            )
            if clicked:
                await asyncio.sleep(0.8)
            if "@" in account:
                await _cdp_eval(
                    ws,
                    seq,
                    "(() => { const tabs = Array.from(document.querySelectorAll('.tab'))"
                    ".filter((e) => (e.textContent||'').trim() === '邮箱登录');"
                    " if (tabs.length) tabs[0].click(); return true; })()",
                )
                await asyncio.sleep(0.6)
            for _ in range(12):
                if await _cdp_eval(ws, seq, "!!document.querySelector('input[type=password]')"):
                    break
                await asyncio.sleep(0.4)
            fill_js = (
                "(() => {"
                " const setVal = (el, val) => {"
                "   const setter = Object.getOwnPropertyDescriptor("
                "HTMLInputElement.prototype, 'value').set;"
                "   setter.call(el, val);"
                "   el.dispatchEvent(new Event('input', { bubbles: true }));"
                "   el.dispatchEvent(new Event('change', { bubbles: true }));"
                " };"
                " const inputs = Array.from(document.querySelectorAll('input'))"
                ".filter((el) => el.offsetWidth || el.offsetHeight);"
                " const pw = inputs.find((el) => el.type === 'password');"
                " const acct = inputs.find((el) => el.type === 'text'"
                "   && /手机号|邮箱|账号|请输入/.test(el.placeholder || ''));"
                " if (!pw || !acct) return 'missing';"
                f" setVal(acct, {json.dumps(account)});"
                f" setVal(pw, {json.dumps(password)});"
                " const boxes = Array.from(document.querySelectorAll('input[type=checkbox]'))"
                ".filter((el) => el.offsetWidth || el.offsetHeight);"
                " const agree = boxes.find((el) =>"
                "   ((el.closest('label') || el.parentElement)?.innerText || '').includes('协议'));"
                " if (agree && !agree.checked) agree.click();"
                " return 'filled';"
                "})()"
            )
            if await _cdp_eval(ws, seq, fill_js) != "filled":
                logger.warning("有米云自动登录：未找到账号或密码输入框")
                return False
            await asyncio.sleep(0.4)
            login_rect = await _cdp_eval(
                ws,
                seq,
                "(() => { const els = Array.from(document.querySelectorAll('div, button, span'))"
                ".filter((el) => (el.offsetWidth || el.offsetHeight)"
                " && (el.textContent || '').trim() === '登录' && el.children.length <= 1);"
                " const el = els[els.length - 1]; if (!el) return '';"
                " const r = el.getBoundingClientRect();"
                " return JSON.stringify({x: r.x + r.width/2, y: r.y + r.height/2}); })()",
            )
            login_pt = json.loads(str(login_rect)) if login_rect else None
            if login_pt:
                await _click_point(ws, seq, login_pt["x"], login_pt["y"])
            await asyncio.sleep(1.5)
            for _ in range(2):
                slider_val = await _cdp_eval(
                    ws,
                    seq,
                    "(() => { const el = document.querySelector('.aliyunCaptcha-sliding-slider');"
                    " if (!el || !(el.offsetWidth || el.offsetHeight)) return '';"
                    " const track = el.closest('[class*=track]') || el.parentElement;"
                    " if (!track) return ''; const r = el.getBoundingClientRect();"
                    " const tr = track.getBoundingClientRect();"
                    " return JSON.stringify({x: r.x + r.width/2, y: r.y + r.height/2,"
                    " toX: tr.x + tr.width - 4}); })()",
                )
                if not slider_val:
                    break
                sp = json.loads(str(slider_val))
                await _cdp_call(
                    ws, seq, "Input.dispatchMouseEvent",
                    {"type": "mouseMoved", "x": sp["x"], "y": sp["y"]},
                )
                await _cdp_call(
                    ws, seq, "Input.dispatchMouseEvent",
                    {
                        "type": "mousePressed", "x": sp["x"], "y": sp["y"],
                        "button": "left", "buttons": 1, "clickCount": 1,
                    },
                )
                steps = 12
                for step in range(1, steps + 1):
                    nx = sp["x"] + (sp["toX"] - sp["x"]) * step / steps
                    await _cdp_call(
                        ws, seq, "Input.dispatchMouseEvent",
                        {
                            "type": "mouseMoved", "x": nx, "y": sp["y"],
                            "button": "left", "buttons": 1,
                        },
                    )
                    await asyncio.sleep(0.03)
                await _cdp_call(
                    ws, seq, "Input.dispatchMouseEvent",
                    {
                        "type": "mouseReleased", "x": sp["toX"], "y": sp["y"],
                        "button": "left", "buttons": 0, "clickCount": 1,
                    },
                )
                await asyncio.sleep(2)
                still = await _cdp_eval(ws, seq, "!!document.querySelector('input[type=password]')")
                if still and login_pt:
                    await _click_point(ws, seq, login_pt["x"], login_pt["y"])
                    await asyncio.sleep(1.5)
            for _ in range(25):
                cookies_resp = await _cdp_call(ws, seq, "Network.getAllCookies")
                cookies = (cookies_resp.get("result") or {}).get("cookies") or []
                if any(
                    c.get("name") == "sessionId"
                    and c.get("value")
                    and "youcloud" in (c.get("domain") or "")
                    for c in cookies
                ):
                    return True
                if "console.youshu.youcloud.com" in str(await _cdp_eval(ws, seq, "location.href")):
                    return True
                await asyncio.sleep(0.6)
            logger.warning("有米云自动登录超时（可能需要人工验证）")
            return False
    except Exception as exc:  # noqa: BLE001
        logger.warning("有米云自动登录异常: %s", exc)
        return False
    finally:
        if target_id:
            with contextlib.suppress(Exception):
                async with httpx.AsyncClient(timeout=5) as client:
                    await client.get(cdp_url() + "/json/close/" + target_id)


async def _clear_youcloud_cookies() -> None:
    """清掉有米云域下旧 cookie，确保登录页显示账号密码表单而不是直接跳工作台。"""
    try:
        async with httpx.AsyncClient(timeout=8) as client:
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

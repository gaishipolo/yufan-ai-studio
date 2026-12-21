"""LibTV 登录态检测与自动登录（二维码 / 手机号验证码）。

- 登录态判据：浏览器里的 `usertoken` cookie（与 vendor 的 loginHeaders 同源）。
- 二维码：点开登录弹窗 → 微信一键登录 → 对二维码元素截图 → 发飞书图片 → 轮询登录态。
- 手机号：填手机号 → 点获取验证码 → 发飞书链接（一次性 token）→ 用户填码 →
  回填页面并点登录 → 轮询登录态。
- 每账号登录方式与手机号来自运行时配置：`LIBTV_<端口>_LOGIN_MODE`（qr|sms）/
  `LIBTV_<端口>_PHONE`，在运维页修改。
- 触发：周期任务 `model_driver.libtv.login`（5 分钟）+ 任务遇到登录失效时
  `schedule_login()` 兜底。同一浏览器同时只跑一个登录流程。
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import json
import re
import secrets
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlsplit

import httpx

from core.config import get_settings
from core.logging import get_logger
from core.scheduler import periodic
from infra.runtime_settings.resolve import get_resolver
from modules.model_driver.libtv import feishu

logger = get_logger(__name__)

_USERTOKEN = "usertoken"
_LOGIN_MODAL_HINT = "手机号登录"
_SMS_CODE_RE = re.compile(r"\d{4,8}")
_QR_WAIT_SEC = 300.0
_SMS_WAIT_SEC = 600.0
_POLL_INTERVAL_SEC = 3.0


def _cfg(key: str, default: str = "") -> str:
    return get_resolver().effective(key, default)[0].strip()


def _port(browser_url: str) -> int:
    try:
        return int(urlsplit(browser_url).port or 9411)
    except ValueError:
        return 9411


@dataclass
class _PendingSms:
    account: str
    code: str = ""
    event: asyncio.Event = field(default_factory=asyncio.Event)
    expires: float = 0.0


_pending_sms: dict[str, _PendingSms] = {}
_active: dict[str, asyncio.Task[None]] = {}


class _Cdp:
    """极简 CDP 页面会话（只用到 Runtime.evaluate / Storage.getCookies / 截图）。"""

    def __init__(self, ws: Any) -> None:
        self._ws = ws
        self._seq = 0

    async def call(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        self._seq += 1
        await self._ws.send(json.dumps({"id": self._seq, "method": method, "params": params or {}}))
        while True:
            msg = json.loads(await asyncio.wait_for(self._ws.recv(), timeout=20))
            if msg.get("id") == self._seq:
                return msg

    async def eval(self, expression: str) -> Any:
        resp = await self.call(
            "Runtime.evaluate", {"expression": expression, "returnByValue": True}
        )
        return resp.get("result", {}).get("result", {}).get("value")


@asynccontextmanager
async def _page(browser_url: str) -> AsyncIterator[_Cdp]:
    import websockets

    async with httpx.AsyncClient(timeout=8.0) as client:
        resp = await client.get(browser_url.rstrip("/") + "/json/list")
    targets = [
        t for t in resp.json() if t.get("type") == "page" and t.get("webSocketDebuggerUrl")
    ]
    if not targets:
        raise RuntimeError(f"浏览器 {browser_url} 没有可用页面")
    async with websockets.connect(targets[0]["webSocketDebuggerUrl"], max_size=30_000_000) as ws:
        yield _Cdp(ws)


#: 与 vendor loginHeaders 同口径：站点已从 liblib.tv 迁到 libtv.com，两个域的 usertoken 都认。
_TOKEN_DOMAINS = {
    "www.liblib.tv",
    ".liblib.tv",
    "liblib.tv",
    "www.libtv.com",
    ".www.libtv.com",
    ".libtv.com",
    "libtv.com",
}


def _cookie_token(cookies: list[dict[str, Any]]) -> str | None:
    now = time.time()
    for cookie in cookies:
        if cookie.get("name") != _USERTOKEN:
            continue
        if str(cookie.get("domain") or "") not in _TOKEN_DOMAINS:
            continue
        expires = float(cookie.get("expires") or 0)
        if expires and expires <= now:
            continue
        value = str(cookie.get("value") or "")
        if value:
            return value
    return None


async def read_login_token(browser_url: str) -> str | None:
    """读取浏览器里的 usertoken；浏览器不可达时抛异常，未登录返回 None。"""
    async with _page(browser_url) as page:
        resp = await page.call("Storage.getCookies")
        cookies = resp.get("result", {}).get("cookies", [])
        return _cookie_token(cookies)


async def _reset_home(page: _Cdp) -> None:
    """重新打开首页，清掉可能残留的弹窗/过期二维码遮罩状态。"""
    await page.eval("(() => { location.href = 'https://www.libtv.com/'; return true; })()")
    ready_js = (
        "(() => document.readyState === 'complete' && (document.body.innerText||'').includes("
        + json.dumps("注册/登录")
        + "))()"
    )
    for _ in range(30):
        await asyncio.sleep(0.5)
        try:
            if await page.eval(ready_js):
                await asyncio.sleep(1.5)
                return
        except Exception:  # noqa: BLE001 - 导航过渡期页面上下文会短暂断开
            continue


async def _open_login_modal(page: _Cdp) -> bool:
    for _ in range(10):
        has = await page.eval(
            "(() => /手机号登录|微信一键登录|团队邮箱登录/.test(document.body.innerText||''))()"
        )
        if has:
            return True
        await page.eval(
            "(() => { const els = Array.from(document.querySelectorAll('button, a')).filter("
            "e => (e.innerText||'').trim() === '注册/登录'); if (!els.length) return false; "
            "els[els.length-1].click(); return true; })()"
        )
        await asyncio.sleep(1.2)
    return False


async def _click_text(page: _Cdp, text: str) -> bool:
    expr = (
        "(() => { const t = " + json.dumps(text) + "; const els = Array.from("
        "document.querySelectorAll('button, a, div, span, p')).filter(e => "
        "(e.innerText||'').trim() === t); if (!els.length) return false; "
        "els[els.length-1].click(); return true; })()"
    )
    return bool(await page.eval(expr))


async def _click_button_contains(page: _Cdp, keyword: str) -> bool:
    expr = (
        "(() => { const k = " + json.dumps(keyword) + "; const els = Array.from("
        "document.querySelectorAll('button')).filter(e => "
        "(e.innerText||'').replace(/\\s+/g,'').includes(k)); if (!els.length) return false; "
        "els[els.length-1].click(); return true; })()"
    )
    return bool(await page.eval(expr))


async def _set_input(page: _Cdp, placeholder: str, value: str) -> bool:
    expr = (
        "(() => { const ph = "
        + json.dumps(placeholder)
        + "; const val = "
        + json.dumps(value)
        + "; const el = Array.from(document.querySelectorAll('input')).find("
        "i => i.placeholder === ph); if (!el) return false; const setter = "
        "Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set; "
        "el.focus(); setter.call(el, val); "
        "el.dispatchEvent(new Event('input', {bubbles: true})); "
        "el.dispatchEvent(new Event('change', {bubbles: true})); "
        "return el.value === val; })()"
    )
    return bool(await page.eval(expr))


async def _wait_input(page: _Cdp, placeholder: str, seconds: float = 10.0) -> bool:
    expr = (
        "(() => Boolean(Array.from(document.querySelectorAll('input')).find(i => "
        "i.placeholder === " + json.dumps(placeholder) + ")))()"
    )
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if await page.eval(expr):
            return True
        await asyncio.sleep(0.4)
    return False


async def _error_text(page: _Cdp) -> str:
    value = await page.eval(
        "(() => { const el = document.querySelector('[class*=_error]');"
        " return el ? (el.innerText||'').trim().slice(0, 120) : ''; })()"
    )
    return str(value or "")


async def _poll_token(page: _Cdp, seconds: float) -> str | None:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        resp = await page.call("Storage.getCookies")
        cookies = resp.get("result", {}).get("cookies", [])
        token = _cookie_token(cookies)
        if token:
            return token
        await asyncio.sleep(_POLL_INTERVAL_SEC)
    return None


def _canvas_now(browser_url: str) -> str:
    """浏览器当前是否开着画布页（同步读 CDP /json/list，失败视为没有）。"""
    from modules.model_driver.libtv.executor import canvas_project_id

    try:
        return canvas_project_id(browser_url)
    except Exception:  # noqa: BLE001 - 浏览器不可达/无画布都按「没有画布」处理
        return ""


_CANVAS_CLICK_JS = (
    "(() => {"
    " if (location.pathname.startsWith('/canvas')) return 'canvas';"
    " const texts = ['新建画布创作', '新建画布'];"
    " const visible = e => e && e.getClientRects().length > 0;"
    " let el = Array.from(document.querySelectorAll('button, a, [role=\"button\"]'))"
    "   .filter(e => visible(e) && texts.includes((e.innerText || '').trim())).pop();"
    " if (!el) {"
    "   el = Array.from(document.querySelectorAll('*')).find(e =>"
    "     (!e.children || e.children.length === 0) && visible(e)"
    "     && texts.includes((e.innerText || '').trim()));"
    " }"
    " if (!el) return '';"
    " const r = el.getBoundingClientRect();"
    " return JSON.stringify({x: r.x + r.width / 2, y: r.y + r.height / 2});"
    "})()"
)


async def _open_canvas(page: _Cdp, browser_url: str) -> bool:
    """登录后在浏览器里打开一个画布页（当前无画布时才操作）。

    站点首页的「新建画布创作」会创建/打开画布（可能是同一标签跳转，也可能是新标签），
    所以统一以 CDP /json/list 里是否出现 /canvas?...projectId=... 为准。
    """
    if await asyncio.to_thread(_canvas_now, browser_url):
        return True
    await page.eval("(() => { location.href = 'https://www.libtv.com/'; return true; })()")
    ready = False
    for _ in range(40):
        await asyncio.sleep(0.5)
        try:
            if await page.eval("document.readyState === 'complete'"):
                ready = True
                break
        except Exception:  # noqa: BLE001 - 导航过渡期页面上下文会短暂断开
            continue
    if not ready:
        return False
    # 页面 complete 后 React 仍需一点时间挂事件；太早点按钮会「点了没反应」
    await asyncio.sleep(3.0)
    for _attempt in range(4):
        if await asyncio.to_thread(_canvas_now, browser_url):
            return True
        try:
            action = await page.eval(_CANVAS_CLICK_JS)
        except Exception:  # noqa: BLE001
            action = ""
        if action == "canvas":
            await asyncio.sleep(1.0)
            continue
        if isinstance(action, str) and action.startswith("{"):
            try:
                pos = json.loads(action)
                x, y = float(pos["x"]), float(pos["y"])
            except (ValueError, KeyError, TypeError):
                await asyncio.sleep(1.0)
                continue
            # 必须发 CDP 真实鼠标事件：element.click() 不是可信手势，站点的「新建画布」不会响应
            await page.call(
                "Input.dispatchMouseEvent",
                {"type": "mousePressed", "x": x, "y": y, "button": "left", "clickCount": 1},
            )
            await page.call(
                "Input.dispatchMouseEvent",
                {"type": "mouseReleased", "x": x, "y": y, "button": "left", "clickCount": 1},
            )
            for _ in range(10):
                await asyncio.sleep(0.5)
                if await asyncio.to_thread(_canvas_now, browser_url):
                    return True
        await asyncio.sleep(1.0)
    return False


async def ensure_canvas(browser_url: str) -> bool:
    """确保该账号浏览器里有一个画布页；已有则不动，没有则自动点开一个。"""
    url = (browser_url or "").strip().rstrip("/")
    if not url:
        return False
    if await asyncio.to_thread(_canvas_now, url):
        return True
    try:
        async with _page(url) as page:
            opened = await _open_canvas(page, url)
    except Exception as exc:  # noqa: BLE001 - 画布打不开不能把登录流程判死
        logger.warning("LibTV 自动打开画布失败 %s：%s", url, exc)
        return False
    if opened:
        logger.info("LibTV 已自动打开画布 %s", url)
    else:
        logger.warning("LibTV 登录成功但未找到「新建画布创作」/画布页未出现 %s", url)
    return opened


def _base_url() -> str:
    origins = get_settings().cors_origins or []
    origin = str(origins[0]).rstrip("/") if origins else "http://127.0.0.1:8080"
    prefix = str(get_settings().api_prefix).rstrip("/")
    return f"{origin}{prefix}"


async def _qr_flow(browser_url: str, port: int) -> None:
    async with _page(browser_url) as page:
        await _reset_home(page)
        if not await _open_login_modal(page):
            raise RuntimeError("未找到 LibTV 登录入口（注册/登录按钮）")
        await _click_text(page, "微信一键登录")
        rect = ""
        for _ in range(40):
            rect = str(
                await page.eval(
                    "(() => { const img = Array.from(document.querySelectorAll('img')).find("
                    "i => (i.src||'').includes('showqrcode') || /qr/i.test(i.className||''));"
                    " if (!img || !img.complete || !img.naturalWidth) return '';"
                    " const r = img.getBoundingClientRect();"
                    " if (!r.width || !r.height) return '';"
                    " const top = document.elementFromPoint(r.x + r.width/2, r.y + r.height/2);"
                    " if (top !== img) return '';"
                    " return JSON.stringify({x: r.x, y: r.y, w: r.width, h: r.height}); })()"
                )
                or ""
            )
            if rect:
                break
            await asyncio.sleep(0.5)
        if not rect:
            err = await _error_text(page)
            raise RuntimeError(f"未出现登录二维码{f'（{err}）' if err else ''}")
        box = json.loads(rect)
        # 图片已 complete 再截；前一帧后稍等一下避免截到刚切换的旧图
        await asyncio.sleep(0.3)
        shot = await page.call(
            "Page.captureScreenshot",
            {
                "format": "png",
                "clip": {
                    "x": max(0.0, float(box["x"]) - 12),
                    "y": max(0.0, float(box["y"]) - 12),
                    "width": float(box["w"]) + 24,
                    "height": float(box["h"]) + 24,
                    "scale": 2,
                },
            },
        )
        data = shot.get("result", {}).get("data")
        if not data:
            raise RuntimeError("二维码截图失败")
        png = base64.b64decode(data)
        caption = f"LibTV 账号 {port} 登录二维码，请用微信扫码（约 5 分钟内有效）"
        await feishu.send_image(png, caption=caption)
        token = await _poll_token(page, _QR_WAIT_SEC)
        if token:
            canvas_ok = False
            try:
                canvas_ok = await _open_canvas(page, browser_url)
            except Exception as exc:  # noqa: BLE001 - 画布失败不影响登录成功结论
                logger.warning("LibTV 登录后打开画布失败 %s：%s", browser_url, exc)
            tail = (
                "，已自动打开画布"
                if canvas_ok
                else "（登录成功但画布未自动打开，请在该浏览器里手动打开一个画布页）"
            )
            await feishu.send_text(f"LibTV 账号 {port} 登录成功{tail}")
        else:
            await feishu.send_text(f"LibTV 账号 {port} 登录二维码超时未扫码，稍后会再次检测并重发")


async def _sms_flow(browser_url: str, port: int, phone: str) -> None:
    async with _page(browser_url) as page:
        await _reset_home(page)
        if not await _open_login_modal(page):
            raise RuntimeError("未找到 LibTV 登录入口（注册/登录按钮）")
        await _click_text(page, "手机号登录")
        if not await _wait_input(page, "请输入手机号"):
            raise RuntimeError("手机号登录表单未出现")
        if not await _set_input(page, "请输入手机号", phone):
            raise RuntimeError("手机号填写失败")
        await asyncio.sleep(0.3)
        if not await _click_button_contains(page, "获取验证码"):
            raise RuntimeError("未找到「获取验证码」按钮")
        await asyncio.sleep(2.0)
        err = await _error_text(page)
        if err:
            raise RuntimeError(f"发送验证码失败：{err}")
        token = secrets.token_urlsafe(18)
        pending = _PendingSms(account=str(port), expires=time.time() + _SMS_WAIT_SEC)
        _pending_sms[token] = pending
        link = f"{_base_url()}/model-driver/libtv/login/code/{token}"
        minutes = int(_SMS_WAIT_SEC // 60)
        await feishu.send_text(
            f"LibTV 账号 {port}（{phone}）需要短信验证码，"
            f"请在 {minutes} 分钟内点链接填入：{link}"
        )
        try:
            await asyncio.wait_for(pending.event.wait(), timeout=_SMS_WAIT_SEC)
        except TimeoutError as exc:
            raise RuntimeError("等待验证码超时") from exc
        finally:
            _pending_sms.pop(token, None)
        code = pending.code
        if not await _set_input(page, "请输入验证码", code):
            raise RuntimeError("验证码填写失败")
        await asyncio.sleep(0.3)
        if not await _click_button_contains(page, "登录/注册"):
            raise RuntimeError("未找到「登录 / 注册」按钮")
        await asyncio.sleep(1.5)
        err = await _error_text(page)
        if err:
            raise RuntimeError(f"登录失败：{err}")
        logged = await _poll_token(page, 60.0)
        if logged:
            canvas_ok = False
            try:
                canvas_ok = await _open_canvas(page, browser_url)
            except Exception as exc:  # noqa: BLE001 - 画布失败不影响登录成功结论
                logger.warning("LibTV 登录后打开画布失败 %s：%s", browser_url, exc)
            tail = (
                "，已自动打开画布"
                if canvas_ok
                else "（登录成功但画布未自动打开，请在该浏览器里手动打开一个画布页）"
            )
            await feishu.send_text(f"LibTV 账号 {port} 登录成功{tail}")
        else:
            raise RuntimeError("提交验证码后未检测到登录态")


async def _login_flow(browser_url: str) -> None:
    port = _port(browser_url)
    mode = (_cfg(f"BROWSER_{port}_LOGIN_MODE", "qr") or "qr").lower()
    phone = _cfg(f"BROWSER_{port}_PHONE")
    try:
        if mode == "sms":
            if not phone:
                raise RuntimeError(f"账号 {port} 选择短信登录但未配置 BROWSER_{port}_PHONE")
            await _sms_flow(browser_url, port, phone)
        else:
            await _qr_flow(browser_url, port)
    except Exception as exc:  # noqa: BLE001 - 自动登录失败要回报给运维，不拖垮调用方
        logger.warning("LibTV 自动登录失败 %s：%s", browser_url, exc)
        with contextlib.suppress(Exception):
            await feishu.send_text(f"LibTV 账号 {port} 自动登录失败：{exc}")
    finally:
        _active.pop(browser_url, None)


def auto_login_enabled(port: int) -> bool:
    """账号级自动登录开关（运维页布尔项，默认关闭，避免未登录时每 5 分钟发飞书）。"""
    return _cfg(f"BROWSER_{port}_AUTO_LOGIN", "false").lower() in {"1", "true", "yes", "on"}


async def ensure_login(browser_url: str, *, force: bool = False) -> bool:
    """确保账号已登录；未登录时异步拉起登录流程。返回「当前是否已登录」。"""
    url = (browser_url or "").strip().rstrip("/")
    if not url:
        return False
    if not auto_login_enabled(_port(url)):
        return False
    task = _active.get(url)
    if task is not None and not task.done():
        return False
    if not force:
        try:
            if await read_login_token(url):
                # 已登录但浏览器里没有画布页（如浏览器重启后只恢复首页）也自动补开一个
                if not await asyncio.to_thread(_canvas_now, url):
                    try:
                        await ensure_canvas(url)
                    except Exception as exc:  # noqa: BLE001 - 补画布失败不影响「已登录」结论
                        logger.warning("LibTV 已登录但自动打开画布失败 %s：%s", url, exc)
                return True
        except Exception as exc:  # noqa: BLE001 - 浏览器不可达时不能当未登录去点登录页
            logger.warning("LibTV 登录态检测失败 %s：%s", url, exc)
            return False
    _active[url] = asyncio.create_task(_login_flow(url))
    return False


def schedule_login(browser_url: str) -> None:
    """任务侧兜底入口（同步）：检测发现登录失效时在后台拉起登录流程。"""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return
    with contextlib.suppress(RuntimeError):
        asyncio.create_task(ensure_login(browser_url, force=True))


async def check_all(*, force: bool = False) -> None:
    from modules.model_driver.libtv.executor import account_urls

    for url in account_urls():
        with contextlib.suppress(Exception):
            await ensure_login(url, force=force)


def pending_account(token: str) -> str | None:
    pending = _pending_sms.get(token)
    if pending is None or time.time() > pending.expires:
        return None
    return pending.account


async def submit_code(token: str, code: str) -> tuple[bool, str]:
    if not _SMS_CODE_RE.fullmatch(code.strip()):
        return False, "验证码应为 4-8 位数字"
    pending = _pending_sms.get(token)
    if pending is None or time.time() > pending.expires:
        _pending_sms.pop(token, None)
        return False, "链接已失效或已使用，请等待系统重新发送"
    pending.code = code.strip()
    pending.event.set()
    return True, "验证码已提交，请回到飞书查看登录结果"


@periodic("model_driver.login.check", every=300, immediate=True, leader_only=True)
async def periodic_login_check() -> None:
    await check_all()

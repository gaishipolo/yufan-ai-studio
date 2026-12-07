"""素材字节与上传的共享夹具（模板相关用例共用）。

文件名不带 `test_` 前缀，pytest 不会把它当用例收集（与 `tests_archive_helpers`
同一约定）。

**2026-11-14 P3 之后只剩这一半**：原先这里还造「一条替换任务」的现场（`add_run` /
`workspace` / `add_pack` —— 数据库行 + 归档工作区 + 素材包三件套），随着替换链
与 `replacement_runs` / `template_packs` 表下线一起删掉了。现在替换是普通
`POST /tasks`，视频任务现场由 `test_task_api` 那套夹具直接造。
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path
from typing import Any

import imageio_ffmpeg
from fastapi.testclient import TestClient
from library_support import LIB_RW
from PIL import Image

API = "/api/v1"

# 默认 owner：演示超管。测试里凡是「谁的数据」不影响结论的，都用它。
ADMIN = "u_001"


# --------------------------------------------------------------------------- #
# 素材字节
# --------------------------------------------------------------------------- #
def png_bytes(size: tuple[int, int] = (32, 48), color: str | None = None) -> bytes:
    """PNG 字节。颜色默认随机：资产库跨用例共享，同字节会被摘要去重命中上一条
    用例的记录，而那条记录的字节在上一轮的临时目录里（已被清掉）。"""
    buffer = __import__("io").BytesIO()
    palette = color or "#" + os.urandom(3).hex()
    Image.new("RGB", size, palette).save(buffer, format="PNG")
    return buffer.getvalue()


def video_bytes(duration: float = 2, *, audio: bool = True) -> bytes:
    """H.264 短视频（默认带 AAC 音轨）。

    要真字节而不是占位：物化与探测会读时长与音轨决定「能不能用」，拿假 MP4 会
    在探测阶段抛异常，测出来的就不是业务规则了。
    """
    import tempfile

    with tempfile.TemporaryDirectory() as folder:
        target = Path(folder) / "clip.mp4"
        command = [
            imageio_ffmpeg.get_ffmpeg_exe(),
            "-y",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            f"color=c=0x{os.urandom(3).hex()}:s=64x64:d={duration}",
        ]
        if audio:
            command += ["-f", "lavfi", "-i", f"sine=frequency=440:duration={duration}"]
        command += ["-c:v", "libx264", "-pix_fmt", "yuv420p"]
        command += ["-c:a", "aac", "-shortest"] if audio else ["-an"]
        command.append(str(target))
        subprocess.run(command, check=True, capture_output=True)
        return target.read_bytes()


#: 旧素材库的分类 → 资产库 v2 的 `kind`。
#: v2 没有「角色/产品/场景」这些业务分类（那由封装时的用途绑定表达），
#: 所以这里的 `category` 只用来决定走哪个上传入口、落成什么 kind。
_UPLOAD_KIND = {
    "source": "video",
    "audio": "audio",
    "text": "text",
    "character": "image",
    "product": "image",
    "scene": "image",
}


def upload(
    client: TestClient,
    filename: str,
    category: str,
    content: bytes,
    headers: dict[str, str] | None = None,
) -> dict[str, Any]:
    """走资产库 v2 的真实上传接口登记素材，返回与前端完全一致的出参。

    `category` 保留旧签名，只为让几十条用例不用一起改：v2 只认 `kind`
    （图片 / 音频 / 文本走 `/library/assets/upload`，视频原片走模板库专用的
    `/library/source-videos`）。

    上传出来的素材是**仅自己可见**的（资产库的默认）。造「模板里给别人用
    的素材」请用 `upload_shared`。
    """
    kind = _UPLOAD_KIND.get(category, "image")
    if kind == "video":
        response = client.post(
            f"{API}/library/source-videos",
            params={"filename": filename},
            content=content,
            headers={"Content-Type": "application/octet-stream", **(headers or {})},
        )
    else:
        response = client.post(
            f"{API}/library/assets/upload",
            params={"filename": filename, "kind": kind},
            content=content,
            headers={"Content-Type": "application/octet-stream", **(headers or {})},
        )
    assert response.status_code == 201, response.text
    data = response.json()["data"]
    assert isinstance(data, dict)
    return data


def upload_shared(
    client: TestClient,
    filename: str,
    category: str,
    content: bytes,
    headers: dict[str, str] | None = None,
) -> dict[str, Any]:
    """登记一条**别人也读得到**的素材（团队可见）。

    模板发布时固定槽位的素材必须**所有复用者都读得到**（发布闸，见
    `spec_gate._check_fixed_refs`）：复用者填表时是用自己的身份再判一次
    可见性的，作者自己的私有素材一发布就注定谁也用不了。

    所以「造一份能发布的模板」的夹具必须给团队可见素材 —— 否则用例红在
    发布上，看不出是模板行为变了还是夹具素材本来就不给外人看。
    """
    from library_support import set_visibility

    row = upload(client, filename, category, content, headers=headers)
    set_visibility(str(row["id"]), "team")
    return row


def login(
    client: TestClient, username: str = "admin", password: str = "admin@12345"
) -> dict[str, str]:
    response = client.post(
        f"{API}/identity/login", json={"username": username, "password": password}
    )
    assert response.status_code == 200, response.text
    return {"Authorization": "Bearer " + response.json()["data"]["accessToken"]}


def upload_ids(client: TestClient, kind: str, count: int) -> list[str]:
    """登记 `count` 张同类参考图，返回 id 列表（颜色随机，避免摘要去重）。"""
    return [
        upload(client, f"{kind}-{index}.png", kind, png_bytes())["id"] for index in range(count)
    ]


def actor_id(client: TestClient, headers: dict[str, str] | None = None) -> str:
    response = client.get(f"{API}/identity/me", headers=headers or {})
    assert response.status_code == 200, response.text
    return str(response.json()["data"]["id"])


# --------------------------------------------------------------------------- #
# 模板规格的夹具：请求头 / 素材 / 草稿 / 保存
# --------------------------------------------------------------------------- #
# 这四个原先住在 test_template_spec_api.py 里，被 test_template_random_compile.py
# 与 test_template_rewrite_debug.py 跨文件 import 私有符号。搬到共享层是因为它们
# 讲的是「怎么造一份能发布模板的现场」—— 是模板域的动作，不是某一个用例文件的。

SPEC_API = "/api/v1/template-specs"

PERMS = [
    "template_pack:read",
    "template_pack:create",
    "template_pack:publish",
    "catalog:read",
    *LIB_RW,
]

MODEL = "libtv-wan3-replacement"


def spec_headers(client: TestClient) -> dict[str, str]:
    """造一个「能读 / 建 / 发布模板」的账号，返回它的请求头。"""
    from auth_support import admin_headers
    from library_support import make_user

    admin = admin_headers(client)
    _, headers = make_user(client, admin, PERMS)
    return headers


def spec_media(client: TestClient, headers: dict[str, str]) -> tuple[str, str, str]:
    """造「原片 + 两张图」三件素材，团队可见。

    团队可见：模板发布时固定槽位的素材必须所有复用者都读得到（发布闸）。
    给私有素材的话，用例红在「发布被拒」上，测不到本来要测的那件事。
    """
    from auth_support import suffix

    video = upload_shared(
        client, f"clip-{suffix()}.mp4", "source", video_bytes(2, audio=True), headers=headers
    )
    first = upload_shared(client, f"a-{suffix()}.png", "image", png_bytes(), headers=headers)
    second = upload_shared(client, f"b-{suffix()}.png", "image", png_bytes(), headers=headers)
    return str(video["id"]), str(first["id"]), str(second["id"])


#: 用户填的图片槽位必须圈标签（发布前校验），这些用例不关心标签本身，
#: 用同一个占位 id —— 发布只检查"有没有给"，不检查"标签还在不在"（那个失败
#: 在填表页表现为"这个标签下没有素材"，不拦发布）。
SPEC_TAG = "tag-spec-tests"


def spec_draft(
    video: str,
    first: str,
    second: str,
    *,
    key: str | None = None,
    editable: str | None = None,
    **over: Any,
) -> dict[str, Any]:
    """一份「原片固定 + 两张图待填」的草稿。"""
    from auth_support import suffix

    draft: dict[str, Any] = {
        "key": key or f"spec-{suffix()}",
        "name": "演示规格",
        "model": MODEL,
        "params": {},
        "prompt": "8 秒 · 9:16 竖屏\n\n"
        + (editable or "{{slot:hero}} 与 {{slot:note}}；原片 {{slot:source}}"),
        "slots": [
            {
                "key": "source",
                "type": "video",
                "binding": "fixed",
                "assetId": video,
                "position": 0,
                "label": "原片",
            },
            {
                "key": "hero",
                "type": "image",
                "binding": "user",
                "tagIds": [SPEC_TAG],
                "minCount": 1,
                "maxCount": 1,
                "position": 1,
                "label": "主图",
            },
            {
                "key": "note",
                "type": "image",
                "binding": "user",
                "tagIds": [SPEC_TAG],
                "minCount": 0,
                "maxCount": 1,
                "position": 2,
                "label": "细节",
                # 可选槽位被**单张引用**时必须写「未选时文案」（发布闸）。
                # 以前这里用的是整组引用（不需要兜底），那种写法已经不存在了。
                "emptyText": "细节图",
                # 这句兜底文案来自正文里的框选段（2026-11-27 起的新规则）。
                "emptyTextFromAnchor": True,
            },
        ],
    }
    draft.update(over)
    return draft


def spec_save(client: TestClient, headers: dict[str, str], draft: dict[str, Any]) -> dict[str, Any]:
    """保存草稿，返回存下来的那一行。"""
    response = client.post(SPEC_API, json=draft, headers=headers)
    assert response.status_code == 200, response.text
    return response.json()["data"]


__all__ = [
    "PERMS",
    "SPEC_API",
    "SPEC_TAG",
    "actor_id",
    "login",
    "png_bytes",
    "spec_draft",
    "spec_headers",
    "spec_media",
    "spec_save",
    "upload",
    "upload_ids",
    "upload_shared",
    "video_bytes",
]
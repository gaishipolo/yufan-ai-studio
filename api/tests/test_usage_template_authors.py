"""用量看板「封装」页签接口测试（GET /usage/template-authors）。

覆盖口径：
1. 模板清单按**首次公开发布时间**（`first_published_at`）落在 UTC 区间筛选；
   草稿、已软删除的不计入；首发后转测试/下架的仍计入并展示当前状态。
2. 每张模板的使用数据是**模板被所有人使用的总量**（跨发起人），不是当前账号
   自己发起的量 —— 作者看的是自己模板的整体使用情况。
3. 状态拆分：尝试含失败与进行中，成功/产出/时长只计成功；视频/生图按来源拆。
4. 零使用的模板也列出（补 0）。
5. 越权降级：没有 `usage:read:all` 却传 `scope=all` → 降级成 mine 并写回响应。
6. 没有 `usage:read` 返回 403。
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

import pytest
from auth_support import admin_headers
from fastapi.testclient import TestClient
from library_support import make_user
from usage_support import insert_image as _insert_image
from usage_support import insert_video as _insert_video
from usage_support import range_days as _range


def _make_user(client: TestClient, permissions: list[str]) -> tuple[dict, dict[str, str]]:
    admin = admin_headers(client)
    return make_user(client, admin, permissions)


def _insert_template(
    *,
    key: str,
    name: str,
    owner_id: str,
    first_published_at: datetime | None,
    status: str = "published",
    current_version: int = 1,
    deleted_at: datetime | None = None,
) -> None:
    """直接插一行模板规格：接口发布只能写「现在」，测不了区间边界与软删。"""
    from db.session import get_session_factory
    from modules.template_pack.models import TemplateSpec

    async def run() -> None:
        async with get_session_factory()() as session:
            row = TemplateSpec(
                spec_key=key,
                name=name,
                owner_id=owner_id,
                status=status,
                current_version=current_version,
                published_at=first_published_at,
                first_published_at=first_published_at,
                deleted_at=deleted_at,
            )
            session.add(row)
            await session.commit()

    asyncio.run(run())


def _display_name(user: dict) -> str:
    return user.get("displayName") or user["username"]


def test_template_authors_requires_usage_read(client: TestClient, api: str) -> None:
    _user, headers = _make_user(client, ["catalog:read"])
    resp = client.get(f"{api}/usage/template-authors", headers=headers)
    assert resp.status_code == 403, resp.text


def test_template_authors_groups_by_author_and_counts_usage(client: TestClient, api: str) -> None:
    author_a, headers_a = _make_user(client, ["usage:read"])
    author_b, _headers_b = _make_user(client, ["usage:read"])
    reader, headers_reader = _make_user(client, ["usage:read", "usage:read:all"])

    suffix = author_a["id"][-6:]
    t1 = f"tpl-a1-{suffix}"
    t2 = f"tpl-a2-{suffix}"
    t3 = f"tpl-a3-{suffix}"
    t4 = f"tpl-a4-{suffix}"
    t5 = f"tpl-b1-{suffix}"

    moment = datetime.now(UTC) - timedelta(days=2)
    _insert_template(key=t1, name="A 的新封装", owner_id=author_a["id"], first_published_at=moment)
    # 首发时间在 30 天窗口之外：不进清单（即便区间内有使用）
    _insert_template(
        key=t2,
        name="A 的旧封装",
        owner_id=author_a["id"],
        first_published_at=moment - timedelta(days=60),
    )
    # 从未发布（草稿）：不计入
    _insert_template(
        key=t3,
        name="A 的草稿",
        owner_id=author_a["id"],
        first_published_at=None,
        status="draft",
        current_version=0,
    )
    # 已软删除：不计入
    _insert_template(
        key=t4,
        name="A 删掉的封装",
        owner_id=author_a["id"],
        first_published_at=moment,
        deleted_at=datetime.now(UTC),
    )
    # 别人的封装：首发过、当前转测试中，状态如实展示
    _insert_template(
        key=t5,
        name="B 的测试封装",
        owner_id=author_b["id"],
        first_published_at=moment,
        status="testing",
    )

    # 使用数据全部由 author_b 发起：对 author_a 而言是「别人在用我的模板」，
    # 必须计入（说明不是按任务发起人 scope=mine 过滤的）。
    for status in ("completed", "failed", "queued"):
        _insert_video(
            author_id=author_b["id"],
            author_name=_display_name(author_b),
            status=status,
            created_at=moment,
            duration_sec=12,
            template_key=t1,
            template_name="A 的新封装",
            template_version=1,
        )
    _insert_image(
        owner_id=author_b["id"],
        status="succeeded",
        created_at=moment,
        count=3,
        template_key=t1,
        template_name="A 的新封装",
        template_version=1,
    )
    # 区间外（40 天前）的完成记录、旧封装 / 草稿 / 已删除封装上的使用：都不该计入
    _insert_video(
        author_id=author_b["id"],
        author_name=_display_name(author_b),
        status="completed",
        created_at=moment - timedelta(days=40),
        duration_sec=99,
        template_key=t1,
        template_name="A 的新封装",
        template_version=1,
    )
    for key in (t2, t3, t4):
        _insert_video(
            author_id=author_b["id"],
            author_name=_display_name(author_b),
            status="completed",
            created_at=moment,
            duration_sec=7,
            template_key=key,
            template_name="不该计入",
            template_version=1,
        )
    # B 自己的封装有一次成功使用（管理员视角要看到）
    _insert_video(
        author_id=author_b["id"],
        author_name=_display_name(author_b),
        status="completed",
        created_at=moment,
        duration_sec=8,
        template_key=t5,
        template_name="B 的测试封装",
        template_version=1,
    )

    # --- 作者 A 视角（mine）：只看到自己的 1 张，使用数据是模板被所有人用的总量 ---
    resp = client.get(f"{api}/usage/template-authors", headers=headers_a, params=_range(30))
    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    assert data["scope"] == "mine"
    assert data["templateCount"] == 1
    assert data["authorCount"] == 1
    assert data["total"] == 4
    assert data["succeeded"] == 2
    assert data["failed"] == 1
    assert data["pending"] == 1
    assert data["successRate"] == pytest.approx(0.5)
    assert set(data["sources"]) == {"video", "image"}

    assert len(data["authors"]) == 1
    author = data["authors"][0]
    assert author["ownerId"] == author_a["id"]
    assert author["ownerName"] == _display_name(author_a)
    assert author["templateCount"] == 1
    item = author["templates"][0]
    assert item["templateKey"] == t1
    assert item["templateName"] == "A 的新封装"
    assert item["status"] == "published"
    assert item["currentVersion"] == 1
    assert item["total"] == 4
    assert item["succeeded"] == 2
    assert item["failed"] == 1
    assert item["pending"] == 1
    assert item["successRate"] == pytest.approx(0.5)
    by_source = {row["source"]: row for row in item["sources"]}
    assert by_source["video"]["total"] == 3
    assert by_source["video"]["succeeded"] == 1
    assert by_source["video"]["failed"] == 1
    assert by_source["video"]["pending"] == 1
    assert by_source["video"]["quantity"] == 1
    assert by_source["video"]["durationSec"] == 12
    assert by_source["video"]["successRate"] == pytest.approx(1 / 3)
    assert by_source["image"]["total"] == 1
    assert by_source["image"]["succeeded"] == 1
    assert by_source["image"]["quantity"] == 3
    assert by_source["image"]["durationSec"] == 0
    assert by_source["image"]["successRate"] == pytest.approx(1.0)

    # --- 无 usage:read:all 传 scope=all：降级成 mine，不报错 ---
    degraded = client.get(
        f"{api}/usage/template-authors",
        headers=headers_a,
        params={**_range(30), "scope": "all"},
    )
    assert degraded.status_code == 200, degraded.text
    degraded_data = degraded.json()["data"]
    assert degraded_data["scope"] == "mine"
    assert degraded_data["authorCount"] == 1
    assert [a["ownerId"] for a in degraded_data["authors"]] == [author_a["id"]]

    # --- 管理员视角（usage:read:all + scope=all）：两个作者都在，零使用也列出 ---
    admin_view = client.get(
        f"{api}/usage/template-authors",
        headers=headers_reader,
        params={**_range(30), "scope": "all"},
    )
    assert admin_view.status_code == 200, admin_view.text
    all_data = admin_view.json()["data"]
    assert all_data["scope"] == "all"
    assert all_data["templateCount"] == 2
    assert all_data["authorCount"] == 2
    assert all_data["total"] == 5
    assert all_data["succeeded"] == 3
    assert all_data["failed"] == 1
    assert all_data["pending"] == 1
    assert all_data["successRate"] == pytest.approx(3 / 5)
    by_owner = {row["ownerId"]: row for row in all_data["authors"]}
    assert set(by_owner) == {author_a["id"], author_b["id"]}
    assert by_owner[author_a["id"]]["templateCount"] == 1
    b_item = by_owner[author_b["id"]]["templates"][0]
    assert b_item["templateKey"] == t5
    assert b_item["status"] == "testing"
    assert b_item["total"] == 1
    assert b_item["succeeded"] == 1
    assert b_item["successRate"] == pytest.approx(1.0)
    assert [row["source"] for row in b_item["sources"]] == ["video"]
    assert b_item["sources"][0]["durationSec"] == 8


def test_template_authors_lists_zero_usage_templates(client: TestClient, api: str) -> None:
    """区间内首发、但一次都没被用过的封装也要列出（补 0，而不是从列表消失）。"""
    author, headers = _make_user(client, ["usage:read"])
    key = f"tpl-zero-{author['id'][-6:]}"
    _insert_template(
        key=key,
        name="没人用过的封装",
        owner_id=author["id"],
        first_published_at=datetime.now(UTC) - timedelta(days=1),
        status="disabled",
    )

    resp = client.get(f"{api}/usage/template-authors", headers=headers, params=_range(30))
    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    assert data["templateCount"] == 1
    item = data["authors"][0]["templates"][0]
    assert item["templateKey"] == key
    assert item["status"] == "disabled"
    assert item["total"] == 0
    assert item["succeeded"] == 0
    assert item["failed"] == 0
    assert item["pending"] == 0
    assert item["successRate"] == 0.0
    assert item["sources"] == []

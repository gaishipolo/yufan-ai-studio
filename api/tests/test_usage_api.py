"""用量看板接口测试。

覆盖这几件事（每一条都对应一个真实会踩的坑）：

1. **没有 `usage:read` 就是 403** —— 看板是统计口径最敏感的一页。
2. **口径**：尝试次数含失败；已产出数量 / 时长只算成功的。
3. **越权降级**：没有 `usage:read:all` 却传 `scope=all`，不报错、降级成
   `mine`，并把**实际生效的 scope** 写回响应。
4. **跨来源合并**：视频 + 生图两路相加，趋势按桶合并。
5. **趋势补零**：区间里没有数据的那天也要有桶。
6. **明细分页**：跨来源合并后再切页，页码不能乱。
7. **没有来源时是空看板**，不是「用量为零」的假象。
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

import pytest
from auth_support import admin_headers
from fastapi.testclient import TestClient
from library_support import make_user

TODAY = datetime.now(UTC).date()


def _insert_video(
    *,
    author_id: str,
    author_name: str,
    status: str,
    created_at: datetime,
    duration_sec: int = 12,
    title: str = "用量测试视频",
    template_key: str = "",
    template_name: str = "",
    template_version: int | None = None,
    derived_from_task_id: str | None = None,
) -> str:
    """插一行视频任务。绕开接口是因为接口造不出 `completed` / `failed` 的行。"""
    from db.session import get_session_factory
    from modules.task.models import VideoTask

    async def run() -> str:
        async with get_session_factory()() as session:
            row = VideoTask(
                title=title,
                prompt="用量测试",
                status=status,
                model="Seedance 2.5",
                model_id="seedance-2.5",
                duration_sec=duration_sec,
                aspect_ratio="9:16",
                author_id=author_id,
                author_name=author_name,
                reference_library_ids=[],
                template_key=template_key or None,
                template_name=template_name or None,
                template_version=template_version,
                derived_from_task_id=derived_from_task_id,
            )
            row.created_at = created_at
            row.updated_at = created_at
            session.add(row)
            await session.commit()
            return row.id

    return asyncio.run(run())


def _insert_image(
    *,
    owner_id: str,
    status: str,
    created_at: datetime,
    count: int = 1,
    name: str = "用量测试生图",
    template_key: str = "",
    template_name: str = "",
    template_version: int | None = None,
) -> str:
    from db.session import get_session_factory
    from modules.image.models import ImageJob

    async def run() -> str:
        async with get_session_factory()() as session:
            row = ImageJob(
                name=name,
                prompt="用量测试",
                status=status,
                model="Agnes Image 2.5 Flash",
                model_id="agnes-image-2.5-flash",
                count=count,
                size="1024x1024",
                params_json="",
                reference_json="",
                text_json="",
                progress=100 if status == "succeeded" else 0,
                cover_url="",
                owner_id=owner_id,
                template_key=template_key or None,
                template_name=template_name or None,
                template_version=template_version,
            )
            row.created_at = created_at
            row.updated_at = created_at
            session.add(row)
            await session.commit()
            return row.id

    return asyncio.run(run())


def _make_user(client: TestClient, permissions: list[str]) -> tuple[dict, dict[str, str]]:
    """造一个只有指定权限的账号，返回 (用户, 请求头)。"""
    admin = admin_headers(client)
    return make_user(client, admin, permissions)


def _range(days: int = 30) -> dict[str, str]:
    start = TODAY - timedelta(days=days - 1)
    return {"start": start.isoformat(), "end": TODAY.isoformat()}


@pytest.fixture
def no_providers():
    """把用量来源清空（测「没接数据源」的中性值），用例结束后复原。"""
    from core.ports.usage_metrics import register_usage_metrics, reset_usage_metrics
    from modules.image.usage_provider import ImageUsageProvider
    from modules.task.usage_provider import VideoUsageProvider

    reset_usage_metrics()
    try:
        yield
    finally:
        register_usage_metrics("video", VideoUsageProvider())
        register_usage_metrics("image", ImageUsageProvider())


# --------------------------------------------------------------------------- #
# 权限
# --------------------------------------------------------------------------- #
def test_overview_requires_usage_read(client: TestClient, api: str) -> None:
    user, headers = _make_user(client, ["catalog:read"])
    resp = client.get(f"{api}/usage/overview", headers=headers)
    assert resp.status_code == 403, resp.text


def test_records_requires_usage_read(client: TestClient, api: str) -> None:
    user, headers = _make_user(client, ["catalog:read"])
    resp = client.get(f"{api}/usage/records", headers=headers)
    assert resp.status_code == 403, resp.text


# --------------------------------------------------------------------------- #
# 口径
# --------------------------------------------------------------------------- #
def test_overview_aggregates_video_and_image(client: TestClient, api: str) -> None:
    user, headers = _make_user(client, ["usage:read"])
    moment = datetime.now(UTC) - timedelta(days=1)

    _insert_video(
        author_id=user["id"],
        author_name=user.get("displayName") or user["username"],
        status="completed",
        created_at=moment,
        duration_sec=12,
    )
    _insert_video(
        author_id=user["id"],
        author_name=user.get("displayName") or user["username"],
        status="failed",
        created_at=moment,
        duration_sec=12,
    )
    _insert_image(owner_id=user["id"], status="succeeded", created_at=moment, count=3)

    data = client.get(f"{api}/usage/overview", headers=headers, params=_range()).json()["data"]
    summary = data["summary"]

    # 尝试次数含失败
    assert summary["total"] == 3
    assert summary["succeeded"] == 2
    assert summary["failed"] == 1
    # 已产出数量：视频 1 条 + 生图 3 张
    assert summary["quantity"] == 4
    # 已产出时长只算成功的视频
    assert summary["durationSec"] == 12
    assert summary["successRate"] == pytest.approx(2 / 3)
    # 两路来源都在
    assert {item["source"] for item in summary["sources"]} == {"video", "image"}
    assert set(data["sources"]) == {"video", "image"}


def test_direct_template_label_is_declared_by_the_source() -> None:
    """「没带模板」的展示名由**来源方**声明，端口不写死 video/image 那张表。

    写死的后果：接第三种生成能力时，模板维度里会出现「未使用模板」—— 端口
    不认识这个来源，而看板又不会报错，看起来只是名字没翻译。
    """
    from core.ports.usage_metrics import UsageRow, aggregate_rows

    row = UsageRow(created_at=datetime.now(tz=UTC), status="completed")
    aggregate = aggregate_rows("audio", [row], "day", direct_template_label="音频")

    template_rows = {
        item.key: item.label
        for item in aggregate.breakdown
        if item.dimension == "template"
    }
    assert template_rows == {"untemplated:audio": "音频"}


def test_one_broken_source_does_not_break_the_board(client: TestClient, api: str) -> None:
    """一个来源挂掉不该让整个看板 500：另一路的数字照样返回，坏的那路如实标注。

    「用量看板」回答的是「我生成了多少」。视频那一路临时故障时，生图那一路
    的数字仍然是好的 —— 让整个接口 500 等于「一个来源的故障 = 全站用量看不到」。

    坏的那路**必须出现在 sources 里并带错误说明**：把它悄悄��掉，用户看到的是
    「这一路本来就是 0」，把故障伪装成没有数据比报错更难查。
    """
    from core.ports.usage_metrics import register_usage_metrics, reset_usage_metrics
    from modules.image.usage_provider import ImageUsageProvider
    from modules.task.usage_provider import VideoUsageProvider

    class _BrokenProvider:
        async def aggregate(self, query: object) -> object:
            raise RuntimeError("模拟来源故障")

        async def records(self, query: object) -> object:
            raise RuntimeError("模拟来源故障")

    user, headers = _make_user(client, ["usage:read"])
    moment = datetime.now(tz=UTC) - timedelta(days=1)
    _insert_video(
        author_id=user["id"],
        author_name="我",
        status="completed",
        created_at=moment,
        duration_sec=12,
    )

    reset_usage_metrics()
    try:
        register_usage_metrics("video", VideoUsageProvider())
        register_usage_metrics("broken", _BrokenProvider())
        overview = client.get(f"{api}/usage/overview", headers=headers, params=_range())
        records = client.get(f"{api}/usage/records", headers=headers, params=_range())
    finally:
        reset_usage_metrics()
        register_usage_metrics("video", VideoUsageProvider())
        register_usage_metrics("image", ImageUsageProvider())

    assert overview.status_code == 200, overview.text
    assert records.status_code == 200, records.text
    data = overview.json()["data"]
    sources = {item["source"]: item for item in data["summary"]["sources"]}
    # 好的一路照常返回
    assert sources["video"]["total"] == 1
    # 坏的一路也在，且带错误说明
    assert "broken" in sources
    assert sources["broken"]["error"]
    assert sources["broken"]["total"] == 0
    assert "broken" in data["sources"]


def test_template_dimension_and_user_matrix(client: TestClient, api: str) -> None:
    """模板维度与「模板 × 使用人」只统计带模板身份的记录。"""
    user, headers = _make_user(client, ["usage:read", "usage:read:all"])
    other, _ = _make_user(client, ["usage:read"])
    moment = datetime.now(UTC) - timedelta(days=1)

    created = [
        ("video", _insert_video(
            author_id=user["id"],
            author_name="我",
            status="completed",
            created_at=moment,
            template_key="tpl-a",
            template_name="模板 A",
            template_version=1,
        )),
        ("video", _insert_video(
            author_id=user["id"],
            author_name="我",
            status="failed",
            created_at=moment,
            template_key="tpl-b",
            template_name="模板 B",
        )),
        ("image", _insert_image(
            owner_id=other["id"],
            status="succeeded",
            created_at=moment,
            template_key="tpl-a",
            template_name="模板 A",
            template_version=1,
        )),
        # 直接生成（没有模板）不计入模板维度，但仍在总数里。
        ("video", _insert_video(
            author_id=user["id"],
            author_name="我",
            status="completed",
            created_at=moment,
        )),
    ]

    data = (
        client.get(
            f"{api}/usage/overview", headers=headers, params={**_range(), "scope": "all"}
        ).json()["data"]
    )

    template_rows = {
        item["key"]: item["total"]
        for item in data["breakdown"]
        if item["dimension"] == "template"
    }
    assert template_rows["tpl-a"] == 2
    assert template_rows["tpl-b"] == 1
    # 直接生成按来源命名；测试库可能已有其它历史行，只断言存在。
    assert template_rows["untemplated:video"] >= 1

    cells = {
        (item["templateKey"], item["ownerId"]): item
        for item in data["templateUsers"]
    }
    assert cells[("tpl-a", user["id"])]["total"] == 1
    assert cells[("tpl-a", other["id"])]["succeeded"] == 1
    assert cells[("tpl-b", user["id"])]["total"] == 1
    # 直接生成不进「模板 × 使用人」。
    assert all(not key.startswith("untemplated") for key, _owner in cells)

    async def cleanup() -> None:
        from sqlalchemy import delete

        from db.session import get_session_factory
        from modules.image.models import ImageJob
        from modules.task.models import VideoTask

        async with get_session_factory()() as session:
            for kind, record_id in created:
                model = VideoTask if kind == "video" else ImageJob
                await session.execute(delete(model).where(model.id == record_id))
            await session.commit()

    asyncio.run(cleanup())


def test_failed_records_do_not_count_toward_output(client: TestClient, api: str) -> None:
    """失败的任务既不计时长，也不计数量 —— 用户没拿到东西。"""
    user, headers = _make_user(client, ["usage:read"])
    moment = datetime.now(UTC) - timedelta(days=1)
    _insert_video(
        author_id=user["id"],
        author_name="测试",
        status="failed",
        created_at=moment,
        duration_sec=60,
    )
    summary = (
        client.get(f"{api}/usage/overview", headers=headers, params=_range())
        .json()["data"]["summary"]
    )
    assert summary["total"] == 1
    assert summary["quantity"] == 0
    assert summary["durationSec"] == 0
    assert summary["avgDurationSec"] == 0


# --------------------------------------------------------------------------- #
# 数据范围
# --------------------------------------------------------------------------- #
def test_scope_all_is_downgraded_without_permission(client: TestClient, api: str) -> None:
    """越权不报错，降级成 mine，并把实际生效的 scope 写回响应。"""
    mine, headers = _make_user(client, ["usage:read"])
    other, _other_headers = _make_user(client, ["usage:read"])
    moment = datetime.now(UTC) - timedelta(days=1)

    _insert_video(
        author_id=mine["id"],
        author_name="我",
        status="completed",
        created_at=moment,
        duration_sec=5,
    )
    _insert_video(
        author_id=other["id"],
        author_name="别人",
        status="completed",
        created_at=moment,
        duration_sec=999,
    )

    data = (
        client.get(
            f"{api}/usage/overview", headers=headers, params={**_range(), "scope": "all"}
        ).json()["data"]
    )
    assert data["summary"]["scope"] == "mine"
    assert data["summary"]["total"] == 1
    assert data["summary"]["durationSec"] == 5


def test_scope_all_with_permission_sees_everyone(client: TestClient, api: str) -> None:
    mine, headers = _make_user(client, ["usage:read", "usage:read:all"])
    other, _other_headers = _make_user(client, ["usage:read"])
    moment = datetime.now(UTC) - timedelta(days=1)

    _insert_video(
        author_id=mine["id"],
        author_name="我",
        status="completed",
        created_at=moment,
        duration_sec=5,
    )
    _insert_video(
        author_id=other["id"],
        author_name="别人",
        status="completed",
        created_at=moment,
        duration_sec=999,
    )

    mine_only = (
        client.get(
            f"{api}/usage/overview", headers=headers, params={**_range(), "scope": "mine"}
        ).json()["data"]
    )
    data = (
        client.get(
            f"{api}/usage/overview", headers=headers, params={**_range(), "scope": "all"}
        ).json()["data"]
    )
    assert data["summary"]["scope"] == "all"
    # 「全部」是**别人的用量也算进来**，不是把自己的数字换个标签 ——
    # 所以断言用相对关系：比只看自己时多，而且别人的使用人出现在构成里。
    assert data["summary"]["total"] > mine_only["summary"]["total"]
    assert data["summary"]["durationSec"] >= mine_only["summary"]["durationSec"] + 999

    owners = {row["key"] for row in data["breakdown"] if row["dimension"] == "owner"}
    mine_owners = {row["key"] for row in mine_only["breakdown"] if row["dimension"] == "owner"}
    assert other["id"] in owners
    assert other["id"] not in mine_owners


# --------------------------------------------------------------------------- #
# 趋势与构成
# --------------------------------------------------------------------------- #
def test_trend_fills_empty_days(client: TestClient, api: str) -> None:
    """没有数据的那天也要有桶，否则折线会「跳过」那天，看起来像没生成过。"""
    user, headers = _make_user(client, ["usage:read"])
    moment = datetime.now(UTC) - timedelta(days=2)
    _insert_video(
        author_id=user["id"],
        author_name="我",
        status="completed",
        created_at=moment,
        duration_sec=5,
    )

    data = client.get(f"{api}/usage/overview", headers=headers, params=_range()).json()["data"]
    buckets = [point["bucket"] for point in data["trend"]]
    assert len(buckets) == 30
    assert buckets == sorted(buckets)
    assert (TODAY - timedelta(days=1)).isoformat() in buckets


def test_breakdown_covers_all_dimensions(client: TestClient, api: str) -> None:
    user, headers = _make_user(client, ["usage:read"])
    moment = datetime.now(UTC) - timedelta(days=1)
    _insert_video(
        author_id=user["id"],
        author_name="我",
        status="completed",
        created_at=moment,
        duration_sec=5,
    )
    _insert_image(owner_id=user["id"], status="failed", created_at=moment, count=2)

    data = client.get(f"{api}/usage/overview", headers=headers, params=_range()).json()["data"]
    dimensions = {row["dimension"] for row in data["breakdown"]}
    assert dimensions == {"model", "kind", "owner", "status", "template"}
    for row in data["breakdown"]:
        assert 0 <= row["share"] <= 1


# --------------------------------------------------------------------------- #
# 明细
# --------------------------------------------------------------------------- #
def test_records_merge_sources_and_paginate(client: TestClient, api: str) -> None:
    user, headers = _make_user(client, ["usage:read"])
    base = datetime.now(UTC) - timedelta(days=1)

    for index in range(3):
        _insert_video(
            author_id=user["id"],
            author_name="我",
            status="completed",
            created_at=base - timedelta(minutes=index),
            duration_sec=5,
            title=f"视频 {index}",
        )
    _insert_image(owner_id=user["id"], status="succeeded", created_at=base, count=1, name="生图 0")

    params = {**_range(), "pageSize": 2}
    first = client.get(f"{api}/usage/records", headers=headers, params=params).json()["data"]
    assert first["total"] == 4
    assert len(first["items"]) == 2

    second = (
        client.get(
            f"{api}/usage/records", headers=headers, params={**params, "page": 2}
        ).json()["data"]
    )
    assert len(second["items"]) == 2

    # 两页不能重复：合并后按时间倒序切页，页码错乱会漏记录或重复记录
    ids_first = {item["id"] for item in first["items"]}
    ids_second = {item["id"] for item in second["items"]}
    assert not (ids_first & ids_second)

    # 明细按时间倒序
    times = [item["createdAt"] for item in first["items"] + second["items"]]
    assert times == sorted(times, reverse=True)

    sources = {item["source"] for item in first["items"] + second["items"]}
    assert sources == {"video", "image"}


# --------------------------------------------------------------------------- #
# 没接数据源时的中性值
# --------------------------------------------------------------------------- #
def test_overview_without_providers_is_neutral(client: TestClient, api: str, no_providers) -> None:
    """没接来源时是**空看板**，不是「用量为零」的假象 —— sources 为空即是信号。"""
    user, headers = _make_user(client, ["usage:read"])
    data = client.get(f"{api}/usage/overview", headers=headers, params=_range()).json()["data"]
    assert data["sources"] == []
    assert data["summary"]["total"] == 0
    assert data["summary"]["successRate"] == 0
    # 趋势照样把区间补满：前端画图不用特判「没来源」
    assert len(data["trend"]) == 30


def test_derived_tasks_do_not_double_count_usage(client: TestClient, api: str) -> None:
    """去字幕版是派生任务，不该把「已产出时长」再算一遍。"""
    user, headers = _make_user(client, ["usage:read"])
    moment = datetime.now(UTC) - timedelta(days=1)

    parent = _insert_video(
        author_id=user["id"],
        author_name="我",
        status="completed",
        created_at=moment,
        duration_sec=12,
    )
    _insert_video(
        author_id=user["id"],
        author_name="我",
        status="completed",
        created_at=moment,
        duration_sec=12,
        derived_from_task_id=parent,
    )

    data = client.get(
        f"{api}/usage/overview", headers=headers, params=_range()
    ).json()["data"]
    assert data["summary"]["total"] == 1
    assert data["summary"]["durationSec"] == 12

    records = client.get(
        f"{api}/usage/records", headers=headers, params=_range()
    ).json()["data"]
    assert records["total"] == 1

    from modules.task.export_source import TaskExportSource

    async def export_rows() -> list:
        from db.session import get_session_factory

        async with get_session_factory()() as session:
            return await TaskExportSource().fetch(
                session, actor_id=user["id"], params={}, limit=100
            )

    assert len(asyncio.run(export_rows())) == 1


def test_records_reject_unbounded_page_offset(client: TestClient, api: str) -> None:
    """明细页码不能无上界：每个来源都会按 offset+limit 全量取回再合并。"""
    _, headers = _make_user(client, ["usage:read"])

    resp = client.get(
        f"{api}/usage/records",
        headers=headers,
        params={**_range(), "page": 100_000, "pageSize": 100},
    )
    assert resp.status_code == 400, resp.text
    assert "最多翻到" in resp.json()["message"]


def test_overview_rejects_oversized_aggregate(
    client: TestClient, api: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """总览不再把任意大区间全量拉进进程：超过行数上限直接要求缩小范围。"""
    import modules.task.usage_provider as provider

    user, headers = _make_user(client, ["usage:read"])
    _insert_video(
        author_id=user["id"],
        author_name="我",
        status="completed",
        created_at=datetime.now(UTC) - timedelta(days=1),
        duration_sec=5,
    )
    monkeypatch.setattr(provider, "MAX_AGGREGATE_ROWS", 0)

    resp = client.get(f"{api}/usage/overview", headers=headers, params=_range())
    assert resp.status_code == 400, resp.text
    assert "数据量过大" in resp.json()["message"]


def test_avg_duration_uses_video_success_only(client: TestClient, api: str) -> None:
    """生图成功不能当视频平均时长的分母。"""
    user, headers = _make_user(client, ["usage:read"])
    moment = datetime.now(UTC) - timedelta(days=1)

    _insert_video(
        author_id=user["id"],
        author_name="我",
        status="completed",
        created_at=moment,
        duration_sec=10,
    )
    for index in range(9):
        _insert_image(
            owner_id=user["id"],
            status="succeeded",
            created_at=moment,
            name=f"图{index}.png",
        )

    data = client.get(
        f"{api}/usage/overview", headers=headers, params=_range()
    ).json()["data"]
    assert data["summary"]["succeeded"] == 10
    assert data["summary"]["avgDurationSec"] == 10


def test_image_record_rows_expose_the_owner_name(client: TestClient, api: str) -> None:
    """明细里生图行也要有使用人名字，和视频行一致。"""
    user, headers = _make_user(client, ["usage:read"])
    moment = datetime.now(UTC) - timedelta(days=1)
    _insert_image(owner_id=user["id"], status="succeeded", created_at=moment)

    records = client.get(
        f"{api}/usage/records", headers=headers, params=_range()
    ).json()["data"]["items"]
    image_rows = [row for row in records if row["source"] == "image"]
    assert image_rows and image_rows[0]["ownerName"]


def test_oversized_range_is_flagged_as_clamped(client: TestClient, api: str) -> None:
    """区间超上限时明确回 clamped，前端才能提示「只展示最近 365 天」。"""
    _, headers = _make_user(client, ["usage:read"])
    data = client.get(
        f"{api}/usage/overview",
        headers=headers,
        params={"start": "2024-01-01", "end": "2026-01-01"},
    ).json()["data"]
    assert data["summary"]["clamped"] is True

    normal = client.get(
        f"{api}/usage/overview", headers=headers, params=_range()
    ).json()["data"]
    assert normal["summary"]["clamped"] is False


def test_read_all_implies_access_to_the_dashboard(client: TestClient, api: str) -> None:
    """只授 `usage:read:all` 的运维也能进看板（scope=all 生效）。"""
    _, headers = _make_user(client, ["usage:read:all"])
    resp = client.get(
        f"{api}/usage/overview", headers=headers, params={**_range(), "scope": "all"}
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["data"]["summary"]["scope"] == "all"


def test_video_usage_shows_the_current_nickname_not_the_task_snapshot(
    client: TestClient, api: str
) -> None:
    """视频来源按 author_id 实时取名，旧任务不再把账号名带到看板上。

    现场反馈：账号建号时昵称默认等于用户名，后来改成了中文名；但任务表里的
    `author_name` 是建任务时的快照（改名不回填），视频来源直接用它，于是
    「按使用人」「模板 × 使用人」「明细」里同一个人一半账号名一半昵称。
    """
    user, headers = _make_user(client, ["usage:read", "usage:read:all"])
    moment = datetime.now(UTC) - timedelta(days=1)

    video_id = _insert_video(
        author_id=user["id"],
        author_name=user["username"],  # 建任务时的旧名字
        status="completed",
        created_at=moment,
        template_key="tpl-rename",
        template_name="改名模板",
        template_version=1,
    )

    async def rename() -> None:
        from db.session import get_session_factory
        from modules.identity.models import User

        async with get_session_factory()() as session:
            row = await session.get(User, user["id"])
            assert row is not None
            row.display_name = "崔晓丹"
            await session.commit()

    asyncio.run(rename())

    try:
        data = client.get(
            f"{api}/usage/overview", headers=headers, params=_range()
        ).json()["data"]
        owner_rows = [
            item for item in data["breakdown"] if item["dimension"] == "owner"
        ]
        labels = {
            item["label"]
            for item in data["breakdown"]
            if item["dimension"] == "owner" and item["key"] == user["id"]
        }
        assert labels == {"崔晓丹"}, owner_rows
        cells = [item for item in data["templateUsers"] if item["ownerId"] == user["id"]]
        assert cells and all(item["ownerName"] == "崔晓丹" for item in cells)

        records = client.get(
            f"{api}/usage/records", headers=headers, params=_range()
        ).json()["data"]["items"]
        video_rows = [
            row
            for row in records
            if row["source"] == "video" and row["id"] == video_id
        ]
        assert video_rows and video_rows[0]["ownerName"] == "崔晓丹"
    finally:

        async def cleanup() -> None:
            from sqlalchemy import delete

            from db.session import get_session_factory
            from modules.task.models import VideoTask

            async with get_session_factory()() as session:
                await session.execute(delete(VideoTask).where(VideoTask.id == video_id))
                await session.commit()

        asyncio.run(cleanup())

"""用量看板的造数夹具（用量域用例共用）。

文件名不带 `test_` 前缀，pytest 不会把它当用例收集（同 `library_support` /
`auth_support` 的约定）。

这三个原先住在 `test_usage_api.py` 里，被 `test_usage_cost_api.py` 跨文件 import
私有符号。搬到共享层是因为它们讲的是「怎么造一行用量」—— 用量域的动作，
不是某一个用例文件的。

为什么要绕开接口直接插库：接口造不出 `completed` / `failed` 的行，而用量看板
的口径（尝试次数含失败、已产出只算成功）恰恰要靠这两种状态才能验出来。
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

#: 用量看板的「今天」。区间计算都以它为右端点 —— 用例里问「近 7 天」时
#: 造的数据必须落在这个窗口里，否则看板算出来是空的。
TODAY = datetime.now(UTC).date()


def insert_video(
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


def insert_image(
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
    """插一行生图任务。"""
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


def range_days(days: int = 30) -> dict[str, str]:
    """看板查询参数里的时间区间（以 `TODAY` 为右端点）。"""
    start = TODAY - timedelta(days=days - 1)
    return {"start": start.isoformat(), "end": TODAY.isoformat()}


__all__ = ["TODAY", "insert_image", "insert_video", "range_days"]

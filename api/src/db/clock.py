"""数据库时钟：多实例部署下唯一可信的「现在」。

## 为什么不用本机时钟

生成预算只有两个时刻：**起点**（这一轮开始干活）与**判定**（现在到没到预算）。
两者一旦来自不同机器的本地时钟，只要那两台机器的时钟有偏差（宿主机没同步
NTP、容器从快照恢复、有人手改过时钟），误差就会**随任务时长累积**：

- 起点那台机器的钟慢 → 起点偏早 → 判定侧算出的「已耗时」偏大 → 在飞、
  **可能已经付费**的任务被提前判「生成超时」；用户点重试就是第二笔账单；
- 反过来则超期继续轮询，占着队列槽位与上游配额。

把起点与判定都换成**数据库的时钟**，两个时刻就来自同一台机器，偏差归零。

只改一侧也能把「随时长累积」降级成「常数偏差」，但两侧都改才是根治。

## 口径：为什么写入用真实时钟、而不是 `now()`

PG 的 `now()` 是**事务时间戳**：同一事务里读多少次都是事务开始那一刻。
用它写「本轮起点」会出事 —— `mark_submitted` 是在 `provider.submit()` 之后写的，
而提交本身可能耗时上千秒（libtv 声明 1650 秒）；若那次提交与写库落在同一个
事务里，`now()` 写进去的就是**提交开始前**的时间 → elapsed 白白多算上千秒
→ 任务刚提交就被判超时。冻结只对**读**安全（顶多让超时晚判），对**写**正好
是致命的那一侧 → 写入一律用真实时钟：

| 库 | 表达式 | 语义 |
|---|---|---|
| sqlite | `CURRENT_TIMESTAMP` | 语句时间（UTC，秒精度） |
| postgres | `clock_timestamp()` | 真实时钟（事务内也前进） |

读侧同样用真实时钟：一次轮询跳只读一次，同一跳内不会前后不一致。

## 跨库格式

sqlite 的时间列存的是字符串：ORM 写的是 `'...SS.ffffff'`，数据库写的是
`'...SS'`。两种格式会混在同一列，但**字典序与真实时间序一致**（截断到秒的
值恒更早），所以 SQL 里的字符串比较仍然成立，误差 ≤ 1 秒。

## 读不到时钟怎么办

**不回退本机时钟**。回退等于把刚赶走的漂移又请回来，而且失败是静默的 ——
「有时按数据库时钟判、有时按本机时钟判」比「一直判错」更难排查。
读失败就让它抛出去：这一跳失败，worker 会重试；而这条记录本来也需要数据库
才能继续（写进度、写终态）。误杀一条已付费任务的代价远大于多跳一次轮询。
"""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.elements import ColumnElement

from core.config import get_settings


def now_expr() -> ColumnElement[datetime]:
    """写入侧：让数据库自己写「现在」。

    返回 SQL 表达式而不是 datetime：写库的时刻由**数据库**决定，
    才不会把调用方的时钟带进这一列。
    """
    if get_settings().is_sqlite:
        # SQLAlchemy 把 `now()` 编译成 sqlite 的 `CURRENT_TIMESTAMP`（语句时间、UTC）。
        return func.now()
    # PG 的 `now()` 是事务时间戳，写入会被「提交耗时」带偏 → 用真实时钟。
    return func.clock_timestamp()


async def read_now(session: AsyncSession) -> datetime:
    """读数据库的「现在」（UTC、aware）。

    读到的值按来源归一：sqlite 返回 naive（本身就是 UTC）→ 补时区；
    PG 返回 aware → 转成 UTC。
    """
    value = (await session.execute(select(now_expr()))).scalar()
    if not isinstance(value, datetime):  # pragma: no cover - 驱动层异常
        raise RuntimeError(f"读数据库时钟失败：拿到的是 {type(value).__name__}")
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)

"""AI 分类：任务表、建议表，以及素材的分类版本列。

四件事一起上，因为它们是同一个不变量的几个部分：

1. `mixcut_classification_tasks`：一次批量分类运行（发起人、模型、提示词版本、
   设置快照、状态、总数/成功/失败、起止与错误）；
2. `mixcut_classification_suggestions`：逐条建议（顺序 `position`、状态、类别/标签/
   置信度/理由、原始响应、用量、耗时、**发起时的素材分类版本**、应用信息）；
3. `mixcut_assets.classification_version`：素材分类状态的版本；
4. `uq_mixcut_classification_suggestions_active_asset`：**部分唯一索引**——同一素材
   同时最多一条 `pending` / `running` 建议。应用层的「查一下有没有被占用」挡不住
   两个并发发起：两次查询都看不到对方，于是同一条素材被两个任务各收一次费。
   唯一索引把这条不变量交给数据库，第二个插入失败后由接口转成 422。

## 为什么叫 `classification_version` 而不是 `state_version`

工单（`mixcut_orders`）与素材库资产（`assets`）的 `state_version` 是通用乐观锁：
任何一次业务写都会前进。这里的列只在**分类状态**（类别 / 标签）被写时前进，
移动/复制/改名都不动它；同名会让人误以为可以拿它做通用并发控制。

## 为什么现在加这一列

建议记的是「发起那一刻的判断」。人工可能在这期间已经把素材归好类；应用建议时
必须能证明这条素材从发起到现在没被改过。只比 `category_id` 不够——人工把它改成
B 又改回 A，两次写之间 AI 的结论已经不能代表现在。版本列默认 0，
**已有行不需要回填**（历史行没有在途建议，0 就是它们的真实版本）。

升级不写任何数据；回退**删掉这四样**（任务与建议是本次新增的能力，没有它时
这些行没有任何读者）。回退是有损的：已经产生的分类历史随能力一起消失。

Revision ID: e4b1c9a72d38
Revises: a7c3e9f12b84
Create Date: 2026-12-04
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "e4b1c9a72d38"
down_revision: str | Sequence[str] | None = "a7c3e9f12b84"
branch_labels = None
depends_on = None

_TASKS = "mixcut_classification_tasks"
_SUGGESTIONS = "mixcut_classification_suggestions"
_ASSETS = "mixcut_assets"

#: 「待处理 / 运行中」的占用条件：与 `status.py` 的
#: `CLASSIFY_SUGGESTION_ACTIVE_STATUSES` 必须一致（部分索引的谓词是写死的 SQL）。
_ACTIVE_STATUSES = "status IN ('pending', 'running')"


def upgrade() -> None:
    op.create_table(
        _TASKS,
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("created_by", sa.String(length=32), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("model", sa.String(length=120), nullable=False),
        sa.Column("prompt_version", sa.String(length=40), nullable=False),
        # 设置快照：模型/温度/token/预算/额外参数/system prompt。用通用 JSON，
        # sqlite 与 PG 行为一致（本仓混剪模块的框架配置与工单配置同样存 JSON）。
        sa.Column("settings", sa.JSON(), nullable=False),
        sa.Column("total_count", sa.Integer(), nullable=False),
        sa.Column("succeeded_count", sa.Integer(), nullable=False),
        sa.Column("failed_count", sa.Integer(), nullable=False),
        sa.Column("error", sa.String(length=300), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_mixcut_classification_tasks_user", _TASKS, ["created_by"]
    )
    op.create_index(
        "ix_mixcut_classification_tasks_status", _TASKS, ["status"]
    )
    # `created_at` 带 `index=True`：与模型一致（`TimestampMixin`），也让「按时间
    # 翻历史」不必全表排序。
    op.create_index("ix_mixcut_classification_tasks_created_at", _TASKS, ["created_at"])

    op.create_table(
        _SUGGESTIONS,
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("task_id", sa.String(length=32), nullable=False),
        sa.Column("asset_id", sa.String(length=32), nullable=False),
        sa.Column("library_asset_id", sa.String(length=32), nullable=False),
        # 发起时用户勾选的顺序：读取按它排序（同一批的时间戳会打平）。
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("category_id", sa.String(length=32), nullable=True),
        sa.Column("tag_ids", sa.JSON(), nullable=False),
        sa.Column("confidence", sa.Float(), nullable=True),
        sa.Column("reason", sa.String(length=300), nullable=False),
        sa.Column("raw_response", sa.Text(), nullable=False),
        sa.Column("error", sa.String(length=300), nullable=False),
        sa.Column("prompt_tokens", sa.Integer(), nullable=False),
        sa.Column("completion_tokens", sa.Integer(), nullable=False),
        sa.Column("total_tokens", sa.Integer(), nullable=False),
        sa.Column("elapsed_ms", sa.Integer(), nullable=False),
        sa.Column("asset_version", sa.Integer(), nullable=False),
        sa.Column("applied_by", sa.String(length=32), nullable=False),
        sa.Column("applied_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("applied_category_id", sa.String(length=32), nullable=True),
        sa.Column("applied_tag_ids", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_mixcut_classification_suggestions_task", _SUGGESTIONS, ["task_id"]
    )
    op.create_index(
        "ix_mixcut_classification_suggestions_asset", _SUGGESTIONS, ["asset_id"]
    )
    op.create_index(
        "ix_mixcut_classification_suggestions_status", _SUGGESTIONS, ["status"]
    )
    op.create_index(
        "ix_mixcut_classification_suggestions_created_at", _SUGGESTIONS, ["created_at"]
    )
    # 部分唯一索引：同一素材同时最多一条「待处理 / 运行中」建议。PG 与 sqlite 都支持
    # 带 WHERE 的索引；必须同时给两个方言参数，测试（sqlite）与生产（PG）才都生效。
    op.create_index(
        "uq_mixcut_classification_suggestions_active_asset",
        _SUGGESTIONS,
        ["asset_id"],
        unique=True,
        sqlite_where=sa.text(_ACTIVE_STATUSES),
        postgresql_where=sa.text(_ACTIVE_STATUSES),
    )

    # 新列必须带 server_default：batch 模式重建表时 `INSERT ... SELECT` 只带原有列，
    # NOT NULL 的新列没有默认值就会在**有数据的库**上炸（本仓踩过一次）。
    with op.batch_alter_table(_ASSETS) as batch:
        batch.add_column(
            sa.Column(
                "classification_version",
                sa.Integer(),
                nullable=False,
                server_default="0",
            )
        )


def downgrade() -> None:
    # 回退顺序与升级相反：先撤列，再删表（索引随表一起消失）。分类历史随能力下线。
    with op.batch_alter_table(_ASSETS) as batch:
        batch.drop_column("classification_version")
    op.drop_table(_SUGGESTIONS)
    op.drop_table(_TASKS)

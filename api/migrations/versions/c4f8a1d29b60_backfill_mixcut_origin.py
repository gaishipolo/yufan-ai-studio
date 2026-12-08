"""把「由混剪创建」的存量素材的 `origin` 回填为 `mixcut`。

判定依据只有一条：`library_asset_generation.source_module = 'mixcut'`。

- **不能**用 `mixcut_renders.library_asset_id`：那条链可能指向「同内容秒传」
  复用的既有资产（用户原来的上传/生成素材），按它回填会误标来源。
- `source_key LIKE 'mixcut:%'` 只用于人工交叉核对，不参与条件：秒传命中时
  既有行的 `source_key` 不是 mixcut 前缀，单靠它会漏标/误导。

只改 `origin='generated'` 的行：已经是 mixcut 的不动，upload /
template_source / imported 也不动；没有 generation 行的不动。
`source_module` 为 image/task 等的对照资产不受影响。

**数据迁移不可逆**：`downgrade()` 为空实现，回滚靠执行前的备份。不要写
`UPDATE ... SET origin='generated' WHERE origin='mixcut'` —— 回填之后新建的
混剪资产也会被改回去，把来源弄错。

幂等：条件只命中 `generated`，重复执行结果不变。
"""

from alembic import op

revision = "c4f8a1d29b60"
down_revision = "89b21d4ac5ee"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 相关子查询而不是 `UPDATE ... FROM`：后者是 PostgreSQL 方言，迁移要能在
    # sqlite 上跑（`test_migrations_apply_to_empty_database` 就是 sqlite）。
    op.execute(
        """
        UPDATE library_assets
        SET origin = 'mixcut'
        WHERE origin = 'generated'
          AND id IN (
            SELECT g.asset_id
            FROM library_asset_generation AS g
            WHERE g.source_module = 'mixcut'
          )
        """
    )


def downgrade() -> None:
    # 数据迁移不可逆：回滚靠执行前的备份（见模块 docstring）。
    pass
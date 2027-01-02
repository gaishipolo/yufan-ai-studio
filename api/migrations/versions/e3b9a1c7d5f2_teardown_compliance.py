"""卡审台（V9.2 10）：规则库 K / 预检记录 / 命中明细 / 送审单 Q / 业务编号序列。

Revision ID: e3b9a1c7d5f2
Revises: c7f4e2a9b1d3
Create Date: 2027-01-02

- 新建 5 张表：teardown_object_sequences（K-0001 / Q0001 事务取号）、
  teardown_compliance_rules（卡审规则库 K）、teardown_compliance_checks（正式预检记录）、
  teardown_compliance_hits（按段 + 字段命中明细）、teardown_card_submissions（送审单 Q）；
- 把旧 script_audit.py 的 12 条固定规则种子写入 K 表（文案 8 条生效，画面提示词 4 条
  入库但本批不参与预检）；旧 script_audit.py 代码随本次清理删除。
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from datetime import UTC, datetime

import sqlalchemy as sa
from alembic import op

revision: str = "e3b9a1c7d5f2"
down_revision: str | Sequence[str] | None = "c7f4e2a9b1d3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TEXT_FIELDS = ["voiceover", "subtitle", "title"]
_VISUAL_FIELDS = ["visual_prompt"]

#: 旧 script_audit.py AUDIT_RULES 迁移成的初始规则（legacy rule_id → K 编号）
_SEED_RULES: tuple[tuple[str, str, str, str, list[str], str, str], ...] = (
    (
        "K-0001",
        "cup_upgrade",
        "服装配饰虚假效果误导",
        "high",
        _TEXT_FIELDS,
        r"[A-Ea-e]\s*升\s*[B-Ex]|升杯|升罩杯|聚出\s*[A-Ea-e]\s*罩杯|穿出\s*[A-Ea-e]\s*杯|小胸.{0,6}穿出\s*[A-Ea-e]\s*杯|罩杯.{0,4}变大",
        "承诺罩杯变大、升级，属于虚假塑形效果",
    ),
    (
        "K-0002",
        "reshape_claim",
        "服装配饰虚假效果误导",
        "high",
        _TEXT_FIELDS,
        r"收副乳|收拢脂肪|收脂肪|收散胸|收胸|把胸收进去|副乳没了|外扩矫正|改善外扩|矫正.{0,4}(?:胸型|外扩)|调整胸型|改变胸型|胸型.{0,4}(?:立起来|变好|矫正)|久穿.{0,4}塑形|穿久了?定型|穿.{0,4}(?:三个月|一个月|久了).{0,6}(?:立起来|定型|塑形)|长期穿.{0,6}(?:收拢|塑形)",
        "承诺长期改变身形、脂肪移位或矫正胸型，高危",
    ),
    (
        "K-0003",
        "instant_exaggeration",
        "涉及不良导向及低俗元素",
        "high",
        _TEXT_FIELDS,
        r"Duang\s*Duang|一秒聚拢|立马集中|一下子饱满|凭空变大|胸一大|女人味十足|超模胸型|失身|失去安全感|你才没穿",
        "夸大即时塑形效果，或带低俗/暧昧暗示",
    ),
    (
        "K-0004",
        "quantified_claim",
        "服装配饰虚假效果误导",
        "medium",
        _TEXT_FIELDS,
        r"上薄\s*0?\.\d+|下厚\s*\d+(?:\.\d+)?|5\s*公分厚海绵|聚拢\s*三倍|比普通内衣.{0,6}聚|360\s*[°度]?\s*无死角|无死角强聚拢|胸掉到肚脐|掉到肚脐.{0,6}托",
        "量化/对比/夸张兜底承诺，夸大承诺效果",
    ),
    (
        "K-0005",
        "absolute_compare",
        "虚假夸大手段进行营销推广",
        "high",
        _TEXT_FIELDS,
        r"穿它一次.{0,6}穿不惯|别的内衣都穿不惯|内衣界的?爱马仕|医美级|治愈率|有效率\s*\d+%",
        "绝对化对比、拉踩或权威资质暗示",
    ),
    (
        "K-0006",
        "traffic_diversion",
        "违反相关平台规则",
        "high",
        _TEXT_FIELDS,
        r"私信.{0,6}(?:链接|微信|我拿)|加(?:我)?微信|加V|V信|vx|薇信|二维码|主页.{0,4}(?:有|拿)链接",
        "站外导流/私域导流，平台会处罚",
    ),
    (
        "K-0007",
        "promo_expiry",
        "广告宣传时间 / 活动已过期",
        "medium",
        _TEXT_FIELDS,
        r"\d{1,2}\s*月\s*\d{1,2}\s*[日号]",
        "含具体活动/上新日期，可能是已过期节点",
    ),
    (
        "K-0008",
        "extreme_word",
        "广告法极限词",
        "high",
        _TEXT_FIELDS,
        r"国家级|世界级|最高级|最佳|最好|最低价|最便宜|最强|最有效|第一名|销量第一|全网第一|NO\.?1|顶级|极品|唯一|独家|首个|万能|100%|百分之百|绝对|永久|根治|包治|彻底解决",
        "绝对化/极限用语，广告法高风险",
    ),
    (
        "K-0009",
        "real_person_underwear",
        "内衣产品不当使用真人素材",
        "high",
        _VISUAL_FIELDS,
        r"真人模特|真人出镜|仅穿内衣|只穿内衣|穿内衣展示|贴身内衣展示|内衣模特",
        "内衣类产品不得在入口图/视频中使用真人贴身素材",
    ),
    (
        "K-0010",
        "low_angle_body",
        "涉及不良导向及低俗元素",
        "high",
        _VISUAL_FIELDS,
        r"胸部特写|俯拍.{0,4}胸|低角度.{0,4}胸|特写.{0,4}胸部|突出胸部|透明.{0,4}(?:上衣|服饰)|擦边|挑逗|性感",
        "胸部特写、俯拍低角度或擦边视角易被拒审",
    ),
    (
        "K-0011",
        "copyright_celebrity",
        "肖像·版权",
        "high",
        _VISUAL_FIELDS,
        r"明星|影视片段|动漫形象|动漫角色|版权素材|某网红",
        "未经授权使用他人名义/肖像或影视动漫内容",
    ),
    (
        "K-0012",
        "superstition",
        "涉及封建迷信相关内容",
        "medium",
        _VISUAL_FIELDS,
        r"风水|算命|转运|辟邪|招财符|开光",
        "涉及封建迷信内容",
    ),
)

_SEED_SUGGESTIONS: dict[str, str] = {
    "K-0001": "杯型贴合，承托感很好，上身圆润饱满",
    "K-0002": "只保留面料、版型、杯型、肩带、贴合度等客观描述与主观穿着体验（如「侧比加高，包裹性好」）",
    "K-0003": "版型贴合，上身柔和有型，线条好看",
    "K-0004": "杯内厚薄分区设计，重心稳，自带承托结构；环绕式承托结构，贴合包裹，不容易跑杯",
    "K-0005": "上身体感舒服，是我很喜欢的一款产品",
    "K-0006": "去掉导流口播，改为平台内正常引导",
    "K-0007": "删除具体日期，改用不含日期的活动描述",
    "K-0008": "改为可核实的客观描述，去掉绝对化措辞",
    "K-0009": "改用纯产品静物图、面料工艺特写、3D 模型或示意图；避免真人贴身出镜",
    "K-0010": "规避胸部特写、俯拍、低角度镜头；外搭遮挡得体",
    "K-0011": "不使用明星/影视动漫形象，改用自有原创画面",
    "K-0012": "删除迷信表述",
}


def _has_table(name: str) -> bool:
    return bool(sa.inspect(op.get_bind()).has_table(name))


def _seed_rules() -> None:
    if not _has_table("teardown_compliance_rules"):
        return
    bind = op.get_bind()
    existing = bind.execute(
        sa.text("SELECT COUNT(*) FROM teardown_compliance_rules")
    ).scalar_one()
    if existing:
        return
    now = datetime(2027, 1, 2, tzinfo=UTC)
    rules_table = sa.table(
        "teardown_compliance_rules",
        sa.column("id", sa.String),
        sa.column("code", sa.String),
        sa.column("violation_type", sa.String),
        sa.column("risk_level", sa.String),
        sa.column("platforms", sa.JSON),
        sa.column("industries", sa.JSON),
        sa.column("match_type", sa.String),
        sa.column("terms", sa.JSON),
        sa.column("field_scope", sa.JSON),
        sa.column("basis_case", sa.Text),
        sa.column("safe_replacement", sa.String),
        sa.column("effective_from", sa.Date),
        sa.column("effective_to", sa.Date),
        sa.column("status", sa.String),
        sa.column("source_channel", sa.String),
        sa.column("source_ref", sa.String),
        sa.column("history_hits", sa.Integer),
        sa.column("maintainer_id", sa.String),
        sa.column("created_at", sa.DateTime(timezone=True)),
        sa.column("updated_at", sa.DateTime(timezone=True)),
    )
    rows = []
    for code, legacy_id, violation_type, risk_level, field_scope, pattern, basis in _SEED_RULES:
        rows.append(
            {
                "id": uuid.uuid5(uuid.NAMESPACE_URL, f"yufan:compliance-rule:{code}").hex,
                "code": code,
                "violation_type": violation_type,
                "risk_level": risk_level,
                "platforms": [],
                "industries": [],
                "match_type": "regex",
                "terms": [pattern],
                "field_scope": list(field_scope),
                "basis_case": basis,
                "safe_replacement": _SEED_SUGGESTIONS[code],
                "effective_from": None,
                "effective_to": None,
                "status": "active",
                "source_channel": "historical",
                "source_ref": legacy_id,
                "history_hits": 0,
                "maintainer_id": "",
                "created_at": now,
                "updated_at": now,
            }
        )
    op.bulk_insert(rules_table, rows)
    # 种子占用 K-0001..K-0012，编号序列必须推进到 13，否则后续新建/导入规则
    # 首次取号会再次生成 K-0001 撞唯一约束。
    seq_table = sa.table(
        "teardown_object_sequences",
        sa.column("kind", sa.String),
        sa.column("next_value", sa.Integer),
    )
    op.bulk_insert(seq_table, [{"kind": "K", "next_value": len(rows) + 1}])


def upgrade() -> None:
    op.create_table(
        "teardown_object_sequences",
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("next_value", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("kind", name=op.f("pk_teardown_object_sequences")),
    )
    op.create_table(
        "teardown_compliance_rules",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("code", sa.String(length=16), nullable=False),
        sa.Column("violation_type", sa.String(length=80), nullable=False),
        sa.Column("risk_level", sa.String(length=8), nullable=False),
        sa.Column("platforms", sa.JSON(), nullable=False),
        sa.Column("industries", sa.JSON(), nullable=False),
        sa.Column("match_type", sa.String(length=16), nullable=False),
        sa.Column("terms", sa.JSON(), nullable=False),
        sa.Column("field_scope", sa.JSON(), nullable=False),
        sa.Column("basis_case", sa.Text(), nullable=False),
        sa.Column("safe_replacement", sa.String(length=500), nullable=False),
        sa.Column("effective_from", sa.Date(), nullable=True),
        sa.Column("effective_to", sa.Date(), nullable=True),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("source_channel", sa.String(length=32), nullable=False),
        sa.Column("source_ref", sa.String(length=120), nullable=False),
        sa.Column("history_hits", sa.Integer(), nullable=False),
        sa.Column("maintainer_id", sa.String(length=32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_teardown_compliance_rules")),
        sa.UniqueConstraint("code", name="uq_teardown_compliance_rules_code"),
    )
    op.create_index(
        op.f("ix_teardown_compliance_rules_created_at"),
        "teardown_compliance_rules",
        ["created_at"],
        unique=False,
    )
    op.create_index(
        op.f("ix_teardown_compliance_rules_status"),
        "teardown_compliance_rules",
        ["status"],
        unique=False,
    )
    op.create_table(
        "teardown_compliance_checks",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("script_id", sa.String(length=32), nullable=False),
        sa.Column("version_id", sa.String(length=32), nullable=False),
        sa.Column("target_kind", sa.String(length=20), nullable=False),
        sa.Column("trigger", sa.String(length=16), nullable=False),
        sa.Column("rule_count", sa.Integer(), nullable=False),
        sa.Column("high", sa.Integer(), nullable=False),
        sa.Column("medium", sa.Integer(), nullable=False),
        sa.Column("low", sa.Integer(), nullable=False),
        sa.Column("passed", sa.Boolean(), nullable=False),
        sa.Column("created_by", sa.String(length=32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_teardown_compliance_checks")),
    )
    op.create_index(
        op.f("ix_teardown_compliance_checks_created_at"),
        "teardown_compliance_checks",
        ["created_at"],
        unique=False,
    )
    op.create_index(
        op.f("ix_teardown_compliance_checks_script"),
        "teardown_compliance_checks",
        ["script_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_teardown_compliance_checks_version"),
        "teardown_compliance_checks",
        ["version_id"],
        unique=False,
    )
    op.create_table(
        "teardown_compliance_hits",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("check_id", sa.String(length=32), nullable=False),
        sa.Column("rule_id", sa.String(length=32), nullable=False),
        sa.Column("risk_level", sa.String(length=8), nullable=False),
        sa.Column("segment_key", sa.String(length=8), nullable=False),
        sa.Column("field", sa.String(length=16), nullable=False),
        sa.Column("matched_text", sa.String(length=160), nullable=False),
        sa.Column("quote", sa.String(length=500), nullable=False),
        sa.Column("suggestion", sa.String(length=500), nullable=False),
        sa.Column("status", sa.String(length=12), nullable=False),
        sa.Column("resolved_by", sa.String(length=32), nullable=False),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_teardown_compliance_hits")),
    )
    op.create_index(
        op.f("ix_teardown_compliance_hits_check"),
        "teardown_compliance_hits",
        ["check_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_teardown_compliance_hits_created_at"),
        "teardown_compliance_hits",
        ["created_at"],
        unique=False,
    )
    op.create_table(
        "teardown_card_submissions",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("code", sa.String(length=16), nullable=False),
        sa.Column("script_id", sa.String(length=32), nullable=False),
        sa.Column("version_id", sa.String(length=32), nullable=False),
        sa.Column("platform", sa.String(length=60), nullable=False),
        sa.Column("account", sa.String(length=60), nullable=False),
        sa.Column("precheck_id", sa.String(length=32), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("submitted_by", sa.String(length=32), nullable=False),
        sa.Column("submitted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("result_by", sa.String(length=32), nullable=False),
        sa.Column("result_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("reject_text", sa.Text(), nullable=False),
        sa.Column("reject_attachments", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_teardown_card_submissions")),
        sa.UniqueConstraint("code", name="uq_teardown_card_submissions_code"),
    )
    op.create_index(
        op.f("ix_teardown_card_submissions_created_at"),
        "teardown_card_submissions",
        ["created_at"],
        unique=False,
    )
    op.create_index(
        op.f("ix_teardown_card_submissions_script"),
        "teardown_card_submissions",
        ["script_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_teardown_card_submissions_status"),
        "teardown_card_submissions",
        ["status"],
        unique=False,
    )
    op.create_index(
        op.f("ix_teardown_card_submissions_version"),
        "teardown_card_submissions",
        ["version_id"],
        unique=False,
    )
    _seed_rules()


def downgrade() -> None:
    for table_name in (
        "teardown_card_submissions",
        "teardown_compliance_hits",
        "teardown_compliance_checks",
        "teardown_compliance_rules",
        "teardown_object_sequences",
    ):
        if _has_table(table_name):
            op.drop_table(table_name)

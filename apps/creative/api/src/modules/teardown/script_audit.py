"""脚本合规/卡审检查（拼装生成用）。

规则来源：常规广告法违禁/极限词 + 内部两份卡审表
（「11.28-卡审点.xlsx」「素材卡审记录_卡审收集.csv」）沉淀的高频卡审表达与合规改写方向。
确定性正则，不调模型；命中即报「风险 + 合规建议」。

检查分两类字段：
- text：口播 / 台词（voiceover）；
- visual：画面提示词（visualPrompt），对应卡审表里的真人素材、低俗视角、版权、迷信等画面类拒审。
品牌词同时检查两类字段（旧品牌「雨范系」+ 当前竞品/产品名）。
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True, slots=True)
class AuditRule:
    rule_id: str
    category: str
    pattern: re.Pattern[str]
    risk: str
    suggestion: str
    field: str = "text"  # text（口播）/ visual（画面提示词）


def _rx(pattern: str) -> re.Pattern[str]:
    return re.compile(pattern, re.I)


#: 旧品牌（雨范系）一律不得出现在生成脚本里
OLD_BRAND_PATTERN = _rx(r"雨范|语梵|雨芳|羽范|羽凡|雨梵|雨凡|YUFAN")

AUDIT_RULES: tuple[AuditRule, ...] = (
    # ---------------- 口播 / 台词 ----------------
    AuditRule(
        rule_id="cup_upgrade",
        category="服装配饰虚假效果误导",
        pattern=_rx(
            r"[A-Ea-e]\s*升\s*[B-Ex]|升杯|升罩杯|聚出\s*[A-Ea-e]\s*罩杯|"
            r"穿出\s*[A-Ea-e]\s*杯|小胸.{0,6}穿出\s*[A-Ea-e]\s*杯|罩杯.{0,4}变大"
        ),
        risk="承诺罩杯变大、升级，属于虚假塑形效果",
        suggestion="杯型贴合，承托感很好，上身圆润饱满",
    ),
    AuditRule(
        rule_id="reshape_claim",
        category="服装配饰虚假效果误导",
        pattern=_rx(
            r"收副乳|收拢脂肪|收脂肪|收散胸|收胸|把胸收进去|副乳没了|外扩矫正|改善外扩|"
            r"矫正.{0,4}(?:胸型|外扩)|调整胸型|改变胸型|胸型.{0,4}(?:立起来|变好|矫正)|"
            r"久穿.{0,4}塑形|穿久了?定型|穿.{0,4}(?:三个月|一个月|久了).{0,6}(?:立起来|定型|塑形)|"
            r"长期穿.{0,6}(?:收拢|塑形)"
        ),
        risk="承诺长期改变身形、脂肪移位或矫正胸型，高危",
        suggestion="只保留面料、版型、杯型、肩带、贴合度等客观描述与主观穿着体验（如「侧比加高，包裹性好」）",
    ),
    AuditRule(
        rule_id="instant_exaggeration",
        category="涉及不良导向及低俗元素",
        pattern=_rx(
            r"Duang\s*Duang|一秒聚拢|立马集中|一下子饱满|凭空变大|胸一大|女人味十足|"
            r"超模胸型|失身|失去安全感|你才没穿"
        ),
        risk="夸大即时塑形效果，或带低俗/暧昧暗示",
        suggestion="版型贴合，上身柔和有型，线条好看",
    ),
    AuditRule(
        rule_id="quantified_claim",
        category="服装配饰虚假效果误导",
        pattern=_rx(
            r"上薄\s*0?\.\d+|下厚\s*\d+(?:\.\d+)?|5\s*公分厚海绵|聚拢\s*三倍|"
            r"比普通内衣.{0,6}聚|360\s*[°度]?\s*无死角|无死角强聚拢|胸掉到肚脐|掉到肚脐.{0,6}托"
        ),
        risk="量化/对比/夸张兜底承诺，夸大承诺效果",
        suggestion="杯内厚薄分区设计，重心稳，自带承托结构；环绕式承托结构，贴合包裹，不容易跑杯",
    ),
    AuditRule(
        rule_id="absolute_compare",
        category="虚假夸大手段进行营销推广",
        pattern=_rx(r"穿它一次.{0,6}穿不惯|别的内衣都穿不惯|内衣界的?爱马仕|医美级|治愈率|有效率\s*\d+%"),
        risk="绝对化对比、拉踩或权威资质暗示",
        suggestion="上身体感舒服，是我很喜欢的一款产品",
    ),
    AuditRule(
        rule_id="traffic_diversion",
        category="违反相关平台规则",
        pattern=_rx(r"私信.{0,6}(?:链接|微信|我拿)|加(?:我)?微信|加V|V信|vx|薇信|二维码|主页.{0,4}(?:有|拿)链接"),
        risk="站外导流/私域导流，平台会处罚",
        suggestion="去掉导流口播，改为平台内正常引导",
    ),
    AuditRule(
        rule_id="promo_expiry",
        category="广告宣传时间 / 活动已过期",
        pattern=_rx(r"\d{1,2}\s*月\s*\d{1,2}\s*[日号]"),
        risk="含具体活动/上新日期，可能是已过期节点",
        suggestion="删除具体日期，改用不含日期的活动描述",
    ),
    AuditRule(
        rule_id="extreme_word",
        category="广告法极限词",
        pattern=_rx(
            r"国家级|世界级|最高级|最佳|最好|最低价|最便宜|最强|最有效|第一名|销量第一|"
            r"全网第一|NO\.?1|顶级|极品|唯一|独家|首个|万能|100%|百分之百|绝对|永久|"
            r"根治|包治|彻底解决"
        ),
        risk="绝对化/极限用语，广告法高风险",
        suggestion="改为可核实的客观描述，去掉绝对化措辞",
    ),
    # ---------------- 画面提示词 ----------------
    AuditRule(
        rule_id="real_person_underwear",
        category="内衣产品不当使用真人素材",
        field="visual",
        pattern=_rx(r"真人模特|真人出镜|仅穿内衣|只穿内衣|穿内衣展示|贴身内衣展示|内衣模特"),
        risk="内衣类产品不得在入口图/视频中使用真人贴身素材",
        suggestion="改用纯产品静物图、面料工艺特写、3D 模型或示意图；避免真人贴身出镜",
    ),
    AuditRule(
        rule_id="low_angle_body",
        category="涉及不良导向及低俗元素",
        field="visual",
        pattern=_rx(r"胸部特写|俯拍.{0,4}胸|低角度.{0,4}胸|特写.{0,4}胸部|突出胸部|透明.{0,4}(?:上衣|服饰)|擦边|挑逗|性感"),
        risk="胸部特写、俯拍低角度或擦边视角易被拒审",
        suggestion="规避胸部特写、俯拍、低角度镜头；外搭遮挡得体",
    ),
    AuditRule(
        rule_id="copyright_celebrity",
        category="肖像·版权",
        field="visual",
        pattern=_rx(r"明星|影视片段|动漫形象|动漫角色|版权素材|某网红"),
        risk="未经授权使用他人名义/肖像或影视动漫内容",
        suggestion="不使用明星/影视动漫形象，改用自有原创画面",
    ),
    AuditRule(
        rule_id="superstition",
        category="涉及封建迷信相关内容",
        field="visual",
        pattern=_rx(r"风水|算命|转运|辟邪|招财符|开光"),
        risk="涉及封建迷信内容",
        suggestion="删除迷信表述",
    ),
)


def audit_script_shots(
    shots: Sequence[Mapping[str, Any]],
    *,
    brand_terms: Sequence[str] = (),
    allow_terms: Sequence[str] = (),
) -> list[dict[str, Any]]:
    """检查脚本分镜（creative 口径：voiceover / visualPrompt）；同镜同字段同规则只报一次。

    brand_terms 只放竞品名；allow_terms 是允许出现的自家产品词（brief.product_name），
    命中词落在 allow_terms 里就不算品牌违规。
    """
    hits: list[dict[str, Any]] = []
    seen: set[tuple[int, str, str]] = set()
    brands = [b.strip() for b in brand_terms if isinstance(b, str) and len(b.strip()) >= 2]
    allowed = [t.strip() for t in allow_terms if isinstance(t, str) and t.strip()]

    def is_allowed(matched: str) -> bool:
        return any(matched in term for term in allowed)

    def add(
        shot_index: int,
        field: str,
        rule_id: str,
        category: str,
        matched: str,
        risk: str,
        suggestion: str,
    ) -> None:
        key = (shot_index, field, rule_id)
        if key in seen:
            return
        seen.add(key)
        hits.append(
            {
                "shotIndex": shot_index,
                "field": field,
                "ruleId": rule_id,
                "category": category,
                "matched": matched[:60],
                "risk": risk,
                "suggestion": suggestion,
            }
        )

    for pos, shot in enumerate(shots, start=1):
        if not isinstance(shot, Mapping):
            continue
        try:
            shot_index = int(shot.get("index") or pos)
        except (TypeError, ValueError):
            shot_index = pos
        voiceover = str(shot.get("voiceover") or "")
        visual = str(shot.get("visualPrompt") or shot.get("visual_prompt") or "")
        for rule in AUDIT_RULES:
            text = voiceover if rule.field == "text" else visual
            if not text:
                continue
            match = rule.pattern.search(text)
            if match is None:
                continue
            add(
                shot_index,
                "voiceover" if rule.field == "text" else "visualPrompt",
                rule.rule_id,
                rule.category,
                match.group(0),
                rule.risk,
                rule.suggestion,
            )
        for field, text in (("voiceover", voiceover), ("visualPrompt", visual)):
            if not text:
                continue
            old = OLD_BRAND_PATTERN.search(text)
            if old is not None and not is_allowed(old.group(0)):
                add(
                    shot_index,
                    field,
                    "brand",
                    "品牌词",
                    old.group(0),
                    "出现旧品牌名，涉及侵权与卡审风险",
                    "删除品牌名，改用通用产品描述",
                )
                continue
            found = next(
                (brand for brand in brands if brand in text and not is_allowed(brand)), ""
            )
            if found:
                add(
                    shot_index,
                    field,
                    "brand",
                    "品牌词",
                    found,
                    "出现竞品/产品品牌名，涉及侵权与卡审风险",
                    "删除品牌名，改用通用产品描述",
                )
    return hits


def audit_messages(hits: Sequence[Mapping[str, Any]], *, limit: int = 6) -> str:
    """把命中整理成一段可读提示（重试提示 / 报错文案共用）。"""
    parts: list[str] = []
    for hit in hits[:limit]:
        parts.append(
            f"第{hit.get('shotIndex')}镜「{hit.get('matched')}」（{hit.get('risk')}；"
            f"建议：{hit.get('suggestion')}）"
        )
    if len(hits) > limit:
        parts.append(f"等共 {len(hits)} 处")
    return "；".join(parts)

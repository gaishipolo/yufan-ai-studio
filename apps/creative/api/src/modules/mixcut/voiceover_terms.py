"""口播词表（只读展示）：ASR 校对中反复出现的错误形式 → 正确形式。

第一版是**静态内容**（ADR-0010 决策 5）：无 DB、无编辑、无版本化；歧义项
备注「待确认」，不写成已定论。该表只用于展示，不参与 `normalize_sentence` /
`voiceover_conflict` 等判重链路，也不写入 ASR prompt。
"""

from __future__ import annotations

from modules.mixcut.schema import MixcutVoiceoverTermOut

VOICEOVER_TERMS: tuple[MixcutVoiceoverTermOut, ...] = (
    MixcutVoiceoverTermOut(
        wrong="羽饭 / 羽泛 / 羽范 / 羽繁 / 雨饭 / 与范",
        correct="雨范",
        note="品牌词；同一模型仍会出现多种形式；仅展示，不参与判重。",
    ),
    MixcutVoiceoverTermOut(
        wrong="重粉",
        correct="宠粉（待确认）",
        note="#9 校对稿仍保留「重粉」；不要自动替换；待确认。",
    ),
    MixcutVoiceoverTermOut(
        wrong="素形",
        correct="塑形（待确认）",
        note="#4/#7 校对稿写作「塑性」，与「塑形」存在歧义；待确认。",
    ),
    MixcutVoiceoverTermOut(
        wrong="双截大醋",
        correct="双节大促",
        note="促销词；来自 C0d 指定纠正表。",
    ),
    MixcutVoiceoverTermOut(
        wrong="巨龙 / 驻玉龙",
        correct="聚拢（待确认）",
        note="产品词；C0d 指定表未包含；仅展示，待确认。",
    ),
    MixcutVoiceoverTermOut(
        wrong="充粉",
        correct="待确认",
        note="C0d #4 校对稿写作「充粉」，正确形式待确认。",
    ),
    MixcutVoiceoverTermOut(
        wrong="塑性",
        correct="塑形（待确认）",
        note="C0d #4/#7 校对稿写作「塑性」，与 #6「塑形」冲突；待确认。",
    ),
)
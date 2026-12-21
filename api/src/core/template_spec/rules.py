"""规格的结构校验：不碰数据库、不碰资产库，只回答"这份规格本身合不合法"。

分成独立文件而不是塞进 `compile.py`：封装页在用户点"预检"时要能只校验结构
（还没填过任何素材），而 `compile` 需要一份完整填充。两者的入参不同，混在一起
会让"没有填充时的校验"变成一堆可选参数。
"""

from __future__ import annotations

import math
import re
from collections.abc import Mapping
from dataclasses import replace

from core.exceptions import BadRequest
from core.template_spec.models import (
    FRAME_CANDIDATE_MAX,
    FRAME_CANDIDATE_MIN,
    MAX_ALLOWED_MODELS,
    MAX_FRAME_PROMPT,
    MAX_FRAME_SLOTS,
    MAX_FRAME_TARGET_SLOTS,
    MAX_PROMPT,
    MAX_SLOT_TAGS,
    MAX_SLOTS,
    PACK_GROUP_TYPES,
    SLOT_TYPES,
    InputSlot,
    TemplateSpec,
)

#: 槽位 key：会出现在 `{{slot:key}}` 里，只允许下划线（连字符会让引用语法更难读）。
_KEY = re.compile(r"^[a-z][a-z0-9_]{0,39}$")
#: 规格 key：URL 段 + 运营可读，允许连字符（`product-swap-6036`）。
_SPEC_KEY = re.compile(r"^[a-z][a-z0-9_-]{0,39}$")
#: 规格里**不许**出现 `{{Text N}}`：文本槽位在第几份由槽位顺序决定，
#: 写死会在少选一份时错位。（`{{Mixed N}}` 不一样 —— 它现在是**作者的引用写法**，
#: 见 `MIXED_REF`。）
_TEXT_LITERAL = re.compile(r"\{\{\s*Text\s+\d+\s*\}\}")
#: 作者写的视觉槽位引用：`{{Mixed N}}`，N = 图片/成片槽位在**槽位顺序**里的序号。
#:
#: 这是 2026-11-19 改的：以前作者写 `{{slot:image_1}}`（内部 key），
#: 编号只在编译产物里出现。两者说的是同一件事，作者却要记两套写法 ——
#: 统一成 `{{Mixed N}}` 之后，作者写的和模型看到的是同一种东西。
#:
#: 编号按**槽位顺序**数（只数 `ref_mode == "mixed"` 的槽位）。注意它与编译产物
#: 里的编号**可能不同**：编译时若某个槽位填了 2 张，它占 1、2 两个号，后面的
#: 槽位整体后移。作者写的 `{{Mixed N}}` 指的是「第 N 个槽位」，展开成该槽位
#: 实际拿到的编号（可能是一串）。
MIXED_REF = re.compile(r"\{\{\s*Mixed\s+(\d+)(\*|\.\d+)?\s*\}\}")
#: 提示词里的槽位引用：**合法形态只有** `{{slot:key}}`。
#: 抓 key 是为了核对它有没有对应槽位 —— 引用一个已删掉的槽位，`compile` 才会报
#: 「引用了不存在的槽位」，而预检那一步会放行（它只管结构）。槽位可以删到 0，
#: 这条就更容易踩到，所以把判据提到结构校验里。
#:
#: 第二个捕获组是**历史修饰符**（`*` / `.N`）。一槽一素材之后它们不再合法，
#: 但正则仍要认出这段形状，才能让 `_validate_ref_modifier` 报出「整组 / 第 N 张
#: 已不支持」而不是一句「残留占位符」。`slot_ref_modes` 也保留这个形状，
#: 用来分析已发布的老版本。
#:
#: 注意 `findall` 在有两个组时返回**元组** —— 要 key 请用 `finditer` 取
#: `group(1)`（`slot_refs` / `slot_ref_modes` 就是这么做的）。
#: 槽位 key 与修饰符的**唯一字母表**：`compile.py` 从这两个串派生正则，
#: 前端 `promptTokens.ts` 目前仍手抄（F4/B3 的交界，待契约生成）。
SLOT_KEY_PATTERN = r"[a-z][a-z0-9_]{0,39}"
MODIFIER_PATTERN = r"\*|\.\d+"
#: 模型 id 的形状：与驱动目录里的 id 同一套（不允许空格/换行/大写）。
_MODEL_ID = re.compile(r"[a-z0-9][a-z0-9._:-]{0,79}")
SLOT_REF = re.compile(
    rf"\{{\{{\s*slot:({SLOT_KEY_PATTERN})({MODIFIER_PATTERN})?\s*\}}\}}"
)
#: 替换后还残留这种片段，说明引用写坏了（少括号、key 形状不对、编号位数超限等）。
#:
#: **必须容空格**：上面的 `SLOT_REF` 已经允许 `{{ slot:key }}`，那么坏掉的形态
#: 同样带空格（`{{ slot:Key }}`、`{{ slot:key.1234 }}`）。判据要是写成字面量
#: `"{{slot:"`，这些坏引用会同时躲过替换与残留检查 —— 原样进入供应商提示词，
#: 用户看到的是模型吐出一坨带大括号的乱码，而日志里什么线索都没有
#: （2026-11-15 审查 4.1）。
#:
#: **只在这里定义一次**（`compile.py` 从这里导入）：这个形状在
#: `rules` / `compile` / 前端 `specDraft.slotRefPattern` 三处各有一份，
#: 已经栽过三次（形状漂移 → 带空格的坏引用躲过检查 → 原样进供应商提示词）。
#: 再抄一份就是第四次。
LEFTOVER = re.compile(r"\{\{\s*slot:")


def ordered_slots(spec: TemplateSpec) -> tuple[InputSlot, ...]:
    """按 `position` 排好的槽位。编号与展开都按这个顺序算 —— 只在这里排。"""
    # 与 `compile.py` 的排序键一致（`position` 相同时按 key）——
    # 两处顺序一旦不同，作者写的 Mixed 3 与编译算出的编号就会指向不同槽位。
    return tuple(sorted(spec.slots, key=lambda slot: (slot.position, slot.key)))


def visual_slot_keys(spec: TemplateSpec) -> list[str]:
    """参与 `{{Mixed N}}` 编号的槽位 key（图片 / 成片），按槽位顺序。

    判据是 `ref_mode == "mixed"`：文本与音频是附加输入（`attachment`），
    不占视觉编号。这与 `compile.py` 里 `counter` 只在非 attachment 分支累加
    是**同一个判据** —— 两处漂移的表现是「作者写的 Mixed 3 指向了另一个槽位」。
    """
    return [slot.key for slot in ordered_slots(spec) if is_visual_slot(slot)]


def is_visual_slot(slot: InputSlot) -> bool:
    """这个槽位参与 `{{Mixed N}}` 编号吗。

    唯一判据：`ref_mode == mixed`。结构校验保证文本/音频只能是 attachment，
    所以这里不重复看 type —— 编译、发布闸、随机档都调这一处。
    """
    return slot.ref_mode == "mixed"


def is_optional_slot(slot: InputSlot) -> bool:
    """可选槽位（`min_count == 0`）：没有「没填」这个状态的槽位不在此列。"""
    return slot.min_count == 0


def is_user_slot(slot: InputSlot) -> bool:
    """使用者自己填的槽位（固定槽位的素材由作者钉死）。"""
    return slot.binding == "user"


def has_single_ref(text: str, key: str) -> bool:
    """这段文字里有指向 `key` 的单张插入点（`{{slot:key}}`，无修饰符）吗。"""
    return "" in slot_ref_modes(text).get(key, set())


def single_ref_counts(text: str) -> dict[str, int]:
    """每个槽位被**单张引用**了几次（整组 / 第 N 张不是插入点，不计）。"""
    counts: dict[str, int] = {}
    for match in SLOT_REF.finditer(text):
        key, modifier = match.group(1), match.group(2) or ""
        if modifier:
            continue
        counts[key] = counts.get(key, 0) + 1
    return counts


def is_rewritable_slot(slot: InputSlot, modes: Mapping[str, set[str]]) -> bool:
    """这个可选槽位能不能交给模型改写「未选时文案」。

    五条与前端 `randomness.rewritableSlotKeys` 同源：
    视觉槽位、可选、非固定、提示词里有单张插入点、原文非空。
    """
    return (
        is_visual_slot(slot)
        and is_optional_slot(slot)
        and slot.binding != "fixed"
        and "" in modes.get(slot.key, set())
        and bool(slot.empty_text.strip())
    )


def optional_slots_missing_fallback(spec: TemplateSpec) -> list[InputSlot]:
    """被提示词引用、但没写「未选时文案」的可选槽位。

    发布闸与编译共用同一判据：可选槽位被单张引用时，使用者不填素材就会走
    兜底文案；没有兜底文案的话，点生成才 400，而错误与「我没选素材」看不出关系。
    """
    modes = slot_ref_modes(spec.prompt)
    return [
        slot
        for slot in ordered_slots(spec)
        if slot.key in modes
        and is_visual_slot(slot)
        # type 一并看：坏数据把文本槽位写成 mixed 时，它仍然不该被要求兜底。
        and slot.type in ("image", "video")
        and is_optional_slot(slot)
        and is_user_slot(slot)
        and not slot.empty_text.strip()
    ]


def normalize_text_refs(text: str, spec: TemplateSpec, *, where: str) -> str:
    """把**一段文字**里的作者写法（`{{Mixed N}}`）换成内部写法（`{{slot:key}}`）。

    与 `normalize_refs` 同一套映射（按图片/成片槽位的顺序数），
    区别只是作用对象：**整份规格** vs **一段文字**。

    什么时候需要单独换算：使用者改写「未选时文案」时，那段字还没进规格，
    校验它却得先知道它引用的是哪个槽位。

    越界的编号当场报错：作者写 `{{Mixed 9}}` 而只有 3 个图片/成片槽位，
    这条引用永远解析不出来 —— 留着等到编译期才炸，错误会出现在别人点生成的时候。
    """
    keys = visual_slot_keys(spec)
    if not text or "Mixed" not in text:
        return text

    def repl(match: re.Match[str]) -> str:
        index = int(match.group(1))
        if not 1 <= index <= len(keys):
            marker = "{{Mixed " + str(index) + "}}"
            raise BadRequest(
                f"{where}里的 {marker} 找不到对应槽位："
                f"图片/成片槽位只有 {len(keys)} 个"
            )
        return f"{{{{slot:{keys[index - 1]}{match.group(2) or ''}}}}}"

    return MIXED_REF.sub(repl, text)


def normalize_refs(spec: TemplateSpec) -> TemplateSpec:
    """把作者写的 `{{Mixed N}}` 换算成内部的 `{{slot:key}}`（幂等）。

    校验、编译、`slot_ref_modes` 全都只认 `{{slot:key}}`。与其在每处各写一份
    解析，不如在**入口换算一次**：`validate_spec` / `compile_spec` /
    `_check_executable` 三个入口各调一次，后面的逻辑一个字都不用改。

    越界的 N 直接报错。作者写了 `{{Mixed 5}}` 而这里只有 3 个图片/成片槽位，
    等编译期才发现的话，错误会出现在**别人点生成**的时候 —— 那时他既不知道
    这份模板是谁写的，也看不出该怎么改。

    `random_prompt` **不归一**：随机档已改成模型改写兜底文案，这个字段是死数据；
    里面的旧写法不该继续让保存/编译失败（2026-11-28）。
    """
    def fix(text: str, where: str) -> str:
        return normalize_text_refs(text, spec, where=where)

    def name_of(slot: InputSlot) -> str:
        return slot.label.strip() or slot.key

    return replace(
        spec,
        prompt=fix(spec.prompt, "提示词"),
        slots=tuple(
            replace(
                slot,
                filled_text=fix(slot.filled_text, f"槽位「{name_of(slot)}」的选中时文案"),
                empty_text=fix(slot.empty_text, f"槽位「{name_of(slot)}」的未选时文案"),
            )
            for slot in spec.slots
        ),
    )



def _validate_ref_modifier(text: str, where: str) -> None:
    """这段文字里有**带修饰符**的槽位引用吗？

    一槽一素材（契约里 max_count 恒为 1），所以「整组引用」（{{slot:x*}}）与
    「第 N 张引用」（{{slot:x.2}}）这两种写法**不存在**。

    它们曾经有意义（多值槽位时代）：整组 = 「列出这组的编号」，第 N 张 = 「取
    编号列表里的第 N 个」。多值槽位下线后，这两种写法只剩坏处：

    - **整组引用会绕过「选中时文案」** —— 填了素材时直接插编号，作者在槽位
      卡片里写的那句措辞被无视；
    - **「第 N 张」在没填素材时必然报错**（一个槽位只有一张，哪来的第 2 张），
      而单张引用会走「未选时文案」兜底 —— 使用者看到的是一句莫名的话。

    所以直接拒，并说清是哪种写法、出现在哪。
    """
    for match in SLOT_REF.finditer(text):
        modifier = match.group(2)
        if not modifier:
            continue
        form = (
            "整组引用（*）"
            if modifier == "*"
            else f"第 {modifier[1:]} 张引用（{modifier}）"
        )
        raise BadRequest(
            f"{where}里的{form}不再支持：一个槽位只有一张素材，"
            "没有「整组 / 第 N 张」这种写法 —— 请改成单个引用"
        )


def validate_spec(spec: TemplateSpec) -> None:
    """校验槽位声明与提示词形状。任一不合法就抛 `BadRequest`（带可读原因）。

    入口先把作者写的 `{{Mixed N}}` 换算成 key（`normalize_refs`）：
    后面全部逻辑只认一种写法，不必到处兼容两套语法。
    """
    spec = normalize_refs(spec)
    if not _SPEC_KEY.match(spec.key):
        raise BadRequest(
            "模板 key 只能是小写字母开头、含小写字母/数字/下划线/连字符的 1~40 字"
        )
    if not spec.name.strip():
        raise BadRequest("模板名称不能为空")
    if not spec.model.strip():
        raise BadRequest("必须选择模型")
    _validate_allowed_models(spec.allowed_models)
    _validate_frame_template_config(spec)
    if len(spec.slots) > MAX_SLOTS:
        raise BadRequest(f"槽位不能超过 {MAX_SLOTS} 个")

    keys: set[str] = set()
    positions: set[int] = set()
    for slot in spec.slots:
        if not _KEY.match(slot.key):
            raise BadRequest(
                f"槽位 key 不合法：{slot.key!r}"
                f"（规则：小写字母开头，含小写字母/数字/下划线，1~40 字）"
            )
        if slot.key in keys:
            raise BadRequest(f"槽位 key 重复：{slot.key}")
        keys.add(slot.key)
        if slot.position in positions:
            raise BadRequest(f"槽位位置重复：{slot.position}")
        positions.add(slot.position)
        _validate_slot(slot)

    _validate_frame_refs(spec)
    _validate_groups(spec)

    _validate_prompt_text(
        spec.prompt,
        keys,
        "提示词",
        _attachment_slots(spec),
        {
            slot.key: (slot.label.strip() or slot.key)
            for slot in spec.slots
            if slot.type == "text"
        },
    )
    # 槽位文案里的引用同理（选中时文案的自引用也只允许单个引用）。

    _validate_slot_texts(spec)


def _attachment_slots(spec: TemplateSpec) -> dict[str, str]:
    """不能被提示词引用的槽位：附加输入（音频等）不参与编号。"""
    return {
        slot.key: (slot.label.strip() or slot.key)
        for slot in spec.slots
        if slot.ref_mode == "attachment" and slot.type != "text"
    }


def _validate_prompt_text(
    text: str,
    keys: set[str],
    name: str,
    attachments: dict[str, str],
    text_slots: dict[str, str] | None = None,
) -> None:
    """一段提示词的形状校验：引用都存在、不裸写 `{{Text N}}`、长度与空值。

    只用于主提示词。`random_prompt` 已不参与校验（随机档改成模型改写，字段是
    死数据），但历史行保留。
    """
    _validate_ref_modifier(text, name)
    # `{{Text N}}` 有更具体的解释，先判它；通用占位符检查会把这句话吞掉。
    if _TEXT_LITERAL.search(text):
        raise BadRequest(
            f"{name}不要直接写 {{{{Text N}}}}：文本槽位排第几由槽位顺序决定，"
            "写死会在少选一份时错位"
        )
    # 发布闸不能只查「引用的槽位存不存在」：`{{Mixed 2 *}}`、`{{Mixed2}}`
    # 这类形状解析不出来，`slot_refs` 一个都看不到，却会原样进供应商提示词。
    # 编译期也有残留检查，但那时错误现场在使用者点生成；这里提前到发布。
    if has_bad_placeholder(text):
        raise BadRequest(
            f"{name}里有无法解析的占位符（检查括号、Mixed 编号 / 槽位 key；"
            "整组 / 第 N 张写法已不支持）"
        )
    for ref in sorted(slot_refs(text)):
        if ref in attachments:
            raise BadRequest(
                f"{name}不能引用「{attachments[ref]}」：它是附加输入，不参与编号"
            )
        if ref not in keys:
            raise BadRequest(
                f"{name}引用了不存在的槽位「{ref}」：删槽位时要把它的引用一并删掉"
            )
    for key, label in (text_slots or {}).items():
        count = single_ref_counts(text).get(key, 0)
        if count > 1:
            raise BadRequest(
                f"{name}引用了文本槽位「{label}」{count} 次：一槽一素材，"
                "同一段文案只能插入一次"
            )
    if len(text) > MAX_PROMPT:
        raise BadRequest(f"{name}不能超过 {MAX_PROMPT} 字（现在 {len(text)}）")
    if not text.strip():
        raise BadRequest(f"{name}不能为空")


def _validate_allowed_models(models: tuple[str, ...]) -> None:
    """「允许选用的模型清单」的结构校验。

    只管**形状**（不碰目录）：模型 id 是否真的存在由 `_check_model` 在发布前查
    目录 —— 结构校验是纯函数，不碰 session。

    重复项要挡：同一个模型写两遍不会让使用者多一个选项，只会让清单看起来像
    「作者手滑」，而清单是要给人读的。
    """
    if len(models) > MAX_ALLOWED_MODELS:
        raise BadRequest(f"允许选用的模型不能超过 {MAX_ALLOWED_MODELS} 个")
    seen: set[str] = set()
    for model_id in models:
        if not model_id.strip():
            raise BadRequest("允许选用的模型 id 不能为空")
        if not _MODEL_ID.fullmatch(model_id):
            raise BadRequest(
                f"允许选用的模型 id 不合法：{model_id!r}"
                "（小写字母/数字开头，可含 . _ : -，最长 80）"
            )
        if model_id in seen:
            raise BadRequest(f"允许选用的模型重复：{model_id}")
        seen.add(model_id)


def has_bad_placeholder(text: str) -> bool:
    """这段文字里有**无法解析**的占位符吗（坏括号 / 坏 key / 畸形 Mixed）？

    不能只找 `{{slot:` 残留：`{{Mixed 2 *}}`、`{{Mixed2}}`、`{{Mixed}}`
    都不含 `slot:`，却会原样进供应商提示词。判据是「摘掉合法槽位引用后，
    还剩不剩花括号」—— 合法的 `{{Mixed N}}` 在调用前已经由 `normalize_refs`
    换成 `{{slot:key}}`，所以这里只需认一种合法形状。

    摘掉用同一个正则（`SLOT_REF`）：合法的形状只有一处定义，摘的时候
    用的形状与替换时一致，才不会出现「校验说合法、替换说非法」。
    """
    leftover = strip_valid_refs(text)
    return "{{" in leftover or "}}" in leftover


def slot_refs(prompt: str) -> list[str]:
    """提示词里引用了哪些槽位（去重、保序）。

    与结构校验、编译用的是**同一个**正则（`SLOT_REF`）：调用方问「这个提示词
    引用了谁」时不该自己再写一份形状 —— 写歪了就会出现「校验说没引用、
    编译说引用了」这种互相打架的结论（这个形状已经漂移过三次）。
    """
    return list(dict.fromkeys(match.group(1) for match in SLOT_REF.finditer(prompt)))


def slot_ref_modes(prompt: str) -> dict[str, set[str]]:
    """提示词里每个槽位被**哪种写法**引用了。

    返回 `{槽位key: {写法}}`。**新模板只有 `""`（单张引用）合法**；
    `"*"` / `".2"` 是历史写法，一槽一素材后由 `_validate_ref_modifier`
    直接拒。保留它们只是为了给老版本做分析时形状不漂移。

    单张引用是唯一插入点（填了素材插编号，没填插「未选时文案」）；因此
    「这个槽位有没有插入点」只需要看 `""` 是否存在。
    """
    modes: dict[str, set[str]] = {}
    for match in SLOT_REF.finditer(prompt):
        key, modifier = match.group(1), match.group(2) or ""
        modes.setdefault(key, set()).add(modifier)
    return modes


def inline_slot_ref(text: str, key: str, value: str) -> str:
    """把文本里所有指向 `key` 的槽位引用（含空格与修饰符）换成 `value`。

    用**同一个** `SLOT_REF` 逐匹配判断 key，而不是另写一份正则：形状只许一处
    定义（这条已经漂移过三次）。替换函数返回值而不是字符串模板 —— 正文里若
    有反斜杠或 `\\1`，交给 `re.sub` 的字符串替换会被当成反向引用解释掉。

    当前只用于发布时把**固定文本槽位**的正文写进提示词。文本正文不再经
    `{{Text N}}` / `textLibraryIds` 传递，也就不需要复用者对该素材有读取权限。
    """
    def repl(match: re.Match[str]) -> str:
        return value if match.group(1) == key else match.group(0)

    return SLOT_REF.sub(repl, text)


def is_always_filled(slot: InputSlot) -> bool:
    """这个槽位的素材**必定在**吗（因而它的编号必定存在）？

    两条都要：

    - **素材一定在**：必填（`min_count >= 1`）或已固定（`binding == "fixed"`）。
      可选槽位可能没人填 —— 那时它没有编号可指。
    - **参与编号**：只算图片 / 成片（`ref_mode == "mixed"`）。文本与音频是
      附加输入：文本另有一套 `{{Text N}}` 编号空间，音频根本没有编号。

    与前端 `specDraft.ts::isAlwaysFilled` 同一口径。
    """
    return slot.ref_mode == "mixed" and (
        slot.min_count >= 1 or slot.binding == "fixed"
    )


def always_filled_slot_keys(spec: TemplateSpec) -> frozenset[str]:
    """可以在槽位文案里被引用的槽位 key（见 `is_always_filled`）。"""
    return frozenset(slot.key for slot in spec.slots if is_always_filled(slot))


def strip_valid_refs(text: str) -> str:
    """去掉文字里**合法**的槽位引用，剩下的才是「看不懂的花括号」。

    给「这段文字里有没有塞了不该有的占位符」用：合法的引用摘掉之后，
    还剩下 `{{...}}` 就说明作者写了个认不出来的东西 —— 它会原样进提示词。
    """
    return SLOT_REF.sub("", text)



#: 一整段「默认描述」锚点：⟦e:key⟧…⟦/e⟧。
#: 段里的内容是**会变**的 —— 使用者给那个槽位选了素材，它就换成「选中时文案」；
#: 没选，才用「未选时文案」。所以段里的引用是**条件性**的。
#:
#: 正常提交路径里锚点已经被前端换成槽位引用了（defaultText.anchorsToRefs），
#: 后端收到的正文没有锚点。这里剥掉它只是**兜底**：万一收到带锚点的正文，
#: 别把段里的引用当成正文引用（那正是「必填槽位只写在框选段里」的那种漏网）。
_ANCHOR_SEGMENT_RE = re.compile(r"⟦e:[a-z][a-z0-9_]{0,39}⟧.*?⟦/e⟧", re.S)


def validate_required_slot_refs(spec: TemplateSpec) -> None:
    """「必定有素材」的槽位必须真的被提示词**正文**引用 —— 否则素材白传给供应商。

    只管**必填且使用者自己挑**的槽位（ref_mode=mixed、min_count>=1、binding=user）。
    已固定的槽位不管：素材由作者钉死，使用者不参与挑，点不点名是作者的选择
    （替换用的「原片」就常常不点名）。而提示词里不点名它，模型就不知道那张图是什么。

    **引用必须落在正文里**（框选的默认文本之外）：

    - 正文里出现过 → 永远在（那才是提示词的骨架）；
    - 只落在某个槽位的「未选时文案 / 选中时文案」里 → **不算数**。

    文案段里的引用为什么不算数（2026-11-27 收紧的一条）：

    - **未选时文案**：使用者给这一格挑了素材 → 它被「选中时文案」顶掉；
      使用者（自定义档）或模型（随机档）改写这一格 → 它被换掉，引用随时可以不见。
      而同一格只能二选一 —— 挑了素材就不会用改写后的文案，改了文案就不会用素材。
    - **选中时文案**：均衡 / 随机档压根不传可选素材，那一段根本不会被用到。

    所以「两段文案里都写了」也不行：只要其中一段能被丢掉，就等于没写。
    之前这里放过「未选时文案 ∩ 选中时文案」一条兜底 —— 那正是漏网的那种形态
    （两段都在 → 预检放行 → 使用者改写其中一段，引用当场消失）。
    """
    # 作者写的是 {{Mixed N}}，这里要的是 key 形态的引用 —— 先归一。
    spec = normalize_refs(spec)
    required = [
        slot
        for slot in spec.slots
        if slot.ref_mode == "mixed"
        and slot.min_count >= 1
        and slot.binding != "fixed"
    ]
    if not required:
        return

    def label_of(slot: InputSlot) -> str:
        return slot.label.strip() or slot.key

    # 正文：把「默认描述段」整段去掉 —— 那部分会变成槽位的「未选时文案」，
    # 落在那一格里的引用是**条件性**的，不算正文引用。
    body = _ANCHOR_SEGMENT_RE.sub(" ", spec.prompt)
    body_refs = set(slot_refs(body))
    # 各槽位的文案里出现过哪些引用（报错时要说清「它现在写在哪」）。
    in_texts: dict[str, list[str]] = {}
    for slot in spec.slots:
        for ref in set(slot_refs(slot.empty_text)) | set(slot_refs(slot.filled_text)):
            in_texts.setdefault(ref, []).append(label_of(slot))

    for slot in required:
        if slot.key in body_refs:
            continue
        where = sorted(set(in_texts.get(slot.key, [])))
        if where:
            raise BadRequest(
                f"槽位「{label_of(slot)}」是必填的，但提示词正文里没有引用它 —— "
                f"它只出现在「{'、'.join(where)}」的文案里"
                "（那段话会被另一段顶掉，也会被改写丢弃），这张图就没人引用了。"
                "请把它引用在正文里（不被框选的那部分）。"
            )
        raise BadRequest(
            f"槽位「{label_of(slot)}」是必填的（素材一定在），但提示词里没有引用它 —— "
            "这张图会原样传给供应商，模型却不知道它是什么。请在提示词正文里引用它。"
        )


def validate_optional_slot_refs(spec: TemplateSpec) -> None:
    """可选槽位**只能被框选**（2026-11-27）。

    ## 规则

    1. 正文里**单个引用**（{{slot:x}}，没有修饰符）某个可选槽位的次数
       **至多一处** —— 那一处就是它的插入点，也就是框选出来的那段。
       零处也合法：可选槽位没被引用、也没写未选时文案时，它本就不传素材
       （`test_可选槽位既没被引用也没有未选时文案_通过` 钉这条）。
    2. 可选槽位若写了「未选时文案」，这句话必须**来自正文里的框选段**
       （empty_text_from_anchor）。

    **只管单个引用**：整组引用（{{slot:x*}}）与第 N 张引用（{{slot:x.2}}）
    都不是插入点，不碰兜底文案，所以不在这里计数。它们本身在一槽一素材
    之后**已由 `_validate_ref_modifier` 全局拒绝**，不是「合法但不归这条管」。

    ## 为什么

    可选槽位（min_count == 0）在正文里的那个引用就是它的**插入点**：
    使用者填了素材 → 插编号；没填 → 插「未选时文案」。而「未选时文案」按设计
    是**正文里框选出来的那一段**（提交时那段让位成插入点，文字挪进
    empty_text）。

    于是「正文里指向某个可选槽位的引用」至多一处，有插入点时它就是框选段：

    - **多于一处** → 多出来的那处是「普通引用」（粘贴进来的）。库里两处长得
      一模一样，打开草稿时无从分辨哪一处才是那段默认描述（hydrateAnchors
      只能猜第一个）→ 作者原话被顶掉。
    - **零处** → 没有插入点，也就没有「没填素材时插哪句」这回事。此时
      empty_text 也必须为空（否则第 2 条会要求它来自框选段，而根本没有段）。

    ## 未选时文案必须来自框选段

    empty_text_from_anchor 为假（老数据，或作者当年在老界面手填的）→
    这句话在正文里没有对应的那一段 → 打开草稿时还原不了 → 作者原话会被顶掉。
    预检直接红，强制作者在正文里框选一次（消息里带上原来那句，可以照抄）。
    """
    spec = normalize_refs(spec)
    optional = [
        slot
        for slot in spec.slots
        if slot.ref_mode == "mixed"
        and slot.min_count == 0
        and slot.binding != "fixed"
    ]
    if not optional:
        return

    def label_of(slot: InputSlot) -> str:
        return slot.label.strip() or slot.key

    # 只看主提示词：random_prompt 已不参与编译（随机档改成模型改写），
    # 它在正文里写几处引用不影响任何一次生成。
    counts = single_ref_counts(spec.prompt)

    for slot in optional:
        name = label_of(slot)
        hits = counts.get(slot.key, 0)
        if hits > 1:
            raise BadRequest(
                f"槽位「{name}」是可选的，提示词里却有 {hits} 处单个引用它 —— "
                "可选槽位只能被引用一处（那一处是它的插入点）：请删掉多余的引用"
            )
        if slot.empty_text.strip() and not slot.empty_text_from_anchor:
            quoted = slot.empty_text.strip()[:60]
            raise BadRequest(
                f"槽位「{name}」的未选时文案「{quoted}」没有对应的正文段落 —— "
                "请在提示词里框选一段作为它的默认描述（可以照抄这句）；"
                "如果这一格本来就没被提示词引用，这句话用不上，删掉即可"
            )


def _validate_slot_texts(spec: TemplateSpec) -> None:
    """校验「选中时文案」与「未选时文案」。

    两条约束各管一件事：

    1. **`filled_text` 可以引用自己，也可以引用「必定有素材」的槽位**
       （必填 / 已固定，见 `is_always_filled`）。自引用（`{{slot:key}}`）
       是**推荐的写法** —— 「人物参考 {{slot:hero}}」里的那个编号就靠它派生成。

       引用**别的**槽位时，展开结果取决于那个槽位排在前面还是后面：编号按
       槽位顺序算，同一段文案在不同填充下会编译出不同结果。所以只放开
       **必定有素材**的那一类 —— 那种槽位的编号永远存在，展开结果稳定；
       可选槽位可能没人填，那时就真的没有编号可指。

    2. **`empty_text` 同样可以引用「必定有素材」的槽位**，但**不能引用自己**。

       原先这里一律禁止，理由是「没填素材时没有编号可指」—— 但那句话只对
       **这一格自己**成立：文字里提的**别的**槽位若是必填 / 已固定，它的
       编号一直存在，引用它完全成立。拿「必填插槽的编号」说事，是把两件事
       混成一件，于是「这段话里提一下必填槽位的素材」这种写法被一起禁掉了。

       引用自己仍然禁止：这段话用的正是「使用者没给这一格挑素材」的时候，
       这一格自己那时没有素材、没有编号。

    还有一条**不是**校验、而是**形状对齐**：可选槽位（`min_count == 0`）
    在提示词里被引用时，如果既没有 `empty_text` 也没有「整组引用」的写法，
    那么使用者不填素材就会在编译期报错。这条**不在这里拦** —— 草稿允许
    写一半（`validate_spec` 也被保存草稿调用），拦了会逼作者先想清楚
    兜底文案再保存。真正的闸门在发布（`_check_executable`）与编译期。

    ## 第三条：必填槽位不许带两段文案

    **必填 = 素材一定在 = 直接插编号**（`compile.py` 的既有行为）。必填槽位
    根本没有「没素材」这个状态，所以两段文案对它**没有意义**：
    - `empty_text` 永远不会用到（不填素材在编译期就直接报错）；
    - `filled_text` 是在「素材一定在」的前提下给编号换个说法 ——
      那等于「必填槽位也能自定义措辞」，与「必填 = 直接插编号」这条
      简单规则冲突，而且作者会为了它去记「哪些槽位能写文案」。

    这里**报错而不是静默忽略**：作者在界面上把槽位从「可选」切成「必填」，
    之前写的文案就没用了 —— 如果后端默默丢掉，用户会以为「我写了文案怎么
    没生效」；如果后端默默保留并照用，那条文案就在必填槽位上悄悄生效，
    与界面上说的「必填 = 直接插编号」不符。两头都比报错更坏。
    界面在切成必填时也会主动清掉并提示（见 `SpecWorkspace.patchSlot`）。
    """
    always_filled = always_filled_slot_keys(spec)
    attachments = _attachment_slots(spec)
    for slot in spec.slots:
        label = slot.label.strip() or slot.key
        if slot.min_count >= 1 and (slot.filled_text.strip() or slot.empty_text.strip()):
            raise BadRequest(
                f"槽位「{label}」是必填的（最少数 {slot.min_count}），"
                "不能写「选中时文案 / 未选时文案」："
                "必填槽位一定有素材，提示词里直接插入素材编号。"
                "要让素材可以被省略，请把它改成「可选」。"
            )
        if slot.filled_text:
            _validate_ref_modifier(slot.filled_text, f"槽位「{label}」的选中时文案")
            for ref in sorted(slot_refs(slot.filled_text)):
                if ref in attachments:
                    raise BadRequest(
                        f"槽位「{label}」的选中时文案不能引用「{attachments[ref]}」："
                        "它是附加输入，不参与编号"
                    )
                if ref != slot.key and ref not in always_filled:
                    raise BadRequest(
                        f"槽位「{label}」的选中时文案引用了「{ref}」："
                        "它只能引用自己，或引用必定有素材的槽位（必填 / 已固定）—— "
                        "可选槽位可能没人填，那时没有编号可指"
                    )
            if has_bad_placeholder(slot.filled_text):
                raise BadRequest(
                    f"槽位「{label}」的选中时文案里有无法解析的槽位引用"
                    "（检查括号与槽位 key）"
                )
        if slot.empty_text:
            _validate_ref_modifier(slot.empty_text, f"槽位「{label}」的未选时文案")
            # 未选时文案**不能引用自己**：它用的正是「这一格没素材」的时候。
            refs = [
                ref
                for ref in sorted(slot_refs(slot.empty_text))
                if ref != slot.key and ref not in always_filled
            ]
            blocked = [ref for ref in refs if ref in attachments]
            if blocked:
                raise BadRequest(
                    f"槽位「{label}」的未选时文案不能引用「{attachments[blocked[0]]}」："
                    "它是附加输入，不参与编号"
                )
            if refs:
                raise BadRequest(
                    f"槽位「{label}」的未选时文案引用了「{'、'.join(refs)}」："
                    "只能引用必定有素材的槽位（必填 / 已固定）—— "
                    "可选槽位可能没人填，那时没有编号可指"
                )
            if slot.key in slot_refs(slot.empty_text):
                raise BadRequest(
                    f"槽位「{label}」的未选时文案不能引用它自己："
                    "这段话用的正是「使用者没给这一格挑素材」的时候"
                )
            if has_bad_placeholder(slot.empty_text):
                raise BadRequest(
                    f"槽位「{label}」的未选时文案里有无法解析的槽位引用"
                    "（检查括号与槽位 key）"
                )


def _validate_groups(spec: TemplateSpec) -> None:
    """封装容器的两条结构约束。

    1. **容器 key 形状**：与槽位 key 同一套（会出现在前端的状态与 DOM 里）。
    2. **成员必须相邻**：容器的顺序由「第一个成员的位置」决定，中间的成员被
       拖出去之后，容器在界面上会断开成两截 —— 而 `{{Mixed N}}` 仍按 `position`
       排，作者看到的顺序与实际编号不一致。所以宁可当场拒，也不让界面出现
       「看起来是两段、编号却连着」的结构。

    其它约束（成员必须来自包、只能是图片/视频）在 `_validate_slot` 里逐条判。
    """
    ordered = ordered_slots(spec)
    runs: dict[str, list[int]] = {}
    for index, slot in enumerate(ordered):
        if not slot.group:
            continue
        if not _KEY.match(slot.group):
            raise BadRequest(f"封装容器的 key 不合法：{slot.group}")
        runs.setdefault(slot.group, []).append(index)
    for group_key, indexes in runs.items():
        if indexes != list(range(indexes[0], indexes[-1] + 1)):
            names = "、".join(ordered[index].key for index in indexes)
            raise BadRequest(
                f"封装容器「{group_key}」里的槽位必须挨在一起（现在被别的槽位隔开了）："
                f"{names}"
            )


def _validate_frame_template_config(spec: TemplateSpec) -> None:
    if not FRAME_CANDIDATE_MIN <= spec.frame_candidate_count <= FRAME_CANDIDATE_MAX:
        raise BadRequest(
            f"帧候选数必须在 {FRAME_CANDIDATE_MIN}~{FRAME_CANDIDATE_MAX} 之间"
        )
    if spec.frame_image_model and (
        len(spec.frame_image_model) > 80
        or not _MODEL_ID.fullmatch(spec.frame_image_model)
    ):
        raise BadRequest(
            f"帧生图模型 id 不合法：{spec.frame_image_model!r}"
            "（小写字母/数字开头，可含 . _ : -，最长 80）"
        )


def _validate_frame_refs(spec: TemplateSpec) -> None:
    """帧槽的跨槽位约束：数量、引用对象、被引用目标槽必须必填。"""
    frame_slots = [slot for slot in spec.slots if slot.frame is not None]
    if len(frame_slots) > MAX_FRAME_SLOTS:
        raise BadRequest(f"帧插槽最多 {MAX_FRAME_SLOTS} 个")
    if not frame_slots:
        return
    by_key = {slot.key: slot for slot in spec.slots}
    required_targets: dict[str, str] = {}
    for slot in frame_slots:
        frame = slot.frame
        if frame is None:
            continue
        video_slot = by_key.get(frame.video_slot_key)
        if (
            video_slot is None
            or video_slot.frame is not None
            or video_slot.type != "video"
            or video_slot.binding != "fixed"
            or not video_slot.asset_id
        ):
            raise BadRequest(
                f"帧插槽「{slot.key}」的原视频槽位不存在或不是固定视频"
            )
        target_keys = tuple(frame.target_slot_keys)
        if not target_keys:
            raise BadRequest(f"帧插槽「{slot.key}」至少需要一个目标参考图槽位")
        if len(target_keys) > MAX_FRAME_TARGET_SLOTS:
            raise BadRequest(
                f"帧插槽「{slot.key}」最多引用 {MAX_FRAME_TARGET_SLOTS} 个目标参考图槽位"
            )
        if len(set(target_keys)) != len(target_keys):
            raise BadRequest(f"帧插槽「{slot.key}」的目标参考图槽位不能重复")
        for target_key in target_keys:
            target_slot = by_key.get(target_key)
            if (
                target_slot is None
                or target_slot.frame is not None
                or target_slot.type != "image"
                or target_slot.binding != "user"
            ):
                raise BadRequest(f"帧插槽「{slot.key}」的目标参考图槽位无效：{target_key}")
            required_targets.setdefault(target_slot.key, slot.key)
    for target_key in required_targets:
        target_slot = by_key[target_key]
        if target_slot.min_count < 1:
            label = target_slot.label.strip() or target_slot.key
            raise BadRequest(
                f"参考图槽位「{label}」被帧插槽引用，必须设为必填"
            )


def _validate_slot(slot: InputSlot) -> None:
    if slot.frame is not None:
        frame = slot.frame
        if (
            slot.type != "image"
            or slot.binding != "user"
            or slot.ref_mode != "mixed"
            or slot.min_count != 1
            or slot.max_count != 1
            or slot.group
            or slot.filled_text.strip()
            or slot.empty_text.strip()
        ):
            raise BadRequest(f"帧插槽「{slot.key}」必须是必填的图片用户槽")
        if not math.isfinite(frame.time_sec) or frame.time_sec < 0:
            raise BadRequest(
                f"帧插槽「{slot.key}」的时间点必须是不小于 0 的有限数字"
            )
        if not frame.prompt.strip():
            raise BadRequest(f"帧插槽「{slot.key}」的提示词不能为空")
        if len(frame.prompt) > MAX_FRAME_PROMPT:
            raise BadRequest(
                f"帧插槽「{slot.key}」的提示词不能超过 {MAX_FRAME_PROMPT} 字"
            )
    if slot.type not in SLOT_TYPES:
        raise BadRequest(f"槽位「{slot.key}」的类型无效：{slot.type}")
    # 音频与文本都不该占视觉编号：执行器按位置取图/视频，塞进去会让编号整体偏移。
    if slot.type == "audio" and slot.ref_mode != "attachment":
        raise BadRequest(f"音频槽位「{slot.key}」必须是附加输入（refMode=attachment）")
    if slot.type == "text" and slot.ref_mode != "attachment":
        raise BadRequest(f"文本槽位「{slot.key}」必须是附加输入（refMode=attachment）")

    # 在封装容器里 = 只能从封装包取，而包只对**用户填的图片/视频**有意义：
    # - 固定槽位是作者钉死的一张，没有「从哪挑」这回事（要钉就钉那张素材）；
    # - 文本/音频各有各的选择器，不参与 `{{Mixed N}}` 分发，包里没有它们的位置。
    if slot.group:
        if slot.binding != "user":
            raise BadRequest(
                f"槽位「{slot.key}」在封装容器里，只能是「用户填」："
                "固定槽位钉的是一张具体素材，放进容器等于把那句话删掉"
            )
        if slot.type not in PACK_GROUP_TYPES:
            raise BadRequest(
                f"槽位「{slot.key}」是{slot.type}，不能放进封装容器："
                "只有图片/视频参与编号分发，包里没有文本/音频的位置"
            )

    if slot.binding == "fixed" and not slot.asset_id:
        raise BadRequest(f"槽位「{slot.key}」固定素材时必须提供 assetId")
    if slot.binding == "user" and slot.asset_id:
        raise BadRequest(f"槽位「{slot.key}」由用户选择时不能预置 assetId")
    if slot.min_count < 0 or slot.max_count < 1:
        raise BadRequest(f"槽位「{slot.key}」的数量范围无效")
    if slot.min_count > slot.max_count:
        raise BadRequest(f"槽位「{slot.key}」的最小数量不能大于最大数量")
    # 一槽一张在**写入契约**收紧（spec_schema 的 le=1），这里不重复拒：
    # 编译算法仍支持多值（test_template_spec_compile.py 守卫它的正确性），
    # 那些用例就是靠直接构造 InputSlot 绕过契约层来测的。真实用户写不进
    # 多值 spec，所以入口已经封死，不需要在这里再挡一道。
    if slot.type == "audio" and slot.binding == "user" and slot.max_count > 3:
        raise BadRequest(f"音频槽位「{slot.key}」最多 3 段")
    # 标签只约束候选集，不参与编译；这里只拦"明显不是 id 的字符串"，
    # 不查库（结构校验是纯函数，不碰 session）。
    if len(slot.tag_ids) > MAX_SLOT_TAGS:
        raise BadRequest(f"槽位「{slot.key}」最多圈 {MAX_SLOT_TAGS} 个标签")
    for tag_id in slot.tag_ids:
        if not tag_id or len(tag_id) > 32 or any(c.isspace() for c in tag_id):
            raise BadRequest(f"槽位「{slot.key}」的标签 id 不合法")

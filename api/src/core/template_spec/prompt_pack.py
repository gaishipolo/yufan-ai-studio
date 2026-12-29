"""把「拆解复刻生成的提示词」转成模板草稿（`TemplateSpecIn` 形状）。

拆解侧「镜头 → 提示词」的产物：
- `video_prompt`：整段成片提示词，参考图用自然语言写「参考图1（产品正面图）…」；
- `reference_slots`：`[{index, role, note}]`，只声明有几张参考图、各叫什么。

模板库要求的是「槽位 + `{{slot:key}}` 引用」：必填用户槽位必须在正文里被引用，
发布前还要圈候选标签。本模块只做纯转换（不落库、不校验模型）：

1. 每条参考槽位声明 → 一个必填的用户图片槽位（一槽一张、`refMode=mixed`）；
2. 正文里的「参考图N（角色）」按序号替换成 `{{slot:<key>}}`（编译时由
   `compile_spec` 按槽位顺序展开成 `{{Mixed N}}`，工作台编辑器打开时也会
   统一回作者写法 `{{Mixed N}}`）。

对不上的情况（正文提到「参考图N」但参考槽位里没有第 N 条；声明了参考槽位但正文
一次都没引用）一律抛 `ValueError`，让人在封装前就看到原因。
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import Any

#: 槽位 key 的合法形状（与 `core.template_spec.rules._KEY` 同一套）。
_SLOT_KEY_RE = re.compile(r"^[a-z][a-z0-9_]{0,39}$")
#: 模板 key 的合法形状（与 `core.template_spec.rules._SPEC_KEY` 同一套）。
_SPEC_KEY_RE = re.compile(r"^[a-z][a-z0-9_-]{0,39}$")
#: 正文里任意「参考图N」的残留检查（替换完成后不应再有数字指代）。
_REF_ANY = re.compile(r"参考图\s*(\d+)")
#: 本转换只生成参考图槽位，生成模型看不到参考视频/拆解报告；正文出现这些指代即无法执行。
_DANGLING_VIDEO_REF_RE = re.compile(
    r"参考视频|原视频|原片|参考片|源视频|原始视频|视频原片|参考素材|原素材|参考报告|拆解报告"
    r"|沿用参考(?:视频|原视频|原片|视频原片|素材)?(?!图)"
)

#: 每条参考槽位的角色 → 槽位 key 的词表（顺序即优先级：服装先于人物）。
_ROLE_KEY_RULES: tuple[tuple[tuple[str, ...], str], ...] = (
    (("服装", "服饰", "穿搭", "造型"), "outfit_ref"),
    (("三视图", "侧面", "背面", "细节", "局部", "其他视角"), "product_extra"),
    (("产品", "主图"), "product_image"),
    (("人物", "角色", "模特", "主角"), "character_ref"),
    (("场景", "背景"), "scene_ref"),
)


def _slot_key_for(role: str, index: int, taken: set[str]) -> str:
    base = ""
    for words, key in _ROLE_KEY_RULES:
        if any(word in role for word in words):
            base = key
            break
    if not base:
        base = f"image_{index}"
    key = base
    n = 2
    while key in taken or not _SLOT_KEY_RE.match(key):
        key = f"{base}_{n}"
        n += 1
    taken.add(key)
    return key


def _rewrite_prompt(prompt: str, index_to_key: Mapping[int, str]) -> str:
    text = prompt
    for index in sorted(index_to_key, reverse=True):
        key = index_to_key[index]
        pattern = re.compile(
            rf"参考图\s*{index}(?!\d)\s*(?:（[^）]{{0,40}}）|\([^)]{{0,40}}\))?"
        )
        text = pattern.sub("{{slot:" + key + "}}", text)
    return text


def build_prompt_template_payload(
    *,
    key: str,
    name: str,
    description: str,
    model: str,
    params: Mapping[str, Any],
    prompt: str,
    reference_slots: Sequence[Mapping[str, Any]],
    slot_tag_ids: Mapping[str, Sequence[str]] | None = None,
) -> dict[str, Any]:
    """生成 `TemplateSpecIn`（camelCase）形状的 payload；不合法抛 `ValueError`。"""

    spec_key = (key or "").strip()
    if not _SPEC_KEY_RE.match(spec_key):
        raise ValueError("模板 key 只能是小写字母开头、含小写字母/数字/下划线/连字符的 1~40 字")
    spec_name = (name or "").strip()
    if not spec_name:
        raise ValueError("模板名称不能为空")
    if len(spec_name) > 160:
        raise ValueError("模板名称不能超过 160 字")
    body = (prompt or "").strip()
    if not body:
        raise ValueError("还没有提示词，不能封装为模板")
    if not (model or "").strip():
        raise ValueError("必须选择模型")
    plain = re.sub(r"“[^”]*”", "“”", body)
    dangling = list(dict.fromkeys(m.group(0) for m in _DANGLING_VIDEO_REF_RE.finditer(plain)))
    if dangling:
        raise ValueError(
            "提示词正文引用了视频生成模型看不到的内容（"
            + "、".join(dangling[:6])
            + "），但模板只有参考图槽位；请改写成具体的场景、人物、服装描述后再封装"
        )

    tags_by_index: dict[str, list[str]] = {}
    for raw_index, raw_tags in (slot_tag_ids or {}).items():
        seen: list[str] = []
        for tag in raw_tags or []:
            value = str(tag).strip()
            if value and value not in seen:
                seen.append(value)
        if seen:
            tags_by_index[str(raw_index).strip()] = seen[:20]

    slots: list[dict[str, Any]] = []
    index_to_key: dict[int, str] = {}
    taken: set[str] = set()
    for position, raw in enumerate(reference_slots or []):
        if not isinstance(raw, Mapping):
            continue
        try:
            declared = int(raw.get("index") or 0)
        except (TypeError, ValueError):
            declared = 0
        index = declared if declared > 0 else position + 1
        role = str(raw.get("role") or "").strip() or f"参考图{index}"
        label = role[:80]
        slot_key = _slot_key_for(role, index, taken)
        index_to_key[index] = slot_key
        slots.append(
            {
                "key": slot_key,
                "type": "image",
                "binding": "user",
                "refMode": "mixed",
                "minCount": 1,
                "maxCount": 1,
                "label": label,
                "position": position,
                "tagIds": tags_by_index.get(str(index), []),
            }
        )

    rewritten = _rewrite_prompt(body, index_to_key)

    leftover = sorted({int(match.group(1)) for match in _REF_ANY.finditer(rewritten)})
    if leftover:
        mentioned = "、".join(f"参考图{n}" for n in leftover)
        raise ValueError(
            f"提示词正文提到了 {mentioned}，但参考槽位里只能对应到 {len(index_to_key)} 张参考图"
        )

    missing: list[str] = []
    for index, slot_key in sorted(index_to_key.items()):
        if f"{{{{slot:{slot_key}}}}}" not in rewritten:
            role = next(
                (slot["label"] for slot in slots if slot["key"] == slot_key), slot_key
            )
            missing.append(f"参考图{index}（{role}）")
    if missing:
        raise ValueError(
            "这些参考槽位在提示词正文里没有被引用，无法生成必填槽位："
            + "、".join(missing)
            + "。请先在正文里写明对应参考图，或删掉该参考槽位"
        )

    return {
        "key": spec_key,
        "name": spec_name,
        "description": (description or "").strip()[:2000],
        "model": (model or "").strip(),
        "params": {k: v for k, v in dict(params or {}).items() if v is not None},
        "prompt": rewritten,
        "slots": slots,
        "revision": None,
    }


__all__ = ["build_prompt_template_payload"]

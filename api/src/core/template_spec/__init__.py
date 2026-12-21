"""模板规格的**跨模块词汇**：槽位、规格、编译结果。

## 为什么在 core

三处都要用同一套形状，而它们互相不能 import：

- `modules/template_pack`（封装定表）产出 `TemplateSpec`；
- 前端经 `compile` 拿到执行请求（`CompiledRequest` 的 JSON 形态）；
- 模板库填表页读 `compile` 的出参，按「请求体形状」摊平后提交。

与资产库封装词表的分工：那边是"用途词表"这类静态规则（归资产库模块），这边是
"规格长什么样 + 怎么算编号"。都不放 `core/ports/`——ports 回答「谁来实现」，
这里没有实现者、只有数据与纯函数。
"""

from core.template_spec.compile import compile_spec
from core.template_spec.models import (
    EXECUTION_PROMPT_LIMIT,
    FRAME_CANDIDATE_MAX,
    FRAME_CANDIDATE_MIN,
    MAX_ALLOWED_MODELS,
    MAX_FRAME_PROMPT,
    MAX_FRAME_SLOTS,
    MAX_FRAME_TARGET_SLOTS,
    MAX_PROMPT,
    MAX_SLOT_REFS,
    MAX_SLOT_TAGS,
    MAX_SLOTS,
    PACK_GROUP_TYPES,
    PROMPT_LIMITS_BY_CAPABILITY,
    CompiledRequest,
    FilledAsset,
    FilledSlot,
    FrameSpec,
    InputSlot,
    RefMode,
    SlotBinding,
    SlotType,
    SpecGroup,
    TemplateSpec,
    prompt_limit_for_capability,
)
from core.template_spec.rules import (
    always_filled_slot_keys,
    has_single_ref,
    inline_slot_ref,
    is_always_filled,
    is_optional_slot,
    is_rewritable_slot,
    is_user_slot,
    is_visual_slot,
    normalize_refs,
    normalize_text_refs,
    optional_slots_missing_fallback,
    ordered_slots,
    single_ref_counts,
    slot_ref_modes,
    slot_refs,
    strip_valid_refs,
    validate_optional_slot_refs,
    validate_required_slot_refs,
    validate_spec,
)

__all__ = [
    "EXECUTION_PROMPT_LIMIT",
    "FRAME_CANDIDATE_MAX",
    "FRAME_CANDIDATE_MIN",
    "MAX_FRAME_PROMPT",
    "MAX_FRAME_SLOTS",
    "MAX_FRAME_TARGET_SLOTS",
    "always_filled_slot_keys",
    "has_single_ref",
    "is_always_filled",
    "is_optional_slot",
    "is_rewritable_slot",
    "is_user_slot",
    "is_visual_slot",
    "normalize_text_refs",
    "optional_slots_missing_fallback",
    "ordered_slots",
    "single_ref_counts",
    "prompt_limit_for_capability",
    "strip_valid_refs",
    "MAX_ALLOWED_MODELS",
    "MAX_PROMPT",
    "MAX_SLOTS",
    "MAX_SLOT_REFS",
    "MAX_SLOT_TAGS",
    "PROMPT_LIMITS_BY_CAPABILITY",
    "CompiledRequest",
    "FilledAsset",
    "FilledSlot",
    "FrameSpec",
    "InputSlot",
    "PACK_GROUP_TYPES",
    "RefMode",
    "SlotBinding",
    "SlotType",
    "SpecGroup",
    "TemplateSpec",
    "compile_spec",
    "inline_slot_ref",
    "normalize_refs",
    "slot_ref_modes",
    "slot_refs",
    "validate_optional_slot_refs",
    "validate_required_slot_refs",
    "validate_spec",
]

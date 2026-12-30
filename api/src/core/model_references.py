"""运行期「模型引用」配置的**共享键**（不含业务实现）。

随机改写（`modules.template_pack`）与素材分类生产配置（`modules.mixcut`）都各存
着一个平台模型 id。供应商改名 / 旧 default 迁移必须把这些引用一起改掉：不改不会
报错，只会在下一次调用时「配置还在、模型没了」——配置页看起来一切正常，分类任务
和随机档默默指向一个不存在的供应商前缀。

键与字段名放在 core，是因为**迁移方**（`modules.llm_config`）与**所有方**
（`modules.template_pack` / `modules.mixcut`）都要认同一份，而业务模块之间不许
互相 import（`test_modules_do_not_import_each_other`）。本文件原先只服务随机
改写（`core/random_rewrite.py`），加了第二份引用后按职责改名。
"""

from __future__ import annotations

RANDOM_REWRITE_META_KEY = "llm.random_rewrite"
CLASSIFICATION_SETTINGS_META_KEY = "mixcut.classification.settings"
#: 创意拆解工作台：每项 LLM 功能一个键（键 → 功能 key 的映射在 teardown 模块维护），
#: 每个键的值里都有 `model` 字段，供应商改名时要一起迁移。
TEARDOWN_LLM_META_KEYS: tuple[str, ...] = (
    "teardown.llm.translate",
    "teardown.llm.visual",
    "teardown.llm.macro",
    "teardown.llm.compare",
    "teardown.llm.insight",
    "teardown.llm.insight_agent",
    "teardown.llm.script",
    "teardown.llm.prompt",
    "teardown.llm.assemble",
)

#: (app_meta 键, 存模型 id 的字段)。新增一份「存模型 id 的配置」只在这里加一行，
#: 改名 / 迁移就会自动带上它 —— 漏一行的症状是静默的（改名时不报错），所以别在
#: 迁移代码里另写一份清单。
MODEL_REFERENCE_FIELDS: tuple[tuple[str, str], ...] = (
    (RANDOM_REWRITE_META_KEY, "model"),
    (CLASSIFICATION_SETTINGS_META_KEY, "model"),
    *((key, "model") for key in TEARDOWN_LLM_META_KEYS),
)


def renamed_model_reference(
    model: str, old_name: str, new_name: str
) -> str | None:
    """把 `old_name/...` 改成 `new_name/...`；不匹配或 `llm/default` 返回 None。"""
    if not model or model == "llm/default":
        return None
    prefix = f"{old_name}/"
    if not model.startswith(prefix):
        return None
    return f"{new_name}/{model[len(prefix):]}"


__all__ = [
    "CLASSIFICATION_SETTINGS_META_KEY",
    "MODEL_REFERENCE_FIELDS",
    "RANDOM_REWRITE_META_KEY",
    "TEARDOWN_LLM_META_KEYS",
    "renamed_model_reference",
]

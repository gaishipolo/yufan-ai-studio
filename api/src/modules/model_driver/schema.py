"""模型驱动模块出入参（snake_case 书写，序列化自动转 camelCase）。"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import Field

from core.schema import CamelModel

__all__ = [
    "ConfigItemOut",
    "ConfigListOut",
    "ConfigUpdateIn",
    "ConfigUpdateOut",
    "DriverListOut",
    "DriverOut",
    "ModelListOut",
    "ModelOut",
    "RefreshOut",
    "SubmitIn",
    "TagDimensionOut",
    "TagDimensionsIn",
    "TagDimensionsOut",
    "TagValueOut",
    "TaskOut",
]


class ConfigChoiceOut(CamelModel):
    """select 项的一个互斥选项。"""

    value: str
    label: str


class ConfigItemOut(CamelModel):
    """一项可编辑配置。密钥的 `value` 恒为空串，只有指纹，不回显明文。"""

    key: str
    label: str
    group: str
    secret: bool
    value: str = ""
    configured: bool = False
    fingerprint: str = ""
    # 密钥的脱敏展示（前 4 + *** + 后 4），认「是哪把 key」用；明文永不回显
    masked: str = ""
    #: environment = 进程环境变量（页面只读）；database = 配置库；default = 默认值
    source: str = Field(
        default="default",
        description="environment = 进程环境变量；database = 配置库；default = 默认值",
    )
    editable: bool = True
    hint: str = ""
    required: bool = False
    #: text = 文本框；boolean = 开关（值 `true`/`false`）；integer = 整数输入；
    #: select = 下拉/分段互斥选项（可选值见 `choices`）
    input_type: str = "text"
    #: select 项的可选值；其它类型为空列表
    choices: list[ConfigChoiceOut] = Field(default_factory=list)
    #: 没有数据库行、也没有环境变量时生效的值（空串 = 无默认值）。
    #: 页面要能说清「取消改动后会回到哪」，所以默认值与当前值一起出参。
    default: str = ""
    #: 整数项的合法区间；页面据此在提交前拦住负数、零与超范围的值
    minimum: int | None = None
    maximum: int | None = None
    #: `value` 不可用时的解释：环境变量或库里写了非法值，运行时按默认值生效。
    #: 空串 = 无需说明；页面把它当提示显示，不让人对「当前值」产生误解
    warning: str = Field(
        default="",
        description=(
            "value 不可用时的解释（如环境变量值非法，运行时按默认值生效）；"
            "空串表示无需说明"
        ),
    )


class ConfigListOut(CamelModel):
    items: list[ConfigItemOut] = Field(default_factory=list)
    env_file: str = ""
    groups: list[str] = Field(default_factory=list)


class ConfigUpdateIn(CamelModel):
    # 只提交要改的键；空串表示「清空」（密钥除外，密钥空串表示不改）
    values: dict[str, str] = Field(default_factory=dict)


class ConfigUpdateOut(CamelModel):
    updated: list[str] = Field(default_factory=list)
    unchanged: list[str] = Field(default_factory=list)
    skipped: list[str] = Field(default_factory=list)


class TagValueOut(CamelModel):
    """一个二级取值（「产品 / 3030」里的「3030」）。"""

    id: str
    name: str


class TagDimensionOut(CamelModel):
    """一个一级维度及其下的二级取值。"""

    id: str
    name: str
    values: list[TagValueOut] = Field(default_factory=list)


class TagDimensionsOut(CamelModel):
    """任务中心卡片显示哪些标签（按一级维度配置）。"""

    configured: list[str] = Field(
        default_factory=list, description="已启用的一级标签 id"
    )
    dimensions: list[TagDimensionOut] = Field(
        default_factory=list, description="词表里的一级标签（可选清单）"
    )
    #: environment = 进程环境变量提供（页面改动不生效，页面只读）；
    #: database = 配置库；default = 没配过
    source: str = Field(default="default", description="配置来源")
    editable: bool = Field(default=True, description="是否可以在页面上改")


class TagDimensionsIn(CamelModel):
    """要启用的一级标签 id。空列表 = 不过滤（卡片显示素材上的全部标签）。"""

    dimension_ids: list[str] = Field(default_factory=list)


class DriverOut(CamelModel):
    name: str
    label: str
    version: str
    path: str
    capabilities: list[str] = Field(default_factory=list)
    model_count: int = 0
    supports_poll: bool = False
    loaded: bool = True
    error: str = ""


class DriverListOut(CamelModel):
    items: list[DriverOut] = Field(default_factory=list)
    total: int = 0
    errors: list[str] = Field(default_factory=list)


class ModelOut(CamelModel):
    id: str
    label: str
    capability: str
    provider: str
    description: str = ""
    param_schema: dict[str, Any] = Field(default_factory=dict)
    # 这个模型最多收几张参考图，`0` = 纯文生图。**必须出参**：前端据此决定
    # 要不要渲染参考图入口，提交端据此拦住超量的 `reference_urls`。
    # 少了这个字段，统一门面就成了绕过 `max_references` 的后门——
    # 服务端知道上限、接口不告诉调用方，调用方就永远按「几张都行」提交。
    replacement: bool = Field(
        default=False,
        description=(
            "这个模型能不能跑替换链（按「原片 + 素材包」替换人物/产品/场景）。"
            "由驱动声明：模板目录据此筛选，调用方不得从槽位组合推断"
        ),
    )
    max_references: int = Field(
        default=0,
        description=(
            "这个模型最多接受几张参考图（图生图 / 多图合成），`0` 表示纯文生图。"
            "参考图不是 `paramSchema` 里的参数：它的值是「一批图片」，"
            "提交时走 `referenceUrls` 这条独立入参"
        ),
    )


class ModelListOut(CamelModel):
    items: list[ModelOut] = Field(default_factory=list)
    total: int = 0


class SubmitIn(CamelModel):
    model: str
    prompt: str
    name: str = ""
    params: dict[str, Any] = Field(default_factory=dict)
    reference_urls: list[str] = Field(default_factory=list)
    source: str = ""


class TaskOut(CamelModel):
    id: str
    name: str = ""
    model: str
    capability: str
    status: str
    progress: int = 0
    output_url: str | None = None
    cover_url: str | None = None
    error: str | None = None
    external_id: str | None = None
    owner_id: str = ""
    source: str = ""
    submit_attempts: int = 0
    created_at: datetime | None = None


class RefreshOut(CamelModel):
    """一次驱动刷新的结果。

    每一项都对应一个具体动作：哪些热生效了（`added`）、哪些要重启才生效
    （`changedFiles`）、哪里坏了（`errors`）。
    """

    added: list[str] = Field(default_factory=list)
    kept: list[str] = Field(default_factory=list)
    changed_files: list[str] = Field(default_factory=list)
    missing_handlers: list[str] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)
    operator: str = ""
    refreshed_at: str = ""

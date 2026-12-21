"""模板规格的数据形状：槽位、规格、填充结果、编译产物。

全部是 `frozen` dataclass：规格一旦发布就是历史，任何"就地改一下"都会让
同一条提示词在不同任务里算出不同编号。

**这里刻意没有"编号"字段**。`{{Mixed N}}` 是 `compile` 按槽位顺序与实际填充
数量算出来的（见 `compile.py`），不落库、不进模型——用户看到的是缩略图，
不是数字。
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any, Literal

#: 槽位类型。**就是资产库的 kind**（图片 / 视频 / 音频 / 文本）。
#: `text` 与其余的区别：正文注入，不占视觉编号。
SlotType = Literal["image", "video", "audio", "text"]
#: 谁定内容。`fixed` = 封装时定死，模板库只读；`user` = 模板库填。
SlotBinding = Literal["fixed", "user"]
#: `mixed` 参与 `{{Mixed N}}` 编号；`attachment` 作为附加输入、不占号。
RefMode = Literal["mixed", "attachment"]

SLOT_TYPES: tuple[SlotType, ...] = ("image", "video", "audio", "text")
#: 封装容器里能放的类型：只有图片/视频参与 `{{Mixed N}}` 分发，文本与音频
#: 各有各的选择器，包里没有它们的位置。
PACK_GROUP_TYPES: tuple[SlotType, ...] = ("image", "video")

#: `mixed` 槽位展开后的总张数上限。执行器侧的参考素材上限，超了必然 400，
#: 不如在编译期就说清。
MAX_SLOT_REFS = 10
#: 单个版本最多几个槽位。防"把整本画册塞进一个模板"。
MAX_SLOTS = 20
#: 最多几个帧插槽（每个帧插槽对应一次「截帧换元素」）。
MAX_FRAME_SLOTS = 3
#: 一个帧插槽最多引用几个目标参考图槽位（每个槽一张图）。原视频帧固定占第 1 张，
#: 目标槽的图按顺序排在后面；所选生图模型的参考图张数上限在创建批次时按模型再校验。
MAX_FRAME_TARGET_SLOTS = 3
#: 单帧提示词的编写上限。
MAX_FRAME_PROMPT = 500
#: 帧候选数（每个帧插槽生成几张候选新帧）的允许范围与默认值。
FRAME_CANDIDATE_MIN = 1
FRAME_CANDIDATE_MAX = 5
#: 一个槽位最多能圈几个标签（候选集范围）。标签树只有三档，但"产品 + 角色 +
#: 某个具体词"这种组合是真实需求 —— 给个上限免得有人把整本词表塞进来。
MAX_SLOT_TAGS = 20
#: **编写**上限（两段合计），沿用旧 manifest 的口径。草稿可以这么长。
MAX_PROMPT = 20000
#: 一份模板最多声明几个「允许选用的模型」。这是**给人挑的清单**，不是模型目录的
#: 镜像：列几十个等于没列（使用者还是不知道该挑哪个），也把「这份模板适用于哪些
#: 模型」这件事摊成了流水账。十来个已经是「挑得动」的上限。
MAX_ALLOWED_MODELS = 10
#: **执行**上限按能力声明：编译产物最后落到哪个端点，就按哪个端点的 schema 判。
#: 视频走 `POST /tasks`（`CreateTaskIn.prompt` 7000），图片走
#: `POST /generations/image`（`GenerateImageIn.prompt` 2000）。
#:
#: 用一份上限同时管两种能力，表现是「图片模板能发布、填表能编译、点生成才 422」——
#: 用户已经把素材填完了，错却出在提示词长度上。发布（粗判）与 `compile`
#: （按展开后的成品精确判）都从这里取当前模板/所选模型的能力上限。
#:
#: 两个端点 schema 与这张表必须一致；漂移由
#: `tests/test_template_spec_api.py::test_execution_prompt_limit_matches_task_schema`
#: 遍历所有执行端点钉住。
PROMPT_LIMITS_BY_CAPABILITY: Mapping[str, int] = MappingProxyType(
    {"video": 7000, "image": 2000}
)
#: 视频档的别名：历史调用点与对外返回的全局上限仍按视频口径。
EXECUTION_PROMPT_LIMIT = PROMPT_LIMITS_BY_CAPABILITY["video"]


def prompt_limit_for_capability(capability: str | None) -> int:
    """取该能力的执行端点上上限；未知能力按视频（通用任务）兜底。"""
    return PROMPT_LIMITS_BY_CAPABILITY.get(capability or "", EXECUTION_PROMPT_LIMIT)


@dataclass(frozen=True, slots=True)
class FrameSpec:
    """帧插槽的元数据：从某个固定视频的某个时间点截帧，按 `target_slot_keys` 的顺序
    用这些目标参考图槽位的内容替换画面元素（可多个槽）。

    帧插槽本身仍是一个普通的 `image / user / mixed / min=max=1` 槽位（见
    `rules._validate_slot`），`frame` 只描述「截哪一帧、换谁、怎么换」。
    """

    video_slot_key: str
    time_sec: float
    target_slot_keys: tuple[str, ...]
    prompt: str


@dataclass(frozen=True, slots=True)
class InputSlot:
    """一个输入槽位。

    `type` 就是**资产库的 kind**：`image` / `video` / `audio` / `text`。

    `type` 与 `binding` 是**两个正交的轴**，组合都合法（各自的约束见 `rules.py`）：

    | | `binding=fixed`（封装时定） | `binding=user`（模板库填） |
    |---|---|---|
    | `type=image/video` | 绑定某一具体素材 | 模板库挑（`min/max` 可多值） |
    | `type=text/audio` | 绑定一份文案/一段音频 | 模板库挑（附加输入，不占号） |

    `group` 是**素材从哪来**这根轴，而它只有一种表达方式：

    - `group` 为空（独立槽位）→ 从候选**素材**里挑；
    - `group` 相同（封装容器）→ 这一组共用一次「选包」，只能从**封装包**取。

    所以没有「来源」这个字段：来源是位置的结果，不是作者要单独声明的东西。
    （2026-11-20 删掉了 `pick_mode` —— 它和 `group` 表达同一件事，两处并存时
    会出现「在容器里、却声明从素材取」这种没法解释的组合。）

    `tag_ids` 是**候选集的范围**，不是内容：非空时固定/填写都只在这几个标签
    （各自及其下级）里挑。它只约束"能选什么"，编译期不看它。

    标签**可以是任意级别**（一级分组 / 二级系列 / 三级具体词）：槽位的标签是
    "圈定候选范围"，不是"打在素材上"，所以不必限叶子 —— 圈一个分组正是它的
    用途。多个标签之间是并集：任一标签命中即在候选集内。
    """

    key: str
    type: SlotType
    binding: SlotBinding = "user"
    ref_mode: RefMode = "mixed"
    #: 所属的**封装容器**（key；空 = 独立槽位）。
    #:
    #: 同一容器的几个槽位共用一个「选包」入口：使用者点一次包，按标签把成员
    #: 分到各槽位 —— 「几个插槽的素材来自同一个包」就是它。容器里的槽位
    #: 只能是**用户填的图片/视频**，且顺序上必须**相邻**（见 `rules._validate_groups`）。
    group: str = ""
    #: 只有 `binding=user` 时才有意义：固定槽位恒定一个素材。
    #: **`min_count=0` 就是「可选」** —— 不填素材也能编译（不占编号、不进参考素材）。
    min_count: int = 1
    max_count: int = 1
    label: str = ""
    asset_id: str | None = None
    #: **选中时文案**：使用者填了素材时，提示词里这一段怎么说。
    #:
    #: 为什么它住在槽位里而不写在提示词正文：正文中 `{{slot:key}}` 是**唯一插入点**，
    #: 这一段的具体措辞跟着槽位走 —— 「有素材时说 A，没素材时说 B」是同一个槽位的
    #: 两种说法，写在正文里就得让作者把同一句话维护两遍（正文一遍、槽位一遍），
    #: 两处措辞一漂移，编译时就对不上。
    #:
    #: 为空 = 保持旧行为：直接插入 `{{Mixed N}}`（或 `{{Text N}}`）。
    #: 可含 `{{slot:key}}` **自引用**（派生成编号）—— 典型写法
    #: 「人物参考 {{slot:hero}}」。
    filled_text: str = ""
    #: **未选时文案**：使用者**没填**素材时，提示词里这一段怎么说。
    #:
    #: 只对**可选槽位**（`min_count == 0`）有意义：必填槽位不填会在编译期直接
    #: 报错，用不上这段文案。
    #:
    #: 纯提示词，**不许含槽位引用**（没素材就没有编号可指）。为空 = 编译期报错
    #: 并说清「给个兜底文案」—— 静默留空会让提示词悄悄缺一段，模型照跑、
    #: 结果不对且不留痕迹。
    empty_text: str = ""
    #: **未选时文案是否来自正文里的框选段**（2026-11-27）。
    #:
    #: 可选槽位的「未选时文案」按设计是**正文里框选出来的那一段** ——
    #: 提交时那段正文让位成插入点，文字挪进 empty_text。记下这一点，
    #: 打开草稿时才知道该把哪一段还原成可编辑的文字；否则「库里存的正文」
    #: 与「打开后看到的正文」不一致，作者原话会被兜底文案顶掉。
    #:
    #: 老数据没有这个标记（默认 False）→ 预检要求作者在正文里重新框选一次。
    empty_text_from_anchor: bool = False
    #: 候选集的标签 id（资产库 `library_tags`，任意级别）。空 = 不限；非空 = 只在
    #: 这几个标签（各自及其下级）里挑。**候选集范围，不是内容**：编译不看它，
    #: 删了标签也不影响已发布版本。
    tag_ids: tuple[str, ...] = ()
    #: 排序，**就是编号顺序**。编号本身不落库，由它算出来。
    position: int = 0
    #: 帧插槽元数据；非空即帧插槽（必须满足 `image/user/mixed/min=max=1` 等约束）。
    frame: FrameSpec | None = None


@dataclass(frozen=True, slots=True)
class SpecGroup:
    """封装容器的**名字**。

    容器本身仍由槽位上的 `group` 表达（同一 key 相邻的一串槽位）；这里只补
    「这一串叫什么」。作者给它起「三视图套图」，模板库的使用者看到的就不再是
    一句写死的「封装槽位」。

    为什么不把名字挂在槽位上：一个容器 N 个成员，挂上去就是同一句话存 N 份，
    改一次要写 N 行，漂移只是时间问题。容器名是**容器的属性**，不是成员的。
    """

    key: str
    label: str = ""


@dataclass(frozen=True, slots=True)
class TemplateSpec:
    """一份模板规格（发布版本的快照形状，也是草稿的形状）。"""

    key: str
    name: str
    model: str
    slots: tuple[InputSlot, ...]
    #: 整段提示词。**不分固定段/可编辑段**：模板库不改文字，需要可变的地方
    #: 用 `text` 槽位（填表时选一份文案，编译成 `{{Text N}}` 由执行层注入正文）。
    prompt: str
    #: **历史字段**：随机档曾用作者另写的一整段提示词整段替换 `prompt`。
    #:
    #: 2026-11-28 起随机档改为「模型改写可选槽位的未选时文案」，这个字段不再
    #: 参与编译、校验、归一化或指纹；保留只为老数据回看与接口兼容。
    random_prompt: str = ""
    #: 使用模板时**允许选用的模型清单**。空 = 只有 `model` 那一个（老模板的行为）。
    #:
    #: 为什么不是「一个固定模型就够了」：作者比使用者更清楚这份模板适用于哪几款
    #: 模型（同一段提示词在视频模型 A 与 B 上表现差别很大）。写死一个模型等于替
    #: 使用者做了决定，而使用者恰恰是知道自己在哪个渠道发布的人。
    #:
    #: 清单里的模型 id 必须**存在于模型目录**（发布时校验，见
    #: `spec_service._check_model`）—— 清单是给人看的选项，里面出现一个不存在
    #: 的模型，使用者挑到它才 400，那时素材都填完了。
    allowed_models: tuple[str, ...] = ()
    #: 传给执行层的参数默认值。键必须在该模型的 `param_schema` 里（发布时校验）。
    params: Mapping[str, Any] = field(default_factory=dict)
    description: str = ""
    #: 收编替换链时承载 `scope` / `wardrobe` 这类非核心开关，避免每来一个概念加一列。
    attributes: Mapping[str, str] = field(default_factory=dict)
    #: 展示案例（图片或视频的资产 id）。**纯展示**：不进发布快照、不参与编译，
    #: 改案例不该要求发新版本。模板库卡片与详情用它给用户看"长什么样"。
    demo_asset_id: str | None = None
    #: 封装容器的名字（`key` 对应槽位上的 `group`）。
    #:
    #: 空元组是**常态**，不是错误：老模板（加这个字段之前发布的）没有这一份，
    #: 前端按段序回退成「封装槽位 1/2/…」。所以 `validate_spec` **不要求**
    #: groups 与 `slots[].group` 一一对应 —— 强校验会把所有老模板判成非法。
    groups: tuple[SpecGroup, ...] = ()
    #: 每个帧插槽生成几张候选新帧（3–5；老模板 / 无帧模板默认 3）。
    frame_candidate_count: int = FRAME_CANDIDATE_MIN
    #: 帧替换生图使用的模型 id；无帧模板为空串（老模板默认）。
    frame_image_model: str = ""


@dataclass(frozen=True, slots=True)
class FilledAsset:
    """一个填进槽位的素材。`kind` 来自资产库，用于类型校验（不信调用方口头声明）。"""

    asset_id: str
    kind: str
    role: str = ""
    name: str = ""


@dataclass(frozen=True, slots=True)
class FilledSlot:
    """某个槽位这次被填成什么。

    `assets` **必须已经是最终顺序**：挑选顺序就是编号顺序，编译不得重排
    （重排就等于模板偷偷定了一份与用户所见不同的顺序）。
    """

    slot_key: str
    assets: tuple[FilledAsset, ...] = ()


@dataclass(frozen=True, slots=True)
class CompiledRequest:
    """编译产物：**模板层**结果（提示词 + 素材序 + 模型 + 参数）。

    它还不是任何端点的请求体：`POST /tasks` 把时长/画幅放在顶层、不接受自由
    `params`，生图端点又是另一套摆法。**摊平由提交方做**（模板库页面对照生成的
    `CreateTaskIn` 类型摊 `params`，类型检查即守卫）——compile 完全不认识执行层，
    否则换一个执行端点就要改编译规则。

    `slot_tokens` 只给前端画角标（哪张图是 `{{Mixed 3}}`），不参与提交。
    """

    model: str
    prompt: str
    params: Mapping[str, Any]
    reference_ids: tuple[str, ...]
    text_ids: tuple[str, ...]
    slot_tokens: Mapping[str, tuple[str, ...]]
    #: 帧插槽编译出的参考 id（顺序 = 帧槽顺序），追加在 `reference_ids` 之后。
    frame_reference_ids: tuple[str, ...] = ()

"""创意拆解的内置词表与默认模板。

词表 ID 与前端 mock 期（Phase A）保持一致，联调时不需要迁移数据或改选择器：
- 结构段落名（`g-structure`）带阶段属性（opening / middle / ending）；
- 创意形式 / 手法·开头·中段·结尾 / 自定义 属于整条标签组；
- 功能标签（`g-function`）属于逐镜头标签组。
"""

from __future__ import annotations

from typing import Any

G_STRUCTURE = "g-structure"
G_FORM = "g-form"
G_TECH_OPEN = "g-tech-open"
G_TECH_MID = "g-tech-mid"
G_TECH_END = "g-tech-end"
G_CUSTOM = "g-custom"
G_FUNCTION = "g-function"

BUILTIN_TEMPLATE_ID = "builtin"

TAG_GROUPS: tuple[dict[str, Any], ...] = (
    {
        "id": G_STRUCTURE,
        "name": "结构段落名",
        "purpose": "structure",
        "selection_mode": "single",
        "ai_selectable": True,
        "sort_order": 1,
    },
    {
        "id": G_FORM,
        "name": "创意形式",
        "purpose": "video",
        "selection_mode": "multi",
        "ai_selectable": True,
        "sort_order": 2,
    },
    {
        "id": G_TECH_OPEN,
        "name": "手法·开头",
        "purpose": "video",
        "selection_mode": "multi",
        "ai_selectable": True,
        "sort_order": 3,
    },
    {
        "id": G_TECH_MID,
        "name": "手法·中段",
        "purpose": "video",
        "selection_mode": "multi",
        "ai_selectable": True,
        "sort_order": 4,
    },
    {
        "id": G_TECH_END,
        "name": "手法·结尾",
        "purpose": "video",
        "selection_mode": "multi",
        "ai_selectable": True,
        "sort_order": 5,
    },
    {
        "id": G_CUSTOM,
        "name": "自定义",
        "purpose": "video",
        "selection_mode": "multi",
        "ai_selectable": False,
        "sort_order": 6,
    },
    {
        "id": G_FUNCTION,
        "name": "功能标签",
        "purpose": "shot",
        "selection_mode": "multi",
        "ai_selectable": True,
        "sort_order": 7,
    },
)

#: (group_id, name, stage)
_TAG_ROWS: tuple[tuple[str, str, str | None], ...] = (
    (G_STRUCTURE, "场景钩子", "opening"),
    (G_STRUCTURE, "对比悬念", "opening"),
    (G_STRUCTURE, "痛点共情", "opening"),
    (G_STRUCTURE, "引出产品", "opening"),
    (G_STRUCTURE, "实测演示", "middle"),
    (G_STRUCTURE, "产品介绍", "middle"),
    (G_STRUCTURE, "场景痛点", "middle"),
    (G_STRUCTURE, "卖点强化", "middle"),
    (G_STRUCTURE, "信任背书", "middle"),
    (G_STRUCTURE, "价格福利", "middle"),
    (G_STRUCTURE, "引导直播间", "ending"),
    (G_STRUCTURE, "限时活动", "ending"),
    (G_STRUCTURE, "结尾收束", "ending"),
    (G_FORM, "口播", None),
    (G_FORM, "剧情", None),
    (G_FORM, "实测对比", None),
    (G_FORM, "反差", None),
    (G_FORM, "开箱测评", None),
    (G_FORM, "伪实拍", None),
    (G_FORM, "混剪", None),
    (G_FORM, "场景种草", None),
    (G_FORM, "其他", None),
    (G_TECH_OPEN, "效果承诺", None),
    (G_TECH_OPEN, "使用效果", None),
    (G_TECH_OPEN, "新鲜猎奇", None),
    (G_TECH_OPEN, "痛点提问", None),
    (G_TECH_MID, "使用体验", None),
    (G_TECH_MID, "高性价比", None),
    (G_TECH_MID, "对比演示", None),
    (G_TECH_END, "限时活动", None),
    (G_TECH_END, "命令式", None),
    (G_TECH_END, "暗示购买", None),
    (G_TECH_END, "引导关注", None),
    (G_FUNCTION, "产品展示", None),
    (G_FUNCTION, "使用演示", None),
    (G_FUNCTION, "效果对比", None),
    (G_FUNCTION, "痛点表达", None),
    (G_FUNCTION, "口播引导", None),
    (G_FUNCTION, "场景展示", None),
    (G_FUNCTION, "卖点演示", None),
)

#: t-01 .. t-39，与前端 mock 期一致
TAGS: tuple[dict[str, Any], ...] = tuple(
    {
        "id": "t-" + str(index + 1).zfill(2),
        "group_id": group_id,
        "name": name,
        "stage": stage,
        "sort_order": index + 1,
        "active": True,
    }
    for index, (group_id, name, stage) in enumerate(_TAG_ROWS)
)


def builtin_template_spec() -> dict[str, Any]:
    return {
        "name": "参考图式创意拆解",
        "description": "拆镜头、结构、标签与整条打法",
        "analysis_guidance": "只基于画面/口播/OCR证据；推断要标明；不编造品牌、销量、功效。",
        "structure_instruction": (
            "按叙事功能把全片切成若干连续段落（可跨镜头），每段给出起止时间，"
            "并从「结构段落名」标签组里选一个标签；无合适标签则留空。"
        ),
        "shot_fields": [
            {
                "key": "visual",
                "label": "画面",
                "type": "text",
                "instruction": "画面里拍了什么、人物在做什么（按给定画面如实描述）",
            },
            {
                "key": "shot_size",
                "label": "景别",
                "type": "text",
                "instruction": "特写/近景/中景/全景/远景 选一个；看不清写「无法判断」",
            },
            {
                "key": "camera_move",
                "label": "运镜",
                "type": "text",
                "instruction": (
                    "固定/推/拉/摇/移/跟/手持晃动 选一个；看多帧之间的变化判断，"
                    "单帧无法判断写「无法判断」"
                ),
            },
            {
                "key": "action",
                "label": "动作",
                "type": "text",
                "instruction": "主要动作（如打开开关、对比照射、展示螺纹接口）；看不清写「未显示」",
            },
            {
                "key": "props",
                "label": "道具",
                "type": "text",
                "instruction": (
                    "产品以外、人物手持或操作的可移动物件（如鞭炮、对比手电筒、软尺、麦克风）；"
                    "不列家具、墙面装饰、绿植、灯具等场景陈设；没有留空"
                ),
            },
            {
                "key": "scene",
                "label": "场景",
                "type": "text",
                "instruction": "拍摄场景与环境陈设（墙面、家具、道具位置与空间关系），不含人物穿搭",
            },
            {
                "key": "lighting",
                "label": "光线",
                "type": "text",
                "instruction": (
                    "光源方向、软硬、色温与阴影（如左侧窗户自然光、顶部柔光、暖色台灯）；"
                    "看不清写「无法判断」"
                ),
            },
            {
                "key": "character",
                "label": "人物",
                "type": "text",
                "instruction": (
                    "出镜人物/模特特征（年龄感、脸型、发型、体态），不含穿搭；看不清写「无法判断」"
                ),
            },
            {
                "key": "wardrobe",
                "label": "服装",
                "type": "text",
                "instruction": (
                    "出镜人物的服装、配饰与穿着状态（颜色、版型、材质）；没有人物或看不清留空"
                ),
            },
        ],
        "video_fields": [
            {
                "key": "hook_5s",
                "label": "5秒钩子",
                "type": "text",
                "source": "text",
                "badge": "",
                "instruction": "前5秒如何留人",
            },
            {
                "key": "mid_selling_points",
                "label": "中部卖点",
                "type": "list",
                "source": "text",
                "badge": "",
                "instruction": "中段依次讲的卖点，短词条数组，按出现顺序",
            },
            {
                "key": "ending_guide",
                "label": "尾部引导",
                "type": "text",
                "source": "text",
                "badge": "",
                "instruction": "结尾如何引导下单/进直播间",
            },
            {
                "key": "price_mechanism",
                "label": "价格机制",
                "type": "text",
                "source": "text",
                "badge": "",
                "instruction": "价格、优惠、赠品机制",
            },
            {
                "key": "audience",
                "label": "视频人群",
                "type": "text",
                "source": "text",
                "badge": "ai_guess",
                "instruction": "目标人群推测",
            },
            {
                "key": "viral_attribution",
                "label": "爆点归因",
                "type": "text",
                "source": "text",
                "badge": "ai_draft",
                "instruction": "为什么能跑起来：钩子/节奏/卖点/价格链路",
            },
            {
                "key": "content_direction",
                "label": "内容方向",
                "type": "text",
                "source": "text",
                "badge": "",
                "instruction": (
                    "内容方向/主题定位（种草测评、剧情反转、活动促销、口播讲解等），"
                    "一句话"
                ),
            },
            {
                "key": "product_info",
                "label": "产品信息",
                "type": "text",
                "source": "text",
                "badge": "",
                "instruction": (
                    "视频里展示或口播提到的产品信息（品牌/品类/款式/规格/颜色等）；"
                    "没有写「未体现」"
                ),
            },
            {
                "key": "core_selling_points",
                "label": "核心卖点",
                "type": "list",
                "source": "text",
                "badge": "",
                "instruction": "整条视频主打的核心卖点，短词条数组，按出现顺序；不编造",
            },
            {
                "key": "pain_points",
                "label": "痛点",
                "type": "text",
                "source": "text",
                "badge": "",
                "instruction": "视频里提到或演示的用户痛点/需求场景；没有写「未体现」",
            },
            {
                "key": "trust_evidence",
                "label": "信任证据",
                "type": "text",
                "source": "text",
                "badge": "",
                "instruction": (
                    "视频里的信任背书证据（实测对比、检测认证、销量口碑等）；"
                    "没有写「未体现」"
                ),
            },
        ],
        "video_tag_group_ids": [G_FORM, G_TECH_OPEN, G_TECH_MID, G_TECH_END, G_CUSTOM],
        "shot_tag_group_id": G_FUNCTION,
    }


TEMPLATES: tuple[dict[str, Any], ...] = (
    {
        "id": BUILTIN_TEMPLATE_ID,
        "name": "参考图式创意拆解",
        "description": "拆镜头、结构、标签与整条打法",
        "spec": builtin_template_spec(),
        "built_in": True,
        "revision": 5,
    },
)

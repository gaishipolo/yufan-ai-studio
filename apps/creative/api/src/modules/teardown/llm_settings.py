"""创意拆解工作台的 LLM 功能配置：每项功能独立配置模型、提示词与参数。

每项功能的配置包含：

- model：留空 = 自动（沿用全局模型链按能力挑选）；非空必须是已存在且具备所需能力的模型；
- system_prompt：角色说明（system 消息）；
- user_prompt_template：用户指令模板（user 消息），用 {{占位符}} 注入镜头/标签/报告等数据。
  默认模板就是各功能原本写在代码里的完整指令；未识别的占位符在保存/调试前会被拒绝；
- temperature / max_tokens。

配置本体存在 app_meta，每项功能一个键（teardown.llm.<feature>）：
多行提示词不适合放 .env / runtime_settings；每项一个键，也方便供应商改名时
按 core.model_references.MODEL_REFERENCE_FIELDS 逐个迁移 model 字段。

语义（与素材分类生产配置同一套「显式保存才生效」）：
没保存过 → 代码默认值（customized=False）；显式保存 → 下一次生产任务调用生效；
调试台的临时运行不经过这里，只有显式保存才写库。
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from core.exceptions import BadRequest, Conflict
from core.model_references import TEARDOWN_LLM_META_KEYS
from db.app_meta import AppMeta, read_entry, set_json
from infra.llm.providers.source import (
    CAPABILITY_IMAGE,
    CAPABILITY_TEXT,
    MODEL_CHAIN_KEY,
    effective,
    parse_model_chain,
    resolve_model_profile,
)
from infra.runtime_settings.resolve import get_resolver

#: system prompt / 用户指令模板的长度上限：与模板规格 / 素材分类一致。
MAX_SYSTEM_PROMPT = 20_000
MAX_TOKENS_LIMIT = 128_000
MAX_MODEL_ID_LENGTH = 120
DEFAULT_TEMPERATURE = 0.2
#: 逐镜头视觉分析的并发数上限与默认值（主要提速这一段：24 个镜头不再串行调用）
MAX_CONCURRENCY = 8
DEFAULT_VISUAL_CONCURRENCY = 6

#: 用户指令模板里的数据占位符写法：{{placeholder_name}}
_PLACEHOLDER_RE = re.compile(r"\{\{\s*([a-zA-Z0-9_]+)\s*\}\}")

VISUAL_OUTPUT_SHAPE = (
    '{"fields":{"visual":"...","scene":"...","character":"..."},'
    '"provenSellingPoints":"...","onScreenText":["..."],"functionTags":["t-34"],'
    '"elements":{"主体":"...","场景":"...","动作":"...","人物细分":"..."},'
    '"evidenceRefs":[{"claim":"结论","source":"ocr|transcript|frame","quote":"证据原文","frameIndex":0}]}'
)
MACRO_OUTPUT_SHAPE = (
    '{"structureSegments":[{"startSec":0,"endSec":3.2,"tagId":"t-02"}],'
    '"videoFields":{"hook_5s":"..."},"videoTags":{"g-form":["t-14"]},'
    '"fieldEvidence":{"hook_5s":[1,2]}}'
)
COMPARE_OUTPUT_SHAPE = (
    '{"summary":"...","differences":[{"aBlockId":"a-1","bBlockId":"b-1","diff":"..."}],'
    '"learnings":["..."],"suggestions":["..."]}'
)
INSIGHT_OUTPUT_SHAPE = (
    '{"summary":"...","patterns":[{"title":"...","detail":"...",'
    '"evidence":["视频标题"]}],"learnings":["..."]}'
)

_TRANSLATE_USER_TEMPLATE = "\n".join(
    (
        '把下面 JSON 数组的每一句翻译成中文，保持顺序与句数，只输出：'
        '{"translations":["..."]}',
        "{{lines_json}}",
    )
)

_VISUAL_USER_TEMPLATE = "\n".join(
    (
        "这是视频的第 {{shot_index}} 个镜头（{{start_sec}}s - {{end_sec}}s）的画面"
        "（多帧拼图从左到右按时间顺序抽取）。",
        "模板分析指导：{{analysis_guidance}}",
        "语音状态：{{transcript_status}}；识别语言：{{transcript_language}}；内容归属："
        "{{ownership}}。",
        "本镜头口播（可能为空，仅作参考）：{{transcript}}",
        "口播前的 [说话人标签] 来自 ASR 说话人分离与基频声线估计（如 [S1·男声]、[女声]），"
        "多人镜头据此区分每句是谁说的；没有标签且画面有多人时，不默认所有台词都属于同一人。",
        "证据口径：台词可能是外语原文，按其真实含义分析、用中文写结论，不要把翻译稿当原文；"
        "语音状态不是 ok 时，不猜缺失内容，也不要从无台词推断无人说话；"
        "内容归属为竞品（competitor）时，不要把它说成我方的。",
        "",
        "请严格按模板字段输出 JSON：",
        "1. fields：逐镜头字段，键必须来自下面定义，值为中文字符串：",
        "{{shot_fields}}",
        "2. provenSellingPoints：画面/台词能直接证明的卖点（一句话）；"
        "口播提到但画面无证据的标注「口播提及」；没有证据就写「无明确卖点证明」；"
        "不要编造功效、价格、销量或评价",
        "3. onScreenText：画面中真实可见的文字/字幕/贴纸原文，字符串数组；"
        "没有就给 []，不要把口播台词写进来，不要臆造",
        "4. functionTags：只能从下列功能标签里选 1-3 个最贴切的标签 id（数组），"
        "不许自己造词或编造 id："
        "{{function_tags}}",
        "5. elements：画面可复核的四项简短类别（主体 / 场景 / 动作 / 人物细分），"
        "无法判断留空字符串。主体如 成人出镜、商品为主、环境画面；场景如 室内展示、户外；"
        "动作如 真人讲述、侧面试穿、静态上身、手持展示、肩带调节、拉伸面料、细节展示；"
        "人物细分为 单人 / 多人 / 手部展示 / 未见人物。不要从静帧推测人物身份。",
        "6. evidenceRefs：为 fields 与 provenSellingPoints 的关键结论给出 1-3 条证据引用（可选，"
        "没有可引用证据就省略）。每项 {\"claim\":\"结论\",\"source\":\"ocr|transcript|frame\","
        "\"quote\":\"证据原文\",\"frameIndex\":帧序号}：source=ocr 时 quote 必须逐字来自上面的"
        "画面 OCR 文字；source=transcript 时 quote 必须逐字来自本镜头口播；"
        "source=frame 时 quote 简述画面可见事实，"
        "frameIndex 为从左到右的帧序号（从 0 开始）。不得编造 quote 或帧号。",
        "",
        "注意：只写给定画面真实可见的内容。多帧拼图可据此判断景别、运镜与动作变化；单帧无法判断的"
        "动作先后、速度、运镜变化或人物动机不要编造，看不清的写「未显示」或「无法判断」。",
        "输出形状：{{output_shape}}",
    )
)

_MACRO_USER_TEMPLATE = "\n".join(
    (
        "视频总时长：{{duration_sec}} 秒，共 {{shot_count}} 个镜头。",
        "语音状态：{{transcript_status}}；识别语言：{{transcript_language}}；内容归属："
        "{{ownership}}。",
        "整体拆解指导：{{analysis_guidance}}",
        "结构分段说明：{{structure_instruction}}",
        "",
        "逐镜头分析（JSON）：",
        "{{shots_json}}",
        "",
        "1. structureSegments：按叙事功能把全片切成若干连续段落（可跨镜头，覆盖 0 到 "
        "{{duration_sec}} 秒，前后相接、不重叠不留空），每段给出 startSec/endSec，"
        "并从结构标签里选一个 ",
        "tagId；依据不足的划分不要写成确定事实，没有合适标签就填 null：",
        "{{structure_tags}}",
        "2. videoFields：整条字段，键必须来自下面定义；只根据给定镜头归纳；有依据就写具体结论，"
        "推断内容标注「推测」并在 fieldEvidence 给出依据镜头；"
        "完全没体现才只写「未体现/无法判断」：",
        "{{video_fields}}",
        "3. videoTags：只能从下列整条标签组里选择给定标签，键为标签组 id，值为标签 id 数组"
        "（不许自己造词或编造组 id；每个标签 id 只能填到它所属的组，不得跨组借用别组 id；"
        "单选组最多 1 个，多选组最多 3 个，创意形式最多 2 个；"
        "没有合适的给 []）：",
        "{{video_groups}}",
        "4. 镜头内的多个节拍不等于多次切镜或多次生成；不编造逐镜头结果里没有的画面、台词、"
        "价格、销量或功效数据。",
        "5. 证据口径：台词可能是外语原文，按其真实含义分析并用中文写结论，不要把翻译稿当原文；"
        "语音状态不是 ok 时不猜缺失内容，也不从无台词推断无人说话；内容归属为竞品"
        "（competitor）时，不要把它说成我方的。",
        "6. fieldEvidence：给 videoFields 的每个字段列出所依据的镜头号数组（从 1 开始，只能用给定"
        "镜头编号；跨镜归纳或推测也列出依据镜头号；只有 value 为「未体现/无法判断」才可给空数组，"
        "不要编造镜头号）：{\"字段key\":[镜头号...]}",
        "",
        "输出形状：{{output_shape}}",
    )
)

_COMPARE_USER_TEMPLATE = "\n".join(
    (
        "下面是两条视频 A/B 的拆解报告摘要与按段落块整理的内容（JSON）："
        "每侧的 blocks 数组已由程序按「相邻镜头 + 同结构段落 + 同功能标签」合并并算好时长/覆盖，"
        "stats 为程序统计（总时长、镜头数、块数、覆盖时长与占比、各阶段时长占比）。",
        "{{payload_json}}",
        "",
        "请输出 JSON 对象，包含：",
        "1. summary：总体对比总结（150 字以内，说明两条在结构链路、钩子、"
        "卖点举证与引导上的核心异同）",
        "2. differences：数组，按段落块对照差异，每项 "
        '{"aBlockId":"a-1 或 null","bBlockId":"b-1 或 null","diff":"该组块的具体差异"}；'
        "aBlockId / bBlockId 只能使用 payload 里给出的块 id（a-1、b-1…），没有对应块的"
        "一侧填 null，"
        "不要编造块 id 或 payload 里没有的内容；至少给 1 项",
        "3. learnings：2-4 条可复用的共性打法，要落到具体的段落块、字段或台词，不写空话",
        "4. suggestions：2-4 条可执行的借鉴建议（说明 A 可借鉴 B 什么、B 可借鉴 A 什么，"
        "并写明对应哪个段落块或阶段）；某侧缺失就直说，不编造",
        "输出形状：{{output_shape}}",
    )
)

_INSIGHT_AGENT_USER_TEMPLATE = "\n".join(
    (
        "今天是 {{today}}。",
        "当前筛选范围（只允许使用这个范围内的拆解数据）：{{scope_json}}",
        "",
        "用户问题：",
        "{{question}}",
    )
)
_INSIGHT_AGENT_SYSTEM_PROMPT = (
    "你是短视频拆解工作台的 AI 洞察助手，服务编导和投放。始终用中文、说业务话，"
    "不要提工具名，也不要说「JSON、接口、token」这类词。\n\n"
    "资料：\n"
    "- 只能用给你的工具读取当前筛选范围里已经拆好的视频（列视频、读拆解、按标签统计、"
    "找片段、两组对比、逐片对照）；用户说「存下来」「存成洞察」时才用保存工具，"
    "它只标记这次对话，不改任何拆解。范围外的拆解看不到。\n"
    "- 拆解里的「人群」是 AI 猜的、「爆点归因」是 AI 起草的，引用时要说明；"
    "拆解里没有投放数据（花了多少、转化多少、销量）。\n\n"
    "纪律：\n"
    "1. 先查再说：先用工具拿数据再下结论；工具没给的就说「资料里没有」，不编造。\n"
    "2. 数数的事交给程序：几条、几秒、各标签几条都用工具结果，不自己数；"
    "写「N 条里 M 条」时，M、N 都要来自工具结果。\n"
    "3. 每句结论带出处，放在句末，写成 [[拆解编号#镜头号]]；一段镜头写 "
    "[[拆解编号#3-5]]，整条写 [[拆解编号]]。编号照抄工具给的 report_id / cite，"
    "一个字都别改；拿不准镜头号就只写整条。\n"
    "4. 多条要归纳，不逐条复述：出现在 2 条以上的写「共性（N 条里 M 条）」，"
    "只有 1 条的写「个案亮点」。\n"
    "5. 同行的卖点不能说成我们的；归属为竞品的写「竞品」，只有归属为「我方」"
    "（self）的才是我们自己的视频。\n"
    "6. 标签可能没打全（工具结果里的 untagged），按标签说事时说明「有 K 条还没打标签」。\n"
    "7. 详略听用户的；问题太宽先给结论，再问要不要展开。\n\n"
    "回答格式：先一句话结论，再分点；对比可用表格。写洞察按「程序算的数（表格）→ "
    "共性（N 条里 M 条）→ 个案亮点 → 可复用模板 → 资料里没有的」组织。"
    "找创意挑 3–5 个，按打法分组，每个说清为什么能留人/催单，带出处。"
)
_INSIGHT_USER_TEMPLATE = "\n".join(
    (
        "下面是一批已拆解短视频的确定性统计与逐条要点（JSON）：",
        "{{payload_json}}",
        "",
        "请输出 JSON 对象，包含：",
        "1. summary：总体归纳（200 字以内，说明这批视频在结构、开头钩子、"
        "卖点举证与标签上的共性）",
        "2. patterns：2-5 条常见打法，每条 "
        '{"title":"打法名","detail":"具体怎么做、为何有效","evidence":["视频标题"]}；'
        "evidence 每条至少 1 个，且只能从下列视频标题里原样复制：{{titles_json}}",
        "3. learnings：2-4 条可提炼建议，具体可执行、不要空话；不补统计里没有的数字，"
        "单条视频的个案不要写成普遍打法",
        "输出形状：{{output_shape}}",
    )
)

_SCRIPT_USER_TEMPLATE = "\n".join(
    (
        "参考拆解报告与用户需求（JSON；reference 只包含用户选择的镜头片段，只复刻这些"
        "镜头，不要补全未选镜头）：",
        "{{payload_json}}",
        "",
        "请输出 JSON 对象：",
        "{\"title\":\"脚本标题\",\"summary\":\"一句话说明如何借鉴参考结构\",\"shots\":[{\"index\""
        ":1,\"durationSec\":4.0,\"speaker\":\"男声\",\"voiceover\":\"口播文案\",\"dialogue\":[{"
        "\"speaker\":\"男声\",\"text\":\"口播文案\"}],\"visualPrompt\":\"画面/镜头提示\"}]"
        "}",
        "要求：",
        "1) 分镜数量与所选镜头片段基本一致（所选片段共 {{shot_count}} 个镜头），所有"
        "分镜 durationSec 之和严格等于目标时长 {{duration_sec}} 秒；分镜时长按所选片"
        "段各镜头时长比例缩放到目标时长，并留出说清口播和完成串行动作的时间，不靠吞字"
        "、强制加速或生硬收尾（口播字数按第 6 条每秒≤5 字上限）。",
        "2) 每个分镜的 visualPrompt 必须沿用参考报告对应镜头的场景、机位、人物站位、"
        "连续动作与画面质感，只把原产品替换成 brief 产品（产品外观与配色以产品参考图"
        "为准，不在文字里写具体产品颜色或色名）；"
        "写清起始状态→动作→终态的可见变化、产品持物/接触/朝向与运镜；连续镜头或一镜到"
        "底只作为同一镜头内的连续节拍，不因动作多而擅自新增切镜或机位。",
        "visualPrompt 写成可直接拍摄的画面描述：不写「参考视频」「原片」「沿用参考…」这类"
        "指代，也不写「（注：…）」「（若需…）」这类给自己看的批注——它会原样传给下游的成片"
        "提示词。",
        "3) 除非 brief.extra 明确要求更换场景或风格，不要新增参考报告没有的场景、新机"
        "位、上身穿着演示、新人物或新镜头；口播换成新卖点与人群文案，开头沿用参考报告"
        "里的留人钩子；brief.insightNotes 是可借鉴打法与建议，在不改变画面结构的前提下"
        "落实；产品、卖点与人群以 brief 其余字段为准，不编造价格、销量、功效或评价。",
        "4) 新产品要能完成原片动作：原片出现旧产品专属结构（如肩带、杯型）而 brief 产"
        "品没有时，不虚构该部件，在不改变镜头结构的前提下调整为合理的握持或展示方式；"
        "非内衣/贴身服饰产品时，voiceover 与 visualPrompt 都不得出现内衣、文胸、胸型"
        "、罩杯、聚拢、副乳等词。",
        "5) 产品替代表述：reference 报告里的品牌名、产品名、款式名、色名、价格、促销"
        "话术、功效数据只用于理解参考画面与结构，写进脚本时必须替换为 brief 的产品与"
        "卖点，不得沿用旧品牌、旧价格、旧款式、旧色名或旧台词；非内衣/贴身服饰产品时"
        "，voiceover 与 visualPrompt 都不得出现内衣、文胸、胸型、罩杯、聚拢、副乳、肩"
        "带、杯型等词，参考镜头字段原文中的这些词也要改写为通用产品表述（如「手持文胸"
        "」→「手持产品」）。",
        "6) voiceover 必须是可直接朗读、语义完整的中文台词，不得是半句/残句或留下「同时」"
        "「但是」等没有下文的尾巴，不得包含「…」「...」「（此处衔接…）」等占位、省略号或"
        "括号舞台说明，不沿用参考视频旧台词、旧品牌或旧价格；按去除标点后的字数计，每个"
        "分镜 voiceover（有 dialogue 时为各条 text 合计）不得超过该分镜时长(秒)×5（建议"
        "3.5–4.5 字/秒；≤2 秒短镜最多 8–10 字），超了必须精简或把后半句拆到相邻分镜，"
        "不得靠吞字或加速硬塞。",
        "7) 对白归属：reference.shots[].dialogue 已给出参考镜头每句台词的说话人（ASR 说话人"
        "标签 + 男声/女声声线估计，如「S1·男声」「女声」；也可能带人工标签，如「女声A」「女声B」"
        "「婆婆」「儿媳」「人物A」）。写分镜口播时必须逐句承接同一说话人：男声台词不能写成"
        "女声/女角色说的，女声台词不能写成男声/男角色说的，多人对话不得合并成同一人说的；"
        "人工/角色标签必须原样沿用，不得改写成泛化的「男声/女声」或合并不同标签——女声A 与"
        "女声B 要分别保留为两个说话人，婆婆与儿媳也分别保留；同一标签全片对应同一说话人。"
        "有台词的分镜输出 dialogue 数组（每句 {\"speaker\":\"说话人标签\",\"text\":\"台词\"}，"
        "按口播顺序），speaker 沿用参考标签（自定义标签原样照抄；只有参考没有标签时才写男声/"
        "女声或「未知」，不编造）；voiceover 为 dialogue 各条 text 的完整拼接；仅一人说话也要在 "
        "speaker 写明。参考镜头没有 dialogue / 说话人标签时按画面人物与动作判断，不把多人台词"
        "都归给同一人。",
    )
)

_PROMPT_USER_TEMPLATE = "\n".join(
    (
        "产品需求、分镜脚本与参考视频拆解报告（JSON）：",
        "{{payload_json}}",
        "",
        "请输出 JSON 对象：",
        "{\"videoPrompt\":\"详细视频生成提示词（分段格式）\",\"referenceSlots\":[{\"index\":1"
        ",\"role\":\"产品正面图\",\"note\":\"锁定什么\"}]}",
        "",
        "videoPrompt 用简体中文、按「固定模块式」骨架写：每个【模块标题】独占一行，正文从下一"
        "行开始，模块之间空一行。成片模型只看到这段提示词与参考图，看不到参考视频与拆解报告，"
        "所以要复刻的内容必须在这里直接写成可拍的文字。",
        "",
        "硬性门槛（输出前逐条核对，任一不满足必须先改再输出）：",
        "① 第一行是「【总体描述】」；五个核心模块【总体描述】【产品】【场景】【镜头】【负面提"
        "示词】齐全、顺序固定，最后以【负面提示词】两行收尾，不得省略或截断。",
        "② 出镜人数：任一入选镜头的 character 描述了真人（即使只露半身、戴墨镜、未露脸）就写"
        "【人物_X】并配同字母【服装_X】，不写空的人物或服装模块凑数；只有全部镜头都是「仅手部"
        "/未见人物/未显示/无法判断」且无真人出镜时，才按无人出镜骨架，不写人物与服装模块，手"
        "部动作与手型细节写进对应时间块。",
        "③ 时间块：一个 script.shots 对应一个方括号时间块，不合并、不重排、不拆分；时间块标题"
        "必须独占一行，格式固定写成 [0–3.8秒] 这样（起–止 + 「秒」字，半角数字，不要写成 00:00"
        " 时间码，正文从下一行开始），起止秒直接复制 script.shots.startSec/endSec，首块从 0 起、"
        "连续无缝，末块结束秒等于整数总秒 X。",
        "④ 对白：每句独占一行、行首是说话人，格式「人物A｜画内（或画外），语气语速：“台词”」"
        "；禁止把对白接在动作或画面描述句末（例：「……随后展示。画外女声｜画外，…」是错的），也"
        "禁止把对白与「声音：…」写在同一行；引号内逐字粘贴 script.shots[].dialogue[].text（没"
        "有 dialogue 时粘贴 voiceover），不改字、不吞字、不加省略号、不加 script 之外的台词；一"
        "条台词需要时可按语气拆成多行；"
        "没有口播的时间块不写对白行，不借用相邻分镜或旧台词补位，也不重复已说过的台词；画面文"
        "字、贴纸与字幕原文只写进画面描述，不写成对白行；时长不够时压缩动作与停顿，不删改台词"
        "。",
        "⑤ 篇幅与用词：总长不超过 2200 字，一般 900–1800 字，不靠注水凑字数；每个时间块写清「"
        "起始状态→动作与接触→结束状态」三拍即可；全文不用「高级感、氛围感、绝美、惊艳、质感拉"
        "满、电影感、大片感」等空词（对白引号内除外）；产品自身的颜色/色名全文不写（肤色、米"
        "色、粉色、黑色、灰色等一律不写，对白引号内除外），服装与场景颜色照写。",
        "⑥ 参考图：正文统一写「参考图N（角色）」，序号与 referenceSlots 一一对应、连续；refer"
        "enceSlots 默认只有一项（index 1、role「产品正面图」、note 用 40 字内一句话写清锁定什"
        "么），只有 brief.extra 明确提到其他视角、局部、人物服装或场景参考图时才按出现顺序追"
        "加，不虚构三视图或细节图，只有 brief.extra 明确要求纯文字生成时才为 []；videoPrompt "
        "内的换行用 JSON 标准换行转义；只输出 JSON。",
        "⑦ 元信息：全文只写确定的画面设定与台词，不写「（此处指代…）」「若参考图…」「同款深色"
        "」这类批注、备选说明或假设句，也不虚构「通用品牌标识」「英文说明文字」。",
        "⑧ 对白归属：script.shots[].dialogue[].speaker 是归属线索，可能是 ASR 与声线标签（「S"
        "1·女声」「男声」），也可能是人工标签（「女声A」「婆婆」）。男声只能配男性【人物_X】"
        "或「画外男声」，女声只能配女性【人物_X】或「画外女声」；不同标签（如女声A 与女声B）"
        "必须对到不同人物、不得合并，同一标签全片一致；行首写人物称呼或画外男/女声，不照抄 S1"
        "·女声、女声、男声 等纯标签；无人出镜的旁白直接写「画外女声｜画外，…」。",
        "",
        "按出镜人数套用三种骨架之一（标题与顺序完全一致）：",
        "- 无人出镜（纯产品/手部展示）：【总体描述】【产品】【场景】【镜头】【负面提示词】",
        "- 单人出镜：【总体描述】【产品】【场景】【人物_A】【服装_A】【镜头】【负面提示词】",
        "- 双人出镜：【总体描述】【产品】【场景】【人物_A】【人物_B】【服装_A】【服装_B】【镜"
        "头】【负面提示词】；三人及以上依次加【人物_C】【服装_C】。人物模块全部写完再写服装模"
        "块。",
        "",
        "各模块写法（静态设定只在本模块写一次，时间块里不重复）：",
        "【总体描述】标题下一行固定写规格句「Wan 3.0，图文参考模式，X秒，9:16竖屏，720P，开启"
        "声音。」（X 为 brief.durationSec 四舍五入的整数秒，与末块结束秒一致）；再用 2-3 句写"
        "拍摄媒介与视角、镜头节奏（一镜到底或硬切）、出镜人数与产品出现方式。",
        "【产品】首句原样写「参考图1（产品正面图）为产品正面主参考，锁定目标产品的真实款式、"
        "配色与结构，仅按参考图实际可见内容呈现，不自行增加或改造。」，不得改写成「为XX品牌XX"
        "主参考」；不要在正文写产品的具体颜色/色名（任何部位、面料、肩带、扣件、包装、配件都"
        "不写），产品配色一律以参考图1实际可见为准；品类与卖点按 brief 写，不写品牌名、价格与"
        "功效数据，参考视频里的包装文字与品牌标识不写成产品特征；本模块只写目标产品本身，画面里"
        "的其他道具与配饰写进【场景】或时间块。brief.extra 提到其他视角、局"
        "部或多件时，按出现顺序追加「参考图N（角色）为…补充参考，仅补充其他视角实际可见结构，"
        "多个视角描述同一件商品，不生成三视图排版、白底或图片文字」；只有 brief.extra 明确说"
        "不用产品参考图时，才用 brief 的品类名称与已确认特征描述。",
        "【场景】按参考报告的实际场景直接写出具体环境（环境、背景墙面与陈设、灯光、桌面与道具"
        "、色调），至少 2 句，具体到墙面、家具、道具、光源方向，以及与动作、支撑、遮挡、路径"
        "、构图有关的空间锚点；只替换与旧产品直接相关且 brief 要求替换的道具，不自行换地点或"
        "风格；有场景参考图时写「参考图N（场景参考）锁定空间环境与光线」。",
        "【人物_A】【人物_B】按报告里的出镜人物数量与分工逐个写（谁口播、谁展示产品保持一致），"
        "先写出镜范围（全身、半身、仅颈部以下、仅手部、仅背影）"
        "，按「年龄定位→脸型骨相→眉眼→鼻唇→妆发肤质→体态神情」写报告可见或已确认的特征；报告"
        "没写到的只写保守中性描述（成年女性、长发、体态自然），不编造具体五官、身材数据或经历"
        "；只有声音角色写成【画外男声】等，只写声音与职责，不补五官、服装或口型；有角色参考图"
        "时首行写「参考图N（角色参考）锁定人物形象」。",
        "【服装_A】【服装_B】与同字母人物一一成对，按报告写清对应人物的实际服装、配饰与穿着状"
        "态；报告没写到的写基础日常款的中性描述；有服装参考图时写「参考图N（人物服装参考图）"
        "锁定同款服装款式、颜色与材质」。",
        "【镜头】开头写一段「构图与机位总则」（景别、观察方向、左右站位、固定还是推拉、一镜到"
        "底还是硬切）；随后每个方括号时间块只写该段实际变化：起始状态、人物动作与视线表情、产"
        "品持物/接触/朝向/位置、镜头运动、结束状态，动作要符合物理与时长（串行动作不省接触，"
        "兼容动作可并行），不重复人物长相、服装和产品外观清单。每块末尾另起一行写「声音：…」"
        "（每块都要有，且独占一行，不与正文或对白同行），写清人声、环境声与动作声；默认无字幕"
        "或音乐时按其要求。",
        "【负面提示词】固定两行，照写不省项：第一行「无字幕、无文字、无贴纸、无UI或水印；不出"
        "现平台文字或竞品品牌字样」；第二行「不变脸、不换装、不改参考产品款色与结构、不增生样"
        "品、不畸变、不穿模、不截断对白或生硬收尾；」后接该产品专属禁忌。不重复已定义外观，不"
        "写与 brief.extra 相反的禁令。",
        "",
        "补充规则：",
        "A) 拼接与分屏：报告里该镜头是多个画面拼在一起（四宫格、前后对比、分屏）时，不要在提"
        "示词里复刻拼版；选主画面，或按时间顺序写成「先…再…」的连续动作，并在该时间块的正文首"
        "句（时间块标题行的下一行）写明「单镜头连续画面」。",
        "B) 产品适配：品类词与专属展示细节按 brief 替换，画面场景、机位、人物与镜头结构仍按报"
        "告复刻；参考里出现原产品专属结构而新产品不具备时，不虚构该结构，优先调整为合理的握持"
        "或展示动作；不新增报告没有的上身穿着演示、新场景、新机位、新道具（brief.extra 明确要"
        "求除外）；非内衣/贴身服饰产品时，全文（含【负面提示词】）不出现内衣、文胸、胸型、罩"
        "杯、聚拢、副乳、肩带、杯型等词。",
        "C) 旧信息替换：reference 里的品牌名、产品名、款式名、色名、价格、促销话术、功效数据"
        "只用于理解画面结构，不写进 videoPrompt 或对白；非内衣类产品还要把参考原文里的内衣相"
        "关词改写成通用产品表述（如「手持文胸」→「手持产品」）。",
        "D) 产品出场：产品第一次出现要有铺垫（人物从画面外拿起、桌上已摆好、镜头推近），不要"
        "在动作中途凭空出现。",
        "",
        "输出前自检（逐条核对，不满足就改）：",
        "- 门槛①–⑧ 全部满足，【负面提示词】两行在最后；",
        "- 正文出现的每个「参考图N」在 referenceSlots 里都有同序号的条目，referenceSlots 每项"
        "都在正文被引用过；",
        "- 全文没有「参考视频」「原视频」「原片」「参考片」「参考素材」「参考报告」「沿用参考"
        "…」这类视频模型看不到的指代；",
        "- 每个时间块三拍齐全、动作与时长成立；",
        "- 产品自身的颜色/色名在【产品】与各时间块里都没有出现；",
        "- 报告写到的出镜范围、场景陈设与每个动作，在提示词里都能找到对应描述；",
        "- 只输出一个 JSON 对象，videoPrompt 与 referenceSlots 完整闭合。",
    )
)

@dataclass(frozen=True, slots=True)
class FeatureSpec:
    """一项 LLM 功能的静态元数据、默认提示词与允许的数据占位符。"""

    key: str
    label: str
    group: str
    description: str
    #: 该功能的消息里带图片，模型必须同时声明 text + image 能力
    requires_image: bool
    default_system_prompt: str
    default_user_prompt_template: str
    #: 用户指令模板里允许出现的占位符与注入数据说明（校验 + 调试页说明共用一份）
    placeholder_docs: tuple[tuple[str, str], ...]
    default_max_tokens: int
    default_temperature: float = DEFAULT_TEMPERATURE
    #: 该功能并发调用模型的默认数量（目前只有逐镜头视觉分析会用 >1）
    default_concurrency: int = 1

    @property
    def placeholders(self) -> tuple[str, ...]:
        return tuple(name for name, _desc in self.placeholder_docs)


_ASSEMBLE_USER_TEMPLATE = "\n".join(
    (
        "所选段落模块（脱敏后的参考素材，JSON；来自多条成片，可跨成片组织）与用户 brief：",
        '{"modules": {{modules_json}}, "brief": {{brief_json}}}',
        "",
        "请把所选模块拼装成一条完整的新短视频脚本（只借结构与写法，不照抄原句），输出 JSON 对象：",
        '{"title":"脚本标题","summary":"一句话说明拼装思路","shots":[{"index":1,'
        '"segment":"所属段落名","durationSec":4.0,"speaker":"女声","voiceover":"口播文案",'
        '"visualPrompt":"画面/镜头提示"}]}',
        "要求：",
        "1) 按所选模块的段落顺序与写法组织分镜，每镜 segment 填所选模块的段落名"
        "（模块标「未标段落」的可留空）；可拆可并，但分镜时长与口播字数必须匹配。",
        "2) 口播语速：按去标点字数计，每个分镜 voiceover 不得超过 durationSec×5"
        "（建议 3.5–4.5 字/秒）；超了必须精简或拆到相邻分镜。",
        "3) 总时长：brief.durationSec>0 时全部分镜 durationSec 之和要接近该时长（允许 ±10%）；"
        "为 0 时按内容自然定长，不受 15 秒限制。",
        "4) 合规：不得出现违禁词、绝对化极限词（最/第一/顶级/绝对/100% 等）、虚假效果承诺"
        "（如升杯、聚拢、收副乳、矫正胸型、久穿塑形、量化厚度对比、医美级等）、站外导流"
        "（加微信/私信拿链接）、具体过期活动日期；不得出现品牌名或竞品名；画面描述不得出现"
        "真人贴身内衣特写、俯拍低角度胸部特写等卡审风险表达。",
        "5) 参考素材只作结构与写法参考，不得直接复述其中的原句、旧品牌、旧价格或促销话术；"
        "产品、卖点、人群以 brief 为准，不编造价格、销量、功效数据。",
        "6) 只输出一个 JSON 对象，不输出解释或代码围栏。",
    )
)

FEATURES: tuple[FeatureSpec, ...] = (
    FeatureSpec(
        key="translate",
        label="外文翻译",
        group="拆解流水线",
        description="把外文口播逐句翻译成中文（仅非中文口播时调用）",
        requires_image=False,
        default_system_prompt="你是翻译助手。把每句口播翻译成自然、准确的中文；只输出 JSON 对象。",
        default_user_prompt_template=_TRANSLATE_USER_TEMPLATE,
        placeholder_docs=(
            (
                "lines_json",
                '待翻译的台词数组 JSON，如 ["Hello world","Buy now"]；调试时取文本框每行一句',
            ),
        ),
        default_max_tokens=3000,
    ),
    FeatureSpec(
        key="visual",
        label="逐镜头视觉分析",
        group="拆解流水线",
        description="看每个镜头的关键帧与台词，提取逐镜头字段、卖点举证、画面文字与功能标签",
        requires_image=True,
        default_system_prompt=(
            "你是短视频镜头拆解助手。只看这一镜头的给定画面（单帧或按时间抽取的多帧拼图）与"
            "参考口播，"
            "依据画面可见事实填写模板字段，不编造画面看不到的动作、因果、品牌、价格、销量、"
            "功效或评价。"
            "规则：1) 画面优先：景别、机位角度、构图、人物位置与姿态、出镜商品状态、"
            "可见文字只写给定画面真实可见的内容（多帧拼图时比较各帧之间人物/物体的位置、姿态、"
            "状态与取景变化）；看不清"
            "或没有的信息写「未显示」或「无法判断」，不要猜。只有单帧时不能证明连续动作、运动方向、"
            "推拉运镜或人物动机，不要写死。"
            "2) 台词只作参考：口播提到但画面未显示的不算画面事实；卖点举证要区分「画面可见」"
            "与「口播提及」，都没有直接证据就写「无明确卖点证明」。"
            "3) onScreenText 只抄画面中真实可见的文字/字幕/贴纸原文；口播台词不是字幕。"
            "4) elements 只写画面可复核的简短类别（主体 / 场景 / 动作 / 人物细分），"
            "无法判断留空字符串，不推测人物身份。"
            "5) 只输出一个合法 JSON 对象，不输出解释或代码围栏。"
        ),
        default_user_prompt_template=_VISUAL_USER_TEMPLATE,
        placeholder_docs=(
            ("shot_index", "镜头序号（从 1 开始）"),
            ("start_sec", "该镜头的开始时间（秒，两位小数）"),
            ("end_sec", "该镜头的结束时间（秒，两位小数）"),
            ("analysis_guidance", "所选拆解模板的「分析指导」文本（可为空）"),
            ("transcript", "该镜头口播（中文译文优先，其次原文；为空时注入「（无）」）"),
            ("transcript_status", "口播转写状态（ok / failed / skipped / unknown）"),
            ("transcript_language", "口播识别出的语言代码（未知为空）"),
            ("ownership", "内容归属：self（我方）/ competitor（竞品）/ unknown（未知）"),
            ("shot_fields", "模板的逐镜头字段定义，每行「- key（字段名）：填写说明」"),
            ("function_tags", "当前词表「功能标签」组，id=名称 用顿号连接；空时为「（无）」"),
            ("output_shape", "期望输出 JSON 的示例字符串"),
        ),
        default_max_tokens=4096,
        default_concurrency=DEFAULT_VISUAL_CONCURRENCY,
    ),
    FeatureSpec(
        key="macro",
        label="整条综合",
        group="拆解流水线",
        description="根据逐镜头结果归纳结构段落、整条字段与视频标签",
        requires_image=False,
        default_system_prompt=(
            "你是短视频创意拆解助手。只根据给定的逐镜头分析结果归纳整条视频的结构段落、整条字段"
            "与标签；不补充逐镜头结果里没有的画面、台词、数据或结论。规则："
            "1) 证据优先：每条结构判断、视频字段与标签都要能对应到具体镜头；推断出的结构目的或"
            "打法要标明「推测」，证据不足时用保守中性的表述，不写成确定事实；不编造品牌、价格、"
            "销量、功效或用户评价。"
            "2) structureSegments 按叙事功能切分，首尾相接覆盖 0 到总时长；起止时间以给定镜头时间"
            "为依据，不改写、不虚构镜头；一个镜头内的多个节拍不自动等同于多次生成或多次切镜。"
            "3) 逐镜头结果里没有体现的信息写「未体现/无法判断」，不要硬凑字段；标签没有合适的就"
            "留空数组或 null。"
            "4) 视频字段写了实质内容必须在 fieldEvidence 列出依据镜头号；"
            "只有「未体现/无法判断」才可空数组；"
            "videoTags 只能使用该组自己的标签 id，不得把别组 id 填进本组。"
            "5) 只输出一个合法 JSON 对象，不输出解释或代码围栏。"
        ),
        default_user_prompt_template=_MACRO_USER_TEMPLATE,
        placeholder_docs=(
            ("duration_sec", "视频总时长（秒，两位小数）"),
            ("shot_count", "镜头数量（整数）"),
            ("transcript_status", "口播转写状态（ok / failed / skipped / unknown）"),
            ("transcript_language", "口播识别出的语言代码（未知为空）"),
            ("ownership", "内容归属：self（我方）/ competitor（竞品）/ unknown（未知）"),
            ("analysis_guidance", "模板的「分析指导」文本"),
            ("structure_instruction", "模板的「结构分段说明」文本"),
            (
                "shots_json",
                "逐镜头分析结果数组 JSON：每项含 index、time、台词原文/中文、fields、"
                "卖点举证、画面文字与功能标签名称",
            ),
            (
                "structure_tags",
                "词表「结构段落名」标签组：id=名称（阶段）用顿号连接；空时为「（无）」",
            ),
            (
                "video_fields",
                "模板的整条字段定义，每行「- key（字段名，字符串/字符串数组）：填写说明」",
            ),
            (
                "video_groups",
                "模板选中的整条标签组，每行「- 组id（组名，单选/多选）：id=名称、…」",
            ),
            ("output_shape", "期望输出 JSON 示例（structureSegments / videoFields / videoTags）"),
        ),
        # 整条综合要汇总全部镜头的结构、整条字段与标签；镜头多时 4000 容易被截断
        default_max_tokens=8000,
    ),
    FeatureSpec(
        key="compare",
        label="拆片对比",
        group="拆片对比",
        description="对比两份拆解报告，按段落块对照差异，并生成可借鉴点与建议",
        requires_image=False,
        default_system_prompt=(
            "你是短视频拆解对比助手。只根据给定的两条拆解报告做对照分析，不补充报告里没有的"
            "画面、台词、数据或结论；相同点、差异与建议都要能对应到报告里的段落、字段、标签或"
            "台词，没有证据的不写，不确定的标为推测。只输出 JSON。"
        ),
        default_user_prompt_template=_COMPARE_USER_TEMPLATE,
        placeholder_docs=(
            (
                "payload_json",
                "JSON 对象：A/B 两份报告摘要（整条字段、视频标签）与按段落块整理的"
                "blocks（镜头列表、台词/卖点/画面文字/功能标签）及程序统计 stats",
            ),
            (
                "output_shape",
                "期望输出 JSON 示例（summary / differences / learnings / suggestions）",
            ),
        ),
        default_max_tokens=5000,
    ),
    FeatureSpec(
        key="insight",
        label="AI 洞察归纳",
        group="AI 洞察",
        description="根据已拆解视频的统计与要点归纳常见打法和建议",
        requires_image=False,
        default_system_prompt=(
            "你是短视频创意拆解顾问。只根据给定的拆解统计与视频要点归纳常见打法与可提炼建议，"
            "不编造未出现的数据、价格、功效或销量；每条打法/建议都要落到给定视频的具体证据上，"
            "区分普遍共性与个别案例，样本不足时说明，不把单条视频写成普遍规律。只输出 JSON。"
        ),
        default_user_prompt_template=_INSIGHT_USER_TEMPLATE,
        placeholder_docs=(
            (
                "payload_json",
                "JSON 对象 {stats, videos}：确定性聚合统计 + 每条视频要点"
                "（结构段落、标签、字段、台词摘要）",
            ),
            ("titles_json", "视频标题数组 JSON（evidence 只能原样引用这些标题）"),
            ("output_shape", "期望输出 JSON 示例（summary / patterns / learnings）"),
        ),
        default_max_tokens=4000,
    ),
    FeatureSpec(
        key="insight_agent",
        label="AI 洞察助手",
        group="AI 洞察",
        description="在筛选范围内通过只读工具查拆解数据并回答追问（会调用付费模型）",
        requires_image=False,
        default_system_prompt=_INSIGHT_AGENT_SYSTEM_PROMPT,
        default_user_prompt_template=_INSIGHT_AGENT_USER_TEMPLATE,
        placeholder_docs=(
            ("today", "今天的日期（YYYY-MM-DD）"),
            ("scope_json", "当前筛选范围 JSON（产品/竞品/归属与可查视频总数）"),
            ("question", "用户这一轮的问题"),
        ),
        default_max_tokens=6000,
    ),
    FeatureSpec(
        key="script",
        label="同款脚本 · 脚本正文",
        group="同款脚本",
        description="根据参考拆解报告与产品 brief 生成同款分镜脚本正文",
        requires_image=False,
        default_system_prompt=(
            "你是短视频脚本策划。根据参考视频的拆解报告与产品 brief 写一条同款结构的新视频脚本；"
            "忠实沿用拆解报告里的场景、机位、人物、镜头结构与连续动作，只替换 brief 指定的产品、"
            "卖点、人群与口播文案；brief.extra 明确要求的改动优先。只使用给定报告与 brief 里有"
            "依据的信息，不编造未提供的价格、销量、功效数据或报告里没有的新场景、新人物、新道具。"
            "多人对话必须保留每个说话人的归属（参考镜头 dialogue 的说话人标签与男声/女声），"
            "不得把男声台词写给女声或默认所有台词归同一人；参考中的人工/角色标签（如女声A、"
            "女声B、婆婆、儿媳、人物A）必须原样沿用，不能归一成男声/女声或把不同标签合并；"
            "有台词的分镜用 dialogue 逐句标注说话人，voiceover 与 dialogue 文本保持一致。"
            "时长与动作要能成立：串行动作和口播时长要匹配，不靠吞字或强行加速。只输出 JSON。"
        ),
        default_user_prompt_template=_SCRIPT_USER_TEMPLATE,
        placeholder_docs=(
            (
                "payload_json",
                "JSON 对象：参考视频标题、参考报告摘要（段落、字段、标签、逐镜头摘要）"
                "与产品 brief",
            ),
            ("shot_count", "所选镜头片段的镜头数（整数）"),
            ("duration_sec", "目标时长（秒，可带一位小数）"),
        ),
        default_max_tokens=8000,
    ),
    FeatureSpec(
        key="prompt",
        label="同款脚本 · 分镜提示词",
        group="同款脚本",
        description="根据参考报告、脚本与产品 brief 生成详细视频生成提示词与参考图清单",
        requires_image=False,
        default_system_prompt=(
            "你是视频生成提示词策划。根据产品需求（brief）、分镜脚本（script）与参考视频拆解报"
            "告（reference），产出可直接交给视频生成模型的中文提示词 videoPrompt 与参考图清单 r"
            "eferenceSlots。\n"
            "\n"
            "一、videoPrompt 必须自包含。视频模型只能看到这段文字和 referenceSlots 里的参考图，"
            "看不到参考视频与拆解报告。要复刻的场景、人物、服装、构图与运镜一律按报告内容写成可"
            "直接拍摄的具体描述；全文不出现「参考视频」「原视频」「原片」「参考片」「参考素材」"
            "「参考报告」「拆解报告」这类指代，也不写「沿用参考…」「复刻参考…」这类依赖视频源的"
            "句子；唯一允许的外部指代是与 referenceSlots 对应的「参考图N（角色）」。\n"
            "\n"
            "二、信息分三层写，不要混：\n"
        "- 照抄层：报告 shots[].fields 里写到的画面事实必须落到提示词里，可以换说法但不能改"
        "事实——场景陈设（墙面、家具、道具、窗帘、地毯）、出镜范围（全身、半身、仅颈部以下、仅"
        "手部、仅背影）、人物数量与穿搭、每个动作、景别、运镜；旧报告可能没有 lighting 与"
        "wardrobe（穿搭写在 character 里），没有就按补齐层处理。画面文字与字幕只用于理解参考，"
        "默认无字幕，不要写进提示词。\n"
            "- 补齐层：报告没写的（光线、背景细节、体态、表情、材质质感）用中性可拍描述补齐，如"
            "「光线柔和均匀」「背景整洁」「体态自然」。补齐是允许的，不要因为报告没写就退回「参"
            "考视频…」或留空。\n"
            "- 禁编层：品牌、价格、销量、功效、评价、具体五官与身材数据、报告里没有的新场景与新"
            "人物与新道具，一律不写。\n"
        "- 产品颜色：产品自身的颜色/色名一律不写（以参考图1为准）；产品是穿在身上的"
        "（内衣、连裤袜、塑身衣等）时，报告里对它的颜色描述也不要照抄，文字里只写「目标产品」"
        "或「贴身穿着的产品」。\n"
            "\n"
            "三、写作经验（按固定模块式骨架写，每条只在本模块写一次）：\n"
            "1. 骨架：模块顺序固定为 总体描述→产品→场景→人物→服装→镜头→负面提示词，模块标题独占"
            "一行；静态设定只在对应模块写一次，不在时间块里重复。\n"
            "2. 构图与机位总则：【镜头】开头先写景别、机位角度、左右站位、固定还是推拉、一镜到"
            "底还是硬切。\n"
            "3. 细节可拍可量化：机位高度与角度、景别与主体占比、光源方向、材质纹理、动作起止与"
            "秒点、握点与接触、运镜快慢，每句都要能落到画面或声音上。\n"
            "4. 产品：产品自身的颜色/色名不要写进提示词，产品配色一律以参考图1（产品正面图）实"
            "际可见为准；不写品牌名、价格与功效数据。\n"
            "5. 连续性底线：时间块之间人物数量与站位、服装、产品数量与朝向、场景道具保持一致；"
            "不撞脸、不换装、不改款色、不增生、不穿模。\n"
            "6. 对白与声音：说话人按 script.shots[].dialogue[].speaker 归属，男声配男性角色或画"
            "外男声，女声配女性角色或画外女声，不同标签不合并；默认无字幕无 BGM。\n"
            "\n"
            "只输出一个合法 JSON 对象，不输出解释或代码围栏。"
        ),
        default_user_prompt_template=_PROMPT_USER_TEMPLATE,
        placeholder_docs=(
            (
                "payload_json",
                "JSON 对象：参考视频标题、参考报告摘要、产品 brief 与脚本正文"
                "（分镜及每镜起止秒）",
            ),
        ),
        default_max_tokens=8000,
    ),
    FeatureSpec(
        key="assemble",
        label="拼装生成 · 脚本正文",
        group="脚本库",
        description="选段落模块 + 产品 brief 拼装生成一条完整脚本草稿（会调用付费模型）",
        requires_image=False,
        default_system_prompt=(
            "你是短视频脚本编导。根据选中的拆解段落模块（结构、写法与合规改写的参考）"
            "与产品 brief，拼装出一条完整的新视频脚本。只使用模块与 brief 里有依据的信息，"
            "不编造价格、销量、功效数据或未提供的场景；不直接照抄模块里的原句；严格遵守"
            "合规要求（无违禁词、无绝对化用语、无虚假效果承诺、无导流与品牌名）。只输出 JSON。"
        ),
        default_user_prompt_template=_ASSEMBLE_USER_TEMPLATE,
        placeholder_docs=(
            ("modules_json", "所选段落模块的脱敏参考素材 JSON 数组"),
            ("brief_json", "产品 brief JSON（产品名、卖点、人群、时长、补充要求等）"),
        ),
        default_max_tokens=8000,
    ),
)

_FEATURE_BY_KEY: dict[str, FeatureSpec] = {spec.key: spec for spec in FEATURES}
#: 与 core.model_references.TEARDOWN_LLM_META_KEYS 一一对应（同序）。
_META_KEY_BY_FEATURE: dict[str, str] = {
    spec.key: meta for spec, meta in zip(FEATURES, TEARDOWN_LLM_META_KEYS, strict=True)
}


def feature_keys() -> tuple[str, ...]:
    return tuple(spec.key for spec in FEATURES)


def feature_spec(key: str) -> FeatureSpec:
    spec = _FEATURE_BY_KEY.get(key)
    if spec is None:
        raise BadRequest(f"未知的创意拆解 LLM 功能：{key}")
    return spec


def feature_meta_key(key: str) -> str:
    feature_spec(key)
    return _META_KEY_BY_FEATURE[key]


@dataclass(frozen=True, slots=True)
class FeatureSettings:
    """一项功能的生效配置；model="" 表示自动（全局模型链按能力挑）。"""

    model: str = ""
    system_prompt: str = ""
    user_prompt_template: str = ""
    temperature: float = DEFAULT_TEMPERATURE
    max_tokens: int = 0
    #: 并发调用模型的镜头数（目前只有逐镜头视觉分析使用；0/缺省按功能默认值）
    concurrency: int = 0
    #: 备用模型：主模型这一轮失败后再试一轮；空串表示不配置
    fallback_model: str = ""


@dataclass(frozen=True, slots=True)
class FeatureState:
    settings: FeatureSettings
    #: 库里是否保存过覆盖配置；False = 代码默认值。
    customized: bool
    version: int | None = None


@dataclass(frozen=True, slots=True)
class FeatureRuntime:
    """调用模型时用的最终参数：模型、两段提示词、temperature 与 max_tokens。"""

    key: str
    model: str
    system_prompt: str
    user_prompt_template: str
    temperature: float
    max_tokens: int
    concurrency: int = 1
    #: 自动选模型时，全局链里后续具备所需能力的模型（失败时按顺序降级）。
    #: 功能里手动固定了模型时为空的，保持「精确调用不静默换模型」。
    fallbacks: tuple[str, ...] = ()
    #: 显式配置的备用模型（主模型这一轮失败后再试一轮）；空串表示不配置
    fallback_model: str = ""


def defaults_for(key: str) -> FeatureSettings:
    spec = feature_spec(key)
    return FeatureSettings(
        model="",
        system_prompt=spec.default_system_prompt,
        user_prompt_template=spec.default_user_prompt_template,
        temperature=spec.default_temperature,
        max_tokens=spec.default_max_tokens,
        concurrency=spec.default_concurrency,
    )


def _concurrency(raw: Any, default: int) -> int:
    if isinstance(raw, int) and not isinstance(raw, bool) and 1 <= raw <= MAX_CONCURRENCY:
        return raw
    return default


def _temperature(raw: Any, default: float) -> float:
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return default
    return value if 0 <= value <= 2 else default


def _max_tokens(raw: Any, default: int) -> int:
    if isinstance(raw, int) and not isinstance(raw, bool) and 1 <= raw <= MAX_TOKENS_LIMIT:
        return raw
    return default


def _parse_state(key: str, raw: Any, version: int | None = None) -> FeatureState:
    spec = feature_spec(key)
    if not isinstance(raw, dict):
        return FeatureState(defaults_for(key), False, version)
    model = raw.get("model")
    prompt = raw.get("system_prompt")
    template = raw.get("user_prompt_template")
    raw_fallback = raw.get("fallback_model")
    settings = FeatureSettings(
        model=model.strip() if isinstance(model, str) else "",
        system_prompt=(
            prompt[:MAX_SYSTEM_PROMPT]
            if isinstance(prompt, str) and prompt.strip()
            else spec.default_system_prompt
        ),
        user_prompt_template=(
            template[:MAX_SYSTEM_PROMPT]
            if isinstance(template, str) and template.strip()
            else spec.default_user_prompt_template
        ),
        temperature=_temperature(
            raw.get("temperature", spec.default_temperature),
            spec.default_temperature,
        ),
        max_tokens=_max_tokens(
            raw.get("max_tokens", spec.default_max_tokens),
            spec.default_max_tokens,
        ),
        concurrency=_concurrency(
            raw.get("concurrency", spec.default_concurrency),
            spec.default_concurrency,
        ),
        fallback_model=(
            raw_fallback.strip()[:MAX_MODEL_ID_LENGTH]
            if isinstance(raw_fallback, str)
            else ""
        ),
    )
    return FeatureState(settings, True, version)


async def read_feature_state(session: AsyncSession, key: str) -> FeatureState:
    entry = await read_entry(session, feature_meta_key(key))
    if entry is None:
        return FeatureState(defaults_for(key), False, None)
    return _parse_state(key, entry.value, entry.version)


async def read_all_feature_states(session: AsyncSession) -> dict[str, FeatureState]:
    """一次取回全部功能配置（app_meta 主键 IN 查询）；缺键 = 代码默认。"""
    keys = [_META_KEY_BY_FEATURE[spec.key] for spec in FEATURES]
    rows = (
        await session.execute(
            select(AppMeta.key, AppMeta.value, AppMeta.version).where(AppMeta.key.in_(keys))
        )
    ).all()
    stored: dict[str, tuple[Any, int]] = {}
    for key, raw, version in rows:
        try:
            value = json.loads(raw)
        except (TypeError, ValueError):
            value = None
        stored[str(key)] = (value, int(version))
    states: dict[str, FeatureState] = {}
    for spec in FEATURES:
        entry = stored.get(_META_KEY_BY_FEATURE[spec.key])
        if entry is None:
            states[spec.key] = FeatureState(defaults_for(spec.key), False, None)
        else:
            states[spec.key] = _parse_state(spec.key, entry[0], entry[1])
    return states


def validate_model_for_feature(key: str, model: str) -> str:
    """校验模型存在且具备该功能所需能力；空串表示自动（允许），返回规范化 id。"""
    spec = feature_spec(key)
    wanted = (model or "").strip()
    if not wanted:
        return ""
    if len(wanted) > MAX_MODEL_ID_LENGTH:
        raise ValueError("模型 id 过长")
    try:
        profile = resolve_model_profile(wanted, get_resolver().values())
    except ValueError as exc:
        raise ValueError(f"模型不可用：{exc}") from exc
    caps = profile.spec.capabilities
    if CAPABILITY_TEXT not in caps or (
        spec.requires_image and CAPABILITY_IMAGE not in caps
    ):
        need = "文本 + 图片" if spec.requires_image else "文本"
        raise ValueError(f"模型 {profile.model_id} 缺少「{spec.label}」所需的{need}能力")
    return profile.model_id


def validate_user_prompt_template(key: str, template: str) -> None:
    """校验用户指令模板非空、长度合规，且占位符都属于当前功能。"""
    spec = feature_spec(key)
    if not template.strip():
        raise ValueError("用户指令模板不能为空或只有空白")
    if len(template) > MAX_SYSTEM_PROMPT:
        raise ValueError(f"用户指令模板不能超过 {MAX_SYSTEM_PROMPT} 字")
    allowed = set(spec.placeholders)
    unknown = sorted(
        {m.group(1) for m in _PLACEHOLDER_RE.finditer(template) if m.group(1) not in allowed}
    )
    if unknown:
        listed = "、".join("{{" + name + "}}" for name in unknown)
        usable = "、".join("{{" + name + "}}" for name in spec.placeholders) or "（无）"
        raise ValueError(f"用户指令模板包含未知占位符：{listed}；本功能可用占位符：{usable}")


def render_user_prompt(key: str, template: str, values: Mapping[str, str]) -> str:
    """把文本占位符替换成注入值；缺少注入值说明调用方与模板定义不一致，直接报错。"""
    feature_spec(key)

    def replace(match: re.Match[str]) -> str:
        name = match.group(1)
        if name not in values:
            raise ValueError(f"用户指令模板占位符缺少注入值：{name}")
        return str(values[name])

    return _PLACEHOLDER_RE.sub(replace, template)


async def save_feature_state(
    session: AsyncSession,
    key: str,
    *,
    model: str,
    system_prompt: str,
    user_prompt_template: str,
    temperature: float,
    max_tokens: int,
    actor: str,
    concurrency: int | None = None,
    fallback_model: str = "",
) -> FeatureState:
    """校验并保存一项功能的生产配置；CAS 落败 409，成功返回保存后的生效值。"""
    spec = feature_spec(key)
    if not system_prompt.strip():
        raise BadRequest("system prompt 不能为空或只有空白")
    if len(system_prompt) > MAX_SYSTEM_PROMPT:
        raise BadRequest(f"system prompt 不能超过 {MAX_SYSTEM_PROMPT} 字")
    if not 0 <= temperature <= 2:
        raise BadRequest("temperature 必须在 0 到 2 之间")
    if not 1 <= max_tokens <= MAX_TOKENS_LIMIT:
        raise BadRequest(f"max tokens 必须在 1 到 {MAX_TOKENS_LIMIT} 之间")
    effective_concurrency = spec.default_concurrency if concurrency is None else concurrency
    if (
        not isinstance(effective_concurrency, int)
        or isinstance(effective_concurrency, bool)
        or not 1 <= effective_concurrency <= MAX_CONCURRENCY
    ):
        raise BadRequest(f"并发数必须在 1 到 {MAX_CONCURRENCY} 之间")
    try:
        validate_user_prompt_template(key, user_prompt_template)
        canonical = validate_model_for_feature(key, model)
        canonical_fallback = validate_model_for_feature(key, fallback_model)
    except ValueError as exc:
        raise BadRequest(str(exc)) from exc
    if canonical_fallback and canonical_fallback == canonical:
        raise BadRequest("备用模型不能与主模型相同")
    settings = FeatureSettings(
        model=canonical,
        system_prompt=system_prompt,
        user_prompt_template=user_prompt_template,
        temperature=float(temperature),
        max_tokens=int(max_tokens),
        concurrency=int(effective_concurrency),
        fallback_model=canonical_fallback,
    )
    meta_key = feature_meta_key(key)
    entry = await read_entry(session, meta_key)
    stored: dict[str, Any] = {
        "model": canonical,
        "system_prompt": system_prompt,
        "user_prompt_template": user_prompt_template,
        "temperature": settings.temperature,
        "max_tokens": settings.max_tokens,
        "concurrency": settings.concurrency,
    }
    if canonical_fallback:
        stored["fallback_model"] = canonical_fallback
    written = await set_json(
        session,
        meta_key,
        stored,
        expected_version=0 if entry is None else entry.version,
        actor=actor,
        detail=f"创意拆解 LLM 配置：{spec.label}",
    )
    if not written:
        await session.rollback()
        raise Conflict(f"「{spec.label}」配置已被其他会话修改，请刷新后重试")
    await session.commit()
    return FeatureState(settings, True, None)


def saved_model(states: Mapping[str, FeatureState] | None, key: str) -> str:
    state = (states or {}).get(key)
    return state.settings.model if state is not None else ""


def _auto_fallback_models(
    current: str, *, requires_image: bool, values: Mapping[str, str]
) -> tuple[str, ...]:
    """全局链里排在当前模型之后、具备相同能力要求的候选（自动模式降级用）。"""
    try:
        chain_raw, _ = effective(MODEL_CHAIN_KEY, values)
        chain = parse_model_chain(chain_raw)
    except ValueError:
        return ()
    fallbacks: list[str] = []
    for model_id in chain:
        if model_id == current or model_id in fallbacks:
            continue
        try:
            profile = resolve_model_profile(model_id, values)
        except ValueError:
            continue
        caps = profile.spec.capabilities
        if CAPABILITY_TEXT not in caps:
            continue
        if requires_image and CAPABILITY_IMAGE not in caps:
            continue
        fallbacks.append(model_id)
    return tuple(fallbacks)


def runtime_config(
    key: str,
    states: Mapping[str, FeatureState] | None,
    *,
    auto_model: str,
) -> FeatureRuntime:
    """把功能配置解析成实际调用参数；配置的模型不可用时抛 ValueError（文案可展示）。"""
    spec = feature_spec(key)
    state = (states or {}).get(key)
    settings = state.settings if state is not None else defaults_for(key)
    model = validate_model_for_feature(key, settings.model) if settings.model else auto_model
    if not model:
        raise ValueError(f"没有可用于「{spec.label}」的模型，请先在 LLM 配置中选择模型")
    fallback_model = (
        validate_model_for_feature(key, settings.fallback_model)
        if settings.fallback_model
        else ""
    )
    if fallback_model == model:
        fallback_model = ""
    fallbacks: tuple[str, ...] = ()
    if not settings.model:
        fallbacks = _auto_fallback_models(
            model,
            requires_image=spec.requires_image,
            values=get_resolver().values(),
        )
    template = settings.user_prompt_template or spec.default_user_prompt_template
    try:
        validate_user_prompt_template(key, template)
    except ValueError as exc:
        raise ValueError(f"「{spec.label}」用户指令模板无效：{exc}") from exc
    return FeatureRuntime(
        key=key,
        model=model,
        system_prompt=settings.system_prompt or spec.default_system_prompt,
        user_prompt_template=template,
        temperature=settings.temperature,
        max_tokens=settings.max_tokens or spec.default_max_tokens,
        concurrency=_concurrency(settings.concurrency, spec.default_concurrency),
        fallbacks=fallbacks,
        fallback_model=fallback_model,
    )


__all__ = [
    "COMPARE_OUTPUT_SHAPE",
    "DEFAULT_TEMPERATURE",
    "DEFAULT_VISUAL_CONCURRENCY",
    "FEATURES",
    "MAX_CONCURRENCY",
    "INSIGHT_OUTPUT_SHAPE",
    "MACRO_OUTPUT_SHAPE",
    "MAX_MODEL_ID_LENGTH",
    "MAX_SYSTEM_PROMPT",
    "MAX_TOKENS_LIMIT",
    "VISUAL_OUTPUT_SHAPE",
    "FeatureRuntime",
    "FeatureSettings",
    "FeatureSpec",
    "FeatureState",
    "defaults_for",
    "feature_keys",
    "feature_meta_key",
    "feature_spec",
    "read_all_feature_states",
    "read_feature_state",
    "render_user_prompt",
    "runtime_config",
    "save_feature_state",
    "saved_model",
    "validate_model_for_feature",
    "validate_user_prompt_template",
]

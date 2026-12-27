/* 创意拆解工作台 —— 内存 mock 数据仓（种子数据 + 写操作 + 模拟异步推进）
 * 仅用于 Phase A 前端演示；刷新页面恢复种子。
 */
import type {
  ComparisonBlock,
  ComparisonBlockDiff,
  ComparisonConclusion,
  ComparisonStage,
  ComparisonStats,
  ComparisonView,
  Competitor,
  CreativeItemView,
  CreativeLibraryPage,
  CreativeLibraryParams,
  CreativeTagSummary,
  DisplayStatus,
  LanAddress,
  OwnershipKind,
  Product,
  RemakeItemView,
  ReportFeedbackAdminItem,
  ReportFeedbackAdminList,
  ReportFeedbackItem,
  ReportFeedbackList,
  ReportResult,
  ReportShot,
  ReportStage,
  ReportStatus,
  ReportTagUpdateInput,
  ScriptBody,
  ScriptBrief,
  ScriptDraft,
  ScriptTask,
  StructureSegment,
  Tag,
  TagGroup,
  TagGroupWithTags,
  TagStage,
  TeardownItemMetricsView,
  TeardownMetricSnapshotView,
  TeardownReportEvidence,
  TeardownReportRaw,
  TeardownReportView,
  TeardownRuleBindings,
  TeardownTaskBatch,
  TeardownTaskBatchDetail,
  TeardownTaskBatchItem,
  TeardownTemplate,
  TemplateSpec,
  TranscriptSegment,
  VideoFieldValue,
  VideoTagGroupValue,
  YoumiImportResult,
  YoumiSearchMode,
  YoumiSearchResponse,
  YoumiSearchResult,
  YoumiStatus,
} from './types';

import {
  EMPTY_LIBRARY_FILTER,
  compareGroups,
  computeFacets,
  filterCreativeItems,
  sortCreativeItems,
  type LibraryFilter,
} from './selectors';

export class StoreError extends Error {
  status: number;
  constructor(message: string, status = 400) {
    super(message);
    this.name = 'StoreError';
    this.status = status;
  }
}

const G_STRUCTURE = 'g-structure';
const G_FORM = 'g-form';
const G_TECH_OPEN = 'g-tech-open';
const G_TECH_MID = 'g-tech-mid';
const G_TECH_END = 'g-tech-end';
const G_CUSTOM = 'g-custom';
const G_FUNCTION = 'g-function';
const TEMPLATE_BUILTIN = 'builtin';
const TEMPLATE_CUSTOM = 'tpl-custom';
const SIM_TOTAL_MS = 4200;
const COMPARE_TOTAL_MS = 1800;
const IMPORT_TOTAL_MS = 1200;

interface ItemRecord {
  id: string;
  title: string;
  origin: 'upload' | 'youmi_web';
  sourceLabel: string;
  sourceUrl: string;
  keyword: string;
  platform: string;
  authorName: string;
  sourceMeta: { metrics?: string; ranking?: string };
  durationSec: number;
  coverSeed: string;
  productId: string | null;
  ownershipKind: OwnershipKind;
  competitorId: string | null;
  importStatus: 'importing' | 'ready' | 'failed';
  importError: string;
  importReadyAtMs: number;
  createdAtMs: number;
  language: string;
  translated: boolean;
  externalId: string;
  sourceType: 'competitor' | 'track' | 'keyword' | 'upload';
  period?: string;
  matchStatus?: string;
  yytVideoId?: string;
}

interface MetricSnapshotRecord {
  id: string;
  source: string;
  videoId: string;
  title: string;
  periodStart: string;
  periodEnd: string;
  authorName: string;
  metrics: Record<string, number | null>;
  fetchedAtMs: number;
  createdBy: string;
}

interface RuleBindingRecord {
  productId: string;
  templateId: string;
  updatedBy: string;
  updatedAtMs: number;
}

interface ReportRecord {
  id: string;
  itemId: string;
  templateId: string;
  templateRevision: number;
  templateName: string;
  templateSnapshot: TemplateSpec;
  status: ReportStatus;
  stage: ReportStage;
  errorMessage: string;
  createdAtMs: number;
  startedAtMs: number;
  finishedAtMs: number | null;
  models: string;
  usage: number | null;
  result: ReportResult | null;
  failAtStage: ReportStage | null;
  totalShots: number;
}

interface ComparisonRecord {
  id: string;
  leftReportId: string;
  rightReportId: string;
  status: 'running' | 'succeeded' | 'failed';
  conclusion: ComparisonConclusion | null;
  model: string;
  createdAtMs: number;
  finishedAtMs: number | null;
}

interface TaskBatchItemRecord {
  videoId: string;
  title: string;
  state: string;
  error: string;
  sourceRow: number;
  sourceSheet: string;
  itemId: string;
  reportId: string;
  stage: string;
  downloadState?: string;
  attempts?: number;
  updatedAtMs?: number;
}

interface TaskBatchRecord {
  id: string;
  name: string;
  source: string;
  status: string;
  plan: Record<string, unknown>;
  fileName?: string;
  createdAtMs: number;
  updatedAtMs: number;
  items: TaskBatchItemRecord[];
}

interface StoreState {
  tagGroups: TagGroup[];
  tags: Tag[];
  products: Product[];
  competitors: Competitor[];
  items: ItemRecord[];
  reports: ReportRecord[];
  templates: TeardownTemplate[];
  ruleBindings: RuleBindingRecord[];
  metricSnapshots: MetricSnapshotRecord[];
  taskBatches: TaskBatchRecord[];
  agentThreadIds: string[];
  remake: { creativeItemId: string; addedAtMs: number }[];
  scripts: ScriptDraft[];
  comparisons: ComparisonRecord[];
  feedbacks: ReportFeedbackItem[];
  youmiStatus: YoumiStatus;
  seq: number;
}

/* ------------------------------------------------------------------ */
/* 内置模板与种子标签                                                    */
/* ------------------------------------------------------------------ */

function builtinSpec(): TemplateSpec {
  return {
    name: '参考图式创意拆解',
    description: '拆镜头、结构、标签与整条打法',
    analysisGuidance: '只基于画面/口播/OCR证据；推断要标明；不编造品牌、销量、功效。',
    structureInstruction: '按叙事功能把全片切成若干连续段落（可跨镜头），每段给出起止时间，并从「结构段落名」标签组里选一个标签；无合适标签则留空。',
    shotFields: [
      { key: 'visual', label: '画面', type: 'text', instruction: '画面内容、动作、表情、运镜' },
      { key: 'scene', label: '场景', type: 'text', instruction: '拍摄场景、环境、服化道' },
      { key: 'character', label: '人物', type: 'text', instruction: '出镜人物/模特特征、穿搭' },
    ],
    videoFields: [
      { key: 'hook_5s', label: '5秒钩子', type: 'text', source: 'text', badge: '', instruction: '前5秒如何留人' },
      { key: 'mid_selling_points', label: '中部卖点', type: 'list', source: 'text', badge: '', instruction: '中段依次讲的卖点，短词条数组，按出现顺序' },
      { key: 'ending_guide', label: '尾部引导', type: 'text', source: 'text', badge: '', instruction: '结尾如何引导下单/进直播间' },
      { key: 'price_mechanism', label: '价格机制', type: 'text', source: 'text', badge: '', instruction: '价格、优惠、赠品机制' },
      { key: 'audience', label: '视频人群', type: 'text', source: 'text', badge: 'ai_guess', instruction: '目标人群推测' },
      { key: 'viral_attribution', label: '爆点归因', type: 'text', source: 'text', badge: 'ai_draft', instruction: '为什么能跑起来：钩子/节奏/卖点/价格链路' },
      { key: 'content_direction', label: '内容方向', type: 'text', source: 'text', badge: '', instruction: '内容方向/主题定位（种草测评、剧情反转、活动促销、口播讲解等），一句话' },
      { key: 'product_info', label: '产品信息', type: 'text', source: 'text', badge: '', instruction: '视频里展示或口播提到的产品信息（品牌/品类/款式/规格/颜色等）；没有写「未体现」' },
      { key: 'core_selling_points', label: '核心卖点', type: 'list', source: 'text', badge: '', instruction: '整条视频主打的核心卖点，短词条数组，按出现顺序；不编造' },
      { key: 'pain_points', label: '痛点', type: 'text', source: 'text', badge: '', instruction: '视频里提到或演示的用户痛点/需求场景；没有写「未体现」' },
      { key: 'trust_evidence', label: '信任证据', type: 'text', source: 'text', badge: '', instruction: '视频里的信任背书证据（实测对比、检测认证、销量口碑等）；没有写「未体现」' },
    ],
    videoTagGroupIds: [G_FORM, G_TECH_OPEN, G_TECH_MID, G_TECH_END, G_CUSTOM],
    shotTagGroupId: G_FUNCTION,
  };
}

function customSpec(): TemplateSpec {
  const base = builtinSpec();
  return {
    ...base,
    name: '精简口播模板',
    description: '只保留钩子、卖点、尾部引导与归因',
    shotFields: base.shotFields.filter((f) => f.key !== 'scene'),
    videoFields: base.videoFields.filter((f) => ['hook_5s', 'mid_selling_points', 'ending_guide', 'viral_attribution'].includes(f.key)),
  };
}

function seedTagGroups(): TagGroup[] {
  return [
    { id: G_STRUCTURE, name: '结构段落名', purpose: 'structure', selectionMode: 'single', aiSelectable: true, sortOrder: 1 },
    { id: G_FORM, name: '创意形式', purpose: 'video', selectionMode: 'multi', aiSelectable: true, sortOrder: 2 },
    { id: G_TECH_OPEN, name: '手法·开头', purpose: 'video', selectionMode: 'multi', aiSelectable: true, sortOrder: 3 },
    { id: G_TECH_MID, name: '手法·中段', purpose: 'video', selectionMode: 'multi', aiSelectable: true, sortOrder: 4 },
    { id: G_TECH_END, name: '手法·结尾', purpose: 'video', selectionMode: 'multi', aiSelectable: true, sortOrder: 5 },
    { id: G_CUSTOM, name: '自定义', purpose: 'video', selectionMode: 'multi', aiSelectable: false, sortOrder: 6 },
    { id: G_FUNCTION, name: '功能标签', purpose: 'shot', selectionMode: 'multi', aiSelectable: true, sortOrder: 7 },
  ];
}

function seedTags(): Tag[] {
  const raw: [string, string, TagStage][] = [
    [G_STRUCTURE, '场景钩子', 'opening'],
    [G_STRUCTURE, '对比悬念', 'opening'],
    [G_STRUCTURE, '痛点共情', 'opening'],
    [G_STRUCTURE, '引出产品', 'opening'],
    [G_STRUCTURE, '实测演示', 'middle'],
    [G_STRUCTURE, '产品介绍', 'middle'],
    [G_STRUCTURE, '场景痛点', 'middle'],
    [G_STRUCTURE, '卖点强化', 'middle'],
    [G_STRUCTURE, '信任背书', 'middle'],
    [G_STRUCTURE, '价格福利', 'middle'],
    [G_STRUCTURE, '引导直播间', 'ending'],
    [G_STRUCTURE, '限时活动', 'ending'],
    [G_STRUCTURE, '结尾收束', 'ending'],
    [G_FORM, '口播', null],
    [G_FORM, '剧情', null],
    [G_FORM, '实测对比', null],
    [G_FORM, '反差', null],
    [G_FORM, '开箱测评', null],
    [G_FORM, '伪实拍', null],
    [G_FORM, '混剪', null],
    [G_FORM, '场景种草', null],
    [G_FORM, '其他', null],
    [G_TECH_OPEN, '效果承诺', null],
    [G_TECH_OPEN, '使用效果', null],
    [G_TECH_OPEN, '新鲜猎奇', null],
    [G_TECH_OPEN, '痛点提问', null],
    [G_TECH_MID, '使用体验', null],
    [G_TECH_MID, '高性价比', null],
    [G_TECH_MID, '对比演示', null],
    [G_TECH_END, '限时活动', null],
    [G_TECH_END, '命令式', null],
    [G_TECH_END, '暗示购买', null],
    [G_TECH_END, '引导关注', null],
    [G_FUNCTION, '产品展示', null],
    [G_FUNCTION, '使用演示', null],
    [G_FUNCTION, '效果对比', null],
    [G_FUNCTION, '痛点表达', null],
    [G_FUNCTION, '口播引导', null],
    [G_FUNCTION, '场景展示', null],
    [G_FUNCTION, '卖点演示', null],
  ];
  return raw.map(([groupId, name, stage], i) => ({
    id: 't-' + String(i + 1).padStart(2, '0'),
    groupId,
    name,
    stage,
    sortOrder: i + 1,
    active: true,
  }));
}

/* ------------------------------------------------------------------ */
/* 内容生成器（seed 与模拟拆解共用）                                      */
/* ------------------------------------------------------------------ */

const LINE_POOL: [string, string][] = [
  ['别再买又大又沉的了，这款真的能直接揣进口袋', '别再买又大又沉的了，这款真的能直接揣进口袋'],
  ['先看亮度，一开就是整片都照亮，夜里走路心里有底', '先看亮度，一开就是整片都照亮，夜里走路心里有底'],
  ['三档模式随手切一下，露营、夜钓、应急都够用', '三档模式随手切一下，露营、夜钓、应急都够用'],
  ['拿普通款来对比一下，光斑更集中，射程直接翻倍', '拿普通款来对比一下，光斑更集中，射程直接翻倍'],
  ['挥手就能亮，手上拿着东西也不用腾出手去按开关', '挥手就能亮，手上拿着东西也不用腾出手去按开关'],
  ['泼水进去擦干照常用，户外淋雨也不慌', '泼水进去擦干照常用，户外淋雨也不慌'],
  ['背带一扣直接解放双手，走夜路也能装进口袋', '背带一扣直接解放双手，走夜路也能装进口袋'],
  ['今天下单两位数带走，还送四片备用镜片', '今天下单两位数带走，还送四片备用镜片'],
  ['点头像进直播间，报暗号还能再减五块', '点头像进直播间，报暗号还能再减五块'],
  ['这周露营出门，后备箱里真的少不了这一只', '这周露营出门，后备箱里真的少不了这一只'],
  ['最后再强调一遍，两位数到手，拍完就能发', '最后再强调一遍，两位数到手，拍完就能发'],
  ['喜欢的朋友别犹豫，点下方链接直接安排', '喜欢的朋友别犹豫，点下方链接直接安排'],
];

const LINE_POOL_JA: [string, string][] = [
  ['小さくて軽いのに、明るさは本物です', '体积小、重量轻，亮度却很能打'],
  ['三つのモードをワンタッチで切り替えできます', '三种模式一键切换'],
  ['普通のライトと比べると、光の届く距離が全然違います', '和普通灯对比，照射距离完全不同'],
  ['雨の日でも安心して使える防水設計です', '雨天也能放心使用的防水设计'],
  ['今なら二桁価格で、替えレンズも付いてきます', '现在两位数价格，还附送替换镜片'],
  ['詳しくはプロフィールのリンクからチェックしてください', '详情请从主页链接查看'],
];

const SELLING_POOL = [
  '亮度高、照射范围广',
  '轻小便携、随取随用',
  '多档位调节、适配多场景',
  '续航持久、可反复充电',
  '防水耐摔、户外可靠',
  '两位数价格、性价比高',
];

const ON_SCREEN_POOL = ['一开即亮', '三档调光', '两位数带走', 'IPX6 防水', '挥手感应', '送 4 片镜片'];

function pad(n: number): string {
  return String(n).padStart(2, '0');
}

function fmtTime(sec: number): string {
  const s = Math.max(0, Math.round(sec));
  return Math.floor(s / 60) + ':' + pad(s % 60);
}

export function formatDurationLabel(sec: number): string {
  return fmtTime(sec);
}

function activeTagsOf(state: { tags: Tag[]; tagGroups: TagGroup[] }, groupId: string, aiOnly = false): Tag[] {
  return state.tags
    .filter((t) => t.groupId === groupId && t.active && (!aiOnly || isAiGroup(state.tagGroups, groupId)))
    .sort((a, b) => a.sortOrder - b.sortOrder);
}

function isAiGroup(groups: TagGroup[], groupId: string): boolean {
  return groups.find((g) => g.id === groupId)?.aiSelectable !== false;
}

function groupById(groups: TagGroup[], id: string): TagGroup | undefined {
  return groups.find((g) => g.id === id);
}

function buildResult(item: ItemRecord, spec: TemplateSpec, state: StoreState, opts?: { nullSegment?: boolean }): ReportResult {
  const product = state.products.find((p) => p.id === item.productId);
  const productName = product?.name ?? '这款产品';
  const shotCount = Math.max(4, Math.min(12, Math.round(item.durationSec / 3.2) || 6));
  const weights = Array.from({ length: shotCount }, (_, i) => 1 + ((i * 7 + item.title.length) % 5) * 0.12);
  const weightSum = weights.reduce((a, b) => a + b, 0);
  const durations: number[] = [];
  let acc = 0;
  for (let i = 0; i < shotCount; i++) {
    const remain = item.durationSec - acc;
    const d = i === shotCount - 1 ? remain : Math.max(0.8, Math.round(((item.durationSec * weights[i]) / weightSum) * 10) / 10);
    durations.push(Math.max(0.6, d));
    acc += d;
  }
  const total = durations.reduce((a, b) => a + b, 0);
  // 归一化确保总时长等于视频时长
  const scale = item.durationSec / total;
  const times: { start: number; end: number }[] = [];
  let cursor = 0;
  for (let i = 0; i < shotCount; i++) {
    const d = durations[i] * scale;
    const start = Math.round(cursor * 10) / 10;
    cursor += d;
    const end = i === shotCount - 1 ? item.durationSec : Math.round(cursor * 10) / 10;
    times.push({ start, end: Math.max(end, start + 0.3) });
  }

  // 结构段落：开头 / 中段 / 结尾（按镜头分组）
  const structureTags = activeTagsOf(state, G_STRUCTURE, true);
  const segBounds = [
    [0, Math.max(1, Math.round(shotCount * 0.2))],
    [Math.max(1, Math.round(shotCount * 0.2)), Math.max(2, Math.round(shotCount * 0.78))],
    [Math.max(2, Math.round(shotCount * 0.78)), shotCount],
  ];
  const segTagChoices = [
    structureTags.find((t) => t.name === '对比悬念') ?? structureTags[0],
    structureTags.find((t) => t.name === '实测演示') ?? structureTags[0],
    structureTags.find((t) => t.name === '引导直播间') ?? structureTags[structureTags.length - 1],
  ];
  const segments: StructureSegment[] = segBounds.map(([from, to], idx) => {
    const fromIdx = Math.min(from, shotCount - 1);
    const toIdx = Math.max(fromIdx + 1, Math.min(to, shotCount));
    const tag = opts?.nullSegment && idx === 2 ? undefined : segTagChoices[idx];
    return {
      index: idx,
      startSec: times[fromIdx]?.start ?? 0,
      endSec: times[Math.min(toIdx - 1, shotCount - 1)]?.end ?? item.durationSec,
      tagId: tag?.id ?? null,
      label: tag?.name ?? '',
      stage: tag?.stage ?? null,
    };
  });

  const languageJa = item.language === 'ja';
  const lines = languageJa ? LINE_POOL_JA : LINE_POOL;

  const functionTags = activeTagsOf(state, G_FUNCTION, true);
  const shots: ReportShot[] = times.map((t, i) => {
    const segIdx = segments.findIndex((s) => i >= Math.min(segBounds[s.index][0], shotCount - 1) && i < Math.max(Math.min(segBounds[s.index][0], shotCount - 1) + 1, Math.min(segBounds[s.index][1], shotCount)));
    const line = lines[(i + item.title.length) % lines.length];
    const fields: Record<string, string> = {};
    spec.shotFields.forEach((f) => {
      if (f.key === 'visual') {
        fields[f.key] = ['手持产品向镜头推进，展示灯头细节', '户外夜景中打开强光，光线扫过树梢', '手腕轻转展示侧面与背夹', '对着镜头做前后对比，光斑明显变大', '挥一下手点亮灯光，表情惊讶', '把灯放进水里再拿起，甩干后继续亮'][i % 6];
      } else if (f.key === 'scene') {
        fields[f.key] = ['室内桌面 · 暖光背景', '夜晚林间小路', '车内后备箱', '露营天幕下', '夜钓河边'][i % 5];
      } else if (f.key === 'character') {
        fields[f.key] = ['短发女生，深色冲锋衣', '戴眼镜男生，灰色卫衣', '空镜无人物', '中年男性，户外马甲'][i % 4];
      } else {
        fields[f.key] = '「' + f.label + '」：围绕《' + item.title + '》的' + f.label + '说明（mock 内容）';
      }
    });
    return {
      index: i + 1,
      startSec: t.start,
      endSec: t.end,
      segmentIndex: segIdx >= 0 ? segIdx : 0,
      transcriptOriginal: line[0],
      transcriptZh: line[1],
      onScreenText: i % 2 === 0 ? [ON_SCREEN_POOL[i % ON_SCREEN_POOL.length]] : [],
      provenSellingPoints: SELLING_POOL[(i + item.title.length) % SELLING_POOL.length],
      functionTags: functionTags.length > 0 ? [{ tagId: functionTags[i % functionTags.length].id, name: functionTags[i % functionTags.length].name }] : [],
      fields,
      keyframeSeed: item.coverSeed + '-s' + i,
      evidenceRefs:
        i === 0
          ? [
              {
                claim: '卖点有画面文字佐证',
                source: 'ocr',
                quote: ON_SCREEN_POOL[0],
                frameIndex: 0,
                verified: true,
              },
              {
                claim: '画面展示产品细节',
                source: 'frame',
                quote: '手持产品向镜头推进，展示灯头细节',
                frameIndex: 0,
                verified: false,
              },
            ]
          : [],
    };
  });

  const videoFields: VideoFieldValue[] = spec.videoFields.map((f) => {
    let value: string | string[] | null;
    if (f.source === 'audio') {
      value = null;
    } else if (f.key === 'hook_5s') {
      value = '前5秒直接用「' + (productName || '这款') + '到底值不值」的强对比提问开场，抛出「小但更亮」的反差结论，先把目标人群留住。';
    } else if (f.key === 'content_direction') {
      value = '实测对比型种草口播：先用强对比提问抛结论，再用实拍展示亮度和功能，最后用低价引导下单。';
    } else if (f.key === 'product_info') {
      value = '主推便携小手电：尾部磁吸、伸缩变焦、三档调光、USB 充电。';
    } else if (f.key === 'core_selling_points') {
      value = ['小但更亮', '多档调光', '定焦远射', '户外防水'];
    } else if (f.key === 'pain_points') {
      value = '普通小手电体积大不好带，夜钓、巡逻、赶路时看不清远处，续航也不够用。';
    } else if (f.key === 'trust_evidence') {
      value = '中段用远近实拍对比亮度，防水实测演示，并附带备用镜片赠送。';
    } else if (f.key === 'mid_selling_points' || (f.type === 'list' && f.label.includes('卖点'))) {
      value = ['轻小便携', '亮度', '多档位', '定焦远射', '大泛光', '户外适用'];
    } else if (f.key === 'ending_guide') {
      value = '结尾用「点击下方链接，两位数带回家」做低价引导，并反复提示点头像进直播间，推动停留与下单。';
    } else if (f.key === 'price_mechanism') {
      value = '主打两位数价格；中段提「大放光价」，进直播间送 4 片备用镜片。';
    } else if (f.key === 'audience') {
      value = '拍给有夜间户外照明需求的人群，如夜钓、巡逻、赶路、干活、露营用户。';
    } else if (f.key === 'viral_attribution') {
      value = '这条跑起来主要靠开头的强对比句式，先把用户拽住，再迅速给出「小但更亮」的反差结论。中段连续用远射、泛光、防水的实拍切换，把亮度与功能直接拍出来，信息密度高、理解成本低。最后再补一个低价锚点，形成「先被震住，再被说服，最后被价格推动」的完整转化链路。';
    } else if (f.type === 'list') {
      value = ['要点一', '要点二', '要点三'];
    } else {
      value = '「' + f.label + '」：围绕《' + item.title + '》的' + f.label + '拆解（mock 内容）。';
    }
    return {
      key: f.key,
      label: f.label,
      type: f.type,
      source: f.source,
      badge: f.badge,
      value,
      evidenceShots: f.key === 'hook_5s' ? [1, 2] : [],
    };
  });

  const videoTags: VideoTagGroupValue[] = spec.videoTagGroupIds
    .map((gid) => groupById(state.tagGroups, gid))
    .filter((g): g is TagGroup => Boolean(g))
    .map((g) => {
      const candidates = activeTagsOf(state, g.id, true);
      let picked: Tag[] = [];
      if (candidates.length > 0) {
        if (g.id === G_FORM) {
          picked = [candidates.find((t) => t.name === '实测对比') ?? candidates[0], candidates.find((t) => t.name === '口播') ?? candidates[1] ?? candidates[0]].filter((t, i, arr) => Boolean(t) && arr.indexOf(t) === i);
        } else if (g.id === G_TECH_OPEN) {
          picked = [candidates.find((t) => t.name === '效果承诺') ?? candidates[0]];
        } else if (g.id === G_TECH_MID) {
          picked = [candidates.find((t) => t.name === '使用体验') ?? candidates[0], candidates.find((t) => t.name === '高性价比') ?? candidates[1] ?? candidates[0]].filter((t, i, arr) => Boolean(t) && arr.indexOf(t) === i);
        } else if (g.id === G_TECH_END) {
          picked = [candidates.find((t) => t.name === '限时活动') ?? candidates[0], candidates.find((t) => t.name === '命令式') ?? candidates[1] ?? candidates[0]].filter((t, i, arr) => Boolean(t) && arr.indexOf(t) === i);
        } else {
          picked = g.selectionMode === 'single' ? [candidates[0]] : candidates.slice(0, 2);
        }
        if (g.selectionMode === 'single') picked = picked.slice(0, 1);
      }
      return {
        groupId: g.id,
        groupName: g.name,
        selectionMode: g.selectionMode,
        aiSelectable: g.aiSelectable,
        tags: picked.map((t) => ({ tagId: t.id, name: t.name })),
      };
    });

  const transcriptSegments: TranscriptSegment[] = shots.map((s) => ({ startSec: s.startSec, endSec: s.endSec, original: s.transcriptOriginal, zh: s.transcriptZh }));
  const warnings: string[] = [];
  if (segments.some((s) => !s.tagId)) warnings.push('结构段落缺少合适标签，请在「改标签」中补充');
  if (item.language !== 'zh' && !item.translated) warnings.push('外文台词尚未翻译');

  return {
    transcriptLanguage: item.language,
    translated: item.translated || item.language === 'zh',
    transcriptSegments,
    shots,
    structureSegments: segments,
    videoFields,
    videoTags,
    warnings,
  };
}

/* ------------------------------------------------------------------ */
/* 种子数据                                                            */
/* ------------------------------------------------------------------ */

interface SeedItemInput {
  id: string;
  title: string;
  origin: 'upload' | 'youmi_web';
  sourceLabel: string;
  sourceUrl?: string;
  keyword?: string;
  platform?: string;
  authorName?: string;
  metrics?: string;
  ranking?: string;
  durationSec: number;
  productId: string | null;
  ownershipKind: OwnershipKind;
  competitorId: string | null;
  language?: string;
  translated?: boolean;
  createdAt: string;
  externalId?: string;
  sourceType: 'competitor' | 'track' | 'keyword' | 'upload';
}

function seedState(): StoreState {
  const now = Date.now();
  const tagGroups = seedTagGroups();
  const tags = seedTags();
  const products: Product[] = [
    { id: 'p-01', name: '户外照明·天火', note: '主打便携强光手电与头灯' },
    { id: 'p-02', name: '露营氛围灯·萤火', note: '露营场景氛围与照明' },
    { id: 'p-03', name: '车载应急灯·护航', note: '车载应急与后备箱收纳' },
  ];
  const competitors: Competitor[] = [
    { id: 'cp-01', name: '奥克斯', status: 'active', shopAccount: 'AUX 奥克斯运动户外旗舰店', douyinUrl: 'https://www.douyin.com/user/aux-outdoor', note: '银龙、黑龙两款，主打两位数价格' },
    { id: 'cp-02', name: 'One Fire 氛围灯', status: 'active', shopAccount: 'One Fire Aurora Lights', douyinUrl: 'https://www.douyin.com/user/onefire', note: '露营氛围灯头部，画面精致' },
    { id: 'cp-03', name: '亮途户外', status: 'active', shopAccount: '亮途户外装备旗舰店', douyinUrl: 'https://www.douyin.com/user/liangtu', note: '夜钓场景强，口播节奏快' },
    { id: 'cp-04', name: '极光工坊', status: 'archived', shopAccount: '极光工坊', douyinUrl: 'https://www.douyin.com/user/jiguang', note: '已停止合作归档' },
  ];
  const templates: TeardownTemplate[] = [
    { id: TEMPLATE_BUILTIN, name: '参考图式创意拆解', description: '内置只读模板：6 块整条分析 + 画面/场景/人物', spec: builtinSpec(), builtIn: true, revision: 1 },
    { id: TEMPLATE_CUSTOM, name: '精简口播模板', description: '只保留钩子、卖点、尾部引导与归因', spec: customSpec(), builtIn: false, revision: 2 },
  ];

  const inputs: SeedItemInput[] = [
    { id: 'it-01', title: '【商城】-12.28-怡鸿-天火546--10.mp4', origin: 'upload', sourceLabel: '上传', durationSec: 32, productId: 'p-01', ownershipKind: 'self', competitorId: null, createdAt: '2026-12-10T09:12:00.000Z', sourceType: 'upload', authorName: '我方账号', platform: '抖音' },
    { id: 'it-02', title: '夜钓头灯实测：三档亮度对比，一开就亮', origin: 'youmi_web', sourceLabel: '有米云·关键词', keyword: '夜钓头灯', externalId: 'ym-k-02', platform: '抖音', authorName: '户外老周', metrics: '点赞 8.2w · 评论 3200', ranking: '户外照明热榜 #3', durationSec: 71, productId: 'p-01', ownershipKind: 'competitor', competitorId: 'cp-01', createdAt: '2026-12-11T11:20:00.000Z', sourceType: 'keyword', sourceUrl: 'https://www.youcloud.com/creative/ym-k-02' },
    { id: 'it-03', title: '露营氛围灯开箱：一挂就出片', origin: 'youmi_web', sourceLabel: '有米云·同行', keyword: 'One Fire 氛围灯', externalId: 'ym-c-03', platform: '抖音', authorName: 'One Fire 氛围灯', metrics: '点赞 5.6w · 收藏 1.1w', ranking: '露营灯爆款榜 #6', durationSec: 45, productId: 'p-02', ownershipKind: 'competitor', competitorId: 'cp-02', createdAt: '2026-12-11T15:02:00.000Z', sourceType: 'competitor', sourceUrl: 'https://www.youcloud.com/creative/ym-c-03' },
    { id: 'it-04', title: '海外素材｜アウトドアライト 3シーン実測', origin: 'youmi_web', sourceLabel: '有米云·赛道', keyword: '户外照明 · 日本站', externalId: 'ym-t-04', platform: 'TikTok', authorName: 'camp_tokyo', metrics: '播放 32w · 点赞 1.8w', ranking: '日本户外照明榜 #9', durationSec: 38, productId: 'p-02', ownershipKind: 'competitor', competitorId: 'cp-02', createdAt: '2026-12-12T10:05:00.000Z', sourceType: 'track', language: 'ja', translated: true, sourceUrl: 'https://www.youcloud.com/creative/ym-t-04' },
    { id: 'it-05', title: '车载应急灯痛点实测：后备箱再也不乱了', origin: 'youmi_web', sourceLabel: '有米云·关键词', keyword: '车载应急灯', externalId: 'ym-k-05', platform: '抖音', authorName: '行车日记', metrics: '点赞 1.2w · 评论 402', ranking: '车载好物榜 #12', durationSec: 58, productId: 'p-03', ownershipKind: 'competitor', competitorId: 'cp-01', createdAt: '2026-12-12T14:40:00.000Z', sourceType: 'keyword', sourceUrl: 'https://www.youcloud.com/creative/ym-k-05' },
    { id: 'it-06', title: '主播口播：为什么我们敢卖这个价', origin: 'upload', sourceLabel: '上传', durationSec: 26, productId: 'p-01', ownershipKind: 'self', competitorId: null, createdAt: '2026-12-12T16:10:00.000Z', sourceType: 'upload', authorName: '我方账号', platform: '抖音' },
    { id: 'it-07', title: '积雪夜路实测，远射到底能照多远', origin: 'youmi_web', sourceLabel: '有米云·赛道', keyword: '户外照明 · 雪地', externalId: 'ym-t-07', platform: '抖音', authorName: '亮途户外', metrics: '点赞 3.1w · 分享 2200', ranking: '户外照明飙升榜 #2', durationSec: 49, productId: 'p-01', ownershipKind: 'competitor', competitorId: 'cp-03', createdAt: '2026-12-13T08:30:00.000Z', sourceType: 'track', sourceUrl: 'https://www.youcloud.com/creative/ym-t-07' },
    { id: 'it-08', title: '肖像光 vs 户外光，谁更出片', origin: 'youmi_web', sourceLabel: '有米云·关键词', keyword: '补光灯', externalId: 'ym-k-08', platform: '小红书', authorName: '摄影阿梨', metrics: '点赞 9600 · 收藏 4800', ranking: '补光灯热搜 #15', durationSec: 34, productId: null, ownershipKind: '', competitorId: null, createdAt: '2026-12-13T10:12:00.000Z', sourceType: 'keyword', sourceUrl: 'https://www.youcloud.com/creative/ym-k-08' },
    { id: 'it-09', title: '钓鱼灯暴力测评：防水、防摔、续航全测', origin: 'youmi_web', sourceLabel: '有米云·同行', keyword: 'One Fire 氛围灯', externalId: 'ym-c-09', platform: '抖音', authorName: 'One Fire 氛围灯', metrics: '点赞 4.4w · 评论 1600', ranking: '户外照明热榜 #8', durationSec: 40, productId: 'p-02', ownershipKind: 'competitor', competitorId: 'cp-02', createdAt: '2026-12-14T09:05:00.000Z', sourceType: 'competitor', sourceUrl: 'https://www.youcloud.com/creative/ym-c-09' },
    { id: 'it-10', title: '节日礼盒开箱：送人自留都合适', origin: 'upload', sourceLabel: '上传', durationSec: 21, productId: 'p-03', ownershipKind: 'self', competitorId: null, createdAt: '2026-12-14T11:00:00.000Z', sourceType: 'upload', authorName: '我方账号', platform: '抖音' },
    { id: 'it-11', title: '宝妈露营夜灯：孩子自己会挂', origin: 'youmi_web', sourceLabel: '有米云·同行', keyword: '亮途户外', externalId: 'ym-c-11', platform: '抖音', authorName: '亮途户外', metrics: '点赞 2.7w · 收藏 6900', ranking: '露营灯爆款榜 #11', durationSec: 67, productId: 'p-02', ownershipKind: 'competitor', competitorId: 'cp-03', createdAt: '2026-12-14T13:15:00.000Z', sourceType: 'competitor', sourceUrl: 'https://www.youcloud.com/creative/ym-c-11' },
    { id: 'it-12', title: '租车自驾必带的小灯｜3 个使用场景', origin: 'youmi_web', sourceLabel: '有米云·关键词', keyword: '自驾好物', externalId: 'ym-k-12', platform: '小红书', authorName: '自驾小分队', metrics: '点赞 6300 · 收藏 2400', ranking: '自驾好物榜 #20', durationSec: 30, productId: null, ownershipKind: '', competitorId: null, createdAt: '2026-12-14T15:30:00.000Z', sourceType: 'keyword', sourceUrl: 'https://www.youcloud.com/creative/ym-k-12' },
    { id: 'it-13', title: '轻量口播：一只灯搞定夜路和露营', origin: 'youmi_web', sourceLabel: '有米云·关键词', keyword: '便携照明', externalId: 'ym-k-13', platform: '抖音', authorName: '装备控阿哲', metrics: '点赞 1.5w · 评论 610', ranking: '便携照明榜 #5', durationSec: 28, productId: 'p-03', ownershipKind: 'self', competitorId: null, createdAt: '2026-12-14T17:45:00.000Z', sourceType: 'keyword', sourceUrl: 'https://www.youcloud.com/creative/ym-k-13' },
  ];

  const items: ItemRecord[] = inputs.map((s) => ({
    id: s.id,
    title: s.title,
    origin: s.origin,
    sourceLabel: s.sourceLabel,
    sourceUrl: s.sourceUrl ?? '',
    keyword: s.keyword ?? '',
    platform: s.platform ?? '',
    authorName: s.authorName ?? '',
    sourceMeta: { metrics: s.metrics, ranking: s.ranking },
    durationSec: s.durationSec,
    coverSeed: s.id,
    productId: s.productId,
    ownershipKind: s.ownershipKind,
    competitorId: s.competitorId,
    importStatus: 'ready',
    importError: '',
    importReadyAtMs: 0,
    createdAtMs: Date.parse(s.createdAt),
    language: s.language ?? 'zh',
    translated: s.translated ?? (s.language === 'zh' || !s.language),
    externalId: s.externalId ?? '',
    sourceType: s.sourceType,
  }));

  const metricBindings: Record<string, { matchStatus: string; yytVideoId: string; period: string }> = {
    'it-02': { matchStatus: 'matched', yytVideoId: '7200000000000000001', period: '2026-12-01 ~ 2026-12-07' },
    'it-05': { matchStatus: 'manual', yytVideoId: '7200000000000000002', period: '2026-11-24 ~ 2026-11-30' },
  };
  for (const it of items) {
    const m = metricBindings[it.id];
    if (m) {
      it.matchStatus = m.matchStatus;
      it.yytVideoId = m.yytVideoId;
      it.period = m.period;
    }
  }
  const metricSnapshots: MetricSnapshotRecord[] = [
    {
      id: 'ms-01',
      source: 'yyt',
      videoId: '7200000000000000001',
      title: '夜钓头灯实测：三档亮度对比，一开就亮',
      periodStart: '2026-12-01',
      periodEnd: '2026-12-07',
      authorName: '户外老周',
      metrics: {
        cost: 1280.5,
        pay: 5634.2,
        orders: 86,
        roi: 4.4,
        shows: 215000,
        clicks: 3560,
        click_rate: 8.3,
        converts: 120,
        convert_rate: 3.4,
        convert_cost: 10.67,
        pay_order_cost: 14.89,
        play: 43000,
        play_over_rate: 22.5,
        likes: 8200,
        comments: 320,
      },
      fetchedAtMs: new Date('2026-12-24T09:30:00').getTime(),
      createdBy: '演示管理员',
    },
    {
      id: 'ms-02',
      source: 'excel',
      videoId: '7200000000000000002',
      title: '车载应急灯痛点实测：后备箱再也不乱了',
      periodStart: '2026-11-24',
      periodEnd: '2026-11-30',
      authorName: '行车日记',
      metrics: { cost: 800, pay: 1600, roi: 2, clicks: 1200, click_rate: 4.5, play: 20000 },
      fetchedAtMs: new Date('2026-12-20T14:05:00').getTime(),
      createdBy: '演示管理员',
    },
  ];

  const state: StoreState = {
    tagGroups,
    tags,
    products,
    competitors,
    items,
    reports: [],
    templates,
    ruleBindings: [],
    metricSnapshots,
    taskBatches: [],
    agentThreadIds: ['t-demo-001'],
    remake: [
      { creativeItemId: 'it-02', addedAtMs: now - 86400000 * 2 },
      { creativeItemId: 'it-03', addedAtMs: now - 86400000 },
      { creativeItemId: 'it-11', addedAtMs: now - 3600000 * 5 },
    ],
    scripts: [],
    comparisons: [],
    feedbacks: [],
    youmiStatus: 'connected',
    seq: 100,
  };

  const buildReport = (itemId: string, templateId: string, status: ReportStatus, opts?: { failMessage?: string; ageMs?: number; id?: string; createdAtMs?: number; nullSegment?: boolean; active?: boolean; failAtStage?: ReportStage; older?: boolean }) => {
    const item = items.find((i) => i.id === itemId)!;
    const tpl = templates.find((t) => t.id === templateId) ?? templates[0];
    const created = opts?.createdAtMs ?? (now - (opts?.ageMs ?? 3600000));
    const report: ReportRecord = {
      id: opts?.id ?? 'r-' + itemId + '-' + (state.reports.length + 1),
      itemId,
      templateId: tpl.id,
      templateRevision: tpl.revision,
      templateName: tpl.name,
      templateSnapshot: JSON.parse(JSON.stringify(tpl.spec)) as TemplateSpec,
      status,
      stage: status === 'succeeded' ? 'done' : status === 'failed' ? 'visual' : opts?.active ? 'visual' : 'preflight',
      errorMessage: opts?.failMessage ?? '',
      createdAtMs: created,
      startedAtMs: created + 100,
      finishedAtMs: status === 'succeeded' || status === 'failed' ? created + 4200 : null,
      models: '视觉：Mock-VL-2 · 文本：Mock-LLM-Pro',
      usage: status === 'succeeded' ? 4820 + item.title.length * 17 : null,
      result: null,
      failAtStage: opts?.failAtStage ?? null,
      totalShots: Math.max(4, Math.min(12, Math.round(item.durationSec / 3.2) || 6)),
    };
    if (status === 'succeeded') {
      report.result = buildResult(item, report.templateSnapshot, state, { nullSegment: opts?.nullSegment });
    }
    if (status === 'running') {
      report.startedAtMs = now - 1600;
      report.stage = 'visual';
    }
    state.reports.push(report);
    return report;
  };

  // 已完成报告
  buildReport('it-01', TEMPLATE_BUILTIN, 'succeeded', { id: 'r-it-01-1', ageMs: 86400000 * 2 });
  buildReport('it-02', TEMPLATE_BUILTIN, 'succeeded', { id: 'r-it-02-1', ageMs: 86400000 });
  buildReport('it-03', TEMPLATE_BUILTIN, 'succeeded', { id: 'r-it-03-1', ageMs: 80000000 });
  buildReport('it-04', TEMPLATE_BUILTIN, 'succeeded', { id: 'r-it-04-1', ageMs: 70000000, nullSegment: true });
  buildReport('it-11', TEMPLATE_BUILTIN, 'succeeded', { id: 'r-it-11-2', ageMs: 3000000 });
  buildReport('it-11', TEMPLATE_CUSTOM, 'succeeded', { id: 'r-it-11-1', ageMs: 90000000 });
  buildReport('it-13', TEMPLATE_CUSTOM, 'succeeded', { id: 'r-it-13-1', ageMs: 5000000 });
  // 失败报告
  buildReport('it-07', TEMPLATE_BUILTIN, 'failed', { id: 'r-it-07-1', ageMs: 40000000, failMessage: '逐镜头视觉分析调用超时（第 4 个镜头），请重新拆解' });
  // 进行中报告
  buildReport('it-09', TEMPLATE_BUILTIN, 'running', { id: 'r-it-09-1', ageMs: 1500 });

  const seedBatchItem = (
    videoId: string,
    title: string,
    stage: string,
    sourceRow: number,
    itemId = '',
    reportId = '',
    extra: Partial<TaskBatchItemRecord> = {},
  ): TaskBatchItemRecord => ({
    videoId,
    title,
    state: stage === 'done' ? 'reused' : stage === 'queued' || stage === 'running' ? 'queued' : stage === 'failed' ? 'failed' : 'pending',
    error: '',
    sourceRow,
    sourceSheet: '投放数据',
    itemId,
    reportId,
    stage,
    updatedAtMs: now - 60000 * 3,
    ...extra,
  });
  state.taskBatches = [
    {
      id: 'batch-demo-001',
      name: '12月投放素材.xlsx',
      source: 'excel',
      status: 'running',
      plan: { period: '2026-12-01 ~ 2026-12-07', productId: 'p-01' },
      fileName: '12月投放素材.xlsx',
      createdAtMs: now - 3600000 * 8,
      updatedAtMs: now - 60000 * 2,
      items: [
        seedBatchItem('70010001', '【商城】-12.28-怡鸿-天火546--10.mp4', 'done', 2, 'it-01', 'r-it-01-1'),
        seedBatchItem('70010002', '夜钓头灯实测：三档亮度对比，一开就亮', 'done', 3, 'it-02', 'r-it-02-1'),
        seedBatchItem('70010003', '钓鱼灯暴力测评：防水、防摔、续航全测', 'running', 4, 'it-09', 'r-it-09-1'),
        seedBatchItem('70010005', '等待插件领取的投放视频', 'pending', 6),
        seedBatchItem('70010004', '下载校验中的投放视频', 'downloading', 4, '', '', { downloadState: 'downloading' }),
        seedBatchItem('70010006', '取址失败的投放视频', 'failed', 7, '', '', { error: '取址失败：素材链接无效（已重试 3 次）', attempts: 3 }),
      ],
    },
    {
      id: 'batch-demo-002',
      name: '11月投放复盘.xlsx',
      source: 'excel',
      status: 'completed',
      plan: { period: '2026-11-24 ~ 2026-11-30', templateId: 'tpl-custom' },
      fileName: '11月投放复盘.xlsx',
      createdAtMs: now - 86400000 * 3,
      updatedAtMs: now - 86400000 * 2,
      items: [
        seedBatchItem('70020001', '露营氛围灯开箱：一挂就出片', 'done', 2, 'it-03', 'r-it-03-1'),
        seedBatchItem('70020002', '节日礼盒开箱：送人自留都合适', 'done', 3, 'it-10', ''),
        seedBatchItem('70020003', '拆解失败的投放视频', 'failed', 4, 'it-07', 'r-it-07-1', { error: '逐镜头视觉分析调用超时' }),
      ],
    },
  ];
  return state;
}

let state: StoreState | null = null;

function getState(): StoreState {
  if (!state) state = seedState();
  return state;
}

function nextId(prefix: string): string {
  const s = getState();
  s.seq += 1;
  return prefix + '-' + s.seq;
}

/* ------------------------------------------------------------------ */
/* 模拟异步推进                                                        */
/* ------------------------------------------------------------------ */

function advanceReport(rec: ReportRecord, nowMs: number): void {
  if (rec.status === 'succeeded' || rec.status === 'failed') return;
  const elapsed = nowMs - rec.startedAtMs;
  const frac = Math.min(1, Math.max(0, elapsed / SIM_TOTAL_MS));
  const stages: { stage: ReportStage; upTo: number }[] = [
    { stage: 'preflight', upTo: 0.06 },
    { stage: 'probing', upTo: 0.14 },
    { stage: 'segmenting', upTo: 0.28 },
    { stage: 'transcribing', upTo: 0.44 },
    { stage: 'translating', upTo: 0.52 },
    { stage: 'visual', upTo: 0.8 },
    { stage: 'macro', upTo: 0.95 },
  ];
  if (elapsed < 500) {
    rec.status = 'queued';
    rec.stage = 'preflight';
    return;
  }
  if (rec.failAtStage) {
    const idx = stages.findIndex((s) => s.stage === rec.failAtStage);
    const failAt = stages[Math.max(0, idx)].upTo;
    if (frac >= failAt) {
      rec.status = 'failed';
      rec.stage = rec.failAtStage;
      rec.finishedAtMs = nowMs;
      rec.errorMessage = '拆解失败：模型返回无法解析，请重新拆解';
      return;
    }
  }
  if (frac >= 0.95) {
    const item = getState().items.find((i) => i.id === rec.itemId);
    rec.status = 'succeeded';
    rec.stage = 'done';
    rec.finishedAtMs = nowMs;
    rec.result = item ? buildResult(item, rec.templateSnapshot, getState()) : null;
    rec.usage = item ? 4820 + item.title.length * 17 : 5000;
    return;
  }
  rec.status = 'running';
  rec.stage = stages.find((s) => frac < s.upTo)?.stage ?? 'visual';
}

function advanceState(): void {
  const s = getState();
  const now = Date.now();
  s.items.forEach((it) => {
    if (it.importStatus === 'importing' && it.importReadyAtMs && now >= it.importReadyAtMs) {
      it.importStatus = 'ready';
      it.importError = '';
      it.importReadyAtMs = 0;
    }
  });
  s.reports.forEach((rec) => advanceReport(rec, now));
  s.comparisons.forEach((c) => {
    if (c.status === 'running' && now - c.createdAtMs >= COMPARE_TOTAL_MS) {
      const left = s.reports.find((r) => r.id === c.leftReportId);
      const right = s.reports.find((r) => r.id === c.rightReportId);
      c.status = left && right && left.result && right.result ? 'succeeded' : 'failed';
      c.finishedAtMs = now;
      if (c.status === 'succeeded') {
        c.conclusion = buildConclusion(left!, right!, s);
      }
    }
  });
}

/* ------------------------------------------------------------------ */
/* 序列化                                                              */
/* ------------------------------------------------------------------ */

function latestReportOf(itemId: string): ReportRecord | null {
  const list = getState().reports.filter((r) => r.itemId === itemId).sort((a, b) => b.createdAtMs - a.createdAtMs);
  return list[0] ?? null;
}

function hasActiveReport(itemId: string): ReportRecord | null {
  return getState().reports.find((r) => r.itemId === itemId && (r.status === 'queued' || r.status === 'running')) ?? null;
}

function serializeReport(rec: ReportRecord): TeardownReportView {
  const elapsed = rec.status === 'succeeded' || rec.status === 'failed' ? SIM_TOTAL_MS : Math.min(SIM_TOTAL_MS, Math.max(0, Date.now() - rec.startedAtMs));
  const frac = Math.min(1, elapsed / SIM_TOTAL_MS);
  const progressPct = rec.status === 'succeeded' || rec.status === 'failed' ? 100 : Math.round(frac * 100);
  const shotsDone = rec.status === 'succeeded' ? rec.totalShots : Math.max(0, Math.floor(frac * 0.8 * rec.totalShots));
  return {
    id: rec.id,
    itemId: rec.itemId,
    templateId: rec.templateId,
    templateRevision: rec.templateRevision,
    templateName: rec.templateName,
    templateSnapshot: rec.templateSnapshot,
    status: rec.status,
    stage: rec.stage,
    errorMessage: rec.errorMessage,
    createdAt: new Date(rec.createdAtMs).toISOString(),
    finishedAt: rec.finishedAtMs ? new Date(rec.finishedAtMs).toISOString() : null,
    models: rec.models,
    usage: rec.usage,
    progressPct,
    shotsDone,
    shotsTotal: rec.totalShots,
    result: rec.result,
    warnings: rec.result?.warnings ?? [],
  };
}

function serializeItem(item: ItemRecord): CreativeItemView {
  const latest = latestReportOf(item.id);
  const allReports = getState().reports.filter((r) => r.itemId === item.id);
  let status: DisplayStatus;
  if (item.importStatus === 'importing') status = 'importing';
  else if (item.importStatus === 'failed') status = 'import_failed';
  else if (!latest) status = 'pending';
  else if (latest.status === 'queued' || latest.status === 'running') status = 'analyzing';
  else if (latest.status === 'failed') status = 'failed';
  else status = 'completed';

  const result = latest?.status === 'succeeded' ? latest.result : null;
  const tags: CreativeTagSummary = { form: [], technique: [], custom: [] };
  if (result) {
    result.videoTags.forEach((g) => {
      if (g.groupId === G_FORM) tags.form = g.tags.map((t) => t.name);
      else if ([G_TECH_OPEN, G_TECH_MID, G_TECH_END].includes(g.groupId)) tags.technique.push(...g.tags.map((t) => t.name));
      else if (g.groupId === G_CUSTOM) tags.custom = g.tags.map((t) => t.name);
    });
  }
  const comp = getState().competitors.find((c) => c.id === item.competitorId);
  const competitorName = item.ownershipKind === 'self' ? '我方' : item.ownershipKind === 'competitor' && comp ? comp.name : '未归属';
  const shotCount = result?.shots.length ?? Math.max(4, Math.min(12, Math.round(item.durationSec / 3.2) || 6));
  const wordCount = result ? result.shots.reduce((n, s) => n + s.transcriptZh.replace(/\s/g, '').length, 0) : Math.round(item.durationSec * 4.1);
  const avg = shotCount > 0 ? item.durationSec / shotCount : 0;
  const rhythmLabel = avg <= 3.4 ? '偏快' : avg >= 6 ? '偏慢' : '正常';
  const structureFormula = result
    ? result.structureSegments.map((s) => (s.label || '未命名') + '(' + s.startSec.toFixed(1) + '-' + s.endSec.toFixed(1) + 's)').join(' → ')
    : '';

  const metricSnap = item.yytVideoId
    ? getState()
        .metricSnapshots.filter((row) => row.videoId === item.yytVideoId)
        .sort((a, b) => b.periodStart.localeCompare(a.periodStart) || b.fetchedAtMs - a.fetchedAtMs)[0]
    : undefined;
  const cost = typeof metricSnap?.metrics.cost === 'number' ? metricSnap.metrics.cost : null;
  const pay = typeof metricSnap?.metrics.pay === 'number' ? metricSnap.metrics.pay : null;
  const roi = cost != null && cost > 0 && pay != null ? pay / cost : null;
  return {
    id: item.id,
    title: item.title,
    cost,
    roi,
    manualEdited: Boolean(result?.manualEdits),
    origin: item.origin,
    sourceLabel: item.sourceLabel,
    sourceUrl: item.sourceUrl,
    keyword: item.keyword,
    platform: item.platform,
    authorName: item.authorName,
    sourceMeta: item.sourceMeta,
    durationSec: item.durationSec,
    shotCount,
    wordCount,
    rhythmAvgSec: Math.round(avg * 10) / 10,
    rhythmLabel,
    coverSeed: item.coverSeed,
    productId: item.productId,
    ownershipKind: item.ownershipKind,
    competitorId: item.competitorId,
    competitorName,
    status,
    importError: item.importError,
    createdAt: new Date(item.createdAtMs).toISOString(),
    ownerId: 'u-demo',
    ownerName: '演示管理员',
    language: item.language,
    translated: item.translated,
    latestReportId: latest?.id ?? null,
    reportCount: allReports.length,
    latestReportStatus: latest?.status ?? null,
    tags,
    structureFormula,
    ...(item.period ? { period: item.period } : {}),
  };
}

/* ------------------------------------------------------------------ */
/* 对外操作                                                            */
/* ------------------------------------------------------------------ */

export function buildCreativeLibraryPage(
  allItems: CreativeItemView[],
  params: CreativeLibraryParams = {},
  currentUserId = 'u-demo',
): CreativeLibraryPage {
  const sorted = [...allItems].sort((a, b) => b.createdAt.localeCompare(a.createdAt));
  const q = (params.q ?? '').trim().toLowerCase();
  const searched = q
    ? sorted.filter((it) =>
        [it.title, it.authorName, it.structureFormula, it.keyword].some((text) =>
          text.toLowerCase().includes(q),
        ),
      )
    : sorted;
  const filter: LibraryFilter = {
    productIds: params.productIds ?? [],
    competitorIds: params.competitorIds ?? [],
    ownership: (params.ownership as LibraryFilter['ownership']) ?? 'all',
    origin: params.origin ?? 'all',
    owner: params.owner ?? 'all',
    formTags: params.formTags ?? [],
    techniqueTags: params.techniqueTags ?? [],
    customTags: params.customTags ?? [],
    manualOnly: params.manualOnly ?? false,
  };
  const facets = computeFacets(searched, filter, currentUserId);
  const filtered = sortCreativeItems(
    filterCreativeItems(searched, filter, currentUserId),
    params.sort ?? 'default',
  );
  const scopeTotal = filterCreativeItems(
    searched,
    { ...EMPTY_LIBRARY_FILTER, owner: filter.owner },
    currentUserId,
  ).length;
  const owners = new Map<string, { name: string; count: number }>();
  for (const it of searched) {
    if (!it.ownerId) continue;
    const cur = owners.get(it.ownerId) ?? { name: it.ownerName || '未知用户', count: 0 };
    cur.count += 1;
    owners.set(it.ownerId, cur);
  }
  const me = currentUserId ? (owners.get(currentUserId)?.count ?? 0) : 0;
  const users = [...owners.entries()]
    .filter(([id]) => id !== currentUserId)
    .sort((a, b) => b[1].count - a[1].count || a[1].name.localeCompare(b[1].name, 'zh'))
    .map(([id, v]) => ({ id, name: v.name, count: v.count }));
  const limit = Math.max(1, Math.min(params.limit ?? 20, 100));
  const offset = Math.max(0, params.offset ?? 0);
  const items = filtered.slice(offset, offset + limit);
  const { products, competitors } = getState();
  return {
    items,
    total: filtered.length,
    limit,
    offset,
    scopeTotal,
    facets,
    ownerCounts: { me, all: searched.length, users },
    compare: {
      product: compareGroups(filtered, 'product', products, competitors),
      ownership: compareGroups(filtered, 'ownership', products, competitors),
      competitor: compareGroups(filtered, 'competitor', products, competitors),
    },
  };
}

export function listCreativeLibrary(
  params: CreativeLibraryParams = {},
  currentUserId = 'u-demo',
): CreativeLibraryPage {
  advanceState();
  return buildCreativeLibraryPage(listCreativeItems(), params, currentUserId);
}

export function listCreativeItems(): CreativeItemView[] {
  advanceState();
  return [...getState().items].sort((a, b) => b.createdAtMs - a.createdAtMs).map(serializeItem);
}

export function getCreativeItem(id: string): CreativeItemView {
  advanceState();
  const item = getState().items.find((i) => i.id === id);
  if (!item) throw new StoreError('创意视频不存在', 404);
  return serializeItem(item);
}

export function deleteCreativeItem(id: string): void {
  const s = getState();
  const idx = s.items.findIndex((i) => i.id === id);
  if (idx < 0) throw new StoreError('创意视频不存在', 404);
  if (hasActiveReport(id)) throw new StoreError('该视频正在拆解中，暂不能删除', 409);
  s.items.splice(idx, 1);
  s.remake = s.remake.filter((r) => r.creativeItemId !== id);
}

export function updateClassification(id: string, input: { productId: string | null; ownershipKind: OwnershipKind; competitorId: string | null }): CreativeItemView {
  const s = getState();
  const item = s.items.find((i) => i.id === id);
  if (!item) throw new StoreError('创意视频不存在', 404);
  if (input.productId && !s.products.some((p) => p.id === input.productId)) throw new StoreError('产品不存在', 400);
  if (input.ownershipKind === 'competitor') {
    const comp = s.competitors.find((c) => c.id === input.competitorId);
    if (!comp) throw new StoreError('请选择归属竞品', 400);
    if (comp.status === 'archived') throw new StoreError('已归档竞品不可选择', 400);
  }
  item.productId = input.productId || null;
  item.ownershipKind = input.ownershipKind;
  item.competitorId = input.ownershipKind === 'competitor' ? input.competitorId : null;
  return serializeItem(item);
}

export function uploadCreativeItem(input: {
  title: string;
  durationSec?: number;
  productId?: string;
  period?: string;
}): CreativeItemView {
  advanceState();
  const s = getState();
  const title = (input.title || '').trim() || '未命名视频.mp4';
  const pid = (input.productId || '').trim();
  if (pid && !s.products.some((p) => p.id === pid)) throw new StoreError('产品不存在', 400);
  const period = (input.period || '').trim().slice(0, 80);
  const item: ItemRecord = {
    id: nextId('it'),
    title,
    origin: 'upload',
    sourceLabel: '上传',
    sourceUrl: '',
    keyword: '',
    platform: '',
    authorName: '我方账号',
    sourceMeta: {},
    durationSec: Math.max(5, Math.min(180, input.durationSec ?? 24 + (title.length % 17))),
    coverSeed: 'up-' + s.seq,
    productId: pid || null,
    ownershipKind: '',
    competitorId: null,
    importStatus: 'importing',
    importError: '',
    importReadyAtMs: Date.now() + IMPORT_TOTAL_MS,
    createdAtMs: Date.now(),
    language: 'zh',
    translated: true,
    externalId: '',
    sourceType: 'upload',
    period: period || undefined,
  };
  s.items.unshift(item);
  return serializeItem(item);
}

/* ---------------- 柚柚兔素材明细批量拆解（mock：只回发起结果，不落地状态） ---------------- */

export function batchYytTeardown(input: {
  items: { videoId: string; fileName?: string }[];
  startDate: string;
  endDate: string;
}) {
  const items = input.items.map((row) => ({
    videoId: row.videoId,
    itemId: '',
    status: 'created',
    message: '已发起拆解',
  }));
  return { created: items.length, retried: 0, skipped: 0, failed: 0, items };
}

/* ---------------- 投放数据（单条条目） ---------------- */

function serializeMetricSnapshot(row: MetricSnapshotRecord): TeardownMetricSnapshotView {
  return {
    id: row.id,
    source: row.source,
    videoId: row.videoId,
    title: row.title,
    periodStart: row.periodStart,
    periodEnd: row.periodEnd,
    authorName: row.authorName,
    fields: {},
    metrics: { ...row.metrics },
    fetchedAt: new Date(row.fetchedAtMs).toISOString(),
    createdBy: row.createdBy,
  };
}

function latestMetricPeriod(rows: MetricSnapshotRecord[]): string {
  const latest = [...rows].sort(
    (a, b) => b.periodStart.localeCompare(a.periodStart) || b.fetchedAtMs - a.fetchedAtMs,
  )[0];
  if (!latest) return '';
  if (latest.periodStart && latest.periodEnd) return latest.periodStart + ' ~ ' + latest.periodEnd;
  return latest.periodStart || latest.periodEnd || '';
}

export function getItemMetrics(itemId: string): TeardownItemMetricsView {
  advanceState();
  const s = getState();
  const item = s.items.find((i) => i.id === itemId);
  if (!item) throw new StoreError('创意视频不存在', 404);
  const vid = (item.yytVideoId || '').trim();
  const snapshots = vid
    ? s.metricSnapshots
        .filter((row) => row.videoId === vid)
        .sort(
          (a, b) =>
            b.periodStart.localeCompare(a.periodStart) || b.fetchedAtMs - a.fetchedAtMs,
        )
    : [];
  return {
    itemId: item.id,
    matchStatus: item.matchStatus || '',
    yytVideoId: vid,
    period: item.period || '',
    snapshots: snapshots.map(serializeMetricSnapshot),
  };
}

export function linkItemMetric(itemId: string, videoId: string): TeardownItemMetricsView {
  advanceState();
  const s = getState();
  const item = s.items.find((i) => i.id === itemId);
  if (!item) throw new StoreError('创意视频不存在', 404);
  const vid = (videoId || '').trim();
  const rows = s.metricSnapshots.filter((row) => row.videoId === vid);
  if (!rows.length) throw new StoreError('投放数据里没有这个视频编号', 404);
  item.yytVideoId = vid.slice(0, 100);
  item.matchStatus = 'manual';
  item.period = latestMetricPeriod(rows).slice(0, 80);
  return getItemMetrics(itemId);
}

export function unlinkItemMetric(itemId: string): TeardownItemMetricsView {
  advanceState();
  const s = getState();
  const item = s.items.find((i) => i.id === itemId);
  if (!item) throw new StoreError('创意视频不存在', 404);
  item.yytVideoId = '';
  item.matchStatus = '';
  item.period = '';
  return getItemMetrics(itemId);
}

/* ---------------- 批次任务视角与原始档案（Phase 11） ---------------- */

function taskBatchSummary(batch: TaskBatchRecord): Record<string, number> {
  const summary: Record<string, number> = {
    total: batch.items.length,
    pending: 0,
    queued: 0,
    running: 0,
    downloading: 0,
    done: 0,
    failed: 0,
  };
  for (const item of batch.items) {
    const stage = item.stage || 'pending';
    summary[stage] = (summary[stage] ?? 0) + 1;
  }
  return summary;
}

function serializeTaskBatch(batch: TaskBatchRecord): TeardownTaskBatch {
  return {
    id: batch.id,
    name: batch.name,
    source: batch.source,
    status: batch.status,
    plan: { ...batch.plan },
    sourceRows: batch.items.length,
    excludedCount: 0,
    invalidCount: 0,
    itemCount: batch.items.length,
    fileName: batch.fileName ?? batch.name,
    createdBy: '演示管理员',
    createdAt: new Date(batch.createdAtMs).toISOString(),
    updatedAt: new Date(batch.updatedAtMs).toISOString(),
    summary: taskBatchSummary(batch),
  };
}

function serializeTaskBatchItem(item: TaskBatchItemRecord): TeardownTaskBatchItem {
  return {
    videoId: item.videoId,
    title: item.title,
    state: item.state,
    error: item.error,
    sourceRow: item.sourceRow,
    sourceSheet: item.sourceSheet,
    itemId: item.itemId,
    reportId: item.reportId,
    reportStatus: item.stage === 'done' ? 'succeeded' : item.stage === 'running' ? 'running' : item.stage === 'queued' ? 'queued' : item.stage === 'failed' ? 'failed' : '',
    downloadState: item.downloadState ?? '',
    stage: item.stage || 'pending',
    attempts: item.attempts ?? 0,
    updatedAt: new Date(item.updatedAtMs ?? Date.now()).toISOString(),
  };
}

export function listTaskBatches(q = ''): TeardownTaskBatch[] {
  advanceState();
  const kw = (q || '').trim().toLowerCase();
  return getState()
    .taskBatches.filter(
      (b) =>
        !kw ||
        b.id.toLowerCase().includes(kw) ||
        b.name.toLowerCase().includes(kw) ||
        (b.fileName || '').toLowerCase().includes(kw),
    )
    .sort((a, b) => b.createdAtMs - a.createdAtMs)
    .map(serializeTaskBatch);
}

export function getTaskBatch(id: string, stateFilter = '', q = ''): TeardownTaskBatchDetail {
  advanceState();
  const batch = getState().taskBatches.find((b) => b.id === id);
  if (!batch) throw new StoreError('批次不存在', 404);
  const kw = (q || '').trim().toLowerCase();
  const wanted = (stateFilter || '').trim();
  const matchesStage = (stage: string) => {
    if (!wanted || wanted === 'all') return true;
    if (wanted === 'processing') return ['queued', 'running', 'downloading'].includes(stage);
    return stage === wanted;
  };
  const items = batch.items.filter(
    (it) =>
      matchesStage(it.stage || 'pending') &&
      (!kw || it.title.toLowerCase().includes(kw) || it.videoId.toLowerCase().includes(kw)),
  );
  return {
    ...serializeTaskBatch(batch),
    items: items.map(serializeTaskBatchItem),
    excludedRows: [],
    excludedTotal: 0,
    events: [],
  };
}

export function getReportRaw(reportId: string): TeardownReportRaw {
  advanceState();
  const s = getState();
  const rec = s.reports.find((r) => r.id === reportId);
  if (!rec) throw new StoreError('拆解报告不存在', 404);
  const item = s.items.find((i) => i.id === rec.itemId);
  let batch: Record<string, unknown> | null = null;
  for (const b of s.taskBatches) {
    const hit = b.items.find((it) => it.reportId === reportId);
    if (hit) {
      batch = {
        batchId: b.id,
        batchName: b.name,
        batchSource: b.source,
        batchStatus: b.status,
        plan: { ...b.plan },
        videoId: hit.videoId,
        title: hit.title,
        state: hit.state,
        error: hit.error,
        sourceSheet: hit.sourceSheet,
        sourceRow: hit.sourceRow,
        record: {},
        metricRows: [],
        metricRowsTotal: 0,
      };
      break;
    }
  }
  return {
    reportId: rec.id,
    itemId: rec.itemId,
    itemTitle: item?.title ?? '',
    templateId: rec.templateId,
    templateRevision: rec.templateRevision,
    templateName: rec.templateName,
    templateSnapshot: rec.templateSnapshot as unknown as Record<string, unknown>,
    templateDigest: '',
    contractDigest: '',
    status: rec.status,
    stage: rec.stage,
    errorMessage: rec.errorMessage,
    models: rec.models,
    usage: rec.usage,
    usageDetail: null,
    warnings: rec.result?.warnings ?? [],
    createdAt: new Date(rec.createdAtMs).toISOString(),
    startedAt: new Date(rec.startedAtMs).toISOString(),
    finishedAt: rec.finishedAtMs ? new Date(rec.finishedAtMs).toISOString() : null,
    result: rec.result,
    originals: [],
    source: item
      ? {
          origin: item.origin,
          sourceLabel: item.sourceLabel,
          sourceUrl: item.sourceUrl,
          sourceMeta: item.sourceMeta,
          keyword: item.keyword,
          platform: item.platform,
          authorName: item.authorName,
          productId: item.productId ?? '',
          ownershipKind: item.ownershipKind,
          competitorId: item.competitorId ?? '',
          period: item.period ?? '',
          yytVideoId: item.yytVideoId ?? '',
          matchStatus: item.matchStatus ?? '',
          createdAt: new Date(item.createdAtMs).toISOString(),
        }
      : null,
    batch,
    truncated: false,
  };
}

export function deleteAgentThread(threadId: string): { ok: boolean } {
  const s = getState();
  const id = (threadId || '').trim();
  if (!s.agentThreadIds.includes(id)) throw new StoreError('对话不存在', 404);
  s.agentThreadIds = s.agentThreadIds.filter((x) => x !== id);
  return { ok: true };
}

export function getYoumiStatus(): YoumiStatus {
  return getState().youmiStatus;
}
export function setYoumiStatus(status: YoumiStatus): YoumiStatus {
  getState().youmiStatus = status;
  return status;
}

const YOUMI_POOLS: Record<YoumiSearchMode, { id: string; title: string; author: string; dur: number; metrics: string; platform: string; rank: string }[]> = {
  competitor: [
    { id: 'ym-c-21', title: '奥克斯新款头灯开箱：比上一代亮了不止一点', author: 'AUX 奥克斯运动户外旗舰店', dur: 52, metrics: '点赞 6.8w · 评论 1400', platform: '抖音', rank: '品牌素材榜 #4' },
    { id: 'ym-c-03', title: '露营氛围灯开箱：一挂就出片', author: 'One Fire 氛围灯', dur: 45, metrics: '点赞 5.6w · 收藏 1.1w', platform: '抖音', rank: '露营灯爆款榜 #6' },
    { id: 'ym-c-22', title: '夜骑实测：车把上的小灯够不够用', author: '亮途户外装备旗舰店', dur: 41, metrics: '点赞 2.2w · 分享 860', platform: '抖音', rank: '骑行照明榜 #7' },
    { id: 'ym-c-23', title: '头灯对比：三款同价位谁更亮', author: 'AUX 奥克斯运动户外旗舰店', dur: 63, metrics: '点赞 1.9w · 评论 730', platform: '抖音', rank: '品牌素材榜 #9' },
    { id: 'ym-c-09', title: '钓鱼灯暴力测评：防水、防摔、续航全测', author: 'One Fire 氛围灯', dur: 40, metrics: '点赞 4.4w · 评论 1600', platform: '抖音', rank: '户外照明热榜 #8' },
    { id: 'ym-c-11', title: '宝妈露营夜灯：孩子自己会挂', author: '亮途户外旗舰店', dur: 67, metrics: '点赞 2.7w · 收藏 6900', platform: '抖音', rank: '露营灯爆款榜 #11' },
  ],
  keyword: [
    { id: 'ym-k-31', title: '夜钓头灯怎么选？看完这条不踩坑', author: '户外老周', dur: 48, metrics: '点赞 3.6w · 评论 810', platform: '抖音', rank: '关键词搜索 #2' },
    { id: 'ym-k-32', title: '两位数头灯实测：续航竟然撑了一整夜', author: '装备控阿哲', dur: 36, metrics: '点赞 5.1w · 评论 430', platform: '抖音', rank: '关键词搜索 #5' },
    { id: 'ym-k-33', title: '强光手电对比：光斑集中有多重要', author: '夜行测试员', dur: 55, metrics: '点赞 1.8w · 收藏 2600', platform: '抖音', rank: '关键词搜索 #8' },
    { id: 'ym-k-34', title: '露营灯串氛围感布置，一次讲清楚', author: '露营阿树', dur: 42, metrics: '点赞 4.2w · 收藏 1.5w', platform: '小红书', rank: '关键词搜索 #3' },
    { id: 'ym-k-35', title: '后备箱应急灯，关键时刻能救命', author: '行车日记', dur: 58, metrics: '点赞 2.4w · 评论 560', platform: '抖音', rank: '关键词搜索 #6' },
    { id: 'ym-k-36', title: '一只手就能开灯：挥手感应到底灵不灵', author: '数码小满', dur: 33, metrics: '点赞 1.1w · 评论 290', platform: '抖音', rank: '关键词搜索 #12' },
  ],
};

export function searchYoumi(input: { mode: YoumiSearchMode; query?: string; type?: string; page?: number }): YoumiSearchResponse {
  const s = getState();
  if (s.youmiStatus === 'disabled') throw new StoreError('有米云采集未启用', 400);
  if (s.youmiStatus === 'expired') throw new StoreError('有米云登录态已失效，请在采集浏览器重新登录', 401);
  const page = Math.max(1, Number(input.page) || 1);
  const pool = YOUMI_POOLS[input.mode];
  const q = (input.query ?? '').trim().toLowerCase();
  let filtered = pool;
  if (q) {
    const hit = pool.filter((p) => (p.title + ' ' + p.author).toLowerCase().includes(q) || input.mode === 'keyword');
    filtered = hit;
  }
  const importedIds = new Set(s.items.map((i) => i.externalId).filter(Boolean));
  const pageItems = filtered.slice(0, page === 1 ? 4 : 8);
  return {
    page,
    mode: input.mode,
    hasMore: page === 1 && filtered.length > 4,
    items: pageItems.map<YoumiSearchResult>((p) => ({
      externalId: p.id,
      title: p.title,
      durationSec: p.dur,
      authorName: p.author,
      platform: p.platform,
      coverSeed: p.id,
      metrics: p.metrics,
      sourceUrl: 'https://www.youcloud.com/creative/' + p.id,
      imported: importedIds.has(p.id),
    })),
  };
}

export function importYoumi(input: { items: { externalId: string; title?: string }[]; mode?: YoumiSearchMode; query?: string }): YoumiImportResult[] {
  const s = getState();
  if (s.youmiStatus !== 'connected') throw new StoreError('有米云登录态已失效，请在采集浏览器重新登录', 401);
  const all = [...YOUMI_POOLS.competitor, ...YOUMI_POOLS.keyword];
  const mode = input.mode ?? 'keyword';
  const sourceLabel = mode === 'competitor' ? '有米云·同行' : '有米云·关键词';
  return input.items.map((ref) => {
    const existing = s.items.find((i) => i.externalId === ref.externalId);
    if (existing) return { externalId: ref.externalId, status: 'already', itemId: existing.id };
    const poolItem = all.find((p) => p.id === ref.externalId);
    const title = ref.title || poolItem?.title || '有米云采集视频';
    const dur = poolItem?.dur ?? 34;
    const item: ItemRecord = {
      id: nextId('it'),
      title,
      origin: 'youmi_web',
      sourceLabel,
      sourceUrl: 'https://www.youcloud.com/creative/' + ref.externalId,
      keyword: mode === 'keyword' ? (input.query ?? '').trim() || '关键词' : poolItem?.author ?? '',
      platform: poolItem?.platform ?? '抖音',
      authorName: poolItem?.author ?? '',
      sourceMeta: { metrics: poolItem?.metrics, ranking: poolItem?.rank },
      durationSec: dur,
      coverSeed: ref.externalId,
      productId: null,
      ownershipKind: '',
      competitorId: null,
      importStatus: 'importing',
      importError: '',
      importReadyAtMs: Date.now() + IMPORT_TOTAL_MS + Math.round(Math.random() * 600),
      createdAtMs: Date.now(),
      language: ref.externalId === 'ym-t-04' ? 'ja' : 'zh',
      translated: ref.externalId !== 'ym-t-04',
      externalId: ref.externalId,
      sourceType: mode,
    };
    s.items.unshift(item);
    return { externalId: ref.externalId, status: 'importing' as const, itemId: item.id };
  });
}

export function retryYoumiImport(itemId: string): CreativeItemView {
  const s = getState();
  const item = s.items.find((i) => i.id === itemId);
  if (!item) throw new StoreError('创意视频不存在', 404);
  if (item.importStatus !== 'failed') throw new StoreError('只有导入失败的视频可以重试', 400);
  item.importStatus = 'importing';
  item.importError = '';
  item.importReadyAtMs = Date.now() + IMPORT_TOTAL_MS;
  return serializeItem(item);
}

/* ---------------- 产品 ---------------- */

export function listProducts(): (Product & { creativeCount: number })[] {
  advanceState();
  const s = getState();
  return s.products.map((p) => ({ ...p, creativeCount: s.items.filter((i) => i.productId === p.id).length }));
}

export function createProduct(input: { name: string; note?: string }): Product {
  const s = getState();
  const name = input.name.trim();
  if (!name) throw new StoreError('请填写产品名称', 400);
  if (s.products.some((p) => p.name === name)) throw new StoreError('产品名称已存在', 409);
  const p: Product = { id: nextId('p'), name, note: (input.note ?? '').trim() };
  s.products.push(p);
  return p;
}

export function updateProduct(id: string, input: { name: string; note?: string }): Product {
  const s = getState();
  const p = s.products.find((x) => x.id === id);
  if (!p) throw new StoreError('产品不存在', 404);
  const name = input.name.trim();
  if (!name) throw new StoreError('请填写产品名称', 400);
  if (s.products.some((x) => x.id !== id && x.name === name)) throw new StoreError('产品名称已存在', 409);
  p.name = name;
  p.note = (input.note ?? '').trim();
  return p;
}

export function deleteProduct(id: string): void {
  const s = getState();
  const p = s.products.find((x) => x.id === id);
  if (!p) throw new StoreError('产品不存在', 404);
  const used = s.items.some((i) => i.productId === id);
  if (used) throw new StoreError('该产品下还有关联创意，请先调整创意归类', 409);
  s.products = s.products.filter((x) => x.id !== id);
}

export function collectProduct(productId: string, creativeIds: string[]): { updated: number } {
  const s = getState();
  if (!s.products.some((p) => p.id === productId)) throw new StoreError('产品不存在', 404);
  let updated = 0;
  creativeIds.forEach((cid) => {
    const item = s.items.find((i) => i.id === cid);
    if (item) {
      item.productId = productId;
      updated += 1;
    }
  });
  return { updated };
}

/* ---------------- 竞品 ---------------- */

export function listCompetitors(): (Competitor & { creativeCount: number; reportCount: number })[] {
  advanceState();
  const s = getState();
  return s.competitors.map((c) => ({
    ...c,
    creativeCount: s.items.filter((i) => i.ownershipKind === 'competitor' && i.competitorId === c.id).length,
    reportCount: s.reports.filter((r) => r.status === 'succeeded' && s.items.some((i) => i.id === r.itemId && i.ownershipKind === 'competitor' && i.competitorId === c.id)).length,
  }));
}

export function createCompetitor(input: { name: string; shopAccount?: string; douyinUrl?: string; note?: string }): Competitor {
  const s = getState();
  const name = input.name.trim();
  if (!name) throw new StoreError('请填写竞品名称', 400);
  if (s.competitors.some((c) => c.name === name)) throw new StoreError('竞品名称已存在', 409);
  const c: Competitor = {
    id: nextId('cp'),
    name,
    status: 'active',
    shopAccount: (input.shopAccount ?? '').trim(),
    douyinUrl: (input.douyinUrl ?? '').trim(),
    note: (input.note ?? '').trim(),
  };
  s.competitors.push(c);
  return c;
}

export function updateCompetitor(id: string, input: { name?: string; shopAccount?: string; douyinUrl?: string; note?: string }): Competitor {
  const s = getState();
  const c = s.competitors.find((x) => x.id === id);
  if (!c) throw new StoreError('竞品不存在', 404);
  if (input.name !== undefined) {
    const name = input.name.trim();
    if (!name) throw new StoreError('请填写竞品名称', 400);
    if (s.competitors.some((x) => x.id !== id && x.name === name)) throw new StoreError('竞品名称已存在', 409);
    c.name = name;
  }
  if (input.shopAccount !== undefined) c.shopAccount = input.shopAccount.trim();
  if (input.douyinUrl !== undefined) c.douyinUrl = input.douyinUrl.trim();
  if (input.note !== undefined) c.note = input.note.trim();
  return c;
}

export function toggleCompetitorArchive(id: string): Competitor {
  const s = getState();
  const c = s.competitors.find((x) => x.id === id);
  if (!c) throw new StoreError('竞品不存在', 404);
  c.status = c.status === 'active' ? 'archived' : 'active';
  return c;
}

export function collectCompetitor(competitorId: string, creativeIds: string[]): { updated: number } {
  const s = getState();
  const comp = s.competitors.find((c) => c.id === competitorId);
  if (!comp) throw new StoreError('竞品不存在', 404);
  if (comp.status === 'archived') throw new StoreError('已归档竞品不能收录创意', 400);
  let updated = 0;
  creativeIds.forEach((cid) => {
    const item = s.items.find((i) => i.id === cid);
    if (item) {
      item.ownershipKind = 'competitor';
      item.competitorId = competitorId;
      updated += 1;
    }
  });
  return { updated };
}

/* ---------------- 标签 ---------------- */

export function listTagGroups(): TagGroupWithTags[] {
  const s = getState();
  return [...s.tagGroups]
    .sort((a, b) => a.sortOrder - b.sortOrder)
    .map((g) => ({
      ...g,
      tags: s.tags.filter((t) => t.groupId === g.id && t.active).sort((a, b) => a.sortOrder - b.sortOrder),
    }));
}

export function addTag(groupId: string, input: { name: string; stage?: TagStage }): Tag {
  const s = getState();
  const g = s.tagGroups.find((x) => x.id === groupId);
  if (!g) throw new StoreError('标签组不存在', 404);
  const name = input.name.trim();
  if (!name) throw new StoreError('请填写标签名称', 400);
  if (name.length > 20) throw new StoreError('标签名称不超过 20 个字', 400);
  if (s.tags.some((t) => t.groupId === groupId && t.active && t.name === name)) throw new StoreError('该标签已存在', 409);
  const existingIdx = s.tags.findIndex((t) => t.groupId === groupId && t.name === name && !t.active);
  let tag: Tag;
  if (existingIdx >= 0) {
    tag = { ...s.tags[existingIdx], active: true, stage: g.purpose === 'structure' ? (input.stage ?? null) : null };
    s.tags[existingIdx] = tag;
  } else {
    tag = {
      id: nextId('t'),
      groupId,
      name,
      stage: g.purpose === 'structure' ? (input.stage ?? null) : null,
      sortOrder: s.tags.length + 1,
      active: true,
    };
    s.tags.push(tag);
  }
  return tag;
}

export function updateTag(tagId: string, input: { name?: string; stage?: TagStage }): Tag {
  const s = getState();
  const tag = s.tags.find((t) => t.id === tagId && t.active);
  if (!tag) throw new StoreError('标签不存在', 404);
  const g = s.tagGroups.find((x) => x.id === tag.groupId)!;
  if (input.name !== undefined) {
    const name = input.name.trim();
    if (!name || name.length > 20) throw new StoreError('标签名称需为 1–20 个字', 400);
    if (s.tags.some((t) => t.id !== tagId && t.groupId === tag.groupId && t.active && t.name === name)) throw new StoreError('同组内标签重名', 409);
    tag.name = name;
  }
  if (g.purpose === 'structure' && input.stage !== undefined) {
    tag.stage = input.stage;
  }
  return tag;
}

export function deleteTag(tagId: string): void {
  const s = getState();
  const tag = s.tags.find((t) => t.id === tagId && t.active);
  if (!tag) throw new StoreError('标签不存在', 404);
  const g = s.tagGroups.find((x) => x.id === tag.groupId);
  if (g?.purpose === 'structure' && s.tags.filter((t) => t.groupId === tag.groupId && t.active).length <= 1) {
    throw new StoreError('结构段落标签至少保留一个', 400);
  }
  tag.active = false;
}

/* ---------------- 模板 ---------------- */

export function listTemplates(): TeardownTemplate[] {
  return getState().templates.map((t) => ({ ...t, spec: JSON.parse(JSON.stringify(t.spec)) as TemplateSpec }));
}

/* ---------------- 规则绑定（公司默认 / 按商品默认） ---------------- */

export function getRuleBindings(): TeardownRuleBindings {
  const s = getState();
  const toItem = (b: RuleBindingRecord) => ({
    productId: b.productId,
    productName: b.productId ? s.products.find((p) => p.id === b.productId)?.name ?? '' : '',
    templateId: b.templateId,
    templateName: s.templates.find((t) => t.id === b.templateId)?.name ?? '',
    updatedBy: b.updatedBy,
    updatedAt: new Date(b.updatedAtMs).toISOString(),
  });
  const companyRow = s.ruleBindings.find((b) => b.productId === '');
  const productRows = s.ruleBindings
    .filter((b) => b.productId !== '')
    .sort((a, b) => a.productId.localeCompare(b.productId));
  return {
    company: companyRow ? toItem(companyRow) : null,
    products: productRows.map(toItem),
  };
}

export function setRuleBinding(productId: string, templateId: string, updatedBy = '演示管理员'): TeardownRuleBindings {
  const s = getState();
  const pid = (productId || '').trim();
  const tid = (templateId || '').trim();
  if (pid && !s.products.some((p) => p.id === pid)) throw new StoreError('产品不存在', 400);
  if (!tid || !s.templates.some((t) => t.id === tid)) throw new StoreError('拆解模板不存在', 400);
  const row = s.ruleBindings.find((b) => b.productId === pid);
  if (row) {
    row.templateId = tid;
    row.updatedBy = updatedBy;
    row.updatedAtMs = Date.now();
  } else {
    s.ruleBindings.push({ productId: pid, templateId: tid, updatedBy, updatedAtMs: Date.now() });
  }
  return getRuleBindings();
}

export function deleteRuleBinding(productId: string): TeardownRuleBindings {
  const s = getState();
  const pid = (productId || '').trim();
  s.ruleBindings = s.ruleBindings.filter((b) => b.productId !== pid);
  return getRuleBindings();
}

function validateSpec(spec: TemplateSpec, state: StoreState): void {
  if (!spec.name.trim()) throw new StoreError('请填写模板名称', 400);
  if (spec.name.length > 40) throw new StoreError('模板名称不超过 40 个字', 400);
  if (spec.shotFields.length > 15) throw new StoreError('逐镜头字段最多 15 个', 400);
  if (spec.videoFields.length > 15) throw new StoreError('整条字段最多 15 个', 400);
  const checkFields = (fields: { key: string; label: string; instruction: string }[], kind: string) => {
    const seen = new Set<string>();
    fields.forEach((f) => {
      if (!f.label.trim()) throw new StoreError(kind + '字段名称不能为空', 400);
      if (f.label.length > 20) throw new StoreError(kind + '字段「' + f.label + '」名称不超过 20 个字', 400);
      if (f.instruction.length > 300) throw new StoreError(kind + '字段「' + f.label + '」说明不超过 300 个字', 400);
      if (!f.key) throw new StoreError(kind + '字段缺少 key', 400);
      if (seen.has(f.key)) throw new StoreError(kind + '字段 key 重复：' + f.key, 400);
      seen.add(f.key);
    });
  };
  checkFields(spec.shotFields, '逐镜头');
  checkFields(spec.videoFields, '整条');
  if (spec.analysisGuidance.length > 2000) throw new StoreError('整体拆解指导不超过 2000 个字', 400);
  if (spec.structureInstruction.length > 800) throw new StoreError('结构分段说明不超过 800 个字', 400);
  spec.videoTagGroupIds.forEach((gid) => {
    const g = state.tagGroups.find((x) => x.id === gid);
    if (!g || g.purpose !== 'video') throw new StoreError('启用的整条标签组无效：' + gid, 400);
  });
  if (spec.shotTagGroupId && !state.tagGroups.some((g) => g.id === spec.shotTagGroupId && g.purpose === 'shot')) {
    throw new StoreError('逐镜头功能标签组无效', 400);
  }
}

export function createTemplate(input: { name: string; description?: string; spec: TemplateSpec }): TeardownTemplate {
  const s = getState();
  const spec: TemplateSpec = { ...JSON.parse(JSON.stringify(input.spec)) as TemplateSpec, name: input.name.trim() };
  validateSpec(spec, s);
  const tpl: TeardownTemplate = {
    id: nextId('tpl'),
    name: spec.name,
    description: (input.description ?? '').trim(),
    spec,
    builtIn: false,
    revision: 1,
  };
  s.templates.push(tpl);
  return tpl;
}

export function updateTemplate(id: string, input: { name?: string; description?: string; spec: TemplateSpec }): TeardownTemplate {
  const s = getState();
  const tpl = s.templates.find((t) => t.id === id);
  if (!tpl) throw new StoreError('模板不存在', 404);
  if (tpl.builtIn) throw new StoreError('内置模板只读，请复制后修改', 400);
  const spec: TemplateSpec = { ...JSON.parse(JSON.stringify(input.spec)) as TemplateSpec, name: (input.name ?? input.spec.name).trim() };
  validateSpec(spec, s);
  tpl.name = spec.name;
  tpl.description = (input.description ?? tpl.description).trim();
  tpl.spec = spec;
  tpl.revision += 1;
  return tpl;
}

export function deleteTemplate(id: string): void {
  const s = getState();
  const tpl = s.templates.find((t) => t.id === id);
  if (!tpl) throw new StoreError('模板不存在', 404);
  if (tpl.builtIn) throw new StoreError('内置模板不可删除', 400);
  s.templates = s.templates.filter((t) => t.id !== id);
}

export function duplicateTemplate(id: string): TeardownTemplate {
  const s = getState();
  const src = s.templates.find((t) => t.id === id);
  if (!src) throw new StoreError('模板不存在', 404);
  const spec = JSON.parse(JSON.stringify(src.spec)) as TemplateSpec;
  spec.name = (src.name + ' 副本').slice(0, 40);
  const tpl: TeardownTemplate = {
    id: nextId('tpl'),
    name: spec.name,
    description: src.description,
    spec,
    builtIn: false,
    revision: 1,
  };
  s.templates.push(tpl);
  return tpl;
}

/* ---------------- 报告 ---------------- */

export function listReports(itemId: string): TeardownReportView[] {
  advanceState();
  const s = getState();
  if (!s.items.some((i) => i.id === itemId)) throw new StoreError('创意视频不存在', 404);
  return s.reports.filter((r) => r.itemId === itemId).sort((a, b) => b.createdAtMs - a.createdAtMs).map(serializeReport);
}

export function getReport(id: string): TeardownReportView {
  advanceState();
  const rec = getState().reports.find((r) => r.id === id);
  if (!rec) throw new StoreError('拆解报告不存在', 404);
  return serializeReport(rec);
}

/** 证据包（mock）：按报告结果拼一份逐镜头拼图元信息 + 台词当词级证据，形状与后端一致。 */
export function getReportEvidence(reportId: string): TeardownReportEvidence {
  advanceState();
  const s = getState();
  const rec = s.reports.find((r) => r.id === reportId);
  if (!rec) throw new StoreError('拆解报告不存在', 404);
  const result = rec.result;
  if (!result || rec.status !== 'succeeded') {
    return { reportId, available: false, version: 0 };
  }
  const shots = result.shots.map((shot) => {
    const durationSec = Math.max(0, Math.round((shot.endSec - shot.startSec) * 100) / 100);
    const text = (shot.transcriptOriginal || shot.transcriptZh || '').trim();
    const words = text ? [{ text, startSec: shot.startSec, endSec: shot.endSec }] : [];
    const speechChars = text.replace(/\s+/g, '').length;
    return {
      index: shot.index,
      startSec: shot.startSec,
      endSec: shot.endSec,
      durationSec,
      frames: { count: 3, width: 320, positions: [0.12, 0.5, 0.88], stripKey: '', stripUrl: '' },
      wordCount: words.length,
      speechChars,
      speechRate: durationSec > 0 ? Math.round((speechChars / durationSec) * 100) / 100 : 0,
      pauseCount: 0,
      pauseSec: 0,
      words,
      ocr: (shot.onScreenText || []).filter((t) => t.trim()).map((text, idx) => ({
        text,
        confidence: 0.95,
        frameIndex: idx,
        timeSec: shot.startSec,
        frameIndexes: [idx],
      })),
      audio: { silenceSec: 0, silenceRatio: 0, soundSec: durationSec, hasSound: durationSec > 0.2 },
    };
  });
  const speechChars = shots.reduce((n, sh) => n + (sh.speechChars ?? 0), 0);
  const duration = result.shots.length
    ? Math.max(...result.shots.map((sh) => sh.endSec))
    : 0;
  return {
    reportId,
    available: true,
    version: 1,
    video: { durationSec: duration, width: 1080, height: 1920, fps: 30, hasAudio: true },
    audio: {
      hasAudio: true,
      analyzed: true,
      durationSec: duration,
      meanVolumeDb: -16.5,
      maxVolumeDb: -0.4,
      silenceThresholdDb: -35,
      silenceMinSec: 0.4,
      silenceCount: 0,
      silenceSec: 0,
      silenceRatio: 0,
      continuousAudio: true,
      silences: [],
    },
    asr: {
      status: result.asr?.status || 'ok',
      provider: result.asr?.provider || 'local',
      model: result.asr?.model || 'mock',
      language: result.transcriptLanguage || 'zh',
      translated: result.translated,
      timingLevel: 'segment',
      wordsSource: '',
      wordCount: shots.reduce((n, sh) => n + (sh.wordCount ?? 0), 0),
      speechChars,
      speechRate: duration > 0 ? Math.round((speechChars / duration) * 100) / 100 : 0,
      pauseCount: 0,
      pauseSec: 0,
      words: shots.flatMap((sh) => sh.words ?? []),
      segments: result.transcriptSegments.map((seg) => ({
        startSec: seg.startSec,
        endSec: seg.endSec,
        original: seg.original,
        zh: seg.zh,
      })),
    },
    shots,
    updatedAt: null,
  };
}

function resolveRuleTemplateId(s: StoreState, item: ItemRecord, templateId: string): string {
  const requested = (templateId || '').trim();
  if (requested) return requested;
  const pid = item.productId || '';
  const productBound = pid ? s.ruleBindings.find((b) => b.productId === pid) : undefined;
  if (productBound?.templateId) return productBound.templateId;
  const companyBound = s.ruleBindings.find((b) => b.productId === '');
  if (companyBound?.templateId) return companyBound.templateId;
  return TEMPLATE_BUILTIN;
}

export function createReport(itemId: string, templateId: string): TeardownReportView {
  advanceState();
  const s = getState();
  const item = s.items.find((i) => i.id === itemId);
  if (!item) throw new StoreError('创意视频不存在', 404);
  if (item.importStatus !== 'ready') throw new StoreError('视频尚未导入完成，暂不能拆解', 400);
  const active = hasActiveReport(itemId);
  if (active) throw new StoreError('该视频已有正在进行的拆解，请等待完成', 409);
  const resolvedTemplateId = resolveRuleTemplateId(s, item, templateId);
  const tpl = s.templates.find((t) => t.id === resolvedTemplateId);
  if (!tpl) throw new StoreError('拆解模板不存在', 400);
  const now = Date.now();
  const rec: ReportRecord = {
    id: nextId('r'),
    itemId,
    templateId: tpl.id,
    templateRevision: tpl.revision,
    templateName: tpl.name,
    templateSnapshot: JSON.parse(JSON.stringify(tpl.spec)) as TemplateSpec,
    status: 'queued',
    stage: 'preflight',
    errorMessage: '',
    createdAtMs: now,
    startedAtMs: now,
    finishedAtMs: null,
    models: '视觉：Mock-VL-2 · 文本：Mock-LLM-Pro',
    usage: null,
    result: null,
    failAtStage: null,
    totalShots: Math.max(4, Math.min(12, Math.round(item.durationSec / 3.2) || 6)),
  };
  s.reports.push(rec);
  advanceState();
  return serializeReport(rec);
}

export function resumeReport(reportId: string): TeardownReportView {
  advanceState();
  const s = getState();
  const rec = s.reports.find((r) => r.id === reportId);
  if (!rec) throw new StoreError('拆解报告不存在', 404);
  if (rec.status === 'queued' || rec.status === 'running') {
    throw new StoreError('该报告正在拆解中，请等待完成', 409);
  }
  if (rec.status !== 'failed') {
    throw new StoreError('只有失败的拆解报告可以继续拆解；已完成的报告请重新拆解', 400);
  }
  const now = Date.now();
  rec.status = 'queued';
  rec.stage = 'preflight';
  rec.errorMessage = '';
  rec.finishedAtMs = null;
  rec.startedAtMs = now;
  rec.failAtStage = null;
  advanceState();
  return serializeReport(rec);
}

function checkSelection(group: TagGroup, tagIds: string[], s: StoreState): Tag[] {
  const uniq = Array.from(new Set(tagIds));
  const picked: Tag[] = [];
  uniq.forEach((id) => {
    const t = s.tags.find((x) => x.id === id && x.active);
    if (!t || t.groupId !== group.id) throw new StoreError('标签不在词表内或不属于「' + group.name + '」', 400);
    picked.push(t);
  });
  if (group.selectionMode === 'single' && picked.length > 1) throw new StoreError('「' + group.name + '」只能选 1 个标签', 400);
  return picked;
}

export function updateReportTags(reportId: string, update: ReportTagUpdateInput): TeardownReportView {
  advanceState();
  const s = getState();
  const rec = s.reports.find((r) => r.id === reportId);
  if (!rec) throw new StoreError('拆解报告不存在', 404);
  if (!rec.result) throw new StoreError('报告尚未完成，暂不能改标签', 400);
  const res = rec.result;
  if (update.videoTags) {
    const nextGroups: VideoTagGroupValue[] = [];
    const seenGroups = new Set<string>();
    update.videoTags.forEach((vg) => {
      const g = s.tagGroups.find((x) => x.id === vg.groupId);
      if (!g || g.purpose !== 'video') throw new StoreError('整条标签组不存在', 400);
      if (seenGroups.has(g.id)) throw new StoreError('标签组重复', 400);
      seenGroups.add(g.id);
      const picked = checkSelection(g, vg.tagIds, s);
      nextGroups.push({
        groupId: g.id,
        groupName: g.name,
        selectionMode: g.selectionMode,
        aiSelectable: g.aiSelectable,
        tags: picked.map((t) => ({ tagId: t.id, name: t.name })),
      });
    });
    // 保持原有展示顺序：按全局组顺序排序，未提交的组保留为空
    res.videoTags = nextGroups.sort((a, b) => (groupById(s.tagGroups, a.groupId)?.sortOrder ?? 0) - (groupById(s.tagGroups, b.groupId)?.sortOrder ?? 0));
  }
  if (update.shotFunctionTags) {
    update.shotFunctionTags.forEach((st) => {
      const shot = res.shots.find((x) => x.index === st.shotIndex);
      if (!shot) throw new StoreError('镜头不存在：' + st.shotIndex, 400);
      const g = s.tagGroups.find((x) => x.id === rec.templateSnapshot.shotTagGroupId);
      if (!g) throw new StoreError('模板未启用逐镜头功能标签组', 400);
      const picked = checkSelection(g, st.tagIds, s);
      shot.functionTags = picked.map((t) => ({ tagId: t.id, name: t.name }));
    });
  }
  if (update.segmentTags) {
    update.segmentTags.forEach((seg) => {
      const target = res.structureSegments.find((x) => x.index === seg.segmentIndex);
      if (!target) throw new StoreError('结构段落不存在：' + seg.segmentIndex, 400);
      if (seg.tagId === null) {
        target.tagId = null;
        target.label = '';
        target.stage = null;
        return;
      }
      const tag = s.tags.find((t) => t.id === seg.tagId && t.active && t.groupId === G_STRUCTURE);
      if (!tag) throw new StoreError('结构段落标签不在词表内', 400);
      target.tagId = tag.id;
      target.label = tag.name;
      target.stage = tag.stage;
    });
  }
  syncWarnings(res);
  return serializeReport(rec);
}

function syncWarnings(res: ReportResult): void {
  const warnings: string[] = [];
  if (res.structureSegments.some((s) => !s.tagId)) warnings.push('结构段落缺少合适标签，请在「改标签」中补充');
  if (res.videoFields.some((f) => f.source === 'audio' && f.value === null)) warnings.push('未配置音频/视频模型，音频字段未识别');
  res.warnings = warnings;
}

/* ---------------- 拆片对比 ---------------- */

const STAGE_LABELS: Record<ComparisonStage, string> = { opening: '开头', middle: '中段', ending: '结尾', unmarked: '未标阶段' };

function round2(n: number): number {
  return Math.round(n * 100) / 100;
}

/** 与后端 compare.build_blocks 同口径：相邻镜头 + 同结构段落 + 同功能标签集合合并成段落块。 */
function buildBlocks(report: ReportRecord, prefix: string): { blocks: ComparisonBlock[]; stats: ComparisonStats } {
  const res = report.result;
  if (!res) {
    return {
      blocks: [],
      stats: {
        totalDurationSec: 0,
        shotCount: 0,
        blockCount: 0,
        coveredSec: 0,
        coverageRatio: 0,
        avgBlockDurationSec: 0,
        stageStats: [],
      },
    };
  }
  const segments = new Map(res.structureSegments.map((seg) => [seg.index, seg]));
  const shots = [...res.shots]
    .filter((s) => s.endSec > s.startSec)
    .sort((a, b) => a.startSec - b.startSec || a.index - b.index);
  const drafts: { segmentIndex: number; tagKey: string; endRaw: number; block: ComparisonBlock }[] = [];
  for (const shot of shots) {
    const seg = segments.get(shot.segmentIndex);
    const stage: ComparisonStage = seg?.stage ?? 'unmarked';
    const tagNames: string[] = [];
    const tagIds: string[] = [];
    shot.functionTags.forEach((t) => {
      const name = (t.name || '').trim();
      const tid = (t.tagId || name).trim();
      if (name && !tagNames.includes(name)) tagNames.push(name);
      if (tid && !tagIds.includes(tid)) tagIds.push(tid);
    });
    const tagKey = tagIds.sort().join('|');
    const entry = {
      index: shot.index,
      startSec: round2(shot.startSec),
      endSec: round2(shot.endSec),
      transcript: (shot.transcriptZh || shot.transcriptOriginal || '').slice(0, 240),
      provenSellingPoints: (shot.provenSellingPoints || '').slice(0, 240),
      functionTags: tagNames,
      onScreenText: shot.onScreenText.filter((t) => t.trim()).slice(0, 8),
    };
    const prev = drafts[drafts.length - 1];
    if (prev && prev.segmentIndex === shot.segmentIndex && prev.tagKey === tagKey && Math.abs(prev.endRaw - shot.startSec) <= 0.05) {
      prev.block.shots.push(entry);
      prev.endRaw = Math.max(prev.endRaw, shot.endSec);
      prev.block.endSec = round2(Math.max(prev.block.endSec, shot.endSec));
      prev.block.durationSec = round2(Math.max(0, prev.block.endSec - prev.block.startSec));
      prev.block.coveredSec = round2(prev.block.coveredSec + Math.max(0, shot.endSec - shot.startSec));
      tagNames.forEach((name) => {
        if (!prev.block.functionTags.includes(name)) prev.block.functionTags.push(name);
      });
    } else {
      drafts.push({
        segmentIndex: shot.segmentIndex,
        tagKey,
        endRaw: shot.endSec,
        block: {
          id: prefix + '-' + (drafts.length + 1),
          segmentIndex: shot.segmentIndex,
          label: seg?.label || '未命名',
          stage,
          functionTags: [...tagNames],
          startSec: round2(shot.startSec),
          endSec: round2(shot.endSec),
          durationSec: round2(shot.endSec - shot.startSec),
          coveredSec: round2(shot.endSec - shot.startSec),
          shots: [entry],
        },
      });
    }
  }
  const blocks = drafts.map((d) => d.block);
  const totalDuration = Math.max(0, ...res.shots.map((s) => s.endSec), ...res.structureSegments.map((s) => s.endSec), 0);
  const covered = round2(blocks.reduce((n, b) => n + b.coveredSec, 0));
  const stageStats = (['opening', 'middle', 'ending', 'unmarked'] as const).map((stage) => {
    const inStage = blocks.filter((b) => b.stage === stage);
    const duration = round2(inStage.reduce((n, b) => n + b.coveredSec, 0));
    return {
      stage,
      label: STAGE_LABELS[stage],
      durationSec: duration,
      ratio: totalDuration > 0 ? Math.round((duration / totalDuration) * 10000) / 10000 : 0,
      blockCount: inStage.length,
    };
  });
  return {
    blocks,
    stats: {
      totalDurationSec: round2(totalDuration),
      shotCount: res.shots.length,
      blockCount: blocks.length,
      coveredSec: covered,
      coverageRatio: totalDuration > 0 ? Math.min(1, Math.round((covered / totalDuration) * 10000) / 10000) : 0,
      avgBlockDurationSec:
        blocks.length > 0 ? round2(blocks.reduce((n, b) => n + b.durationSec, 0) / blocks.length) : 0,
      stageStats,
    },
  };
}

function buildConclusion(left: ReportRecord, right: ReportRecord, s: StoreState): ComparisonConclusion {
  const li = s.items.find((i) => i.id === left.itemId);
  const ri = s.items.find((i) => i.id === right.itemId);
  const lf = left.result!.videoFields;
  const rf = right.result!.videoFields;
  const pick = (fields: VideoFieldValue[], key: string) => {
    const v = fields.find((f) => f.key === key)?.value;
    return Array.isArray(v) ? v.join('、') : v ?? '';
  };
  const leftBuilt = buildBlocks(left, 'a');
  const rightBuilt = buildBlocks(right, 'b');
  const differences: ComparisonBlockDiff[] = leftBuilt.blocks.slice(0, 3).map((block, i) => ({
    aBlockId: block.id,
    bBlockId: rightBuilt.blocks[i]?.id ?? null,
    diff: '两条在这一段的段落切分与台词节奏不同，可对照各自的钩子/卖点承接方式。',
  }));
  if (differences.length === 0 && rightBuilt.blocks.length > 0) {
    differences.push({
      aBlockId: null,
      bBlockId: rightBuilt.blocks[0].id,
      diff: 'B 有可对照的镜头块，A 暂无镜头块。',
    });
  }
  return {
    summary: '《' + (li?.title ?? '视频 A') + '》与《' + (ri?.title ?? '视频 B') + '》在结构上都采用「开头钩子 → 中段实测卖点 → 结尾价格/直播间引导」的链路。A 的 5 秒钩子：' + (pick(lf, 'hook_5s') || '未填写') + '；B 的 5 秒钩子：' + (pick(rf, 'hook_5s') || '未填写') + '。AI 对照仅供参考（mock）。',
    blocksA: leftBuilt.blocks,
    blocksB: rightBuilt.blocks,
    statsA: leftBuilt.stats,
    statsB: rightBuilt.stats,
    differences,
    learnings: [
      '开头都用强对比/反差场景抛结论，先让目标人群停下来。',
      '中段卖点按「轻便 → 亮度 → 档位 → 防水」逐条举证，配合实拍切换。',
      '结尾用两位数价格 + 进直播间/点头像作为统一转化动作。',
    ],
    suggestions: [
      'A 可借鉴 B 的中段镜头密度，把卖点举证压到 3 秒以内。',
      'B 可借鉴 A 的低价锚点前置，在 5 秒钩子里提前给价格预期。',
    ],
  };
}

export function getLatestComparison(leftReportId: string, rightReportId: string): ComparisonView | null {
  advanceState();
  const s = getState();
  const rec = [...s.comparisons].filter((c) => c.leftReportId === leftReportId && c.rightReportId === rightReportId).sort((a, b) => b.createdAtMs - a.createdAtMs)[0];
  return rec ? serializeComparison(rec) : null;
}

function serializeComparison(rec: ComparisonRecord): ComparisonView {
  return {
    id: rec.id,
    leftReportId: rec.leftReportId,
    rightReportId: rec.rightReportId,
    status: rec.status,
    conclusion: rec.conclusion,
    model: rec.model,
    sourceUpdated: false,
    createdAt: new Date(rec.createdAtMs).toISOString(),
    finishedAt: rec.finishedAtMs ? new Date(rec.finishedAtMs).toISOString() : null,
  };
}

export function createComparison(input: { leftReportId: string; rightReportId: string }): ComparisonView {
  advanceState();
  const s = getState();
  const left = s.reports.find((r) => r.id === input.leftReportId);
  const right = s.reports.find((r) => r.id === input.rightReportId);
  if (!left || !right) throw new StoreError('请选择两条已完成的拆解报告', 400);
  if (left.status !== 'succeeded' || right.status !== 'succeeded') throw new StoreError('只能选择已完成的拆解报告进行对比', 400);
  if (left.itemId === right.itemId) throw new StoreError('同一条视频不能作为两侧对比', 400);
  const existing = [...s.comparisons].filter((c) => c.leftReportId === input.leftReportId && c.rightReportId === input.rightReportId).sort((a, b) => b.createdAtMs - a.createdAtMs)[0];
  if (existing && existing.status === 'running') return serializeComparison(existing);
  if (existing && existing.status === 'succeeded' && Date.now() - existing.createdAtMs < 60000) return serializeComparison(existing);
  const rec: ComparisonRecord = {
    id: nextId('cmp'),
    leftReportId: input.leftReportId,
    rightReportId: input.rightReportId,
    status: 'running',
    conclusion: null,
    model: 'Mock-LLM-Pro',
    createdAtMs: Date.now(),
    finishedAtMs: null,
  };
  s.comparisons.push(rec);
  return serializeComparison(rec);
}

export function getComparison(id: string): ComparisonView {
  advanceState();
  const rec = getState().comparisons.find((c) => c.id === id);
  if (!rec) throw new StoreError('对照记录不存在', 404);
  return serializeComparison(rec);
}

export function refreshComparison(id: string): ComparisonView {
  advanceState();
  const s = getState();
  const old = s.comparisons.find((c) => c.id === id);
  if (!old) throw new StoreError('对照记录不存在', 404);
  const rec: ComparisonRecord = {
    id: nextId('cmp'),
    leftReportId: old.leftReportId,
    rightReportId: old.rightReportId,
    status: 'running',
    conclusion: null,
    model: 'Mock-LLM-Pro',
    createdAtMs: Date.now(),
    finishedAtMs: null,
  };
  s.comparisons.push(rec);
  return serializeComparison(rec);
}

/* ---------------- 翻拍片单 ---------------- */

export function listRemakeItems(): RemakeItemView[] {
  advanceState();
  const s = getState();
  return [...s.remake]
    .sort((a, b) => b.addedAtMs - a.addedAtMs)
    .map((r) => {
      const item = s.items.find((i) => i.id === r.creativeItemId);
      if (!item) return null;
      const view = serializeItem(item);
      return {
        creativeItemId: item.id,
        title: item.title,
        durationSec: item.durationSec,
        sourceLabel: item.sourceLabel,
        productName: s.products.find((p) => p.id === item.productId)?.name ?? '未标产品',
        competitorName: view.competitorName,
        addedAt: new Date(r.addedAtMs).toISOString(),
        hasReport: view.status === 'completed',
        reportId: view.latestReportId,
        coverSeed: item.coverSeed,
      } satisfies RemakeItemView;
    })
    .filter((x): x is RemakeItemView => x !== null);
}

export function addRemakeItems(creativeIds: string[]): { added: number; already: number } {
  const s = getState();
  let added = 0;
  let already = 0;
  Array.from(new Set(creativeIds)).forEach((cid) => {
    const item = s.items.find((i) => i.id === cid);
    if (!item) throw new StoreError('创意视频不存在', 404);
    if (s.remake.some((r) => r.creativeItemId === cid)) {
      already += 1;
      return;
    }
    s.remake.push({ creativeItemId: cid, addedAtMs: Date.now() });
    added += 1;
  });
  return { added, already };
}

export function removeRemakeItem(creativeItemId: string): void {
  const s = getState();
  const before = s.remake.length;
  s.remake = s.remake.filter((r) => r.creativeItemId !== creativeItemId);
  if (s.remake.length === before) throw new StoreError('片单中没有这条视频', 404);
}

/* ---------------- 同款脚本 ---------------- */

export function createScript(reportId: string, brief: ScriptBrief): ScriptDraft {
  advanceState();
  const s = getState();
  const rec = s.reports.find((r) => r.id === reportId);
  if (!rec || rec.status !== 'succeeded' || !rec.result) throw new StoreError('需要先完成拆解才能生成同款脚本', 400);
  const item = s.items.find((i) => i.id === rec.itemId);
  const productName = (brief.productName || '').trim() || '我们的产品';
  const points = (brief.sellingPoints || '').split(/[，,、;；\n]/).map((x) => x.trim()).filter(Boolean);
  if (!points.length) throw new StoreError('请填写核心卖点', 400);
  const reportShots = rec.result.shots ?? [];
  const rawIndices = Array.isArray(brief.shotIndices) ? brief.shotIndices.map(Number) : [];
  if (!rawIndices.length) throw new StoreError('请选择要复刻的镜头（至少 1 个）', 400);
  const wanted = [...new Set(rawIndices)].sort((a, b) => a - b);
  if (wanted.length !== rawIndices.length) throw new StoreError('复刻镜头不能重复', 400);
  if (wanted[wanted.length - 1] - wanted[0] + 1 !== wanted.length) {
    throw new StoreError('只能选择连续的一段镜头', 400);
  }
  const shotByIndex = new Map(reportShots.map((shot) => [shot.index, shot]));
  if (!wanted.every((index) => shotByIndex.has(index))) {
    throw new StoreError('所选镜头不在拆解报告中', 400);
  }
  const selectedTotal =
    Math.round(
      wanted.reduce((sum, index) => {
        const shot = shotByIndex.get(index)!;
        return sum + Math.max(0, shot.endSec - shot.startSec);
      }, 0) * 100,
    ) / 100;
  if (selectedTotal > 15) throw new StoreError(`所选镜头合计 ${selectedTotal} 秒，超过 15 秒上限`, 400);
  const rawDuration = Number(brief.durationSec) || selectedTotal;
  if (!(rawDuration >= 1) || rawDuration > 15) {
    throw new StoreError('目标时长需在 1～15 秒之间', 400);
  }
  const duration = Math.round(rawDuration * 100) / 100;
  const shotCount = Math.max(3, Math.min(8, Math.round(duration / 5) || 5));
  const base = Math.round((duration / shotCount) * 10) / 10;
  const srcTitle = item?.title ?? '参考视频';
  const audience = (brief.audience || '').trim() || '目标人群';
  const shots = Array.from({ length: shotCount }, (_, i) => {
    const point = points[i % points.length];
    const dur = i === shotCount - 1 ? Math.round((duration - base * (shotCount - 1)) * 10) / 10 : base;
    const voiceovers = [
      '别再买又贵又不亮的了，' + productName + '直接给你把亮度拉满',
      '先看' + point + '，实测一开就亮，' + audience + '真的需要这一只',
      '再对比一下普通款，' + point + '，差距一眼就能看出来',
      '而且' + (points[1] ?? point) + '，日常和户外都能用得上',
      '今天下单两位数带走，点头像进直播间还有赠品',
      '最后再提醒一遍，' + point + '，喜欢直接点下方链接',
    ];
    const visuals = [
      '前 3 秒强对比开场：手持 ' + productName + ' 对着镜头点亮，字幕打出核心卖点',
      '户外实拍：展示' + point + '，镜头推进到产品细节',
      '对比镜头：普通款 vs ' + productName + ' 并排展示效果差异',
      '使用场景切换：对应' + audience + '的真实使用画面',
      '价格与福利口播，画面出现下单引导字幕',
      '结尾收束：产品全家福 + 引导下单手势',
    ];
    return {
      index: i + 1,
      durationSec: Math.max(1, dur),
      voiceover: voiceovers[i % voiceovers.length],
      visualPrompt: visuals[i % visuals.length],
    } satisfies { index: number; durationSec: number; voiceover: string; visualPrompt: string };
  });
  const draft: ScriptDraft = {
    id: nextId('scr'),
    reportId,
    itemId: rec.itemId,
    brief: { ...brief, productName, durationSec: duration, shotIndices: wanted, sellingPoints: points.join('、') },
    script: {
      title: productName + ' · ' + (brief.sellingPoints.split(/[，,、;；\n]/)[0]?.trim() || '同款脚本'),
      summary: '参考《' + srcTitle + '》的结构：' + rec.result.structureSegments.map((x) => x.label || '未命名').join(' → ') + '，替换为' + productName + '的卖点与画面。',
      shots,
    },
    model: 'Mock-LLM-Pro',
    status: 'succeeded',
    errorMessage: '',
    updatedAt: new Date().toISOString(),
  };
  s.scripts.push(draft);
  return draft;
}

export function getScript(id: string): ScriptDraft {
  const rec = getState().scripts.find((x) => x.id === id);
  if (!rec) throw new StoreError('脚本草稿不存在', 404);
  return rec;
}

function scriptTaskOf(draft: ScriptDraft): ScriptTask {
  const s = getState();
  const item = s.items.find((i) => i.id === draft.itemId);
  const report = s.reports.find((r) => r.id === draft.reportId);
  const byIndex = new Map((report?.result?.shots ?? []).map((shot) => [shot.index, shot]));
  const shots = (draft.brief.shotIndices ?? []).flatMap((index) => {
    const shot = byIndex.get(index);
    if (!shot) return [];
    const duration = Math.round(Math.max(0, shot.endSec - shot.startSec) * 100) / 100;
    return [
      {
        index,
        startSec: shot.startSec,
        endSec: shot.endSec,
        durationSec: duration,
        transcript: shot.transcriptZh || shot.transcriptOriginal || '',
        keyframeUrl: shot.keyframeUrl ?? '',
      },
    ];
  });
  return { ...draft, itemTitle: item?.title ?? '', videoUrl: '', shots };
}

export function listScriptTasks(): ScriptTask[] {
  advanceState();
  return getState()
    .scripts.filter((x) => (x.brief.shotIndices?.length ?? 0) > 0)
    .map(scriptTaskOf)
    .sort((a, b) => (a.updatedAt < b.updatedAt ? 1 : a.updatedAt > b.updatedAt ? -1 : 0));
}

export function retryScript(id: string): ScriptTask {
  advanceState();
  const rec = getState().scripts.find((x) => x.id === id);
  if (!rec) throw new StoreError('复刻任务不存在', 404);
  if (rec.status !== 'failed' && rec.status !== 'succeeded') {
    throw new StoreError('只有已完成或失败的复刻任务可以重试', 400);
  }
  rec.status = 'succeeded';
  rec.errorMessage = '';
  rec.updatedAt = new Date().toISOString();
  return scriptTaskOf(rec);
}

export function updateScript(id: string, script: ScriptBody): ScriptDraft {
  const rec = getState().scripts.find((x) => x.id === id);
  if (!rec) throw new StoreError('脚本草稿不存在', 404);
  if (!script.title.trim()) throw new StoreError('标题不能为空', 400);
  if (!script.shots.length) throw new StoreError('至少需要一条分镜', 400);
  script.shots.forEach((sh, i) => {
    if (!sh.voiceover.trim() && !sh.visualPrompt.trim()) throw new StoreError('第 ' + (i + 1) + ' 镜的口播和画面不能同时为空', 400);
    if (sh.durationSec <= 0) throw new StoreError('第 ' + (i + 1) + ' 镜时长必须大于 0', 400);
  });
  rec.script = JSON.parse(JSON.stringify(script)) as ScriptBody;
  rec.updatedAt = new Date().toISOString();
  return rec;
}

/** 把复刻脚本的提示词封装为模板草稿（mock：只记录 templateKey/名称/跳转地址）。 */
export function packageScript(
  id: string,
  payload: {
    name?: string;
    key?: string;
    model?: string;
    durationSec?: number;
    aspectRatio?: string;
    resolution?: string;
    slotTagIds?: Record<string, string[]>;
  },
): ScriptDraft {
  const rec = getScript(id);
  if (rec.status !== 'succeeded') {
    throw new StoreError('脚本尚未生成完成，暂不能封装为模板', 400);
  }
  if (!(rec.script.videoPrompt ?? '').trim()) {
    throw new StoreError('这条脚本还没有生成的提示词，不能封装为模板', 400);
  }
  const key = (payload.key ?? '').trim();
  if (!/^[a-z][a-z0-9_-]{0,39}$/.test(key)) {
    throw new StoreError('模板 key 只能是小写字母开头、含小写字母/数字/下划线/连字符的 1~40 字', 400);
  }
  rec.templateKey = key;
  rec.templateName = (payload.name ?? '').trim() || rec.script.title || '复刻模板';
  rec.updatedAt = new Date().toISOString();
  return rec;
}

/* ---------------- 报告反馈（点赞/点踩 + 评价 + 运维处理） ---------------- */

const MOCK_FEEDBACK_USER = { id: 'u-demo', name: '演示管理员' };

export function listReportFeedback(reportId: string): ReportFeedbackList {
  advanceState();
  const s = getState();
  if (!s.reports.some((r) => r.id === reportId)) throw new StoreError('拆解报告不存在', 404);
  const items = s.feedbacks
    .filter((f) => f.reportId === reportId)
    .sort((a, b) => (a.createdAt < b.createdAt ? 1 : a.createdAt > b.createdAt ? -1 : 0));
  const dislikes = items.filter((f) => (f.kind ?? 'dislike') !== 'like').length;
  const likes = items.length - dislikes;
  return { items, total: dislikes, likeTotal: likes };
}

export function setReportFeedback(
  reportId: string,
  kind: 'like' | 'dislike',
  comment: string,
): ReportFeedbackList {
  advanceState();
  const s = getState();
  const report = s.reports.find((r) => r.id === reportId);
  if (!report) throw new StoreError('拆解报告不存在', 404);
  if (kind !== 'like' && kind !== 'dislike') throw new StoreError('反馈类型不合法', 400);
  const text = kind === 'like' ? '' : comment.trim();
  if (text.length > 1000) throw new StoreError('评价最多 1000 字', 400);
  const now = new Date().toISOString();
  const existing = s.feedbacks.find(
    (f) => f.reportId === reportId && f.userId === MOCK_FEEDBACK_USER.id,
  );
  if (existing) {
    const changed = (existing.kind ?? 'dislike') !== kind || existing.comment !== text;
    existing.kind = kind;
    existing.comment = text;
    existing.updatedAt = now;
    if (changed) {
      existing.handled = false;
      existing.handledNote = '';
      existing.handledBy = '';
      existing.handledAt = null;
    }
  } else {
    s.feedbacks.push({
      id: nextId('fb'),
      reportId,
      itemId: report.itemId,
      userId: MOCK_FEEDBACK_USER.id,
      userName: MOCK_FEEDBACK_USER.name,
      kind,
      comment: text,
      handled: false,
      handledNote: '',
      handledBy: '',
      handledAt: null,
      createdAt: now,
      updatedAt: now,
    });
  }
  return listReportFeedback(reportId);
}

export function clearReportFeedback(reportId: string): ReportFeedbackList {
  advanceState();
  const s = getState();
  if (!s.reports.some((r) => r.id === reportId)) throw new StoreError('拆解报告不存在', 404);
  s.feedbacks = s.feedbacks.filter(
    (f) => !(f.reportId === reportId && f.userId === MOCK_FEEDBACK_USER.id),
  );
  return listReportFeedback(reportId);
}

function toAdminFeedback(item: ReportFeedbackItem): ReportFeedbackAdminItem {
  const s = getState();
  const row = s.items.find((i) => i.id === item.itemId);
  return {
    id: item.id,
    reportId: item.reportId,
    itemId: item.itemId,
    itemTitle: row?.title ?? '',
    userId: item.userId,
    userName: item.userName,
    comment: item.comment,
    createdAt: item.createdAt,
    updatedAt: item.updatedAt,
    handled: Boolean(item.handled),
    handledNote: item.handledNote ?? '',
    handledBy: item.handledBy ?? '',
    handledByName: item.handledBy ? MOCK_FEEDBACK_USER.name : '',
    handledAt: item.handledAt ?? null,
  };
}

export function listFeedbackForOps(
  status: 'open' | 'handled' | 'all' = 'open',
): ReportFeedbackAdminList {
  advanceState();
  const s = getState();
  const dislikes = s.feedbacks.filter((f) => (f.kind ?? 'dislike') !== 'like');
  const openTotal = dislikes.filter((f) => !f.handled).length;
  const handledTotal = dislikes.length - openTotal;
  const list = dislikes
    .filter((f) => (status === 'open' ? !f.handled : status === 'handled' ? f.handled : true))
    .sort((a, b) => (a.createdAt < b.createdAt ? 1 : a.createdAt > b.createdAt ? -1 : 0))
    .map(toAdminFeedback);
  return { items: list, openTotal, handledTotal };
}

export function handleReportFeedback(
  feedbackId: string,
  handled: boolean,
  note = '',
): ReportFeedbackAdminItem {
  advanceState();
  const s = getState();
  const row = s.feedbacks.find((f) => f.id === feedbackId);
  if (!row) throw new StoreError('反馈不存在', 404);
  if ((row.kind ?? 'dislike') === 'like') throw new StoreError('点赞记录不需要处理', 400);
  const text = note.trim();
  if (text.length > 500) throw new StoreError('处理备注最多 500 字', 400);
  if (handled) {
    row.handled = true;
    row.handledNote = text;
    row.handledBy = MOCK_FEEDBACK_USER.id;
    row.handledAt = new Date().toISOString();
  } else {
    row.handled = false;
    row.handledNote = '';
    row.handledBy = '';
    row.handledAt = null;
  }
  return toAdminFeedback(row);
}

export function getLanAddress(path: string): LanAddress {
  const origin = typeof window !== 'undefined' && window.location ? window.location.origin : 'http://localhost:5173';
  const cleanPath = path.startsWith('/') ? path : '/' + path;
  return { url: origin + cleanPath, candidates: [origin] };
}

export function resetMockStore(): void {
  state = null;
}

export const MOCK_IDS = {
  templateBuiltin: TEMPLATE_BUILTIN,
  templateCustom: TEMPLATE_CUSTOM,
  groups: {
    structure: G_STRUCTURE,
    form: G_FORM,
    techOpen: G_TECH_OPEN,
    techMid: G_TECH_MID,
    techEnd: G_TECH_END,
    custom: G_CUSTOM,
    function: G_FUNCTION,
  },
} as const;


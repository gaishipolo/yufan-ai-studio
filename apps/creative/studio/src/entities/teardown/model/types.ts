/* 创意拆解工作台 —— 前端 mock 阶段的数据契约（与计划接口 camelCase 对齐） */

export type TagPurpose = 'structure' | 'video' | 'shot';
export type TagStage = 'opening' | 'middle' | 'ending' | null;
export type SelectionMode = 'single' | 'multi';
export type OwnershipKind = '' | 'self' | 'competitor';
export type DisplayStatus = 'importing' | 'import_failed' | 'pending' | 'analyzing' | 'completed' | 'failed';
export type ReportStatus = 'queued' | 'running' | 'succeeded' | 'failed';
export type ReportStage =
  | 'preflight'
  | 'probing'
  | 'segmenting'
  | 'transcribing'
  | 'translating'
  | 'visual'
  | 'audio'
  | 'macro'
  | 'resplit'
  | 'done';

export interface TagGroup {
  id: string;
  name: string;
  purpose: TagPurpose;
  selectionMode: SelectionMode;
  aiSelectable: boolean;
  sortOrder: number;
}

export interface Tag {
  id: string;
  groupId: string;
  name: string;
  stage: TagStage;
  sortOrder: number;
  active: boolean;
}

export interface TagGroupWithTags extends TagGroup {
  tags: Tag[];
}

export interface TagRef {
  tagId: string;
  name: string;
}

export interface Product {
  id: string;
  name: string;
  note: string;
}

export type CompetitorStatus = 'active' | 'archived';

export interface Competitor {
  id: string;
  name: string;
  status: CompetitorStatus;
  shopAccount: string;
  douyinUrl: string;
  note: string;
}

export interface TemplateShotField {
  key: string;
  label: string;
  type: 'text' | 'list';
  instruction: string;
}

export type FieldBadge = '' | 'ai_guess' | 'ai_draft' | 'manual';

export interface TemplateVideoField {
  key: string;
  label: string;
  type: 'text' | 'list';
  source: 'text' | 'audio';
  badge: FieldBadge;
  instruction: string;
}

export interface TemplateSpec {
  name: string;
  description: string;
  analysisGuidance: string;
  structureInstruction: string;
  shotFields: TemplateShotField[];
  videoFields: TemplateVideoField[];
  videoTagGroupIds: string[];
  shotTagGroupId: string;
}

export interface TeardownMetricSnapshotView {
  id: string;
  source: string;
  videoId: string;
  title: string;
  periodStart: string;
  periodEnd: string;
  authorName: string;
  fields: Record<string, unknown>;
  metrics: Record<string, unknown>;
  fetchedAt: string;
  createdBy: string;
}

/** 单条创意视频的投放匹配状态与指标快照（GET /teardown/creative/items/{id}/metrics）。 */
export interface TeardownTaskBatch {
  id: string;
  name: string;
  source: string;
  status: string;
  parentBatchId?: string;
  plan: Record<string, unknown>;
  sourceRows?: number;
  excludedCount?: number;
  invalidCount?: number;
  itemCount: number;
  fileName?: string;
  rawKey?: string;
  sourceSha256?: string;
  contractDigest?: string;
  createdBy?: string;
  createdAt: string;
  updatedAt?: string | null;
  summary?: Record<string, number>;
}

export interface TeardownTaskBatchItem {
  videoId: string;
  title: string;
  state: string;
  error: string;
  sourceRow: number;
  sourceSheet: string;
  itemId: string;
  reportId: string;
  reportStatus?: string;
  downloadState?: string;
  stage?: string;
  attempts?: number;
  updatedAt?: string | null;
}

export interface TeardownTaskBatchEvent {
  videoId: string;
  event: string;
  note: string;
  createdAt: string;
}

export interface TeardownTaskBatchDetail extends TeardownTaskBatch {
  items: TeardownTaskBatchItem[];
  excludedRows?: TeardownMetricSnapshotView[];
  excludedTotal?: number;
  events?: TeardownTaskBatchEvent[];
}

export interface TeardownReportRawOriginal {
  kind: string;
  targetKey: string;
  value: unknown;
  badge?: string;
}

export interface TeardownReportRaw {
  reportId: string;
  itemId?: string;
  itemTitle?: string;
  templateId?: string;
  templateRevision?: number;
  templateName?: string;
  templateSnapshot?: Record<string, unknown>;
  templateDigest?: string;
  contractDigest?: string;
  status?: string;
  stage?: string;
  errorMessage?: string;
  models?: string;
  usage?: number | null;
  usageDetail?: unknown;
  warnings?: string[];
  createdAt?: string;
  startedAt?: string | null;
  finishedAt?: string | null;
  result?: unknown;
  originals?: TeardownReportRawOriginal[];
  source?: Record<string, unknown> | null;
  batch?: Record<string, unknown> | null;
  truncated?: boolean;
}

export interface ReportEvidenceWord {
  text: string;
  startSec: number;
  endSec: number;
}

export interface ReportEvidenceFrames {
  count?: number;
  width?: number;
  positions?: number[];
  stripKey?: string;
  stripUrl?: string;
}

export interface ReportEvidenceAudio {
  hasAudio?: boolean;
  analyzed?: boolean;
  durationSec?: number;
  meanVolumeDb?: number | null;
  maxVolumeDb?: number | null;
  silenceThresholdDb?: number;
  silenceMinSec?: number;
  silenceCount?: number;
  silenceSec?: number;
  silenceRatio?: number;
  /** 静音占比 ≤ 5%：全程基本连续有声（可能是 BGM 或连续人声，不代表内容结论） */
  continuousAudio?: boolean;
  silences?: { startSec: number; endSec: number; durationSec?: number }[];
}

export interface ReportEvidenceOcrItem {
  text: string;
  confidence?: number;
  frameIndex?: number;
  timeSec?: number;
  frameIndexes?: number[];
}

export interface ReportEvidenceShot {
  index: number;
  startSec: number;
  endSec: number;
  durationSec?: number;
  frames?: ReportEvidenceFrames;
  wordCount?: number;
  speechChars?: number;
  speechRate?: number;
  pauseCount?: number;
  pauseSec?: number;
  words?: ReportEvidenceWord[];
  /** 画面文字 OCR（字幕 / 贴纸 / 价格大字等，机器识别） */
  ocr?: ReportEvidenceOcrItem[];
  /** 逐镜头音频摘要：与镜头区间重叠的静音时长 / 占比 / 有声时长 */
  audio?: {
    silenceSec?: number;
    silenceRatio?: number;
    soundSec?: number;
    hasSound?: boolean;
  };
}

export interface ReportEvidenceAsr {
  status?: string;
  provider?: string;
  model?: string;
  modelVersion?: string;
  degraded?: boolean;
  error?: string;
  language?: string;
  translated?: boolean;
  /** 时间粒度：word（词级）/ segment（句级，ASR 供应商未返回词级时间）/ none（无口播） */
  timingLevel?: string;
  /** 词级时间来源：provider（ASR 供应商）/ local_whisper（本地转写补齐）/ 空 */
  wordsSource?: string;
  wordCount?: number;
  speechChars?: number;
  speechRate?: number;
  pauseCount?: number;
  pauseSec?: number;
  words?: ReportEvidenceWord[];
  segments?: { startSec: number; endSec: number; original: string; zh: string }[];
}

/** 拆解证据包（只读）：采集层原始信号（逐镜头多帧拼图、词级时间、语速/停顿），与 LLM 结论分开存 */
export interface TeardownReportEvidence {
  reportId: string;
  available: boolean;
  version: number;
  video?: {
    durationSec?: number;
    width?: number;
    height?: number;
    fps?: number;
    hasAudio?: boolean;
  };
  asr?: ReportEvidenceAsr;
  audio?: ReportEvidenceAudio;
  shots?: ReportEvidenceShot[];
  updatedAt?: string | null;
}

export interface TeardownItemMetricsView {
  itemId: string;
  matchStatus: string;
  yytVideoId: string;
  period: string;
  snapshots: TeardownMetricSnapshotView[];
}

export interface TeardownRuleBindingItem {
  productId?: string;
  productName?: string;
  templateId: string;
  templateName?: string;
  updatedBy?: string;
  updatedAt?: string | null;
}

/** 拆解规则绑定：公司默认 + 按商品默认（选模板时按「显式 → 商品 → 公司 → 内置」解析）。 */
export interface TeardownRuleBindings {
  company: TeardownRuleBindingItem | null;
  products: TeardownRuleBindingItem[];
}

export interface TeardownTemplate {
  id: string;
  name: string;
  description: string;
  spec: TemplateSpec;
  builtIn: boolean;
  revision: number;
}

export interface StructureSegment {
  index: number;
  startSec: number;
  endSec: number;
  tagId: string | null;
  label: string;
  stage: TagStage;
}

export interface ReportEvidenceRef {
  claim?: string;
  source?: string;
  quote?: string;
  frameIndex?: number;
  /** ocr / transcript 经过程序核对；frame 为画面描述无法自动核对 */
  verified?: boolean;
}

export interface ReportTranscriptLine {
  startSec: number;
  endSec: number;
  original: string;
  zh: string;
  speaker: string;
  voice: string;
  speakerLabel: string;
}

export interface ReportShot {
  index: number;
  /** 镜头稳定编号：拆分/重排后不变，脚本选择与重拆用 */
  shotId?: string;
  startSec: number;
  endSec: number;
  segmentIndex: number;
  transcriptOriginal: string;
  transcriptZh: string;
  /** 逐句台词（带说话人/声线标注）；旧报告由后端按 transcriptSegments 派生 */
  transcriptLines?: ReportTranscriptLine[];
  onScreenText: string[];
  provenSellingPoints: string;
  functionTags: TagRef[];
  fields: Record<string, string>;
  keyframeSeed: string;
  keyframeUrl?: string;
  /** 单镜头视觉分析失败、字段为占位；可对报告发起「补跑失败镜头」 */
  visionFailed?: boolean;
  /** 结论回指证据（Phase 3） */
  evidenceRefs?: ReportEvidenceRef[];
}

export interface TranscriptSegment {
  startSec: number;
  endSec: number;
  original: string;
  zh: string;
}

export interface VideoFieldValue {
  key: string;
  label: string;
  type: 'text' | 'list';
  source: 'text' | 'audio';
  badge: FieldBadge;
  value: string | string[] | null;
  /** 结论回指：该整条字段依据的镜头号（从 1 开始） */
  evidenceShots?: number[];
}

export interface VideoTagGroupValue {
  groupId: string;
  groupName: string;
  selectionMode: SelectionMode;
  aiSelectable: boolean;
  tags: TagRef[];
}

export interface ManualEditShot {
  index: number;
  fields: string[];
  provenSellingPoints: boolean;
  onScreenText: boolean;
  segmentIndex?: boolean;
  /** 人工改过说话人的逐句行下标（0 起） */
  transcriptSpeakers?: number[];
}

export interface ManualEdits {
  at: string;
  by: string;
  videoFields: string[];
  shots: ManualEditShot[];
}

export interface ReportAsrUsage {
  status: string;
  provider: string;
  model: string;
  modelVersion: string;
  degraded: boolean;
  error: string;
}

export interface ReportSplitRecord {
  parentShotId: string;
  parentIndex: number;
  shotIds: string[];
  breakpoints: number[];
}

export interface ReportResult {
  transcriptLanguage: string;
  translated: boolean;
  asr?: ReportAsrUsage | null;
  transcriptSegments: TranscriptSegment[];
  shots: ReportShot[];
  structureSegments: StructureSegment[];
  videoFields: VideoFieldValue[];
  videoTags: VideoTagGroupValue[];
  warnings: string[];
  manualEdits?: ManualEdits | null;
  splitShots?: ReportSplitRecord[];
}

export interface ReportRevisionVideoFieldInput {
  key: string;
  value: string | string[];
}

export interface ReportRevisionTranscriptSpeakerInput {
  lineIndex: number;
  speaker: string;
}

export interface ReportRevisionShotInput {
  shotIndex: number;
  fields?: Record<string, string>;
  provenSellingPoints?: string;
  onScreenText?: string[];
  /** 改到报告里已有的另一个结构段落（index） */
  segmentIndex?: number;
  /** 修改逐句台词的说话人标签（lineIndex 从 0 起） */
  transcriptSpeakers?: ReportRevisionTranscriptSpeakerInput[];
}

export interface ReportRevisionInput {
  videoFields?: ReportRevisionVideoFieldInput[];
  shots?: ReportRevisionShotInput[];
}

export interface ReportResplitInput {
  shotId: string;
  /** 镜头内断点时间（秒，1–4 个） */
  breakpoints: number[];
}

export interface OriginalVideoField {
  value: string | string[] | null;
  badge: FieldBadge;
}

export interface OriginalShot {
  fields: Record<string, string>;
  provenSellingPoints?: string | null;
  onScreenText?: string[] | null;
  segmentIndex?: number | null;
  /** 人工改过的逐句说话人原值：行下标字符串 → AI 原标签 */
  transcriptSpeakers?: Record<string, string>;
}

export interface OriginalSegment {
  tagId: string | null;
  label: string;
  stage: TagStage;
}

/** 被人工修订过的条目对应的 AI 原值（来自 teardown_report_originals 表）。 */
export interface ReportOriginals {
  videoFields: Record<string, OriginalVideoField>;
  shots: Record<string, OriginalShot>;
  videoTags: Record<string, TagRef[]>;
  shotFunctionTags: Record<string, TagRef[]>;
  segments: Record<string, OriginalSegment>;
}

export interface ReportRestoreShotInput {
  shotIndex: number;
  fields?: string[];
  provenSellingPoints?: boolean;
  onScreenText?: boolean;
  segmentIndex?: boolean;
  /** 要恢复 AI 原说话人的逐句行下标（0 起） */
  transcriptSpeakers?: number[];
}

export interface ReportRestoreInput {
  videoFields?: string[];
  shots?: ReportRestoreShotInput[];
  videoTags?: string[];
  shotFunctionTags?: number[];
  segments?: number[];
}

export interface MixcutDraftSegment {
  key: string;
  categoryId: string;
  tagIds: string[];
  clipDurationSec: number | null;
  visualRequirement: string;
  sourceLabel: string;
  sourceStage: 'opening' | 'middle' | 'ending' | 'unmarked';
  sourceFunctionTags: string[];
  startSec: number;
  endSec: number;
  shotFrom: number | null;
  shotTo: number | null;
}

export interface MixcutDraftLimits {
  assetMaxUsesPerOrder: number;
  cutMaxDurationSec: number | null;
}

export interface MixcutDraft {
  name: string;
  sourceReportId: string;
  sourceItemId: string;
  sourceTitle: string;
  sourceDurationSec: number;
  segments: MixcutDraftSegment[];
  limits: MixcutDraftLimits;
}

export interface CreativeLinkItem {
  itemId: string;
  title: string;
  sourceUrl: string;
}

export interface CreativeLinkRejected {
  input: string;
  url: string;
  reason: string;
}

export interface CreativeLinksResult {
  created: CreativeLinkItem[];
  already: CreativeLinkItem[];
  rejected: CreativeLinkRejected[];
}

export interface BatchReportSkipped {
  itemId: string;
  title: string;
  reason: string;
}

export interface BatchReportResult {
  created: TeardownReportView[];
  skipped: BatchReportSkipped[];
}

export interface ReportLlmCallUsage {
  stage: string;
  shotIndex?: number | null;
  requestedModel?: string;
  model?: string;
  promptTokens?: number;
  completionTokens?: number;
  totalTokens?: number;
  cost?: number | null;
  ok?: boolean;
  fallback?: boolean;
}

export interface ReportLlmStageUsage {
  stage: string;
  calls?: number;
  failedCalls?: number;
  promptTokens?: number;
  completionTokens?: number;
  totalTokens?: number;
  cost?: number | null;
  unpricedCalls?: number;
}

export interface ReportUsageRun {
  kind: string;
  at?: string;
  calls?: ReportLlmCallUsage[];
  stages?: ReportLlmStageUsage[];
  totalTokens?: number;
  cost?: number | null;
  unpricedCalls?: number;
}

export interface ReportUsageDetail {
  version?: number;
  runs?: ReportUsageRun[];
  stages?: ReportLlmStageUsage[];
  totalTokens?: number;
  cost?: number | null;
  unpricedCalls?: number;
}

export interface TeardownReportView {
  id: string;
  itemId: string;
  templateId: string;
  templateRevision: number;
  templateName: string;
  templateSnapshot: TemplateSpec;
  status: ReportStatus;
  stage: ReportStage;
  errorMessage: string;
  createdAt: string;
  finishedAt: string | null;
  models: string;
  usage: number | null;
  /** 分阶段用量与费用明细（老报告为空） */
  usageDetail?: ReportUsageDetail | null;
  progressPct: number;
  shotsDone: number;
  shotsTotal: number;
  result: ReportResult | null;
  warnings: string[];
}

export interface CreativeTagSummary {
  form: string[];
  technique: string[];
  custom: string[];
}

export interface CreativeItemView {
  id: string;
  title: string;
  origin: 'upload' | 'youmi_web' | 'link' | 'extension';
  sourceLabel: string;
  sourceUrl: string;
  keyword: string;
  platform: string;
  authorName: string;
  sourceMeta: {
    metrics?: string;
    ranking?: string;
    platform?: string;
    platformLabel?: string;
    videoId?: string;
    awemeId?: string;
    pageUrl?: string;
    capturedAt?: string;
    deviceId?: string;
    deviceName?: string;
    browser?: string;
    capture?: string;
    [key: string]: string | undefined;
  };
  durationSec: number;
  shotCount: number;
  wordCount: number;
  rhythmAvgSec: number;
  rhythmLabel: string;
  coverSeed: string;
  coverUrl?: string;
  videoUrl?: string;
  /** 浏览器可播放副本状态：pending / processing / ready / failed（空/缺省=历史数据或无需转码） */
  playbackStatus?: string;
  productId: string | null;
  ownershipKind: OwnershipKind;
  competitorId: string | null;
  competitorName: string;
  /** 归属用户：创建（导入/上传/采集）这条创意条目的账号；历史空值前端显示未知用户。 */
  ownerId?: string;
  ownerName?: string;
  status: DisplayStatus;
  /** 导入/补片状态：ready / pending（链接待补片）/ importing / failed */
  importStatus?: string;
  importError: string;
  createdAt: string;
  language: string;
  translated: boolean;
  latestReportId: string | null;
  reportCount: number;
  latestReportStatus: ReportStatus | null;
  tags: CreativeTagSummary;
  structureFormula: string;
  /** 投放统计区间（上传时可选填，或随投放快照带出） */
  period?: string;
  /** 归类乐观锁版本（批量归类回传） */
  revision?: number;
  /** 常见开场：结构段落前两段标签拼接（缺段落时退回前两镜首个功能标签） */
  openingPattern?: string;
  /** 是否有人工修订记录 */
  manualEdited?: boolean;
  /** 最新有效投放快照的消耗与 ROI（未匹配为 null/缺省） */
  cost?: number | null;
  roi?: number | null;
}

export interface CreativeFacets {
  total: number;
  product: Record<string, number>;
  competitor: Record<string, number>;
  form: Record<string, number>;
  technique: Record<string, number>;
  custom: Record<string, number>;
}

export interface CreativeOwnerCount {
  id: string;
  name: string;
  count: number;
}

export interface CreativeOwnerCounts {
  me: number;
  all: number;
  users: CreativeOwnerCount[];
}

export interface CreativeCompareOpening {
  label: string;
  count: number;
}

export interface CreativeCompareGroup {
  key: string;
  label: string;
  count: number;
  avgDuration: number;
  openings: CreativeCompareOpening[];
}

export interface CreativeCompare {
  product: CreativeCompareGroup[];
  ownership: CreativeCompareGroup[];
  competitor: CreativeCompareGroup[];
}

export interface CreativeLibraryPage {
  items: CreativeItemView[];
  total: number;
  limit: number;
  offset: number;
  /** 仅按归属用户与搜索词过滤后的条数（「当前分类范围」） */
  scopeTotal: number;
  facets: CreativeFacets;
  ownerCounts: CreativeOwnerCounts;
  compare: CreativeCompare;
}

export interface CreativeLibraryParams {
  q?: string;
  owner?: string;
  productIds?: string[];
  competitorIds?: string[];
  ownership?: string;
  origin?: string;
  formTags?: string[];
  techniqueTags?: string[];
  customTags?: string[];
  manualOnly?: boolean;
  sort?: 'default' | 'cost' | 'roi';
  limit?: number;
  offset?: number;
}

export type ReportFeedbackKind = 'like' | 'dislike';

export interface ReportFeedbackItem {
  id: string;
  reportId: string;
  itemId: string;
  userId: string;
  userName: string;
  /** 反馈类型：like=点赞 / dislike=点踩（同一用户同一报告只保留一条） */
  kind?: ReportFeedbackKind;
  /** 评价文字（选填，仅点踩可填；空串 = 只点踩没写评价） */
  comment: string;
  handled?: boolean;
  handledNote?: string;
  handledBy?: string;
  handledAt?: string | null;
  createdAt: string;
  updatedAt: string;
}

export interface ReportFeedbackList {
  items: ReportFeedbackItem[];
  /** 点踩总数（每人一条） */
  total: number;
  /** 点赞总数（每人一条） */
  likeTotal?: number;
}

export interface ReportFeedbackAdminItem {
  id: string;
  reportId: string;
  itemId: string;
  itemTitle: string;
  userId: string;
  userName: string;
  comment: string;
  createdAt: string;
  updatedAt: string;
  handled: boolean;
  handledNote: string;
  handledBy: string;
  handledByName: string;
  handledAt: string | null;
}

export interface ReportFeedbackAdminList {
  items: ReportFeedbackAdminItem[];
  openTotal: number;
  handledTotal: number;
}

export type ComparisonStage = 'opening' | 'middle' | 'ending' | 'unmarked';

export interface ComparisonBlockShot {
  index: number;
  startSec: number;
  endSec: number;
  transcript: string;
  provenSellingPoints: string;
  functionTags: string[];
  onScreenText: string[];
}

export interface ComparisonBlock {
  id: string;
  segmentIndex: number;
  label: string;
  stage: ComparisonStage;
  functionTags: string[];
  startSec: number;
  endSec: number;
  durationSec: number;
  coveredSec: number;
  shots: ComparisonBlockShot[];
}

export interface ComparisonStageStat {
  stage: ComparisonStage;
  label: string;
  durationSec: number;
  ratio: number;
  blockCount: number;
}

export interface ComparisonStats {
  totalDurationSec: number;
  shotCount: number;
  blockCount: number;
  coveredSec: number;
  coverageRatio: number;
  avgBlockDurationSec: number;
  stageStats: ComparisonStageStat[];
}

export interface ComparisonBlockDiff {
  aBlockId: string | null;
  bBlockId: string | null;
  diff: string;
}

export interface ComparisonConclusion {
  summary: string;
  blocksA: ComparisonBlock[];
  blocksB: ComparisonBlock[];
  statsA: ComparisonStats;
  statsB: ComparisonStats;
  differences: ComparisonBlockDiff[];
  learnings: string[];
  suggestions: string[];
}

export interface ComparisonView {
  id: string;
  leftReportId: string;
  rightReportId: string;
  status: 'running' | 'succeeded' | 'failed';
  conclusion: ComparisonConclusion | null;
  model: string;
  /** 两侧源报告自生成对比后是否被修订/改标签（快照 hash 不一致） */
  sourceUpdated: boolean;
  createdAt: string;
  finishedAt: string | null;
}

export interface ComparisonHistoryItem {
  id: string;
  leftReportId: string;
  rightReportId: string;
  leftTitle: string;
  rightTitle: string;
  status: 'running' | 'succeeded' | 'failed';
  model: string;
  errorMessage: string;
  createdAt: string;
  finishedAt: string | null;
}

export interface RemakeItemView {
  creativeItemId: string;
  title: string;
  durationSec: number;
  sourceLabel: string;
  productName: string;
  competitorName: string;
  addedAt: string;
  hasReport: boolean;
  reportId: string | null;
  coverSeed: string;
  coverUrl?: string;
}

export interface ScriptBrief {
  productName: string;
  sellingPoints: string;
  audience: string;
  extra: string;
  durationSec: number;
  /** 复刻的连续镜头序号（1 起、升序）；兼容旧脚本 */
  shotIndices?: number[];
  /** 复刻镜头的稳定编号（优先于序号） */
  shotIds?: string[];
  insightNotes?: string[];
}

export interface ScriptShotDialogue {
  speaker: string;
  text: string;
}

export interface ScriptShot {
  index: number;
  durationSec: number;
  voiceover: string;
  visualPrompt: string;
  /** 本镜主说话人（男声 / 女声 / 带编号标签），多说话人时由 dialogue 逐句给出 */
  speaker?: string;
  /** 逐句台词及说话人（由拆解报告 ASR 说话人 + 声线估计承接） */
  dialogue?: ScriptShotDialogue[];
}

export interface ScriptReferenceSlot {
  index: number;
  role: string;
  note: string;
}

export interface ScriptBody {
  title: string;
  summary: string;
  shots: ScriptShot[];
  videoPrompt?: string;
  referenceSlots?: ScriptReferenceSlot[];
  /** 生成或保存后仍未通过的硬性校验项（服务端重算，只读展示） */
  qualityIssues?: string[];
}

export type ScriptStatus = 'queued' | 'running' | 'succeeded' | 'failed';

export interface ScriptDraft {
  id: string;
  reportId: string;
  itemId: string;
  brief: ScriptBrief;
  script: ScriptBody;
  model: string;
  status: ScriptStatus;
  errorMessage?: string;
  finishedAt?: string | null;
  updatedAt: string;
  /** 已封装的模板草稿 key（空 = 还没封装过） */
  templateKey?: string;
  /** 去 AI 工作台修改模板的链接（后端用全局 AI 工作台地址拼；未配置地址为空串） */
  templateEditUrl?: string;
  templateName?: string;
  /** 报告镜头已重拆/结构变化，旧选择失效，需要重新选择镜头 */
  selectionStale?: boolean;
  selectionError?: string;
}

/** 复刻脚本封装为模板草稿的入参 */
export interface ScriptPackageInput {
  name?: string;
  key?: string;
  model?: string;
  durationSec?: number;
  aspectRatio?: string;
  resolution?: string;
  /** {参考图序号: [资产库标签 id…]}，序号字符串 1 起 */
  slotTagIds?: Record<string, string[]>;
}

export interface ScriptTaskShot {
  index: number;
  startSec: number;
  endSec: number;
  durationSec: number;
  transcript: string;
  keyframeUrl?: string;
}

/** 翻拍任务列表的一行：脚本草稿 + 参考视频标题 + 所选镜头摘要。 */
export interface ScriptTask extends ScriptDraft {
  itemTitle: string;
  /** 参考视频的签名播放地址：悬停镜头缩略图时播放对应片段 */
  videoUrl?: string;
  shots: ScriptTaskShot[];
}

export interface CaptureRequestCreated {
  requestId: string;
  status: string;
  expiresAt: string;
}

export interface CaptureRequestView {
  requestId: string;
  name: string;
  browser: string;
  fingerprint: string;
  status: 'pending' | 'approved' | 'revoked' | 'expired' | string;
  expiresAt: string | null;
  createdAt?: string | null;
}

export interface CaptureDeviceView {
  id: string;
  name: string;
  browser: string;
  fingerprint: string;
  status: 'approved' | 'revoked' | string;
  approvedAt: string | null;
  lastUsedAt: string | null;
  createdAt?: string | null;
}

export type YoumiStatus = 'connected' | 'expired' | 'disabled' | 'starting';
export type YoumiSearchMode = 'competitor' | 'keyword';

export interface YoumiSearchResult {
  externalId: string;
  title: string;
  durationSec: number;
  authorName: string;
  platform: string;
  coverSeed: string;
  metrics: string;
  sourceUrl: string;
  coverUrl?: string;
  imported: boolean;
}

export interface YoumiSearchResponse {
  items: YoumiSearchResult[];
  hasMore: boolean;
  page: number;
  mode: YoumiSearchMode;
}

export interface YoumiImportResult {
  externalId: string;
  status: 'importing' | 'already' | 'failed';
  itemId?: string;
}

export interface StudioPrefill {
  prompt: string;
  title: string;
  durationSec: number;
  aspectRatio: '9:16' | '16:9' | '1:1';
  sourceReportId: string;
  scriptDraftId: string;
  referenceSlots?: ScriptReferenceSlot[];
}

export interface LanAddress {
  url: string;
  candidates: string[];
}

export interface ReportTagUpdateInput {
  videoTags?: { groupId: string; tagIds: string[] }[];
  shotFunctionTags?: { shotIndex: number; tagIds: string[] }[];
  segmentTags?: { segmentIndex: number; tagId: string | null }[];
}

export interface InsightStageCount {
  stage: 'opening' | 'middle' | 'ending' | 'unmarked';
  label: string;
  count: number;
}

export interface InsightSegmentCount {
  tagId: string | null;
  label: string;
  stage: 'opening' | 'middle' | 'ending' | 'unmarked' | null;
  count: number;
}

export interface InsightTagCount {
  tagId: string;
  name: string;
  count: number;
}

export interface InsightTagGroupCount {
  groupId: string;
  groupName: string;
  tags: InsightTagCount[];
}

export interface InsightStructure {
  formula: string;
  count: number;
  titles: string[];
}

export interface InsightVideo {
  itemId: string;
  reportId: string;
  title: string;
  durationSec: number;
}

export interface InsightStats {
  totalVideos: number;
  totalShots: number;
  totalSegments: number;
  stageCounts: InsightStageCount[];
  segments: InsightSegmentCount[];
  videoTags: InsightTagGroupCount[];
  functionTags: InsightTagCount[];
  structures: InsightStructure[];
  videos: InsightVideo[];
}

export interface InsightPattern {
  title: string;
  detail: string;
  evidence: string[];
}

export interface InsightSummary {
  summary: string;
  patterns: InsightPattern[];
  learnings: string[];
  model: string;
  createdAt: string;
}

export interface InsightOverview {
  stats: InsightStats;
  summary: InsightSummary | null;
  fingerprint: string;
}

export interface InsightFilter {
  productId?: string;
  competitorId?: string;
  ownershipKind?: OwnershipKind;
}

export interface AgentCiteCard {
  key: string;
  marker: string;
  reportId: string;
  itemId: string;
  title: string;
  ownershipKind: string;
  fromShot: number | null;
  toShot: number | null;
  startSec: number;
  endSec: number;
  transcript: string;
  provenSellingPoints: string;
  onScreenText: string;
  reason: string;
}

export interface AgentStep {
  name: string;
  label: string;
  argsBrief: string;
  state: string;
}

export interface AgentUsage {
  promptTokens: number;
  completionTokens: number;
  totalTokens: number;
}

export interface AgentMessage {
  id: string;
  threadId: string;
  turnIndex: number;
  question: string;
  answer: string;
  status: 'running' | 'succeeded' | 'failed';
  errorMessage: string;
  model: string;
  cards: AgentCiteCard[];
  badCites: string[];
  warnings: string[];
  steps: AgentStep[];
  llmCalls: number;
  usage: AgentUsage;
  durationMs: number;
  createdAt: string;
  finishedAt: string | null;
}

export interface AgentThreadSummary {
  id: string;
  title: string;
  scopeProductId: string;
  scopeCompetitorId: string;
  scopeOwnershipKind: string;
  /** 勾选的具体素材范围（1–30 条）；非空表示按勾选范围对话 */
  scopeItemIds?: string[];
  turnCount: number;
  running: boolean;
  createdAt: string;
  updatedAt: string;
}

export interface AgentThread {
  id: string;
  title: string;
  scopeProductId: string;
  scopeCompetitorId: string;
  scopeOwnershipKind: string;
  scopeItemIds?: string[];
  createdAt: string;
  updatedAt: string;
  messages: AgentMessage[];
}

export interface AgentInsight {
  id: string;
  threadId: string;
  messageId: string;
  title: string;
  content: string;
  cards: AgentCiteCard[];
  scopeProductId: string;
  scopeCompetitorId: string;
  scopeOwnershipKind: string;
  scopeItemIds?: string[];
  model: string;
  createdAt: string;
}

export interface TeardownJob {
  id: string;
  itemId: string;
  kind: 'analyze' | 'download' | string;
  batchId?: string;
  videoId?: string;
  title: string;
  status: 'queued' | 'running' | 'failed' | string;
  stage: string;
  progressPct: number;
  shotsDone: number;
  shotsTotal: number;
  errorMessage: string;
  templateId?: string;
  templateName?: string;
  createdAt: string;
  updatedAt: string;
  finishedAt?: string | null;
}

export interface TeardownJobList {
  items: TeardownJob[];
  counts: Record<string, number>;
}

export interface YytBatchTeardownItemResult {
  videoId: string;
  itemId: string;
  /** created / retried / skipped / failed */
  status: string;
  message: string;
}

export interface YytBatchTeardownResult {
  created: number;
  retried: number;
  skipped: number;
  failed: number;
  items: YytBatchTeardownItemResult[];
}


export interface ShareLinkView {
  id: string;
  label: string;
  scopeType: 'all' | 'items' | string;
  itemIds: string[];
  writable: boolean;
  expiresAt: string | null;
  revokedAt: string | null;
  expired: boolean;
  lastUsedAt: string | null;
  useCount: number;
  createdAt: string;
  /** 仅创建时返回一次 */
  token?: string;
  accessUrl?: string;
}

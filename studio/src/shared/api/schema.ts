/**
 * 后端接口类型（自动生成，请勿手工编辑）。
 *
 * 重新生成：`cd api && .venv/Scripts/python -m cli export-openapi`
 *
 * 用法：
 *   import type { ApiResponse, Page, TaskOut, EndpointData } from '@/shared/api/schema';
 *   const task = await api.get<TaskOut>(`/tasks/${id}`);   // 已自动解包 data
 */

/* eslint-disable */

/** 统一响应封套：所有接口都返回这个形状 */
export interface ApiResponse<T = unknown> {
  /** 0 表示成功，其余为业务错误码（见 docs/API.md 的错误码总表） */
  code: number;
  message: string;
  /** 成功时是业务数据；`null` 表示该操作没有返回体（如删除）。 */
  data: T | null;
}

/** 分页封套 */
export interface Page<T> {
  items: T[];
  total: number;
  page: number;
  pageSize: number;
}

/* ------------------------------ 枚举 ------------------------------ */

/** 取值：9:16, 16:9, 1:1 */
export type AspectRatio = "9:16" | "16:9" | "1:1";
export const AspectRatio_VALUES = ["9:16", "16:9", "1:1"] as const;

/** 取值：-createdAt, createdAt, name, -sizeBytes */
export type AssetSort = "-createdAt" | "createdAt" | "name" | "-sizeBytes";
export const AssetSort_VALUES = ["-createdAt", "createdAt", "name", "-sizeBytes"] as const;

/** 取值：addTag, removeTag, rename, delete, restore, approveDraft, rejectDraft, requestShare, requestRevoke */
export type BulkAction = "addTag" | "removeTag" | "rename" | "delete" | "restore" | "approveDraft" | "rejectDraft" | "requestShare" | "requestRevoke";
export const BulkAction_VALUES = ["addTag", "removeTag", "rename", "delete", "restore", "approveDraft", "rejectDraft", "requestShare", "requestRevoke"] as const;

/** 取值：video, image, audio */
export type Capability = "video" | "image" | "audio";
export const Capability_VALUES = ["video", "image", "audio"] as const;

/** 取值：tasks, audit_events */
export type ExportSource = "tasks" | "audit_events";
export const ExportSource_VALUES = ["tasks", "audit_events"] as const;

/** 取值：video, image */
export type GenerationKind = "video" | "image";
export const GenerationKind_VALUES = ["video", "image"] as const;

/** 取值：video, audio, image, text, pack */
export type LibraryAssetKind = "video" | "audio" | "image" | "text" | "pack";
export const LibraryAssetKind_VALUES = ["video", "audio", "image", "text", "pack"] as const;

/** 取值：upload, generated, template_source, imported, mixcut */
export type LibraryAssetOrigin = "upload" | "generated" | "template_source" | "imported" | "mixcut";
export const LibraryAssetOrigin_VALUES = ["upload", "generated", "template_source", "imported", "mixcut"] as const;

/** 取值：draft, active, trash */
export type LibraryAssetState = "draft" | "active" | "trash";
export const LibraryAssetState_VALUES = ["draft", "active", "trash"] as const;

/** 取值：all, personal, group, team */
export type LibraryTab = "all" | "personal" | "group" | "team";
export const LibraryTab_VALUES = ["all", "personal", "group", "team"] as const;

/** 取值：personal, group, team */
export type LibraryVisibility = "personal" | "group" | "team";
export const LibraryVisibility_VALUES = ["personal", "group", "team"] as const;

/** 取值：share, revoke */
export type ShareAction = "share" | "revoke";
export const ShareAction_VALUES = ["share", "revoke"] as const;

/** 取值：group, team */
export type ShareTarget = "group" | "team";
export const ShareTarget_VALUES = ["group", "team"] as const;

/** 取值：updatedAt, firstPublishedAt */
export type SpecDateField = "updatedAt" | "firstPublishedAt";
export const SpecDateField_VALUES = ["updatedAt", "firstPublishedAt"] as const;

/** 取值：-updatedAt, updatedAt, -firstPublishedAt, firstPublishedAt */
export type SpecSort = "-updatedAt" | "updatedAt" | "-firstPublishedAt" | "firstPublishedAt";
export const SpecSort_VALUES = ["-updatedAt", "updatedAt", "-firstPublishedAt", "firstPublishedAt"] as const;

/** 取值：mine, team, all */
export type TaskScope = "mine" | "team" | "all";
export const TaskScope_VALUES = ["mine", "team", "all"] as const;

/** 取值：createdAt_desc, createdAt_asc, title_asc */
export type TaskSort = "createdAt_desc" | "createdAt_asc" | "title_asc";
export const TaskSort_VALUES = ["createdAt_desc", "createdAt_asc", "title_asc"] as const;

/** 取值：queued, running, completed, failed, cancelled */
export type TaskStatus = "queued" | "running" | "completed" | "failed" | "cancelled";
export const TaskStatus_VALUES = ["queued", "running", "completed", "failed", "cancelled"] as const;

/** 取值：all, queued, running, completed, failed, cancelled */
export type TaskStatusFilter = "all" | "queued" | "running" | "completed" | "failed" | "cancelled";
export const TaskStatusFilter_VALUES = ["all", "queued", "running", "completed", "failed", "cancelled"] as const;

/** 取值：image, audio, video, text */
export type UploadKind = "image" | "audio" | "video" | "text";
export const UploadKind_VALUES = ["image", "audio", "video", "text"] as const;

/** 取值：model, kind, owner, status, template */
export type UsageDimension = "model" | "kind" | "owner" | "status" | "template";
export const UsageDimension_VALUES = ["model", "kind", "owner", "status", "template"] as const;

/** 取值：day, week */
export type UsageGranularity = "day" | "week";
export const UsageGranularity_VALUES = ["day", "week"] as const;

/** 取值：mine, all */
export type UsageScope = "mine" | "all";
export const UsageScope_VALUES = ["mine", "all"] as const;

/* ------------------------------ 模型 ------------------------------ */

/** AccountOut */
export interface AccountOut {
  id: string;
  name: string;
}

/** AccountsOut */
export interface AccountsOut {
  items?: AccountOut[];
  total?: number;
  page?: number;
  pageSize?: number;
}

/** AnalyticsAxisOut */
export interface AnalyticsAxisOut {
  key: string;
  label: string;
}

/** AnalyticsDetailOut */
export interface AnalyticsDetailOut {
  startDate: string;
  endDate: string;
  page?: number;
  pageSize?: number;
  total?: number;
  items?: AnalyticsDetailRowOut[];
}

/** AnalyticsDetailRowOut */
export interface AnalyticsDetailRowOut {
  statDate: string;
  videoId: string;
  videoName: string;
  coverPath?: string;
  videoPath?: string;
  linkUrl?: string;
  teamName?: string;
  groupName?: string;
  authorName?: string;
  cate1?: string;
  cate2?: string;
  cate3?: string;
  tags?: AnalyticsTagOut[];
  launchStatusText?: string;
  materialIds?: string[];
  videoCached?: boolean;
  coverCached?: boolean;
  teardownItemId?: string;
  teardownReportId?: string;
  teardownReportStatus?: string;
  metrics?: Record<string, number | null>;
}

/** AnalyticsFacetsOut */
export interface AnalyticsFacetsOut {
  teams?: AnalyticsAxisOut[];
  groups?: AnalyticsAxisOut[];
  authors?: AnalyticsAxisOut[];
  cate1?: string[];
  cate2?: string[];
  cate3?: string[];
  statuses?: string[];
  tags?: AnalyticsTagOut[];
  dataStartDate?: string | null;
  dataEndDate?: string | null;
}

/** AnalyticsPivotCellOut */
export interface AnalyticsPivotCellOut {
  columnKey: string;
  metrics?: Record<string, number | null>;
}

/** AnalyticsPivotOut */
export interface AnalyticsPivotOut {
  startDate: string;
  endDate: string;
  rowDim: string;
  colDim?: string;
  metrics?: string[];
  columns?: AnalyticsAxisOut[];
  rows?: AnalyticsPivotRowOut[];
  grandTotal?: Record<string, number | null>;
  columnTotals?: AnalyticsPivotCellOut[];
  hasData?: boolean;
}

/** AnalyticsPivotRowOut */
export interface AnalyticsPivotRowOut {
  key: string;
  label: string;
  metrics?: Record<string, number | null>;
  cells?: AnalyticsPivotCellOut[];
}

/** AnalyticsTagOut */
export interface AnalyticsTagOut {
  id: string;
  name: string;
  groupId?: string;
  groupName?: string;
}

/** AnalyticsTrendPointOut */
export interface AnalyticsTrendPointOut {
  statDate: string;
  metrics?: Record<string, number | null>;
}

/** AnalyticsVideoTrendOut */
export interface AnalyticsVideoTrendOut {
  videoId: string;
  startDate: string;
  endDate: string;
  points?: AnalyticsTrendPointOut[];
}

/** AsrChainIn */
export interface AsrChainIn {
  providers?: string[];
}

/** AsrFallbackOut */
export interface AsrFallbackOut {
  at: string;
  provider: string;
  error: string;
}

/** 一个通用 HTTP 转写供应商的全部配置（不含名字与密钥）。 */
export interface AsrHttpConfigIn {
  model?: string;
  mode?: string;
  url?: string;
  method?: string;
  headers?: Record<string, string>;
  authHeader?: string;
  authPrefix?: string;
  contentType?: string;
  bodyTemplate?: string;
  formFields?: Record<string, string>;
  fileField?: string;
  language?: string;
  timeoutSec?: number;
  maxDurationSec?: number;
  maxBytes?: number;
  textPath?: string;
  segmentsPath?: string;
  segmentText?: string;
  segmentStart?: string;
  segmentEnd?: string;
  timeUnit?: string;
  languagePath?: string;
  taskIdPath?: string;
  pollUrl?: string;
  pollMethod?: string;
  pollHeaders?: Record<string, string>;
  statusPath?: string;
  successValues?: string[];
  failureValues?: string[];
  resultUrlPath?: string;
  pollIntervalSec?: number;
  pollTimeoutSec?: number;
}

/** AsrLocalStatusOut */
export interface AsrLocalStatusOut {
  available: boolean;
  reason?: string;
  model?: string;
  modelVersion?: string;
  language?: string;
}

/** AsrProviderOut */
export interface AsrProviderOut {
  name: string;
  /** environment = 进程环境变量；database = 配置库；default = 默认值 */
  source?: string;
  config?: AsrHttpConfigIn | null;
  configError?: string;
  available?: boolean;
  reason?: string;
  model?: string;
  modelVersion?: string;
  language?: string;
  apiKeyConfigured?: boolean;
  apiKeyMasked?: string;
  apiKeyFingerprint?: string;
}

/** AsrProviderSaveIn */
export interface AsrProviderSaveIn {
  name: string;
  apiKey?: string;
  config: AsrHttpConfigIn;
}

/** AsrProvidersOut */
export interface AsrProvidersOut {
  providers?: AsrProviderOut[];
  chain?: string[];
  chainError?: string;
  status: AsrStatusOut;
  local: AsrLocalStatusOut;
  recentFallbacks?: AsrFallbackOut[];
}

/** AsrStatusOut */
export interface AsrStatusOut {
  provider?: string;
  available?: boolean;
  reason?: string;
  model?: string;
  modelVersion?: string;
  language?: string;
  chain?: string[];
}

/** 改名 / 换标签。**不含可见性**：共享必须走申请单，否则审批就没有意义了。 */
export interface AssetPatchIn {
  name?: string | null;
  tagIds?: string[] | null;
  expectedVersion?: number | null;
}

/** BatchClassificationIn */
export interface BatchClassificationIn {
  items: BatchClassificationItemIn[];
  productId?: string | null;
  ownershipKind?: string;
  competitorId?: string | null;
}

/** BatchClassificationItemIn */
export interface BatchClassificationItemIn {
  itemId: string;
  revision: number;
}

/** BatchClassificationOut */
export interface BatchClassificationOut {
  updated?: number;
}

/** 批量写。**逐条判定、逐条提交**：一批里 3 条已共享就返回 7 成功 + 3 条明细。 */
export interface BulkIn {
  ids: string[];
  action: BulkAction;
  payload?: Record<string, unknown>;
  expectedVersions?: Record<string, number>;
}

/** BulkItemResult */
export interface BulkItemResult {
  id: string;
  ok: boolean;
  errorCode?: number;
  message?: string;
  details?: Record<string, unknown> | null;
}

/** BulkOut */
export interface BulkOut {
  succeeded?: number;
  failed?: number;
  results?: BulkItemResult[];
}

/** CardSubmissionCountsOut */
export interface CardSubmissionCountsOut {
  total?: number;
  pendingSubmit?: number;
  submitted?: number;
  approved?: number;
  rejected?: number;
}

/** CardSubmissionCreateIn */
export interface CardSubmissionCreateIn {
  versionId: string;
  platform: string;
  account?: string;
}

/** CardSubmissionListOut */
export interface CardSubmissionListOut {
  items?: CardSubmissionOut[];
  total?: number;
  page?: number;
  pageSize?: number;
  counts?: CardSubmissionCountsOut;
}

/** CardSubmissionOut */
export interface CardSubmissionOut {
  id: string;
  code: string;
  scriptId: string;
  scriptTitle?: string;
  versionId: string;
  versionNo?: number;
  platform?: string;
  account?: string;
  precheckId?: string;
  status?: string;
  submittedBy?: string;
  submittedByName?: string;
  submittedAt?: string | null;
  resultBy?: string;
  resultByName?: string;
  resultAt?: string | null;
  rejectText?: string;
  rejectAttachments?: string[];
  createdAt: string;
  updatedAt: string;
}

/** CardSubmissionResultIn */
export interface CardSubmissionResultIn {
  result: "approved" | "rejected";
  rejectText?: string;
  rejectAttachments?: string[];
}

/** ClassificationIn */
export interface ClassificationIn {
  productId?: string | null;
  ownershipKind?: string;
  competitorId?: string | null;
  revision?: number | null;
}

/** ComparisonBlockDiffOut */
export interface ComparisonBlockDiffOut {
  aBlockId?: string | null;
  bBlockId?: string | null;
  diff?: string;
}

/** ComparisonBlockOut */
export interface ComparisonBlockOut {
  id: string;
  segmentIndex?: number;
  label?: string;
  stage?: "opening" | "middle" | "ending" | "unmarked";
  functionTags?: string[];
  startSec?: number;
  endSec?: number;
  durationSec?: number;
  coveredSec?: number;
  shots?: ComparisonBlockShotOut[];
}

/** ComparisonBlockShotOut */
export interface ComparisonBlockShotOut {
  index?: number;
  startSec?: number;
  endSec?: number;
  transcript?: string;
  provenSellingPoints?: string;
  functionTags?: string[];
  onScreenText?: string[];
}

/** ComparisonConclusionOut */
export interface ComparisonConclusionOut {
  summary?: string;
  blocksA?: ComparisonBlockOut[];
  blocksB?: ComparisonBlockOut[];
  statsA?: ComparisonStatsOut;
  statsB?: ComparisonStatsOut;
  differences?: ComparisonBlockDiffOut[];
  learnings?: string[];
  suggestions?: string[];
}

/** ComparisonStageStatOut */
export interface ComparisonStageStatOut {
  stage: "opening" | "middle" | "ending" | "unmarked";
  label?: string;
  durationSec?: number;
  ratio?: number;
  blockCount?: number;
}

/** ComparisonStatsOut */
export interface ComparisonStatsOut {
  totalDurationSec?: number;
  shotCount?: number;
  blockCount?: number;
  coveredSec?: number;
  coverageRatio?: number;
  avgBlockDurationSec?: number;
  stageStats?: ComparisonStageStatOut[];
}

/** 哪几张素材拿到了哪个编号 —— 只给前端画角标，不参与提交。 */
export interface CompiledSlotOut {
  key: string;
  tokens?: string[];
  assetIds?: string[];
}

/** ComplianceCheckIn */
export interface ComplianceCheckIn {
  versionId?: string;
  title?: string;
  segments?: PrecheckSegmentIn[] | null;
  text?: string;
  persist?: boolean;
}

/** ComplianceCheckListOut */
export interface ComplianceCheckListOut {
  items?: ComplianceCheckSummaryOut[];
  total?: number;
}

/** ComplianceCheckOut */
export interface ComplianceCheckOut {
  id?: string;
  scriptId?: string;
  versionId?: string;
  trigger?: string;
  passed?: boolean;
  high?: number;
  medium?: number;
  low?: number;
  ruleCount?: number;
  hits?: ComplianceHitOut[];
  createdBy?: string;
  createdAt: string;
}

/** ComplianceCheckSummaryOut */
export interface ComplianceCheckSummaryOut {
  id: string;
  scriptId?: string;
  versionId?: string;
  trigger?: string;
  passed?: boolean;
  high?: number;
  medium?: number;
  low?: number;
  ruleCount?: number;
  createdBy?: string;
  createdAt: string;
}

/** ComplianceHitOut */
export interface ComplianceHitOut {
  id?: string;
  ruleId?: string;
  ruleCode?: string;
  violationType?: string;
  riskLevel?: string;
  segmentKey?: string;
  field?: string;
  matchedText?: string;
  quote?: string;
  suggestion?: string;
  status?: string;
}

/** ComplianceRuleImportOut */
export interface ComplianceRuleImportOut {
  created?: number;
  codes?: string[];
}

/** ComplianceRuleIn */
export interface ComplianceRuleIn {
  violationType: string;
  riskLevel?: "high" | "medium" | "low";
  matchType?: "literal" | "variant" | "regex";
  terms: string[];
  fieldScope?: ("voiceover" | "subtitle" | "title" | "visual_prompt")[];
  platforms?: string[];
  industries?: string[];
  basisCase?: string;
  safeReplacement?: string;
  effectiveFrom?: string | null;
  effectiveTo?: string | null;
  status?: "active" | "inactive";
  sourceChannel?: string;
  sourceRef?: string;
}

/** ComplianceRuleListOut */
export interface ComplianceRuleListOut {
  items?: ComplianceRuleOut[];
  total?: number;
  page?: number;
  pageSize?: number;
  summary?: ComplianceRuleSummaryOut;
}

/** ComplianceRuleOut */
export interface ComplianceRuleOut {
  id: string;
  code: string;
  violationType?: string;
  riskLevel?: string;
  matchType?: string;
  terms?: string[];
  fieldScope?: string[];
  platforms?: string[];
  industries?: string[];
  basisCase?: string;
  safeReplacement?: string;
  effectiveFrom?: string | null;
  effectiveTo?: string | null;
  status?: string;
  sourceChannel?: string;
  sourceRef?: string;
  historyHits?: number;
  maintainerId?: string;
  createdAt: string;
  updatedAt: string;
}

/** ComplianceRuleSummaryOut */
export interface ComplianceRuleSummaryOut {
  total?: number;
  active?: number;
  high?: number;
  visual?: number;
}

/** ComplianceRuleUpdateIn */
export interface ComplianceRuleUpdateIn {
  violationType?: string | null;
  riskLevel?: "high" | "medium" | "low" | null;
  matchType?: "literal" | "variant" | "regex" | null;
  terms?: string[] | null;
  fieldScope?: ("voiceover" | "subtitle" | "title" | "visual_prompt")[] | null;
  platforms?: string[] | null;
  industries?: string[] | null;
  basisCase?: string | null;
  safeReplacement?: string | null;
  effectiveFrom?: string | null;
  effectiveTo?: string | null;
  status?: "active" | "inactive" | null;
}

/** select 项的一个互斥选项。 */
export interface ConfigChoiceOut {
  value: string;
  label: string;
}

/** 一项可编辑配置。密钥的 `value` 恒为空串，只有指纹，不回显明文。 */
export interface ConfigItemOut {
  key: string;
  label: string;
  group: string;
  secret: boolean;
  value?: string;
  configured?: boolean;
  fingerprint?: string;
  masked?: string;
  /** environment = 进程环境变量；database = 配置库；default = 默认值 */
  source?: string;
  editable?: boolean;
  hint?: string;
  required?: boolean;
  inputType?: string;
  choices?: ConfigChoiceOut[];
  default?: string;
  minimum?: number | null;
  maximum?: number | null;
  /** value 不可用时的解释（如环境变量值非法，运行时按默认值生效）；空串表示无需说明 */
  warning?: string;
}

/** ConfigListOut */
export interface ConfigListOut {
  items?: ConfigItemOut[];
  envFile?: string;
  groups?: string[];
}

/** ConfigUpdateIn */
export interface ConfigUpdateIn {
  values?: Record<string, string>;
}

/** ConfigUpdateOut */
export interface ConfigUpdateOut {
  updated?: string[];
  unchanged?: string[];
  skipped?: string[];
}

/** ContentScriptAssignIn */
export interface ContentScriptAssignIn {
  mode?: "" | "aigc" | "live" | "edit" | "existing";
  assigneeId?: string | null;
}

/** ContentScriptAssignOut */
export interface ContentScriptAssignOut {
  mode?: string;
  assigneeId?: string | null;
}

/** 对标出处：拆解报告的段落 / 镜头 + 时间码 + 原话摘录。 */
export interface ContentScriptBenchmarkIn {
  reportId?: string;
  itemId?: string;
  segmentIndex?: number;
  shotId?: string;
  label?: string;
  itemTitle?: string;
  startSec?: number;
  endSec?: number;
  excerpt?: string;
}

/** ContentScriptBenchmarkOut */
export interface ContentScriptBenchmarkOut {
  reportId?: string;
  itemId?: string;
  segmentIndex?: number;
  shotId?: string;
  label?: string;
  itemTitle?: string;
  startSec?: number;
  endSec?: number;
  excerpt?: string;
}

/** ContentScriptCreateIn */
export interface ContentScriptCreateIn {
  title: string;
  category?: string;
  segments?: ContentScriptSegmentIn[];
  references?: ContentScriptBenchmarkIn[];
  sourceRefs?: ContentScriptSourceRefIn[];
}

/** ContentScriptDetailOut */
export interface ContentScriptDetailOut {
  id: string;
  title: string;
  category?: string;
  ownerId?: string;
  ownerName?: string;
  frameworkCode?: string;
  currentVersionId?: string;
  currentVersionNo?: number;
  status?: string;
  createdAt: string;
  updatedAt: string;
  versions?: ContentScriptVersionMetaOut[];
  currentVersion?: ContentScriptVersionOut | null;
}

/** ContentScriptListOut */
export interface ContentScriptListOut {
  items?: ContentScriptOut[];
  total?: number;
  page?: number;
  pageSize?: number;
}

/** ContentScriptOut */
export interface ContentScriptOut {
  id: string;
  title: string;
  category?: string;
  ownerId?: string;
  ownerName?: string;
  frameworkCode?: string;
  currentVersionId?: string;
  currentVersionNo?: number;
  status?: string;
  createdAt: string;
  updatedAt: string;
}

/** ContentScriptSegmentIn */
export interface ContentScriptSegmentIn {
  key: "A" | "B" | "C" | "D";
  benchmark?: ContentScriptBenchmarkIn[];
  content?: string;
  visual?: string;
  subtitle?: string;
  assign?: ContentScriptAssignIn;
}

/** ContentScriptSegmentOut */
export interface ContentScriptSegmentOut {
  key: string;
  benchmark?: ContentScriptBenchmarkOut[];
  content?: string;
  visual?: string;
  subtitle?: string;
  assign?: ContentScriptAssignOut;
}

/** ContentScriptSourceRefIn */
export interface ContentScriptSourceRefIn {
  kind: "F" | "D" | "V" | "N" | "E";
  id?: string;
  note?: string;
}

/** ContentScriptSourceRefOut */
export interface ContentScriptSourceRefOut {
  kind: string;
  id?: string;
  note?: string;
}

/** ContentScriptVersionCreateIn */
export interface ContentScriptVersionCreateIn {
  segments?: ContentScriptSegmentIn[];
  references?: ContentScriptBenchmarkIn[];
  sourceRefs?: ContentScriptSourceRefIn[];
}

/** ContentScriptVersionMetaOut */
export interface ContentScriptVersionMetaOut {
  id: string;
  versionNo: number;
  createdBy?: string;
  createdAt: string;
}

/** ContentScriptVersionOut */
export interface ContentScriptVersionOut {
  id: string;
  scriptId: string;
  versionNo: number;
  segments?: ContentScriptSegmentOut[];
  references?: ContentScriptBenchmarkOut[];
  sourceRefs?: ContentScriptSourceRefOut[];
  createdBy?: string;
  createdAt: string;
}

/** CreateExportIn */
export interface CreateExportIn {
  /** 数据源，见 enums.ExportSource */
  dataSource: ExportSource;
  /** 筛选条件；不填表示该源的全量 */
  params?: ExportParams;
}

/** CreateReportIn */
export interface CreateReportIn {
  templateId?: string | null;
}

/** 创建任务入参。

`model` / `durationSec` 不设默认值：合法取值来自模型目录（`GET /models`），
由 service 按供应商声明的 `paramSchema` 校验，写死默认值会在换模型时变成错值。
两者都可以不传：不传模型取该能力的默认模型，不传时长取模型 schema 的默认档位。 */
export interface CreateTaskIn {
  /** 画面描述 */
  prompt: string;
  /** 不传则截取 prompt */
  title?: string | null;
  /** 客户端为**一次提交意图**生成的幂等键（8~64 位字母/数字/下划线/连字符）。同键同内容重试返回原任务、不重复提交供应商；同键不同内容 409。不同键可以并发提交，不受“等上一条完成”限制 */
  idempotencyKey?: string | null;
  /** 模型 id 或名称，缺省取默认模型 */
  model?: string | null;
  /** 视频时长（秒），缺省取模型的默认档位 */
  durationSec?: number | null;
  /** 画幅比例，缺省 9:16 竖屏 */
  aspectRatio?: AspectRatio;
  /** 参考素材的资产库 v2 资产 id，最多 20 个，**顺序即提交顺序**。受理时校验：必须存在、当前账号能读、不在回收站 / 草稿里，且是 `image` / `video` / `audio` 之一（能否收图、收几张由模型的 `maxReferences` 决定）。传 id 而不是 URL：取件链接是私签的，供应商取不到 */
  referenceLibraryIds?: string[];
  /** 模板帧替换选中的候选帧 id（`template_frame_candidates.id`），按帧槽顺序最多 3 个。受理时校验：候选属于当前账号与请求的模板版本、生成成功、批次未过期未丢弃；候选字节会复制到任务自有快照，批次过期/清理不影响已受理任务。不传时行为与旧请求完全一致 */
  frameReferenceIds?: string[];
  /** 要拼进提示词的文本资产 id，按顺序对应 `{{Text 1}}` / `{{Text 2}}`…；提交时按当时版本冻结正文，之后编辑资产不影响本次生成与重试。只接受当前账号可读、在库的 text 类型资产，最多 8 份 */
  textLibraryIds?: string[];
  /** 风格预设标识，留空为不套风格。**只在模型声明了 `stylePreset` 参数时可用**，取值须在它的 options 内；未声明的模型传非空值直接 400 */
  stylePreset?: string | null;
  /** 计费模式：`free` 免费队列 / `credits` 积分加速。**只在模型声明了 `billingMode` 参数时可用**（当前只有 LibTV 两条队列），取值须在它的 options 内；未声明的模型传非空值直接 400 */
  billingMode?: string | null;
  /** 模型声明的**其余**参数，键与 `GET /models` 返回的 `paramSchema` 一致（如 `quality` / `seed`）。未声明的键会被 400 拒绝 —— 打错字被静默忽略的话，用户改的那个值从来没生效过，页面看起来却一切正常。顶层那几个键（`durationSec` / `aspectRatio` / `stylePreset` / `billingMode`）走各自的字段，不进这里 */
  params?: Record<string, unknown>;
  /** 模板库提交时带上的模板身份（`TemplateSpec.spec_key`），用于使用次数统计。直接建任务不传。只做计数，不改变生成内容。 */
  templateKey?: string | null;
  /** 本次使用的模板发布版本号（仅统计） */
  templateVersion?: number | null;
  /** 提交时的模板名快照（仅展示） */
  templateName?: string | null;
}

/** CreativeCompareGroupOut */
export interface CreativeCompareGroupOut {
  key?: string;
  label?: string;
  count?: number;
  avgDuration?: number;
  openings?: CreativeCompareOpeningOut[];
}

/** CreativeCompareOpeningOut */
export interface CreativeCompareOpeningOut {
  label?: string;
  count?: number;
}

/** 当前筛选结果的分组对比统计（不受分页影响；口径同前端 compareGroups）。 */
export interface CreativeCompareOut {
  product?: CreativeCompareGroupOut[];
  ownership?: CreativeCompareGroupOut[];
  competitor?: CreativeCompareGroupOut[];
}

/** 创意库服务端分面计数（口径同前端原 computeFacets：每个分面排除自身筛选）。 */
export interface CreativeFacetsOut {
  total?: number;
  product?: Record<string, number>;
  competitor?: Record<string, number>;
  form?: Record<string, number>;
  technique?: Record<string, number>;
  custom?: Record<string, number>;
}

/** CreativeItemOut */
export interface CreativeItemOut {
  id: string;
  title: string;
  origin?: string;
  sourceLabel?: string;
  sourceUrl?: string;
  keyword?: string;
  platform?: string;
  authorName?: string;
  sourceMeta?: Record<string, string>;
  durationSec?: number;
  shotCount?: number;
  wordCount?: number;
  rhythmAvgSec?: number;
  rhythmLabel?: string;
  coverSeed?: string;
  productId?: string | null;
  ownershipKind?: string;
  competitorId?: string | null;
  competitorName?: string;
  status?: string;
  importStatus?: string;
  importError?: string;
  createdAt: string;
  ownerId?: string;
  ownerName?: string;
  videoUrl?: string;
  playbackStatus?: string;
  coverUrl?: string;
  language?: string;
  translated?: boolean;
  latestReportId?: string | null;
  reportCount?: number;
  latestReportStatus?: "queued" | "running" | "succeeded" | "failed" | null;
  tags?: CreativeTagSummaryOut;
  structureFormula?: string;
  period?: string;
  yytVideoId?: string;
  matchStatus?: string;
  revision?: number;
  openingPattern?: string;
  manualEdited?: boolean;
  cost?: number | null;
  roi?: number | null;
}

/** 创意库分页列表：当前页条目 + 筛选总数 + 归属用户/标签分面计数 + 对比统计。 */
export interface CreativeLibraryPageOut {
  items?: CreativeItemOut[];
  total?: number;
  limit?: number;
  offset?: number;
  scopeTotal?: number;
  facets?: CreativeFacetsOut;
  ownerCounts?: CreativeOwnerCountsOut;
  compare?: CreativeCompareOut;
}

/** CreativeOwnerCountOut */
export interface CreativeOwnerCountOut {
  id: string;
  name?: string;
  count?: number;
}

/** CreativeOwnerCountsOut */
export interface CreativeOwnerCountsOut {
  me?: number;
  all?: number;
  users?: CreativeOwnerCountOut[];
}

/** CreativeTagSummaryOut */
export interface CreativeTagSummaryOut {
  form?: string[];
  technique?: string[];
  custom?: string[];
}

/** DebugTemplateOut */
export interface DebugTemplateOut {
  key: string;
  name: string;
  version: number;
  status: string;
}

/** DeleteImagesIn */
export interface DeleteImagesIn {
  /** 要删除的生图记录 ID 列表 */
  ids: string[];
}

/** 与 `DELETE /tasks` 同一形状：删了几条、哪些被跳过。

跳过的原因是「不存在」或「属于他人且没有 `image:read:all`」——两者对外
不做区分（不向无权限者泄漏「这个 id 存在」），细节只进服务端日志。 */
export interface DeleteImagesOut {
  /** 实际删除的条数 */
  deleted: number;
  /** 被跳过的记录 ID：不存在，或属于他人且没有 `image:read:all` */
  skipped?: string[];
}

/** DeleteTasksIn */
export interface DeleteTasksIn {
  /** 要删除的任务 ID 列表 */
  ids: string[];
}

/** DeleteTasksOut */
export interface DeleteTasksOut {
  /** 实际删除的条数 */
  deleted: number;
  /** 被跳过的任务 ID：不存在，或属于他人且没有 `task:read:all` */
  skipped?: string[];
}

/** DeliverableCreateIn */
export interface DeliverableCreateIn {
  workOrderId: string;
  linkUrl?: string;
  storageKey?: string;
  fileName?: string;
  actualMethod: "mixcut" | "live" | "aigc" | "other";
  durationSec?: number | null;
  note?: string;
}

/** DeliverableDetailOut */
export interface DeliverableDetailOut {
  id: string;
  code: string;
  workOrderId: string;
  workOrderCode?: string;
  scriptId?: string;
  scriptTitle?: string;
  versionId?: string;
  versionNo?: number;
  frameworkCode?: string;
  linkUrl?: string;
  storageKey?: string;
  fileName?: string;
  actualMethod?: string;
  durationSec?: number | null;
  deliveredBy?: string;
  deliveredByName?: string;
  deliveredAt?: string | null;
  note?: string;
  recheckStatus?: string | null;
  createdAt: string;
  updatedAt: string;
  lineage?: DeliverableLineageOut;
}

/** DeliverableLineageOut */
export interface DeliverableLineageOut {
  workOrder?: LineageWorkOrderOut | null;
  reviewOrder?: LineageReviewOut | null;
  submission?: LineageSubmissionOut | null;
  script?: LineageScriptOut | null;
  version?: LineageVersionOut | null;
  references?: ContentScriptBenchmarkOut[];
}

/** DeliverableListOut */
export interface DeliverableListOut {
  items?: DeliverableOut[];
  total?: number;
  page?: number;
  pageSize?: number;
}

/** DeliverableOut */
export interface DeliverableOut {
  id: string;
  code: string;
  workOrderId: string;
  workOrderCode?: string;
  scriptId?: string;
  scriptTitle?: string;
  versionId?: string;
  versionNo?: number;
  frameworkCode?: string;
  linkUrl?: string;
  storageKey?: string;
  fileName?: string;
  actualMethod?: string;
  durationSec?: number | null;
  deliveredBy?: string;
  deliveredByName?: string;
  deliveredAt?: string | null;
  note?: string;
  recheckStatus?: string | null;
  createdAt: string;
  updatedAt: string;
}

/** DeliverableUpdateIn */
export interface DeliverableUpdateIn {
  linkUrl?: string | null;
  storageKey?: string | null;
  fileName?: string | null;
  actualMethod?: "mixcut" | "live" | "aigc" | "other" | null;
  durationSec?: number | null;
  note?: string | null;
}

/** DeliverableUploadOut */
export interface DeliverableUploadOut {
  storageKey: string;
  fileName?: string;
  sizeBytes?: number;
}

/** 发起打包。上限在服务层判：请求最多 200 个 id（封装要展开），
**展开后**的条目数与总字节数才是真正的闸门（100 项 / 2GB）。 */
export interface DownloadIn {
  ids: string[];
}

/** 打包任务。

`skipped` 只在 `POST /downloads` 的响应里非空：它解释的是「你选的这批里
哪几个为什么没进来」，轮询状态时不再重复（前端在发起那一刻就该提示）。
落库只存 id 列表与结果，不存这份解释——省一张明细表，也避免它变成第二真相源。 */
export interface DownloadJobOut {
  id: string;
  status: string;
  assetCount?: number;
  sizeBytes?: number;
  error?: string;
  downloadUrl?: string | null;
  expiresAt?: string | null;
  createdAt: string;
  finishedAt?: string | null;
  skipped?: DownloadSkip[];
}

/** 没能进包的条目与原因。**不整单失败**：一批 20 个里有 1 个是草稿，
剩下的 19 个仍然该能下。 */
export interface DownloadSkip {
  id: string;
  name?: string;
  reason: string;
}

/** DraftDecisionIn */
export interface DraftDecisionIn {
  reason?: string;
  expectedVersion?: number | null;
}

/** DriverListOut */
export interface DriverListOut {
  items?: DriverOut[];
  total?: number;
  errors?: string[];
}

/** DriverOut */
export interface DriverOut {
  name: string;
  label: string;
  version: string;
  path: string;
  capabilities?: string[];
  modelCount?: number;
  supportsPoll?: boolean;
  loaded?: boolean;
  error?: string;
}

/** 某用户的权限来源。前端只读展示，**判定永远走 effective**。 */
export interface EffectivePermissionsOut {
  /** 团队基础权限（全体启用账号） */
  team?: string[];
  /** 各所属小组授予的权限 */
  groups?: GroupLayerOut[];
  /** 单独授予的权限 */
  personal?: string[];
  /** 现有角色授予的权限 */
  roles?: string[];
  /** 授予的页面权限（page:*）；决定侧栏与路由能进哪一页 */
  pages?: string[];
  /** 被页面门控关掉的接口权限：四层并集里有、但它所属的页面一页都没授予。`资源:*` 会先摊成具体码再判定，所以这里列的是被关掉的**具体码**。界面拿它解释「为什么我有 task:read 却仍然 403」 */
  gatedOff?: string[];
  /** 四层并集过完页面门控的结果；`*` 表示超级管理员。require() 唯一判据 */
  effective?: string[];
  /** 按角色拆开的授予明细（`roles` 是合并后的） */
  roleDetails?: RoleLayerOut[];
  /** 每个权限码的来源层。界面据此在每一行上标「来自 角色·内容编辑」。键是**摊开通配之后**的码，所以 `task:*` 也逐条列出具体动作 */
  sources?: PermissionSourceOut[];
  /** 个人例外：对这个账号单独关闭的码。**包含当前不生效的那些** ——角色撤了但那条例外还在，它必须仍然可见、可撤销，否则就是一个谁也看不见的隐藏状态 */
  denied?: string[];
  /** 因为本人例外而不生效的码（授予了、但被关掉）。与 `gatedOff` 互斥：一个码不生效只有「你自己关的」和「页面没开」两种原因，界面按它分流 */
  deniedOff?: string[];
}

/** 详情多一个 `downloadable`：让前端不必重复实现「能不能下」的判断。

这条规则有两处（`succeeded` 且未被回收），前端各写一遍必然和回收任务
对不上——用户会看到「按钮是亮的，点进去 410」。 */
export interface ExportDetailOut {
  id: string;
  dataSource: string;
  params?: Record<string, unknown>;
  status: string;
  rowCount?: number;
  byteSize?: number;
  error?: string | null;
  attempts?: number;
  requestedBy: string;
  createdAt?: string | null;
  startedAt?: string | null;
  finishedAt?: string | null;
  expiresAt?: string | null;
  downloadable?: boolean;
}

/** ExportOut */
export interface ExportOut {
  id: string;
  dataSource: string;
  params?: Record<string, unknown>;
  status: string;
  rowCount?: number;
  byteSize?: number;
  error?: string | null;
  attempts?: number;
  requestedBy: string;
  createdAt?: string | null;
  startedAt?: string | null;
  finishedAt?: string | null;
  expiresAt?: string | null;
}

/** ExportParams */
export interface ExportParams {
  /** 仅 tasks：按任务状态过滤（queued / running / completed / failed） */
  status?: string | null;
  /** 仅 tasks：按模型目录 id 过滤 */
  modelId?: string | null;
  /** 仅 audit_events：按动作前缀过滤（如 task.） */
  action?: string | null;
  /** 起始时间（含），ISO 8601 */
  since?: string | null;
  /** 结束时间（不含），ISO 8601 */
  until?: string | null;
}

/** 可导出的数据源。前端据此渲染下拉，不要硬编码数据源名单。

这份列表来自运行时注册表（`core.ports.export_sources` + 内置源），
新模块注册一个源之后这里自动多一项——前端不需要跟着发版。 */
export interface ExportSourceOut {
  name: string;
  label: string;
  /** CSV 列，同时也是列顺序 */
  columns: string[];
  /** 导出该源额外需要的权限码；null 表示只需 export:read */
  permission?: string | null;
}

/** 飞书通讯录部门（平铺；由前端按 parentId 组树）。 */
export interface FeishuDepartmentOut {
  /** 部门 ID（open_department_id；根部门为 0） */
  departmentId: string;
  /** 部门名称 */
  name: string;
  /** 上级部门 ID；根部门为 null */
  parentId?: string | null;
}

/** FeishuDepartmentsOut */
export interface FeishuDepartmentsOut {
  /** 部门平铺列表（根部门在前，逐层展开） */
  items?: FeishuDepartmentOut[];
}

/** 飞书通讯录成员（选人候选项）。 */
export interface FeishuUserOut {
  /** 飞书用户 open_id */
  openId: string;
  /** 姓名 */
  name?: string;
  /** 工作邮箱（取决于应用通讯录权限） */
  email?: string | null;
  /** 手机号（取决于应用通讯录权限） */
  mobile?: string | null;
  /** 所属部门 ID 列表 */
  departmentIds?: string[];
}

/** 拉取模型时的草稿覆盖：新供应商还没保存，只能把网关/密钥带过来。

留空 = 用已保存的配置（编辑老供应商时不必重填密钥）。 */
export interface FetchModelsIn {
  baseUrl?: string;
  apiKey?: string;
}

/** FetchModelsOut */
export interface FetchModelsOut {
  models?: UpstreamModelOut[];
}

/** FrameBatchFrameOut */
export interface FrameBatchFrameOut {
  frameSlotKey: string;
  frameIndex: number;
  timeSec: number;
  targetSlotKeys?: string[];
  prompt: string;
  candidates?: FrameCandidateOut[];
}

/** 创建候选批次：`version` 缺省取当前发布版本；`slotValues` 给各目标参考图槽 1 张图。 */
export interface FrameBatchIn {
  version?: number | null;
  slotValues?: Record<string, string[]>;
}

/** FrameBatchOut */
export interface FrameBatchOut {
  id: string;
  specKey: string;
  specVersion: number;
  status: string;
  imageModel: string;
  candidateCount: number;
  ownerId: string;
  error?: string;
  selections?: Record<string, string>;
  frames?: FrameBatchFrameOut[];
  createdAt: string;
  startedAt?: string | null;
  finishedAt?: string | null;
  expiresAt?: string | null;
}

/** 重试失败候选；`candidateIds` 为空 = 全部失败候选。 */
export interface FrameBatchRetryIn {
  candidateIds?: string[];
}

/** 选择候选：`{frameSlotKey: candidateId}`（只允许 succeeded 候选）。 */
export interface FrameBatchSelectIn {
  selections?: Record<string, string>;
}

/** FrameCandidateOut */
export interface FrameCandidateOut {
  id: string;
  frameSlotKey: string;
  frameIndex: number;
  candidateIndex: number;
  status: string;
  imageJobId?: string | null;
  mimeType?: string;
  sizeBytes?: number;
  width?: number;
  height?: number;
  error?: string;
  attempts?: number;
  createdAt: string;
  updatedAt: string;
}

/** 生成结果入库（也经 `library-ingest` 注入口供后端模块调用）。

字节来源三选一，**必须能物化**：`storageKey`（主对象存储）、
`archiveKey`（归档存储，模板库替换成片用）、`sourceUrl`（服务端下载）。
只存外部链接的详情页与下载都会裂（链接会过期）。优先级按上面顺序，
同时给多个时取靠前的那个。

`archiveKey` 只应由受信任的服务端调用方填写：它指向归档盘里的对象，
而归档盘是另一个驱动、没有资产行可反查归属，所以 **HTTP 端点不收它**
（只有 `library-ingest` 端口能用）。`storageKey` 则必须指向调用方自己
名下的素材行：这两个键都是「调用方给的对象存储地址」，不校验归属就等于
开放「读主存储里的任意对象」。 */
export interface FromGenerationIn {
  sourceModule: string;
  sourceTaskId: string;
  sourceKey: string;
  kind: GenerationKind;
  name?: string;
  storageKey?: string;
  archiveKey?: string;
  sourceUrl?: string;
  mimeType?: string;
  sizeBytes?: number;
  tagIds?: string[];
  generation?: GenerationSnapshotIn;
}

/** GenerateImageIn */
export interface GenerateImageIn {
  /** 画面描述 */
  prompt: string;
  /** 客户端为**一次提交意图**生成的幂等键（8~64 位字母/数字/下划线/连字符）。同键同内容重试返回原记录、不重复提交供应商；同键不同内容 409。不同键可以并发提交，不受“等上一条完成”限制 */
  idempotencyKey?: string | null;
  /** 任务名（生图历史 / 任务中心卡片上显示的名字）。留空时仍从提示词派生。模板库提交时传模板名 —— 否则一长段提示词会把卡片挤满，同名模板的多条任务也看不出是同一个模板出的。上限 200 与视频任务标题（`CreateTaskIn.title`）一致：模板名允许 160 字，模板库把模板名原样当任务名传，上限比它小就会在提交阶段被 422 打回。 */
  name?: string;
  /** 模板库提交时带上的模板身份（`TemplateSpec.spec_key`），用于使用次数统计。直接生图不传。只做计数，不改变生成内容。 */
  templateKey?: string | null;
  /** 本次使用的模板发布版本号（仅统计） */
  templateVersion?: number | null;
  /** 提交时的模板名快照（仅展示） */
  templateName?: string | null;
  /** 宽x高，如 `1024x1536`；留空取模型 `paramSchema.size.default` */
  size?: string;
  /** 张数；`0` 表示取模型默认。当前产物链路只保存单张结果，超过 1 张会被拒绝（供应商按 n 计费而我们只能落一张） */
  count?: number;
  /** 模型声明的其他参数，键与 `GET /models` 返回的 `paramSchema` 一致（如 `quality` / `seed`）。未声明的键会被 400 拒绝，避免打错字被静默忽略；与顶层 `size` / `count` 重复时以顶层为准 */
  params?: Record<string, unknown>;
  /** 模型 id，留空取默认 */
  model?: string;
  /** 参考图（图生图 / 多图合成）的素材库资产 id，**按顺序生效**：多图合成时提示词里的「第一张 / 第二张」指的就是这个顺序，重排会让提示词与图片错位。只接受 `image` 类型且当前账号能读的资产，张数上限由模型 `maxReferences` 决定（`0` = 该模型不支持参考图）。传 id 而不是 URL：我们的取件链接是私签的、供应商访问不到，服务端读字节后以 `data:image/...;base64,...` 交给供应商 */
  referenceLibraryIds?: string[];
  /** 要拼进提示词的文本资产 id，**按顺序生效**：`{{Text 1}}` 指第 1 份、`{{Text 2}}` 指第 2 份。提交时把正文按当时版本冻结进任务，之后编辑资产不会改变这次生成与它的重试。只接受当前账号可读、在库的 `text` 类型资产；一次最多 8 份 */
  textLibraryIds?: string[];
}

/** 生成参数快照。字段与 `library_asset_generation` 一一对应，全部可选。 */
export interface GenerationSnapshotIn {
  model?: string;
  modelId?: string;
  prompt?: string;
  size?: string;
  count?: number;
  durationSec?: number;
  aspectRatio?: string;
  stylePreset?: string;
  seed?: string;
  referenceLibraryIds?: string[];
  packId?: string;
  packVersion?: number;
  promptSpec?: Record<string, unknown>;
  configuration?: Record<string, unknown>;
  externalId?: string;
  credits?: number;
  generatedAt?: string | null;
}

/** GroupCreateIn */
export interface GroupCreateIn {
  /** 小组名称，唯一 */
  name: string;
  /** 小组说明 */
  description?: string;
}

/** 分层权限明细里的一段：这条权限来自哪个小组。 */
export interface GroupLayerOut {
  /** 小组 ID */
  id: string;
  /** 小组名称 */
  name: string;
  /** 该组授予的权限码 */
  permissions?: string[];
  /** 组内成员数（不含本人）。界面拿它写清「关掉这条会影响多少人」——改共享单元前必须知道影响面，而这个数字猜不出来 */
  memberCount?: number;
}

/** 整体替换某组的负责人列表（只服务删除窄口）。空数组 = 清空。
审批资格由 `library:share:approve*` 三个权限点按申请目标判定，与这张表无关。 */
export interface GroupLeadersIn {
  userIds?: string[];
}

/** GroupMembersIn */
export interface GroupMembersIn {
  /** 成员用户 id，整组替换；传空数组即清空 */
  userIds?: string[];
}

/** GroupOut */
export interface GroupOut {
  /** 小组 ID */
  id: string;
  /** 小组名称，唯一 */
  name: string;
  /** 小组说明 */
  description?: string;
  /** 创建时间（UTC） */
  createdAt: string;
  /** 小组整体权限；成员自动获得 */
  permissions?: string[];
  /** 成员用户 id；编辑成员时整组替换 */
  memberIds?: string[];
  /** 成员数 */
  memberCount?: number;
}

/** GroupUpdateIn */
export interface GroupUpdateIn {
  /** 小组名称 */
  name?: string | null;
  /** 小组说明 */
  description?: string | null;
}

/** HTTPValidationError */
export interface HTTPValidationError {
  detail?: ValidationError[];
}

/** HealthOut */
export interface HealthOut {
  status?: string;
  app: string;
  env: string;
  version?: string;
}

/** 一条生图记录的任务中心投影，字段够卡片与详情弹窗用即可。 */
export interface ImageFeedItem {
  /** 生图记录 ID */
  id: string;
  /** 展示标题（记录名） */
  title: string;
  /** 归属用户 ID */
  ownerId: string;
  /** 归属用户显示名（按组织目录解析；查不到时为空串） */
  ownerName?: string;
  /** 原始状态：queued / running / succeeded / failed */
  status: string;
  /** 统一筛选分组 */
  group: "all" | "queued" | "running" | "completed" | "failed" | "attention" | "cancelled";
  /** 创建时间（UTC） */
  createdAt: string;
  /** 生成进度 0-100 */
  progress?: number;
  /** 模型可读名 */
  model?: string;
  /** 模型目录 id */
  modelId?: string | null;
  /** 尺寸，如 1024x1024 */
  size?: string;
  /** 一次生成的张数 */
  count?: number;
  /** 画面描述 */
  prompt?: string;
  /** 参考图资产 id，顺序即 `{{Mixed N}}` */
  referenceLibraryIds?: string[];
  /** 文本资产 id，顺序即 `{{Text N}}` */
  textLibraryIds?: string[];
  /** 所用素材（参考图）上的标签名（短名）；由任务中心回填，没有时为空数组 */
  materialTags?: string[];
  /** 封面图地址（已按当前存储驱动现签，可直接用于 <img>） */
  coverUrl?: string;
  /** 成图地址（成功后才有），同样已现签 */
  outputUrl?: string | null;
  /** 失败原因 */
  errorMessage?: string | null;
  /** 供应商任务号；有值时重试需先确认可能已扣费 */
  externalId?: string | null;
  /** 生图历史页深链接 */
  detailUrl?: string | null;
}

/** ImageJobOut */
export interface ImageJobOut {
  /** 生图记录 ID */
  id: string;
  /** 名称 */
  name: string;
  /** 画面描述 */
  prompt: string;
  /** 尺寸，如 `1024x1024` */
  size: string;
  /** 一次生成的张数 */
  count?: number;
  /** 模型额外参数（不含 size / count），键按提交时的模型 `paramSchema` */
  params?: Record<string, unknown>;
  /** 状态：`queued` / `running` / `succeeded` / `failed` */
  status?: string;
  /** 进度 0-100 */
  progress?: number;
  /** 模型可读名 */
  model?: string;
  /** 模型目录 id */
  modelId?: string | null;
  /** 封面图地址（落库存对象 key，出参按当前存储驱动现签，可直接用于 <img>） */
  coverUrl?: string;
  /** 成图地址（成功后才有）：同样是按当前驱动现签的可访问地址，不要把它当「永久链接」持久化到别处 */
  outputUrl?: string | null;
  /** 失败原因 */
  errorMessage?: string | null;
  /** 供应商侧任务号；提交成功后有值，可用于对账 */
  externalId?: string | null;
  /** 上一次提交的供应商任务号；带 confirmCharged 重试后保留的对账凭证 */
  previousExternalId?: string | null;
  /** 被替换掉的全部供应商任务号（旧的在前）。连续多次确认已扣费重试时，previousExternalId 只保留最近一个，全量凭证看这里 */
  previousExternalIds?: string[];
  /** 提交时带的参考图资产 id（顺序即提交顺序）；纯文生图为空 */
  referenceLibraryIds?: string[];
  /** 绑定的文本资产 id（顺序即提示词里 `{{Text N}}` 的编号顺序） */
  textLibraryIds?: string[];
  /** 绑定的文案与版本快照（不含正文）：assetId / name / version / sha256 */
  textBindings?: Record<string, unknown>[];
  /** 创建时间（UTC） */
  createdAt: string;
}

/** 重试只回 id / status。

不回整份 `ImageJobOut`：持有 `image:retry:any` 的人可以帮别人重跑，
但没有 `image:read:all`，不该顺带读到别人的 prompt（与 task 的重试同一口径）。 */
export interface ImageRetryOut {
  /** 生图记录 ID */
  id: string;
  /** 重试后的状态，固定为 `queued` */
  status: string;
}

/** InboxFeishuUrgentOut */
export interface InboxFeishuUrgentOut {
  /** 选择飞书加急的收件人数 */
  requested?: number;
  /** 飞书加急成功人数 */
  delivered?: number;
  /** 未绑定飞书账号而跳过的人数 */
  skipped?: number;
  /** 发送或加急失败的人数 */
  failed?: number;
  /** 失败原因摘要（最多 5 条） */
  errors?: string[];
}

/** InboxMessageOut */
export interface InboxMessageOut {
  /** 消息 ID */
  id: string;
  /** 消息类型：system / direct */
  kind?: "system" | "direct";
  /** 发件人用户 ID；系统通知为 null */
  senderId?: string | null;
  /** 发件人显示名 */
  senderName?: string;
  /** 标题 */
  title: string;
  /** 正文 */
  body?: string;
  /** 来源产品：workbench / creative 等 */
  source?: string;
  /** 点击消息要打开的站内链接（可选） */
  linkUrl?: string | null;
  /** 发送时间（UTC） */
  createdAt: string;
  /** 已读时间；未读为 null */
  readAt?: string | null;
}

/** InboxNotificationIn */
export interface InboxNotificationIn {
  /** 收件人用户 ID 列表（自动去重） */
  recipientIds: string[];
  /** 标题 */
  title: string;
  /** 正文 */
  body?: string;
  /** 点击消息要打开的站内链接（可选） */
  linkUrl?: string | null;
  /** 来源产品：workbench / creative 等 */
  source?: string;
  /** 消息类型，默认 system */
  kind?: "system" | "direct";
  /** 发件人用户 ID（服务间调用可选） */
  senderId?: string | null;
  /** 发件人显示名（服务间调用可选） */
  senderName?: string;
  /** 通知渠道：inbox=站内信（默认；收件箱是权威记录，始终落库）；feishu_urgent=额外发飞书应用内加急（未绑定飞书的收件人跳过） */
  channels?: ("inbox" | "feishu_urgent")[];
}

/** InboxNotificationOut */
export interface InboxNotificationOut {
  /** 创建的消息 ID */
  messageId: string;
  /** 实际投递的收件人数（去重后） */
  delivered?: number;
  /** 飞书加急投递结果；未选该渠道时为 null */
  feishuUrgent?: InboxFeishuUrgentOut | null;
}

/** InboxReadAllOut */
export interface InboxReadAllOut {
  /** 本次标记为已读的条数 */
  updated?: number;
}

/** InboxRecentItemOut */
export interface InboxRecentItemOut {
  /** 条目类型：message 未读消息 / todo 待处理待办 */
  kind: "message" | "todo";
  /** 消息或待办的 ID */
  id: string;
  /** 标题 */
  title: string;
  /** 来源 */
  source?: string;
  /** 创建时间（UTC） */
  createdAt: string;
  /** 点击跳转的站内路径（可选） */
  linkUrl?: string | null;
}

/** InboxRecipientOut */
export interface InboxRecipientOut {
  /** 用户 ID */
  id: string;
  /** 登录账号 */
  username: string;
  /** 显示名 */
  displayName: string;
  /** 岗位 */
  jobRoles?: string[];
  /** 所属角色名 */
  roleNames?: string[];
}

/** InboxRecipientRefOut */
export interface InboxRecipientRefOut {
  /** 用户 ID */
  id: string;
  /** 显示名或账号 */
  name?: string;
  /** 登录账号（按名字解析时返回） */
  username?: string;
}

/** InboxRecipientRoleOut */
export interface InboxRecipientRoleOut {
  /** 角色 ID */
  id: string;
  /** 角色标识 */
  code: string;
  /** 角色名 */
  name: string;
}

/** InboxSendIn */
export interface InboxSendIn {
  /** 接收人用户 ID 列表（自动去重） */
  recipientIds: string[];
  /** 标题 */
  title: string;
  /** 正文 */
  body?: string;
  /** 是否同时发飞书应用内加急（未绑定飞书的收件人自动跳过） */
  feishuUrgent?: boolean;
}

/** InboxServiceRecipientsIn */
export interface InboxServiceRecipientsIn {
  /** 按权限码取启用用户（任一命中） */
  permissionCodes?: string[];
  /** 按姓名/账号精确匹配启用用户 */
  names?: string[];
  /** 排除的用户 ID */
  excludeUserIds?: string[];
}

/** InboxServiceRecipientsOut */
export interface InboxServiceRecipientsOut {
  items?: InboxRecipientRefOut[];
}

/** InboxServiceTodoCloseIn */
export interface InboxServiceTodoCloseIn {
  /** 按待办 ID 关闭（与 source+refKey 二选一） */
  todoId?: string | null;
  /** 来源 */
  source?: string;
  /** 业务幂等/关闭键 */
  refKey?: string;
  /** 可选：只关闭该用户的待办 */
  userId?: string | null;
  /** true=取消（流程撤销），false=完成 */
  cancelled?: boolean;
}

/** InboxServiceTodoCloseOut */
export interface InboxServiceTodoCloseOut {
  /** 本次关闭的待办条数 */
  closed?: number;
}

/** InboxServiceTodoIn */
export interface InboxServiceTodoIn {
  /** 收件人用户 ID */
  userId: string;
  /** 待办标题 */
  title: string;
  /** 说明 */
  body?: string;
  /** 点击跳转的站内路径 */
  linkUrl?: string | null;
  /** 来源：teardown 等 */
  source?: string;
  /** 业务幂等/关闭键：同 source + ref_key + user_id 为同一条待办 */
  refKey: string;
}

/** InboxServiceTodoOut */
export interface InboxServiceTodoOut {
  /** 待办 ID */
  id: string;
}

/** InboxSummaryOut */
export interface InboxSummaryOut {
  /** 未读总数 = 未读消息 + 待处理待办 */
  count?: number;
  /** 未读消息数 */
  unreadMessages?: number;
  /** 待处理待办数 */
  pendingTodos?: number;
  /** 最近 3 条未读（未读消息 + 待处理待办，按时间倒序） */
  recent?: InboxRecentItemOut[];
}

/** InboxTodoOut */
export interface InboxTodoOut {
  /** 待办 ID */
  id: string;
  /** 待办标题 */
  title: string;
  /** 说明 */
  body?: string;
  /** 点击跳转的站内路径 */
  linkUrl?: string | null;
  /** 来源：task_order 等 */
  source?: string;
  /** 关联任务单 ID */
  taskOrderId?: string | null;
  /** 关联任务单步骤 ID */
  stepId?: string | null;
  /** pending / done / cancelled */
  status?: "pending" | "done" | "cancelled";
  /** 创建时间（UTC） */
  createdAt: string;
  /** 完成时间；未完成为 null */
  doneAt?: string | null;
}

/** InboxUnreadCountOut */
export interface InboxUnreadCountOut {
  /** 未读总数 = 未读消息 + 待处理待办 */
  count?: number;
  /** 未读消息数 */
  messages?: number;
  /** 待处理待办数 */
  todos?: number;
}

/** 生成入库结果。`created=False` = 命中幂等（sourceKey 重复或内容相同）。

不返回整条资产：调用方（生成侧）需要的是「拿到 id 去关联任务」，
而它可能并不持有 `library:read` 之外的权限去读详情。 */
export interface IngestOut {
  assetId: string;
  created: boolean;
}

/** InvestmentMetricOut */
export interface InvestmentMetricOut {
  key: string;
  label: string;
  unit: string;
  now?: number | null;
  lastWeek?: number | null;
  rate?: number | null;
}

/** InvestmentOverviewOut */
export interface InvestmentOverviewOut {
  platform: string;
  platformLabel: string;
  advertiserId?: string | null;
  advertiserName?: string | null;
  startDate: string;
  endDate: string;
  metrics?: InvestmentMetricOut[];
  trend?: TrendPointOut[];
  latestTime?: string | null;
  hasData?: boolean;
}

/** 单个 LibTV 账号的快照（多账号展示时每号一份）。 */
export interface LibTvAccountItemOut {
  /** 查询用的 CDP 地址（如 http://127.0.0.1:9411） */
  account?: string;
  asset?: LibTvAssetOut | null;
  freePower?: number;
  freePowerExpireAt?: string | null;
  zeroPowerBenefits?: LibTvBenefitOut[];
}

/** 账号额度响应：顶层是默认账号（兼容旧调用），`accounts` 是每个已配置账号。 */
export interface LibTvAccountOut {
  /** 查询用的 CDP 地址（如 http://127.0.0.1:9411） */
  account?: string;
  asset?: LibTvAssetOut | null;
  freePower?: number;
  freePowerExpireAt?: string | null;
  zeroPowerBenefits?: LibTvBenefitOut[];
  /** 配置过的每个账号各一份快照（免费池 + 积分池去重）；单账号时只有自己 */
  accounts?: LibTvAccountItemOut[];
}

/** LibTvAssetOut */
export interface LibTvAssetOut {
  /** 可用积分（含赠送与套餐） */
  usablePower?: number;
  /** 其中赠送积分部分 */
  freeUsablePower?: number;
  /** 历史累计已用 */
  usedPower?: number;
  /** 累计获得 */
  totalPower?: number;
  /** 账号当下还能提交几个任务 */
  taskCanSubmit?: number;
  /** -1 表示不限制并发 */
  concurrent?: number;
  memberLevel?: string;
  expireDate?: string;
}

/** LibTvBenefitOut */
export interface LibTvBenefitOut {
  modelVersionId?: number | null;
  targetName?: string;
  activityName?: string;
  /** 权益到期时间；到期后同一批任务会开始扣积分 */
  endTime?: string;
  tags?: string[];
}

/** LibTvConsumptionItemOut */
export interface LibTvConsumptionItemOut {
  amount?: number;
  /** 扣费时间（Unix 秒） */
  seconds?: number;
  sourceName?: string;
  /** 上游 task_id（originalBizNo）：对账用 */
  taskId?: string;
  projectName?: string;
  modelName?: string;
  summary?: string;
}

/** LibTvConsumptionOut */
export interface LibTvConsumptionOut {
  total?: number;
  page?: number;
  pageSize?: number;
  totalCount?: number;
  totalAmount?: number;
  items?: LibTvConsumptionItemOut[];
}

/** LibTvProgressIn */
export interface LibTvProgressIn {
  /** 上游 task_id 列表（最多 100 个；不属于当前账号的会被忽略） */
  taskIds?: string[];
  /** 留空按配置挑：积分看 9412，免费队列看第一个在线的；只接受配置里登记过的 CDP 账号 */
  account?: string;
}

/** LibTvProgressOut */
export interface LibTvProgressOut {
  items?: LibTvQueueItemOut[];
}

/** LibTvQueueItemOut */
export interface LibTvQueueItemOut {
  taskId: string;
  /** 0 排队/生成中 · 1 生成中 · 2 成功 · 3 失败 */
  status?: number;
  percent?: number;
  /** UNLIMITED_SERIAL = 0 积分队列排队；RATE_LIMIT = 被上游限流推迟 */
  queueReason?: string;
  /** 这台机器在该队列里的位次 */
  queuePosition?: number;
  queueTotal?: number;
  /** 画布 0 积分队列的名额，默认 10 */
  queueLimit?: number;
  power?: number;
  benefitTag?: string;
  remainSeconds?: number;
  /** 上游失败原因（status=3 时返回） */
  failedReason?: string;
  /** 给人看的一句话，省得前端自己拼 */
  describe?: string;
}

/** 归档信息。只给所有者与管理员：存储键与幂等键对外没有意义，只会泄露内部结构。 */
export interface LibraryArchiveOut {
  storageKey?: string;
  sha256?: string;
  sourceKey?: string;
  sizeBytes?: number;
  referenceCount?: number;
}

/** 详情 = 列表项 + 标签 + 生成参数（有才返回）。

生成参数用 `None` 而不是空对象：前端要区分「不是生成来的」与
「是生成来的但历史数据没记全」，两者显示逻辑不同。

M3 补齐详情页六个区的数据源（设计 §7.2）：

- 媒体区 → `packItems`（仅封装）与 `coverUrl`；
- 基础信息 → `state` / `trashedFromState` / `reviewedBy` / `rejectReason`；
- 媒体规格 → 继承的 `sizeBytes` / `durationSec` / `width`… 由前端自己排；
- 生成参数 → `generation`；
- 使用与引用 → `references` + `shareHistory`；
- 归档信息 → `archive`（仅所有者 / 管理员可见）。 */
export interface LibraryAssetDetailOut {
  id: string;
  name: string;
  kind: LibraryAssetKind;
  purpose?: string;
  /** upload / generated / template_source / imported / mixcut */
  origin: string;
  mimeType?: string | null;
  sizeBytes?: number;
  durationSec?: number | null;
  hasAudio?: boolean;
  ownerId: string;
  ownerName?: string | null;
  visibility: LibraryVisibility;
  state: LibraryAssetState;
  stateVersion?: number;
  coverUrl?: string | null;
  url?: string;
  previewUrl?: string | null;
  streamUrl?: string | null;
  width?: number | null;
  height?: number | null;
  groupIds?: string[];
  tags?: LibraryTagOut[];
  trashReason?: string | null;
  trashExpiresAt?: string | null;
  textExcerpt?: string | null;
  textVersion?: number;
  textUrl?: string | null;
  memberCount?: number;
  packId?: string | null;
  packName?: string | null;
  createdAt: string;
  updatedAt?: string | null;
  groups?: LibraryGroupRef[];
  packItems?: PackMemberOut[];
  generation?: LibraryGenerationOut | null;
  references?: string[] | null;
  shareHistory?: ShareHistoryItem[];
  archive?: LibraryArchiveOut | null;
  reviewedBy?: string | null;
  reviewedAt?: string | null;
  rejectReason?: string | null;
  trashedFromState?: string | null;
}

/** 列表项。字段对齐 `library_assets` 表，M1 建表后不再**改**形状。

后面补的五个字段是「只增不改」：取件地址与媒体规格本来就在表里/由 id 决定，
以前让前端自己拼 URL、自己猜哪套库。模板库切换时前端只要改接口调用，
不必在业务组件里补一段「按 id 拼 /file」的适配代码。 */
export interface LibraryAssetOut {
  id: string;
  name: string;
  kind: LibraryAssetKind;
  purpose?: string;
  /** upload / generated / template_source / imported / mixcut */
  origin: string;
  mimeType?: string | null;
  sizeBytes?: number;
  durationSec?: number | null;
  hasAudio?: boolean;
  ownerId: string;
  ownerName?: string | null;
  visibility: LibraryVisibility;
  state: LibraryAssetState;
  stateVersion?: number;
  coverUrl?: string | null;
  url?: string;
  previewUrl?: string | null;
  streamUrl?: string | null;
  width?: number | null;
  height?: number | null;
  groupIds?: string[];
  tags?: LibraryTagOut[];
  trashReason?: string | null;
  trashExpiresAt?: string | null;
  textExcerpt?: string | null;
  textVersion?: number;
  textUrl?: string | null;
  memberCount?: number;
  packId?: string | null;
  packName?: string | null;
  createdAt: string;
  updatedAt?: string | null;
}

/** 列表响应 = 标准分页 + 分面统计。

继承 `Page` 而不是复制 `items/total/page/pageSize`：前端的通用分页组件
认的是那四个字段，复制一遍迟早出现「这个页面 pageSize 拼错成 page_size」。 */
export interface LibraryAssetPage {
  items?: LibraryAssetOut[];
  total?: number;
  page?: number;
  pageSize?: number;
  facets?: LibraryFacets;
}

/** 分面统计：五个一级入口的条数，前端直接渲染成侧栏角标。

与 `items` 同一次查询算出，不额外发起请求——否则切换 tab 时角标会跳。 */
export interface LibraryFacets {
  all?: number;
  personal?: number;
  group?: number;
  team?: number;
  drafts?: number;
  trash?: number;
}

/** 生成溯源快照。入库那一刻冻结，不联表查；缺失字段前端显示「未记录」。 */
export interface LibraryGenerationOut {
  sourceModule: string;
  sourceTaskId: string;
  model?: string;
  modelId?: string;
  prompt?: string;
  size?: string;
  count?: number;
  durationSec?: number;
  aspectRatio?: string;
  stylePreset?: string;
  seed?: string;
  referenceLibraryIds?: string[];
  packId?: string;
  packVersion?: number;
  promptSpec?: Record<string, unknown>;
  configuration?: Record<string, unknown>;
  externalId?: string;
  credits?: number;
  generatedAt?: string | null;
}

/** 我的小组。`isLeader` 现在只用于删除窄口（§3.4.1）的入口展示；
「待我审核」按审批权限点与「是不是该组成员」收窄，与组长身份无关。 */
export interface LibraryGroupOut {
  id: string;
  name?: string;
  isLeader?: boolean;
}

/** 资产共享到的小组。名称走组织目录注入口，不在本模块 join 身份的表。 */
export interface LibraryGroupRef {
  id: string;
  name?: string;
}

/** 选择器返回：只含 `state=active` 的条目，不带分面（选择器不显示角标）。 */
export interface LibrarySelectionPage {
  items?: LibraryAssetOut[];
  total?: number;
  page?: number;
  pageSize?: number;
}

/** 词表里的一条标签。**最多三级**，不返回嵌套树。

为什么仍是平铺数组：标签栏、卡片、打标选择器、上传弹窗、批量栏、素材库
悬浮栏六个消费点全都按平铺渲染；改成嵌套树要全量重写，而且「计数与排序」
会跟着乱。`parentId` + `depth` 足够让前端自己分三行、显示 `产品 / 3030 / T35`。

库里用空串表示一级（见 models.py），出参统一转成 `null`：前端按真假值判断
层级就行，不必知道哨兵串的存在。 */
export interface LibraryTagOut {
  id: string;
  name: string;
  parentId?: string | null;
  parentName?: string | null;
  depth?: number;
}

/** 标签栏的列表项：比卡片上的标签多「素材数」「直属子标签数」与「添加时间」。

`asset_count` 是**当前入口**（`state` + `library`）下挂了这个标签的素材数，
不是全库总量——标签栏上点一下就按这个入口筛，数字必须与结果对得上。
一个标签的数字是「自身 + 全部下级」按资产去重后的合计，与「点一级展开到
全部下级」的筛选口径一致；否则会出现「标签旁写 8、点进去只有 3 条」。

`child_count` 给前端判断「这是一级分组还是可打标的叶子」。
`created_at` 给前端按「添加时间先后」排序用。

单独出一个类型而不是往 `LibraryTagOut` 上加这几个字段：卡片里 24 条资产
每条都带一遍计数与时间戳，既没用也容易被人误当成卡片上的真实数据。 */
export interface LibraryTagStatOut {
  id: string;
  name: string;
  parentId?: string | null;
  parentName?: string | null;
  depth?: number;
  assetCount?: number;
  childCount?: number;
  createdAt: string;
}

/** LineageReviewOut */
export interface LineageReviewOut {
  id: string;
  code: string;
  roundNo?: number;
  status?: string;
  assigneeId?: string;
  assigneeName?: string;
  finishedAt?: string | null;
  summaryNote?: string;
  comments?: ReviewCommentOut[];
}

/** LineageScriptOut */
export interface LineageScriptOut {
  id: string;
  title?: string;
  category?: string;
  ownerId?: string;
  ownerName?: string;
}

/** LineageSubmissionOut */
export interface LineageSubmissionOut {
  id: string;
  code: string;
  status?: string;
  platform?: string;
  account?: string;
  submittedAt?: string | null;
  resultAt?: string | null;
  rejectText?: string;
}

/** LineageVersionOut */
export interface LineageVersionOut {
  id: string;
  versionNo?: number;
  frameworkCode?: string;
  segments?: ContentScriptSegmentOut[];
}

/** LineageWorkOrderOut */
export interface LineageWorkOrderOut {
  id: string;
  code: string;
  status?: string;
  ownerId?: string;
  ownerName?: string;
  dueAt?: string;
  note?: string;
  segments?: LineageWorkOrderSegmentOut[];
}

/** LineageWorkOrderSegmentOut */
export interface LineageWorkOrderSegmentOut {
  segmentKey?: string;
  seq?: number;
  title?: string;
  method?: string;
  assigneeId?: string;
  status?: string;
  libraryAssetId?: string;
  note?: string;
}

/** 一个模型：平台 id、上游名、能力标记。

能力默认 `text`：网关 `/models` 不带能力字段，只能人工标注；旧页面不带
这个字段提交/读取时，行为与以前一致（纯文本模型）。 */
export interface LlmModelOut {
  id: string;
  upstream: string;
  /** 模型能力：text / image / video；省略为 text */
  capabilities?: string[];
  /** 每百万输入 token 单价；不填表示未配置 */
  inputPricePerMtok?: number | null;
  /** 每百万输出 token 单价；不填表示未配置 */
  outputPricePerMtok?: number | null;
  /** 是否启用模型思考；关闭时请求带 enable_thinking=false */
  thinking?: boolean;
}

/** LlmProviderOut */
export interface LlmProviderOut {
  name: string;
  baseUrl: string;
  apiKeyConfigured?: boolean;
  apiKeyMasked?: string;
  apiKeyFingerprint?: string;
  models?: LlmModelOut[];
  /** environment = 进程环境变量；database = 配置库；default = 默认值 */
  source?: string;
  configError?: string;
}

/** LlmProvidersOut */
export interface LlmProvidersOut {
  providers?: LlmProviderOut[];
  modelChain?: string[];
  modelChainError?: string;
}

/** LoginEventListOut */
export interface LoginEventListOut {
  /** 按时间倒序 */
  items?: LoginEventOut[];
}

/** 一次登录尝试。审计用，只读。

字段名 `at` 与库里的 `created_at` 不同：契约里这一列叫 `at`（前端需求文档的写法），
转换放在 service 里显式做一次，比给 `created_at` 起两个别名好读。 */
export interface LoginEventOut {
  /** 发生时间（UTC） */
  at: string;
  /** 是否成功 */
  success: boolean;
  /** 来源 IP */
  ip?: string;
  /** 客户端 UA */
  userAgent?: string;
  /** 失败原因：`bad_password` / `disabled` / `rate_limited`；成功为 null */
  reason?: string | null;
}

/** LoginIn */
export interface LoginIn {
  /** 用户名 */
  username: string;
  /** 密码 */
  password: string;
}

/** MaterialRowOut */
export interface MaterialRowOut {
  videoId: string;
  fileName: string;
  coverPath?: string;
  videoPath?: string;
  linkUrl?: string | null;
  category?: string;
  tags?: string[];
  teamName?: string;
  groupName?: string;
  authorName?: string;
  materialIds?: string[];
  statCost?: number;
  payOrderAmount?: number;
  payOrderCount?: number;
  roi?: number | null;
  showCount?: number;
  clickCount?: number;
  clickRate?: number | null;
  convertCount?: number;
  convertRate?: number | null;
  convertCost?: number | null;
  payOrderCost?: number | null;
  totalPlay?: number;
  playOverRate?: number | null;
  likeCount?: number;
  commentCount?: number;
  launchStatus?: number | null;
  launchStatusText?: string;
  auditReason?: string;
  createTime?: string;
}

/** MaterialsOut */
export interface MaterialsOut {
  startDate: string;
  endDate: string;
  authorType: number;
  authorId: string;
  sort: string;
  page?: number;
  pageSize?: number;
  total?: number;
  totalPages?: number;
  rows?: MaterialRowOut[];
  hasData?: boolean;
}

/** `GET /identity/me`：前端靠 `permissions` 渲染菜单与按钮。 */
export interface MeOut {
  /** 用户 ID */
  id: string;
  /** 登录名，入库前已转小写 */
  username: string;
  /** 昵称（顶栏展示用） */
  displayName?: string;
  /** 邮箱，未填为 null */
  email?: string | null;
  /** 头像 URL，未设置为 null */
  avatarUrl?: string | null;
  /** 手机号，仅展示，未填为 null */
  phone?: string | null;
  /** 职务，仅展示，未填为 null */
  position?: string | null;
  /** 绑定的飞书账号 open_id（通讯录选择）；未绑定为 null */
  feishuOpenId?: string | null;
  /** 绑定的飞书账号显示名 */
  feishuName?: string;
  /** 岗位（多选）：supervisor 主管 / director 编导 / shooter 拍摄 / editor 剪辑 / aigc */
  jobRoles?: ("supervisor" | "director" | "shooter" | "editor" | "aigc")[];
  /** 是否启用；停用后无法登录且令牌立即失效 */
  isActive?: boolean;
  /** 最后登录时间，从未登录为 null */
  lastLoginAt?: string | null;
  /** 创建时间（UTC） */
  createdAt: string;
  /** 拥有的角色 */
  roles?: RoleBriefOut[];
  /** 展开后的权限码；含 `*` 表示超级管理员 */
  permissions?: string[];
  /** 个人配置的 AI 工作台账号 */
  workbenchUsername?: string;
  /** 是否已保存 AI 工作台密码 */
  workbenchPasswordSet?: boolean;
}

/** 把选中的引用复制到目标位置：类别与标签从源引用克隆，不复制字节。 */
export interface MixcutAssetCopyIn {
  assetIds: string[];
  productId?: string;
  folderId?: string;
}

/** 把选中的引用移动到目标位置（剪贴板的剪切/粘贴；跨产品也允许）。 */
export interface MixcutAssetMoveIn {
  assetIds: string[];
  productId?: string;
  folderId?: string;
}

/** MixcutAssetOut */
export interface MixcutAssetOut {
  id: string;
  libraryAssetId: string;
  productId?: string;
  folderId?: string;
  name: string;
  kind: string;
  durationSec?: number | null;
  width?: number | null;
  height?: number | null;
  hasAudio?: boolean;
  coverUrl?: string | null;
  streamUrl?: string | null;
  categoryId: string | null;
  tagIds?: string[];
  valid: boolean;
  createdAt: string;
}

/** MixcutAssetPatchIn */
export interface MixcutAssetPatchIn {
  categoryId?: string | null;
  tagIds?: string[] | null;
}

/** MixcutAssetRemovedOut */
export interface MixcutAssetRemovedOut {
  removed: boolean;
}

/** 产品墙特殊卡的全站计数。 */
export interface MixcutAssetSummaryOut {
  allReferences?: number;
  unassigned?: number;
  unfiled?: number;
  unclassified?: number;
  invalid?: number;
}

/** MixcutAssetsAddedOut */
export interface MixcutAssetsAddedOut {
  added: number;
  skipped: number;
}

/** MixcutAssetsCopiedOut */
export interface MixcutAssetsCopiedOut {
  copied: number;
  skipped: number;
}

/** MixcutAssetsIn */
export interface MixcutAssetsIn {
  libraryAssetIds: string[];
  categoryId?: string | null;
  tagIds?: string[];
  productId?: string;
  folderId?: string;
}

/** MixcutAssetsMovedOut */
export interface MixcutAssetsMovedOut {
  moved: number;
  skipped: number;
}

/** MixcutBulkIn */
export interface MixcutBulkIn {
  assetIds: string[];
  action: "setCategory" | "addTags" | "removeTags" | "remove" | "setProduct" | "moveFolder";
  categoryId?: string | null;
  tagIds?: string[];
  productId?: string | null;
  folderId?: string | null;
}

/** MixcutBulkOut */
export interface MixcutBulkOut {
  affected: number;
  skipped: number;
}

/** MixcutCategoryOut */
export interface MixcutCategoryOut {
  id: string;
  name: string;
  sortOrder: number;
  assetCount: number;
  frameworkCount?: number;
}

/** 保存素材分类生产配置；测试页只有显式保存才提交这一份。 */
export interface MixcutClassificationSettingsIn {
  /** 平台模型 id；必须已在 LLM 配置里标记 video 能力 */
  model: string;
  /** 备用模型 id（可选）；必须已在 LLM 配置里标记 video 能力 */
  fallbackModel?: string;
  /** 生产分类的 system prompt；不能为空或只有空白 */
  systemPrompt: string;
  /** 生产分类的用户指令模板；留空用内置默认；可用占位符 {{taxonomy}}/{{asset_name}}/{{duration_sec}} */
  userPromptTemplate?: string;
  /** 采样温度 0–2 */
  temperature?: number;
  /** 最大输出 token */
  maxTokens?: number;
  /** 单次请求超时（秒） */
  timeoutSec?: number;
  /** 整次任务总预算（秒），不能小于单次超时 */
  budgetSec?: number;
  /** 额外供应商参数（必须是 JSON 对象）；不能包含 model/messages/stream/temperature/max_tokens */
  extraParams?: Record<string, unknown>;
}

/** 素材分类的生产配置：模型、提示词、参数与预算。

`customized=false` 表示库里没有保存过，返回的是代码默认值；`model` 为空串
说明还没有选择视频模型，生产任务发起前必须显式保存。 */
export interface MixcutClassificationSettingsOut {
  /** 平台模型 id；空串表示还没保存 */
  model?: string;
  /** 备用模型 id（可选）；空串表示未配置 */
  fallbackModel?: string;
  /** 生产分类的 system prompt */
  systemPrompt: string;
  /** 生产分类的用户指令模板 */
  userPromptTemplate: string;
  /** 采样温度 0–2 */
  temperature: number;
  /** 最大输出 token */
  maxTokens: number;
  /** 单次请求超时（秒） */
  timeoutSec: number;
  /** 单条调用的总预算（秒）；保证不小于单次超时 */
  budgetSec: number;
  /** 额外供应商参数（必须是 JSON 对象） */
  extraParams?: Record<string, unknown>;
  /** 是否保存过覆盖配置；false 表示代码默认值 */
  customized?: boolean;
}

/** 应用一批（部分或全部）已完成的建议。

一次请求只处理这个任务里被勾选的条目；未出现的建议保持原状。批内某条冲突
（素材已被人工分类、版本已变、标签非法等）不会让整批失败，结果里逐条给出原因。 */
export interface MixcutClassifyApplyIn {
  /** 要应用的建议及人工编辑后的类别/标签；50 条以内 */
  items?: MixcutClassifyApplyItemIn[];
}

/** 应用一条建议时**人工编辑后**的类别与标签。

`category_id` 为空 = 操作人明确不采纳这条建议：服务端把建议置为「已跳过」，
素材保持未分类，不写任何标签（未分类素材不能带标签）。`tag_ids` 可以留空，
表示只写类别；换类别时标签必须一起换成新类别词表里的项，否则整条跳过。 */
export interface MixcutClassifyApplyItemIn {
  /** 分类建议 id */
  suggestionId: string;
  /** 人工确认后的类别 id；null 表示跳过这条建议、素材保持未分类 */
  categoryId?: string | null;
  /** 人工勾选后的标签 id；必须属于所选类别，空数组表示只写类别 */
  tagIds?: string[];
}

/** 一次应用的结果汇总 + 刷新后的任务（建议状态与任务计数一致）。

`skipped` 是**这次请求**没写成的条数（含「类别写错、改对重试」这类校验失败），
与 `task.skippedCount`（建议真正定案为已跳过的条数）不是同一口径。 */
export interface MixcutClassifyApplyOut {
  applied?: number;
  skipped?: number;
  results?: MixcutClassifyApplyResultOut[];
  task: MixcutClassifyTaskOut;
}

/** 单条建议的应用结果：`applied` 才真正写入素材。 */
export interface MixcutClassifyApplyResultOut {
  suggestionId: string;
  assetId: string;
  status: "applied" | "skipped";
  categoryId?: string | null;
  tagIds?: string[];
  reason?: string;
}

/** 当前生产分类模型 id（轻量只读）。

素材库发起确认只需要摊开「会调用哪个付费模型」；提示词、采样参数和预算
仍留在 ``GET /mixcut/classification/settings``（``llm_config:read``），
不因为发起确认的 ``mixcut:asset:classify`` 权限一起下发。

``model`` 为空串表示还没保存过视频模型，此时后端拒绝发起任务。 */
export interface MixcutClassifyModelOut {
  /** 当前生产分类模型 id；空串表示还没保存 */
  model?: string;
}

/** 模型输出里解析出来的建议（测试不落库）。 */
export interface MixcutClassifyParsedOut {
  /** 建议类别 id；空串表示判断不出 */
  categoryId: string;
  /** 建议类别名 */
  categoryName?: string;
  /** 建议标签 id 列表 */
  tagIds?: string[];
  /** 建议标签名列表 */
  tagNames?: string[];
  /** 置信度 0–1 */
  confidence: number;
  /** 模型给出的简短理由 */
  reason: string;
}

/** 一条素材的建议与它的执行结果。

`raw_response` 默认不返回（可能几 KB，一屏 50 条纯浪费带宽）：
需要定位「模型问题还是解析问题」时带 `includeRaw=true` 再读。 */
export interface MixcutClassifySuggestionOut {
  id: string;
  assetId: string;
  libraryAssetId?: string;
  position?: number;
  status: string;
  categoryId?: string | null;
  tagIds?: string[];
  confidence?: number | null;
  reason?: string;
  error?: string;
  promptTokens?: number;
  completionTokens?: number;
  totalTokens?: number;
  elapsedMs?: number;
  assetVersion?: number;
  appliedBy?: string;
  appliedByName?: string;
  appliedAt?: string | null;
  appliedCategoryId?: string | null;
  appliedTagIds?: string[];
  rawResponse?: string;
}

/** 从未分类素材发起一次分类任务。

只传素材：模型、提示词与参数来自 LLM 配置页保存的生产配置，并在发起时冻结
成任务快照——否则「确认弹窗里的模型」和「真正发出去的模型」可能不是同一个。 */
export interface MixcutClassifyTaskIn {
  /** 剪辑素材引用 id 列表；50 条以内、重复直接拒绝（不去重）、且必须都是未分类视频 */
  assetIds?: string[];
}

/** 任务状态、汇总与逐条建议。

汇总计数由执行方维护（总数在建任务时确定；跳过条数按建议现算）；逐条状态才是
界面上的进度来源——`succeeded + failed + skipped` 与任务总数不一定相等（还在
排队/运行的条目既不算成功也不算跳过）。 */
export interface MixcutClassifyTaskOut {
  id: string;
  status: string;
  createdBy: string;
  createdByName?: string;
  model: string;
  promptVersion: string;
  settings: MixcutClassifyTaskSettingsOut;
  totalCount?: number;
  succeededCount?: number;
  failedCount?: number;
  skippedCount?: number;
  error?: string;
  createdAt: string;
  startedAt?: string | null;
  finishedAt?: string | null;
  suggestions?: MixcutClassifySuggestionOut[];
}

/** 发起时冻结的分类设置快照（不含 system prompt：提示词在 LLM 配置页管）。 */
export interface MixcutClassifyTaskSettingsOut {
  /** 发起时使用的平台模型 id */
  model: string;
  /** 发起时使用的备用模型 id；空串表示未配置 */
  fallbackModel?: string;
  /** 采样温度 0–2 */
  temperature: number;
  /** 最大输出 token */
  maxTokens: number;
  /** 单条请求超时（秒） */
  timeoutSec: number;
  /** 单条素材调用的总预算（秒）；整批串行按条累计 */
  budgetSec: number;
  /** 发起时使用的额外供应商参数 */
  extraParams?: Record<string, unknown>;
}

/** 任务历史列表里的一行：只回答「谁、何时、用哪个模型、几成几败」。

刻意不带逐条建议：分页默认一页 24 条（素材库历史弹窗显式要 10 条）、每条最多
50 条建议，全带上就是一页 1200 行的读取，而这个页面只用来挑一条任务重新打开。
要看建议就点进去读详情。 */
export interface MixcutClassifyTaskSummaryOut {
  id: string;
  status: string;
  createdBy: string;
  createdByName?: string;
  model: string;
  promptVersion: string;
  totalCount?: number;
  succeededCount?: number;
  failedCount?: number;
  skippedCount?: number;
  error?: string;
  createdAt: string;
  startedAt?: string | null;
  finishedAt?: string | null;
}

/** LLM 配置页「素材分类测试」的一次运行参数。

测试只读：不写素材、不写建议、不改生产配置。`asset_id` 是剪辑素材**引用**
id；原片超过全局上下限时直接 400，不做抽帧、压缩或换 File ID。 */
export interface MixcutClassifyTestIn {
  /** 剪辑素材引用 id（不是素材库原片 id） */
  assetId: string;
  /** 平台模型 id；必须已在 LLM 配置里标记 video 能力 */
  modelId: string;
  /** 备用模型 id（可选）；必须已在 LLM 配置里标记 video 能力 */
  fallbackModel?: string;
  /** 临时 system prompt；留空用内置默认（任务说明与 JSON schema 始终内置） */
  systemPrompt?: string;
  /** 临时用户指令模板；留空用内置默认（可用占位符 {{taxonomy}}/{{asset_name}}/{{duration_sec}}） */
  userPromptTemplate?: string;
  /** 采样温度 0–2 */
  temperature?: number;
  /** 最大输出 token */
  maxTokens?: number;
  /** 单次请求超时（秒），上限 600 */
  timeoutSec?: number;
  /** 整次测试总预算（秒），上限 600 */
  budgetSec?: number;
  /** 额外供应商参数（如 top_p）；不能包含 model/messages/stream/temperature/max_tokens */
  extraParams?: Record<string, unknown>;
}

/** 分类测试结果：解析结果、原始响应、用量与耗时。

`ok=false` 表示**模型回复解析失败**（HTTP 仍是 200，因为调用本身成功且已计费）；
这时 `raw_response` 与 `error` 一定同时返回，页面必须把两者都显示出来。 */
export interface MixcutClassifyTestOut {
  /** 模型回复是否解析成功；false 时看 error 与 rawResponse */
  ok: boolean;
  /** 实际使用的平台模型 id */
  model?: string;
  /** 解析后的建议；ok=false 时为 null */
  result?: MixcutClassifyParsedOut | null;
  /** 模型原始回复 */
  rawResponse?: string;
  /** 上游 finish_reason */
  finishReason?: string;
  /** token 用量 */
  usage?: MixcutClassifyUsageOut;
  /** 模型调用耗时（毫秒） */
  elapsedMs?: number;
  /** 解析失败原因；ok=true 时为空 */
  error?: string;
}

/** MixcutClassifyUsageOut */
export interface MixcutClassifyUsageOut {
  /** 输入 token */
  promptTokens?: number;
  /** 输出 token */
  completionTokens?: number;
  /** 合计 token */
  totalTokens?: number;
}

/** MixcutCutOut */
export interface MixcutCutOut {
  id: string;
  index: number;
  status: string;
  picks?: MixcutPickOut[];
  render?: MixcutRenderOut | null;
  thumbnailUrl?: string | null;
  reviewDecision?: string;
  reviewReason?: string;
  reviewedAt?: string | null;
}

/** 一条识别文本 cue：时间点只读，只有文本可编辑。 */
export interface MixcutCutSubtitleCueOut {
  startSec: number;
  endSec: number;
  text: string;
}

/** 审片字幕文本：时间点 + 文本 + 版本/编辑人；`editable` 由后端判定。 */
export interface MixcutCutSubtitleOut {
  cutId: string;
  orderId: string;
  mode: "auto" | "manual" | "none";
  editable: boolean;
  version: number;
  editedBy?: string;
  editedAt?: string | null;
  cues?: MixcutCutSubtitleCueOut[];
}

/** 保存审片字幕文本：只接受版本号与等长文本数组（时间点不可改）。 */
export interface MixcutCutSubtitleUpdateIn {
  expectedVersion: number;
  texts: string[];
}

/** 素材去重：视觉扰动强度六档（主）+ 口播去重（C）。

旧字段 `overlap`（源区间重合率闸门）与 `visual`（画面扰动开关）**已废弃**：
仅用于解析旧配置，不再参与选材/UI。旧配置里 `visual=true` 且未显式给
`visualLevel` 时归一为 `strongest`（保留旧全强度扰动）；显式 `visualLevel`
（包括 `none`）优先，不被旧字段覆盖。 */
export interface MixcutDedupe {
  /** 视觉扰动强度六档：none=无 effects、无倍速；weakest/weak/mid/strong/strongest 按最强档的 20/40/60/80/100% 幅度缩放（最强=放大 7–10%、旋转 0.3–0.6°、调色、提速 2–3%）。 */
  visualLevel?: "none" | "weakest" | "weak" | "mid" | "strong" | "strongest";
  /** 已废弃：旧源区间重合率闸门，仅保留解析兼容，不再参与选材。 */
  overlap?: "none" | "weakest" | "weak" | "mid" | "strong" | "strongest";
  /** 已废弃：旧画面扰动开关，仅保留解析兼容；visual=true 且未显式给 visualLevel 时归一为 strongest。 */
  visual?: boolean;
  voiceover?: "off" | "standard" | "strict";
}

/** MixcutDraftLimitsOut */
export interface MixcutDraftLimitsOut {
  assetMaxUsesPerOrder?: number;
  cutMaxDurationSec?: number | null;
}

/** MixcutEstimateIn */
export interface MixcutEstimateIn {
  productId: string;
  frameworkId?: string | null;
  config?: MixcutOrderConfig | null;
  cutCount?: number;
  previewSeed?: string | null;
}

/** MixcutEstimateOut */
export interface MixcutEstimateOut {
  maxCuts: number;
  previewSeed: string;
  segments?: MixcutSegmentEstimateOut[];
  shortages?: MixcutShortageOut[];
  minDurationSec?: number | null;
  maxDurationSec?: number | null;
  cutMaxDurationSec?: number | null;
  voiceover?: MixcutVoiceoverStatusOut | null;
  globalCutMaxDurationSec?: number | null;
}

/** 复制文件夹：新目录 + 目录结构 + 其中引用的新引用。 */
export interface MixcutFolderCopyIn {
  productId?: string;
  parentId?: string;
  name?: string | null;
}

/** MixcutFolderCopyOut */
export interface MixcutFolderCopyOut {
  folder: MixcutFolderOut;
  copiedFolders: number;
  copiedAssets: number;
  skipped: number;
}

/** MixcutFolderIn */
export interface MixcutFolderIn {
  productId: string;
  parentId?: string;
  name: string;
  sortOrder?: number;
}

/** MixcutFolderOut */
export interface MixcutFolderOut {
  id: string;
  productId: string;
  parentId?: string;
  name: string;
  sortOrder: number;
  assetCount?: number;
}

/** MixcutFolderPatchIn */
export interface MixcutFolderPatchIn {
  name?: string | null;
  parentId?: string | null;
  sortOrder?: number | null;
}

/** MixcutFrameworkConfig */
export interface MixcutFrameworkConfig {
  schemaVersion?: 2;
  segments: MixcutSegment[];
  limits?: MixcutFrameworkLimits;
  settings?: Record<string, unknown>;
  dedupe?: MixcutDedupe;
  sourceReportId?: string;
  sourceTitle?: string;
}

/** MixcutFrameworkIn */
export interface MixcutFrameworkIn {
  name: string;
  config: MixcutFrameworkConfig;
}

/** MixcutFrameworkLimits */
export interface MixcutFrameworkLimits {
  assetMaxUsesPerOrder?: number;
  cutMaxDurationSec?: number | null;
}

/** MixcutFrameworkOut */
export interface MixcutFrameworkOut {
  id: string;
  name: string;
  ownerId: string;
  config: MixcutFrameworkConfig;
  createdAt: string;
  updatedAt: string;
  lastUsedAt?: string | null;
}

/** MixcutFrameworkPatchIn */
export interface MixcutFrameworkPatchIn {
  name?: string | null;
  config?: MixcutFrameworkConfig | null;
}

/** 混剪成片库的一条已通过、已入库成片。 */
export interface MixcutLibraryCutOut {
  cutId: string;
  orderId: string;
  orderTitle: string;
  cutIndex: number;
  productId?: string;
  productName?: string;
  generatedAt?: string | null;
  durationSec?: number | null;
  sizeBytes?: number;
  coverUrl?: string | null;
}

/** 成片库列表：分页 + 当前可见成片里出现过的产品（筛选项）。 */
export interface MixcutLibraryPageOut {
  items?: MixcutLibraryCutOut[];
  total?: number;
  page?: number;
  pageSize?: number;
  products?: MixcutLibraryProductOut[];
}

/** 成片库可选的产品筛选项。 */
export interface MixcutLibraryProductOut {
  id: string;
  name: string;
}

/** 只读的运维范围限制：配方编辑器拿它当输入上界。

只回传一个值：成片时长上限。前端按整数取整后当 `max` 用；缺失/旧后端
404 时按「暂时拿不到全局上限」处理。 */
export interface MixcutLimitsOut {
  cutMaxDurationSec: number;
}

/** 工单配乐：引用素材库音频，渲染时循环裁剪后与原声混音。 */
export interface MixcutMusic {
  assetId: string;
  name?: string;
  volume?: number;
}

/** MixcutOrderConfig */
export interface MixcutOrderConfig {
  schemaVersion?: 2;
  segments: MixcutOrderSegment[];
  limits?: MixcutFrameworkLimits;
  settings?: Record<string, unknown>;
  dedupe?: MixcutDedupe;
  subtitle?: MixcutSubtitle | null;
  music?: MixcutMusic | null;
}

/** MixcutOrderIn */
export interface MixcutOrderIn {
  title?: string | null;
  productId: string;
  frameworkId?: string | null;
  config?: MixcutOrderConfig | null;
  cutCount?: number;
  previewSeed?: string | null;
  reviewerId?: string | null;
  submit?: boolean;
  reuseOrderId?: string | null;
}

/** MixcutOrderOut */
export interface MixcutOrderOut {
  id: string;
  title: string;
  ownerId: string;
  ownerName?: string | null;
  reviewerId: string;
  frameworkId: string;
  productId: string;
  status: string;
  cutCount: number;
  stateVersion?: number;
  error?: string;
  config: MixcutOrderConfig;
  segmentCounts?: MixcutSegmentCountOut[];
  cuts?: MixcutCutOut[];
  createdAt: string;
  submittedAt?: string | null;
  finishedAt?: string | null;
}

/** MixcutOrderPatchIn */
export interface MixcutOrderPatchIn {
  title?: string | null;
  config?: MixcutOrderConfig | null;
  cutCount?: number | null;
  reviewerId?: string | null;
}

/** MixcutOrderReuseOut */
export interface MixcutOrderReuseOut {
  title: string;
  reviewerId: string;
  productId: string;
  config: MixcutOrderConfig;
  cutCount: number;
}

/** MixcutOrderReviewOut */
export interface MixcutOrderReviewOut {
  order: MixcutOrderOut;
  reviews?: MixcutReviewOut[];
  approvedCount?: number;
  rejectedCount?: number;
  pendingCount?: number;
}

/** 工单里的段：在配方上叠加本单的文件夹范围与手选例外。

例外按**素材库原片 id** 记，不按引用 id：同一原片可能有多条引用（不同目录），
用户想取消的是「这条素材」，而不是某一条组织关系。 */
export interface MixcutOrderSegment {
  key: string;
  categoryId: string;
  tagIds?: string[];
  clipDurationSec?: number | null;
  speed?: number;
  volume?: number;
  transition?: "none" | "dissolve" | "flash";
  visualRequirement?: string;
  folderIds?: string[];
  includeAssetIds?: string[];
  excludeAssetIds?: string[];
}

/** 任务中心/审片队列的**轻量**工单摘要。

刻意不复用 `MixcutOrderOut`：列表轮询只传状态与计数，不带
`config/cuts/picks/renders/reviews`；「看成片」只给第一个已入库资产 id，
详情再拉全量。 */
export interface MixcutOrderSummaryOut {
  id: string;
  title: string;
  ownerId: string;
  ownerName?: string | null;
  reviewerId: string;
  reviewerName?: string | null;
  status: string;
  phase: "draft" | "queued" | "rendering" | "pending_review" | "rejected" | "cancelled" | "completed" | "failed";
  cutCount: number;
  approvedCount?: number;
  rejectedCount?: number;
  pendingCount?: number;
  queuedCount?: number;
  renderingCount?: number;
  failedCount?: number;
  firstApprovedLibraryAssetId?: string | null;
  coverUrls?: string[];
  error?: string;
  latestErrorCode?: string | null;
  createdAt: string;
  submittedAt?: string | null;
  finishedAt?: string | null;
}

/** MixcutPickOut */
export interface MixcutPickOut {
  segmentKey: string;
  categoryId: string;
  assetId: string;
  name: string;
  durationSec?: number | null;
  width?: number | null;
  height?: number | null;
  hasAudio?: boolean;
  startSec?: number | null;
  clipDurationSec?: number | null;
  categoryName?: string | null;
  speed?: number;
  volume?: number;
  transition?: "none" | "dissolve" | "flash";
  thumbnailUrl?: string | null;
}

/** 池子里的一个原片（按原片去重，带代表引用所在目录与标签）。 */
export interface MixcutPoolAssetOut {
  libraryAssetId: string;
  referenceId: string;
  name: string;
  durationSec?: number | null;
  folderId?: string;
  folderName?: string;
  tagIds?: string[];
  inScope?: boolean;
  inPool?: boolean;
}

/** 补充/取消选择器的数据源：一次只解析一段。 */
export interface MixcutPoolPreviewIn {
  productId: string;
  segment: MixcutOrderSegment;
  limit?: number;
}

/** 两组成员分开返回：范围内（取消侧）与范围外（补充侧）各自截断、各自计数。

分开是为了让「范围内」的素材不被范围外的素材挤出前 N 条：大产品 + 小范围时，
取消侧仍能拿到要取消的那几条，补充侧收窄目录/标签也确实会换一批条目。 */
export interface MixcutPoolPreviewOut {
  segmentKey: string;
  categoryId: string;
  candidateCount: number;
  eligibleCount: number;
  scopeCount?: number;
  scopeTruncated?: boolean;
  scopeAssets?: MixcutPoolAssetOut[];
  outsideCount?: number;
  outsideTruncated?: boolean;
  outsideAssets?: MixcutPoolAssetOut[];
  maxManual?: number | null;
}

/** MixcutProductIn */
export interface MixcutProductIn {
  name: string;
  sortOrder?: number;
}

/** MixcutProductOut */
export interface MixcutProductOut {
  id: string;
  name: string;
  sortOrder: number;
  archived?: boolean;
  assetCount?: number;
  folderCount?: number;
  videoCount?: number;
  imageCount?: number;
  totalDurationSec?: number;
  createdAt?: string | null;
  updatedAt?: string | null;
  previewAssets?: MixcutProductPreviewOut[];
}

/** MixcutProductPatchIn */
export interface MixcutProductPatchIn {
  name?: string | null;
  sortOrder?: number | null;
  archived?: boolean | null;
}

/** 产品卡上的视频缩略图（取最近加入、可用且有封面的视频）。 */
export interface MixcutProductPreviewOut {
  referenceId: string;
  name: string;
  durationSec?: number | null;
  coverUrl?: string | null;
}

/** 某个目标位置已经引用过的素材库原片 id（去重、按 id 升序、不分页）。

只给 id、不给元数据：调用方（素材选择器）只拿它做「已在该位置」的
排除/禁用判断，返回整行会把几千条引用的响应白白放大一个数量级。 */
export interface MixcutReferencedIdsOut {
  libraryAssetIds: string[];
  total: number;
}

/** MixcutRemovedOut */
export interface MixcutRemovedOut {
  removed: boolean;
}

/** 一次渲染失败的可读错误详情（受权限约束）。 */
export interface MixcutRenderErrorOut {
  renderId: string;
  cutId: string;
  orderId: string;
  attempt: number;
  code?: string;
  message?: string;
  stage?: string;
  exitCode?: number | null;
  stderrTail?: string | null;
  createdAt?: string | null;
}

/** MixcutRenderOut */
export interface MixcutRenderOut {
  id: string;
  attempt: number;
  kind?: "review" | "final";
  status: string;
  progress: number;
  videoUrl?: string | null;
  libraryAssetId?: string;
  durationSec?: number | null;
  error?: string;
  errorCode?: string;
}

/** MixcutReviewBatchOut */
export interface MixcutReviewBatchOut {
  results?: MixcutReviewResultOut[];
}

/** MixcutReviewIn */
export interface MixcutReviewIn {
  decision: "approve" | "reject";
  reason?: string;
  onReject?: "remake" | "discard" | null;
}

/** MixcutReviewOut */
export interface MixcutReviewOut {
  id: string;
  orderId: string;
  cutId: string;
  renderId: string;
  reviewerId: string;
  decision: string;
  reason: string;
  createdAt: string;
}

/** MixcutReviewResultOut */
export interface MixcutReviewResultOut {
  cutId: string;
  ok: boolean;
  message?: string;
}

/** MixcutReviewerOut */
export interface MixcutReviewerOut {
  id: string;
  name: string;
}

/** 框架里的段：类别是硬边界，标签是软边界（空 = 不按标签过滤，多选 = 组内 OR）。 */
export interface MixcutSegment {
  key: string;
  categoryId: string;
  tagIds?: string[];
  clipDurationSec?: number | null;
  speed?: number;
  volume?: number;
  transition?: "none" | "dissolve" | "flash";
  visualRequirement?: string;
}

/** 工单详情里的段池规模：只给数量，不回传大池。 */
export interface MixcutSegmentCountOut {
  segmentKey: string;
  libraryAssetCount: number;
}

/** 单段估算：候选数、补充/取消数、按本段单独能出几条、缺口。 */
export interface MixcutSegmentEstimateOut {
  segmentKey: string;
  categoryId: string;
  candidateCount: number;
  includeCount?: number;
  excludeCount?: number;
  maxCuts: number;
  shortage?: number;
  minDurationSec?: number | null;
  maxDurationSec?: number | null;
}

/** 某一段不够用：`available` 是去重后可用的原片数，缺口 = 条数 - 可出条数。 */
export interface MixcutShortageOut {
  segmentKey: string;
  available: number;
  missing?: number;
  reason?: string;
}

/** 工单字幕（ADR-0006 / ADR-0016）：文本随 config 存，渲染时烧录。

`mode` 缺省 `manual`：旧数据（无 mode 字段）按人工字幕读取，行为不变；
`mode="auto"` 表示自动字幕（素材语音转写，渲染时生成 SRT）。
`asr_model_version` / `asr_language` 仅由服务端在 auto 模式固化写入
（建单 / 改草稿时），请求里的值不被信任。
`content` 在**列表响应**里会被剥离为 None（保留 format/name），避免每页
12 条 × 200KB 的体积；详情/审片仍返回完整文本。 */
export interface MixcutSubtitle {
  mode?: "manual" | "auto";
  format?: "srt" | "text";
  content?: string | null;
  name?: string;
  asrModelVersion?: string | null;
  asrLanguage?: string | null;
}

/** MixcutTagCreateIn */
export interface MixcutTagCreateIn {
  name: string;
  sortOrder?: number;
  categoryId: string;
}

/** MixcutTagOut */
export interface MixcutTagOut {
  id: string;
  categoryId: string;
  name: string;
  sortOrder: number;
  assetCount: number;
  frameworkCount?: number;
}

/** 任务中心分页 + 各 phase 计数（计数忽略当前 phase 过滤）。 */
export interface MixcutTaskCenterPageOut {
  items?: MixcutOrderSummaryOut[];
  total?: number;
  page?: number;
  pageSize?: number;
  phaseCounts?: Record<string, number>;
}

/** MixcutTaxonomyNameIn */
export interface MixcutTaxonomyNameIn {
  name: string;
  sortOrder?: number;
}

/** MixcutTaxonomyOut */
export interface MixcutTaxonomyOut {
  categories?: MixcutCategoryOut[];
  tags?: MixcutTagOut[];
  unclassified?: number;
}

/** MixcutTaxonomyPatchIn */
export interface MixcutTaxonomyPatchIn {
  name?: string | null;
  sortOrder?: number | null;
}

/** 语音转写准备（口播去重/自动字幕共用）：与 estimate/create 同一产品/框架/config 解析路径。 */
export interface MixcutVoiceoverPrepareIn {
  productId: string;
  frameworkId?: string | null;
  config?: MixcutOrderConfig | null;
  retryFailed?: boolean;
}

/** prepare 的计数与状态；`enabled` = 口播去重 ≠ off 或 自动字幕开。

重复 POST 同一请求即可轮询。 */
export interface MixcutVoiceoverStatusOut {
  enabled: boolean;
  model: string;
  modelVersion: string;
  language: string;
  total?: number;
  succeeded?: number;
  pending?: number;
  running?: number;
  failed?: number;
  noAudio?: number;
  ready?: boolean;
  enqueued?: number;
  failedAssetIds?: string[];
  failedTruncated?: boolean;
}

/** 口播词表一行：错误形式 → 正确形式；歧义项备注「待确认」。

只读展示用，不参与判重、不写入 ASR prompt（ADR-0010 决策 5）。 */
export interface MixcutVoiceoverTermOut {
  wrong: string;
  correct: string;
  note?: string;
}

/** ModelChainIn */
export interface ModelChainIn {
  models?: string[];
}

/** OkOut */
export interface OkOut {
  ok?: boolean;
}

/** OrgOptionOut */
export interface OrgOptionOut {
  id: string;
  name: string;
}

/** OrgOptionsOut */
export interface OrgOptionsOut {
  teams?: OrgOptionOut[];
  groups?: OrgOptionOut[];
  users?: OrgOptionOut[];
}

/** 建封装：一次挑一组素材（同产品同颜色的多个视角）。 */
export interface PackIn {
  name?: string;
  assetIds: string[];
}

/** 包成员：模板库只读它来判断「这个包能填哪几格」。 */
export interface PackMemberOut {
  id: string;
  name: string;
  kind: string;
  coverUrl?: string | null;
  tagIds?: string[];
  deleted?: boolean;
}

/** 详情：带成员明细，供预览与取图。 */
export interface PackOut {
  id: string;
  name: string;
  coverUrl?: string | null;
  memberCount?: number;
  stateVersion?: number;
  tagIds?: string[];
  members?: PackMemberOut[];
}

/** 改封装。两个字段都可选，**传哪个改哪个**（`None` = 不动）。

分成两个独立字段而不是「整包覆盖」：改名和换成员是两件事，
强制调用方每次都把成员列表原样回传，会在并发编辑时把别人的改动冲掉。 */
export interface PackPatchIn {
  name?: string | null;
  assetIds?: string[] | null;
  expectedVersion?: number | null;
}

/** 列表用的摘要：不含成员明细，省流量。 */
export interface PackSummaryOut {
  id: string;
  name: string;
  coverUrl?: string | null;
  memberCount?: number;
  stateVersion?: number;
  tagIds?: string[];
}

/** PasswordChangeIn */
export interface PasswordChangeIn {
  /** 当前密码 */
  oldPassword: string;
  /** 新密码；至少 10 位，不能是纯数字，且不能与当前密码相同 */
  newPassword: string;
}

/** 口令策略下发。**文案也由后端给**：前端四处表单不该各拼一份。 */
export interface PasswordPolicyOut {
  /** 最短长度 */
  minLength: number;
  /** 最长长度 */
  maxLength: number;
  /** 是否禁止纯数字 */
  forbidAllNumeric: boolean;
  /** 是否禁止与用户名相同；当前未启用，前端按 false 处理 */
  forbidSameAsUsername: boolean;
  /** 可直接展示的一句话，前端不要自己拼 */
  message: string;
}

/** PermissionCatalogOut */
export interface PermissionCatalogOut {
  /** 按分组组织的全部权限点，角色编辑界面直接渲染 */
  groups?: PermissionGroupOut[];
  /** 权限点总数 */
  total?: number;
}

/** 个人例外（`effect='deny'`）的整组替换入参。

与 `PermissionsIn` 分开命名：同一张表、两个方向，混用一个类会让调用方
以为「传空数组 = 清空他的权限」，而它清的是**例外**。 */
export interface PermissionExceptionsIn {
  /** 对这个账号单独关闭的权限码（整组替换）。只接受目录里的具体码：不接受通配（`task:*` 的「关掉」没有唯一解释），也不接受 `identity:*` */
  exceptions?: string[];
}

/** PermissionGroupOut */
export interface PermissionGroupOut {
  /** 分组名，如「任务」「身份」 */
  group: string;
  /** 该组下的权限点 */
  items?: PermissionOut[];
}

/** 一个权限码的一个来源层。`kind` 是开放枚举：加层不用改这个形状。 */
export interface PermissionOriginOut {
  /** 来源类型：team / group / user（个人层）/ role */
  kind: string;
  /** 来源实体 id（team 为空） */
  id?: string;
  /** 来源实体名称（team 固定为「团队」） */
  name?: string;
}

/** PermissionOut */
export interface PermissionOut {
  /** 权限码，如 `task:create` */
  code: string;
  /** 权限名称 */
  name: string;
  /** 权限说明 */
  description?: string;
  /** 页面权限关联的接口权限码（只有页面项有）。前端用它把「页面 → 接口」的层级画出来，而不是让人从描述文字里读 */
  requires?: string[];
  /** 页面路由（如 `/tasks`）；只有页面项有 */
  route?: string;
}

/** 某个权限码由哪几层给到。空 `layers` = 目录外（只可能出现在例外里）。 */
export interface PermissionSourceOut {
  /** 权限码 */
  code: string;
  /** 给出这个码的全部来源 */
  layers?: PermissionOriginOut[];
}

/** 一个分组，以及它的成员（成员顺序按账号排序，前端不再排）。 */
export interface PermissionTreeGroupOut {
  /** 小组 ID */
  id: string;
  /** 小组名称 */
  name: string;
  /** 组内成员 */
  members?: PermissionTreeUserOut[];
}

/** 「分组 → 用户」的完整树。

为什么单独一个接口，而不是让前端用「小组列表 + 用户列表」拼：
用户列表是分页的，拼出来的树在人多时会**静默少人**，而看的人以为
那就是全部。这里一次给全，没有分页参数。 */
export interface PermissionTreeOut {
  groups?: PermissionTreeGroupOut[];
  /** 不属于任何分组的账号 */
  ungrouped?: PermissionTreeUserOut[];
}

/** 树上的一个账号：只够画一行，不含权限。 */
export interface PermissionTreeUserOut {
  /** 用户 ID */
  id: string;
  /** 账号 */
  username: string;
  /** 昵称 */
  displayName?: string;
  /** 是否启用（停用的排后面并置灰） */
  isActive?: boolean;
}

/** 团队 / 小组 / 个人三层共用的「整组替换」入参。

三层共用一份形状不是偷懒：写接口的守卫、权限码合法性校验、以及前端的
权限勾选组件对三层完全一样，分成三个类只会让「改了一处忘两处」变大概率事件。 */
export interface PermissionsIn {
  /** 整组替换；传空数组即清空。出现未登记的权限码会被拒绝 */
  permissions?: string[];
}

/** PlatformOut */
export interface PlatformOut {
  id: string;
  label: string;
  accountCount?: number;
  reportSupported?: boolean;
  ok?: boolean;
}

/** PrecheckSegmentIn */
export interface PrecheckSegmentIn {
  key?: string;
  content?: string;
  subtitle?: string;
  visual?: string;
}

/** `PATCH /identity/me` 的自助可写字段。

刻意**不含** `is_active`：停用是管理动作，用户误点一下就把自己锁在门外，
而恢复只有管理员一个入口。自助路径能改的只有「展示信息」。 */
export interface ProfileUpdateIn {
  /** 昵称 */
  displayName?: string | null;
  /** 邮箱；传 null 清空 */
  email?: string | null;
  /** 当前密码；仅当本次要修改邮箱时必填 */
  currentPassword?: string | null;
  /** 头像 URL；传 null 清空 */
  avatarUrl?: string | null;
  /** 手机号；传 null 清空 */
  phone?: string | null;
  /** 职务；传 null 清空 */
  position?: string | null;
  /** AI 工作台账号；传空串清空 */
  workbenchUsername?: string | null;
  /** AI 工作台密码；不传=不改，传空串清空 */
  workbenchPassword?: string | null;
}

/** ProviderTestOut */
export interface ProviderTestOut {
  model: string;
  finishReason?: string;
  text?: string;
  promptTokens?: number;
  completionTokens?: number;
}

/** RandomRewriteSettingsIn */
export interface RandomRewriteSettingsIn {
  model?: string;
  fallbackModel?: string;
  systemPrompt: string;
  temperature?: number;
  maxTokens?: number | null;
  extraParams?: Record<string, unknown>;
  callTimeoutSec?: number;
  totalBudgetSec?: number;
}

/** RandomRewriteSettingsOut */
export interface RandomRewriteSettingsOut {
  model: string;
  fallbackModel?: string;
  systemPrompt: string;
  temperature: number;
  maxTokens?: number | null;
  extraParams?: Record<string, unknown>;
  callTimeoutSec: number;
  totalBudgetSec: number;
}

/** 就绪状态。`checks` 说明每一项依赖的结论，status ∈ ok / degraded / down。 */
export interface ReadyOut {
  status: string;
  database: string;
  queueSize: number;
  checks?: RuntimeCheckOut[];
}

/** 供应商对**一类**参考素材的硬性限制。

与 `maxReferences` 的区别：那个是**总数**上限，这个是分类的。视频模型
常见「5 张图 + 3 段音频 = 总数 8」—— 只把总数交给前端，用户加到第 6 张图
时界面还说「还能再加」，提交才吃 400。前端按这里逐类算余量。

`maxCount = 0` 表示这一类不限（供应商没声明）。 */
export interface ReferenceLimitOut {
  maxCount?: number;
  minSide?: number;
  maxSide?: number;
  /** 参考视频/音频单段最小时长（秒）；0 表示未声明，前端按 1 秒兜底 */
  minSeconds?: number;
  /** 参考视频/音频单段最大时长（秒）；0 表示未声明，前端按 15 秒兜底 */
  maxSeconds?: number;
  /** 参考视频/音频同类合计最大时长（秒）；0 表示未声明，前端按 15 秒兜底 */
  maxTotalSeconds?: number;
}

/** RefreshIn */
export interface RefreshIn {
  /** 登录时拿到的刷新令牌 */
  refreshToken: string;
}

/** 一次驱动刷新的结果。

每一项都对应一个具体动作：哪些热生效了（`added`）、哪些要重启才生效
（`changedFiles`）、哪里坏了（`errors`）。 */
export interface RefreshOut {
  added?: string[];
  kept?: string[];
  changedFiles?: string[];
  missingHandlers?: string[];
  errors?: string[];
  operator?: string;
  refreshedAt?: string;
}

/** RenameProviderIn */
export interface RenameProviderIn {
  name: string;
}

/** 本次拆解实际使用的语音识别信息（供详情页展示与排查）。 */
export interface ReportAsrOut {
  status?: string;
  provider?: string;
  model?: string;
  modelVersion?: string;
  degraded?: boolean;
  error?: string;
}

/** 逐镜头证据引用（结论回指）。

claim 结论 / source 来源 / quote 证据原文 / verified 是否经程序核对。 */
export interface ReportEvidenceRefOut {
  claim?: string;
  source?: string;
  quote?: string;
  frameIndex?: number;
  verified?: boolean;
}

/** 运维面板「拆解结果反馈」的一行：点踩记录 + 视频标题 + 处理状态。 */
export interface ReportFeedbackAdminItemOut {
  id: string;
  reportId: string;
  itemId: string;
  itemTitle?: string;
  userId: string;
  userName?: string;
  comment?: string;
  createdAt: string;
  updatedAt: string;
  handled?: boolean;
  handledNote?: string;
  handledBy?: string;
  handledByName?: string;
  handledAt?: string | null;
}

/** 运维面板反馈列表：筛选后的条目 + 待处理/已处理总数。 */
export interface ReportFeedbackAdminListOut {
  items?: ReportFeedbackAdminItemOut[];
  openTotal?: number;
  handledTotal?: number;
}

/** 标记/撤销点踩反馈的处理状态（可带处理备注）。 */
export interface ReportFeedbackHandleIn {
  handled?: boolean;
  /** 处理备注（选填，最多 500 字） */
  note?: string;
}

/** 对拆解报告整体结果反馈：点赞或点踩（互斥二选一）；点踩可写评价（选填，最多 1000 字）。 */
export interface ReportFeedbackIn {
  /** like=点赞，dislike=点踩 */
  kind?: string;
  /** 评价文字（选填，最多 1000 字；仅点踩可填） */
  comment?: string;
}

/** 一份拆解报告的反馈汇总：全部反馈（按时间倒序）、点踩总数与点赞总数。 */
export interface ReportFeedbackListOut {
  items?: ReportFeedbackOut[];
  total?: number;
  likeTotal?: number;
}

/** 一份拆解报告上的一条反馈（点赞或点踩，含评价文字与评价人显示名）。 */
export interface ReportFeedbackOut {
  id: string;
  reportId: string;
  itemId?: string;
  userId: string;
  userName?: string;
  kind?: string;
  comment?: string;
  handled?: boolean;
  handledNote?: string;
  handledBy?: string;
  handledAt?: string | null;
  createdAt: string;
  updatedAt: string;
}

/** ReportOut */
export interface ReportOut {
  id: string;
  itemId: string;
  templateId: string;
  templateRevision?: number;
  templateName?: string;
  templateSnapshot: TeardownTemplateSpecOut;
  status: "queued" | "running" | "succeeded" | "failed";
  stage: string;
  errorMessage?: string;
  createdAt: string;
  finishedAt?: string | null;
  models?: string;
  usage?: number | null;
  contractDigest?: string;
  usageDetail?: TeardownReportUsageOut | null;
  progressPct?: number;
  shotsDone?: number;
  shotsTotal?: number;
  result?: ReportResultOut | null;
  warnings?: string[];
}

/** ReportResultOut */
export interface ReportResultOut {
  transcriptLanguage?: string;
  translated?: boolean;
  asr?: ReportAsrOut;
  transcriptSegments?: TranscriptSegmentOut[];
  shots?: ReportShotOut[];
  structureSegments?: StructureSegmentOut[];
  videoFields?: VideoFieldValueOut[];
  videoTags?: VideoTagGroupValueOut[];
  warnings?: string[];
  manualEdits?: TeardownManualEditsOut | null;
  splitShots?: ReportSplitRecordOut[];
}

/** ReportShotOut */
export interface ReportShotOut {
  index: number;
  shotId?: string;
  startSec: number;
  endSec: number;
  segmentIndex?: number;
  transcriptOriginal?: string;
  transcriptZh?: string;
  transcriptLines?: ReportTranscriptLineOut[];
  onScreenText?: string[];
  provenSellingPoints?: string;
  functionTags?: TagRefOut[];
  fields?: Record<string, string>;
  elements?: Record<string, string>;
  evidenceRefs?: ReportEvidenceRefOut[];
  keyframeSeed?: string;
  keyframeUrl?: string;
  visionFailed?: boolean;
}

/** 单镜头重新拆解记录：原镜头按断点拆成哪些新镜头。 */
export interface ReportSplitRecordOut {
  parentShotId?: string;
  parentIndex?: number;
  shotIds?: string[];
  breakpoints?: number[];
}

/** ReportTagUpdateIn */
export interface ReportTagUpdateIn {
  videoTags?: VideoTagSelectionIn[] | null;
  shotFunctionTags?: ShotFunctionTagsIn[] | null;
  segmentTags?: SegmentTagIn[] | null;
}

/** 逐句台词行（带说话人/声线标注，可在报告页人工修改）。 */
export interface ReportTranscriptLineOut {
  startSec?: number;
  endSec?: number;
  original?: string;
  zh?: string;
  speaker?: string;
  voice?: string;
  speakerLabel?: string;
}

/** ResetPasswordIn */
export interface ResetPasswordIn {
  /** 管理员设置的新密码；至少 10 位，不能是纯数字 */
  newPassword: string;
}

/** 一个可选的指标：键（调 /dimension 用）与展示名。 */
export interface ReviewAlignOptionOut {
  key: string;
  label: string;
}

/** 一个维度 + 它允许对齐的指标。

必须带**指标键**：像「手法·中段」的指标从不进 findings，前端只能从这里拿到
`metric` 参数，否则拼不出 /review/dimension 的请求。 */
export interface ReviewAlignmentOut {
  key: string;
  name: string;
  metrics?: ReviewAlignOptionOut[];
}

/** ReviewChecklistOut */
export interface ReviewChecklistOut {
  caseValid?: boolean;
  originalOk?: boolean;
  frameworkMatch?: boolean;
  audienceMatch?: boolean;
  hook3s?: boolean;
  ctaProduct?: boolean;
}

/** ReviewChecklistPatchIn */
export interface ReviewChecklistPatchIn {
  caseValid?: boolean | null;
  originalOk?: boolean | null;
  frameworkMatch?: boolean | null;
  audienceMatch?: boolean | null;
  hook3s?: boolean | null;
  ctaProduct?: boolean | null;
}

/** ReviewCommentIn */
export interface ReviewCommentIn {
  segmentKey?: string;
  field: "voiceover" | "visual" | "subtitle" | "case" | "framework";
  issue: string;
  suggestion?: string;
}

/** ReviewCommentOut */
export interface ReviewCommentOut {
  id: string;
  reviewId?: string;
  versionId?: string;
  segmentKey?: string;
  field?: string;
  issue?: string;
  suggestion?: string;
  authorId?: string;
  authorName?: string;
  createdAt: string;
}

/** 单片逐日：消耗与前 3 秒留存。 */
export interface ReviewDailyPointOut {
  statDate: string;
  cost?: number;
  pay?: number;
  roi?: number | null;
  plays?: number;
  rate3s?: number | null;
}

/** ReviewDecisionIn */
export interface ReviewDecisionIn {
  decision: "approved" | "returned";
  summaryNote?: string;
}

/** 一个维度 × 一个指标的全部取值。 */
export interface ReviewDimensionOut {
  dimension: string;
  dimensionName: string;
  metric: string;
  metricName: string;
  startDate: string;
  endDate: string;
  minCost: number;
  poolN?: number;
  poolCost?: number;
  base?: number | null;
  terms?: ReviewTermOut[];
}

/** 新建一条实验建议。 */
export interface ReviewExperimentCreateIn {
  title: string;
  hypothesis?: string;
  sourceDimension?: string;
  sourceTerm?: string;
  sourceMetric?: string;
  sourceLift?: number | null;
  owner?: string;
  itemIds?: string[];
}

/** 实验关联的成片引用。 */
export interface ReviewExperimentItemOut {
  id: string;
  name: string;
}

/** 内容实验台账一条：建议 → 采纳 → 结果。 */
export interface ReviewExperimentOut {
  id: string;
  title: string;
  hypothesis?: string;
  status: string;
  owner?: string;
  sourceDimension?: string;
  sourceDimensionName?: string;
  sourceTerm?: string;
  sourceMetric?: string;
  sourceMetricName?: string;
  sourceLift?: number | null;
  adoptedAt?: string | null;
  resultNote?: string;
  createdBy?: string;
  createdAt: string;
  updatedAt: string;
  items?: ReviewExperimentItemOut[];
  result?: ReviewExperimentResultOut;
}

/** 关联成片在日期区间内的聚合表现（口径与复盘一致）。 */
export interface ReviewExperimentResultOut {
  n?: number;
  cost?: number;
  metrics?: Record<string, number | null>;
}

/** 修改实验：只传要改的字段（itemIds 传了就整体替换关联成片）。 */
export interface ReviewExperimentUpdateIn {
  title?: string | null;
  hypothesis?: string | null;
  status?: string | null;
  owner?: string | null;
  resultNote?: string | null;
  itemIds?: string[] | null;
}

/** 漏斗一环：绝对量 + 相对上一环的留存。 */
export interface ReviewFunnelStepOut {
  key: string;
  label: string;
  value?: number;
  keepRate?: number | null;
}

/** ReviewGatesOut */
export interface ReviewGatesOut {
  caseVideo?: boolean;
  framework?: boolean;
  script?: boolean;
}

/** ReviewGatesPatchIn */
export interface ReviewGatesPatchIn {
  caseVideo?: boolean | null;
  framework?: boolean | null;
  script?: boolean | null;
}

/** 单片诊断：漏斗 + 段落时间轴 + 逐日 + 内容特征。 */
export interface ReviewItemOut {
  itemId: string;
  yytVideoId?: string;
  videoName?: string;
  reportId?: string;
  templateRevision?: number;
  durationSec?: number;
  teamName?: string;
  groupName?: string;
  authorName?: string;
  cate2?: string;
  cate3?: string;
  launchStatusText?: string;
  tags?: string[][];
  formTags?: string[];
  openTags?: string[];
  midTags?: string[];
  endTags?: string[];
  contentDirection?: string;
  hook5s?: string;
  shotCount?: number;
  first3ShotCount?: number;
  avgShotSec?: number;
  cost?: number;
  pay?: number;
  roi?: number | null;
  funnel?: ReviewFunnelStepOut[];
  segments?: ReviewSegmentOut[];
  daily?: ReviewDailyPointOut[];
}

/** 成片引用：id 用于调单片诊断，name 是可读的成片名（内容人认得出）。 */
export interface ReviewItemRefOut {
  id: string;
  name: string;
}

/** ReviewOrderCountsOut */
export interface ReviewOrderCountsOut {
  total?: number;
  pending?: number;
  recheck?: number;
  returned?: number;
  approved?: number;
}

/** ReviewOrderDetailOut */
export interface ReviewOrderDetailOut {
  id: string;
  code: string;
  scriptId: string;
  scriptTitle?: string;
  versionId: string;
  versionNo?: number;
  qId?: string;
  qCode?: string;
  frameworkCode?: string;
  roundNo?: number;
  status?: string;
  assigneeId?: string;
  assigneeName?: string;
  submittedBy?: string;
  submittedByName?: string;
  submittedAt?: string | null;
  firstOpenedAt?: string | null;
  finishedAt?: string | null;
  summaryNote?: string;
  commentCount?: number;
  createdAt: string;
  updatedAt: string;
  gates?: ReviewGatesOut;
  checklist?: ReviewChecklistOut;
  version?: ContentScriptVersionOut | null;
  comments?: ReviewCommentOut[];
  history?: ReviewOrderSummaryOut[];
}

/** ReviewOrderGatesUpdateIn */
export interface ReviewOrderGatesUpdateIn {
  gates?: ReviewGatesPatchIn | null;
  checklist?: ReviewChecklistPatchIn | null;
}

/** ReviewOrderListOut */
export interface ReviewOrderListOut {
  items?: ReviewOrderSummaryOut[];
  total?: number;
  page?: number;
  pageSize?: number;
  counts?: ReviewOrderCountsOut;
}

/** ReviewOrderSummaryOut */
export interface ReviewOrderSummaryOut {
  id: string;
  code: string;
  scriptId: string;
  scriptTitle?: string;
  versionId: string;
  versionNo?: number;
  qId?: string;
  qCode?: string;
  frameworkCode?: string;
  roundNo?: number;
  status?: string;
  assigneeId?: string;
  assigneeName?: string;
  submittedBy?: string;
  submittedByName?: string;
  submittedAt?: string | null;
  firstOpenedAt?: string | null;
  finishedAt?: string | null;
  summaryNote?: string;
  commentCount?: number;
  createdAt: string;
  updatedAt: string;
}

/** 概览：池基线 + 显著结论（只含置信区间不含 1.0 的）。 */
export interface ReviewOverviewOut {
  pool: ReviewPoolOut;
  findings?: ReviewTermOut[];
  findingDimensions?: string[];
  alignment?: ReviewAlignmentOut[];
  notices?: string[];
}

/** 复盘池基线：区间、门槛、样本量与各指标加权值。 */
export interface ReviewPoolOut {
  startDate: string;
  endDate: string;
  minCost: number;
  n?: number;
  cost?: number;
  metrics?: Record<string, number | null>;
}

/** 段落时间轴一段。 */
export interface ReviewSegmentOut {
  label: string;
  stage?: string;
  startSec?: number;
  endSec?: number;
}

/** 某个维度取值在一个指标上的表现。 */
export interface ReviewTermOut {
  term: string;
  dimension?: string;
  dimensionName?: string;
  metric?: string;
  metricName?: string;
  n?: number;
  cost?: number;
  value?: number | null;
  base?: number | null;
  lift?: number | null;
  ciLow?: number | null;
  ciHigh?: number | null;
  significant?: boolean;
  consistentSlices?: number;
  totalSlices?: number;
  weeklyLift?: number[];
  items?: ReviewItemRefOut[];
}

/** 吊销会话的结果。两个「踢下线」类接口都返回这个形状。 */
export interface RevokedSessionsOut {
  /** 本次吊销的会话数；已经失效的会话不计入 */
  revoked: number;
}

/** RewriteDebugIn */
export interface RewriteDebugIn {
  templateKey: string;
  version?: number | null;
  model?: string;
  fallbackModel?: string;
  systemPrompt: string;
  temperature?: number;
  maxTokens?: number | null;
  extraParams?: Record<string, unknown>;
  callTimeoutSec?: number;
  totalBudgetSec?: number;
}

/** RewriteDebugOptionsOut */
export interface RewriteDebugOptionsOut {
  templates?: DebugTemplateOut[];
  defaultSystemPrompt: string;
  defaultTemperature: number;
  maxSourceChars: number;
  currentSettings: RandomRewriteSettingsOut;
  customized?: boolean;
}

/** RewriteDebugOut */
export interface RewriteDebugOut {
  ok: boolean;
  error?: string;
  requestedModel?: string;
  systemPrompt: string;
  userPayload: string;
  requestParams?: Record<string, unknown>;
  rawOutput?: string;
  rewrittenTexts?: Record<string, string>;
  finalPrompt?: string;
  referenceLibraryIds?: string[];
  textLibraryIds?: string[];
  compiledParams?: Record<string, unknown>;
  promptLength?: number;
  promptLimit?: number;
  capability?: string;
  llmModel?: string;
  llmPlatformModel?: string;
  finishReason?: string;
  usage?: RewriteDebugUsageOut;
  latencyMs?: number;
  syntheticSlots?: string[];
}

/** RewriteDebugUsageOut */
export interface RewriteDebugUsageOut {
  promptTokens?: number;
  completionTokens?: number;
  totalTokens?: number;
}

/** 用户出参里内嵌的角色摘要。 */
export interface RoleBriefOut {
  /** 角色 ID */
  id: string;
  /** 角色标识，如 `editor` */
  code: string;
  /** 角色名称 */
  name: string;
  /** 是否超级管理员角色（权限展开为 `*`） */
  isSuperuser?: boolean;
}

/** RoleCreateIn */
export interface RoleCreateIn {
  /** 角色标识，唯一且不可改 */
  code: string;
  /** 角色名称 */
  name: string;
  /** 角色说明 */
  description?: string;
  /** 权限码列表 */
  permissions?: string[];
  /** 仅超级管理员可设置 */
  isSuperuser?: boolean;
}

/** 分层权限明细里的一段：这条权限来自哪个角色。

`roles` 那份合并集合说不清「是哪个角色给的」，而「去哪撤」正需要这个 ——
所以额外给一份按角色拆开的明细。 */
export interface RoleLayerOut {
  /** 角色 ID */
  id: string;
  /** 角色标识 */
  code: string;
  /** 角色名称 */
  name: string;
  /** 该角色授予的权限码 */
  permissions?: string[];
  /** 除本人外还挂着这个角色的人数（影响面） */
  userCount?: number;
}

/** RoleOut */
export interface RoleOut {
  /** 角色 ID */
  id: string;
  /** 角色标识，唯一；内置角色不可改 */
  code: string;
  /** 角色名称 */
  name: string;
  /** 角色说明 */
  description?: string;
  /** 持有即展开为 `*`，拥有全部权限 */
  isSuperuser?: boolean;
  /** 内置角色：不可删除 */
  isBuiltin?: boolean;
  /** 排序值，小的在前 */
  sortOrder?: number;
  /** 创建时间（UTC） */
  createdAt: string;
  /** 角色拥有的权限码 */
  permissions?: string[];
  /** 使用该角色的用户数 */
  userCount?: number;
  /** 已失效的权限码（权限点被删或改名后残留） */
  orphanedPermissions?: string[];
}

/** RolePermissionsIn */
export interface RolePermissionsIn {
  /** 整组替换；出现未登记的权限码会被拒绝 */
  permissions?: string[];
}

/** RoleUpdateIn */
export interface RoleUpdateIn {
  /** 角色名称 */
  name?: string | null;
  /** 角色说明 */
  description?: string | null;
  /** 仅超级管理员可设置 */
  isSuperuser?: boolean | null;
}

/** RuntimeCheckOut */
export interface RuntimeCheckOut {
  name: string;
  ok: boolean;
  detail: string;
  required?: boolean;
}

/** SaveProviderIn */
export interface SaveProviderIn {
  name: string;
  baseUrl: string;
  apiKey?: string;
  models?: LlmModelOut[];
}

/** ScriptBodyIn */
export interface ScriptBodyIn {
  title?: string;
  summary?: string;
  shots?: ScriptShotIn[];
  videoPrompt?: string;
  referenceSlots?: ScriptReferenceSlotIn[];
  qualityIssues?: string[];
}

/** ScriptBriefIn */
export interface ScriptBriefIn {
  productName?: string;
  sellingPoints?: string;
  audience?: string;
  extra?: string;
  durationSec?: number;
  /** 复刻的连续镜头序号（1 起） */
  shotIndices?: number[];
  /** 复刻的镜头稳定编号 */
  shotIds?: string[];
  insightNotes?: string[];
}

/** ScriptReferenceSlotIn */
export interface ScriptReferenceSlotIn {
  index?: number;
  role?: string;
  note?: string;
}

/** 脚本分镜的一句台词及说话人标签（供下游提示词逐句归属）。 */
export interface ScriptShotDialogueIn {
  speaker?: string;
  text?: string;
}

/** ScriptShotIn */
export interface ScriptShotIn {
  index?: number;
  durationSec?: number;
  voiceover?: string;
  visualPrompt?: string;
  speaker?: string;
  dialogue?: ScriptShotDialogueIn[];
}

/** SegmentTagIn */
export interface SegmentTagIn {
  segmentIndex: number;
  tagId?: string | null;
}

/** 一条登录会话。前端「我的登录设备」列表用它。 */
export interface SessionOut {
  /** 会话 ID，踢下线时用它 */
  id: string;
  /** 登录时的 UA，未记录为空串 */
  userAgent?: string;
  /** 登录时的来源 IP */
  ip?: string;
  /** 最近一次续期时间，从未续期为 null */
  lastSeenAt?: string | null;
  /** 刷新令牌到期时间（UTC） */
  expiresAt: string;
  /** 登录时间（UTC） */
  createdAt: string;
  /** 是否是发起本次请求的会话；前端据此标「本机」 */
  current?: boolean;
}

/** 设置资产用途：空串 = 普通素材，`case` = 模板库的展示案例。

单独一个接口而不是塞进 `AssetPatchIn`：改名是日常操作，改用途会**改变这条
素材的可见范围**（案例对所有人可读）与它出现的位置（进案例池、退出个人库），
混在一起会让「只想改个错别字」的请求顺手把素材推出自己的库。 */
export interface SetPurposeIn {
  purpose?: string;
  expectedVersion?: number | null;
}

/** 审批 / 驳回 / 撤回申请单。`note` 会进申请单与审计。 */
export interface ShareDecisionIn {
  note?: string;
  expectedVersion?: number | null;
}

/** 可见性变更的一条记录。`reason` 是撤销申请里填的理由，审核人当时看的就是它。 */
export interface ShareHistoryItem {
  id: string;
  action: ShareAction;
  target: ShareTarget;
  groupId?: string;
  groupName?: string;
  status: string;
  applicantId: string;
  applicantName?: string | null;
  reviewerId?: string | null;
  reviewerName?: string | null;
  reason?: string;
  note?: string;
  decidedAt?: string | null;
  createdAt: string;
}

/** 发起共享或撤销共享。

`action=revoke` 必须带 `reason`：撤销会让正在用这个素材的同事突然拿不到文件，
理由要留在申请单里（设计 §3.5）。 */
export interface ShareRequestIn {
  assetId: string;
  action?: ShareAction;
  target?: ShareTarget;
  groupId?: string;
  reason?: string;
  expectedVersion?: number | null;
}

/** ShareRequestOut */
export interface ShareRequestOut {
  id: string;
  assetId: string;
  assetName?: string;
  assetDeleted?: boolean;
  stateVersion?: number;
  requestStateVersion?: number;
  applicantId: string;
  applicantName?: string | null;
  action: ShareAction;
  target: ShareTarget;
  groupId?: string;
  groupName?: string | null;
  status: string;
  reviewerId?: string | null;
  note?: string;
  reason?: string;
  decidedAt?: string | null;
  createdAt: string;
}

/** ShotFunctionTagsIn */
export interface ShotFunctionTagsIn {
  shotIndex: number;
  tagIds?: string[];
}

/** 填表结果：`{slotKey: [assetId…]}`。

槽位按用户挑选顺序传素材 id。`version` 为空表示用当前发布版本。

**没有 `promptOverride`**（2026-11-14 起）：模板库不改整段文字。需要可变内容
的地方在模板里放 `text` 槽位 —— 填表时选一份文案，`compile` 把它排在
`{{Text N}}` 的第 N 位，执行层按 `textLibraryIds` 注入正文。这个入口曾经存在
（改写"可编辑段"），与"提示词只有一段"冲突，一并删掉。

但**单个可选槽位的「未选时文案」可以改**（`slot_text_overrides`，2026-11-21）：
那段话本来就是「这一格空着时说什么」，作者写的是通用版本，使用者知道得更具体。
改的是插入点里的那一段，不是提示词的骨架 —— 与上面删掉的那个入口不是一回事。 */
export interface SpecCompileIn {
  version?: number | null;
  model?: string | null;
  slotValues?: Record<string, string[]>;
  frameSelections?: Record<string, string>;
  useRandomPrompt?: boolean;
  slotTextOverrides?: Record<string, string>;
  paramOverrides?: Record<string, unknown>;
}

/** 编译结果（模板层）。

**不是**任何端点的请求体：`/tasks` 的时长与画幅是顶层字段、不接受自由
`params`。摊平由提交方按目标端点做（模板库页面对照生成的 `CreateTaskIn` 类型），
这里刻意不假设端点，否则换端点就要改编译规则。 */
export interface SpecCompileOut {
  version: number;
  model: string;
  prompt: string;
  params: Record<string, unknown>;
  referenceLibraryIds?: string[];
  textLibraryIds?: string[];
  frameReferenceIds?: string[];
  slots?: CompiledSlotOut[];
}

/** 帧插槽元数据：从 `videoSlotKey` 视频的 `timeSec` 截帧，
按 `targetSlotKeys` 顺序用参考图槽位替换元素。 */
export interface SpecFrameIn {
  videoSlotKey: string;
  timeSec: number;
  targetSlotKeys: string[];
  prompt: string;
}

/** 封装容器的名字：`key` 对应槽位上的 `group`，`label` 是作者起的名字。

**不在这里校验「key 必须真的有成员」**：草稿阶段作者把成员挪走了、容器名
还留着，是编辑中的正常状态；发布时它只是写不进任何一行（没有成员就没有行），
不会变成坏数据。反过来强校验会挡住「先建容器、再加槽位」这个正常顺序。 */
export interface SpecGroupIn {
  key: string;
  label?: string;
}

/** 编辑页要显示的**上限**。

这些数是后端的常量（`core/template_spec/models.py`），前端以前各抄一份
常量 + 一条「对着 openapi 读一遍」的漂移守卫。改成从接口取之后，
只有一处真值 —— 调上限只改后端。

两个数说的是不同的事，别混：

- `promptMax`：**存草稿**的上限（20000）。草稿允许很长，写一半也能存。
- `promptExecutionLimit`：**能不能发布**的上限（7000），按**原文字数**比。

编辑页显示的是后者：它是真正会拦住作者的那个数。注意它只是**下限保证** ——
槽位文案展开之后还可能更长，那一步的判据在编译期（`compile` 按展开后的
成品长度再比一次）。引用本身只有单个写法（`{{Mixed N}}`），没有整组展开。 */
export interface SpecLimitsOut {
  promptMax?: number;
  promptExecutionLimit?: number;
  imagePromptExecutionLimit?: number;
}

/** SpecPublishOut */
export interface SpecPublishOut {
  version: number;
  spec: TemplateSpecOut;
}

/** SpecSlotIn */
export interface SpecSlotIn {
  key: string;
  type: "image" | "video" | "audio" | "text";
  binding?: "fixed" | "user";
  refMode?: "mixed" | "attachment";
  group?: string;
  minCount?: number;
  maxCount?: number;
  label?: string;
  assetId?: string | null;
  filledText?: string;
  emptyText?: string;
  emptyTextFromAnchor?: boolean;
  tagIds?: string[];
  position?: number;
  frame?: SpecFrameIn | null;
}

/** 槽位出参：与入参同形。 */
export interface SpecSlotOut {
  key: string;
  type: "image" | "video" | "audio" | "text";
  binding?: "fixed" | "user";
  refMode?: "mixed" | "attachment";
  group?: string;
  minCount?: number;
  maxCount?: number;
  label?: string;
  assetId?: string | null;
  filledText?: string;
  emptyText?: string;
  emptyTextFromAnchor?: boolean;
  tagIds?: string[];
  position?: number;
  frame?: SpecFrameIn | null;
}

/** 给一个模板打标签：交回**完整** id 数组（空数组 = 清空）。 */
export interface SpecTagsIn {
  tagIds?: string[];
}

/** SpecValidateOut */
export interface SpecValidateOut {
  valid?: boolean;
  fingerprint: string;
}

/** 一次发布快照。`slots` 的顺序就是编号顺序（`position` 升序返回）。 */
export interface SpecVersionOut {
  version: number;
  model: string;
  allowedModels?: string[];
  params: Record<string, unknown>;
  prompt: string;
  randomPrompt?: string;
  demoAssetId?: string | null;
  slots: SpecSlotOut[];
  groups?: SpecGroupIn[];
  frameCandidateCount?: number;
  frameImageModel?: string;
  fingerprint?: string;
  publishedBy?: string;
  publishedAt?: string | null;
}

/** StoryboardListOut */
export interface StoryboardListOut {
  items?: StoryboardOut[];
  total?: number;
}

/** StoryboardOut */
export interface StoryboardOut {
  id: string;
  name: string;
  description: string;
  shotCount: number;
  durationSec: number;
  aspectRatio: AspectRatio;
  coverUrl: string;
  createdAt: string;
}

/** StructureSegmentOut */
export interface StructureSegmentOut {
  index: number;
  startSec: number;
  endSec: number;
  tagId?: string | null;
  label?: string;
  stage?: "opening" | "middle" | "ending" | null;
}

/** SubmitIn */
export interface SubmitIn {
  model: string;
  prompt: string;
  name?: string;
  params?: Record<string, unknown>;
  referenceUrls?: string[];
  source?: string;
}

/** 一个一级维度及其下的二级取值。 */
export interface TagDimensionOut {
  id: string;
  name: string;
  values?: TagValueOut[];
}

/** 要启用的一级标签 id。空列表 = 不过滤（卡片显示素材上的全部标签）。 */
export interface TagDimensionsIn {
  dimensionIds?: string[];
}

/** 任务中心卡片显示哪些标签（按一级维度配置）。 */
export interface TagDimensionsOut {
  /** 已启用的一级标签 id */
  configured?: string[];
  /** 词表里的一级标签（可选清单） */
  dimensions?: TagDimensionOut[];
  /** 配置来源 */
  source?: string;
  /** 是否可以在页面上改 */
  editable?: boolean;
}

/** TagGroupOut */
export interface TagGroupOut {
  id: string;
  name: string;
  tags?: TagOptionOut[];
}

/** TagGroupWithTagsOut */
export interface TagGroupWithTagsOut {
  id: string;
  name: string;
  purpose: "structure" | "video" | "shot";
  selectionMode?: "single" | "multi";
  aiSelectable?: boolean;
  sortOrder?: number;
  tags?: TeardownTagOut[];
}

/** TagOptionOut */
export interface TagOptionOut {
  id: string;
  name: string;
}

/** 词表里的一条模板标签（平铺，两级：`parentId` 空 = 一级维度）。 */
export interface TagOut {
  id: string;
  name: string;
  parentId?: string | null;
  parentName?: string | null;
  depth?: number;
  specCount?: number;
}

/** TagRefOut */
export interface TagRefOut {
  tagId: string;
  name: string;
}

/** 一个二级取值（「产品 / 3030」里的「3030」）。 */
export interface TagValueOut {
  id: string;
  name: string;
}

/** 一次生成的花费。

`amountFen` 是**整数分**，为空表示「不知道花了多少」——不是 0。
供应商明确上报 0 元时照抄 `settled + 0`，前端显示 `¥0.00`；无论免费供应商
还是付费供应商，0 元都只有这一种展示，不改写成 `free`。`free` 只留给
「免费队列且没有净额（无记录或金额为空）」：免费队列真留下 0 或正数净额时
同样照抄端口（0 元 / 异常扣费都要看得见）。付费队列扣过又全额退回时净额为 0，
但 `refundedFen` 保留退款记录，也不显示成免费。 */
export interface TaskCostOut {
  /** 净花费（整数分）；null = 未知，不是 0 */
  amountFen?: number | null;
  /** settled 已结算 / estimate 仅预估 / unknown 无数据 / free 免费队列（未花钱） */
  state?: "settled" | "estimate" | "unknown" | "free";
  /** 计费单位：money 现金 / credits 积分；未知为 null */
  kind?: "money" | "credits" | null;
  /** 金额是否由积分按比例换算得出（换算过就有误差） */
  converted?: boolean;
  /** 已退回的积分/金额（整数分），无退款为 0 */
  refundedFen?: number;
  /** 花费发生的时刻（UTC）；未知为 null */
  occurredAt?: string | null;
}

/** TaskFeedItem */
export interface TaskFeedItem {
  /** 带来源前缀的唯一键，不是上游任务 ID */
  key: string;
  /** 原始任务或生图记录 ID */
  id: string;
  /** 任务来源 */
  source: "video" | "image";
  /** 展示标题 */
  title: string;
  /** 原始状态，保留各链路的精确状态 */
  status: string;
  /** 统一筛选分组；running 包含排队 */
  group: "all" | "queued" | "running" | "completed" | "failed" | "attention" | "cancelled";
  /** 创建时间 */
  createdAt: string;
  /** 生成进度 */
  progress?: number;
  /** 来源名称（当前两路都留空） */
  sourceName?: string;
  /** 成片 / 成图地址，两路都已按当前存储驱动现签；没有产物时为 null */
  outputUrl?: string | null;
  /** 失败或需处理原因 */
  errorMessage?: string | null;
  /** 来源页面的深链接 */
  detailUrl?: string | null;
  /** 这条任务的花费（视频与生图都有）；没有计费数据时 `state` 为 unknown。供应商上报 0 元是 settled + ¥0.00；`free` 只表示免费队列 */
  cost?: TaskCostOut;
  /** 通用视频任务数据；其他来源为 null */
  video?: modules__task__schema__TaskOut | null;
  /** 生图任务数据；其他来源为 null */
  image?: ImageFeedItem | null;
}

/** TaskFeedOut */
export interface TaskFeedOut {
  items?: TaskFeedItem[];
  total?: number;
  page?: number;
  pageSize?: number;
  /** 状态页签统计；传 tagId 时只统计匹配标签的视频任务 */
  stats?: TaskFeedStats;
  /** 可否查看他人的通用任务 */
  canReadAll?: boolean;
  /** 部分来源不可用时的提示 */
  warnings?: string[];
}

/** 状态页签统计；传 tagId 时只统计匹配的视频任务（生图不参与）。 */
export interface TaskFeedStats {
  /** 总数 */
  all?: number;
  /** 正在执行，包含排队 */
  running?: number;
  /** 生成完成，不代表人工验收通过 */
  completed?: number;
  /** 执行失败 */
  failed?: number;
  /** 等待核对、免费额度、登录或人工处理 */
  attention?: number;
  /** 已取消 */
  cancelled?: number;
}

/** TaskListOut */
export interface TaskListOut {
  items?: modules__task__schema__TaskOut[];
  total?: number;
  page?: number;
  pageSize?: number;
  /** 侧边栏角标用的分组计数 */
  stats?: TaskStats;
  /** 当前账号能否查看他人任务；false 时前端应收起「全部」选项 */
  canReadAll?: boolean;
}

/** TaskOrderCreateIn */
export interface TaskOrderCreateIn {
  /** 任务单标题 */
  title: string;
  /** 说明 */
  description?: string;
  /** 优先级 */
  priority?: "low" | "normal" | "high";
  /** 截止时间（UTC） */
  dueAt?: string | null;
  /** 步骤列表（按顺序执行） */
  steps: TaskOrderStepIn[];
}

/** TaskOrderOut */
export interface TaskOrderOut {
  /** 任务单 ID */
  id: string;
  /** 标题 */
  title: string;
  /** 说明 */
  description?: string;
  /** 状态 */
  status?: "open" | "completed" | "cancelled";
  /** 优先级 */
  priority?: "low" | "normal" | "high";
  /** 发起人用户 ID */
  creatorId: string;
  /** 当前步骤执行人用户 ID */
  assigneeId?: string | null;
  /** 当前待审核人用户 ID */
  reviewerId?: string | null;
  /** 截止时间 */
  dueAt?: string | null;
  /** 创建时间（UTC） */
  createdAt: string;
  /** 更新时间（UTC） */
  updatedAt: string;
  /** 步骤列表 */
  steps?: TaskOrderStepOut[];
}

/** TaskOrderReviewIn */
export interface TaskOrderReviewIn {
  /** true 通过 / false 驳回（退回执行人修改） */
  approve: boolean;
  /** 审核意见 */
  note?: string;
}

/** TaskOrderStepIn */
export interface TaskOrderStepIn {
  /** 步骤名（自由填写，如 写脚本 / 审核 / 剪辑） */
  name: string;
  /** 执行人用户 ID */
  assigneeId?: string | null;
  /** 审核人用户 ID；不填则提交即完成该步骤 */
  reviewerId?: string | null;
}

/** TaskOrderStepOut */
export interface TaskOrderStepOut {
  /** 步骤 ID */
  id: string;
  /** 步骤序号（从 1 开始） */
  seq: number;
  /** 步骤名 */
  name: string;
  /** 执行人用户 ID */
  assigneeId?: string | null;
  /** 审核人用户 ID */
  reviewerId?: string | null;
  /** 步骤状态 */
  status?: "pending" | "in_progress" | "waiting_review" | "done" | "cancelled";
  /** 最近一次审核意见 */
  reviewNote?: string;
  /** 提交审核时间 */
  submittedAt?: string | null;
  /** 完成时间 */
  completedAt?: string | null;
}

/** TaskOrderStepUpdateIn */
export interface TaskOrderStepUpdateIn {
  /** 步骤名 */
  name?: string | null;
  /** 执行人；显式传 null 清空，不传不改 */
  assigneeId?: string | null;
  /** 审核人；显式传 null 清空，不传不改 */
  reviewerId?: string | null;
}

/** TaskOrderUpdateIn */
export interface TaskOrderUpdateIn {
  /** 标题 */
  title?: string | null;
  /** 说明 */
  description?: string | null;
  /** 优先级 */
  priority?: "low" | "normal" | "high" | null;
  /** 截止时间；显式传 null 清空，不传不改 */
  dueAt?: string | null;
}

/** TaskReportOut */
export interface TaskReportOut {
  reqType: number;
  type: number;
  dateType: number;
  startDate: string;
  endDate: string;
  totals?: TaskTotalsOut;
  rows?: TaskRowOut[];
  trend?: TaskTrendPointOut[];
  hasData?: boolean;
}

/** 重试的结果：只描述「这一次动作」。

刻意**不**返回整份 `TaskOut`（R6-05）：`task:retry:any` 与 `task:read:all`
是两个独立开关，客服只需要「帮别人重跑一次」，不该顺带获得
「按 id 读任意失败任务的 prompt 与作者」这条读通道。
重试是一个动作，不是一次查询——前端拿到结果后刷新列表即可。 */
export interface TaskRetryOut {
  /** 任务 ID */
  id: string;
  /** 重试后的状态，正常为 queued */
  status: TaskStatus;
  /** 状态变更时间（UTC），即重新排队的时间 */
  updatedAt: string;
}

/** TaskRowOut */
export interface TaskRowOut {
  id: string;
  name: string;
  taskNum?: number;
  orderNum?: number;
  outNum?: number;
  pendingNum?: number;
  finishNum?: number;
}

/** TaskStateOut */
export interface TaskStateOut {
  stateTitle: string;
  videoNum?: number;
  percentage?: number | null;
  backgroundColor?: string | null;
  fontColor?: string | null;
}

/** TaskStatesOut */
export interface TaskStatesOut {
  items?: TaskStateOut[];
}

/** 各状态任务数：不受状态筛选影响，但受搜索/范围影响；传标签时只统计匹配任务。 */
export interface TaskStats {
  /** 总数 */
  all?: number;
  /** 排队中 */
  queued?: number;
  /** 生成中 */
  running?: number;
  /** 已完成 */
  completed?: number;
  /** 失败 */
  failed?: number;
  /** 已取消 */
  cancelled?: number;
}

/** 一个一级维度及其下**实际被用到**的取值。

`values` 为空表示孤立的一级：没有下级、本身就能直接当筛选值。
有下级的维度只作分组，自身不是可选值。 */
export interface TaskTagDimensionOut {
  id: string;
  name: string;
  values?: TaskTagValueOut[];
}

/** 任务中心标签筛选的选项；只覆盖视频任务实际用到的标签。 */
export interface TaskTagOptionsOut {
  dimensions?: TaskTagDimensionOut[];
}

/** 标签筛选的一个可取值（二级取值，或孤立的一级叶子）。 */
export interface TaskTagValueOut {
  id: string;
  name: string;
}

/** TaskTotalsOut */
export interface TaskTotalsOut {
  taskNum?: number;
  orderNum?: number;
  outNum?: number;
  pendingNum?: number;
  finishNum?: number;
  dimensionCount?: number;
}

/** TaskTrendPointOut */
export interface TaskTrendPointOut {
  date: string;
  taskNum?: number;
  orderNum?: number;
  outNum?: number;
  pendingNum?: number;
  finishNum?: number;
}

/** 一条派生任务（目前只有「去字幕版」）。 */
export interface TaskVariantOut {
  /** 派生任务 ID */
  id: string;
  /** 状态：queued / running / completed / failed */
  status: TaskStatus;
  /** 生成进度 0-100 */
  progress?: number;
  /** 去字幕成片地址；未完成时为 null */
  outputUrl?: string | null;
  /** 失败原因，成功时为 null */
  errorMessage?: string | null;
}

/** TeardownAdapterOut */
export interface TeardownAdapterOut {
  name: string;
  version?: string;
  kind?: string;
  description?: string;
  enabled?: boolean;
  ready?: boolean;
  reason?: string;
  sha256?: string;
  adminOnly?: boolean;
  timeoutSec?: number;
  memoryMb?: number;
  maxOutputBytes?: number;
}

/** TeardownAdapterRunIn */
export interface TeardownAdapterRunIn {
  base?: Record<string, unknown>;
  input?: Record<string, unknown>;
  expectedDigest?: string;
}

/** TeardownAdapterRunOut */
export interface TeardownAdapterRunOut {
  name: string;
  kind: string;
  sha256: string;
  output: unknown;
}

/** TeardownAdapterToggleIn */
export interface TeardownAdapterToggleIn {
  enabled?: boolean;
}

/** TeardownAgentAskIn */
export interface TeardownAgentAskIn {
  question: string;
}

/** TeardownAgentCiteCardOut */
export interface TeardownAgentCiteCardOut {
  key?: string;
  marker?: string;
  reportId?: string;
  itemId?: string;
  title?: string;
  ownershipKind?: string;
  fromShot?: number | null;
  toShot?: number | null;
  startSec?: number;
  endSec?: number;
  transcript?: string;
  provenSellingPoints?: string;
  onScreenText?: string;
  reason?: string;
}

/** TeardownAgentInsightOut */
export interface TeardownAgentInsightOut {
  id: string;
  threadId?: string;
  messageId?: string;
  title?: string;
  content?: string;
  cards?: TeardownAgentCiteCardOut[];
  scopeProductId?: string;
  scopeCompetitorId?: string;
  scopeOwnershipKind?: string;
  scopeItemIds?: string[];
  model?: string;
  createdAt: string;
}

/** TeardownAgentMessageOut */
export interface TeardownAgentMessageOut {
  id: string;
  threadId: string;
  turnIndex?: number;
  question?: string;
  answer?: string;
  status?: "running" | "succeeded" | "failed";
  errorMessage?: string;
  model?: string;
  cards?: TeardownAgentCiteCardOut[];
  badCites?: string[];
  warnings?: string[];
  steps?: TeardownAgentStepOut[];
  llmCalls?: number;
  usage?: TeardownAgentUsageOut;
  durationMs?: number;
  createdAt: string;
  finishedAt?: string | null;
}

/** TeardownAgentStepOut */
export interface TeardownAgentStepOut {
  name?: string;
  label?: string;
  argsBrief?: string;
  state?: string;
}

/** TeardownAgentThreadCreateIn */
export interface TeardownAgentThreadCreateIn {
  productId?: string;
  competitorId?: string;
  ownershipKind?: string;
  itemIds?: string[];
  question?: string;
}

/** TeardownAgentThreadOut */
export interface TeardownAgentThreadOut {
  id: string;
  title?: string;
  scopeProductId?: string;
  scopeCompetitorId?: string;
  scopeOwnershipKind?: string;
  scopeItemIds?: string[];
  createdAt: string;
  updatedAt: string;
  messages?: TeardownAgentMessageOut[];
}

/** TeardownAgentThreadSummaryOut */
export interface TeardownAgentThreadSummaryOut {
  id: string;
  title?: string;
  scopeProductId?: string;
  scopeCompetitorId?: string;
  scopeOwnershipKind?: string;
  scopeItemIds?: string[];
  turnCount?: number;
  running?: boolean;
  createdAt: string;
  updatedAt: string;
}

/** TeardownAgentUsageOut */
export interface TeardownAgentUsageOut {
  promptTokens?: number;
  completionTokens?: number;
  totalTokens?: number;
}

/** TeardownBatchClaimOut */
export interface TeardownBatchClaimOut {
  batchId: string;
  videoId: string;
  title?: string;
  lease: string;
  attempts?: number;
  expiresIn?: number;
  detailUrl?: string;
  record?: Record<string, unknown>;
}

/** TeardownBatchDetailOut */
export interface TeardownBatchDetailOut {
  id: string;
  name?: string;
  source?: string;
  status?: string;
  parentBatchId?: string;
  plan?: Record<string, unknown>;
  sourceRows?: number;
  excludedCount?: number;
  invalidCount?: number;
  itemCount?: number;
  fileName?: string;
  rawKey?: string;
  sourceSha256?: string;
  contractDigest?: string;
  createdBy?: string;
  createdAt: string;
  updatedAt?: string | null;
  summary?: Record<string, number>;
  items?: TeardownMetricBatchItemOut[];
  excludedRows?: TeardownMetricSnapshotOut[];
  excludedTotal?: number;
  events?: TeardownBatchEventOut[];
}

/** TeardownBatchEventOut */
export interface TeardownBatchEventOut {
  videoId?: string;
  event?: string;
  note?: string;
  createdAt: string;
}

/** TeardownBatchFailIn */
export interface TeardownBatchFailIn {
  lease: string;
  error?: string;
}

/** TeardownBatchItemStateOut */
export interface TeardownBatchItemStateOut {
  videoId: string;
  state?: string;
  attempts?: number;
  totalAttempts?: number;
  error?: string;
  lease?: string;
  after?: number;
  reportId?: string;
}

/** TeardownBatchOut */
export interface TeardownBatchOut {
  id: string;
  name?: string;
  source?: string;
  status?: string;
  parentBatchId?: string;
  plan?: Record<string, unknown>;
  sourceRows?: number;
  excludedCount?: number;
  invalidCount?: number;
  itemCount?: number;
  fileName?: string;
  rawKey?: string;
  sourceSha256?: string;
  contractDigest?: string;
  createdBy?: string;
  createdAt: string;
  updatedAt?: string | null;
  summary?: Record<string, number>;
}

/** TeardownBatchReportIn */
export interface TeardownBatchReportIn {
  itemIds?: string[];
  templateId?: string;
}

/** TeardownBatchReportOut */
export interface TeardownBatchReportOut {
  created?: ReportOut[];
  skipped?: TeardownBatchSkippedOut[];
}

/** TeardownBatchRerunIn */
export interface TeardownBatchRerunIn {
  templateId?: string;
}

/** TeardownBatchSkippedOut */
export interface TeardownBatchSkippedOut {
  itemId: string;
  title?: string;
  reason?: string;
}

/** TeardownBatchTransferIn */
export interface TeardownBatchTransferIn {
  lease: string;
}

/** TeardownCaptureDeviceOut */
export interface TeardownCaptureDeviceOut {
  id: string;
  name?: string;
  browser?: string;
  fingerprint?: string;
  status?: string;
  approvedAt?: string | null;
  lastUsedAt?: string | null;
  createdAt?: string | null;
}

/** 扩展提交的单条采集视频元数据（不含媒体地址与任何登录态）。 */
export interface TeardownCaptureItemIn {
  platform: string;
  videoId: string;
  awemeId?: string | null;
  pageUrl: string;
  title?: string;
  author?: string;
  metrics?: Record<string, string>;
  productId?: string | null;
  ownershipKind?: string;
  competitorId?: string | null;
}

/** 设备自检：扩展用它轮询配对状态/确认当前授权。 */
export interface TeardownCaptureMeOut {
  status: string;
  deviceId?: string;
  name?: string;
  browser?: string;
  fingerprint?: string;
  ownerName?: string;
}

/** TeardownCaptureOptionOut */
export interface TeardownCaptureOptionOut {
  id: string;
  name: string;
}

/** TeardownCaptureOptionsOut */
export interface TeardownCaptureOptionsOut {
  products?: TeardownCaptureOptionOut[];
  competitors?: TeardownCaptureOptionOut[];
  limits?: TeardownLimitsOut;
}

/** TeardownCaptureRequestCreatedOut */
export interface TeardownCaptureRequestCreatedOut {
  requestId: string;
  status: string;
  expiresAt: string;
}

/** 扩展发起设备配对申请（未登录可调）：只提交密钥指纹，不提交密钥明文。 */
export interface TeardownCaptureRequestIn {
  fingerprint: string;
  name?: string;
  browser?: string;
}

/** TeardownCaptureRequestOut */
export interface TeardownCaptureRequestOut {
  requestId: string;
  name?: string;
  browser?: string;
  fingerprint?: string;
  status?: string;
  expiresAt?: string | null;
  createdAt?: string | null;
}

/** TeardownCaptureTemplateOut */
export interface TeardownCaptureTemplateOut {
  id: string;
  name?: string;
}

/** TeardownCaptureTemplatesOut */
export interface TeardownCaptureTemplatesOut {
  items?: TeardownCaptureTemplateOut[];
}

/** TeardownCollectIn */
export interface TeardownCollectIn {
  creativeIds?: string[];
}

/** TeardownCompareCreateIn */
export interface TeardownCompareCreateIn {
  leftReportId: string;
  rightReportId: string;
}

/** TeardownComparisonHistoryOut */
export interface TeardownComparisonHistoryOut {
  id: string;
  leftReportId: string;
  rightReportId: string;
  leftTitle?: string;
  rightTitle?: string;
  status: "running" | "succeeded" | "failed";
  model?: string;
  errorMessage?: string;
  createdAt: string;
  finishedAt?: string | null;
}

/** TeardownComparisonOut */
export interface TeardownComparisonOut {
  id: string;
  leftReportId: string;
  rightReportId: string;
  status: "running" | "succeeded" | "failed";
  conclusion?: ComparisonConclusionOut | null;
  model?: string;
  sourceUpdated?: boolean;
  createdAt: string;
  finishedAt?: string | null;
}

/** TeardownCompetitorIn */
export interface TeardownCompetitorIn {
  name?: string;
  shopAccount?: string;
  douyinUrl?: string;
  note?: string;
}

/** TeardownCompetitorOut */
export interface TeardownCompetitorOut {
  id: string;
  name: string;
  status?: "active" | "archived";
  shopAccount?: string;
  douyinUrl?: string;
  note?: string;
}

/** TeardownCompetitorUpdateIn */
export interface TeardownCompetitorUpdateIn {
  name?: string | null;
  shopAccount?: string | null;
  douyinUrl?: string | null;
  note?: string | null;
}

/** TeardownCompetitorWithCountOut */
export interface TeardownCompetitorWithCountOut {
  id: string;
  name: string;
  status?: "active" | "archived";
  shopAccount?: string;
  douyinUrl?: string;
  note?: string;
  creativeCount?: number;
  reportCount?: number;
}

/** TeardownCreativeLinkItemOut */
export interface TeardownCreativeLinkItemOut {
  itemId: string;
  title?: string;
  sourceUrl?: string;
}

/** TeardownCreativeLinkRejectedOut */
export interface TeardownCreativeLinkRejectedOut {
  input?: string;
  url?: string;
  reason?: string;
}

/** TeardownCreativeLinksIn */
export interface TeardownCreativeLinksIn {
  text: string;
}

/** TeardownCreativeLinksOut */
export interface TeardownCreativeLinksOut {
  created?: TeardownCreativeLinkItemOut[];
  already?: TeardownCreativeLinkItemOut[];
  rejected?: TeardownCreativeLinkRejectedOut[];
}

/** TeardownDeferredMetricOut */
export interface TeardownDeferredMetricOut {
  key: string;
  label: string;
  status?: string;
  reason?: string;
  planned?: string;
  decidedAt?: string;
}

/** TeardownEntryTicketExchangeIn */
export interface TeardownEntryTicketExchangeIn {
  ticket: string;
}

/** TeardownEntryTicketExchangeOut */
export interface TeardownEntryTicketExchangeOut {
  ok?: boolean;
  ownerId?: string;
  scopeType?: string;
  itemIds?: string[];
  linkId?: string;
  redirect?: string;
}

/** TeardownEntryTicketIn */
export interface TeardownEntryTicketIn {
  scopeType?: "all" | "items";
  itemIds?: string[];
  expiresSec?: number;
}

/** TeardownEntryTicketOut */
export interface TeardownEntryTicketOut {
  ticket: string;
  expiresAt: string;
  scopeType?: string;
  itemIds?: string[];
  ownerId?: string;
}

/** TeardownInsightOverviewOut */
export interface TeardownInsightOverviewOut {
  stats: TeardownInsightStatsOut;
  summary?: TeardownInsightSummaryOut | null;
  fingerprint?: string;
}

/** TeardownInsightPatternOut */
export interface TeardownInsightPatternOut {
  title?: string;
  detail?: string;
  evidence?: string[];
}

/** TeardownInsightSegmentCountOut */
export interface TeardownInsightSegmentCountOut {
  tagId?: string | null;
  label?: string;
  stage?: string | null;
  count?: number;
}

/** TeardownInsightStageCountOut */
export interface TeardownInsightStageCountOut {
  stage?: string;
  label?: string;
  count?: number;
}

/** TeardownInsightStatsOut */
export interface TeardownInsightStatsOut {
  totalVideos?: number;
  totalShots?: number;
  totalSegments?: number;
  stageCounts?: TeardownInsightStageCountOut[];
  segments?: TeardownInsightSegmentCountOut[];
  videoTags?: TeardownInsightTagGroupCountOut[];
  functionTags?: TeardownInsightTagCountOut[];
  structures?: TeardownInsightStructureOut[];
  videos?: TeardownInsightVideoOut[];
}

/** TeardownInsightStructureOut */
export interface TeardownInsightStructureOut {
  formula?: string;
  count?: number;
  titles?: string[];
}

/** TeardownInsightSummaryOut */
export interface TeardownInsightSummaryOut {
  summary?: string;
  patterns?: TeardownInsightPatternOut[];
  learnings?: string[];
  model?: string;
  createdAt: string;
}

/** TeardownInsightTagCountOut */
export interface TeardownInsightTagCountOut {
  tagId?: string;
  name?: string;
  count?: number;
}

/** TeardownInsightTagGroupCountOut */
export interface TeardownInsightTagGroupCountOut {
  groupId?: string;
  groupName?: string;
  tags?: TeardownInsightTagCountOut[];
}

/** TeardownInsightVideoOut */
export interface TeardownInsightVideoOut {
  itemId: string;
  reportId: string;
  title: string;
  durationSec?: number;
}

/** TeardownItemMetricOut */
export interface TeardownItemMetricOut {
  itemId: string;
  matchStatus?: string;
  yytVideoId?: string;
  period?: string;
  snapshots?: TeardownMetricSnapshotOut[];
}

/** TeardownJobListOut */
export interface TeardownJobListOut {
  items?: TeardownJobOut[];
  counts?: Record<string, number>;
}

/** TeardownJobOut */
export interface TeardownJobOut {
  id: string;
  itemId: string;
  kind?: string;
  batchId?: string;
  videoId?: string;
  title?: string;
  status: string;
  stage?: string;
  progressPct?: number;
  shotsDone?: number;
  shotsTotal?: number;
  errorMessage?: string;
  templateId?: string;
  templateName?: string;
  createdAt: string;
  updatedAt: string;
  finishedAt?: string | null;
}

/** TeardownLanAddressOut */
export interface TeardownLanAddressOut {
  url?: string;
  candidates?: string[];
}

/** TeardownLimitsOut */
export interface TeardownLimitsOut {
  maxUploadMb?: number;
  maxUploadBytes?: number;
  maxDurationSec?: number;
  youyouMaxOriginalMb?: number;
  youyouMaxBytes?: number;
  youyouMaxDurationSec?: number;
  uploadPartMb?: number;
  uploadPartBytes?: number;
  uploadSessionTtlHours?: number;
}

/** TeardownLlmCallUsageOut */
export interface TeardownLlmCallUsageOut {
  stage?: string;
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

/** TeardownLlmDebugIn */
export interface TeardownLlmDebugIn {
  feature: string;
  model?: string;
  systemPrompt: string;
  userPromptTemplate: string;
  temperature?: number;
  maxTokens?: number;
  lines?: string[];
  reportId?: string;
  reportIds?: string[];
  shotIndex?: number | null;
  imageBase64?: string;
  transcript?: string;
  templateId?: string;
  durationSec?: number | null;
  itemTitle?: string;
  shotsJson?: string;
  leftReportId?: string;
  rightReportId?: string;
  leftTitle?: string;
  rightTitle?: string;
  leftResultJson?: string;
  rightResultJson?: string;
  statsJson?: string;
  videosJson?: string;
  brief?: ScriptBriefIn | null;
  scriptId?: string;
  scriptJson?: string;
  resultJson?: string;
}

/** TeardownLlmDebugOptionsOut */
export interface TeardownLlmDebugOptionsOut {
  features?: TeardownLlmFeatureOut[];
  reports?: TeardownLlmDebugSampleReportOut[];
  templates?: TeardownLlmDebugSampleTemplateOut[];
  scripts?: TeardownLlmDebugSampleScriptOut[];
}

/** TeardownLlmDebugOut */
export interface TeardownLlmDebugOut {
  ok: boolean;
  error?: string;
  feature: string;
  requestedModel?: string;
  model?: string;
  platformModel?: string;
  systemPrompt?: string;
  userPrompt?: string;
  hasImage?: boolean;
  rawOutput?: string;
  parsed?: Record<string, unknown>;
  finishReason?: string;
  usage?: TeardownLlmDebugUsageOut;
  latencyMs?: number;
}

/** TeardownLlmDebugSampleReportOut */
export interface TeardownLlmDebugSampleReportOut {
  id: string;
  title?: string;
  templateName?: string;
  shots?: number;
}

/** TeardownLlmDebugSampleScriptOut */
export interface TeardownLlmDebugSampleScriptOut {
  id: string;
  reportId: string;
  title?: string;
}

/** TeardownLlmDebugSampleTemplateOut */
export interface TeardownLlmDebugSampleTemplateOut {
  id: string;
  name?: string;
}

/** TeardownLlmDebugUsageOut */
export interface TeardownLlmDebugUsageOut {
  promptTokens?: number;
  completionTokens?: number;
  totalTokens?: number;
}

/** TeardownLlmFeatureOut */
export interface TeardownLlmFeatureOut {
  key: string;
  label: string;
  group?: string;
  description?: string;
  requiresImage?: boolean;
  defaultSystemPrompt: string;
  defaultUserPromptTemplate: string;
  placeholders?: string[];
  placeholderDocs?: TeardownLlmPlaceholderOut[];
  defaultTemperature: number;
  defaultMaxTokens: number;
  defaultConcurrency?: number;
  model?: string;
  fallbackModel?: string;
  systemPrompt: string;
  userPromptTemplate: string;
  temperature: number;
  maxTokens: number;
  concurrency?: number;
  customized?: boolean;
}

/** TeardownLlmPlaceholderOut */
export interface TeardownLlmPlaceholderOut {
  name: string;
  description?: string;
}

/** TeardownLlmSettingsIn */
export interface TeardownLlmSettingsIn {
  model?: string;
  fallbackModel?: string;
  systemPrompt: string;
  userPromptTemplate: string;
  temperature?: number;
  maxTokens?: number;
  concurrency?: number;
}

/** TeardownLlmStageUsageOut */
export interface TeardownLlmStageUsageOut {
  stage?: string;
  calls?: number;
  failedCalls?: number;
  promptTokens?: number;
  completionTokens?: number;
  totalTokens?: number;
  cost?: number | null;
  unpricedCalls?: number;
}

/** TeardownManualEditShotOut */
export interface TeardownManualEditShotOut {
  index: number;
  fields?: string[];
  provenSellingPoints?: boolean;
  onScreenText?: boolean;
  segmentIndex?: boolean;
  transcriptSpeakers?: number[];
}

/** TeardownManualEditsOut */
export interface TeardownManualEditsOut {
  at?: string;
  by?: string;
  videoFields?: string[];
  shots?: TeardownManualEditShotOut[];
}

/** TeardownMetricBatchItemOut */
export interface TeardownMetricBatchItemOut {
  videoId: string;
  title?: string;
  state?: string;
  error?: string;
  sourceRow?: number;
  sourceSheet?: string;
  itemId?: string;
  reportId?: string;
  reportStatus?: string;
  downloadState?: string;
  stage?: string;
  attempts?: number;
  updatedAt?: string | null;
}

/** TeardownMetricDefinitionOut */
export interface TeardownMetricDefinitionOut {
  key: string;
  label: string;
  unit?: string;
  note?: string;
}

/** TeardownMetricLinkIn */
export interface TeardownMetricLinkIn {
  videoId: string;
}

/** TeardownMetricMatchOut */
export interface TeardownMetricMatchOut {
  total?: number;
  matched?: number;
  manual?: number;
  unmatched?: number;
}

/** TeardownMetricMethodologyOut */
export interface TeardownMetricMethodologyOut {
  version?: string;
  sources?: Record<string, string>[];
  metrics?: TeardownMetricDefinitionOut[];
  deferred?: TeardownDeferredMetricOut[];
  notes?: string[];
}

/** TeardownMetricPullYytIn */
export interface TeardownMetricPullYytIn {
  startDate: string;
  endDate: string;
  authorType?: number;
  authorId: string;
  refresh?: boolean;
}

/** TeardownMetricPullYytOut */
export interface TeardownMetricPullYytOut {
  pulled?: number;
  created?: number;
  updated?: number;
  removed?: number;
  authorType?: number;
  authorId?: string;
  authorName?: string;
  periodStart?: string;
  periodEnd?: string;
  matched?: number;
  manual?: number;
  unmatched?: number;
}

/** TeardownMetricSnapshotListOut */
export interface TeardownMetricSnapshotListOut {
  items?: TeardownMetricSnapshotOut[];
  total?: number;
  page?: number;
  pageSize?: number;
}

/** TeardownMetricSnapshotOut */
export interface TeardownMetricSnapshotOut {
  id: string;
  source: string;
  videoId: string;
  title?: string;
  periodStart?: string;
  periodEnd?: string;
  authorType?: number;
  authorId?: string;
  authorName?: string;
  batchId?: string;
  rowNo?: number;
  sourceSheet?: string;
  excluded?: string;
  contractDigest?: string;
  fields?: Record<string, unknown>;
  metrics?: Record<string, unknown>;
  fetchedAt: string;
  createdBy?: string;
}

/** TeardownMixcutDraftOut */
export interface TeardownMixcutDraftOut {
  name: string;
  sourceReportId: string;
  sourceItemId?: string;
  sourceTitle?: string;
  sourceDurationSec?: number;
  segments?: TeardownMixcutDraftSegmentOut[];
  limits?: MixcutDraftLimitsOut;
}

/** TeardownMixcutDraftSegmentOut */
export interface TeardownMixcutDraftSegmentOut {
  key: string;
  categoryId?: string;
  tagIds?: string[];
  clipDurationSec?: number | null;
  visualRequirement?: string;
  sourceLabel?: string;
  sourceStage?: "opening" | "middle" | "ending" | "unmarked";
  sourceFunctionTags?: string[];
  startSec?: number;
  endSec?: number;
  shotFrom?: number | null;
  shotTo?: number | null;
}

/** TeardownOriginalSegmentOut */
export interface TeardownOriginalSegmentOut {
  tagId?: string | null;
  label?: string;
  stage?: "opening" | "middle" | "ending" | null;
}

/** TeardownOriginalShotOut */
export interface TeardownOriginalShotOut {
  fields?: Record<string, string>;
  provenSellingPoints?: string | null;
  onScreenText?: string[] | null;
  segmentIndex?: number | null;
  transcriptSpeakers?: Record<string, string>;
}

/** TeardownOriginalVideoFieldOut */
export interface TeardownOriginalVideoFieldOut {
  value?: string | string[] | null;
  badge?: string;
}

/** TeardownPerformanceCurvePointOut */
export interface TeardownPerformanceCurvePointOut {
  threshold: number;
  qualified?: number;
}

/** TeardownPerformanceDataOut */
export interface TeardownPerformanceDataOut {
  version?: string;
  generatedAt: string;
  vocabVersion?: string;
  dimensions?: string[];
  terms?: string[][];
  threshold?: number;
  basis?: string;
  stats?: TeardownPerformanceStatsOut;
  groups?: TeardownPerformanceGroupOut[];
  curve?: TeardownPerformanceCurvePointOut[];
  outlook?: TeardownPerformanceOutlookOut | null;
  items?: TeardownPerformanceItemOut[];
  total?: number;
  page?: number;
  pageSize?: number;
  facets?: TeardownPerformanceFacetsOut;
  scanned?: boolean;
  scannerVersion?: string;
  scannedAt?: string | null;
  notices?: string[];
}

/** TeardownPerformanceFacetsOut */
export interface TeardownPerformanceFacetsOut {
  products?: Record<string, string>[];
  brands?: string[];
  owners?: string[];
  firstTags?: string[];
  midTags?: string[];
  lastTags?: string[];
  periods?: string[];
  sources?: string[];
}

/** TeardownPerformanceGroupDetailOut */
export interface TeardownPerformanceGroupDetailOut {
  key?: string;
  frame?: string[];
  stats?: TeardownPerformanceStatsOut;
  items?: TeardownPerformanceItemOut[];
}

/** TeardownPerformanceGroupOut */
export interface TeardownPerformanceGroupOut {
  count?: number;
  valid?: number;
  hits?: number;
  hit?: number | null;
  cost?: number | null;
  qualified?: number | null;
  weighted?: number | null;
  all?: number | null;
  trim?: number | null;
  net?: number | null;
  ctr?: number | null;
  ratio?: number | null;
  after?: number | null;
  median?: number | null;
  bigId?: string;
  bigN?: number | null;
  bigTitle?: string;
  bigCost?: number | null;
  topId?: string;
  key?: string;
  frame?: string[];
  bigImages?: string[];
}

/** TeardownPerformanceItemOut */
export interface TeardownPerformanceItemOut {
  id: string;
  reportId: string;
  n: number;
  title?: string;
  vid?: string;
  productId?: string;
  product?: string;
  owner?: string;
  brand?: string;
  period?: string;
  source?: string;
  duplicate?: boolean;
  dur?: number;
  cost?: number | null;
  pay?: number | null;
  net?: number | null;
  orders?: number | null;
  shows?: number | null;
  clicks?: number | null;
  roi?: number | null;
  status?: string;
  frame?: string[];
  images?: string[];
  playbackUrl?: string;
  shots?: TeardownPerformanceShotOut[];
  reportUpdatedAt?: string | null;
}

/** TeardownPerformanceKeywordOut */
export interface TeardownPerformanceKeywordOut {
  label: string;
  pattern: string;
}

/** TeardownPerformanceMethodologyOut */
export interface TeardownPerformanceMethodologyOut {
  version?: string;
  title?: string;
  sections?: Record<string, string>[];
  formulas?: Record<string, string>[];
  disclaimer?: string;
  deferred?: TeardownDeferredMetricOut[];
  params?: Record<string, unknown>;
}

/** TeardownPerformanceOutlookItemOut */
export interface TeardownPerformanceOutlookItemOut {
  itemId: string;
  reportId?: string;
  n: number;
  title?: string;
  vid?: string;
  product?: string;
  owner?: string;
  brand?: string;
  dur?: number;
  cost?: number | null;
  pay?: number | null;
  net?: number | null;
  shows?: number | null;
  clicks?: number | null;
  roi?: number | null;
  status?: string;
  frame?: string[];
  images?: string[];
  shotCount?: number;
}

/** TeardownPerformanceOutlookOut */
export interface TeardownPerformanceOutlookOut {
  threshold?: number;
  qualified?: number;
  loss?: number;
  count?: number;
  items?: TeardownPerformanceOutlookItemOut[];
}

/** TeardownPerformancePivotCellOut */
export interface TeardownPerformancePivotCellOut {
  r: string;
  c: string;
  events?: number;
  length?: number;
  itemIds?: string[];
  metrics?: TeardownPerformanceStatsOut;
}

/** TeardownPerformancePivotDetailOut */
export interface TeardownPerformancePivotDetailOut {
  r: string;
  c: string;
  metrics?: TeardownPerformanceStatsOut;
  events?: number;
  length?: number;
  items?: TeardownPerformancePivotHitOut[];
}

/** TeardownPerformancePivotHitOut */
export interface TeardownPerformancePivotHitOut {
  itemId: string;
  reportId: string;
  n: number;
  title?: string;
  vid?: string;
  product?: string;
  owner?: string;
  brand?: string;
  dur?: number;
  cost?: number | null;
  pay?: number | null;
  roi?: number | null;
  status?: string;
  playbackUrl?: string;
  images?: string[];
  shots?: TeardownPerformanceShotOut[];
}

/** TeardownPerformancePivotOut */
export interface TeardownPerformancePivotOut {
  dimensions?: string[];
  rowDim?: number;
  colDim?: number;
  rowName?: string;
  colName?: string;
  rows?: string[];
  cols?: string[];
  cells?: TeardownPerformancePivotCellOut[];
  rowTotals?: TeardownPerformancePivotCellOut[];
  totalShots?: number;
  seen?: number;
  reviewCount?: number;
  minCount?: number;
  mode?: string;
  metric?: string;
  threshold?: number;
  basis?: string;
  periodRange?: string;
  dimTerms?: string[][];
}

/** TeardownPerformanceReuseListOut */
export interface TeardownPerformanceReuseListOut {
  scanned?: boolean;
  scannerVersion?: string;
  scannedAt?: string | null;
  items?: TeardownPerformanceReuseOut[];
  total?: number;
}

/** TeardownPerformanceReuseOut */
export interface TeardownPerformanceReuseOut {
  id: string;
  a: TeardownPerformanceReuseSideOut;
  b: TeardownPerformanceReuseSideOut;
  shotA?: number;
  shotB?: number;
  startA?: number;
  endA?: number;
  startB?: number;
  endB?: number;
  score?: number;
  scannerVersion?: string;
  scannedAt: string;
  evidence?: Record<string, unknown>;
}

/** TeardownPerformanceReuseSideOut */
export interface TeardownPerformanceReuseSideOut {
  itemId: string;
  reportId?: string;
  n?: number;
  title?: string;
  vid?: string;
  dur?: number;
  cost?: number | null;
  pay?: number | null;
  roi?: number | null;
  playbackUrl?: string;
  cover?: string;
}

/** TeardownPerformanceReviewIn */
export interface TeardownPerformanceReviewIn {
  reportId: string;
  shotIndex: number;
  version: string;
  rev: number;
  values: unknown[];
  note?: string;
}

/** TeardownPerformanceReviewListOut */
export interface TeardownPerformanceReviewListOut {
  items?: TeardownPerformanceReviewOut[];
  latestRev?: number;
}

/** TeardownPerformanceReviewOut */
export interface TeardownPerformanceReviewOut {
  id?: string;
  reportId: string;
  shotIndex: number;
  elementVersion?: string;
  rev: number;
  values?: unknown[];
  note?: string;
  createdBy?: string;
  createdAt: string;
}

/** TeardownPerformanceScanOut */
export interface TeardownPerformanceScanOut {
  queued?: boolean;
  scanned?: boolean;
  items?: number;
  matches?: number;
  scannerVersion?: string;
  scannedAt?: string | null;
  note?: string;
}

/** TeardownPerformanceShotOut */
export interface TeardownPerformanceShotOut {
  index: number;
  startSec?: number;
  endSec?: number;
  segment?: string;
  functionTags?: string[];
  sellingPoint?: string;
  line?: string;
  caption?: string;
  values?: unknown[];
  base?: unknown[];
  version?: string;
  reviewed?: boolean;
  history?: Record<string, unknown>[];
  keyframeUrl?: string;
}

/** TeardownPerformanceStatsOut */
export interface TeardownPerformanceStatsOut {
  count?: number;
  valid?: number;
  hits?: number;
  hit?: number | null;
  cost?: number | null;
  qualified?: number | null;
  weighted?: number | null;
  all?: number | null;
  trim?: number | null;
  net?: number | null;
  ctr?: number | null;
  ratio?: number | null;
  after?: number | null;
  median?: number | null;
  bigId?: string;
  bigN?: number | null;
  bigTitle?: string;
  bigCost?: number | null;
  topId?: string;
}

/** TeardownPerformanceVocabIn */
export interface TeardownPerformanceVocabIn {
  options?: string[][] | null;
  points?: TeardownPerformanceKeywordOut[] | null;
  speech?: TeardownPerformanceKeywordOut[] | null;
  reset?: boolean;
}

/** TeardownPerformanceVocabOut */
export interface TeardownPerformanceVocabOut {
  dimensions?: string[];
  derivedDimensions?: string[];
  options?: string[][];
  terms?: string[][];
  points?: TeardownPerformanceKeywordOut[];
  speech?: TeardownPerformanceKeywordOut[];
  version?: string;
  isDefault?: boolean;
}

/** TeardownProductIn */
export interface TeardownProductIn {
  name?: string;
  note?: string;
}

/** TeardownProductOut */
export interface TeardownProductOut {
  id: string;
  name: string;
  note?: string;
}

/** TeardownProductUpdateIn */
export interface TeardownProductUpdateIn {
  name?: string;
  note?: string | null;
}

/** TeardownProductWithCountOut */
export interface TeardownProductWithCountOut {
  id: string;
  name: string;
  note?: string;
  creativeCount?: number;
}

/** TeardownRemakeAddIn */
export interface TeardownRemakeAddIn {
  creativeIds?: string[];
}

/** TeardownRemakeAddOut */
export interface TeardownRemakeAddOut {
  added?: number;
  already?: number;
}

/** TeardownRemakeItemOut */
export interface TeardownRemakeItemOut {
  creativeItemId: string;
  title?: string;
  durationSec?: number;
  sourceLabel?: string;
  productName?: string;
  competitorName?: string;
  addedAt: string;
  hasReport?: boolean;
  reportId?: string | null;
  coverSeed?: string;
  coverUrl?: string;
}

/** 拆解证据包（只读）：逐镜头多帧拼图、词级时间、语速与停顿。 */
export interface TeardownReportEvidenceOut {
  reportId: string;
  available?: boolean;
  version?: number;
  video?: Record<string, unknown>;
  asr?: Record<string, unknown>;
  shots?: Record<string, unknown>[];
  updatedAt?: string | null;
}

/** 报告被人工修订过的条目对应的 AI 原值（未修订过的条目为空）。 */
export interface TeardownReportOriginalsOut {
  videoFields?: Record<string, TeardownOriginalVideoFieldOut>;
  shots?: Record<string, TeardownOriginalShotOut>;
  videoTags?: Record<string, TagRefOut[]>;
  shotFunctionTags?: Record<string, TagRefOut[]>;
  segments?: Record<string, TeardownOriginalSegmentOut>;
}

/** 报告所属批次 / 条目 / 原表行（能定位时返回，已脱敏）。 */
export interface TeardownReportRawBatchOut {
  batchId: string;
  batchName?: string;
  batchSource?: string;
  batchStatus?: string;
  plan?: Record<string, unknown>;
  videoId?: string;
  title?: string;
  state?: string;
  error?: string;
  sourceSheet?: string;
  sourceRow?: number;
  record?: Record<string, unknown>;
  metricRows?: TeardownMetricSnapshotOut[];
  metricRowsTotal?: number;
}

/** TeardownReportRawOriginalOut */
export interface TeardownReportRawOriginalOut {
  kind: string;
  targetKey?: string;
  value?: unknown;
  badge?: string;
}

/** 报告原始档案（只读、脱敏）：规则快照、当前结果 / AI 原值、来源与批次、用量明细。 */
export interface TeardownReportRawOut {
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
  createdAt?: string | null;
  startedAt?: string | null;
  finishedAt?: string | null;
  result?: unknown;
  originals?: TeardownReportRawOriginalOut[];
  source?: TeardownReportRawSourceOut | null;
  batch?: TeardownReportRawBatchOut | null;
  truncated?: boolean;
}

/** 报告对应创意条目的来源快照（已脱敏）。 */
export interface TeardownReportRawSourceOut {
  origin?: string;
  sourceLabel?: string;
  sourceUrl?: string;
  sourceMeta?: Record<string, unknown>;
  keyword?: string;
  platform?: string;
  authorName?: string;
  productId?: string;
  ownershipKind?: string;
  competitorId?: string;
  period?: string;
  yytVideoId?: string;
  matchStatus?: string;
  createdAt?: string | null;
}

/** TeardownReportResplitIn */
export interface TeardownReportResplitIn {
  shotId: string;
  breakpoints?: number[];
}

/** 恢复 AI 原值：指定要恢复的字段/镜头/标签/段落；至少一项。 */
export interface TeardownReportRestoreIn {
  videoFields?: string[];
  shots?: TeardownReportRestoreShotIn[];
  videoTags?: string[];
  shotFunctionTags?: number[];
  segments?: number[];
}

/** TeardownReportRestoreShotIn */
export interface TeardownReportRestoreShotIn {
  shotIndex: number;
  fields?: string[];
  provenSellingPoints?: boolean;
  onScreenText?: boolean;
  segmentIndex?: boolean;
  transcriptSpeakers?: number[];
}

/** TeardownReportRevisionIn */
export interface TeardownReportRevisionIn {
  videoFields?: TeardownReportRevisionVideoFieldIn[];
  shots?: TeardownReportRevisionShotIn[];
}

/** TeardownReportRevisionShotIn */
export interface TeardownReportRevisionShotIn {
  shotIndex: number;
  fields?: Record<string, string> | null;
  provenSellingPoints?: string | null;
  onScreenText?: string[] | null;
  segmentIndex?: number | null;
  transcriptSpeakers?: TeardownReportRevisionTranscriptSpeakerIn[] | null;
}

/** TeardownReportRevisionTranscriptSpeakerIn */
export interface TeardownReportRevisionTranscriptSpeakerIn {
  lineIndex: number;
  speaker: string;
}

/** TeardownReportRevisionVideoFieldIn */
export interface TeardownReportRevisionVideoFieldIn {
  key: string;
  value: string | string[];
}

/** TeardownReportUsageOut */
export interface TeardownReportUsageOut {
  version?: number;
  runs?: TeardownReportUsageRunOut[];
  stages?: TeardownLlmStageUsageOut[];
  totalTokens?: number;
  cost?: number | null;
  unpricedCalls?: number;
}

/** TeardownReportUsageRunOut */
export interface TeardownReportUsageRunOut {
  kind?: string;
  at?: string;
  calls?: TeardownLlmCallUsageOut[];
  stages?: TeardownLlmStageUsageOut[];
  totalTokens?: number;
  cost?: number | null;
  unpricedCalls?: number;
}

/** TeardownRuleBindingIn */
export interface TeardownRuleBindingIn {
  productId?: string;
  templateId: string;
}

/** TeardownRuleBindingItemOut */
export interface TeardownRuleBindingItemOut {
  productId?: string;
  productName?: string;
  templateId?: string;
  templateName?: string;
  updatedBy?: string;
  updatedAt?: string | null;
}

/** TeardownRuleBindingsOut */
export interface TeardownRuleBindingsOut {
  company?: TeardownRuleBindingItemOut | null;
  products?: TeardownRuleBindingItemOut[];
}

/** 拆解规则参数（全部可空 / 有默认；缺省时等价于改造前的行为）。 */
export interface TeardownRuleParamsOut {
  sceneThreshold?: number | null;
  minSeconds?: number | null;
  maxSeconds?: number | null;
  framePosition?: number | null;
  framePositions?: number[];
  anchors?: number[];
  asr?: boolean;
  language?: string;
  questions?: string[];
  adapter?: string;
}

/** TeardownScriptOut */
export interface TeardownScriptOut {
  id: string;
  reportId: string;
  itemId: string;
  brief: ScriptBriefIn;
  script: ScriptBodyIn;
  model?: string;
  status?: "queued" | "running" | "succeeded" | "failed";
  errorMessage?: string;
  finishedAt?: string | null;
  templateKey?: string;
  templateName?: string;
  templateEditUrl?: string;
  selectionStale?: boolean;
  selectionError?: string;
  updatedAt: string;
}

/** 复刻脚本封装为模板草稿的入参（名称/key/模型/参数/每个参考槽位的候选标签）。 */
export interface TeardownScriptPackageIn {
  name?: string;
  key?: string;
  model?: string;
  durationSec?: number | null;
  aspectRatio?: string;
  resolution?: string;
  slotTagIds?: Record<string, string[]>;
}

/** 复刻任务所选的单个镜头摘要（供翻拍任务列表查看）。 */
export interface TeardownScriptShotOut {
  index: number;
  startSec?: number;
  endSec?: number;
  durationSec?: number;
  transcript?: string;
  keyframeUrl?: string;
}

/** 翻拍任务列表里的复刻任务：脚本草稿 + 参考视频标题 + 所选镜头。 */
export interface TeardownScriptTaskOut {
  id: string;
  reportId: string;
  itemId: string;
  itemTitle?: string;
  videoUrl?: string;
  brief: ScriptBriefIn;
  script: ScriptBodyIn;
  model?: string;
  status?: "queued" | "running" | "succeeded" | "failed";
  errorMessage?: string;
  finishedAt?: string | null;
  updatedAt: string;
  templateKey?: string;
  templateName?: string;
  templateEditUrl?: string;
  selectionStale?: boolean;
  selectionError?: string;
  shots?: TeardownScriptShotOut[];
}

/** TeardownScriptUpdateIn */
export interface TeardownScriptUpdateIn {
  script: ScriptBodyIn;
}

/** TeardownShareClassifyOut */
export interface TeardownShareClassifyOut {
  item: CreativeItemOut;
}

/** TeardownShareEventOut */
export interface TeardownShareEventOut {
  event: string;
  detail?: string;
  clientIp?: string;
  createdAt: string;
}

/** TeardownShareLinkDetailOut */
export interface TeardownShareLinkDetailOut {
  id: string;
  label?: string;
  scopeType?: string;
  itemIds?: string[];
  writable?: boolean;
  expiresAt?: string | null;
  revokedAt?: string | null;
  expired?: boolean;
  lastUsedAt?: string | null;
  useCount?: number;
  createdAt: string;
  token?: string;
  accessUrl?: string;
  events?: TeardownShareEventOut[];
}

/** TeardownShareLinkIn */
export interface TeardownShareLinkIn {
  scopeType?: "all" | "items";
  itemIds?: string[];
  writable?: boolean;
  expiresInHours?: number | null;
  label?: string;
}

/** TeardownShareLinkOut */
export interface TeardownShareLinkOut {
  id: string;
  label?: string;
  scopeType?: string;
  itemIds?: string[];
  writable?: boolean;
  expiresAt?: string | null;
  revokedAt?: string | null;
  expired?: boolean;
  lastUsedAt?: string | null;
  useCount?: number;
  createdAt: string;
  token?: string;
  accessUrl?: string;
}

/** TeardownSharedViewOut */
export interface TeardownSharedViewOut {
  linkId: string;
  label?: string;
  scopeType?: string;
  writable?: boolean;
  expiresAt?: string | null;
  items?: CreativeItemOut[];
}

/** TeardownTagIn */
export interface TeardownTagIn {
  name?: string;
  stage?: "opening" | "middle" | "ending" | null;
}

/** TeardownTagOut */
export interface TeardownTagOut {
  id: string;
  groupId: string;
  name: string;
  stage?: "opening" | "middle" | "ending" | null;
  sortOrder?: number;
  active?: boolean;
}

/** TeardownTagUpdateIn */
export interface TeardownTagUpdateIn {
  name?: string | null;
  stage?: "opening" | "middle" | "ending" | null;
}

/** TeardownTemplateIn */
export interface TeardownTemplateIn {
  name?: string;
  description?: string;
  spec: TeardownTemplateSpecOut;
}

/** TeardownTemplateSpecOut */
export interface TeardownTemplateSpecOut {
  name: string;
  description?: string;
  analysisGuidance?: string;
  structureInstruction?: string;
  shotFields?: TemplateShotFieldOut[];
  videoFields?: TemplateVideoFieldOut[];
  videoTagGroupIds?: string[];
  shotTagGroupId?: string;
  params?: TeardownRuleParamsOut;
}

/** TeardownTemplateUpdateIn */
export interface TeardownTemplateUpdateIn {
  name?: string | null;
  description?: string | null;
  spec: TeardownTemplateSpecOut;
}

/** TeardownUpdatedOut */
export interface TeardownUpdatedOut {
  updated?: number;
}

/** TeardownUploadCompleteIn */
export interface TeardownUploadCompleteIn {
  parts?: TeardownUploadPartOut[];
  sha256?: string;
  filename?: string;
}

/** TeardownUploadPartOut */
export interface TeardownUploadPartOut {
  partNumber: number;
  etag?: string;
  size?: number;
}

/** TeardownUploadPartUrlIn */
export interface TeardownUploadPartUrlIn {
  partNumbers: number[];
}

/** TeardownUploadPartUrlItemOut */
export interface TeardownUploadPartUrlItemOut {
  partNumber: number;
  url?: string;
  uploaded?: boolean;
  etag?: string;
  size?: number;
}

/** TeardownUploadPartUrlOut */
export interface TeardownUploadPartUrlOut {
  sessionId: string;
  mode?: string;
  partSize: number;
  totalParts: number;
  urls?: TeardownUploadPartUrlItemOut[];
}

/** TeardownUploadSessionOut */
export interface TeardownUploadSessionOut {
  sessionId: string;
  state?: string;
  mode?: string;
  filename?: string;
  sizeBytes?: number;
  partSize?: number;
  totalParts?: number;
  sha256?: string;
  parts?: TeardownUploadPartOut[];
  expiresAt?: string | null;
  error?: string;
}

/** TeardownUploadStartIn */
export interface TeardownUploadStartIn {
  filename: string;
  sizeBytes: number;
  contentType?: string;
  fingerprint?: string;
  purpose?: "creative" | "capture" | "youyou";
  itemId?: string;
  direct?: boolean;
}

/** TeardownUploadStartOut */
export interface TeardownUploadStartOut {
  sessionId: string;
  mode?: string;
  partSize: number;
  totalParts: number;
  filename?: string;
  resumed?: boolean;
  expiresAt: string;
  parts?: TeardownUploadPartOut[];
}

/** TeardownYoumiImportIn */
export interface TeardownYoumiImportIn {
  items?: TeardownYoumiImportItemIn[];
  mode?: string;
  query?: string;
  type?: string;
  category?: string;
}

/** TeardownYoumiImportItemIn */
export interface TeardownYoumiImportItemIn {
  externalId?: string;
  title?: string;
}

/** TeardownYoumiImportOut */
export interface TeardownYoumiImportOut {
  results?: TeardownYoumiImportResultOut[];
}

/** TeardownYoumiImportResultOut */
export interface TeardownYoumiImportResultOut {
  externalId: string;
  status?: string;
  itemId?: string | null;
}

/** TeardownYoumiPreviewIn */
export interface TeardownYoumiPreviewIn {
  externalId: string;
  mode?: string;
  query?: string;
  type?: string;
  category?: string;
}

/** TeardownYoumiPreviewOut */
export interface TeardownYoumiPreviewOut {
  url?: string;
  title?: string;
}

/** TeardownYoumiSearchIn */
export interface TeardownYoumiSearchIn {
  mode?: string;
  query?: string;
  type?: string;
  page?: number;
  category?: string;
}

/** TeardownYoumiSearchOut */
export interface TeardownYoumiSearchOut {
  items?: TeardownYoumiSearchResultOut[];
  hasMore?: boolean;
  page?: number;
  mode?: string;
}

/** TeardownYoumiSearchResultOut */
export interface TeardownYoumiSearchResultOut {
  externalId: string;
  title?: string;
  durationSec?: number;
  authorName?: string;
  platform?: string;
  coverSeed?: string;
  metrics?: string;
  sourceUrl?: string;
  coverUrl?: string;
  imported?: boolean;
}

/** TeardownYoumiStatusIn */
export interface TeardownYoumiStatusIn {
  status?: string;
}

/** TeardownYoumiStatusOut */
export interface TeardownYoumiStatusOut {
  status?: string;
}

/** TeardownYouyouLinkIn */
export interface TeardownYouyouLinkIn {
  detailUrl: string;
  title?: string;
  productId?: string;
}

/** TeardownYouyouSubmitIn */
export interface TeardownYouyouSubmitIn {
  videoId: string;
  detailUrl: string;
  title?: string;
  author?: string;
  originalUrl?: string;
  backupUrl?: string;
  duration?: number | null;
  durationSource?: string;
  switchClicks?: number;
  capturedAt?: string;
  observation?: Record<string, unknown>;
  productId?: string;
  ownershipKind?: string;
  competitorId?: string;
  batchId?: string;
  lease?: string;
}

/** TeardownYouyouSubmitOut */
export interface TeardownYouyouSubmitOut {
  itemId?: string;
  batchId?: string;
  needRelay?: boolean;
  existing?: boolean;
  queued?: boolean;
  message?: string;
  title?: string;
  maxBytes?: number;
}

/** TeardownYytBatchIn */
export interface TeardownYytBatchIn {
  items: TeardownYytMaterialIn[];
  startDate: string;
  endDate: string;
  authorType?: number;
  authorId?: string;
  authorName?: string;
  templateId?: string;
}

/** TeardownYytBatchItemOut */
export interface TeardownYytBatchItemOut {
  videoId: string;
  itemId?: string;
  status?: string;
  message?: string;
}

/** TeardownYytBatchOut */
export interface TeardownYytBatchOut {
  created?: number;
  retried?: number;
  skipped?: number;
  failed?: number;
  items?: TeardownYytBatchItemOut[];
}

/** 柚柚兔素材明细里勾选的一行（字段与 /yyt/materials 的素材行同口径）。 */
export interface TeardownYytMaterialIn {
  videoId: string;
  fileName?: string;
  coverPath?: string;
  videoPath?: string;
  linkUrl?: string | null;
  category?: string;
  tags?: string[];
  teamName?: string;
  groupName?: string;
  authorName?: string;
  materialIds?: string[];
  statCost?: number;
  payOrderAmount?: number;
  payOrderCount?: number;
  roi?: number | null;
  showCount?: number;
  clickCount?: number;
  clickRate?: number | null;
  convertCount?: number;
  convertRate?: number | null;
  convertCost?: number | null;
  payOrderCost?: number | null;
  totalPlay?: number;
  playOverRate?: number | null;
  likeCount?: number;
  commentCount?: number;
  launchStatus?: number | null;
  launchStatusText?: string;
  auditReason?: string;
  createTime?: string;
}

/** TemplateCaseCreateIn */
export interface TemplateCaseCreateIn {
  specKey: string;
  name: string;
  description?: string;
  category?: string;
}

/** TemplateCaseListOut */
export interface TemplateCaseListOut {
  items?: TemplateCaseOut[];
  total?: number;
  categories?: string[];
}

/** TemplateCaseOut */
export interface TemplateCaseOut {
  id: string;
  name: string;
  description: string;
  category: string;
  status: "published" | "offline";
  specId: string;
  specKey: string;
  specName: string;
  specVersion: number;
  sourceMissing?: boolean;
  config?: Record<string, unknown>;
  ownerId: string;
  ownerName: string;
  publishedAt?: string | null;
  offlineAt?: string | null;
  createdAt: string;
  updatedAt: string;
}

/** 编辑案例。只改案例自己的字段，不碰模板。 */
export interface TemplateCaseUpdateIn {
  name?: string | null;
  description?: string | null;
  category?: string | null;
}

/** 模板预估花费：近 30 天成功任务的结算净额均值。

`scope` 说的是这个均值**按什么口径**算的：`model` 是当前模型 + 当前版本；
`model_key` 是当前模型样本不足后回退到「同模型所有版本」；`version` 是
当前版本、跨模型；`key` 是跨模型跨版本（整个模板）；`insufficient` 是样本
不够（`amountFen` 为 null，前端显示「样本不足」）。`amountFen` 是整数分，
null 不是 0。 */
export interface TemplateCostEstimateOut {
  /** 预估净额（整数分）；null = 样本不足，不是 0 */
  amountFen?: number | null;
  /** 参与均值的成功任务数 */
  samples?: number;
  /** 口径：model 当前模型+当前版本 / model_key 当前模型跨版本 / version 当前版本跨模型 / key 整个模板 / insufficient 样本不足 */
  scope?: "model" | "model_key" | "version" | "key" | "insufficient";
  /** 样本里由积分按比例折算的占比，0-1（换算过就有误差） */
  convertedShare?: number;
  /** 均值窗口（天） */
  windowDays?: number;
}

/** 多模型模板的各模型预估（前端据此算区间）。 */
export interface TemplateCostModelsOut {
  /** 按请求的模型顺序返回；样本不足的项 amountFen 为 null */
  models?: TemplateModelEstimateOut[];
  /** 均值窗口（天） */
  windowDays?: number;
}

/** 多模型模板里单个模型的预估（不回退到别的模型）。 */
export interface TemplateModelEstimateOut {
  /** 模型 id */
  model: string;
  /** 该模型的预估净额（整数分）；null = 样本不足 */
  amountFen?: number | null;
  /** 该模型参与均值的成功任务数 */
  samples?: number;
  /** 模型口径：model 当前版本 / model_key 同模型跨版本 / insufficient 样本不足 */
  scope?: "model" | "model_key" | "insufficient";
  /** 该模型样本里积分折算的占比 */
  convertedShare?: number;
}

/** TemplateOut */
export interface TemplateOut {
  id: string;
  name: string;
  description?: string;
  spec: TeardownTemplateSpecOut;
  builtIn?: boolean;
  revision?: number;
  ready?: boolean;
  readyReason?: string;
}

/** TemplateShotFieldOut */
export interface TemplateShotFieldOut {
  key: string;
  label: string;
  type?: "text" | "list";
  instruction?: string;
}

/** 一份规格（草稿的整份内容）。`key` 是幂等边界，发布后不可改名。 */
export interface TemplateSpecIn {
  key: string;
  name: string;
  description?: string;
  model: string;
  allowedModels?: string[];
  params?: Record<string, unknown>;
  prompt: string;
  randomPrompt?: string;
  slots?: SpecSlotIn[];
  groups?: SpecGroupIn[];
  attributes?: Record<string, string>;
  demoAssetId?: string | null;
  frameCandidateCount?: number;
  frameImageModel?: string;
  revision?: number | null;
}

/** TemplateSpecListOut */
export interface TemplateSpecListOut {
  items?: TemplateSpecOut[];
  total?: number;
}

/** TemplateSpecOut */
export interface TemplateSpecOut {
  id: string;
  key: string;
  name: string;
  description: string;
  ownerId: string;
  /** 封装人显示名 */
  ownerName?: string;
  status: "draft" | "published" | "testing" | "disabled";
  revision: number;
  fingerprint: string;
  currentVersion: number;
  publishedAt?: string | null;
  disabledAt?: string | null;
  deletedAt?: string | null;
  createdAt: string;
  updatedAt: string;
  firstPublishedAt?: string | null;
  draft?: TemplateSpecIn | null;
  demoAssetId?: string | null;
  tagIds?: string[];
  /** 累计使用次数（含失败/进行中） */
  usageCount: number;
  frameCandidateCount?: number;
  frameImageModel?: string;
  latest?: SpecVersionOut | null;
}

/** TemplateVideoFieldOut */
export interface TemplateVideoFieldOut {
  key: string;
  label: string;
  type?: "text" | "list";
  source?: "text" | "audio";
  badge?: "" | "ai_guess" | "ai_draft";
  instruction?: string;
}

/** 站内新建一份文本资产（不传文件，直接写正文）。

`extension` 只认 md / txt：文件名后缀决定 `mime_type` 与内容寻址 key 的后缀，
不能由用户随便给一个 `.html`——那会让下载下来的东西被浏览器当页面执行。 */
export interface TextAssetIn {
  name: string;
  content: string;
  extension?: string;
  tagIds?: string[];
}

/** 文本正文 + 当前版本。详情页与编辑器用，不进列表。 */
export interface TextAssetOut {
  id: string;
  name: string;
  content: string;
  version: number;
  sha256: string;
  sizeBytes: number;
  excerpt: string;
  updatedAt?: string | null;
}

/** 把某一历史版本重新写成**新的一版**，不改历史行。 */
export interface TextAssetRestoreIn {
  version: number;
  expectedVersion?: number | null;
}

/** 在线编辑。`expected_version` 是**内容版本**，不是 `stateVersion`：
两个人同时打开编辑框时，后保存的人必须看到「正文已被改过」而不是静默覆盖。 */
export interface TextAssetUpdateIn {
  content: string;
  expectedVersion?: number | null;
  note?: string;
}

/** 一条历史版本。列表默认不带正文，按版本读时才带。 */
export interface TextAssetVersionOut {
  version: number;
  sha256: string;
  sizeBytes: number;
  excerpt: string;
  note?: string;
  createdBy: string;
  createdAt: string;
  content?: string | null;
}

/** TokenOut */
export interface TokenOut {
  /** 访问令牌，放进 `Authorization: Bearer <token>` */
  accessToken: string;
  /** 令牌类型，固定 Bearer */
  tokenType?: string;
  /** 有效期（秒），过期后请求返回 401 */
  expiresIn?: number;
  /** 刷新令牌，只用来换新的 accessToken，不能访问业务接口 */
  refreshToken?: string;
  /** 刷新令牌有效期（秒）；续期时滑动延长 */
  refreshExpiresIn?: number;
  /** 登录用户，可省一次 `/me` 请求 */
  user: MeOut;
}

/** TranscriptSegmentOut */
export interface TranscriptSegmentOut {
  startSec: number;
  endSec: number;
  original?: string;
  zh?: string;
}

/** TrendPointOut */
export interface TrendPointOut {
  date: string;
  statCost?: number;
  payOrderAmount?: number;
  payOrderCount?: number;
  roi?: number | null;
}

/** 局部更新（目前只开放展示属性，生成参数不可改，需重试）。 */
export interface UpdateTaskIn {
  /** 新标题 */
  title?: string | null;
  /** 收藏状态 */
  favorited?: boolean | null;
}

/** UpstreamModelOut */
export interface UpstreamModelOut {
  id: string;
}

/** 构成表的一行。 */
export interface UsageBreakdownItemOut {
  /** 维度 */
  dimension: UsageDimension;
  /** 维度内的稳定键 */
  key: string;
  /** 展示名 */
  label: string;
  /** 尝试次数 */
  total: number;
  /** 已产出数量 */
  quantity: number;
  /** 已产出视频总时长（秒） */
  durationSec: number;
  /** 占全部尝试次数的比例，0-1 */
  share: number;
}

/** 花费分解的一行（按用户 / 按模板）。 */
export interface UsageCostGroupOut {
  /** 维度内的稳定键：用户 ID / 模板 key */
  key: string;
  /** 展示名 */
  label: string;
  /** 净花费（整数分） */
  amountFen: number;
  /** 实付金额（整数分） */
  actualFen: number;
  /** 折算金额（整数分） */
  convertedFen: number;
  /** 这一组里的任务数 */
  tasks: number;
}

/** 一条记录的花费。

形状与任务中心的 `TaskCostOut` 一致（模块之间不互相 import，所以在这里
定义同形状的一份）。看板明细不做「免费队列」覆盖：生图作业没有
`billing_mode`，免费与否只有任务侧知道，明细照抄端口的状态。 */
export interface UsageCostItemOut {
  /** 净花费（整数分）；null = 未知，不是 0 */
  amountFen?: number | null;
  /** settled 已结算 / estimate 仅预估 / unknown 无数据 / free 免费队列 */
  state?: "settled" | "estimate" | "unknown" | "free";
  /** 计费单位：money 现金 / credits 积分；未知为 null */
  kind?: "money" | "credits" | null;
  /** 金额是否由积分按比例换算得出（换算过就有误差） */
  converted?: boolean;
  /** 已退回的积分/金额（整数分），无退款为 0 */
  refundedFen?: number;
  /** 花费发生的时刻（UTC）；未知为 null */
  occurredAt?: string | null;
}

/** 用量花费：汇总 + 趋势 + 按人 + 按模板（一次请求拿齐）。 */
export interface UsageCostOut {
  /** 区间汇总 */
  summary: UsageCostSummaryOut;
  /** 时间趋势（区间内补零） */
  trend: UsageCostTrendPointOut[];
  /** 按使用人分解；没有 `usage:read:all` 时只有本人 */
  byUser: UsageCostGroupOut[];
  /** 按模板分解；直接生成的任务归到「未使用模板」 */
  byTemplate: UsageCostGroupOut[];
}

/** 区间花费汇总。

`coveredTasks` / `uncoveredTasks` 的口径见读模型：有净额事件且金额已知的
任务算「覆盖」，只有预估 / 金额未知算「未覆盖」，一条事件都没有的任务
两个数都不计（前端显示「—」）。所以两数之和可能小于区间任务数。 */
export interface UsageCostSummaryOut {
  /** 净花费合计（整数分） */
  totalFen: number;
  /** 其中实付（非折算）的金额（整数分） */
  actualFen: number;
  /** 其中由积分按比例折算的金额（整数分） */
  convertedFen: number;
  /** 金额已知的任务数 */
  coveredTasks: number;
  /** 只有预估 / 金额未知的任务数 */
  uncoveredTasks: number;
}

/** 花费趋势上的一个点（区间内没花钱的那天也会补一个 0）。 */
export interface UsageCostTrendPointOut {
  /** 时间桶键：day=YYYY-MM-DD，week=该周周一 */
  bucket: string;
  /** 净花费（整数分） */
  amountFen: number;
  /** 实付金额（整数分） */
  actualFen: number;
  /** 折算金额（整数分） */
  convertedFen: number;
}

/** 看板总览：一次请求拿齐汇总 / 趋势 / 构成 / 模板×使用人。 */
export interface UsageOverviewOut {
  /** 区间汇总 */
  summary: UsageSummaryOut;
  /** 时间趋势 */
  trend: UsageTrendPointOut[];
  /** 构成行 */
  breakdown: UsageBreakdownItemOut[];
  /** 模板 × 使用人（只含有模板来源的记录） */
  templateUsers: UsageTemplateUserOut[];
  /** 实际接上的数据来源标识 */
  sources: string[];
}

/** 一条用量明细。 */
export interface UsageRecordOut {
  /** 记录 ID */
  id: string;
  /** 来源标识 */
  source: string;
  /** 展示标题 */
  title: string;
  /** 原始状态 */
  status: string;
  /** 模型目录 id */
  modelId: string;
  /** 模型可读名 */
  modelName: string;
  /** 本次产出数量 */
  quantity: number;
  /** 视频时长（秒） */
  durationSec: number;
  /** 创建时间（UTC） */
  createdAt: string;
  /** 使用人 ID */
  ownerId: string;
  /** 使用人可读名 */
  ownerName: string;
  /** 详情页深链接 */
  detailUrl: string;
  /** 模板 key（提交时快照）；直接生成时为 null */
  templateKey: string | null;
  /** 模板名（提交时快照）；直接生成时为 null */
  templateName: string | null;
  /** 这一条的花费；没有计费数据时 `state` 为 unknown，不要当 0 显示 */
  cost: UsageCostItemOut;
}

/** 一个来源（视频 / 生图 / 将来接上的音频…）的分项。 */
export interface UsageSourceOut {
  /** 来源标识 */
  source: string;
  /** 尝试次数 */
  total: number;
  /** 已产出次数 */
  succeeded: number;
  /** 失败次数 */
  failed: number;
  /** 排队 / 进行中 */
  pending: number;
  /** 已产出数量 */
  quantity: number;
  /** 已产出视频总时长（秒） */
  durationSec: number;
  /** 该来源取数失败时的原因；正常时为 null */
  error?: string | null;
}

/** 区间汇总。 */
export interface UsageSummaryOut {
  /** 区间起点（含） */
  start: string;
  /** 区间终点（含） */
  end: string;
  /** 实际使用的时间桶粒度 */
  granularity: UsageGranularity;
  /** **实际生效**的数据范围（越权请求会被降级为 mine） */
  scope: UsageScope;
  /** 尝试次数 */
  total: number;
  /** 已产出次数 */
  succeeded: number;
  /** 失败次数 */
  failed: number;
  /** 排队 / 进行中 */
  pending: number;
  /** 成功率，0-1 */
  successRate: number;
  /** 已产出数量合计 */
  quantity: number;
  /** 已产出视频总时长（秒） */
  durationSec: number;
  /** 平均单条视频时长（秒） */
  avgDurationSec: number;
  /** 各来源分项 */
  sources: UsageSourceOut[];
  /** 请求区间超过上限（365 天）被服务端截断；前端据此提示而不是画一段空白 */
  clamped?: boolean;
}

/** 一个封装作者在区间内的首发模板及用量。 */
export interface UsageTemplateAuthorOut {
  /** 作者账号 ID */
  ownerId: string;
  /** 作者可读名；目录不可用时为空 */
  ownerName: string;
  /** 区间内首次公开发布的模板数 */
  templateCount: number;
  /** 模板清单（含零使用） */
  templates: UsageTemplateItemOut[];
}

/** 封装（模板）用量看板：区间汇总 + 按作者分组。 */
export interface UsageTemplateAuthorsOut {
  /** 区间起点（UTC，含当日） */
  start: string;
  /** 区间终点（UTC，含当日） */
  end: string;
  /** **实际生效**的作者范围（越权会被降级为 mine） */
  scope: UsageScope;
  /** 请求区间超过上限被截断；前端据此提示 */
  clamped: boolean;
  /** 区间内首次公开发布的模板数 */
  templateCount: number;
  /** 区间内有首次公开发布模板的作者数 */
  authorCount: number;
  /** 尝试次数合计 */
  total: number;
  /** 成功次数合计 */
  succeeded: number;
  /** 失败次数合计 */
  failed: number;
  /** 排队 / 进行中合计 */
  pending: number;
  /** 成功率，0-1 */
  successRate: number;
  /** 按作者分组；mine 时只有本人 */
  authors: UsageTemplateAuthorOut[];
  /** 实际接上的数据来源标识（含取数失败的来源） */
  sources: string[];
}

/** 区间内首次公开发布的一张模板（封装）及其区间使用数据。 */
export interface UsageTemplateItemOut {
  /** 模板 key */
  templateKey: string;
  /** 模板当前名称 */
  templateName: string;
  /** 模板当前状态：published / testing / disabled */
  status: string;
  /** 当前已发布版本号；0 = 从未发布 */
  currentVersion: number;
  /** 首次公开发布时间（UTC） */
  firstPublishedAt: string;
  /** 尝试次数（所有来源合计） */
  total: number;
  /** 成功次数 */
  succeeded: number;
  /** 失败次数 */
  failed: number;
  /** 排队 / 进行中 */
  pending: number;
  /** 成功率，0-1 */
  successRate: number;
  /** 按来源拆分的用量（只含有数据的来源） */
  sources: UsageTemplateSourceOut[];
}

/** 一张模板在某一路来源（视频 / 生图）上的区间用量。 */
export interface UsageTemplateSourceOut {
  /** 来源标识 */
  source: string;
  /** 尝试次数 */
  total: number;
  /** 成功次数 */
  succeeded: number;
  /** 失败次数 */
  failed: number;
  /** 排队 / 进行中 */
  pending: number;
  /** 成功率，0-1 */
  successRate: number;
  /** 已产出数量（视频条数 / 图片张数） */
  quantity: number;
  /** 已产出视频总时长（秒） */
  durationSec: number;
}

/** 模板 × 使用人的一格。 */
export interface UsageTemplateUserOut {
  /** 模板 key */
  templateKey: string;
  /** 模板名（提交时快照） */
  templateName: string;
  /** 使用人 ID */
  ownerId: string;
  /** 使用人可读名；目录不可用时为空 */
  ownerName: string;
  /** 尝试次数 */
  total: number;
  /** 已产出次数 */
  succeeded: number;
  /** 已产出数量 */
  quantity: number;
}

/** 趋势上的一个点（区间内没有数据的那天也会补一个 0）。 */
export interface UsageTrendPointOut {
  /** 时间桶键：day=YYYY-MM-DD，week=该周周一 */
  bucket: string;
  /** 尝试次数 */
  total: number;
  /** 已产出次数 */
  succeeded: number;
  /** 失败次数 */
  failed: number;
  /** 排队 / 进行中 */
  pending: number;
  /** 已产出数量 */
  quantity: number;
  /** 已产出视频总时长（秒） */
  durationSec: number;
}

/** UserCreateIn */
export interface UserCreateIn {
  /** 登录名，3-64 位字母数字或 `. _ -`，会被转成小写 */
  username: string;
  /** 初始密码，管理员指定；至少 10 位，不能是纯数字 */
  password: string;
  /** 昵称，留空则与用户名相同 */
  displayName?: string;
  /** 邮箱 */
  email?: string | null;
  /** 头像 URL */
  avatarUrl?: string | null;
  /** 手机号，仅展示 */
  phone?: string | null;
  /** 职务，仅展示 */
  position?: string | null;
  /** 飞书账号 open_id（通讯录选择，可留空） */
  feishuOpenId?: string | null;
  /** 飞书账号显示名 */
  feishuName?: string;
  /** 岗位（多选），可留空 */
  jobRoles?: ("supervisor" | "director" | "shooter" | "editor" | "aigc")[];
  /** 角色 id 列表，可留空 */
  roleIds?: string[];
  /** 建号时加入的小组 id 列表，可留空；小组不存在会报 404 */
  groupIds?: string[];
}

/** UserOut */
export interface UserOut {
  /** 用户 ID */
  id: string;
  /** 登录名，入库前已转小写 */
  username: string;
  /** 昵称（顶栏展示用） */
  displayName?: string;
  /** 邮箱，未填为 null */
  email?: string | null;
  /** 头像 URL，未设置为 null */
  avatarUrl?: string | null;
  /** 手机号，仅展示，未填为 null */
  phone?: string | null;
  /** 职务，仅展示，未填为 null */
  position?: string | null;
  /** 绑定的飞书账号 open_id（通讯录选择）；未绑定为 null */
  feishuOpenId?: string | null;
  /** 绑定的飞书账号显示名 */
  feishuName?: string;
  /** 岗位（多选）：supervisor 主管 / director 编导 / shooter 拍摄 / editor 剪辑 / aigc */
  jobRoles?: ("supervisor" | "director" | "shooter" | "editor" | "aigc")[];
  /** 是否启用；停用后无法登录且令牌立即失效 */
  isActive?: boolean;
  /** 最后登录时间，从未登录为 null */
  lastLoginAt?: string | null;
  /** 创建时间（UTC） */
  createdAt: string;
  /** 拥有的角色 */
  roles?: RoleBriefOut[];
}

/** UserRolesIn */
export interface UserRolesIn {
  /** 整组替换，传空数组即清空 */
  roleIds?: string[];
}

/** UserUpdateIn */
export interface UserUpdateIn {
  /** 昵称 */
  displayName?: string | null;
  /** 邮箱；传 null 清空 */
  email?: string | null;
  /** 头像 URL；传 null 清空 */
  avatarUrl?: string | null;
  /** 手机号；传 null 清空 */
  phone?: string | null;
  /** 职务；传 null 清空 */
  position?: string | null;
  /** 飞书账号 open_id；传 null 清空绑定 */
  feishuOpenId?: string | null;
  /** 飞书账号显示名（随 feishuOpenId 一起传；清空绑定时忽略） */
  feishuName?: string | null;
  /** 岗位（多选，整组替换）；传 null 或空数组清空 */
  jobRoles?: ("supervisor" | "director" | "shooter" | "editor" | "aigc")[] | null;
  /** 启用/停用；不能停用自己，且必须保留一个启用的超管。不接受 null：停用请传 false，不想改就不要传这个字段 */
  isActive?: boolean | null;
}

/** ValidationError */
export interface ValidationError {
  loc: (string | number)[];
  msg: string;
  type: string;
  input?: unknown;
  ctx?: Record<string, unknown>;
}

/** VideoFieldValueOut */
export interface VideoFieldValueOut {
  key: string;
  label: string;
  type?: "text" | "list";
  source?: "text" | "audio";
  badge?: "" | "ai_guess" | "ai_draft" | "manual";
  value?: string | string[] | null;
  evidenceShots?: number[];
}

/** VideoTagGroupValueOut */
export interface VideoTagGroupValueOut {
  groupId: string;
  groupName: string;
  selectionMode?: "single" | "multi";
  aiSelectable?: boolean;
  tags?: TagRefOut[];
}

/** VideoTagSelectionIn */
export interface VideoTagSelectionIn {
  groupId: string;
  tagIds?: string[];
}

/** WorkOrderCountsOut */
export interface WorkOrderCountsOut {
  total?: number;
  pendingDispatch?: number;
  preparing?: number;
  waitingMaterial?: number;
  rework?: number;
  delivered?: number;
  cancelled?: number;
}

/** WorkOrderCreateIn */
export interface WorkOrderCreateIn {
  versionId: string;
  dueAt?: string;
  note?: string;
}

/** WorkOrderEligibleVersionOut */
export interface WorkOrderEligibleVersionOut {
  scriptId: string;
  scriptTitle?: string;
  versionId: string;
  versionNo?: number;
  category?: string;
  frameworkCode?: string;
  qId?: string;
  qCode?: string;
  pId?: string;
  pCode?: string;
  ownerId?: string;
  ownerName?: string;
  pFinishedAt?: string | null;
  segmentKeys?: string[];
}

/** WorkOrderListOut */
export interface WorkOrderListOut {
  items?: WorkOrderSummaryOut[];
  total?: number;
  page?: number;
  pageSize?: number;
  counts?: WorkOrderCountsOut;
}

/** WorkOrderOut */
export interface WorkOrderOut {
  id: string;
  code: string;
  scriptId: string;
  scriptTitle?: string;
  versionId: string;
  versionNo?: number;
  frameworkCode?: string;
  qCode?: string;
  pCode?: string;
  ownerId?: string;
  ownerName?: string;
  dueAt?: string;
  note?: string;
  status?: string;
  progress?: WorkOrderProgressOut;
  createdAt: string;
  updatedAt: string;
  qId?: string;
  pId?: string;
  segments?: WorkOrderSegmentOut[];
}

/** WorkOrderProgressOut */
export interface WorkOrderProgressOut {
  total?: number;
  pending?: number;
  inProgress?: number;
  delivered?: number;
  accepted?: number;
}

/** WorkOrderSegmentOut */
export interface WorkOrderSegmentOut {
  id: string;
  workOrderId?: string;
  segmentKey?: string;
  seq?: number;
  title?: string;
  content?: string;
  visual?: string;
  subtitle?: string;
  method?: string;
  assigneeId?: string;
  dueAt?: string;
  effectiveDueAt?: string;
  status?: string;
  libraryAssetId?: string;
  materialId?: string;
  note?: string;
}

/** WorkOrderSegmentPatchIn */
export interface WorkOrderSegmentPatchIn {
  id: string;
  method?: "" | "aigc" | "live" | "edit" | "existing" | null;
  assigneeId?: string | null;
  dueAt?: string | null;
  status?: "pending" | "in_progress" | "delivered" | "accepted" | null;
  libraryAssetId?: string | null;
  note?: string | null;
}

/** WorkOrderSegmentsUpdateIn */
export interface WorkOrderSegmentsUpdateIn {
  segments: WorkOrderSegmentPatchIn[];
}

/** WorkOrderSummaryOut */
export interface WorkOrderSummaryOut {
  id: string;
  code: string;
  scriptId: string;
  scriptTitle?: string;
  versionId: string;
  versionNo?: number;
  frameworkCode?: string;
  qCode?: string;
  pCode?: string;
  ownerId?: string;
  ownerName?: string;
  dueAt?: string;
  note?: string;
  status?: string;
  progress?: WorkOrderProgressOut;
  createdAt: string;
  updatedAt: string;
}

/** WorkOrderUpdateIn */
export interface WorkOrderUpdateIn {
  status?: "pending_dispatch" | "preparing" | "waiting_material" | "rework" | "delivered" | "cancelled" | null;
  dueAt?: string | null;
  note?: string | null;
}

/** YytSyncRunOut */
export interface YytSyncRunOut {
  id: string;
  statDate: string;
  trigger: string;
  status: string;
  rows?: number;
  pages?: number;
  error?: string;
  startedAt: string;
  finishedAt?: string | null;
}

/** YytSyncStatusOut */
export interface YytSyncStatusOut {
  dataStartDate?: string | null;
  dataEndDate?: string | null;
  dayCount?: number;
  videoCount?: number;
  lastRun?: YytSyncRunOut | null;
  recentRuns?: YytSyncRunOut[];
  scheduleHour?: number;
  scheduleMinute?: number;
  rerollDays?: number;
  bootstrapDays?: number;
}

/** YytSyncTriggerIn */
export interface YytSyncTriggerIn {
  startDate: string;
  endDate: string;
}

/** YytSyncTriggerOut */
export interface YytSyncTriggerOut {
  queued?: boolean;
  days?: number;
  message?: string;
}

/** ApiResponse[ModelListOut] */
export interface core__response__ApiResponse_ModelListOut___1 {
  /** 0 表示成功，其余为业务错误码 */
  code?: number;
  message?: string;
  data?: modules__catalog__schema__ModelListOut | null;
}

/** ApiResponse[ModelListOut] */
export interface core__response__ApiResponse_ModelListOut___2 {
  /** 0 表示成功，其余为业务错误码 */
  code?: number;
  message?: string;
  data?: modules__model_driver__schema__ModelListOut | null;
}

/** ApiResponse[TaskOut] */
export interface core__response__ApiResponse_TaskOut___1 {
  /** 0 表示成功，其余为业务错误码 */
  code?: number;
  message?: string;
  data?: modules__model_driver__schema__TaskOut | null;
}

/** ApiResponse[TaskOut] */
export interface core__response__ApiResponse_TaskOut___2 {
  /** 0 表示成功，其余为业务错误码 */
  code?: number;
  message?: string;
  data?: modules__task__schema__TaskOut | null;
}

/** ModelListOut */
export interface modules__catalog__schema__ModelListOut {
  items?: modules__catalog__schema__ModelOut[];
  total?: number;
}

/** ModelOut */
export interface modules__catalog__schema__ModelOut {
  id: string;
  label: string;
  capability: Capability;
  provider: string;
  description?: string;
  paramSchema?: Record<string, unknown>;
  /** 这个模型最多接受几张参考图（图生图 / 多图合成），`0` 表示纯文生图。参考图不是 `paramSchema` 里的参数：它的值是「一批图片」，提交时走 `referenceLibraryIds` 这条独立入参 */
  maxReferences?: number;
  /** 这个模型能不能跑替换链（按「原片 + 素材包」替换）。由驱动声明，模板目录按它筛；调用方不得从槽位组合推断 */
  replacement?: boolean;
  /** 这个模型能收哪几类参考素材（`image` / `video` / `audio`），空数组 = 纯文生图。前端据此渲染参考素材的类型筛选与数量上限，不在界面里写死 */
  referenceKinds?: string[];
  /** 按素材类型分开的上限（键是 `image` / `audio` …）。`maxReferences` 仍是总数上限，两者要一起守；空对象 = 供应商没声明 */
  referenceLimits?: Record<string, ReferenceLimitOut>;
  /** 兼容历史模型 id 或旧展示名的别名列表，供前端解析存量模板/任务 */
  aliases?: string[];
  isDefault?: boolean;
}

/** 新建 / 重命名标签。

`parent_id` **只在新建时生效**：给一个父标签的 id 就建成它的下一级（最多三级），
留 null 建成一级。改名时不改层级，走 `PATCH /tags/{id}/parent`——把改名与移动混在
一个接口里，会让「只想改个错别字」的请求顺手改变整棵树的形状。 */
export interface modules__library__schema__TagIn {
  name: string;
  parentId?: string | null;
}

/** 移动标签：`parentId` 指向一个父标签（最多到二级），`null` 表示提升为一级。 */
export interface modules__library__schema__TagParentIn {
  parentId?: string | null;
}

/** ModelListOut */
export interface modules__model_driver__schema__ModelListOut {
  items?: modules__model_driver__schema__ModelOut[];
  total?: number;
}

/** ModelOut */
export interface modules__model_driver__schema__ModelOut {
  id: string;
  label: string;
  capability: string;
  provider: string;
  description?: string;
  paramSchema?: Record<string, unknown>;
  /** 这个模型能不能跑替换链（按「原片 + 素材包」替换人物/产品/场景）。由驱动声明：模板目录据此筛选，调用方不得从槽位组合推断 */
  replacement?: boolean;
  /** 这个模型最多接受几张参考图（图生图 / 多图合成），`0` 表示纯文生图。参考图不是 `paramSchema` 里的参数：它的值是「一批图片」，提交时走 `referenceUrls` 这条独立入参 */
  maxReferences?: number;
}

/** TaskOut */
export interface modules__model_driver__schema__TaskOut {
  id: string;
  name?: string;
  model: string;
  capability: string;
  status: string;
  progress?: number;
  outputUrl?: string | null;
  coverUrl?: string | null;
  error?: string | null;
  externalId?: string | null;
  ownerId?: string;
  source?: string;
  submitAttempts?: number;
  createdAt?: string | null;
}

/** 任务出参：字段名与前端 `VideoTask` 完全一致。 */
export interface modules__task__schema__TaskOut {
  /** 任务 ID */
  id: string;
  /** 标题 */
  title: string;
  /** 状态：queued 排队 / running 生成中 / completed 完成 / failed 失败 / cancelled 已取消 */
  status: TaskStatus;
  /** 模型展示名，如 `Seedance 2.5` */
  model: string;
  /** 模型目录 id，与 `GET /api/v1/models` 的 `id` 对齐 */
  modelId?: string | null;
  /** 视频时长（秒） */
  durationSec: number;
  /** 画幅比例 */
  aspectRatio: AspectRatio;
  /** 生成进度 0-100 */
  progress?: number;
  /** 封面图 URL，未生成完时为空串 */
  coverUrl?: string;
  /** 画面描述 */
  prompt?: string;
  /** 风格预设标识，未设置时为 null */
  stylePreset?: string | null;
  /** 参考图资产 id（资产库 v2），**按顺序生效**；图生视频用。只接受 `image` 类型、当前账号可读、未在回收站或草稿里的资产 */
  referenceLibraryIds?: string[];
  /** 绑定的文本资产 id（顺序即 `{{Text N}}` 编号） */
  textLibraryIds?: string[];
  /** 绑定的文案与版本快照（不含正文） */
  textBindings?: Record<string, unknown>[];
  /** 本次生成所用素材（参考图 / 原片）上的标签名（短名），去重后按出现顺序。只包含**当前账号还能读到、且素材仍在库里（active）**的那些素材上的标签；没有标签时为空数组 */
  materialTags?: string[];
  /** 作者用户 ID */
  authorId: string;
  /** 作者昵称快照（改名不回填历史） */
  authorName?: string;
  /** 当前账号是否已收藏 */
  favorited?: boolean;
  /** 任务当前是否可取消（不含权限判断）：未提交的排队任务可直接取消；已提交的只有供应商仍在排队且驱动声明支持取消时才为 true */
  canCancel?: boolean;
  /** 是否允许下载：已成功且有产物 */
  downloadable?: boolean;
  /** 失败原因，成功时为 null */
  errorMessage?: string | null;
  /** 创建时间（UTC） */
  createdAt: string;
  /** 更新时间（UTC） */
  updatedAt: string;
  /** 开始生成时间，未开始为 null */
  startedAt?: string | null;
  /** 去字幕版；没有派生过时为 null。前端据此显示进度与「原片/去字幕」切换 */
  subtitleErase?: TaskVariantOut | null;
  /** 上游任务标识，形如 `<归档工作区>:<上游 task_id>`。**给排队查询用**：LibTV 的队列位次只能按上游 task_id 查，前端拿它拆出 task_id 去`POST /model-driver/libtv/progress`，不必由后端再存一份排队快照 */
  externalId?: string | null;
  /** 本次生成的花费；没有计费数据时 `state` 为 unknown，不要当 0 显示 */
  cost?: TaskCostOut;
}

/** 新建 / 重命名标签。`parentId` 留空 = 一级维度。 */
export interface modules__template_pack__spec_schema__TagIn {
  name: string;
  parentId?: string | null;
}

/** 移动层级。`parentId` 留空 = 提升为一级。 */
export interface modules__template_pack__spec_schema__TagParentIn {
  parentId?: string | null;
}

/* --------------------- 接口 → data 类型（已解包封套） --------------------- */

/** 键是 `METHOD path`，值是去掉 {code,message,data} 封套后的类型 */
export interface EndpointData {
  /** 保存默认供应商与降级顺序（第一项为默认） */
  "PUT /api/v1/asr-config/chain": AsrProvidersOut;
  /** 列出语音识别供应商与降级链（密钥脱敏） */
  "GET /api/v1/asr-config/providers": AsrProvidersOut;
  /** 新增或更新语音识别供应商，下一次转写即生效 */
  "PUT /api/v1/asr-config/providers": AsrProviderOut;
  /** 删除语音识别供应商配置 */
  "DELETE /api/v1/asr-config/providers/{name}": AsrProvidersOut;
  /** 我的导出记录 */
  "GET /api/v1/exports": Page<ExportOut>;
  /** 创建导出（异步生成，202） */
  "POST /api/v1/exports": ExportOut;
  /** 可导出的数据源 */
  "GET /api/v1/exports/sources": ExportSourceOut[];
  /** 删除导出（连带产物） */
  "DELETE /api/v1/exports/{export_id}": unknown;
  /** 导出详情 */
  "GET /api/v1/exports/{export_id}": ExportDetailOut;
  /** 下载导出文件（本地驱动直出，远端驱动 307） */
  "GET /api/v1/exports/{export_id}/download": unknown;
  /** 提交生图 */
  "POST /api/v1/generations/image": ImageJobOut;
  /** 存活探针 */
  "GET /api/v1/health": HealthOut;
  /** 就绪探针（检查依赖） */
  "GET /api/v1/health/ready": ReadyOut;
  /** 飞书通讯录部门列表 */
  "GET /api/v1/identity/feishu/departments": FeishuDepartmentsOut;
  /** 飞书通讯录成员搜索（分页） */
  "GET /api/v1/identity/feishu/users": Page<FeishuUserOut>;
  /** 小组列表（含成员与权限） */
  "GET /api/v1/identity/groups": GroupOut[];
  /** 新建小组 */
  "POST /api/v1/identity/groups": GroupOut;
  /** 删除小组（同时清成员与授权） */
  "DELETE /api/v1/identity/groups/{group_id}": null;
  /** 小组详情 */
  "GET /api/v1/identity/groups/{group_id}": GroupOut;
  /** 编辑小组资料 */
  "PATCH /api/v1/identity/groups/{group_id}": GroupOut;
  /** 小组成员列表 */
  "GET /api/v1/identity/groups/{group_id}/members": UserOut[];
  /** 设置小组成员（整组替换） */
  "PUT /api/v1/identity/groups/{group_id}/members": GroupOut;
  /** 设置小组整体权限（整组替换） */
  "PUT /api/v1/identity/groups/{group_id}/permissions": GroupOut;
  /** 登录换取令牌 */
  "POST /api/v1/identity/login": TokenOut;
  /** 退出登录（作废当前会话，幂等） */
  "POST /api/v1/identity/logout": null;
  /** 当前用户（含角色与权限码） */
  "GET /api/v1/identity/me": MeOut;
  /** 修改自己的资料 */
  "PATCH /api/v1/identity/me": MeOut;
  /** 我的登录记录 */
  "GET /api/v1/identity/me/logins": LoginEventListOut;
  /** 修改自己的密码 */
  "POST /api/v1/identity/me/password": null;
  /** 退出所有其他设备（保留当前） */
  "DELETE /api/v1/identity/me/sessions": RevokedSessionsOut;
  /** 我的登录会话 */
  "GET /api/v1/identity/me/sessions": SessionOut[];
  /** 踢掉我的一条会话 */
  "DELETE /api/v1/identity/me/sessions/{session_id}": null;
  /** 口令策略（匿名） */
  "GET /api/v1/identity/password-policy": PasswordPolicyOut;
  /** 「分组 → 用户」的完整树（权限总览的左栏） */
  "GET /api/v1/identity/permission-tree": PermissionTreeOut;
  /** 全部权限点（按分组，供角色编辑界面） */
  "GET /api/v1/identity/permissions": PermissionCatalogOut;
  /** 用刷新令牌换取新令牌 */
  "POST /api/v1/identity/refresh": TokenOut;
  /** 角色列表（含权限与人数） */
  "GET /api/v1/identity/roles": RoleOut[];
  /** 创建角色 */
  "POST /api/v1/identity/roles": RoleOut;
  /** 删除角色 */
  "DELETE /api/v1/identity/roles/{role_id}": null;
  /** 编辑角色 */
  "PATCH /api/v1/identity/roles/{role_id}": RoleOut;
  /** 设置角色权限（整组替换） */
  "PUT /api/v1/identity/roles/{role_id}/permissions": RoleOut;
  /** 团队基础权限（全体启用账号） */
  "GET /api/v1/identity/team/permissions": string[];
  /** 设置团队基础权限（整组替换） */
  "PUT /api/v1/identity/team/permissions": string[];
  /** 用户列表 */
  "GET /api/v1/identity/users": Page<UserOut>;
  /** 创建用户 */
  "POST /api/v1/identity/users": UserOut;
  /** 停用用户（保留历史归属） */
  "DELETE /api/v1/identity/users/{user_id}": UserOut;
  /** 用户详情 */
  "GET /api/v1/identity/users/{user_id}": UserOut;
  /** 编辑用户（含停用） */
  "PATCH /api/v1/identity/users/{user_id}": UserOut;
  /** 用户有效权限与四层来源 */
  "GET /api/v1/identity/users/{user_id}/effective-permissions": EffectivePermissionsOut;
  /** 某账号的登录记录 */
  "GET /api/v1/identity/users/{user_id}/logins": LoginEventListOut;
  /** 用户的个人例外（只对他关掉的权限码） */
  "GET /api/v1/identity/users/{user_id}/permission-exceptions": string[];
  /** 设置个人例外（整组替换；不动他的授予） */
  "PUT /api/v1/identity/users/{user_id}/permission-exceptions": string[];
  /** 用户单独授予的权限 */
  "GET /api/v1/identity/users/{user_id}/permissions": string[];
  /** 设置个人权限（整组替换） */
  "PUT /api/v1/identity/users/{user_id}/permissions": string[];
  /** 管理员重置密码 */
  "POST /api/v1/identity/users/{user_id}/reset-password": null;
  /** 踢下线（吊销该用户全部会话） */
  "POST /api/v1/identity/users/{user_id}/revoke-sessions": RevokedSessionsOut;
  /** 设置用户角色（整组替换） */
  "PUT /api/v1/identity/users/{user_id}/roles": UserOut;
  /** 批量删除生图记录 */
  "DELETE /api/v1/images": DeleteImagesOut;
  /** 生图历史（分页） */
  "GET /api/v1/images": Page<ImageJobOut>;
  /** 重试失败的生图 */
  "POST /api/v1/images/{job_id}/retry": ImageRetryOut;
  /** 我的收件箱（分页） */
  "GET /api/v1/inbox/messages": Page<InboxMessageOut>;
  /** 发布消息通知（需 inbox:send） */
  "POST /api/v1/inbox/messages": InboxNotificationOut;
  /** 全部标记已读 */
  "POST /api/v1/inbox/messages/read-all": InboxReadAllOut;
  /** 标记一条消息已读（幂等） */
  "POST /api/v1/inbox/messages/{message_id}/read": InboxMessageOut;
  /** 投递站内通知（服务间，X-Inbox-Service-Token 校验） */
  "POST /api/v1/inbox/notifications": InboxNotificationOut;
  /** 接收人角色筛选项（需 inbox:send） */
  "GET /api/v1/inbox/recipient-roles": InboxRecipientRoleOut[];
  /** 可选接收人（启用用户，分页，需 inbox:send） */
  "GET /api/v1/inbox/recipients": Page<InboxRecipientOut>;
  /** 服务间取人（X-Inbox-Service-Token 校验；按权限码或姓名精确匹配启用用户） */
  "POST /api/v1/inbox/service/recipients": InboxServiceRecipientsOut;
  /** 服务间开/更新待办（X-Inbox-Service-Token 校验，按 source+refKey+userId 幂等） */
  "POST /api/v1/inbox/service/todos": InboxServiceTodoOut;
  /** 服务间关闭待办（X-Inbox-Service-Token 校验；按 todoId 或 source+refKey） */
  "POST /api/v1/inbox/service/todos/close": InboxServiceTodoCloseOut;
  /** 铃铛汇总：未读总数 + 最近 3 条未读 */
  "GET /api/v1/inbox/summary": InboxSummaryOut;
  /** 我的待办（分页，可按状态筛选） */
  "GET /api/v1/inbox/todos": Page<InboxTodoOut>;
  /** 完成待办 */
  "POST /api/v1/inbox/todos/{todo_id}/complete": InboxTodoOut;
  /** 重新打开待办 */
  "POST /api/v1/inbox/todos/{todo_id}/reopen": InboxTodoOut;
  /** 未读总数（未读消息 + 待处理待办） */
  "GET /api/v1/inbox/unread-count": InboxUnreadCountOut;
  /** 资产库列表（分页 + 分面） */
  "GET /api/v1/library/assets": LibraryAssetPage;
  /** 批量写：逐条判定，部分失败返回明细 */
  "POST /api/v1/library/assets/bulk": BulkOut;
  /** 生成结果入库（落草稿箱，按 sourceKey 幂等） */
  "POST /api/v1/library/assets/from-generation": IngestOut;
  /** 上传图片 / 视频 / 音频 / 文本（流式，按内容秒传） */
  "POST /api/v1/library/assets/upload": LibraryAssetOut;
  /** 移入回收站（软删，可恢复） */
  "DELETE /api/v1/library/assets/{asset_id}": null;
  /** 资产详情（含标签与生成参数） */
  "GET /api/v1/library/assets/{asset_id}": LibraryAssetDetailOut;
  /** 改名 / 换标签（不含可见性） */
  "PATCH /api/v1/library/assets/{asset_id}": LibraryAssetDetailOut;
  /** 下载或预览原文件 */
  "GET /api/v1/library/assets/{asset_id}/file": unknown;
  /** 视频截帧（指定时间点，image/jpeg） */
  "GET /api/v1/library/assets/{asset_id}/frame": unknown;
  /** 读取悬浮大图（长边 1280 的派生图） */
  "GET /api/v1/library/assets/{asset_id}/large": unknown;
  /** 受控公共预览（视频给派生流） */
  "GET /api/v1/library/assets/{asset_id}/preview": unknown;
  /** 设置用途：普通素材 / 模板案例 */
  "POST /api/v1/library/assets/{asset_id}/purpose": LibraryAssetOut;
  /** 浏览器兼容视频预览（派生流，不改原片） */
  "GET /api/v1/library/assets/{asset_id}/stream": unknown;
  /** 读取文本正文与当前版本 */
  "GET /api/v1/library/assets/{asset_id}/text": TextAssetOut;
  /** 在线编辑文本（追加一版，可带 expectedVersion 防覆盖） */
  "PUT /api/v1/library/assets/{asset_id}/text": TextAssetOut;
  /** 纯文本取件（text/plain + nosniff） */
  "GET /api/v1/library/assets/{asset_id}/text/raw": unknown;
  /** 恢复历史版本（写成新的一版，不改历史行） */
  "POST /api/v1/library/assets/{asset_id}/text/restore": TextAssetOut;
  /** 文本版本历史（默认不带正文） */
  "GET /api/v1/library/assets/{asset_id}/text/versions": TextAssetVersionOut[];
  /** 读取某一历史版本正文 */
  "GET /api/v1/library/assets/{asset_id}/text/versions/{number}": TextAssetVersionOut;
  /** 读取缩略图 */
  "GET /api/v1/library/assets/{asset_id}/thumbnail": unknown;
  /** 我最近发起的打包任务 */
  "GET /api/v1/library/downloads": DownloadJobOut[];
  /** 发起批量打包（异步，返回任务） */
  "POST /api/v1/library/downloads": DownloadJobOut;
  /** 打包任务状态 */
  "GET /api/v1/library/downloads/{job_id}": DownloadJobOut;
  /** 取打包好的 zip */
  "GET /api/v1/library/downloads/{job_id}/file": unknown;
  /** 草稿采纳：进入个人素材库 */
  "POST /api/v1/library/drafts/{asset_id}/approve": LibraryAssetDetailOut;
  /** 草稿驳回：进回收站，可恢复回草稿 */
  "POST /api/v1/library/drafts/{asset_id}/reject": LibraryAssetDetailOut;
  /** 资产库分面统计 */
  "GET /api/v1/library/facets": LibraryFacets;
  /** 我的小组（含是否负责人） */
  "GET /api/v1/library/groups": LibraryGroupOut[];
  /** 设置小组负责人（整体替换） */
  "PUT /api/v1/library/groups/{group_id}/leaders": string[];
  /** 封装列表（模板库选择器用） */
  "GET /api/v1/library/packs": PackSummaryOut[];
  /** 建封装：把一组素材打成一个包 */
  "POST /api/v1/library/packs": PackOut;
  /** 封装列表（分页，模板库选择器用） */
  "GET /api/v1/library/packs/page": Page<PackSummaryOut>;
  /** 封装详情（成员与预览） */
  "GET /api/v1/library/packs/{pack_id}": PackOut;
  /** 改封装（名字 / 成员） */
  "PATCH /api/v1/library/packs/{pack_id}": PackOut;
  /** 选择器：只返回库内资产 */
  "GET /api/v1/library/selection": LibrarySelectionPage;
  /** 申请单列表（我提交的 / 待我审核） */
  "GET /api/v1/library/share-requests": ShareRequestOut[];
  /** 发起共享 / 撤销共享申请 */
  "POST /api/v1/library/share-requests": ShareRequestOut;
  /** 通过申请 */
  "POST /api/v1/library/share-requests/{request_id}/approve": ShareRequestOut;
  /** 撤回自己提交的申请 */
  "POST /api/v1/library/share-requests/{request_id}/cancel": ShareRequestOut;
  /** 驳回申请 */
  "POST /api/v1/library/share-requests/{request_id}/reject": ShareRequestOut;
  /** 上传模板库参考视频（只收视频） */
  "POST /api/v1/library/source-videos": LibraryAssetOut;
  /** 标签列表（两级平铺，含当前入口的素材数，按添加时间排序） */
  "GET /api/v1/library/tags": LibraryTagStatOut[];
  /** 新建标签（同名返回已有那条） */
  "POST /api/v1/library/tags": LibraryTagOut;
  /** 删除标签（旗下子级提升一级，资产不受影响） */
  "DELETE /api/v1/library/tags/{tag_id}": null;
  /** 重命名标签（不做隐式合并） */
  "PATCH /api/v1/library/tags/{tag_id}": LibraryTagOut;
  /** 移动标签层级（parentId 为空则提升为一级，最多两级） */
  "PATCH /api/v1/library/tags/{tag_id}/parent": LibraryTagOut;
  /** 站内新建文本资产（直接写正文，不传文件） */
  "POST /api/v1/library/text-assets": TextAssetOut;
  /** 彻底删除（不可逆，先过引用检查） */
  "DELETE /api/v1/library/trash/{asset_id}": null;
  /** 从回收站恢复（强制回到个人库，不恢复共享） */
  "POST /api/v1/library/trash/{asset_id}/restore": LibraryAssetDetailOut;
  /** 保存默认模型与降级顺序（第一项为默认） */
  "PUT /api/v1/llm-config/model-chain": LlmProvidersOut;
  /** 列出 LLM 供应商配置（密钥脱敏） */
  "GET /api/v1/llm-config/providers": LlmProvidersOut;
  /** 新增或更新 LLM 供应商，下一次请求即生效 */
  "PUT /api/v1/llm-config/providers": LlmProviderOut;
  /** 删除 LLM 供应商配置 */
  "DELETE /api/v1/llm-config/providers/{name}": LlmProvidersOut;
  /** 从供应商网关拉取真实模型 id */
  "POST /api/v1/llm-config/providers/{name}/models:fetch": FetchModelsOut;
  /** 重命名供应商（同步迁移键、模型前缀、降级链） */
  "POST /api/v1/llm-config/providers/{name}/rename": LlmProviderOut;
  /** 对供应商发一次真实最小请求 */
  "POST /api/v1/llm-config/providers/{name}/test": ProviderTestOut;
  /** 剪辑素材列表 */
  "GET /api/v1/mixcut/assets": Page<MixcutAssetOut>;
  /** 从素材库加入镜头库 */
  "POST /api/v1/mixcut/assets": MixcutAssetsAddedOut;
  /** 批量整理素材 */
  "POST /api/v1/mixcut/assets/bulk": MixcutBulkOut;
  /** 复制素材为新的引用（按引用 id） */
  "POST /api/v1/mixcut/assets/copy": MixcutAssetsCopiedOut;
  /** 移动素材到产品/文件夹（按引用 id） */
  "POST /api/v1/mixcut/assets/move": MixcutAssetsMovedOut;
  /** 素材特殊范围计数 */
  "GET /api/v1/mixcut/assets/summary": MixcutAssetSummaryOut;
  /** 移出镜头库（按引用 id） */
  "DELETE /api/v1/mixcut/assets/{reference_id}": MixcutAssetRemovedOut;
  /** 剪辑素材详情（按引用 id） */
  "GET /api/v1/mixcut/assets/{reference_id}": MixcutAssetOut;
  /** 改类别或标签（按引用 id） */
  "PATCH /api/v1/mixcut/assets/{reference_id}": MixcutAssetOut;
  /** 混剪引用素材的浏览器兼容视频预览 */
  "GET /api/v1/mixcut/assets/{reference_id}/stream": unknown;
  /** 混剪引用素材的缩略图 */
  "GET /api/v1/mixcut/assets/{reference_id}/thumbnail": unknown;
  /** 新增类别 */
  "POST /api/v1/mixcut/categories": MixcutCategoryOut;
  /** 删除类别 */
  "DELETE /api/v1/mixcut/categories/{category_id}": MixcutRemovedOut;
  /** 改类别 */
  "PATCH /api/v1/mixcut/categories/{category_id}": MixcutCategoryOut;
  /** 读取当前生产分类模型 id（轻量只读，不含提示词/参数） */
  "GET /api/v1/mixcut/classification/model": MixcutClassifyModelOut;
  /** 读取素材分类生产配置（未保存过返回代码默认值） */
  "GET /api/v1/mixcut/classification/settings": MixcutClassificationSettingsOut;
  /** 保存素材分类生产配置（只有显式保存才写） */
  "PUT /api/v1/mixcut/classification/settings": MixcutClassificationSettingsOut;
  /** 分类任务历史（按发起时间倒序分页，只回汇总） */
  "GET /api/v1/mixcut/classification/tasks": Page<MixcutClassifyTaskSummaryOut>;
  /** 从未分类素材发起 AI 分类任务（排队，逐条产出建议） */
  "POST /api/v1/mixcut/classification/tasks": MixcutClassifyTaskOut;
  /** 分类任务状态、汇总与逐条建议 */
  "GET /api/v1/mixcut/classification/tasks/{task_id}": MixcutClassifyTaskOut;
  /** 应用人工编辑后的分类建议（冲突条目跳过，不覆盖人工结果） */
  "POST /api/v1/mixcut/classification/tasks/{task_id}/apply": MixcutClassifyApplyOut;
  /** 取消分类任务（未开始的素材不再发送） */
  "POST /api/v1/mixcut/classification/tasks/{task_id}/cancel": MixcutClassifyTaskOut;
  /** 手动重试一条失败的分类建议（只重发这一条） */
  "POST /api/v1/mixcut/classification/tasks/{task_id}/suggestions/{suggestion_id}/retry": MixcutClassifyTaskOut;
  /** 用一条现有素材测试视频分类（只读，不写素材/建议/生产配置） */
  "POST /api/v1/mixcut/classification/test": MixcutClassifyTestOut;
  /** 重试失败的片子 */
  "POST /api/v1/mixcut/cuts/{cut_id}/retry": MixcutOrderOut;
  /** 审核一条成片 */
  "POST /api/v1/mixcut/cuts/{cut_id}/review": MixcutOrderOut;
  /** 审片字幕文本（自动字幕识别结果） */
  "GET /api/v1/mixcut/cuts/{cut_id}/subtitle": MixcutCutSubtitleOut;
  /** 保存审片字幕文本（只改文字，不改时间点） */
  "PATCH /api/v1/mixcut/cuts/{cut_id}/subtitle": MixcutCutSubtitleOut;
  /** 一条成片的缩略图 */
  "GET /api/v1/mixcut/cuts/{cut_id}/thumbnail": unknown;
  /** 播放一条成片 */
  "GET /api/v1/mixcut/cuts/{cut_id}/video": unknown;
  /** 文件夹列表（只读，前端自己拼树） */
  "GET /api/v1/mixcut/folders": MixcutFolderOut[];
  /** 新建文件夹（受深度上限约束） */
  "POST /api/v1/mixcut/folders": MixcutFolderOut;
  /** 删除空文件夹 */
  "DELETE /api/v1/mixcut/folders/{folder_id}": MixcutRemovedOut;
  /** 改名 / 排序 / 移动文件夹 */
  "PATCH /api/v1/mixcut/folders/{folder_id}": MixcutFolderOut;
  /** 复制文件夹（目录结构 + 其中的引用） */
  "POST /api/v1/mixcut/folders/{folder_id}/copy": MixcutFolderCopyOut;
  /** 我的框架 */
  "GET /api/v1/mixcut/frameworks": MixcutFrameworkOut[];
  /** 新建框架 */
  "POST /api/v1/mixcut/frameworks": MixcutFrameworkOut;
  /** 删除框架 */
  "DELETE /api/v1/mixcut/frameworks/{framework_id}": MixcutRemovedOut;
  /** 框架详情 */
  "GET /api/v1/mixcut/frameworks/{framework_id}": MixcutFrameworkOut;
  /** 编辑框架 */
  "PATCH /api/v1/mixcut/frameworks/{framework_id}": MixcutFrameworkOut;
  /** 混剪成片库：已通过并入库的成片 */
  "GET /api/v1/mixcut/library/cuts": MixcutLibraryPageOut;
  /** 混剪范围限制（只读） */
  "GET /api/v1/mixcut/limits": MixcutLimitsOut;
  /** 我的混剪工单 */
  "GET /api/v1/mixcut/orders": Page<MixcutOrderOut>;
  /** 创建混剪工单 */
  "POST /api/v1/mixcut/orders": MixcutOrderOut;
  /** 预估能出几条 */
  "POST /api/v1/mixcut/orders/estimate": MixcutEstimateOut;
  /** 某段的候选池明细（补充/取消用） */
  "POST /api/v1/mixcut/orders/pool-preview": MixcutPoolPreviewOut;
  /** 任务中心：工单轻量摘要 */
  "GET /api/v1/mixcut/orders/summary": MixcutTaskCenterPageOut;
  /** 准备语音转写候选池（口播去重/自动字幕共用；只入队，不等待） */
  "POST /api/v1/mixcut/orders/voiceover-prepare": MixcutVoiceoverStatusOut;
  /** 混剪工单详情 */
  "GET /api/v1/mixcut/orders/{order_id}": MixcutOrderOut;
  /** 编辑草稿 */
  "PATCH /api/v1/mixcut/orders/{order_id}": MixcutOrderOut;
  /** 取消工单 */
  "POST /api/v1/mixcut/orders/{order_id}/cancel": MixcutOrderOut;
  /** 同款再下单预填 */
  "GET /api/v1/mixcut/orders/{order_id}/reuse": MixcutOrderReuseOut;
  /** 审片数据 */
  "GET /api/v1/mixcut/orders/{order_id}/review": MixcutOrderReviewOut;
  /** 批量通过 */
  "POST /api/v1/mixcut/orders/{order_id}/review/approve-all": MixcutReviewBatchOut;
  /** 提交工单开始渲染 */
  "POST /api/v1/mixcut/orders/{order_id}/submit": MixcutOrderOut;
  /** 产品列表（只读，可选是否包含归档） */
  "GET /api/v1/mixcut/products": MixcutProductOut[];
  /** 新建产品（需 taxonomy 管理权限） */
  "POST /api/v1/mixcut/products": MixcutProductOut;
  /** 删除未使用的产品 */
  "DELETE /api/v1/mixcut/products/{product_id}": MixcutRemovedOut;
  /** 改名 / 排序 / 归档产品 */
  "PATCH /api/v1/mixcut/products/{product_id}": MixcutProductOut;
  /** 某目标位置已引用的素材库原片 id（选择器排除已添加项） */
  "GET /api/v1/mixcut/referenced-library-ids": MixcutReferencedIdsOut;
  /** 渲染失败的受控错误详情 */
  "GET /api/v1/mixcut/renders/{render_id}/error": MixcutRenderErrorOut;
  /** 播放临时成片 */
  "GET /api/v1/mixcut/renders/{render_id}/video": unknown;
  /** 待审工单 */
  "GET /api/v1/mixcut/review/orders": MixcutOrderOut[];
  /** 审片：队列轻量摘要 */
  "GET /api/v1/mixcut/review/orders/summary": MixcutOrderSummaryOut[];
  /** 可选审片人 */
  "GET /api/v1/mixcut/reviewers": MixcutReviewerOut[];
  /** 新增标签 */
  "POST /api/v1/mixcut/tags": MixcutTagOut;
  /** 删除标签 */
  "DELETE /api/v1/mixcut/tags/{tag_id}": MixcutRemovedOut;
  /** 改标签 */
  "PATCH /api/v1/mixcut/tags/{tag_id}": MixcutTagOut;
  /** 类别与标签（计数跟随当前范围） */
  "GET /api/v1/mixcut/taxonomy": MixcutTaxonomyOut;
  /** 口播词表（只读，展示用） */
  "GET /api/v1/mixcut/voiceover-terms": MixcutVoiceoverTermOut[];
  /** 运行时配置清单（密钥脱敏） */
  "GET /api/v1/model-driver/config": ConfigListOut;
  /** 修改运行时配置，下一次请求即生效 */
  "PUT /api/v1/model-driver/config": ConfigUpdateOut;
  /** 已自动载入的模型驱动清单 */
  "GET /api/v1/model-driver/drivers": DriverListOut;
  /** LibTV 账号额度、免费权益与队列名额（全部已配置账号） */
  "GET /api/v1/model-driver/libtv/account": LibTvAccountOut;
  /** 积分消耗明细（含上游 task_id，对账用） */
  "GET /api/v1/model-driver/libtv/consumption": LibTvConsumptionOut;
  /** 批量查上游进度与排队位次（只读，不触发下载） */
  "POST /api/v1/model-driver/libtv/progress": LibTvProgressOut;
  /** 统一生成接口可用的模型目录 */
  "GET /api/v1/model-driver/models": core__response__ApiResponse_ModelListOut___2;
  /** 刷新驱动目录，热接上新增的驱动文件 */
  "POST /api/v1/model-driver/refresh": RefreshOut;
  /** 任务中心卡片显示哪些标签（按一级维度配置） */
  "GET /api/v1/model-driver/tag-dimensions": TagDimensionsOut;
  /** 设置任务中心卡片显示哪些标签 */
  "PUT /api/v1/model-driver/tag-dimensions": TagDimensionsOut;
  /** 提交一次统一生成任务 */
  "POST /api/v1/model-driver/tasks": core__response__ApiResponse_TaskOut___1;
  /** 查询统一生成任务 */
  "GET /api/v1/model-driver/tasks/{task_id}": core__response__ApiResponse_TaskOut___1;
  /** 取消生成任务 */
  "POST /api/v1/model-driver/tasks/{task_id}/cancel": core__response__ApiResponse_TaskOut___1;
  /** 人工重试失败的生成任务 */
  "POST /api/v1/model-driver/tasks/{task_id}/retry": core__response__ApiResponse_TaskOut___1;
  /** 可用模型目录（含参数 schema） */
  "GET /api/v1/models": core__response__ApiResponse_ModelListOut___1;
  /** 分镜模板列表 */
  "GET /api/v1/storyboards": StoryboardListOut;
  /** 任务单列表 */
  "GET /api/v1/task-orders": Page<TaskOrderOut>;
  /** 创建任务单 */
  "POST /api/v1/task-orders": TaskOrderOut;
  /** 任务单详情 */
  "GET /api/v1/task-orders/{order_id}": TaskOrderOut;
  /** 修改任务单基本信息 */
  "PATCH /api/v1/task-orders/{order_id}": TaskOrderOut;
  /** 取消任务单（发起人或管理员） */
  "POST /api/v1/task-orders/{order_id}/cancel": TaskOrderOut;
  /** 调整步骤（改名 / 执行人 / 审核人） */
  "PATCH /api/v1/task-orders/{order_id}/steps/{step_id}": TaskOrderOut;
  /** 审核步骤（审核人） */
  "POST /api/v1/task-orders/{order_id}/steps/{step_id}/review": TaskOrderOut;
  /** 提交步骤（执行人） */
  "POST /api/v1/task-orders/{order_id}/steps/{step_id}/submit": TaskOrderOut;
  /** 批量删除任务 */
  "DELETE /api/v1/tasks": DeleteTasksOut;
  /** 任务列表 */
  "GET /api/v1/tasks": TaskListOut;
  /** 创建任务 */
  "POST /api/v1/tasks": core__response__ApiResponse_TaskOut___2;
  /** 统一任务中心：视频生成、生图与本人可见的替换档案 */
  "GET /api/v1/tasks/feed": TaskFeedOut;
  /** 任务中心标签筛选选项（只覆盖视频任务实际用到的标签） */
  "GET /api/v1/tasks/feed/tag-options": TaskTagOptionsOut;
  /** 任务统计（侧边栏角标） */
  "GET /api/v1/tasks/stats": TaskStats;
  /** 任务详情 */
  "GET /api/v1/tasks/{task_id}": core__response__ApiResponse_TaskOut___2;
  /** 更新任务（标题 / 收藏） */
  "PATCH /api/v1/tasks/{task_id}": core__response__ApiResponse_TaskOut___2;
  /** 取消生成任务 */
  "POST /api/v1/tasks/{task_id}/cancel": core__response__ApiResponse_TaskOut___2;
  /** 给成片派生去字幕版 */
  "POST /api/v1/tasks/{task_id}/desubtitle": core__response__ApiResponse_TaskOut___2;
  /** 收藏 / 取消收藏 */
  "POST /api/v1/tasks/{task_id}/favorite": core__response__ApiResponse_TaskOut___2;
  /** 重试任务 */
  "POST /api/v1/tasks/{task_id}/retry": TaskRetryOut;
  /** 适配器列表与就绪状态（Phase 6.2） */
  "GET /api/v1/teardown/adapters": TeardownAdapterOut[];
  /** 安装自带示例适配器（structure / vision，默认不启用） */
  "POST /api/v1/teardown/adapters/samples": Record<string, string[]>;
  /** 启用 / 停用适配器（仅管理员） */
  "PUT /api/v1/teardown/adapters/{name}/enabled": TeardownAdapterOut;
  /** 运行适配器（校验摘要 / 超时 / 输出结构） */
  "POST /api/v1/teardown/adapters/{name}/run": TeardownAdapterRunOut;
  /** 拆解批次列表（含进度汇总，支持名称/编号搜索） */
  "GET /api/v1/teardown/batches": TeardownBatchOut[];
  /** 拆解批次详情（概要 + 逐条进度，支持筛选/搜索） */
  "GET /api/v1/teardown/batches/{batch_id}": TeardownBatchDetailOut;
  /** 领取一条待取址条目（租约 95 秒） */
  "POST /api/v1/teardown/batches/{batch_id}/claim": TeardownBatchClaimOut;
  /** 导出批次 JSONL 台账 */
  "GET /api/v1/teardown/batches/{batch_id}/export.jsonl": unknown;
  /** 回报条目失败（每轮最多 3 次，失败退避） */
  "POST /api/v1/teardown/batches/{batch_id}/items/{video_id}/fail": TeardownBatchItemStateOut;
  /** 条目转插件中转（租约延长 600 秒） */
  "POST /api/v1/teardown/batches/{batch_id}/items/{video_id}/transfer": TeardownBatchItemStateOut;
  /** 暂停批次（停止领取新条目） */
  "POST /api/v1/teardown/batches/{batch_id}/pause": TeardownBatchDetailOut;
  /** 导出批次四表 Excel（xlsx） */
  "GET /api/v1/teardown/batches/{batch_id}/report.xlsx": unknown;
  /** 换规则重拆（新建批次，引用统计区间 / 原表 / 原片 / 归类） */
  "POST /api/v1/teardown/batches/{batch_id}/rerun": TeardownBatchDetailOut;
  /** 重试失败项（清零失败次数并重新处理） */
  "POST /api/v1/teardown/batches/{batch_id}/retry": TeardownBatchDetailOut;
  /** 开始 / 继续批次 */
  "POST /api/v1/teardown/batches/{batch_id}/start": TeardownBatchDetailOut;
  /** 扩展：批次列表 */
  "GET /api/v1/teardown/capture/batches": TeardownBatchOut[];
  /** 扩展：导入柚柚兔报表 Excel（原始 xlsx 字节流） */
  "POST /api/v1/teardown/capture/batches/import-excel": TeardownBatchDetailOut;
  /** 扩展：批次详情（含条目与事件） */
  "GET /api/v1/teardown/capture/batches/{batch_id}": TeardownBatchDetailOut;
  /** 扩展：领取一条待取址条目 */
  "POST /api/v1/teardown/capture/batches/{batch_id}/claim": TeardownBatchClaimOut;
  /** 扩展：回报条目失败 */
  "POST /api/v1/teardown/capture/batches/{batch_id}/items/{video_id}/fail": TeardownBatchItemStateOut;
  /** 扩展：条目转插件中转 */
  "POST /api/v1/teardown/capture/batches/{batch_id}/items/{video_id}/transfer": TeardownBatchItemStateOut;
  /** 扩展：暂停批次 */
  "POST /api/v1/teardown/capture/batches/{batch_id}/pause": TeardownBatchDetailOut;
  /** 扩展：换规则重拆 */
  "POST /api/v1/teardown/capture/batches/{batch_id}/rerun": TeardownBatchDetailOut;
  /** 扩展：重试失败项 */
  "POST /api/v1/teardown/capture/batches/{batch_id}/retry": TeardownBatchDetailOut;
  /** 扩展：开始 / 继续批次 */
  "POST /api/v1/teardown/capture/batches/{batch_id}/start": TeardownBatchDetailOut;
  /** 已配对的采集设备列表 */
  "GET /api/v1/teardown/capture/devices": TeardownCaptureDeviceOut[];
  /** 发起采集设备配对申请（扩展未登录可调） */
  "POST /api/v1/teardown/capture/devices/requests": TeardownCaptureRequestCreatedOut;
  /** 查看采集设备配对申请 */
  "GET /api/v1/teardown/capture/devices/requests/{request_id}": TeardownCaptureRequestOut;
  /** 批准采集设备配对申请 */
  "POST /api/v1/teardown/capture/devices/requests/{request_id}/approve": TeardownCaptureDeviceOut;
  /** 拒绝采集设备配对申请 */
  "POST /api/v1/teardown/capture/devices/requests/{request_id}/reject": OkOut;
  /** 撤销采集设备（立即失效） */
  "DELETE /api/v1/teardown/capture/devices/{device_id}": TeardownCaptureDeviceOut;
  /** 登记一条浏览器采集的视频元数据（已授权设备） */
  "POST /api/v1/teardown/capture/items": CreativeItemOut;
  /** 上传浏览器采集到的视频文件（已授权设备） */
  "POST /api/v1/teardown/capture/items/{item_id}/source": CreativeItemOut;
  /** 采集设备自检/配对状态轮询 */
  "GET /api/v1/teardown/capture/me": TeardownCaptureMeOut;
  /** 采集时可选的归一化产品与竞品 */
  "GET /api/v1/teardown/capture/options": TeardownCaptureOptionsOut;
  /** 采集扩展可用的拆解模板列表 */
  "GET /api/v1/teardown/capture/templates": TeardownCaptureTemplatesOut;
  /** 送审单 Q 列表 */
  "GET /api/v1/teardown/card-submissions": CardSubmissionListOut;
  /** 提交送审单 Q（正式预检高/中风险清零才可提交） */
  "POST /api/v1/teardown/card-submissions": CardSubmissionOut;
  /** 送审单 Q 详情 */
  "GET /api/v1/teardown/card-submissions/{submission_id}": CardSubmissionOut;
  /** 录入送审单结果（通过 / 驳回） */
  "POST /api/v1/teardown/card-submissions/{submission_id}/result": CardSubmissionOut;
  /** 拆片对比历史（可按报告对筛选） */
  "GET /api/v1/teardown/compare": TeardownComparisonHistoryOut[];
  /** 创建拆片对比（异步生成结论） */
  "POST /api/v1/teardown/compare": TeardownComparisonOut;
  /** 两条报告的最新一次对比 */
  "GET /api/v1/teardown/compare/latest": TeardownComparisonOut;
  /** 拆片对比状态与结论 */
  "GET /api/v1/teardown/compare/{comparison_id}": TeardownComparisonOut;
  /** 重新生成拆片对比 */
  "POST /api/v1/teardown/compare/{comparison_id}/refresh": TeardownComparisonOut;
  /** 竞品列表（含创意/报告数） */
  "GET /api/v1/teardown/competitors": TeardownCompetitorWithCountOut[];
  /** 新建竞品 */
  "POST /api/v1/teardown/competitors": TeardownCompetitorOut;
  /** 归档/恢复竞品 */
  "DELETE /api/v1/teardown/competitors/{competitor_id}": TeardownCompetitorOut;
  /** 编辑竞品 */
  "PUT /api/v1/teardown/competitors/{competitor_id}": TeardownCompetitorOut;
  /** 收录创意到竞品 */
  "POST /api/v1/teardown/competitors/{competitor_id}/collect": TeardownUpdatedOut;
  /** 预检记录列表（按版本 / 脚本） */
  "GET /api/v1/teardown/compliance/checks": ComplianceCheckListOut;
  /** 文案预检（persist=false 实时提示；persist=true 正式预检落库） */
  "POST /api/v1/teardown/compliance/checks": ComplianceCheckOut;
  /** 预检详情（含命中明细） */
  "GET /api/v1/teardown/compliance/checks/{check_id}": ComplianceCheckOut;
  /** 卡审规则库 K 列表（搜索/筛选/分页） */
  "GET /api/v1/teardown/compliance/rules": ComplianceRuleListOut;
  /** 新建卡审规则（K 编号自动生成） */
  "POST /api/v1/teardown/compliance/rules": ComplianceRuleOut;
  /** 批量导入卡审规则表（xlsx / csv 原始字节流） */
  "POST /api/v1/teardown/compliance/rules/import": ComplianceRuleImportOut;
  /** 编辑 / 上下架卡审规则 */
  "PATCH /api/v1/teardown/compliance/rules/{rule_id}": ComplianceRuleOut;
  /** 创意脚本列表（全部 / 我的、标题搜索） */
  "GET /api/v1/teardown/content-scripts": ContentScriptListOut;
  /** 新建创意脚本（生成 v1 版本） */
  "POST /api/v1/teardown/content-scripts": ContentScriptDetailOut;
  /** 创意脚本详情（当前版本 + 版本历史） */
  "GET /api/v1/teardown/content-scripts/{script_id}": ContentScriptDetailOut;
  /** 保存新版本（旧版本只读） */
  "POST /api/v1/teardown/content-scripts/{script_id}/versions": ContentScriptDetailOut;
  /** 创意脚本版本快照 */
  "GET /api/v1/teardown/content-scripts/{script_id}/versions/{version_id}": ContentScriptVersionOut;
  /** 创意库列表 */
  "GET /api/v1/teardown/creative/items": CreativeItemOut[];
  /** 批量更新创意视频归类（1–200 条，乐观锁） */
  "PUT /api/v1/teardown/creative/items/classification/batch": BatchClassificationOut;
  /** 删除创意视频 */
  "DELETE /api/v1/teardown/creative/items/{item_id}": OkOut;
  /** 创意视频详情 */
  "GET /api/v1/teardown/creative/items/{item_id}": CreativeItemOut;
  /** 更新创意视频归类 */
  "PUT /api/v1/teardown/creative/items/{item_id}/classification": CreativeItemOut;
  /** 取消手动关联并重新自动匹配 */
  "DELETE /api/v1/teardown/creative/items/{item_id}/metric-link": TeardownItemMetricOut;
  /** 手动关联创意条目与投放视频编号 */
  "POST /api/v1/teardown/creative/items/{item_id}/metric-link": TeardownItemMetricOut;
  /** 某个创意条目的投放匹配与指标快照 */
  "GET /api/v1/teardown/creative/items/{item_id}/metrics": TeardownItemMetricOut;
  /** 下载单个镜头或连续多个镜头合并后的视频（mp4） */
  "GET /api/v1/teardown/creative/items/{item_id}/shot-clips": unknown;
  /** 上传视频补片（链接条目转可拆解） */
  "POST /api/v1/teardown/creative/items/{item_id}/source": CreativeItemOut;
  /** 创意库分页列表（服务端筛选/分面/对比统计） */
  "GET /api/v1/teardown/creative/library": CreativeLibraryPageOut;
  /** 粘贴抖音分享文本/链接：登记并自动下载原片补片（失败保持待补片可手动上传） */
  "POST /api/v1/teardown/creative/links": TeardownCreativeLinksOut;
  /** 上传创意视频（原始字节流） */
  "POST /api/v1/teardown/creative/upload": CreativeItemOut;
  /** 有米云导入（下载所选素材到创意库） */
  "POST /api/v1/teardown/creative/youmi/import": TeardownYoumiImportOut;
  /** 有米云素材视频预览（缓存并返回可播放地址） */
  "POST /api/v1/teardown/creative/youmi/preview": TeardownYoumiPreviewOut;
  /** 有米云搜索（按曝光量取前 10 条） */
  "POST /api/v1/teardown/creative/youmi/search": TeardownYoumiSearchOut;
  /** 有米云采集状态 */
  "GET /api/v1/teardown/creative/youmi/status": TeardownYoumiStatusOut;
  /** 设置有米云采集状态 */
  "PUT /api/v1/teardown/creative/youmi/status": TeardownYoumiStatusOut;
  /** 从柚柚兔素材明细批量发起拆解（同步投放数据快照） */
  "POST /api/v1/teardown/creative/yyt-batch": TeardownYytBatchOut;
  /** 成片列表（可按制作单/脚本筛选 + 分页） */
  "GET /api/v1/teardown/deliverables": DeliverableListOut;
  /** 回填成片（挂制作单，链接与上传文件至少填一个） */
  "POST /api/v1/teardown/deliverables": DeliverableDetailOut;
  /** 上传成片文件到现有存储（原始字节流 + X-File-Name） */
  "POST /api/v1/teardown/deliverables/upload": DeliverableUploadOut;
  /** 成片详情（含谱系） */
  "GET /api/v1/teardown/deliverables/{deliverable_id}": DeliverableDetailOut;
  /** 修改成片回填内容 */
  "PATCH /api/v1/teardown/deliverables/{deliverable_id}": DeliverableDetailOut;
  /** 读取成片上传文件 */
  "GET /api/v1/teardown/deliverables/{deliverable_id}/file": unknown;
  /** 创建一次性入口票据（60 秒有效） */
  "POST /api/v1/teardown/entry-tickets": TeardownEntryTicketOut;
  /** 兑换一次性入口票据（票据放请求体，仅创建账号或其已配对设备，二次使用失败） */
  "POST /api/v1/teardown/entry-tickets/exchange": TeardownEntryTicketExchangeOut;
  /** 运维：拆解结果反馈队列（点踩，按处理状态筛选） */
  "GET /api/v1/teardown/feedback": ReportFeedbackAdminListOut;
  /** 运维：标记/撤销点踩反馈的处理状态（可带处理备注） */
  "PUT /api/v1/teardown/feedback/{feedback_id}/handle": ReportFeedbackAdminItemOut;
  /** AI 洞察统计与已缓存结论 */
  "GET /api/v1/teardown/insights": TeardownInsightOverviewOut;
  /** 已存成洞察的 AI 洞察 Agent 结论 */
  "GET /api/v1/teardown/insights/saved": TeardownAgentInsightOut[];
  /** 生成 AI 洞察归纳（按筛选范围与数据指纹缓存） */
  "POST /api/v1/teardown/insights/summary": TeardownInsightSummaryOut;
  /** AI 洞察 Agent 对话列表 */
  "GET /api/v1/teardown/insights/threads": TeardownAgentThreadSummaryOut[];
  /** 新建 AI 洞察 Agent 对话（可选带第一句问题） */
  "POST /api/v1/teardown/insights/threads": TeardownAgentThreadOut;
  /** 删除 AI 洞察 Agent 对话（同时删消息与已存洞察） */
  "DELETE /api/v1/teardown/insights/threads/{thread_id}": OkOut;
  /** AI 洞察 Agent 对话详情 */
  "GET /api/v1/teardown/insights/threads/{thread_id}": TeardownAgentThreadOut;
  /** 继续追问（入队生成回答） */
  "POST /api/v1/teardown/insights/threads/{thread_id}/messages": TeardownAgentMessageOut;
  /** 某条创意视频的报告列表 */
  "GET /api/v1/teardown/items/{item_id}/reports": ReportOut[];
  /** 发起拆解 */
  "POST /api/v1/teardown/items/{item_id}/reports": ReportOut;
  /** 拆解任务进度列表（排队 / 拆解中 / 失败） */
  "GET /api/v1/teardown/jobs": TeardownJobListOut;
  /** 单个拆解任务进度 */
  "GET /api/v1/teardown/jobs/{report_id}": TeardownJobOut;
  /** 手机看片局域网地址 */
  "GET /api/v1/teardown/lan-address": TeardownLanAddressOut;
  /** 拆解上传 / 时长 / 柚柚兔原片上限配置 */
  "GET /api/v1/teardown/limits": TeardownLimitsOut;
  /** LLM 配置页：保存创意拆解某项功能的生产配置 */
  "PUT /api/v1/teardown/llm-debug/features/{feature}": TeardownLlmFeatureOut;
  /** LLM 配置页：创意拆解各功能的 LLM 配置与可调试样例 */
  "GET /api/v1/teardown/llm-debug/options": TeardownLlmDebugOptionsOut;
  /** LLM 配置页：用样例运行一次创意拆解某项功能（不创建任务、不改生产配置） */
  "POST /api/v1/teardown/llm-debug/run": TeardownLlmDebugOut;
  /** 表现分析数据集（口径聚合、排行、素材明细） */
  "GET /api/v1/teardown/performance/data": TeardownPerformanceDataOut;
  /** 表现排行：某个分组的素材明细 */
  "GET /api/v1/teardown/performance/group": TeardownPerformanceGroupDetailOut;
  /** 表现分析：单条素材的完整复盘数据 */
  "GET /api/v1/teardown/performance/item": TeardownPerformanceItemOut;
  /** 表现分析口径与免责声明 */
  "GET /api/v1/teardown/performance/methodology": TeardownPerformanceMethodologyOut;
  /** 投放素材表现快照列表 */
  "GET /api/v1/teardown/performance/metrics": TeardownMetricSnapshotListOut;
  /** 导入柚柚兔报表 Excel（原始 xlsx 字节流） */
  "POST /api/v1/teardown/performance/metrics/import-excel": TeardownBatchDetailOut;
  /** 重新匹配创意条目与投放快照 */
  "POST /api/v1/teardown/performance/metrics/match": TeardownMetricMatchOut;
  /** 投放数据口径与暂缓项说明 */
  "GET /api/v1/teardown/performance/metrics/methodology": TeardownMetricMethodologyOut;
  /** 从柚柚兔素材接口拉取投放表现快照 */
  "POST /api/v1/teardown/performance/metrics/pull-yyt": TeardownMetricPullYytOut;
  /** 下载柚柚兔投放数据导入模板（xlsx） */
  "GET /api/v1/teardown/performance/metrics/template.xlsx": unknown;
  /** 元素透视矩阵 */
  "GET /api/v1/teardown/performance/pivot": TeardownPerformancePivotOut;
  /** 元素透视：某个格子的命中素材与镜头 */
  "GET /api/v1/teardown/performance/pivot/cell": TeardownPerformancePivotDetailOut;
  /** 疑似复用：相似片段对（两段原片对照） */
  "GET /api/v1/teardown/performance/reuse": TeardownPerformanceReuseListOut;
  /** 元素复核（追加版本，rev 乐观锁；需管理权限） */
  "POST /api/v1/teardown/performance/review": TeardownPerformanceReviewOut;
  /** 元素复核历史 */
  "GET /api/v1/teardown/performance/reviews": TeardownPerformanceReviewListOut;
  /** 发起相似片段近似扫描（关键帧 + 口播，后台任务；需管理权限） */
  "POST /api/v1/teardown/performance/similarity/scan": TeardownPerformanceScanOut;
  /** 九维元素词表（选项与关键词） */
  "GET /api/v1/teardown/performance/vocab": TeardownPerformanceVocabOut;
  /** 保存九维元素词表（选项 / 关键词，需管理权限） */
  "PUT /api/v1/teardown/performance/vocab": TeardownPerformanceVocabOut;
  /** 产品列表（含创意数） */
  "GET /api/v1/teardown/products": TeardownProductWithCountOut[];
  /** 新建产品 */
  "POST /api/v1/teardown/products": TeardownProductOut;
  /** 删除产品 */
  "DELETE /api/v1/teardown/products/{product_id}": OkOut;
  /** 编辑产品 */
  "PUT /api/v1/teardown/products/{product_id}": TeardownProductOut;
  /** 收录创意到产品 */
  "POST /api/v1/teardown/products/{product_id}/collect": TeardownUpdatedOut;
  /** 翻拍片单列表 */
  "GET /api/v1/teardown/remake-items": TeardownRemakeItemOut[];
  /** 加入翻拍片单 */
  "POST /api/v1/teardown/remake-items": TeardownRemakeAddOut;
  /** 移出翻拍片单 */
  "DELETE /api/v1/teardown/remake-items/{creative_item_id}": OkOut;
  /** 批量开始拆解（跳过不可用视频） */
  "POST /api/v1/teardown/reports/batch": TeardownBatchReportOut;
  /** 拆解报告状态与结果 */
  "GET /api/v1/teardown/reports/{report_id}": ReportOut;
  /** 拆解报告证据包（逐镜头多帧拼图、词级时间、语速与停顿） */
  "GET /api/v1/teardown/reports/{report_id}/evidence": TeardownReportEvidenceOut;
  /** 导出单报告四表 Excel（xlsx） */
  "GET /api/v1/teardown/reports/{report_id}/export.xlsx": unknown;
  /** 取消本人对这份拆解结果的点踩与评价 */
  "DELETE /api/v1/teardown/reports/{report_id}/feedback": ReportFeedbackListOut;
  /** 拆解报告反馈：点赞/点踩与评价列表 */
  "GET /api/v1/teardown/reports/{report_id}/feedback": ReportFeedbackListOut;
  /** 点踩这份拆解结果并写评价（选填，可修改） */
  "PUT /api/v1/teardown/reports/{report_id}/feedback": ReportFeedbackListOut;
  /** 从拆解报告生成混剪框架草稿（只读，不落库） */
  "GET /api/v1/teardown/reports/{report_id}/mixcut-draft": TeardownMixcutDraftOut;
  /** 报告的 AI 原值（人工修订前） */
  "GET /api/v1/teardown/reports/{report_id}/originals": TeardownReportOriginalsOut;
  /** 拆解报告原始档案（脱敏只读） */
  "GET /api/v1/teardown/reports/{report_id}/raw": TeardownReportRawOut;
  /** 重新拆解单个镜头（按 1–4 个断点拆成 2–5 个镜头，只重跑新镜头与综合） */
  "POST /api/v1/teardown/reports/{report_id}/resplit": ReportOut;
  /** 恢复 AI 原值（字段 / 镜头 / 标签 / 段落） */
  "POST /api/v1/teardown/reports/{report_id}/restore": ReportOut;
  /** 继续拆解（复用已完成阶段与镜头，仅失败报告可用） */
  "POST /api/v1/teardown/reports/{report_id}/resume": ReportOut;
  /** 补跑失败镜头（只重跑 vision_failed 镜头并重算综合，原地更新已完成报告） */
  "POST /api/v1/teardown/reports/{report_id}/retry-failed-shots": ReportOut;
  /** 人工修订报告（整条字段 / 逐镜头字段 / 卖点举证 / 画面文字） */
  "PUT /api/v1/teardown/reports/{report_id}/revision": ReportOut;
  /** 该报告的脚本草稿列表（最新在前） */
  "GET /api/v1/teardown/reports/{report_id}/scripts": TeardownScriptOut[];
  /** 生成同款脚本草稿 */
  "POST /api/v1/teardown/reports/{report_id}/scripts": TeardownScriptOut;
  /** 修改报告标签（整条 / 逐镜头 / 结构段落） */
  "PUT /api/v1/teardown/reports/{report_id}/tags": ReportOut;
  /** 审稿队列（只收卡审已通过版本） */
  "GET /api/v1/teardown/review-orders": ReviewOrderListOut;
  /** 审稿单详情 */
  "GET /api/v1/teardown/review-orders/{review_id}": ReviewOrderDetailOut;
  /** 认领审稿单（未认领时也可在首次勾选/批注时自动认领） */
  "POST /api/v1/teardown/review-orders/{review_id}/claim": ReviewOrderDetailOut;
  /** 新增审稿批注（段+字段或案例/框架） */
  "POST /api/v1/teardown/review-orders/{review_id}/comments": ReviewOrderDetailOut;
  /** 删除审稿批注（本人或超管，审稿单未结束时） */
  "DELETE /api/v1/teardown/review-orders/{review_id}/comments/{comment_id}": ReviewOrderDetailOut;
  /** 审稿结论（通过并冻结 / 退回修改） */
  "POST /api/v1/teardown/review-orders/{review_id}/decision": ReviewOrderDetailOut;
  /** 勾选三关 / 6 项检查单 */
  "PATCH /api/v1/teardown/review-orders/{review_id}/gates": ReviewOrderDetailOut;
  /** 内容复盘：维度 × 指标的提升度与置信区间 */
  "GET /api/v1/teardown/review/dimension": ReviewDimensionOut;
  /** 内容实验台账：建议 → 采纳 → 结果 */
  "GET /api/v1/teardown/review/experiments": ReviewExperimentOut[];
  /** 新建内容实验建议 */
  "POST /api/v1/teardown/review/experiments": ReviewExperimentOut;
  /** 删除内容实验 */
  "DELETE /api/v1/teardown/review/experiments/{experiment_id}": OkOut;
  /** 更新内容实验（状态 / 结果备注 / 关联成片） */
  "PATCH /api/v1/teardown/review/experiments/{experiment_id}": ReviewExperimentOut;
  /** 内容复盘：单片诊断 */
  "GET /api/v1/teardown/review/item/{item_id}": ReviewItemOut;
  /** 内容复盘概览：池基线与显著结论 */
  "GET /api/v1/teardown/review/overview": ReviewOverviewOut;
  /** 取消规则绑定（productId 为空串 = 公司默认） */
  "DELETE /api/v1/teardown/rule-bindings": TeardownRuleBindingsOut;
  /** 拆解规则绑定（公司默认 / 按商品默认） */
  "GET /api/v1/teardown/rule-bindings": TeardownRuleBindingsOut;
  /** 设置规则绑定（productId 为空串 = 公司默认） */
  "PUT /api/v1/teardown/rule-bindings": TeardownRuleBindingsOut;
  /** 复刻任务列表（翻拍清单，最新在前） */
  "GET /api/v1/teardown/scripts": TeardownScriptTaskOut[];
  /** 同款脚本草稿详情 */
  "GET /api/v1/teardown/scripts/{script_id}": TeardownScriptOut;
  /** 保存同款脚本草稿 */
  "PUT /api/v1/teardown/scripts/{script_id}": TeardownScriptOut;
  /** 把复刻脚本的提示词封装为模板草稿（不发布、不生成） */
  "POST /api/v1/teardown/scripts/{script_id}/package-template": TeardownScriptOut;
  /** 重试失败的复刻任务 */
  "POST /api/v1/teardown/scripts/{script_id}/retry": TeardownScriptTaskOut;
  /** 分享链接列表 */
  "GET /api/v1/teardown/share-links": TeardownShareLinkOut[];
  /** 创建分享链接（指定素材 1–30 条或全部已拆解；只读/可写） */
  "POST /api/v1/teardown/share-links": TeardownShareLinkOut;
  /** 分享链接详情与审计流水 */
  "GET /api/v1/teardown/share-links/{link_id}": TeardownShareLinkDetailOut;
  /** 撤销分享链接 */
  "POST /api/v1/teardown/share-links/{link_id}/revoke": TeardownShareLinkOut;
  /** 分享链接公开访问：按查询参数 token 解析范围返回素材列表 */
  "GET /api/v1/teardown/shared": TeardownSharedViewOut;
  /** 分享链接公开访问：范围内的素材详情（token 走查询参数） */
  "GET /api/v1/teardown/shared/items/{item_id}": CreativeItemOut;
  /** 分享链接公开访问：可写链接范围内修改素材归类（token 走查询参数） */
  "PUT /api/v1/teardown/shared/items/{item_id}/classification": TeardownShareClassifyOut;
  /** 拆解标签词表（按组） */
  "GET /api/v1/teardown/tag-groups": TagGroupWithTagsOut[];
  /** 新增标签 */
  "POST /api/v1/teardown/tag-groups/{group_id}/tags": TeardownTagOut;
  /** 停用标签 */
  "DELETE /api/v1/teardown/tags/{tag_id}": OkOut;
  /** 编辑标签 */
  "PUT /api/v1/teardown/tags/{tag_id}": TeardownTagOut;
  /** 拆解模板列表 */
  "GET /api/v1/teardown/templates": TemplateOut[];
  /** 新建拆解模板 */
  "POST /api/v1/teardown/templates": TemplateOut;
  /** 删除拆解模板（内置模板不可删） */
  "DELETE /api/v1/teardown/templates/{template_id}": OkOut;
  /** 拆解模板详情 */
  "GET /api/v1/teardown/templates/{template_id}": TemplateOut;
  /** 编辑拆解模板（内置模板只读） */
  "PUT /api/v1/teardown/templates/{template_id}": TemplateOut;
  /** 复制拆解模板 */
  "POST /api/v1/teardown/templates/{template_id}/duplicate": TemplateOut;
  /** 开始或续传分块上传 */
  "POST /api/v1/teardown/uploads/multipart/start": TeardownUploadStartOut;
  /** 查看分块上传会话 */
  "GET /api/v1/teardown/uploads/multipart/{session_id}": TeardownUploadSessionOut;
  /** 取消分块上传 */
  "POST /api/v1/teardown/uploads/multipart/{session_id}/abort": TeardownUploadSessionOut;
  /** 完成分块上传并校验 */
  "POST /api/v1/teardown/uploads/multipart/{session_id}/complete": TeardownUploadSessionOut;
  /** 直传不可用时切换服务器中转 */
  "POST /api/v1/teardown/uploads/multipart/{session_id}/fallback": TeardownUploadStartOut;
  /** 取分块预签名地址 / 已传分块 */
  "POST /api/v1/teardown/uploads/multipart/{session_id}/part-urls": TeardownUploadPartUrlOut;
  /** 服务器中转：上传一块 */
  "PUT /api/v1/teardown/uploads/multipart/{session_id}/parts/{part_number}": TeardownUploadPartOut;
  /** 制作单列表（状态筛选 + 分页） */
  "GET /api/v1/teardown/work-orders": WorkOrderListOut;
  /** 建制作单（只绑 Q/P 双通过的最新版本） */
  "POST /api/v1/teardown/work-orders": WorkOrderOut;
  /** 可下单版本（Q+P 双通过且未建有效制作单） */
  "GET /api/v1/teardown/work-orders/eligible-versions": WorkOrderEligibleVersionOut[];
  /** 制作单详情 */
  "GET /api/v1/teardown/work-orders/{work_order_id}": WorkOrderOut;
  /** 修改制作单状态 / 交期 / 备注 */
  "PATCH /api/v1/teardown/work-orders/{work_order_id}": WorkOrderOut;
  /** 批量更新段位派发（做法/执行人/交期/状态/素材/备注） */
  "PATCH /api/v1/teardown/work-orders/{work_order_id}/segments": WorkOrderOut;
  /** 提交柚柚兔详情解析结果（服务端下载或返回需中转） */
  "POST /api/v1/teardown/youyou/items": TeardownYouyouSubmitOut;
  /** 扩展中转上传柚柚兔原片 */
  "POST /api/v1/teardown/youyou/items/{item_id}/source": TeardownYouyouSubmitOut;
  /** 粘贴柚柚兔详情链接建单条批次 */
  "POST /api/v1/teardown/youyou/links": TeardownBatchDetailOut;
  /** 案例列表（library=公共案例库 / mine=我发布的 / trash=回收站） */
  "GET /api/v1/template-cases": TemplateCaseListOut;
  /** 把模板发布为案例（快照当前草稿） */
  "POST /api/v1/template-cases": TemplateCaseOut;
  /** 删除案例（软删，进回收站） */
  "DELETE /api/v1/template-cases/{case_id}": TemplateCaseOut;
  /** 案例详情（含可复用的配置快照） */
  "GET /api/v1/template-cases/{case_id}": TemplateCaseOut;
  /** 编辑案例（名称/描述/分类） */
  "PATCH /api/v1/template-cases/{case_id}": TemplateCaseOut;
  /** 下架案例（不可复用，可重新上架） */
  "POST /api/v1/template-cases/{case_id}/offline": TemplateCaseOut;
  /** 重新上架案例 */
  "POST /api/v1/template-cases/{case_id}/online": TemplateCaseOut;
  /** 从回收站恢复案例 */
  "POST /api/v1/template-cases/{case_id}/restore": TemplateCaseOut;
  /** 本人可见的规格列表 */
  "GET /api/v1/template-specs": TemplateSpecListOut;
  /** 保存草稿（同内容幂等，revision 冲突 409） */
  "POST /api/v1/template-specs": TemplateSpecOut;
  /** LLM 调试台：改写并预览生成提示词（不创建任务） */
  "POST /api/v1/template-specs/debug/rewrite": RewriteDebugOut;
  /** LLM 调试台：把当前 system prompt / 温度 / 模型保存为生产配置 */
  "PUT /api/v1/template-specs/debug/settings": RandomRewriteSettingsOut;
  /** LLM 调试台：可调试的模板与默认改写参数 */
  "GET /api/v1/template-specs/debug/templates": RewriteDebugOptionsOut;
  /** 编辑页要显示的上限（存草稿 / 可发布） */
  "GET /api/v1/template-specs/limits": SpecLimitsOut;
  /** 模板库：已发布 / 测试中卡片 */
  "GET /api/v1/template-specs/published": TemplateSpecListOut;
  /** 模板标签词表（两级平铺，含每个标签的模板数） */
  "GET /api/v1/template-specs/tags": TagOut[];
  /** 新建模板标签（同父同名返回已有那条） */
  "POST /api/v1/template-specs/tags": TagOut;
  /** 删除模板标签 */
  "DELETE /api/v1/template-specs/tags/{tag_id}": null;
  /** 重命名模板标签 */
  "PATCH /api/v1/template-specs/tags/{tag_id}": TagOut;
  /** 移动模板标签层级 */
  "PATCH /api/v1/template-specs/tags/{tag_id}/parent": TagOut;
  /** 回收站：已软删的规格 */
  "GET /api/v1/template-specs/trash": TemplateSpecListOut;
  /** 预检模板规格（不落库） */
  "POST /api/v1/template-specs/validate": SpecValidateOut;
  /** 移进回收站（软删，可恢复） */
  "DELETE /api/v1/template-specs/{key}": TemplateSpecOut;
  /** 规格详情（含草稿与最近发布） */
  "GET /api/v1/template-specs/{key}": TemplateSpecOut;
  /** 填表结果 → 执行请求体（纯映射，不落库） */
  "POST /api/v1/template-specs/{key}/compile": SpecCompileOut;
  /** 下架（历史版本保留） */
  "POST /api/v1/template-specs/{key}/disable": TemplateSpecOut;
  /** 模板预估花费（近 30 天成功任务均值） */
  "GET /api/v1/template-specs/{key}/estimated-cost": TemplateCostEstimateOut;
  /** 多模型模板的各模型预估（不回退到别的模型） */
  "GET /api/v1/template-specs/{key}/estimated-cost/models": TemplateCostModelsOut;
  /** 本人未过期/未丢弃的帧候选批次（恢复用） */
  "GET /api/v1/template-specs/{key}/frame-batches": FrameBatchOut[];
  /** 创建帧候选批次：抽帧并调用生图模型生成候选新帧 */
  "POST /api/v1/template-specs/{key}/frame-batches": FrameBatchOut;
  /** 丢弃批次（未终态标记 discarded，并清理候选 blob） */
  "DELETE /api/v1/template-specs/{key}/frame-batches/{batch_id}": null;
  /** 帧候选批次详情 */
  "GET /api/v1/template-specs/{key}/frame-batches/{batch_id}": FrameBatchOut;
  /** 读取候选帧图片（仅批次 owner、未过期/未丢弃） */
  "GET /api/v1/template-specs/{key}/frame-batches/{batch_id}/candidates/{candidate_id}/image": unknown;
  /** 重试失败候选（attempts 达上限拒绝） */
  "POST /api/v1/template-specs/{key}/frame-batches/{batch_id}/retry": FrameBatchOut;
  /** 选择候选帧（只允许 succeeded 候选） */
  "POST /api/v1/template-specs/{key}/frame-batches/{batch_id}/select": FrameBatchOut;
  /** 发布：把当前草稿冻结成新版本 */
  "POST /api/v1/template-specs/{key}/publish": SpecPublishOut;
  /** 发布测试版（仅作者可测试） */
  "POST /api/v1/template-specs/{key}/publish-test": SpecPublishOut;
  /** 从回收站恢复 */
  "POST /api/v1/template-specs/{key}/restore": TemplateSpecOut;
  /** 给模板打标签（完整替换，不改草稿/不发版） */
  "PATCH /api/v1/template-specs/{key}/tags": TemplateSpecOut;
  /** 已发布 → 测试中（立即取消其他人的使用资格） */
  "POST /api/v1/template-specs/{key}/withdraw": TemplateSpecOut;
  /** 用量花费（趋势 / 用户 / 模板） */
  "GET /api/v1/usage/cost": UsageCostOut;
  /** 用量总览（汇总 / 趋势 / 构成） */
  "GET /api/v1/usage/overview": UsageOverviewOut;
  /** 用量明细 */
  "GET /api/v1/usage/records": Page<UsageRecordOut>;
  /** 封装（模板）用量：按作者汇总，含每张模板的区间使用数据 */
  "GET /api/v1/usage/template-authors": UsageTemplateAuthorsOut;
  /** 平台下已授权账户（支持关键词搜索） */
  "GET /api/v1/yyt/accounts": AccountsOut;
  /** 投放日明细下钻（成片×日，分页） */
  "GET /api/v1/yyt/analytics/detail": AnalyticsDetailOut;
  /** 复盘分析筛选项与数据日期范围 */
  "GET /api/v1/yyt/analytics/facets": AnalyticsFacetsOut;
  /** 投放日明细透视（行列维度交叉聚合） */
  "GET /api/v1/yyt/analytics/pivot": AnalyticsPivotOut;
  /** 手动补采投放日明细（最多 31 天，入队后台任务） */
  "POST /api/v1/yyt/analytics/sync": YytSyncTriggerOut;
  /** 投放日明细同步状态（数据范围与最近运行） */
  "GET /api/v1/yyt/analytics/sync-status": YytSyncStatusOut;
  /** 成片封面（首次拉取后缓存到对象存储） */
  "GET /api/v1/yyt/analytics/videos/{video_id}/cover": unknown;
  /** 单个成片逐日趋势（时间序列指标） */
  "GET /api/v1/yyt/analytics/videos/{video_id}/trend": AnalyticsVideoTrendOut;
  /** 成片视频内容（首次拉取后缓存到对象存储，后续直接读缓存） */
  "GET /api/v1/yyt/analytics/videos/{video_id}/video": unknown;
  /** 按团队 / 小组 / 成员查看每个素材的投放表现（分页） */
  "GET /api/v1/yyt/materials": MaterialsOut;
  /** 素材封面图片（服务端代理，需登录） */
  "GET /api/v1/yyt/materials/cover": unknown;
  /** 素材视频播放（服务端代理，支持 Range，需登录） */
  "GET /api/v1/yyt/materials/video": unknown;
  /** 素材下钻的团队 / 小组 / 成员选项 */
  "GET /api/v1/yyt/org/options": OrgOptionsOut;
  /** 当前账号可用的平台与授权账户数 */
  "GET /api/v1/yyt/platforms": PlatformOut[];
  /** 投放报表大盘与分日趋势（巨量千川） */
  "GET /api/v1/yyt/reports/investment": InvestmentOverviewOut;
  /** 公共标签组与标签（素材明细筛选用） */
  "GET /api/v1/yyt/tags": TagGroupOut[];
  /** 任务报表汇总与分日趋势 */
  "GET /api/v1/yyt/tasks/report": TaskReportOut;
  /** 指定维度的任务视频审核状态分布 */
  "GET /api/v1/yyt/tasks/states": TaskStatesOut;
}

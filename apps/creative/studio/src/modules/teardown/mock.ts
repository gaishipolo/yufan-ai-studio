import { HttpError, type MockContext, type MockRoute } from '@/mocks/kernel';
import {
  StoreError,
  addRemakeItems,
  addTag,
  batchYytTeardown,
  collectCompetitor,
  collectProduct,
  createComparison,
  createCompetitor,
  createProduct,
  createReport,
  createScript,
  createTemplate,
  clearReportFeedback,
  deleteAgentThread,
  deleteCreativeItem,
  deleteProduct,
  deleteRuleBinding,
  deleteTag,
  deleteTemplate,
  duplicateTemplate,
  getComparison,
  getCreativeItem,
  getItemMetrics,
  getLanAddress,
  getReportRaw,
  getReportEvidence,
  getLatestComparison,
  getReport,
  getRuleBindings,
  getScript,
  getYoumiStatus,
  importYoumi,
  listCompetitors,
  listCreativeItems,
  listCreativeLibrary,
  listProducts,
  listRemakeItems,
  handleReportFeedback,
  listFeedbackForOps,
  listReportFeedback,
  listReports,
  listScriptTasks,
  listTagGroups,
  listTemplates,
  linkItemMetric,
  packageScript,
  listTaskBatches,
  getTaskBatch,
  refreshComparison,
  removeRemakeItem,
  resumeReport,
  retryScript,
  retryYoumiImport,
  searchYoumi,
  setReportFeedback,
  setRuleBinding,
  setYoumiStatus,
  toggleCompetitorArchive,
  updateClassification,
  updateCompetitor,
  updateProduct,
  updateReportTags,
  updateScript,
  updateTag,
  updateTemplate,
  unlinkItemMetric,
  uploadCreativeItem,
} from '@app/entities/teardown/model/mockStore';
import type { OwnershipKind, ReportTagUpdateInput, ScriptBody, ScriptBrief, TagStage, TemplateSpec, YoumiSearchMode, YoumiStatus } from '@app/entities/teardown/model/types';

/* 创意拆解工作台 mock 路由：由 mocks/routes/index.ts 自动发现并注册。 */

function guard<T>(fn: () => T): T {
  try {
    return fn();
  } catch (err) {
    if (err instanceof StoreError) throw new HttpError(err.status, err.message);
    throw err;
  }
}

function idFrom(path: string, re: RegExp): string {
  const m = path.match(re);
  return decodeURIComponent(m?.[1] ?? '');
}

const str = (v: unknown): string => (typeof v === 'string' ? v : '');
const csvList = (v: unknown): string[] => {
  const raw = Array.isArray(v) ? v : [v];
  return raw
    .flatMap((x) => (typeof x === 'string' ? x.split(',') : []))
    .map((x) => x.trim())
    .filter(Boolean);
};
const intOr = (v: unknown, fallback: number): number => {
  const n = Number(typeof v === 'string' ? v : NaN);
  return Number.isFinite(n) ? Math.trunc(n) : fallback;
};
const boolFlag = (v: unknown): boolean => v === true || v === 'true' || v === '1';
const num = (v: unknown): number | undefined => (typeof v === 'number' && Number.isFinite(v) ? v : undefined);
const arr = (v: unknown): unknown[] => (Array.isArray(v) ? v : []);

const ITEM_RE = /^\/teardown\/creative\/items\/([^/]+)$/;
const ITEM_RETRY_RE = /^\/teardown\/creative\/items\/([^/]+)\/retry-import$/;
const ITEM_CLASSIFY_RE = /^\/teardown\/creative\/items\/([^/]+)\/classification$/;
const ITEM_METRICS_RE = /^\/teardown\/creative\/items\/([^/]+)\/metrics$/;
const ITEM_METRIC_LINK_RE = /^\/teardown\/creative\/items\/([^/]+)\/metric-link$/;
const PRODUCT_RE = /^\/teardown\/products\/([^/]+)$/;
const PRODUCT_COLLECT_RE = /^\/teardown\/products\/([^/]+)\/collect$/;
const COMP_RE = /^\/teardown\/competitors\/([^/]+)$/;
const COMP_COLLECT_RE = /^\/teardown\/competitors\/([^/]+)\/collect$/;
const GROUP_TAGS_RE = /^\/teardown\/tag-groups\/([^/]+)\/tags$/;
const TAG_RE = /^\/teardown\/tags\/([^/]+)$/;
const TPL_RE = /^\/teardown\/templates\/([^/]+)$/;
const TPL_DUP_RE = /^\/teardown\/templates\/([^/]+)\/duplicate$/;
const ITEM_REPORTS_RE = /^\/teardown\/items\/([^/]+)\/reports$/;
const REPORT_RE = /^\/teardown\/reports\/([^/]+)$/;
const REPORT_RESUME_RE = /^\/teardown\/reports\/([^/]+)\/resume$/;
const REPORT_TAGS_RE = /^\/teardown\/reports\/([^/]+)\/tags$/;
const REPORT_FEEDBACK_RE = /^\/teardown\/reports\/([^/]+)\/feedback$/;
const FEEDBACK_OPS_RE = /^\/teardown\/feedback$/;
const FEEDBACK_HANDLE_RE = /^\/teardown\/feedback\/([^/]+)\/handle$/;
const REPORT_SCRIPTS_RE = /^\/teardown\/reports\/([^/]+)\/scripts$/;
const SCRIPT_RE = /^\/teardown\/scripts\/([^/]+)$/;
const SCRIPT_RETRY_RE = /^\/teardown\/scripts\/([^/]+)\/retry$/;
const SCRIPT_PACKAGE_RE = /^\/teardown\/scripts\/([^/]+)\/package-template$/;
const COMPARE_RE = /^\/teardown\/compare\/([^/]+)$/;
const COMPARE_REFRESH_RE = /^\/teardown\/compare\/([^/]+)\/refresh$/;
const REMAKE_RE = /^\/teardown\/remake-items\/([^/]+)$/;
const RULE_BINDINGS_RE = /^\/teardown\/rule-bindings$/;
const TASK_BATCHES_RE = /^\/teardown\/batches$/;
const TASK_BATCH_RE = /^\/teardown\/batches\/([^/]+)$/;
const REPORT_RAW_RE = /^\/teardown\/reports\/([^/]+)\/raw$/;
const REPORT_EVIDENCE_RE = /^\/teardown\/reports\/([^/]+)\/evidence$/;
const AGENT_THREAD_RE = /^\/teardown\/insights\/threads\/([^/]+)$/;

export const routes: MockRoute[] = [
  { method: 'GET', pattern: /^\/teardown\/creative\/items$/, handler: () => guard(() => listCreativeItems()) },
  {
    method: 'GET',
    pattern: /^\/teardown\/creative\/library$/,
    handler: (ctx) =>
      guard(() =>
        listCreativeLibrary({
          q: str(ctx.params.q) || undefined,
          owner: str(ctx.params.owner) || undefined,
          productIds: csvList(ctx.params.productIds),
          competitorIds: csvList(ctx.params.competitorIds),
          ownership: str(ctx.params.ownership) || undefined,
          origin: str(ctx.params.origin) || undefined,
          formTags: csvList(ctx.params.formTags),
          techniqueTags: csvList(ctx.params.techniqueTags),
          customTags: csvList(ctx.params.customTags),
          manualOnly: boolFlag(ctx.params.manualOnly),
          sort: (str(ctx.params.sort) || 'default') as 'default' | 'cost' | 'roi',
          limit: intOr(ctx.params.limit, 20),
          offset: intOr(ctx.params.offset, 0),
        }),
      ),
  },
  {
    method: 'POST',
    pattern: /^\/teardown\/creative\/upload$/,
    status: 201,
    handler: (ctx) =>
      guard(() =>
        uploadCreativeItem({
          title: str(ctx.body.title),
          durationSec: num(ctx.body.durationSec),
          productId: str(ctx.body.productId) || undefined,
          period: str(ctx.body.period) || undefined,
        }),
      ),
  },
  {
    method: 'POST',
    pattern: /^\/teardown\/creative\/yyt-batch$/,
    handler: (ctx) =>
      guard(() =>
        batchYytTeardown({
          items: arr(ctx.body.items).map((raw) => {
            const o = (raw ?? {}) as Record<string, unknown>;
            return { videoId: str(o.videoId), fileName: str(o.fileName) };
          }),
          startDate: str(ctx.body.startDate),
          endDate: str(ctx.body.endDate),
        }),
      ),
  },
  { method: 'GET', pattern: ITEM_RE, handler: (ctx) => guard(() => getCreativeItem(idFrom(ctx.path, ITEM_RE))) },
  { method: 'DELETE', pattern: ITEM_RE, handler: (ctx) => guard(() => { deleteCreativeItem(idFrom(ctx.path, ITEM_RE)); return { ok: true }; }) },
  {
    method: 'PUT',
    pattern: ITEM_CLASSIFY_RE,
    handler: (ctx) =>
      guard(() =>
        updateClassification(idFrom(ctx.path, ITEM_CLASSIFY_RE), {
          productId: ctx.body.productId === null ? null : str(ctx.body.productId) || null,
          ownershipKind: (str(ctx.body.ownershipKind) || '') as OwnershipKind,
          competitorId: ctx.body.competitorId === null ? null : str(ctx.body.competitorId) || null,
        }),
      ),
  },
  { method: 'GET', pattern: ITEM_METRICS_RE, handler: (ctx) => guard(() => getItemMetrics(idFrom(ctx.path, ITEM_METRICS_RE))) },
  {
    method: 'POST',
    pattern: ITEM_METRIC_LINK_RE,
    handler: (ctx) => guard(() => linkItemMetric(idFrom(ctx.path, ITEM_METRIC_LINK_RE), str(ctx.body.videoId))),
  },
  {
    method: 'DELETE',
    pattern: ITEM_METRIC_LINK_RE,
    handler: (ctx) => guard(() => unlinkItemMetric(idFrom(ctx.path, ITEM_METRIC_LINK_RE))),
  },
  { method: 'POST', pattern: ITEM_RETRY_RE, handler: (ctx) => guard(() => retryYoumiImport(idFrom(ctx.path, ITEM_RETRY_RE))) },
  { method: 'GET', pattern: /^\/teardown\/creative\/youmi\/status$/, handler: () => guard(() => ({ status: getYoumiStatus() })) },
  {
    method: 'PUT',
    pattern: /^\/teardown\/creative\/youmi\/status$/,
    handler: (ctx) => guard(() => ({ status: setYoumiStatus(str(ctx.body.status) as YoumiStatus) })),
  },
  {
    method: 'POST',
    pattern: /^\/teardown\/creative\/youmi\/search$/,
    handler: (ctx) =>
      guard(() =>
        searchYoumi({
          mode: (str(ctx.body.mode) || 'keyword') as YoumiSearchMode,
          query: str(ctx.body.query),
          type: str(ctx.body.type),
          page: num(ctx.body.page),
        }),
      ),
  },
  {
    method: 'POST',
    pattern: /^\/teardown\/creative\/youmi\/import$/,
    handler: (ctx) =>
      guard(() => ({
        results: importYoumi({
          items: arr(ctx.body.items).map((raw) => {
            const o = (raw ?? {}) as Record<string, unknown>;
            return { externalId: str(o.externalId), title: str(o.title) || undefined };
          }),
          mode: (str(ctx.body.mode) || 'keyword') as YoumiSearchMode,
          query: str(ctx.body.query),
        }),
      })),
  },

  /* 产品 */
  { method: 'GET', pattern: /^\/teardown\/products$/, handler: () => guard(() => listProducts()) },
  {
    method: 'POST',
    pattern: /^\/teardown\/products$/,
    status: 201,
    handler: (ctx) => guard(() => createProduct({ name: str(ctx.body.name), note: str(ctx.body.note) })),
  },
  { method: 'PUT', pattern: PRODUCT_RE, handler: (ctx) => guard(() => updateProduct(idFrom(ctx.path, PRODUCT_RE), { name: str(ctx.body.name), note: str(ctx.body.note) })) },
  { method: 'DELETE', pattern: PRODUCT_RE, handler: (ctx) => guard(() => { deleteProduct(idFrom(ctx.path, PRODUCT_RE)); return { ok: true }; }) },
  {
    method: 'POST',
    pattern: PRODUCT_COLLECT_RE,
    handler: (ctx) => guard(() => collectProduct(idFrom(ctx.path, PRODUCT_COLLECT_RE), arr(ctx.body.creativeIds).map((v) => str(v)))),
  },

  /* 竞品 */
  { method: 'GET', pattern: /^\/teardown\/competitors$/, handler: () => guard(() => listCompetitors()) },
  {
    method: 'POST',
    pattern: /^\/teardown\/competitors$/,
    status: 201,
    handler: (ctx) =>
      guard(() => createCompetitor({ name: str(ctx.body.name), shopAccount: str(ctx.body.shopAccount), douyinUrl: str(ctx.body.douyinUrl), note: str(ctx.body.note) })),
  },
  {
    method: 'PUT',
    pattern: COMP_RE,
    handler: (ctx) =>
      guard(() =>
        updateCompetitor(idFrom(ctx.path, COMP_RE), {
          name: str(ctx.body.name),
          shopAccount: str(ctx.body.shopAccount),
          douyinUrl: str(ctx.body.douyinUrl),
          note: str(ctx.body.note),
        }),
      ),
  },
  { method: 'DELETE', pattern: COMP_RE, handler: (ctx) => guard(() => toggleCompetitorArchive(idFrom(ctx.path, COMP_RE))) },
  {
    method: 'POST',
    pattern: COMP_COLLECT_RE,
    handler: (ctx) => guard(() => collectCompetitor(idFrom(ctx.path, COMP_COLLECT_RE), arr(ctx.body.creativeIds).map((v) => str(v)))),
  },

  /* 标签 */
  { method: 'GET', pattern: /^\/teardown\/tag-groups$/, handler: () => guard(() => listTagGroups()) },
  {
    method: 'POST',
    pattern: GROUP_TAGS_RE,
    status: 201,
    handler: (ctx) => guard(() => addTag(idFrom(ctx.path, GROUP_TAGS_RE), { name: str(ctx.body.name), stage: (str(ctx.body.stage) || null) as TagStage })),
  },
  {
    method: 'PUT',
    pattern: TAG_RE,
    handler: (ctx) =>
      guard(() =>
        updateTag(idFrom(ctx.path, TAG_RE), {
          name: ctx.body.name === undefined ? undefined : str(ctx.body.name),
          stage: ctx.body.stage === undefined ? undefined : ((str(ctx.body.stage) || null) as TagStage),
        }),
      ),
  },
  { method: 'DELETE', pattern: TAG_RE, handler: (ctx) => guard(() => { deleteTag(idFrom(ctx.path, TAG_RE)); return { ok: true }; }) },

  /* 模板 */
  { method: 'GET', pattern: /^\/teardown\/templates$/, handler: () => guard(() => listTemplates()) },
  {
    method: 'POST',
    pattern: /^\/teardown\/templates$/,
    status: 201,
    handler: (ctx) => guard(() => createTemplate({ name: str(ctx.body.name), description: str(ctx.body.description), spec: ctx.body.spec as TemplateSpec })),
  },
  {
    method: 'PUT',
    pattern: TPL_RE,
    handler: (ctx) => guard(() => updateTemplate(idFrom(ctx.path, TPL_RE), { name: str(ctx.body.name), description: str(ctx.body.description), spec: ctx.body.spec as TemplateSpec })),
  },
  { method: 'DELETE', pattern: TPL_RE, handler: (ctx) => guard(() => { deleteTemplate(idFrom(ctx.path, TPL_RE)); return { ok: true }; }) },
  { method: 'POST', pattern: TPL_DUP_RE, status: 201, handler: (ctx) => guard(() => duplicateTemplate(idFrom(ctx.path, TPL_DUP_RE))) },

  /* AI 洞察对话删除（Phase 12） */
  {
    method: 'DELETE',
    pattern: AGENT_THREAD_RE,
    handler: (ctx) => guard(() => deleteAgentThread(idFrom(ctx.path, AGENT_THREAD_RE))),
  },

  /* 批次任务视角（Phase 11） */
  { method: 'GET', pattern: TASK_BATCHES_RE, handler: (ctx) => guard(() => listTaskBatches(str(ctx.params.q))) },
  {
    method: 'GET',
    pattern: TASK_BATCH_RE,
    handler: (ctx) =>
      guard(() =>
        getTaskBatch(idFrom(ctx.path, TASK_BATCH_RE), str(ctx.params.state), str(ctx.params.q)),
      ),
  },

  /* 规则绑定 */
  { method: 'GET', pattern: RULE_BINDINGS_RE, handler: () => guard(() => getRuleBindings()) },
  {
    method: 'PUT',
    pattern: RULE_BINDINGS_RE,
    handler: (ctx) => guard(() => setRuleBinding(str(ctx.body.productId), str(ctx.body.templateId))),
  },
  {
    method: 'DELETE',
    pattern: RULE_BINDINGS_RE,
    handler: (ctx) => guard(() => deleteRuleBinding(str(ctx.params.productId))),
  },

  /* 报告 */
  { method: 'GET', pattern: ITEM_REPORTS_RE, handler: (ctx) => guard(() => listReports(idFrom(ctx.path, ITEM_REPORTS_RE))) },
  {
    method: 'POST',
    pattern: ITEM_REPORTS_RE,
    status: 201,
    handler: (ctx) => guard(() => createReport(idFrom(ctx.path, ITEM_REPORTS_RE), str(ctx.body.templateId))),
  },
  { method: 'GET', pattern: REPORT_RAW_RE, handler: (ctx) => guard(() => getReportRaw(idFrom(ctx.path, REPORT_RAW_RE))) },
  { method: 'GET', pattern: REPORT_EVIDENCE_RE, handler: (ctx) => guard(() => getReportEvidence(idFrom(ctx.path, REPORT_EVIDENCE_RE))) },
  { method: 'GET', pattern: REPORT_RE, handler: (ctx) => guard(() => getReport(idFrom(ctx.path, REPORT_RE))) },
  {
    method: 'POST',
    pattern: REPORT_RESUME_RE,
    handler: (ctx) => guard(() => resumeReport(idFrom(ctx.path, REPORT_RESUME_RE))),
  },
  {
    method: 'PUT',
    pattern: REPORT_TAGS_RE,
    handler: (ctx) => guard(() => updateReportTags(idFrom(ctx.path, REPORT_TAGS_RE), ctx.body as unknown as ReportTagUpdateInput)),
  },
  {
    method: 'GET',
    pattern: REPORT_FEEDBACK_RE,
    handler: (ctx) => guard(() => listReportFeedback(idFrom(ctx.path, REPORT_FEEDBACK_RE))),
  },
  {
    method: 'PUT',
    pattern: REPORT_FEEDBACK_RE,
    handler: (ctx) =>
      guard(() =>
        setReportFeedback(
          idFrom(ctx.path, REPORT_FEEDBACK_RE),
          (str(ctx.body.kind) || 'dislike') as 'like' | 'dislike',
          str(ctx.body.comment),
        ),
      ),
  },
  {
    method: 'GET',
    pattern: FEEDBACK_OPS_RE,
    handler: (ctx) =>
      guard(() =>
        listFeedbackForOps((str(ctx.params.status) || 'open') as 'open' | 'handled' | 'all'),
      ),
  },
  {
    method: 'PUT',
    pattern: FEEDBACK_HANDLE_RE,
    handler: (ctx) =>
      guard(() =>
        handleReportFeedback(
          idFrom(ctx.path, FEEDBACK_HANDLE_RE),
          ctx.body.handled === true,
          str(ctx.body.note),
        ),
      ),
  },
  {
    method: 'DELETE',
    pattern: REPORT_FEEDBACK_RE,
    handler: (ctx) => guard(() => clearReportFeedback(idFrom(ctx.path, REPORT_FEEDBACK_RE))),
  },
  {
    method: 'POST',
    pattern: REPORT_SCRIPTS_RE,
    status: 201,
    handler: (ctx) => {
      const brief: ScriptBrief = {
        productName: str(ctx.body.productName),
        sellingPoints: str(ctx.body.sellingPoints),
        audience: str(ctx.body.audience),
        extra: str(ctx.body.extra),
        durationSec: num(ctx.body.durationSec) ?? 0,
        shotIndices: arr(ctx.body.shotIndices)
          .map((v) => Number(v))
          .filter((n) => Number.isFinite(n)),
      };
      return guard(() => createScript(idFrom(ctx.path, REPORT_SCRIPTS_RE), brief));
    },
  },
  { method: 'GET', pattern: /^\/teardown\/scripts$/, handler: () => guard(() => listScriptTasks()) },
  {
    method: 'POST',
    pattern: SCRIPT_RETRY_RE,
    handler: (ctx) => guard(() => retryScript(idFrom(ctx.path, SCRIPT_RETRY_RE))),
  },
  { method: 'GET', pattern: SCRIPT_RE, handler: (ctx) => guard(() => getScript(idFrom(ctx.path, SCRIPT_RE))) },
  {
    method: 'PUT',
    pattern: SCRIPT_RE,
    handler: (ctx) => guard(() => updateScript(idFrom(ctx.path, SCRIPT_RE), ctx.body.script as ScriptBody)),
  },
  {
    method: 'POST',
    pattern: SCRIPT_PACKAGE_RE,
    handler: (ctx) =>
      guard(() =>
        packageScript(idFrom(ctx.path, SCRIPT_PACKAGE_RE), {
          name: str(ctx.body.name),
          key: str(ctx.body.key),
          model: str(ctx.body.model),
          durationSec: num(ctx.body.durationSec),
          aspectRatio: str(ctx.body.aspectRatio),
          resolution: str(ctx.body.resolution),
          slotTagIds: (ctx.body.slotTagIds as Record<string, string[]> | undefined) ?? {},
        }),
      ),
  },

  /* 拆片对比 */
  {
    method: 'POST',
    pattern: /^\/teardown\/compare$/,
    status: 201,
    handler: (ctx) => guard(() => createComparison({ leftReportId: str(ctx.body.leftReportId), rightReportId: str(ctx.body.rightReportId) })),
  },
  {
    method: 'GET',
    pattern: /^\/teardown\/compare\/latest$/,
    handler: (ctx) => guard(() => getLatestComparison(str(ctx.params.leftReportId), str(ctx.params.rightReportId))),
  },
  { method: 'GET', pattern: COMPARE_RE, handler: (ctx) => guard(() => getComparison(idFrom(ctx.path, COMPARE_RE))) },
  { method: 'POST', pattern: COMPARE_REFRESH_RE, handler: (ctx) => guard(() => refreshComparison(idFrom(ctx.path, COMPARE_REFRESH_RE))) },

  /* 翻拍片单 */
  { method: 'GET', pattern: /^\/teardown\/remake-items$/, handler: () => guard(() => listRemakeItems()) },
  {
    method: 'POST',
    pattern: /^\/teardown\/remake-items$/,
    handler: (ctx) => guard(() => addRemakeItems(arr(ctx.body.creativeIds).map((v) => str(v)))),
  },
  { method: 'DELETE', pattern: REMAKE_RE, handler: (ctx) => guard(() => { removeRemakeItem(idFrom(ctx.path, REMAKE_RE)); return { ok: true }; }) },

  /* 手机地址 */
  {
    method: 'GET',
    pattern: /^\/teardown\/lan-address$/,
    handler: (ctx: MockContext) => guard(() => getLanAddress(str(ctx.params.path))),
  },
];

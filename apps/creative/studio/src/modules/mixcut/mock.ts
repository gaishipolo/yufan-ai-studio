import type {
  MixcutAssetOut,
  MixcutCategoryOut,
  MixcutClassifyApplyOut,
  MixcutClassifyApplyResultOut,
  MixcutClassifySuggestionOut,
  MixcutClassifyTaskOut,
  MixcutClassifyTaskSummaryOut,
  MixcutCutSubtitleCueOut,
  MixcutCutSubtitleOut,
  MixcutEstimateOut,
  MixcutLimitsOut,
  MixcutOrderConfig,
  MixcutOrderOut,
  MixcutOrderSummaryOut,
  MixcutRenderErrorOut,
  MixcutTagOut,
  MixcutTaskCenterPageOut,
  MixcutVoiceoverStatusOut,
  MixcutVoiceoverTermOut,
  Page,
} from '@/shared/api/schema';
import { HttpError, type MockContext, type MockRoute } from '@/mocks/kernel';

/* ---------------- 混剪 · AI 分类审核 + 建单/预估 ----------------
 *
 * 分类审核覆盖「任务历史 → 审核建议 → 应用」这一条演示链路：一条已完成的演示
 * 任务、演示素材与类别/标签词表。
 *
 * 建单/预估/范围限制/口播准备补了四条路由（POST /mixcut/orders、POST /mixcut/orders/estimate、
 * POST /mixcut/orders/voiceover-prepare、GET /mixcut/limits），让创建工单页与框架编辑器
 * 在纯 mock 下能拿到结构与契约一致
 * 的响应；产品、目录、框架列表、草稿保存、任务中心列表等其他接口仍未 mock（仍走
 * 真实后端，缺路由时 adapter 返回 501）。因此本 mock 不构成「选产品 → 建单 →
 * 任务中心」的端到端链路。
 *
 * 演示任务 id 固定为 `demo`：刷新素材库后点页头「分类任务历史」，列表里点演示
 * 任务即可进入审核视图（列表与详情读的是同一份可变状态）。
 */

const CATEGORIES: MixcutCategoryOut[] = [
  { id: 'demo_cat_front', name: '前段', sortOrder: 1, assetCount: 0 },
  { id: 'demo_cat_back', name: '后段', sortOrder: 2, assetCount: 0 },
];

const TAGS: MixcutTagOut[] = [
  { id: 'demo_tag_talk', name: '口播', categoryId: 'demo_cat_front', sortOrder: 1, assetCount: 0 },
  { id: 'demo_tag_show', name: '演示', categoryId: 'demo_cat_front', sortOrder: 2, assetCount: 0 },
  { id: 'demo_tag_street', name: '街拍', categoryId: 'demo_cat_back', sortOrder: 3, assetCount: 0 },
];

const ASSETS: Record<string, MixcutAssetOut> = {
  demo_ref_1: {
    id: 'demo_ref_1',
    libraryAssetId: 'demo_lib_1',
    name: '演示素材-前段.mp4',
    kind: 'video',
    durationSec: 12,
    categoryId: null,
    tagIds: [],
    valid: true,
    createdAt: '2026-12-04T00:00:00Z',
  },
  demo_ref_2: {
    id: 'demo_ref_2',
    libraryAssetId: 'demo_lib_2',
    name: '演示素材-待确认.mp4',
    kind: 'video',
    durationSec: 9,
    categoryId: null,
    tagIds: [],
    valid: true,
    createdAt: '2026-12-04T00:00:00Z',
  },
};

/* 任务中心/审片演示数据：静态、可重复；phase 与后端 B1a 派生口径一致。
   演示身份固定，`mine` 不改变结果。 */
const DEMO_ORDER_SUMMARIES: MixcutOrderSummaryOut[] = [
  {
    id: 'demo_order_queued',
    title: '演示工单 · 排队中',
    ownerId: 'demo',
    ownerName: '演示管理员',
    reviewerId: 'demo_reviewer',
    reviewerName: '演示审片人',
    status: 'rendering',
    phase: 'queued',
    cutCount: 3,
    queuedCount: 3,
    createdAt: '2026-12-10T02:00:00Z',
  },
  {
    id: 'demo_order_rendering',
    title: '演示工单 · 渲染中',
    ownerId: 'demo',
    ownerName: '演示管理员',
    reviewerId: 'demo_reviewer',
    reviewerName: '演示审片人',
    status: 'rendering',
    phase: 'rendering',
    cutCount: 2,
    queuedCount: 1,
    renderingCount: 1,
    createdAt: '2026-12-10T01:00:00Z',
  },
  {
    id: 'demo_order_pending',
    title: '演示工单 · 待审片',
    ownerId: 'demo',
    ownerName: '演示管理员',
    reviewerId: 'demo_reviewer',
    reviewerName: '演示审片人',
    status: 'pending_review',
    phase: 'pending_review',
    cutCount: 2,
    pendingCount: 2,
    createdAt: '2026-12-09T23:00:00Z',
  },
  {
    id: 'demo_order_completed',
    title: '演示工单 · 已完成',
    ownerId: 'demo',
    ownerName: '演示管理员',
    reviewerId: 'demo_reviewer',
    reviewerName: '演示审片人',
    status: 'completed',
    phase: 'completed',
    cutCount: 2,
    approvedCount: 2,
    firstApprovedLibraryAssetId: 'demo_lib_1',
    createdAt: '2026-12-09T22:00:00Z',
  },
  {
    id: 'demo_order_failed',
    title: '演示工单 · 渲染失败',
    ownerId: 'demo',
    ownerName: '演示管理员',
    reviewerId: 'demo_reviewer',
    reviewerName: '演示审片人',
    status: 'failed',
    phase: 'failed',
    cutCount: 1,
    failedCount: 1,
    error: 'ffmpeg 退出码 1',
    latestErrorCode: 'FFMPEG_FAILED',
    createdAt: '2026-12-09T21:00:00Z',
  },
];

const ORDER_PHASES = [
  'draft',
  'queued',
  'rendering',
  'pending_review',
  'rejected',
  'cancelled',
  'completed',
  'failed',
] as const;

function summaryPhaseCounts(): Record<string, number> {
  return Object.fromEntries(
    ORDER_PHASES.map((phase) => [
      phase,
      DEMO_ORDER_SUMMARIES.filter((order) => order.phase === phase).length,
    ]),
  );
}

const DEMO_SUGGESTIONS: MixcutClassifySuggestionOut[] = [
  {
    id: 'demo_sug_1',
    assetId: 'demo_ref_1',
    libraryAssetId: 'demo_lib_1',
    position: 0,
    status: 'succeeded',
    categoryId: 'demo_cat_front',
    tagIds: ['demo_tag_talk'],
    confidence: 0.92,
    reason: '口播镜头，画面干净，适合作为前段。',
  },
  {
    id: 'demo_sug_2',
    assetId: 'demo_ref_2',
    libraryAssetId: 'demo_lib_2',
    position: 1,
    status: 'succeeded',
    categoryId: 'demo_cat_front',
    tagIds: ['demo_tag_show'],
    confidence: 0.61,
    reason: '展示动作，模型不确定是前段还是后段。',
  },
];

function task(status: string, suggestions: MixcutClassifySuggestionOut[]): MixcutClassifyTaskOut {
  return {
    id: 'demo',
    status,
    createdBy: 'mock',
    model: 'demo-video-model',
    promptVersion: 'v1',
    settings: {
      model: 'demo-video-model',
      temperature: 0.2,
      maxTokens: 1024,
      timeoutSec: 120,
      budgetSec: 180,
    },
    totalCount: suggestions.length,
    succeededCount: suggestions.filter(
      (item) => item.status === 'succeeded' || item.status === 'applied',
    ).length,
    failedCount: suggestions.filter((item) => item.status === 'failed').length,
    skippedCount: suggestions.filter((item) => item.status === 'skipped').length,
    createdAt: '2026-12-04T00:00:00Z',
    finishedAt: '2026-12-04T00:00:10Z',
    suggestions,
  };
}

/* 会话内可变：应用/取消后重新打开还能看到结果。 */
let status = 'completed';
const suggestions: MixcutClassifySuggestionOut[] = DEMO_SUGGESTIONS.map((item) => ({
  ...item,
  tagIds: [...(item.tagIds ?? [])],
}));

function currentTask(): MixcutClassifyTaskOut {
  return task(status, suggestions.map((item) => ({ ...item })));
}

/** 历史列表的一行：与详情读同一份可变状态，取消/应用后重新打开能看到新汇总。 */
function historyPage(): Page<MixcutClassifyTaskSummaryOut> {
  const current = currentTask();
  const summary: MixcutClassifyTaskSummaryOut = {
    id: current.id,
    status: current.status,
    createdBy: current.createdBy,
    createdByName: '演示账号',
    model: current.model,
    promptVersion: current.promptVersion,
    totalCount: current.totalCount,
    succeededCount: current.succeededCount,
    failedCount: current.failedCount,
    skippedCount: current.skippedCount,
    error: current.error ?? '',
    createdAt: current.createdAt,
    startedAt: current.startedAt ?? null,
    finishedAt: current.finishedAt ?? null,
  };
  // 历史弹窗显式要一页 10 条（后端不传 pageSize 时默认 24），演示只有一条。
  return { items: [summary], total: 1, page: 1, pageSize: 10 };
}

function tagBelongsTo(tagId: string, categoryId: string): boolean {
  return TAGS.some((tag) => tag.id === tagId && tag.categoryId === categoryId);
}

/* ---------------- 建单/预估演示常量 ---------------- */

/** 与当前运维全局一致；纯演示常量，不读取真实配置。 */
const DEMO_GLOBAL_CUT_MAX_DURATION_SEC = 90;

const DEMO_VOICEOVER_STATUS: MixcutVoiceoverStatusOut = {
  enabled: false,
  model: 'demo-asr',
  modelVersion: 'demo-asr-v1',
  language: 'zh',
  total: 0,
  succeeded: 0,
  pending: 0,
  running: 0,
  failed: 0,
  noAudio: 0,
  ready: false,
  enqueued: 0,
  failedAssetIds: [],
  failedTruncated: false,
};

const DEMO_ORDER_CONFIG: MixcutOrderConfig = {
  schemaVersion: 2,
  segments: [{ key: 'demo_s_1', categoryId: 'demo_cat_front', tagIds: [] }],
  limits: { assetMaxUsesPerOrder: 0 },
  dedupe: {
    overlap: 'none',
    visual: false,
    visualLevel: 'none',
    voiceover: 'off',
  },
};

/** 口播词表只读演示：与后端同形状，含一条「待确认」。 */
const DEMO_VOICEOVER_TERMS: MixcutVoiceoverTermOut[] = [
  {
    wrong: '羽饭 / 羽泛 / 羽范',
    correct: '雨范',
    note: '品牌词；仅展示，不参与判重。',
  },
  { wrong: '双截大醋', correct: '双节大促', note: '促销词。' },
  {
    wrong: '重粉',
    correct: '宠粉（待确认）',
    note: '不要自动替换；待确认。',
  },
];

function requireProductId(body: Record<string, unknown>): string {
  const productId = body.productId;
  if (typeof productId !== 'string' || !productId.trim()) {
    throw new HttpError(422, '请先选择产品');
  }
  return productId;
}

function readCutCount(body: Record<string, unknown>): number {
  const raw = body.cutCount;
  return typeof raw === 'number' && Number.isFinite(raw)
    ? Math.max(1, Math.floor(raw))
    : 1;
}

interface DemoSubtitleState {
  version: number;
  cues: MixcutCutSubtitleCueOut[];
  editedBy: string;
  editedAt: string | null;
}

/* 审片字幕文本演示状态：按 cutId 记住 PATCH 后的文本与版本，GET 返回同一份。 */
const demoSubtitleStates = new Map<string, DemoSubtitleState>();

function subtitleStateFor(cutId: string): DemoSubtitleState {
  let state = demoSubtitleStates.get(cutId);
  if (!state) {
    state = {
      version: 0,
      cues: [{ startSec: 0, endSec: 1.5, text: '示例字幕' }],
      editedBy: '',
      editedAt: null,
    };
    demoSubtitleStates.set(cutId, state);
  }
  return state;
}

function subtitleCutId(path: string): string {
  return decodeURIComponent(path.split('/')[3] ?? 'demo_cut');
}

function subtitleOut(cutId: string): MixcutCutSubtitleOut {
  const state = subtitleStateFor(cutId);
  return {
    cutId,
    orderId: 'demo_order_pending',
    mode: 'auto',
    editable: true,
    version: state.version,
    editedBy: state.editedBy,
    editedAt: state.editedAt,
    cues: state.cues,
  };
}

export const routes: MockRoute[] = [
  {
    method: 'GET',
    // 口播词表：静态只读展示，不参与判重。
    pattern: /^\/mixcut\/voiceover-terms$/,
    handler: (): MixcutVoiceoverTermOut[] => DEMO_VOICEOVER_TERMS,
  },
  {
    method: 'POST',
    // 精确结尾：不能吞掉 /mixcut/orders/{id} 等其它订单路径。
    pattern: /^\/mixcut\/orders\/estimate$/,
    handler: (ctx): MixcutEstimateOut => {
      requireProductId(ctx.body);
      const config = (ctx.body.config ?? null) as MixcutOrderConfig | null;
      const segments = config?.segments ?? [];
      const cutCount = readCutCount(ctx.body);
      // 复刻「只能收紧」：本单 override 与运维全局取小。
      const rawOverride = config?.limits?.cutMaxDurationSec;
      const override =
        typeof rawOverride === 'number' && Number.isFinite(rawOverride)
          ? rawOverride
          : null;
      const cutMaxDurationSec = Math.min(
        override ?? DEMO_GLOBAL_CUT_MAX_DURATION_SEC,
        DEMO_GLOBAL_CUT_MAX_DURATION_SEC,
      );
      const segmentCount = Math.max(1, segments.length);
      const previewSeed =
        typeof ctx.body.previewSeed === 'string' && ctx.body.previewSeed
          ? ctx.body.previewSeed
          : 'demo-seed';
      return {
        maxCuts: cutCount,
        previewSeed,
        segments: segments.map((segment) => ({
          segmentKey: segment.key,
          categoryId: segment.categoryId,
          candidateCount: 4,
          maxCuts: 4 * cutCount,
          shortage: 0,
          minDurationSec: 8,
          maxDurationSec: 15,
        })),
        shortages: [],
        minDurationSec: 8 * segmentCount,
        maxDurationSec: Math.min(15 * segmentCount, cutMaxDurationSec),
        cutMaxDurationSec,
        globalCutMaxDurationSec: DEMO_GLOBAL_CUT_MAX_DURATION_SEC,
        voiceover:
          (config?.dedupe?.voiceover ?? 'off') !== 'off' ||
          config?.subtitle?.mode === 'auto'
            ? { ...DEMO_VOICEOVER_STATUS, enabled: true }
            : null,
      };
    },
  },
  {
    method: 'POST',
    // 只回结构与开关状态；不伪造转写成功/失败，也不触发 ASR。
    pattern: /^\/mixcut\/orders\/voiceover-prepare$/,
    handler: (ctx): MixcutVoiceoverStatusOut => {
      requireProductId(ctx.body);
      const config = (ctx.body.config ?? null) as MixcutOrderConfig | null;
      return {
        ...DEMO_VOICEOVER_STATUS,
        enabled:
          (config?.dedupe?.voiceover ?? 'off') !== 'off' ||
          config?.subtitle?.mode === 'auto',
      };
    },
  },
  {
    method: 'POST',
    pattern: /^\/mixcut\/orders$/,
    handler: (ctx): MixcutOrderOut => {
      const productId = requireProductId(ctx.body);
      const config = (ctx.body.config ?? null) as MixcutOrderConfig | null;
      const title =
        typeof ctx.body.title === 'string' && ctx.body.title.trim()
          ? ctx.body.title.trim()
          : '演示工单';
      return {
        id: 'demo_order',
        title,
        ownerId: 'demo',
        reviewerId:
          typeof ctx.body.reviewerId === 'string' ? ctx.body.reviewerId : '',
        frameworkId: '',
        productId,
        status: ctx.body.submit === true ? 'submitted' : 'draft',
        cutCount: readCutCount(ctx.body),
        stateVersion: 1,
        config: config ?? DEMO_ORDER_CONFIG,
        // 固定时间：避免每次调用产生不同快照。
        createdAt: '2026-12-09T00:00:00Z',
      };
    },
  },
  {
    method: 'GET',
    // 精确结尾：只匹配范围限制本身，不吞掉其它 /mixcut/* 路径。
    pattern: /^\/mixcut\/limits$/,
    handler: (): MixcutLimitsOut => ({
      cutMaxDurationSec: DEMO_GLOBAL_CUT_MAX_DURATION_SEC,
    }),
  },
  {
    method: 'GET',
    // 任务中心轻量摘要：phase/status 互斥由后端保证；mock 里 status 优先互斥处理。
    pattern: /^\/mixcut\/orders\/summary$/,
    handler: (ctx): MixcutTaskCenterPageOut => {
      const phase = String(ctx.params.phase ?? '');
      const status = String(ctx.params.status ?? '');
      let rows = DEMO_ORDER_SUMMARIES;
      if (phase) rows = rows.filter((order) => order.phase === phase);
      else if (status) rows = rows.filter((order) => order.status === status);
      const sort = String(ctx.params.sort ?? 'createdAt_desc');
      rows = [...rows].sort((left, right) =>
        sort === 'createdAt_asc'
          ? left.createdAt.localeCompare(right.createdAt)
          : right.createdAt.localeCompare(left.createdAt),
      );
      const page = Math.max(1, Number(ctx.params.page ?? 1) || 1);
      const pageSize = Math.max(1, Number(ctx.params.pageSize ?? 24) || 24);
      return {
        items: rows.slice((page - 1) * pageSize, page * pageSize),
        total: rows.length,
        page,
        pageSize,
        phaseCounts: summaryPhaseCounts(),
      };
    },
  },
  {
    method: 'GET',
    // 审片队列：只给渲染/排队/待审三类（重做后能自动看到进度）。
    pattern: /^\/mixcut\/review\/orders\/summary$/,
    handler: (): MixcutOrderSummaryOut[] =>
      DEMO_ORDER_SUMMARIES.filter((order) =>
        ['queued', 'rendering', 'pending_review'].includes(order.phase),
      ),
  },
  {
    method: 'GET',
    // 审片字幕识别文本：只读时间点 + 可编辑文本（演示固定一条 cue）。
    pattern: /^\/mixcut\/cuts\/[^/]+\/subtitle$/,
    handler: (ctx): MixcutCutSubtitleOut => subtitleOut(subtitleCutId(ctx.path)),
  },
  {
    method: 'PATCH',
    // 回显 PATCH 的 texts 为 cues 并 version+1；行数/长度/版本校验贴近后端。
    pattern: /^\/mixcut\/cuts\/[^/]+\/subtitle$/,
    handler: (ctx): MixcutCutSubtitleOut => {
      const cutId = subtitleCutId(ctx.path);
      const state = subtitleStateFor(cutId);
      const expectedVersion = ctx.body.expectedVersion;
      if (
        typeof expectedVersion !== 'number' ||
        !Number.isInteger(expectedVersion) ||
        expectedVersion < 0
      ) {
        throw new HttpError(422, 'expectedVersion 必须是非负整数');
      }
      const texts = ctx.body.texts;
      if (!Array.isArray(texts) || texts.some((item) => typeof item !== 'string')) {
        throw new HttpError(422, 'texts 必须是字符串数组');
      }
      if (texts.length > 500) throw new HttpError(422, '字幕最多 500 句');
      if (texts.some((item) => (item as string).length > 200)) {
        throw new HttpError(422, '单句字幕最多 200 字');
      }
      if (texts.length !== state.cues.length) {
        throw new HttpError(
          400,
          `字幕行数与原识别结果不一致：需要 ${state.cues.length} 行，收到 ${texts.length} 行`,
        );
      }
      if (expectedVersion !== state.version) {
        throw new HttpError(409, '字幕文本已被更新，请刷新后重试');
      }
      state.cues = state.cues.map((cue, index) => ({
        ...cue,
        text: (texts[index] as string).trim(),
      }));
      state.version += 1;
      state.editedBy = 'demo';
      state.editedAt = new Date().toISOString();
      return subtitleOut(cutId);
    },
  },
  {
    method: 'GET',
    // 渲染错误详情：受控 code/message/stderrTail（无真实后端时用于弹窗演示）。
    pattern: /^\/mixcut\/renders\/([^/]+)\/error$/,
    handler: (ctx): MixcutRenderErrorOut => ({
      renderId: ctx.path.split('/')[3] ?? 'demo_render_failed',
      cutId: 'demo_cut_failed',
      orderId: 'demo_order_failed',
      attempt: 2,
      code: 'FFMPEG_FAILED',
      message: '渲染失败，请重试',
      stage: 'render',
      exitCode: 1,
      stderrTail:
        'ffmpeg version 9.0.2\nError: Invalid data found when processing input',
      createdAt: '2026-12-14T01:00:00Z',
    }),
  },
  {
    method: 'GET',
    pattern: /^\/mixcut\/taxonomy$/,
    handler: () => ({ categories: CATEGORIES, tags: TAGS, unclassified: 2 }),
  },
  {
    method: 'GET',
    // 某位置已引用的原片 id：选择器按目标位置排除「已添加」。
    // 演示素材都落在「未归属产品 + 未归档」（productId/folderId 默认空串）。
    pattern: /^\/mixcut\/referenced-library-ids$/,
    handler: (ctx) => {
      const productId = String(ctx.params.productId ?? '');
      const folderId = String(ctx.params.folderId ?? '');
      const ids = [
        ...new Set(
          Object.values(ASSETS)
            .filter(
              (asset) =>
                (asset.productId ?? '') === productId &&
                (asset.folderId ?? '') === folderId,
            )
            .map((asset) => asset.libraryAssetId),
        ),
      ].sort();
      return { libraryAssetIds: ids, total: ids.length };
    },
  },
  {
    method: 'GET',
    // 只给审核视图按引用 id 取名称/缩略图；不要把 summary/bulk 这类固定段吞掉。
    pattern: /^\/mixcut\/assets\/(?!summary$|bulk$|copy$|move$)([^/]+)$/,
    handler: (ctx) => {
      const asset = ASSETS[ctx.path.split('/').pop() ?? ''];
      if (!asset) throw new HttpError(404, '素材不存在');
      return asset;
    },
  },
  {
    method: 'GET',
    // 历史列表与详情都读同一份可变状态；`/tasks/{id}` 需要多一段，不会撞车。
    pattern: /^\/mixcut\/classification\/tasks$/,
    handler: () => historyPage(),
  },
  {
    method: 'GET',
    pattern: /^\/mixcut\/classification\/tasks\/([^/]+)$/,
    handler: () => currentTask(),
  },
  {
    method: 'POST',
    pattern: /^\/mixcut\/classification\/tasks\/([^/]+)\/cancel$/,
    handler: () => {
      status = 'cancelled';
      return currentTask();
    },
  },
  {
    method: 'POST',
    pattern: /^\/mixcut\/classification\/tasks\/([^/]+)\/apply$/,
    handler: (ctx: MockContext): MixcutClassifyApplyOut => {
      if (status === 'queued' || status === 'running') {
        throw new HttpError(422, '任务还没结束，请等这一批跑完再应用建议');
      }
      const items = Array.isArray(ctx.body.items) ? ctx.body.items : [];
      const results: MixcutClassifyApplyResultOut[] = [];
      for (const raw of items as Array<Record<string, unknown>>) {
        const suggestion = suggestions.find((item) => item.id === raw.suggestionId);
        if (!suggestion) {
          throw new HttpError(422, '建议不存在或不属于该分类任务');
        }
        const categoryId = typeof raw.categoryId === 'string' && raw.categoryId
          ? raw.categoryId
          : null;
        const tagIds = Array.isArray(raw.tagIds) ? raw.tagIds.map(String) : [];
        let reason = '';
        if (suggestion.status === 'applied') {
          reason = '这条建议已经应用过，未重复写入';
        } else if (suggestion.status === 'skipped') {
          reason = '这条建议已经跳过，未应用';
        } else if (suggestion.status !== 'succeeded') {
          reason = '这条素材还没有可应用的分类结果';
        } else if (!categoryId) {
          // 明确不采纳：定案为跳过，素材保持未分类
          suggestion.status = 'skipped';
          suggestion.error = '没有选择类别，素材保持未分类';
          reason = suggestion.error;
        } else if (!CATEGORIES.some((category) => category.id === categoryId)) {
          reason = '类别不存在，可能已被删除，未应用';
        } else if (tagIds.some((tagId) => !tagBelongsTo(tagId, categoryId))) {
          reason = '标签不属于所选类别，未应用';
        } else {
          suggestion.status = 'applied';
          suggestion.appliedCategoryId = categoryId;
          suggestion.appliedTagIds = tagIds;
          suggestion.appliedBy = 'mock';
          suggestion.appliedAt = new Date().toISOString();
          suggestion.error = '';
        }
        results.push({
          suggestionId: suggestion.id,
          assetId: suggestion.assetId,
          status: suggestion.status === 'applied' ? 'applied' : 'skipped',
          categoryId: suggestion.appliedCategoryId ?? null,
          tagIds: suggestion.appliedTagIds ?? [],
          reason,
        });
      }
      return {
        applied: results.filter((item) => item.status === 'applied').length,
        skipped: results.filter((item) => item.status === 'skipped').length,
        results,
        task: currentTask(),
      };
    },
  },
  {
    method: 'POST',
    pattern: /^\/mixcut\/classification\/tasks\/([^/]+)\/suggestions\/([^/]+)\/retry$/,
    handler: (ctx) => {
      const suggestionId = ctx.path.split('/').slice(-2)[0];
      const suggestion = suggestions.find((item) => item.id === suggestionId);
      if (!suggestion) throw new HttpError(422, '这条建议不存在或不属于该分类任务');
      // mock 里没有后台 worker：直接把这条标成成功，演示不必等轮询。
      suggestion.status = 'succeeded';
      suggestion.error = '';
      status = 'completed';
      return currentTask();
    },
  },
];

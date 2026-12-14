import type { MixcutClassifyTaskOut } from '@/shared/api/schema';

/**
 * AI 分类的批量入口判定与进度口径。
 *
 * 这些规则和后端发起校验一一对应：前端只是提前把「注定被拒」的选择挡住并
 * 说明原因，真正的校验仍在服务端（原片大小读不到，只有后端能判）。
 */

/**
 * 与后端一致的单次选择上限：一次任务最多 50 条（50 次付费调用）。
 * 后台按每批 10 条自动拆成多个 job，前端只提交一次、只产生一条任务。
 */
export const CLASSIFY_SELECTION_LIMIT = 50;
/** 与后端一致的时长上限（秒）；超过直接拒绝，不抽帧/压缩。 */
export const CLASSIFY_MAX_DURATION_SEC = 30;

/** 只有终态任务才允许应用建议（后端同步收紧）。 */
export function isClassifyTaskTerminal(status: string | undefined): boolean {
  return status === 'completed' || status === 'failed' || status === 'cancelled';
}

/**
 * 审核视图是否就绪：任务已终态，且没有还在请求模型的建议。
 *
 * 取消后的任务虽然已是终态，但在途那条要等模型返回才落定；这时切到审核会让
 * 「处理中」看起来像冻住的僵尸，所以先停在进度视图，落定后再进审核。
 */
export function classifyReviewReady(task: MixcutClassifyTaskOut | undefined): boolean {
  if (!task || !isClassifyTaskTerminal(task.status)) return false;
  return !(task.suggestions ?? []).some((suggestion) => suggestion.status === 'running');
}

export interface ClassifyCandidate {
  categoryId?: string | null;
  kind: string;
  valid: boolean;
  durationSec?: number | null;
}

const PERMISSION_REASON = '需要「发起、取消 AI 分类任务并应用分类建议」权限';

/**
 * 为什么现在不能对这批素材发起 AI 分类；`undefined` = 可以发起。
 *
 * 顺序按用户能自己修的先说：权限 → 选择本身 → 数量 → 未分类 → 视频 → 失效。
 */
export function classifyBlockedReason(
  assets: ClassifyCandidate[],
  selectedCount: number,
  canClassify: boolean,
): string | undefined {
  if (!canClassify) return PERMISSION_REASON;
  if (selectedCount === 0) return undefined;
  // 选择里有当前列表读不到的引用：不能拿旧 id 去发起（类别可能已经变了）。
  if (assets.length !== selectedCount) return '所选素材已不在当前列表，请重新选择';
  if (assets.length > CLASSIFY_SELECTION_LIMIT) {
    return `单次最多 ${CLASSIFY_SELECTION_LIMIT} 条，请减少选择`;
  }
  if (assets.some((asset) => !!asset.categoryId)) {
    return '只能对全部未分类的素材发起 AI 分类';
  }
  if (assets.some((asset) => asset.kind !== 'video')) {
    return 'AI 分类只支持视频素材';
  }
  if (assets.some((asset) => !asset.valid)) {
    return '所选素材包含已失效的素材';
  }
  if (assets.some((asset) => (asset.durationSec ?? 0) > CLASSIFY_MAX_DURATION_SEC)) {
    return `原片超过 ${CLASSIFY_MAX_DURATION_SEC} 秒，无法分类`;
  }
  return undefined;
}

export interface ClassifyProgress {
  total: number;
  /** 只数**还没应用**的建议；应用后同一条会变成 `applied`。 */
  succeeded: number;
  failed: number;
  skipped: number;
  /** 已应用建议的条数（Task 4 写入）：完成数要算上，否则会掉到 100% 以下。 */
  applied: number;
  /** 还在等 worker 取走的条数（取消后这批会一直等到被标成已跳过）。 */
  pending: number;
  /** 正在请求模型的条数（最多 1 条：串行执行）。 */
  running: number;
  /** 已收口（有结论或已跳过）的条数。 */
  done: number;
  percent: number;
  active: boolean;
  /** 正在处理第几条（1 起）；没有在途请求时为 0。 */
  currentPosition: number;
}

/**
 * 进度以**逐条建议状态**为准，不用汇总字段：取消留下的「已跳过」不计入
 * `succeeded + failed`，用汇总算会出现永远走不满的进度条。已应用（Task 4）
 * 同样算完成，否则审核应用过的建议会让进度从 100% 掉回去。
 */
export function classifyProgress(task: MixcutClassifyTaskOut | undefined): ClassifyProgress {
  const suggestions = task?.suggestions ?? [];
  const count = (status: string) =>
    suggestions.filter((suggestion) => suggestion.status === status).length;
  const succeeded = count('succeeded');
  const failed = count('failed');
  const skipped = count('skipped');
  const applied = count('applied');
  const pending = count('pending');
  const running = count('running');
  const total = task?.totalCount ?? suggestions.length;
  const done = succeeded + failed + skipped + applied;
  const runningRow = suggestions.find((suggestion) => suggestion.status === 'running');
  return {
    total,
    succeeded,
    failed,
    skipped,
    applied,
    pending,
    running,
    done,
    percent: total > 0 ? Math.min(100, Math.round((done / total) * 100)) : 0,
    active: task?.status === 'queued' || task?.status === 'running',
    currentPosition:
      runningRow?.position != null
        ? Math.min(runningRow.position + 1, total)
        : 0,
  };
}

/** 完成提示与进度计数行共用的一条计数；顺序固定，避免两处口径漂移。 */
export interface ClassifyCountEntry {
  key: 'applied' | 'succeeded' | 'failed' | 'skipped';
  label: string;
  value: number;
}

/**
 * 展示用计数口径：已应用 → 成功（未应用）→ 失败 → 跳过。
 *
 * `succeeded` 只数还没应用的建议（状态仍是 `succeeded`）；应用后同一行变成
 * `applied`，只报成功/失败会把应用过的批次显示成「成功 0、失败 0」。所以两处
 * 摘要都要把已应用和跳过一起摆出来，成功后面标注「未应用」。
 */
export function classifyCountEntries(progress: ClassifyProgress): ClassifyCountEntry[] {
  return [
    { key: 'applied', label: '已应用', value: progress.applied },
    { key: 'succeeded', label: '成功（未应用）', value: progress.succeeded },
    { key: 'failed', label: '失败', value: progress.failed },
    { key: 'skipped', label: '跳过', value: progress.skipped },
  ];
}

import { ApiError } from '@/shared/api/types';

/**
 * 混剪接口的 `details`：补充/取消的冲突、越界、超限，以及复用/归档的拒绝原因。
 *
 * 后端 `AppError.details` 是自由形状，这里只声明本页会用到的键。判定仍然以后端
 * 为准：前端只负责把「哪一段、哪一侧、多少条、上限多少」翻译成人话，
 * 不按 details 做任何分支决策。
 */
export interface MixcutErrorDetails {
  segment?: string;
  /** 池子超限时后端带的是 segmentKey（不是 segment） */
  segmentKey?: string;
  reason?: string;
  /** 越界/冲突涉及的素材库原片 id */
  assetIds?: string[];
  /** 有引用但原片已失效的原片 id */
  unavailableAssetIds?: string[];
  /** 超限的是哪一侧 */
  kind?: 'include' | 'exclude' | string;
  count?: number;
  maxManual?: number;
  /** 单段候选池上限，以及「去掉目录/标签后还剩多少」 */
  maxPool?: number;
  hardCount?: number;
  /** 409 可出条数不足：这一单最多能出几条 */
  maxCuts?: number;
  /** 409 可出条数不足：每段差多少条（available = 去重后可用原片数） */
  shortages?: Array<{
    segmentKey?: string;
    available?: number;
    missing?: number;
    /** 段级缺口之外的可读原因（如被素材重合率挡住） */
    reason?: string;
  }>;
  productId?: string;
  reuseOrderId?: string;
}

/**
 * 把混剪接口错误拼成一句能指着改的提示。
 *
 * 例：`手动补充或取消的素材条数超过上限，请减少后再试（段 s_1；补充 12 条；上限 500 条）`。
 * 没有 details 时退回 `error.message`，不编造原因。
 */
export function describeMixcutError(error: unknown): string {
  const message =
    error instanceof Error ? error.message : '操作失败，请稍后重试';
  if (!(error instanceof ApiError)) return message;
  const details = (error.details ?? null) as MixcutErrorDetails | null;
  if (!details) return message;

  const parts: string[] = [];
  const segment = details.segment ?? details.segmentKey;
  if (segment) parts.push(`段 ${segment}`);
  if (details.maxPool !== undefined) {
    // 单段池超限（413）：说清「现在多少、上限多少、收窄软边界有没有用」
    parts.push(`候选 ${details.count ?? '?'} 条，上限 ${details.maxPool} 条`);
    if (details.hardCount !== undefined) {
      parts.push(`去掉目录/标签后 ${details.hardCount} 条`);
    }
  } else if (details.kind) {
    const side = details.kind === 'include' ? '补充' : '取消';
    const count = details.assetIds?.length ?? details.count;
    parts.push(count === undefined ? `在${side}一侧` : `${side} ${count} 条`);
  } else if (details.assetIds?.length || details.unavailableAssetIds?.length) {
    const count =
      (details.assetIds?.length ?? 0) + (details.unavailableAssetIds?.length ?? 0);
    parts.push(`${count} 条素材`);
  }
  if (details.maxManual !== undefined) parts.push(`上限 ${details.maxManual} 条`);
  // 409 可出条数不足：只做展示，不按这些数字决定任何分支。
  if (details.maxCuts !== undefined) parts.push(`最多可出 ${details.maxCuts} 条`);
  if (Array.isArray(details.shortages)) {
    for (const shortage of details.shortages) {
      const label = shortage.segmentKey ? `段 ${shortage.segmentKey}` : '某一段';
      parts.push(
        `${label} 差 ${shortage.missing ?? '?'} 条（候选 ${shortage.available ?? '?'}）`,
      );
    }
  }
  if (details.reason) parts.push(details.reason);

  return parts.length === 0 ? message : `${message}（${parts.join('；')}）`;
}
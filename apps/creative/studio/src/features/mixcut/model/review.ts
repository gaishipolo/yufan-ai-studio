import type {
  MixcutClassifyApplyItemIn,
  MixcutClassifySuggestionOut,
  MixcutTagOut,
} from '@/shared/api/schema';

/**
 * 审核建议的编辑规则。
 *
 * 纯函数集中在这里，组件只负责呈现：类别/标签的联动、未选类别=明确跳过、
 * 「原类别标签不能提交」都在构造请求时再兜一次，避免界面状态残留把非法标签
 * 带进应用接口（服务端仍会校验，前端只是不制造注定失败的请求）。
 */

/** 只有「已出建议」的条目能编辑与应用；其余状态是历史事实。 */
export function isReviewApplicable(status: string): boolean {
  return status === 'succeeded';
}

export interface ReviewDraft {
  /** 空串 = 操作人明确不采纳这条建议（跳过），素材保持未分类。 */
  categoryId: string;
  tagIds: string[];
}

/** 建议类别下的标签；未选类别时没有可选项（未分类素材不能带标签）。 */
export function tagsForCategory(tags: MixcutTagOut[], categoryId: string): MixcutTagOut[] {
  if (!categoryId) return [];
  return tags.filter((tag) => tag.categoryId === categoryId);
}

/** 初始编辑值来自模型建议；类别为空时标签一并清空。 */
export function initialReviewDraft(suggestion: MixcutClassifySuggestionOut): ReviewDraft {
  const categoryId = suggestion.categoryId ?? '';
  return {
    categoryId,
    tagIds: categoryId ? [...(suggestion.tagIds ?? [])] : [],
  };
}

/**
 * 切换类别：保留新类别词表里的标签，其余（原类别标签）立即丢弃。
 *
 * 保留交集是为了「改错类别再改回来」时不用重新点标签；跨类别残留则必须清掉，
 * 否则提交时会被服务端以「标签不属于所选类别」整条跳过。
 */
export function changeReviewCategory(
  tags: MixcutTagOut[],
  draft: ReviewDraft,
  categoryId: string,
): ReviewDraft {
  const allowed = new Set(tagsForCategory(tags, categoryId).map((tag) => tag.id));
  return {
    categoryId,
    tagIds: draft.tagIds.filter((tagId) => allowed.has(tagId)),
  };
}

/** 勾选条目的草稿；没编辑过的用模型建议作为初始值。 */
export function draftOf(
  drafts: Record<string, ReviewDraft>,
  suggestion: MixcutClassifySuggestionOut,
): ReviewDraft {
  return drafts[suggestion.id] ?? initialReviewDraft(suggestion);
}

/**
 * 构造应用请求：只提交勾选且仍可应用的条目，按任务内顺序排列。
 *
 * - 类别留空 → `categoryId: null`（明确跳过，素材保持未分类）；
 * - 标签按最终类别词表过滤，跨类别残留不会提交；
 * - 只写类别时 `tagIds` 为空数组。
 */
export function buildApplyItems(
  suggestions: MixcutClassifySuggestionOut[],
  drafts: Record<string, ReviewDraft>,
  selected: ReadonlySet<string>,
  tags: MixcutTagOut[],
): MixcutClassifyApplyItemIn[] {
  const items: MixcutClassifyApplyItemIn[] = [];
  for (const suggestion of suggestions) {
    if (!selected.has(suggestion.id) || !isReviewApplicable(suggestion.status)) continue;
    const draft = draftOf(drafts, suggestion);
    const categoryId = draft.categoryId || null;
    const allowed = new Set(tagsForCategory(tags, categoryId ?? '').map((tag) => tag.id));
    items.push({
      suggestionId: suggestion.id,
      categoryId,
      tagIds: categoryId ? draft.tagIds.filter((tagId) => allowed.has(tagId)) : [],
    });
  }
  return items;
}

/**
 * 已勾选但应用时会被跳过的条数，操作栏要提前说清：
 *
 * - 未选类别 = 明确不采纳（跳过，素材保持未分类）；
 * - 原类别已删除 = 提交必然被判「类别不存在」而跳过，同样算进来，别让人以为会写入。
 */
export function countSelectedSkips(
  suggestions: MixcutClassifySuggestionOut[],
  drafts: Record<string, ReviewDraft>,
  selected: ReadonlySet<string>,
  validCategoryIds: ReadonlySet<string>,
): number {
  return suggestions.filter(
    (suggestion) =>
      selected.has(suggestion.id) &&
      isReviewApplicable(suggestion.status) &&
      !validCategoryIds.has(draftOf(drafts, suggestion).categoryId),
  ).length;
}

function formatCueSeconds(seconds: number): string {
  const safe = Number.isFinite(seconds) ? Math.max(0, seconds) : 0;
  const tenths = Math.round(safe * 10);
  const minutes = Math.floor(tenths / 600);
  const remainder = tenths % 600;
  const wholeSeconds = Math.floor(remainder / 10);
  return `${String(minutes).padStart(2, '0')}:${String(wholeSeconds).padStart(2, '0')}.${remainder % 10}`;
}

/** 审片字幕只读时间列：`mm:ss.s – mm:ss.s`（如 `00:00.0 – 00:01.5`）。 */
export function subtitleCueTimeLabel(startSec: number, endSec: number): string {
  return `${formatCueSeconds(startSec)} – ${formatCueSeconds(endSec)}`;
}

import type { UsageTemplateUserOut } from './types';

/** 卡片里模板 / 使用人两条轴各自只露 Top 10。 */
export const MATRIX_TOP = 10;

/**
 * 是否有 Top 10 之外的模板或使用人——决定卡片上要不要放「查看更多」入口。
 * 按 key 去重，看的是轴上的个数而不是组合组数。
 */
export function hasMoreTemplateUsers(items: UsageTemplateUserOut[]): boolean {
  const templates = new Set<string>();
  const users = new Set<string>();
  for (const item of items) {
    if (item.templateKey) templates.add(item.templateKey);
    if (item.ownerId) users.add(item.ownerId);
    if (templates.size > MATRIX_TOP || users.size > MATRIX_TOP) return true;
  }
  return false;
}

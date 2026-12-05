/**
 * 卡片与详情弹窗上的归属人文案。
 *
 * 只在他人的任务上返回文字：自己的任务不重复标名字；归属 ID 缺失等于「不知道是谁」，
 * 也不该触发「他人任务」这条规则。目录查不到名字（账号已删）时显示「未知用户」，
 * 不回退成裸 ID —— 裸 ID 回答不了「属于谁」。
 *
 * 两种名字的时效口径不同：视频任务用落库的作者名快照（改名不回填），生图记录按
 * 组织目录实时解析。这里只负责展示，不抹平来源差异。
 */
export function ownerLabel(
  ownerId: string | null | undefined,
  ownerName: string | null | undefined,
  currentUserId: string,
): string | null {
  if (!ownerId || ownerId === currentUserId) return null;
  return ownerName || '未知用户';
}
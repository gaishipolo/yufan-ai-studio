/** 逐镜头下载的勾选与命名辅助（纯函数，便于单测）。 */

export function normalizeShotSelection(indexes: number[]): number[] {
  return [...new Set(indexes)].sort((a, b) => a - b);
}

/** 勾选的是否为一串连续编号（至少两个）：[2, 3, 4] 是；[1, 3] / 单个都不是。 */
export function isConsecutiveShotSelection(indexes: number[]): boolean {
  const sorted = normalizeShotSelection(indexes);
  if (sorted.length < 2) return false;
  return sorted[sorted.length - 1] - sorted[0] + 1 === sorted.length;
}

/** 下载文件名：视频标题（去掉文件系统非法字符）+ 镜头编号。 */
export function shotClipFileName(title: string, indexes: number[]): string {
  const sorted = normalizeShotSelection(indexes);
  const clean = (title || '').replace(/[\\/:*?"<>|]/g, '').trim().slice(0, 40);
  const prefix = clean || '拆解视频';
  const first = sorted[0] ?? 1;
  const last = sorted[sorted.length - 1] ?? first;
  const label = sorted.length > 1 ? `镜头${first}-${last}` : `镜头${first}`;
  return `${prefix}-${label}.mp4`;
}

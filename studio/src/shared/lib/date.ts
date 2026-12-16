/**
 * URL 里的日期参数：`YYYY-MM-DD`，且必须是**真实存在**的那一天。
 *
 * `2026-02-31` 会被 `Date` 滚到 3 月 3 日 —— 那不是用户填的那天，
 * 照着显示就会拿到一段没人要的区间。解析不过就当没填。
 *
 * 从 `pages/usage/range.ts` 上移到共享层：模板库日期筛选（本地自然日 →
 * UTC 区间）与用量页自定义区间用的是同一套校验，不能各抄一份。
 */
export function parseIsoDate(value: string | null): string | null {
  if (!value) return null;
  if (!/^\d{4}-\d{2}-\d{2}$/.test(value)) return null;
  const parsed = new Date(`${value}T00:00:00Z`);
  if (Number.isNaN(parsed.getTime())) return null;
  if (parsed.toISOString().slice(0, 10) !== value) return null;
  return value;
}

/** 脚本库页面共用的日期与数字格式化（与复盘页默认区间同口径）。 */

export function isoDate(d: Date): string {
  const y = d.getFullYear();
  const m = String(d.getMonth() + 1).padStart(2, '0');
  const day = String(d.getDate()).padStart(2, '0');
  return `${y}-${m}-${day}`;
}

/** 默认统计区间：最近 30 天，结束日 = 昨天（播放数据 T-1 才回填完整）。 */
export function defaultRange(): { startDate: string; endDate: string } {
  const end = new Date();
  end.setDate(end.getDate() - 1);
  const start = new Date(end);
  start.setDate(start.getDate() - 29);
  return { startDate: isoDate(start), endDate: isoDate(end) };
}

export function money(v: number | null | undefined): string {
  if (v == null) return '—';
  return '¥' + v.toLocaleString('zh-CN', { maximumFractionDigits: 0 });
}

export function pct(v: number | null | undefined): string {
  return v == null ? '—' : v.toFixed(1) + '%';
}

/** 表现分析看板展示格式（对齐 tang dashboard.js 的 fmt / cash / money / pct / sec）。 */

export const DIMENSIONS: string[] = [
  '出镜主体',
  '拍摄场景',
  '展示动作',
  '卖点',
  '口播讲法',
  '景别',
  '运镜',
  '画面文字',
  '人物细分',
];

export const fmt = (value: number | null | undefined, digits = 2): string =>
  value == null || !Number.isFinite(value)
    ? '—'
    : value.toLocaleString('zh-CN', {
        minimumFractionDigits: digits,
        maximumFractionDigits: digits,
      });

export const cash = (value: number | null | undefined, digits = 2): string =>
  value == null || !Number.isFinite(value) ? '—' : '¥' + fmt(value, digits);

export const money = (value: number | null | undefined): string => {
  if (value == null || !Number.isFinite(value)) return '—';
  return Math.abs(value) >= 10000 ? fmt(value / 10000, 2) + ' 万' : cash(value, 0);
};

export const pct = (
  numerator: number | null | undefined,
  denominator: number | null | undefined,
  digits = 1,
): string => {
  if (
    numerator == null ||
    denominator == null ||
    !Number.isFinite(numerator) ||
    !Number.isFinite(denominator) ||
    denominator <= 0
  ) {
    return '—';
  }
  return fmt((100 * numerator) / denominator, digits) + '%';
};

export const sec = (value: number | null | undefined): string =>
  value == null || !Number.isFinite(value) ? '—' : fmt(value, 1) + 's';

export const OWNER_LABELS: Record<string, string> = {
  self: '自家',
  competitor: '竞品',
  unknown: '待确认',
};

export const VERDICT_LABELS: Record<string, string> = {
  pass: '达标',
  fail: '未达标',
  pending: '待匹配',
};

export function verdict(status?: string): string {
  return VERDICT_LABELS[status ?? ''] ?? '待匹配';
}

export function metricValue(
  metric: string,
  stats: {
    qualified?: number | null;
    hit?: number | null;
    count?: number | null;
    all?: number | null;
    trim?: number | null;
    median?: number | null;
    ratio?: number | null;
    ctr?: number | null;
  } | undefined,
  events?: number,
  length?: number,
): string {
  if (metric === 'events') return String(events ?? 0);
  if (metric === 'length') return sec(length ?? 0);
  const s = stats ?? {};
  switch (metric) {
    case 'qualified':
      return money(s.qualified);
    case 'hit':
      return s.hit == null ? '—' : fmt((s.hit ?? 0) * 100, 1) + '%';
    case 'count':
      return String(s.count ?? 0);
    case 'all':
      return fmt(s.all, 3);
    case 'trim':
      return fmt(s.trim, 3);
    case 'median':
      return money(s.median);
    case 'ratio':
      return s.ratio == null ? '—' : fmt(s.ratio * 100, 1) + '%';
    case 'ctr':
      return s.ctr == null ? '—' : fmt(s.ctr * 100, 2) + '%';
    default:
      return '—';
  }
}

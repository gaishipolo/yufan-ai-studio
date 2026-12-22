/** 柚柚兔数据展示用的数值格式：千分位、最多两位小数；空值显示破折号。 */
export function formatYytNumber(value: number | null | undefined, maximumFractionDigits = 2): string {
  if (value === null || value === undefined || Number.isNaN(value)) return '—';
  return value.toLocaleString('zh-CN', { maximumFractionDigits, minimumFractionDigits: 0 });
}

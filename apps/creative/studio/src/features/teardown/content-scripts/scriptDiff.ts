import type {
  ContentScriptBenchmarkOut,
  ContentScriptSegmentOut,
  ContentScriptVersionOut,
} from '@/shared/api/schema';
import { assignLabel, formatRange, segmentLabel } from './meta';

export interface DiffChange {
  field: string;
  label: string;
  before: string;
  after: string;
}

export interface DiffRow {
  index: number;
  key: string;
  kind: 'added' | 'removed' | 'changed';
  changes: DiffChange[];
}

function benchmarkText(list?: ContentScriptBenchmarkOut[]): string {
  return (list ?? [])
    .map((item) => {
      const title = item.itemTitle ? `${item.itemTitle} · ` : '';
      const label = item.label || '未命名段落';
      const range = formatRange(item.startSec, item.endSec);
      const excerpt = item.excerpt ? ` 「${item.excerpt}」` : '';
      return `${title}${label} ${range}${excerpt}`;
    })
    .join('；');
}

function segmentText(seg: ContentScriptSegmentOut): string {
  const parts: string[] = [];
  if (seg.content) parts.push(`口播：${seg.content}`);
  if (seg.visual) parts.push(`画面：${seg.visual}`);
  if (seg.subtitle) parts.push(`字幕：${seg.subtitle}`);
  parts.push(`派给谁：${assignLabel(seg.assign?.mode)}`);
  return parts.join('；');
}

export function diffScriptVersions(
  from: ContentScriptVersionOut,
  to: ContentScriptVersionOut,
): DiffRow[] {
  const left = from.segments ?? [];
  const right = to.segments ?? [];
  const length = Math.max(left.length, right.length);
  const rows: DiffRow[] = [];
  for (let index = 0; index < length; index += 1) {
    const a = left[index];
    const b = right[index];
    if (!a && b) {
      rows.push({
        index,
        key: b.key,
        kind: 'added',
        changes: [{ field: 'segment', label: '整段新增', before: '', after: segmentText(b) }],
      });
      continue;
    }
    if (a && !b) {
      rows.push({
        index,
        key: a.key,
        kind: 'removed',
        changes: [{ field: 'segment', label: '整段删除', before: segmentText(a), after: '' }],
      });
      continue;
    }
    if (!a || !b) continue;
    const changes: DiffChange[] = [];
    if ((a.key ?? '') !== (b.key ?? '')) {
      changes.push({
        field: 'key',
        label: '段位',
        before: segmentLabel(a.key),
        after: segmentLabel(b.key),
      });
    }
    const beforeBench = benchmarkText(a.benchmark);
    const afterBench = benchmarkText(b.benchmark);
    if (beforeBench !== afterBench) {
      changes.push({ field: 'benchmark', label: '对标', before: beforeBench, after: afterBench });
    }
    const fields: { field: string; label: string; before: string; after: string }[] = [
      { field: 'content', label: '口播/脚本', before: a.content ?? '', after: b.content ?? '' },
      { field: 'visual', label: '画面', before: a.visual ?? '', after: b.visual ?? '' },
      { field: 'subtitle', label: '字幕', before: a.subtitle ?? '', after: b.subtitle ?? '' },
      {
        field: 'assign',
        label: '派给谁',
        before: assignLabel(a.assign?.mode),
        after: assignLabel(b.assign?.mode),
      },
    ];
    for (const item of fields) {
      if (item.before !== item.after) changes.push(item);
    }
    if (changes.length > 0) {
      rows.push({ index, key: b.key || a.key, kind: 'changed', changes });
    }
  }
  return rows;
}

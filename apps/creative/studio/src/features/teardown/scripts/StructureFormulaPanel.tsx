import { useState } from 'react';
import { Button, Chip, Select, Skeleton } from '@/shared/ui';
import { useScriptReferenceFormulas } from '@app/entities/teardown/api/teardown.queries';
import type { ScriptFormulaOut } from '@/shared/api/schema';
import { money, pct } from './scriptFormat';

const SORT_OPTIONS = [
  { value: 'cost', label: '按消耗' },
  { value: 'rate3s', label: '按 3s 播放率' },
  { value: 'rate5s', label: '按 5s 播放率' },
  { value: 'rate10s', label: '按 10s 播放率' },
];

export default function StructureFormulaPanel({
  onApply,
}: {
  onApply: (formula: ScriptFormulaOut) => void;
}) {
  const [sort, setSort] = useState('cost');
  const q = useScriptReferenceFormulas(sort);
  const items = q.data?.items ?? [];
  return (
    <section
      aria-label="结构公式"
      className="flex flex-col gap-2 rounded-xl border border-line bg-panel p-3"
    >
      <div className="flex items-center justify-between gap-2">
        <h2 className="text-sm font-medium text-ink">结构公式</h2>
        <Select
          aria-label="公式排序"
          value={sort}
          onChange={(e) => setSort(e.target.value)}
          options={SORT_OPTIONS}
        />
      </div>
      {q.isLoading ? (
        <Skeleton className="h-24 w-full" />
      ) : items.length === 0 ? (
        <p className="text-meta text-ink-mute">还没有结构公式</p>
      ) : (
        items.map((f) => (
          <div
            key={f.formula}
            className="flex flex-col gap-1 rounded-lg border border-line-soft bg-panel-soft/40 p-2"
          >
            <p className="text-meta text-ink">{f.formula}</p>
            <div className="flex flex-wrap items-center gap-x-2 gap-y-0.5 text-meta text-ink-mute">
              <span>池内 {f.videoCount ?? 0} 条</span>
              <span>消耗 {money(f.cost)}</span>
              <span>3s {pct(f.rate3s)}</span>
              <span>
                达标 {f.passed ?? 0}/{f.passBase ?? 0}
              </span>
              {f.verified && <Chip>已验证</Chip>}
            </div>
            <div>
              <Button size="sm" variant="ghost" onClick={() => onApply(f)}>
                套用骨架
              </Button>
            </div>
          </div>
        ))
      )}
      {q.data && (
        <p className="text-meta text-ink-mute">
          共 {q.data.total ?? 0} 条 · 统计 {q.data.startDate} ~ {q.data.endDate}
        </p>
      )}
    </section>
  );
}

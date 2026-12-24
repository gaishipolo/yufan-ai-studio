import { useState } from 'react';
import { Button, Panel } from '@/shared/ui';
import { cn } from '@/shared/lib/cn';
import { compareGroups, type CompareDimension } from '@app/entities/teardown/model/selectors';
import type { Competitor, CreativeItemView, Product } from '@app/entities/teardown/model/types';

const DIMENSIONS: { value: CompareDimension; label: string }[] = [
  { value: 'product', label: '按产品' },
  { value: 'ownership', label: '按归属' },
  { value: 'competitor', label: '按竞品' },
];

export interface LibraryComparePanelProps {
  items: CreativeItemView[];
  products: Product[];
  competitors: Competitor[];
}

/** 产品与竞品对比展开面板：数据直接来自当前筛选结果，数字与列表天然一致。 */
export function LibraryComparePanel({ items, products, competitors }: LibraryComparePanelProps) {
  const [open, setOpen] = useState(false);
  const [dimension, setDimension] = useState<CompareDimension>('product');
  const groups = compareGroups(items, dimension, products, competitors);

  return (
    <Panel className="mt-3 p-3.5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-xs font-semibold text-ink">产品与竞品对比</span>
          <span className="text-meta text-ink-mute">当前筛选结果 {items.length} 条</span>
        </div>
        <Button
          size="sm"
          variant="ghost"
          aria-expanded={open}
          onClick={() => setOpen((v) => !v)}
        >
          {open ? '收起对比' : '展开对比'}
        </Button>
      </div>
      {open && (
        <>
          <div className="mt-3 flex flex-wrap items-center gap-1.5" role="group" aria-label="对比分组方式">
            {DIMENSIONS.map((d) => (
              <button
                key={d.value}
                type="button"
                aria-pressed={dimension === d.value}
                onClick={() => setDimension(d.value)}
                className={cn(
                  'inline-flex h-7 items-center rounded-pill border px-2.5 text-meta transition-colors',
                  dimension === d.value
                    ? 'border-primary bg-primary text-white'
                    : 'border-line bg-panel-soft text-ink-soft hover:border-primary/50 hover:text-ink',
                )}
              >
                {d.label}
              </button>
            ))}
          </div>
          {groups.length === 0 ? (
            <p className="mt-3 text-meta text-ink-mute">当前筛选结果为空，没有可对比的分组。</p>
          ) : (
            <div className="mt-2 overflow-x-auto">
              <table className="w-full min-w-[620px] border-collapse text-left">
                <thead>
                  <tr className="border-b border-line bg-panel-soft/60 text-meta text-ink-mute">
                    <th className="min-w-[120px] px-2 py-2 font-medium">分组</th>
                    <th className="w-16 px-2 py-2 font-medium">视频数</th>
                    <th className="w-24 px-2 py-2 font-medium">平均时长</th>
                    <th className="min-w-[260px] px-2 py-2 font-medium">常见开场（前两段）</th>
                  </tr>
                </thead>
                <tbody>
                  {groups.map((g) => (
                    <tr key={g.key} className="border-b border-line-soft align-top last:border-b-0">
                      <td className="px-2 py-2 text-xs font-medium text-ink">{g.label}</td>
                      <td className="px-2 py-2 font-mono text-xs tabular-nums text-ink-soft">{g.count}</td>
                      <td className="px-2 py-2 font-mono text-xs tabular-nums text-ink-soft">
                        {g.avgDuration.toFixed(1)}s
                      </td>
                      <td className="px-2 py-2 text-meta leading-relaxed text-ink-soft">
                        {g.openings.length === 0 ? (
                          <span className="text-ink-mute">—</span>
                        ) : (
                          g.openings
                            .slice(0, 3)
                            .map((o) => o.label + '（' + o.count + '）')
                            .join('；')
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </>
      )}
    </Panel>
  );
}

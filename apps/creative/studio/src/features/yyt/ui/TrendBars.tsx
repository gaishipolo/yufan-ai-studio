import { cn } from '@/shared/lib/cn';
import { formatYytNumber } from '@app/entities/yyt/model/format';

export interface TrendBarPoint {
  label: string;
  value: number;
}

export interface TrendBarsProps {
  title: string;
  unit?: string;
  points: TrendBarPoint[];
  tone?: 'gold' | 'primary';
}

/** 分日柱状趋势：每根柱子的高度相对区间最大值，顶部显示合计。 */
export function TrendBars({ title, unit, points, tone = 'gold' }: TrendBarsProps) {
  const max = Math.max(0, ...points.map((p) => p.value));
  const total = points.reduce((sum, p) => sum + p.value, 0);
  // 点数多时抽稀日期标签，避免文字挤成一片；柱子与悬停值仍逐日保留。
  const labelStep = Math.max(1, Math.ceil(points.length / 10));
  return (
    <div className="min-w-0">
      <div className="mb-2 flex items-baseline justify-between gap-2">
        <span className="text-meta text-ink-soft">{title}</span>
        <span className="font-mono text-meta tabular-nums text-ink-mute">
          合计 {formatYytNumber(total)}
          {unit ? ' ' + unit : ''}
        </span>
      </div>
      {points.length === 0 || max <= 0 ? (
        <p className="flex h-24 items-center justify-center text-meta text-ink-mute">当前区间暂无数据</p>
      ) : (
        <div className="flex h-24 items-end gap-1.5">
          {points.map((point, index) => {
            const height = Math.max(4, Math.round((point.value / max) * 100));
            const showLabel = index % labelStep === 0;
            return (
              <div
                key={point.label}
                className="flex min-w-0 flex-1 flex-col items-center gap-1"
                title={point.label + ' ' + formatYytNumber(point.value) + (unit ? ' ' + unit : '')}
              >
                <div className="flex h-20 w-full items-end">
                  <div
                    className={cn('w-full rounded-t-xs', tone === 'gold' ? 'bg-gold/80' : 'bg-primary/70')}
                    style={{ height: height + '%' }}
                  />
                </div>
                <span className="h-4 max-w-full truncate font-mono text-micro tabular-nums text-ink-mute">
                  {showLabel ? (point.label.length >= 10 ? point.label.slice(5) : point.label) : ''}
                </span>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}

import { useMemo, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { Button, Chip, ErrorState, PageHeader, Panel, Skeleton } from '@/shared/ui';
import { useOpeningLab } from '@app/entities/teardown/api/teardown.queries';
import { TeardownShell } from '@app/features/teardown/ui/TeardownShell';
import { defaultRange, money } from './scriptFormat';

const dateCls =
  'rounded-lg border border-line bg-panel px-2 py-1 text-meta text-ink outline-none focus:border-primary focus:ring-2 focus:ring-primary/70';

/** lift 翻成一句人话：1.21 → 「，比样本平均高 21.0%」；0.92 → 「，比样本平均低 8.0%」 */
function liftCompare(v: number | null | undefined): string {
  if (v == null) return '';
  const pct = Math.round((v - 1) * 1000) / 10;
  if (pct === 0) return '，与样本平均持平';
  return '，比样本平均' + (pct > 0 ? '高 ' : '低 ') + Math.abs(pct).toFixed(1) + '%';
}

export default function OpeningLabPage() {
  const navigate = useNavigate();
  const [range, setRange] = useState(() => defaultRange());
  const params = useMemo(
    () => ({ startDate: range.startDate, endDate: range.endDate }),
    [range],
  );
  const q = useOpeningLab(params);
  const data = q.data;
  const conclusions = data?.conclusions ?? [];

  return (
    <TeardownShell>
      <PageHeader
        title="开头实验室"
        meta={<span>开头手法对前 3 / 5 秒播放率的影响（只列显著结论）</span>}
        actions={
          <Button size="sm" onClick={() => navigate('/teardown/scripts')}>
            返回脚本库
          </Button>
        }
      />

      <Panel className="mb-3 flex flex-wrap items-center gap-2 p-3 text-meta text-ink-mute">
        <span>统计区间</span>
        <input
          type="date"
          aria-label="开始日期"
          value={range.startDate}
          onChange={(e) => setRange((r) => ({ ...r, startDate: e.target.value }))}
          className={dateCls}
        />
        <span>~</span>
        <input
          type="date"
          aria-label="结束日期"
          value={range.endDate}
          onChange={(e) => setRange((r) => ({ ...r, endDate: e.target.value }))}
          className={dateCls}
        />
        {data && (
          <span className="ml-auto">
            池内 {data.poolN ?? 0} 条 · 消耗 {money(data.poolCost)} · 门槛 消耗 ≥{' '}
            {money(data.minCost)}
          </span>
        )}
      </Panel>

      {q.isLoading ? (
        <div className="flex flex-col gap-2.5">
          {Array.from({ length: 3 }).map((_, i) => (
            <Skeleton key={i} className="h-28 w-full" />
          ))}
        </div>
      ) : q.isError ? (
        <ErrorState
          title="开头实验室加载失败"
          error={q.error}
          onRetry={() => void q.refetch()}
        />
      ) : conclusions.length === 0 ? (
        <Panel className="p-8 text-center text-meta text-ink-mute">
          当前区间没有显著的开头手法
        </Panel>
      ) : (
        <div className="flex flex-col gap-3">
          {conclusions.map((c, i) => (
            <Panel
              key={(c.term ?? '') + '-' + (c.metric ?? '') + '-' + i}
              className="flex flex-col gap-2"
            >
              <div className="flex flex-wrap items-center gap-2">
                <Chip tone={(c.lift ?? 0) >= 1 ? 'ok' : 'warn'}>{c.term}</Chip>
                <span className="text-sm font-medium text-ink">
                  {(c.metricName || c.metric) + liftCompare(c.lift)}
                </span>
                <span className="text-meta text-ink-mute">
                  样本 {c.n} 条 · 消耗 {money(c.cost)}
                </span>
                <span className="text-meta text-ink-mute">lift {c.lift?.toFixed(2)}</span>
                <span className="text-meta text-ink-mute">
                  95% 置信区间 {c.ciLow?.toFixed(2)}–{c.ciHigh?.toFixed(2)}
                </span>
              </div>
              {c.formula && (
                <details className="text-meta text-ink-mute">
                  <summary className="cursor-pointer select-none text-ink-soft">计算口径</summary>
                  <p className="mt-1">{c.formula}</p>
                </details>
              )}
              <div className="flex flex-col gap-1.5">
                {(c.samples ?? []).map((s) => (
                  <div
                    key={s.itemId}
                    className="flex items-center gap-2 rounded-lg border border-line-soft bg-panel-soft/40 p-2"
                  >
                    {s.shotImageUrl ? (
                      <img
                        src={s.shotImageUrl}
                        alt=""
                        className="h-10 w-16 shrink-0 rounded object-cover"
                      />
                    ) : (
                      <div className="h-10 w-16 shrink-0 rounded bg-panel-soft" />
                    )}
                    <div className="min-w-0 flex-1">
                      <p className="line-clamp-1 text-meta text-ink">
                        {s.firstSentence || '（无首句样本）'}
                      </p>
                      <p className="text-meta text-ink-mute">
                        {s.firstSegment || '未标段落'} · 消耗 {money(s.cost)}
                      </p>
                    </div>
                    <button
                      type="button"
                      className="text-meta text-primary-deep underline underline-offset-2"
                      onClick={() =>
                        navigate(
                          '/teardown/items/' +
                            encodeURIComponent(s.itemId) +
                            '?report=' +
                            encodeURIComponent(s.reportId ?? ''),
                        )
                      }
                    >
                      {s.title || '看成片'}
                    </button>
                  </div>
                ))}
              </div>
            </Panel>
          ))}
        </div>
      )}
    </TeardownShell>
  );
}

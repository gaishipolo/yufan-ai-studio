import { useNavigate } from 'react-router-dom';
import { Chip, Panel } from '@/shared/ui';
import { useScriptComparison } from '@app/entities/teardown/api/teardown.queries';
import { money, pct } from './scriptFormat';

export default function OpeningComparisonPanel({
  scriptId,
  startDate,
  endDate,
}: {
  scriptId: string | undefined;
  startDate: string;
  endDate: string;
}) {
  const navigate = useNavigate();
  const q = useScriptComparison(scriptId, { startDate, endDate });
  const data = q.data;
  if (!data) return null;
  const winner = data.winner;
  return (
    <Panel className="flex flex-col gap-2">
      <h2 className="text-sm font-medium text-ink">同结构对照</h2>
      {data.status === 'no_structure' ? (
        <p className="text-meta text-ink-mute">先给分镜选段落，才有同结构对照</p>
      ) : data.status !== 'ok' || !winner ? (
        <p className="text-meta text-ink-mute">没有同结构对照样本</p>
      ) : (
        <>
          <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
            <div className="rounded-lg border border-line-soft bg-panel-soft/40 p-2">
              <div className="flex items-center justify-between gap-2 text-meta text-ink-mute">
                <span>我的开头</span>
                {data.mineSegment && <Chip>{data.mineSegment}</Chip>}
              </div>
              <p className="mt-1 text-meta text-ink">{data.mineText || '（还没有台词）'}</p>
              <p className="mt-1 text-meta text-ink-mute">
                3s 播放率 {data.mineRate3s != null ? pct(data.mineRate3s) : '—'}
              </p>
            </div>
            <div className="rounded-lg border border-line-soft bg-panel-soft/40 p-2">
              <div className="flex items-center justify-between gap-2 text-meta text-ink-mute">
                <span>同结构赢家</span>
                {winner.segmentLabel && <Chip>{winner.segmentLabel}</Chip>}
              </div>
              <p className="mt-1 text-meta text-ink">{winner.text || '—'}</p>
              <p className="mt-1 flex flex-wrap items-center gap-x-2 text-meta text-ink-mute">
                <span>3s 播放率 {pct(winner.rate3s)}</span>
                <span>消耗 {money(winner.cost)}</span>
                <button
                  type="button"
                  className="text-primary-deep underline underline-offset-2"
                  onClick={() =>
                    navigate(
                      '/teardown/items/' +
                        encodeURIComponent(winner.itemId ?? '') +
                        '?report=' +
                        encodeURIComponent(winner.reportId ?? ''),
                    )
                  }
                >
                  {winner.itemTitle || '原报告'}
                </button>
              </p>
            </div>
          </div>
          <div className="flex flex-wrap items-center justify-between gap-2 text-meta text-ink-mute">
            {data.diff3s != null ? (
              <Chip tone={data.diff3s >= 0 ? 'ok' : 'warn'}>
                前 3 秒播放率 {data.diff3s >= 0 ? '+' : ''}
                {data.diff3s.toFixed(1)} 个百分点
              </Chip>
            ) : (
              <span>未关联成片，暂无比对数据</span>
            )}
            <span>
              统计 {data.startDate} ~ {data.endDate}
            </span>
          </div>
        </>
      )}
    </Panel>
  );
}

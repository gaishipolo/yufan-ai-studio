import { useEffect, useMemo, useState } from 'react';
import { ClipboardList } from 'lucide-react';
import {
  EmptyState,
  ErrorState,
  Notice,
  PageHeader,
  Panel,
  PanelHeader,
  Segmented,
  Skeleton,
  type SegmentedOption,
} from '@/shared/ui';
import { useYytTaskReport, useYytTaskStates } from '@app/entities/yyt/api/yyt.queries';
import { formatYytNumber } from '@app/entities/yyt/model/format';
import { TrendBars } from '@app/features/yyt/ui/TrendBars';

type ReqType = '1' | '2';
type Dim = '1' | '2' | '3';
type DateType = '1' | '2';

const REQ_OPTIONS: SegmentedOption<ReqType>[] = [
  { value: '1', label: '发布的任务' },
  { value: '2', label: '被指派的任务' },
];
const DIM_OPTIONS: SegmentedOption<Dim>[] = [
  { value: '1', label: '团队' },
  { value: '2', label: '小组' },
  { value: '3', label: '个人' },
];
const DATE_OPTIONS: SegmentedOption<DateType>[] = [
  { value: '1', label: '下单日期' },
  { value: '2', label: '出片日期' },
];
const DIM_UNIT: Record<Dim, string> = { '1': '个团队', '2': '个小组', '3': '位成员' };
const DIM_LABEL: Record<Dim, string> = { '1': '团队', '2': '小组', '3': '成员' };

const DATE_INPUT_CLASS =
  'h-8 rounded-lg border border-line bg-panel px-2 text-xs text-ink-soft transition-colors duration-150 hover:border-gold-line hover:text-ink focus:border-gold focus:outline-none focus:ring-2 focus:ring-primary/70';

function isoDate(date: Date): string {
  const y = date.getFullYear();
  const m = String(date.getMonth() + 1).padStart(2, '0');
  const d = String(date.getDate()).padStart(2, '0');
  return y + '-' + m + '-' + d;
}

function defaultRange(): { start: string; end: string } {
  const end = new Date();
  const start = new Date(end);
  start.setDate(end.getDate() - 29);
  return { start: isoDate(start), end: isoDate(end) };
}

function rangeError(startDate: string, endDate: string): string {
  if (!startDate || !endDate) return '';
  if (endDate < startDate) return '结束日期不能早于开始日期';
  const days = Math.round(
    (new Date(endDate + 'T00:00:00').getTime() - new Date(startDate + 'T00:00:00').getTime()) /
      86_400_000,
  );
  if (days > 90) return '时间范围最多 90 天';
  return '';
}

function StatCard({ label, value, unit }: { label: string; value: number; unit: string }) {
  return (
    <Panel className="flex flex-col gap-1 p-4">
      <p className="text-meta text-ink-mute">{label}</p>
      <p className="font-mono text-title font-medium tabular-nums text-ink">
        {formatYytNumber(value, 0)}
        <span className="ml-1 text-meta font-normal text-ink-mute">{unit}</span>
      </p>
    </Panel>
  );
}

export default function TasksPage() {
  const initial = useMemo(defaultRange, []);
  const [startDate, setStartDate] = useState(initial.start);
  const [endDate, setEndDate] = useState(initial.end);
  const [reqType, setReqType] = useState<ReqType>('1');
  const [dim, setDim] = useState<Dim>('1');
  const [dateType, setDateType] = useState<DateType>('1');
  const [selectedId, setSelectedId] = useState<string | null>(null);

  const dateError = rangeError(startDate, endDate);
  const params = useMemo(
    () => ({
      reqType: Number(reqType),
      type: Number(dim),
      dateType: Number(dateType),
      startDate,
      endDate,
    }),
    [reqType, dim, dateType, startDate, endDate],
  );
  const reportQ = useYytTaskReport(params, !dateError);
  const report = reportQ.data;

  // 筛选条件一变就清空选中项，新的结果回来后重新落到首个有任务的维度。
  useEffect(() => {
    setSelectedId(null);
  }, [reqType, dim, dateType, startDate, endDate]);

  useEffect(() => {
    if (!report) return;
    if (selectedId && report.rows.some((row) => row.id === selectedId)) return;
    const firstActive = report.rows.find((row) => row.taskNum > 0 || row.orderNum > 0);
    setSelectedId(firstActive?.id ?? report.rows[0]?.id ?? null);
  }, [report, selectedId]);

  const selectedRow = report?.rows.find((row) => row.id === selectedId) ?? null;
  const statesQ = useYytTaskStates(
    { ...params, dimensionId: selectedRow?.id ?? '' },
    !!selectedRow && !dateError,
  );
  const states = statesQ.data?.items ?? [];
  const stateTotal = states.reduce((sum, item) => sum + item.videoNum, 0);

  return (
    <div className="flex flex-col gap-5">
      <PageHeader title="任务与审核" meta={<span>柚柚兔 · 只读数据</span>} />

      <Panel className="flex flex-col gap-3">
        <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
          <div className="flex items-center gap-2">
            <span className="text-meta text-ink-mute">视角</span>
            <Segmented
              aria-label="任务视角"
              options={REQ_OPTIONS}
              value={reqType}
              onChange={setReqType}
            />
          </div>
          <div className="flex items-center gap-2">
            <span className="text-meta text-ink-mute">维度</span>
            <Segmented
              aria-label="统计维度"
              options={DIM_OPTIONS}
              value={dim}
              onChange={setDim}
            />
          </div>
          <div className="flex items-center gap-2">
            <span className="text-meta text-ink-mute">日期口径</span>
            <Segmented
              aria-label="日期口径"
              options={DATE_OPTIONS}
              value={dateType}
              onChange={setDateType}
            />
          </div>
          <div className="flex flex-wrap items-center gap-1.5 text-body text-ink-mute">
            <input
              type="date"
              aria-label="开始日期"
              value={startDate}
              max={endDate || undefined}
              onChange={(event) => setStartDate(event.target.value)}
              className={DATE_INPUT_CLASS}
            />
            <span>至</span>
            <input
              type="date"
              aria-label="结束日期"
              value={endDate}
              min={startDate || undefined}
              onChange={(event) => setEndDate(event.target.value)}
              className={DATE_INPUT_CLASS}
            />
          </div>
        </div>
        {dateError ? <Notice tone="error">{dateError}</Notice> : null}
      </Panel>

      {reportQ.isPending && !dateError ? (
        <div className="flex flex-col gap-4">
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-5">
            {[0, 1, 2, 3, 4].map((i) => (
              <Skeleton key={i} className="h-24 w-full rounded-card" />
            ))}
          </div>
          <Skeleton className="h-56 w-full rounded-card" />
        </div>
      ) : reportQ.isError ? (
        <Panel>
          <ErrorState
            title="任务报表加载失败"
            error={reportQ.error}
            onRetry={() => void reportQ.refetch()}
          />
        </Panel>
      ) : report ? (
        <>
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-5">
            <StatCard label="任务数" value={report.totals.taskNum} unit="个" />
            <StatCard label="待完成" value={report.totals.pendingNum} unit="个" />
            <StatCard label="已达标" value={report.totals.finishNum} unit="个" />
            <StatCard label="下单数" value={report.totals.orderNum} unit="条" />
            <StatCard label="出片数" value={report.totals.outNum} unit="条" />
          </div>

          {!report.hasData ? (
            <Notice tone="info">
              统计窗口 {report.startDate} ~ {report.endDate} 内，当前视角与日期口径下暂无任务数据。
            </Notice>
          ) : null}

          <Panel>
            <PanelHeader
              title="分日趋势"
              meta={report.startDate + ' ~ ' + report.endDate}
            />
            {report.trend.length === 0 ? (
              <p className="py-6 text-center text-meta text-ink-mute">当前区间暂无分日趋势数据</p>
            ) : (
              <div className="grid gap-5 md:grid-cols-2">
                <TrendBars
                  title="每日任务数"
                  unit="个"
                  points={report.trend.map((p) => ({ label: p.date, value: p.taskNum }))}
                />
                <TrendBars
                  title="每日出片数"
                  unit="条"
                  tone="primary"
                  points={report.trend.map((p) => ({ label: p.date, value: p.outNum }))}
                />
              </div>
            )}
          </Panel>

          <Panel>
            <PanelHeader
              title={DIM_LABEL[dim] + '明细'}
              meta={report.rows.length + ' ' + DIM_UNIT[dim]}
            />
            {report.rows.length === 0 ? (
              <EmptyState
                icon={<ClipboardList size={26} />}
                title="暂无统计行"
                description="当前查询未返回任何统计维度行。"
              />
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full min-w-[560px] border-collapse text-xs">
                  <thead>
                    <tr className="border-b border-line text-left text-meta text-ink-mute">
                      <th className="py-2 pr-3 font-medium">{DIM_LABEL[dim]}</th>
                      <th className="py-2 pr-3 text-right font-medium">任务数</th>
                      <th className="py-2 pr-3 text-right font-medium">待完成</th>
                      <th className="py-2 pr-3 text-right font-medium">已达标</th>
                      <th className="py-2 pr-3 text-right font-medium">下单数</th>
                      <th className="py-2 text-right font-medium">出片数</th>
                    </tr>
                  </thead>
                  <tbody>
                    {report.rows.map((row) => {
                      const active = row.id === selectedRow?.id;
                      return (
                        <tr
                          key={row.id}
                          className={
                            'border-b border-line-soft last:border-0' +
                            (active ? ' bg-panel-soft' : '')
                          }
                        >
                          <td className="py-1.5 pr-3">
                            <button
                              type="button"
                              aria-pressed={active}
                              onClick={() => setSelectedId(row.id)}
                              className="rounded-xs text-left text-ink underline-offset-2 hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/70"
                            >
                              {row.name}
                            </button>
                          </td>
                          <td className="py-1.5 pr-3 text-right font-mono tabular-nums text-ink">
                            {formatYytNumber(row.taskNum, 0)}
                          </td>
                          <td className="py-1.5 pr-3 text-right font-mono tabular-nums text-ink">
                            {formatYytNumber(row.pendingNum, 0)}
                          </td>
                          <td className="py-1.5 pr-3 text-right font-mono tabular-nums text-ink">
                            {formatYytNumber(row.finishNum, 0)}
                          </td>
                          <td className="py-1.5 pr-3 text-right font-mono tabular-nums text-ink">
                            {formatYytNumber(row.orderNum, 0)}
                          </td>
                          <td className="py-1.5 text-right font-mono tabular-nums text-ink">
                            {formatYytNumber(row.outNum, 0)}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}
          </Panel>

          <Panel>
            <PanelHeader
              title="审核状态分布"
              meta={selectedRow ? selectedRow.name : '未选择维度'}
            />
            {!selectedRow ? (
              <p className="text-meta text-ink-mute">点击上方表格中的{ DIM_LABEL[dim] }查看视频审核状态分布。</p>
            ) : statesQ.isPending ? (
              <div className="flex flex-col gap-2">
                <Skeleton className="h-5 w-full" />
                <Skeleton className="h-5 w-2/3" />
              </div>
            ) : statesQ.isError ? (
              <ErrorState
                title="审核状态加载失败"
                error={statesQ.error}
                onRetry={() => void statesQ.refetch()}
              />
            ) : states.length === 0 ? (
              <p className="text-meta text-ink-mute">该维度下暂无视频审核状态数据。</p>
            ) : (
              <div className="flex flex-col gap-2.5">
                {states.map((item) => {
                  const pct =
                    item.percentage !== null
                      ? item.percentage
                      : stateTotal > 0
                        ? Math.round((item.videoNum / stateTotal) * 1000) / 10
                        : 0;
                  const width = Math.min(100, Math.max(0, pct));
                  return (
                    <div key={item.stateTitle} className="flex items-center gap-2">
                      <span className="w-24 shrink-0 truncate text-xs text-ink-soft" title={item.stateTitle}>
                        {item.stateTitle}
                      </span>
                      <div className="h-2 min-w-0 flex-1 overflow-hidden rounded-full bg-panel-soft">
                        <div
                          className="h-full rounded-full bg-primary/70"
                          style={{ width: width + '%' }}
                        />
                      </div>
                      <span className="w-24 shrink-0 text-right font-mono text-meta tabular-nums text-ink-soft">
                        {formatYytNumber(item.videoNum, 0)} 条 · {formatYytNumber(pct, 1)}%
                      </span>
                    </div>
                  );
                })}
              </div>
            )}
          </Panel>
        </>
      ) : null}
    </div>
  );
}

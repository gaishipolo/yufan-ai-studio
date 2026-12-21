import { EmptyState, ErrorState, Panel, PanelHeader, Skeleton } from '@/shared/ui';
import { cn } from '@/shared/lib/cn';
import { formatCny } from '@/shared/lib/format';
import { MetricCard } from '@app/entities/usage/ui/MetricCard';
import type {
  UsageCostGroupOut,
  UsageCostOut,
  UsageCostTrendPointOut,
  UsageGranularity,
} from '@app/entities/usage/model/types';
import { formatNumber } from '@app/entities/usage/model/format';

export interface CostSectionProps {
  /** 还没拿到就传 undefined —— 由 `isPending` / `error` 决定这一块长什么样 */
  data: UsageCostOut | undefined;
  isPending: boolean;
  error: unknown;
  onRetry?: () => void;
  retrying?: boolean;
  /** 趋势桶的粒度。后端按这个粒度补零，前端只负责标签写「日」还是「周」。 */
  granularity?: UsageGranularity;
}

/** 空区间的判定：五个汇总数全零且三块分解都空。0 本身是有效金额，不能单独当空。 */
function isEmptyCost(data: UsageCostOut): boolean {
  const { summary } = data;
  return (
    summary.totalFen === 0 &&
    summary.actualFen === 0 &&
    summary.convertedFen === 0 &&
    summary.coveredTasks === 0 &&
    summary.uncoveredTasks === 0 &&
    data.trend.length === 0 &&
    data.byUser.length === 0 &&
    data.byTemplate.length === 0
  );
}

/** 趋势里的最高一桶：条长按它归一。全是 0 时所有条都不画。 */
function peakOf(points: UsageCostTrendPointOut[]): number {
  return points.reduce((acc, point) => Math.max(acc, point.amountFen), 0);
}

/**
 * 花费趋势（单系列柱状）。
 *
 * 为什么不复用 `TrendChart`：那张图是「已产出 / 失败 / 进行中」三段堆叠，每段有
 * 独立的语义色；金额只有「净额」一个量，套进去要么把三个分项硬塞成三段（实付 /
 * 折算在视觉上会变成「另一种失败」），要么把图改得两边都不准。
 *
 * 不逐柱印金额：一列 `¥` 数字会把柱身挤成细线，而且读者先要看懂的是「哪几天
 * 花钱」；精确数字放在悬停说明里，区间合计放在标题右侧。
 */
function CostTrend({
  points,
  granularity,
}: {
  points: UsageCostTrendPointOut[];
  granularity: UsageGranularity;
}) {
  const peak = peakOf(points);
  const unit = granularity === 'week' ? '周' : '日';
  const scale = (value: number) => (peak > 0 ? (value / peak) * 100 : 0);
  /* 标签太多会挤成一团：均匀取 5 个（首尾一定保留），与 `TrendChart` 同一手法。 */
  const labelStep = Math.max(1, Math.ceil(points.length / 5));
  const shownLabels = points.filter(
    (_, index) => index % labelStep === 0 || index === points.length - 1,
  );

  return (
    <div>
      <div className="overflow-x-auto">
        <div className="min-w-[420px]">
          <div
            className="flex h-40 items-end gap-[3px] border-b border-line-soft"
            role="group"
            aria-label={`花费趋势图（按${unit}）`}
          >
            {points.map((point) => {
              const detail = `${point.bucket}：净额 ${formatCny(point.amountFen)}，实付 ${formatCny(
                point.actualFen,
              )}，折算 ${formatCny(point.convertedFen)}`;
              return (
                <div
                  key={point.bucket}
                  className="group relative flex h-full flex-1 flex-col justify-end"
                  role="img"
                  aria-label={detail}
                  title={detail}
                >
                  <span
                    className="block w-full bg-primary transition-colors duration-150 group-hover:bg-primary-deep"
                    style={{ height: `${scale(point.amountFen)}%` }}
                  />
                </div>
              );
            })}
          </div>

          <div className="mt-1.5 flex justify-between">
            {shownLabels.map((point, index) => (
              <span
                key={point.bucket}
                className={cn(
                  'font-mono text-micro tabular-nums text-ink-mute',
                  index === shownLabels.length - 1 ? 'text-right' : 'text-center',
                )}
              >
                {point.bucket.slice(5)}
              </span>
            ))}
          </div>
        </div>
      </div>
      <p className="mt-2.5 text-meta text-ink-mute">
        柱高按区间内最高的一天归一；悬停看当{unit}的净额 / 实付 / 折算。
      </p>
    </div>
  );
}

/** 一张分解表：名称 / 金额 / 实付 / 折算 / 任务数。金额一律走 `formatCny`。 */
function CostTable({ rows, empty }: { rows: UsageCostGroupOut[]; empty: string }) {
  if (rows.length === 0) {
    return <p className="py-6 text-center text-meta text-ink-mute">{empty}</p>;
  }
  return (
    <div className="-mx-1.5 overflow-x-auto">
      <table className="w-full min-w-[380px] border-collapse text-left">
        <thead>
          <tr className="font-mono text-micro tracking-[.1em] text-ink-soft">
            <th className="border-b-2 border-primary px-1.5 py-2 font-semibold">名称</th>
            <th className="border-b-2 border-primary px-1.5 py-2 text-right font-semibold">金额</th>
            <th className="border-b-2 border-primary px-1.5 py-2 text-right font-semibold">实付</th>
            <th className="border-b-2 border-primary px-1.5 py-2 text-right font-semibold">折算</th>
            <th className="border-b-2 border-primary px-1.5 py-2 text-right font-semibold">任务数</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr
              key={row.key}
              className="border-b border-line-soft transition-colors last:border-0 hover:bg-panel-soft"
            >
              <td className="max-w-[12rem] px-1.5 py-2 text-xs text-ink">
                <span className="block truncate" title={row.label}>
                  {row.label}
                </span>
              </td>
              <td className="px-1.5 py-2 text-right font-mono text-xs tabular-nums text-ink">
                {formatCny(row.amountFen)}
              </td>
              <td className="px-1.5 py-2 text-right font-mono text-xs tabular-nums text-ink-soft">
                {formatCny(row.actualFen)}
              </td>
              <td className="px-1.5 py-2 text-right font-mono text-xs tabular-nums text-ink-soft">
                {formatCny(row.convertedFen)}
              </td>
              <td className="px-1.5 py-2 text-right font-mono text-xs tabular-nums text-ink-soft">
                {formatNumber(row.tasks)}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/**
 * 花费：结论（实付 / 折算 / 未覆盖）+ 趋势 + 两张分解表。
 *
 * 顺序与概览一致：先回答「花了多少」，再回答「什么时候花的」，最后回答
 * 「谁、用哪个模板花的」。
 *
 * `coveredTasks` / `uncoveredTasks` 的口径由后端给（有净额且金额已知才算覆盖），
 * 前端不自己从行数里推 —— 推出来的数会与汇总卡上的金额对不上，读者只会相信
 * 对不上的那个。
 */
export default function CostSection({
  data,
  isPending,
  error,
  onRetry,
  retrying = false,
  granularity = 'day',
}: CostSectionProps) {
  if (isPending) {
    /* 骨架按真实布局摆：三张汇总卡、一块趋势、两张表。每块都写死高度，
       数据回来时页面不会先塌一块再撑开。 */
    return (
      <div data-testid="cost-skeleton" className="space-y-3" aria-hidden>
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
          <div data-skeleton-block className="h-[104px]">
            <Skeleton className="h-full w-full" />
          </div>
          <div data-skeleton-block className="h-[104px]">
            <Skeleton className="h-full w-full" />
          </div>
          <div data-skeleton-block className="h-[104px]">
            <Skeleton className="h-full w-full" />
          </div>
        </div>
        <div data-skeleton-block className="h-[268px]">
          <Skeleton className="h-full w-full" />
        </div>
        <div className="grid grid-cols-1 gap-3 xl:grid-cols-2">
          <div data-skeleton-block className="h-[252px]">
            <Skeleton className="h-full w-full" />
          </div>
          <div data-skeleton-block className="h-[252px]">
            <Skeleton className="h-full w-full" />
          </div>
        </div>
      </div>
    );
  }

  /* 上一次有数据、这一次失败：留着旧数据比换成错误页更有用（金额不会因为
     一次刷新失败就变成「没有花费」）。 */
  if (error && !data) {
    return <ErrorState error={error} title="花费加载失败" onRetry={onRetry} retrying={retrying} />;
  }
  if (!data) return null;
  if (isEmptyCost(data)) {
    return (
      <EmptyState
        title="暂无花费数据"
        description="这个区间还没有已结算的生成，或计费事件尚未接入。"
      />
    );
  }

  const { summary, trend, byUser, byTemplate } = data;
  const bucketUnit = granularity === 'week' ? '周' : '日';

  return (
    <div className="space-y-3">
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
        <MetricCard label="实付" value={formatCny(summary.actualFen)} hint="现金支付的部分" />
        <MetricCard
          label="折算"
          value={formatCny(summary.convertedFen)}
          hint="积分按比例折算，含换算误差"
        />
        <MetricCard
          label="未覆盖任务"
          value={formatNumber(summary.uncoveredTasks)}
          unit="条"
          hint="仅预估或金额未知"
        />
      </div>

      {/* 覆盖口径写在卡下面：两个数之和可能小于区间任务数（没有计费事件的任务两边都不计），
          不写出来读者会以为统计漏了。 */}
      <p className="font-mono text-meta tabular-nums text-ink-mute">
        覆盖 {formatNumber(summary.coveredTasks)} 条任务 · 未覆盖 {formatNumber(summary.uncoveredTasks)}{' '}
        条（仅预估或金额未知）
      </p>

      <Panel>
        <PanelHeader
          title="花费趋势"
          meta={`${trend.length} 个${bucketUnit}桶 · 合计 ${formatCny(summary.totalFen)}`}
        />
        {/* 后端会把区间补满零桶：趋势非空、峰值是 0 时画的是一排看不见的柱，
            读者只会以为图坏了。直接说「没花钱」，汇总卡留着 —— 0 是有效金额。 */}
        {trend.length === 0 ? (
          <p className="py-6 text-center text-meta text-ink-mute">该区间没有趋势数据</p>
        ) : peakOf(trend) === 0 ? (
          <p className="py-6 text-center text-meta text-ink-mute">该区间没有花费</p>
        ) : (
          <CostTrend points={trend} granularity={granularity} />
        )}
      </Panel>

      <div className="grid grid-cols-1 gap-3 xl:grid-cols-2">
        <Panel>
          <PanelHeader title="按用户" meta={`${byUser.length} 项`} />
          <CostTable rows={byUser} empty="该区间没有用户分解" />
        </Panel>
        <Panel>
          <PanelHeader title="按模板" meta={`${byTemplate.length} 项`} />
          <CostTable rows={byTemplate} empty="该区间没有模板分解" />
        </Panel>
      </div>
    </div>
  );
}

import { EmptyState, ErrorState, Notice, Panel, PanelHeader, Skeleton } from '@/shared/ui';
import { MetricCard } from '@app/entities/usage/ui/MetricCard';
import type {
  UsageTemplateAuthorsOut,
  UsageTemplateItemOut,
} from '@app/entities/usage/model/types';
import { formatDuration, formatNumber, formatPercent } from '@app/entities/usage/model/format';

export interface TemplateAuthorsSectionProps {
  data: UsageTemplateAuthorsOut | undefined;
  isPending: boolean;
  error: unknown;
  onRetry?: () => void;
  retrying?: boolean;
}

const STATUS_LABELS: Record<string, string> = {
  published: '已发布',
  testing: '测试中',
  disabled: '已下架',
  draft: '草稿',
};

const SOURCE_UNITS: Record<string, string> = { video: '条', image: '张' };

/** 「产出」一栏按来源标单位：视频条数、图片张数；没有产出显示 —，不写 0 条。 */
function outputLabel(item: UsageTemplateItemOut): string {
  const parts = item.sources
    .filter((row) => row.quantity > 0)
    .map((row) => `${formatNumber(row.quantity)} ${SOURCE_UNITS[row.source] ?? '个'}`);
  return parts.length > 0 ? parts.join(' / ') : '—';
}

/** 一张封装表：同列对齐才能竖着扫数字（明细表与花费表同一套写法）。 */
function TemplateTable({ items }: { items: UsageTemplateItemOut[] }) {
  if (items.length === 0) {
    return <p className="py-6 text-center text-meta text-ink-mute">该区间没有首次公开发布的封装</p>;
  }
  return (
    <div className="-mx-1.5 overflow-x-auto">
      <table className="w-full min-w-[760px] border-collapse text-left">
        <thead>
          <tr className="font-mono text-micro tracking-[.1em] text-ink-soft">
            <th className="border-b-2 border-primary px-1.5 py-2 font-semibold">封装</th>
            <th className="border-b-2 border-primary px-1.5 py-2 font-semibold">状态</th>
            <th className="border-b-2 border-primary px-1.5 py-2 font-semibold">首次发布</th>
            <th className="border-b-2 border-primary px-1.5 py-2 text-right font-semibold">尝试</th>
            <th className="border-b-2 border-primary px-1.5 py-2 text-right font-semibold">成功</th>
            <th className="border-b-2 border-primary px-1.5 py-2 text-right font-semibold">失败</th>
            <th className="border-b-2 border-primary px-1.5 py-2 text-right font-semibold">成功率</th>
            <th className="border-b-2 border-primary px-1.5 py-2 text-right font-semibold">产出</th>
            <th className="border-b-2 border-primary px-1.5 py-2 text-right font-semibold">时长</th>
          </tr>
        </thead>
        <tbody>
          {items.map((item) => {
            const duration = item.sources.reduce((sum, row) => sum + row.durationSec, 0);
            return (
              <tr
                key={item.templateKey}
                className="border-b border-line-soft transition-colors last:border-0 hover:bg-panel-soft"
              >
                <td className="max-w-[16rem] px-1.5 py-2">
                  <span className="block truncate text-xs text-ink" title={item.templateName}>
                    {item.templateName}
                  </span>
                  <span
                    className="block truncate font-mono text-micro text-ink-mute"
                    title={item.templateKey}
                  >
                    {item.templateKey}
                  </span>
                </td>
                <td className="whitespace-nowrap px-1.5 py-2 text-xs text-ink-soft">
                  {STATUS_LABELS[item.status] ?? item.status}
                </td>
                <td className="whitespace-nowrap px-1.5 py-2 font-mono text-xs tabular-nums text-ink-soft">
                  {item.firstPublishedAt.slice(0, 10)}
                </td>
                <td className="px-1.5 py-2 text-right font-mono text-xs tabular-nums text-ink">
                  {formatNumber(item.total)}
                </td>
                <td className="px-1.5 py-2 text-right font-mono text-xs tabular-nums text-ink-soft">
                  {formatNumber(item.succeeded)}
                </td>
                <td className="px-1.5 py-2 text-right font-mono text-xs tabular-nums text-ink-soft">
                  {formatNumber(item.failed)}
                </td>
                <td className="px-1.5 py-2 text-right font-mono text-xs tabular-nums text-ink-soft">
                  {item.total > 0 ? formatPercent(item.successRate) : '—'}
                </td>
                <td className="whitespace-nowrap px-1.5 py-2 text-right font-mono text-xs tabular-nums text-ink-soft">
                  {outputLabel(item)}
                </td>
                <td className="whitespace-nowrap px-1.5 py-2 text-right font-mono text-xs tabular-nums text-ink-soft">
                  {duration > 0 ? formatDuration(duration) : '—'}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

/**
 * 用量看板 · 封装页签。
 *
 * 回答两件事：这段时间**首次公开发布了多少个封装**（按作者），以及**每张封装的
 * 使用数据**（尝试 / 成功 / 失败 / 成功率 / 产出 / 时长）。
 *
 * 管理员（scope=all）按作者分面板列出；普通作者只有自己的面板。使用数据是模板
 * 被所有人使用的总量，不受「谁发起的任务」影响 —— 口径由后端给，前端只显示。
 */
export function TemplateAuthorsSection({
  data,
  isPending,
  error,
  onRetry,
  retrying = false,
}: TemplateAuthorsSectionProps) {
  if (isPending) {
    return (
      <div data-testid="templates-skeleton" className="space-y-3" aria-hidden>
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
        <div data-skeleton-block className="h-[260px]">
          <Skeleton className="h-full w-full" />
        </div>
      </div>
    );
  }
  if (error && !data) {
    return (
      <ErrorState error={error} title="封装用量加载失败" onRetry={onRetry} retrying={retrying} />
    );
  }
  if (!data) return null;
  if (data.templateCount === 0) {
    return (
      <EmptyState
        title="该区间没有首次公开发布的封装"
        description={
          data.scope === 'all'
            ? '换个时间区间看看：这里按首次公开发布时间统计所有作者的封装。'
            : '换个时间区间看看：这里只统计你自己封装、并在区间内首次公开发布的模板。'
        }
      />
    );
  }

  const isAll = data.scope === 'all';
  return (
    <div className="space-y-3">
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
        <MetricCard
          label="封装数"
          value={formatNumber(data.templateCount)}
          unit="个"
          hint={`区间内首次公开发布${isAll ? ` · ${formatNumber(data.authorCount)} 位作者` : ''}`}
        />
        <MetricCard
          label="使用尝试"
          value={formatNumber(data.total)}
          unit="次"
          hint={`成功 ${formatNumber(data.succeeded)} · 失败 ${formatNumber(data.failed)} · 进行中 ${formatNumber(data.pending)}`}
        />
        <MetricCard
          label="成功率"
          value={data.total > 0 ? formatPercent(data.successRate) : '—'}
          progress={data.total > 0 ? data.successRate : undefined}
          hint="成功 ÷ 尝试（模板被所有人使用的总量）"
        />
      </div>

      {data.sources.length === 0 && (
        <Notice tone="warning">
          暂无可用的数据来源，使用数据按 0 显示。请确认用量来源是否已注册。
        </Notice>
      )}

      {data.authors.map((author) => (
        <Panel key={author.ownerId}>
          <PanelHeader
            title={isAll ? author.ownerName || author.ownerId : '我的封装'}
            meta={`${author.templateCount} 个封装 · 使用数据不限发起人`}
          />
          <TemplateTable items={author.templates} />
        </Panel>
      ))}
    </div>
  );
}

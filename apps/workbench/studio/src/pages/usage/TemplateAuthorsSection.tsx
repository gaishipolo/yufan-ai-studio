import { useId, useState } from 'react';
import { ChevronRight } from 'lucide-react';
import { cn } from '@/shared/lib/cn';
import {
  Button,
  EmptyState,
  ErrorState,
  Notice,
  Panel,
  PanelHeader,
  Segmented,
  Skeleton,
} from '@/shared/ui';
import { MetricCard } from '@app/entities/usage/ui/MetricCard';
import type {
  UsageTemplateAuthorOut,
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

/** 作者面板内的状态筛选；只影响该面板的列表与汇总，不动页面顶部指标卡。 */
type StatusFilter = 'all' | 'published' | 'testing' | 'disabled';

const STATUS_FILTER_OPTIONS: { value: StatusFilter; label: string }[] = [
  { value: 'all', label: '全部' },
  { value: 'published', label: '已发布' },
  { value: 'testing', label: '测试中' },
  { value: 'disabled', label: '已下架' },
];

const SOURCE_UNITS: Record<string, string> = { video: '条', image: '张' };

/** 「产出」一栏按来源标单位：视频条数、图片张数；没有产出显示 —，不写 0 条。 */
function formatOutputs(rows: { source: string; quantity: number }[]): string {
  const parts = rows
    .filter((row) => row.quantity > 0)
    .map((row) => `${formatNumber(row.quantity)} ${SOURCE_UNITS[row.source] ?? '个'}`);
  return parts.length > 0 ? parts.join(' / ') : '—';
}

function outputLabel(item: UsageTemplateItemOut): string {
  return formatOutputs(item.sources);
}

interface AuthorTotals {
  count: number;
  total: number;
  succeeded: number;
  failed: number;
  /** 零尝试时给 null（显示 —），而不是 0% —— 没跑过不等于全失败。 */
  successRate: number | null;
  outputs: { source: string; quantity: number }[];
  durationSec: number;
}

/** 作者面板上方「各维度总数」：按当前筛选结果把表格的数值列合起来。 */
function summarize(items: UsageTemplateItemOut[]): AuthorTotals {
  const outputBySource = new Map<string, number>();
  let total = 0;
  let succeeded = 0;
  let failed = 0;
  let durationSec = 0;
  items.forEach((item) => {
    total += item.total;
    succeeded += item.succeeded;
    failed += item.failed;
    item.sources.forEach((row) => {
      if (row.quantity > 0) {
        outputBySource.set(row.source, (outputBySource.get(row.source) ?? 0) + row.quantity);
      }
      durationSec += row.durationSec;
    });
  });
  return {
    count: items.length,
    total,
    succeeded,
    failed,
    successRate: total > 0 ? succeeded / total : null,
    outputs: [...outputBySource.entries()].map(([source, quantity]) => ({ source, quantity })),
    durationSec,
  };
}

function SummaryStat({ label, value }: { label: string; value: string }) {
  return (
    <div className="min-w-0">
      <dt className="font-mono text-micro tracking-[.1em] text-ink-soft">{label}</dt>
      <dd className="mt-0.5 break-words font-mono text-xs font-medium tabular-nums text-ink">
        {value}
      </dd>
    </div>
  );
}

/** 一张封装表：同列对齐才能竖着扫数字（明细表与花费表同一套写法）。 */
function TemplateTable({
  items,
  emptyText,
}: {
  items: UsageTemplateItemOut[];
  emptyText: string;
}) {
  if (items.length === 0) {
    return <p className="py-6 text-center text-meta text-ink-mute">{emptyText}</p>;
  }
  return (
    /* 高度封顶（约 8 行）后列表内滚动：82 个封装的面板不会再把后面的人挤到屏外。
       表头吸顶，滚到中段也知道每一列是什么。 */
    <div
      data-testid="template-table-scroll"
      className="-mx-1.5 scroll-thin max-h-[420px] overflow-auto overscroll-contain"
    >
      <table className="w-full min-w-[760px] border-collapse text-left">
        <thead className="sticky top-0 z-media bg-panel">
          <tr className="font-mono text-micro tracking-[.1em] text-ink-soft">
            <th className="border-b-2 border-primary bg-panel px-1.5 py-2 font-semibold">封装</th>
            <th className="border-b-2 border-primary bg-panel px-1.5 py-2 font-semibold">状态</th>
            <th className="border-b-2 border-primary bg-panel px-1.5 py-2 font-semibold">首次发布</th>
            <th className="border-b-2 border-primary bg-panel px-1.5 py-2 text-right font-semibold">尝试</th>
            <th className="border-b-2 border-primary bg-panel px-1.5 py-2 text-right font-semibold">成功</th>
            <th className="border-b-2 border-primary bg-panel px-1.5 py-2 text-right font-semibold">失败</th>
            <th className="border-b-2 border-primary bg-panel px-1.5 py-2 text-right font-semibold">成功率</th>
            <th className="border-b-2 border-primary bg-panel px-1.5 py-2 text-right font-semibold">产出</th>
            <th className="border-b-2 border-primary bg-panel px-1.5 py-2 text-right font-semibold">时长</th>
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
 * 一位作者的封装面板：默认收起，只展示上方「各维度总数」；展开后是高度封顶的
 * 可滚动列表。状态筛选挂在本面板内，只影响该作者的列表与总数。
 */
function AuthorPanel({
  author,
  isAll,
}: {
  author: UsageTemplateAuthorOut;
  isAll: boolean;
}) {
  const [expanded, setExpanded] = useState(false);
  const [status, setStatus] = useState<StatusFilter>('all');
  const listId = useId();
  const authorLabel = isAll ? author.ownerName || author.ownerId : '我的封装';
  const filtered = status !== 'all';
  const visible = filtered
    ? author.templates.filter((item) => item.status === status)
    : author.templates;
  const totals = summarize(visible);
  const statusLabel = STATUS_FILTER_OPTIONS.find((option) => option.value === status)?.label ?? '';
  const countLabel = filtered
    ? `${formatNumber(visible.length)} / ${formatNumber(author.templateCount)} 个封装`
    : `${formatNumber(author.templateCount)} 个封装`;

  return (
    <Panel>
      <PanelHeader
        className="sm:items-center"
        title={authorLabel}
        meta={`${countLabel} · 使用数据不限发起人`}
        stackActions
        actions={
          <div className="flex flex-wrap items-center gap-1.5">
            <Segmented
              className="max-sm:w-full"
              options={STATUS_FILTER_OPTIONS}
              value={status}
              onChange={setStatus}
              aria-label={`${authorLabel} · 状态筛选`}
            />
            <Button
              variant="ghost"
              size="sm"
              className="shrink-0"
              aria-expanded={expanded}
              aria-controls={listId}
              onClick={() => setExpanded((value) => !value)}
              icon={
                <ChevronRight
                  size={14}
                  className={cn(
                    'transition-transform motion-reduce:transition-none',
                    expanded && 'rotate-90',
                  )}
                />
              }
            >
              {expanded ? '收起列表' : '展开列表'}
            </Button>
          </div>
        }
      />
      <dl
        aria-label={`${authorLabel}各维度总数`}
        className="mb-3.5 grid grid-cols-2 gap-x-4 gap-y-2 rounded-lg border border-line-soft bg-panel-soft px-3 py-2.5 sm:grid-cols-4 xl:grid-cols-7"
      >
        <SummaryStat label="封装" value={formatNumber(totals.count)} />
        <SummaryStat label="尝试" value={formatNumber(totals.total)} />
        <SummaryStat label="成功" value={formatNumber(totals.succeeded)} />
        <SummaryStat label="失败" value={formatNumber(totals.failed)} />
        <SummaryStat
          label="成功率"
          value={totals.successRate === null ? '—' : formatPercent(totals.successRate)}
        />
        <SummaryStat label="产出" value={formatOutputs(totals.outputs)} />
        <SummaryStat label="时长" value={totals.durationSec > 0 ? formatDuration(totals.durationSec) : '—'} />
      </dl>
      <div id={listId} hidden={!expanded}>
        {expanded ? (
          <TemplateTable
            items={visible}
            emptyText={
              filtered
                ? `该作者没有「${statusLabel}」状态的封装`
                : '该区间没有首次公开发布的封装'
            }
          />
        ) : null}
      </div>
    </Panel>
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
 *
 * 每个作者面板默认收起，上方展示该作者各维度总数；展开后列表固定高度、内部
 * 滚动。面板内的状态筛选只影响该作者的列表与总数，页面顶部指标卡始终是全部
 * 状态的全局总数。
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
  const resetPrefix = `${data.start}|${data.end}|${data.scope}`;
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

      {/* key 带上区间 / 范围：换筛选后新数据从「收起 + 全部状态」开始，不沿用上一段的状态。 */}
      {data.authors.map((author) => (
        <AuthorPanel
          key={`${resetPrefix}|${author.ownerId}`}
          author={author}
          isAll={isAll}
        />
      ))}
    </div>
  );
}

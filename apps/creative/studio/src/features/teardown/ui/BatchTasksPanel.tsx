import { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { ListChecks, RefreshCw } from 'lucide-react';
import {
  Button,
  Chip,
  EmptyState,
  ErrorState,
  Panel,
  Skeleton,
  Select,
  TextInput,
} from '@/shared/ui';
import { cn } from '@/shared/lib/cn';
import {
  useProducts,
  useTaskBatch,
  useTaskBatches,
  useTemplates,
} from '@app/entities/teardown/api/teardown.queries';
import { formatDateTime } from '@app/entities/teardown/model/format';

const STAGE_LABEL: Record<string, string> = {
  pending: '等待插件',
  queued: '服务器排队',
  running: '拆片中',
  downloading: '下载校验',
  done: '已完成',
  failed: '失败',
};

const BATCH_STATUS_LABEL: Record<string, string> = {
  imported: '已导入',
  pending: '待开始',
  running: '进行中',
  paused: '已暂停',
  partial_failed: '部分失败',
  completed: '已完成',
};

type Tone = 'ok' | 'danger' | 'warn' | 'default';

function stageTone(stage?: string): Tone {
  if (stage === 'done') return 'ok';
  if (stage === 'failed') return 'danger';
  if (stage === 'running') return 'warn';
  return 'default';
}

function batchStatusTone(status: string): Tone {
  if (status === 'completed') return 'ok';
  if (status === 'partial_failed') return 'danger';
  if (status === 'running') return 'warn';
  return 'default';
}

const STATE_OPTIONS = [
  { value: '', label: '全部状态' },
  { value: 'processing', label: '正在处理' },
  { value: 'failed', label: '异常与重试' },
  { value: 'pending', label: '等待插件' },
  { value: 'queued', label: '服务器排队' },
  { value: 'done', label: '已完成' },
];

const STAGE_STATS: { key: string; label: string }[] = [
  { key: 'pending', label: '等待插件' },
  { key: 'queued', label: '服务器排队' },
  { key: 'running', label: '拆片中' },
  { key: 'downloading', label: '下载校验' },
  { key: 'done', label: '已完成' },
  { key: 'failed', label: '失败' },
];

function itemProgressText(item: {
  error: string;
  stage?: string;
  reportStatus?: string;
  downloadState?: string;
}): string {
  if (item.error) return item.error;
  if (item.stage === 'downloading') return '下载校验中…';
  if (item.stage === 'running') return '模型拆解中…';
  if (item.stage === 'queued') return '等待空闲拆解任务';
  if (item.stage === 'pending') return '等待插件领取 / 解析';
  if (item.stage === 'done') return item.reportStatus === 'succeeded' ? '报告已生成' : '已复用已有报告';
  return '—';
}

/** Web 端「拆解批次」视图：左侧批次列表 + 右侧概要 / 分态计数 / 逐条进度（进行中 5 秒轮询）。 */
export function BatchTasksPanel() {
  const navigate = useNavigate();
  const [batchQ, setBatchQ] = useState('');
  const [selectedId, setSelectedId] = useState('');
  const [stateFilter, setStateFilter] = useState('');
  const [itemQ, setItemQ] = useState('');
  const batchesQ = useTaskBatches(batchQ);
  const productsQ = useProducts();
  const templatesQ = useTemplates();
  const batches = batchesQ.data ?? [];
  const activeId =
    selectedId && batches.some((b) => b.id === selectedId) ? selectedId : batches[0]?.id;
  const detailQ = useTaskBatch(activeId, stateFilter, itemQ);
  const detail = detailQ.data;
  const summary = detail?.summary ?? {};
  const plan = (detail?.plan ?? {}) as Record<string, unknown>;
  const products = productsQ.data ?? [];
  const templates = templatesQ.data ?? [];

  const selectBatch = (id: string) => {
    setSelectedId(id);
    setStateFilter('');
    setItemQ('');
  };

  const total = summary.total ?? detail?.itemCount ?? 0;
  const done = summary.done ?? 0;
  const failed = summary.failed ?? 0;
  const pending = summary.pending ?? 0;
  const completion = total > 0 ? Math.round((done / total) * 100) : 0;
  const productName = plan.productId
    ? products.find((p) => p.id === String(plan.productId))?.name || String(plan.productId)
    : '—';
  const periodText =
    String(plan.period || '') ||
    (plan.periodStart && plan.periodEnd
      ? String(plan.periodStart) + ' ~ ' + String(plan.periodEnd)
      : '—');
  const templateName = plan.templateId
    ? templates.find((t) => t.id === String(plan.templateId))?.name || String(plan.templateId)
    : '按商品/公司默认';

  if (batchesQ.isLoading && batches.length === 0) {
    return (
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-[280px_1fr]">
        <Skeleton className="h-72 w-full" />
        <Skeleton className="h-72 w-full" />
      </div>
    );
  }
  if (batchesQ.isError) {
    return (
      <ErrorState
        title="批次列表加载失败"
        error={batchesQ.error}
        onRetry={() => void batchesQ.refetch()}
      />
    );
  }

  return (
    <div className="grid grid-cols-1 gap-4 lg:grid-cols-[280px_1fr]">
      <Panel className="flex flex-col gap-2.5 p-3">
        <TextInput
          aria-label="搜索批次"
          value={batchQ}
          placeholder="搜索批次名 / 编号"
          onChange={(e) => setBatchQ(e.target.value)}
        />
        {batches.length === 0 ? (
          <p className="px-1 py-6 text-center text-meta text-ink-mute">
            {batchQ.trim() ? '没有匹配的批次' : '还没有拆解批次'}
          </p>
        ) : (
          <ul className="flex flex-col gap-1.5">
            {batches.map((b) => {
              const s = b.summary ?? {};
              const bTotal = s.total ?? b.itemCount ?? 0;
              const bDone = s.done ?? 0;
              const bFailed = s.failed ?? 0;
              const active = b.id === activeId;
              return (
                <li key={b.id}>
                  <button
                    type="button"
                    aria-pressed={active}
                    onClick={() => selectBatch(b.id)}
                    className={cn(
                      'flex w-full flex-col gap-1 rounded-lg border px-2.5 py-2 text-left transition-colors',
                      active
                        ? 'border-primary bg-primary-soft/50'
                        : 'border-line-soft bg-panel hover:border-primary/50',
                    )}
                  >
                    <span className="flex items-center gap-1.5">
                      <span className="min-w-0 flex-1 truncate text-xs font-medium text-ink">
                        {b.name || b.id}
                      </span>
                      <Chip tone={batchStatusTone(b.status)}>
                        {BATCH_STATUS_LABEL[b.status] ?? b.status}
                      </Chip>
                    </span>
                    <span className="font-mono text-meta tabular-nums text-ink-mute">
                      已完成 {bDone}/{bTotal}
                      {bFailed > 0 ? ' · 失败 ' + bFailed : ''}
                    </span>
                    <span className="truncate font-mono text-meta text-ink-mute">{b.id}</span>
                  </button>
                </li>
              );
            })}
          </ul>
        )}
      </Panel>

      <div className="flex min-w-0 flex-col gap-4">
        {!activeId ? (
          <Panel>
            <EmptyState
              icon={<ListChecks size={26} />}
              title="还没有拆解批次"
              description="从投放数据导入 Excel 或在浏览器插件「我的批次」导入后，会出现在这里。"
            />
          </Panel>
        ) : detailQ.isLoading && !detail ? (
          <Panel className="flex flex-col gap-3 p-4">
            <Skeleton className="h-6 w-52" />
            <Skeleton className="h-16 w-full" />
            <Skeleton className="h-40 w-full" />
          </Panel>
        ) : detailQ.isError || !detail ? (
          <ErrorState
            title="批次详情加载失败"
            error={detailQ.error ?? new Error('批次不存在')}
            onRetry={() => void detailQ.refetch()}
          />
        ) : (
          <>
            <Panel>
              <div className="flex flex-wrap items-start gap-2">
                <div className="min-w-0 flex-1">
                  <h2 className="truncate text-lead font-semibold text-ink">
                    {detail.name || detail.id}
                  </h2>
                  <p className="mt-0.5 font-mono text-meta text-ink-mute">{detail.id}</p>
                </div>
                <Chip tone={batchStatusTone(detail.status)}>
                  {BATCH_STATUS_LABEL[detail.status] ?? detail.status}
                </Chip>
                <Button
                  size="sm"
                  icon={<RefreshCw size={12} />}
                  onClick={() => {
                    void batchesQ.refetch();
                    void detailQ.refetch();
                  }}
                >
                  刷新
                </Button>
              </div>

              <div className="mt-2.5 flex flex-wrap items-center gap-x-3 gap-y-1 text-meta text-ink-soft">
                <span>
                  商品 <span className="font-medium text-ink">{productName}</span>
                </span>
                <span>
                  统计区间 <span className="font-medium text-ink">{periodText}</span>
                </span>
                <span>
                  规则 <span className="font-medium text-ink">{templateName}</span>
                </span>
                <span className="text-ink-mute">创建 {formatDateTime(detail.createdAt)}</span>
                {detail.updatedAt && (
                  <span className="text-ink-mute">更新 {formatDateTime(detail.updatedAt)}</span>
                )}
              </div>

              <div className="mt-3">
                <div className="flex items-center justify-between text-meta text-ink-mute">
                  <span>完成率</span>
                  <span className="font-mono tabular-nums">
                    {done}/{total} · {completion}%
                  </span>
                </div>
                <div className="mt-1 h-1.5 w-full overflow-hidden rounded-pill bg-panel-soft">
                  <div
                    className="h-full rounded-pill bg-ok transition-[width]"
                    style={{ width: Math.max(done > 0 ? 2 : 0, completion) + '%' }}
                  />
                </div>
              </div>

              <div className="mt-3 grid grid-cols-3 gap-2 sm:grid-cols-6">
                {STAGE_STATS.map((stat) => (
                  <div
                    key={stat.key}
                    className="rounded-lg border border-line-soft bg-panel-soft/40 px-2 py-1.5"
                  >
                    <p className="text-meta text-ink-mute">{stat.label}</p>
                    <p className="font-mono text-lead font-semibold tabular-nums text-ink">
                      {summary[stat.key] ?? 0}
                    </p>
                  </div>
                ))}
              </div>

              {failed > 0 && (
                <p className="mt-3 rounded-md border border-danger-line bg-danger-soft px-2.5 py-1.5 text-meta leading-relaxed text-danger">
                  有 {failed} 条失败 / 异常，请在浏览器插件「我的批次」里重试，或按错误原因处理后重新导入。
                </p>
              )}
              {pending > 0 && detail.status !== 'completed' && (
                <p className="mt-2 text-meta text-ink-mute">
                  有 {pending} 条等待插件领取 / 解析，请在浏览器插件「我的批次」里开始或继续。
                </p>
              )}
            </Panel>

            <Panel className="overflow-hidden p-0">
              <div className="flex flex-wrap items-center gap-2 border-b border-line bg-panel-soft/60 px-4 py-2.5">
                <span className="text-meta text-ink-mute">
                  当前显示 {detail.items.length} 条 / 共 {total} 条
                </span>
                <TextInput
                  aria-label="搜索批次条目"
                  value={itemQ}
                  placeholder="搜索标题 / 视频编号"
                  onChange={(e) => setItemQ(e.target.value)}
                  className="ml-auto w-56"
                />
                <Select
                  aria-label="按批次条目状态筛选"
                  value={stateFilter}
                  options={STATE_OPTIONS}
                  onChange={(e) => setStateFilter(e.target.value)}
                  className="w-32"
                />
              </div>
              {detail.items.length === 0 ? (
                <EmptyState
                  icon={<ListChecks size={24} />}
                  title="没有符合条件的条目"
                  description="调整状态筛选或搜索关键字再试。"
                />
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full min-w-[680px] border-collapse text-left">
                    <thead>
                      <tr className="border-b border-line-soft text-meta text-ink-mute">
                        <th className="px-3 py-2 font-medium">表行</th>
                        <th className="px-3 py-2 font-medium">视频 / 编号</th>
                        <th className="px-3 py-2 font-medium">状态</th>
                        <th className="px-3 py-2 font-medium">进度与原因</th>
                        <th className="px-3 py-2 font-medium">操作</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-line-soft">
                      {detail.items.map((item) => (
                        <tr key={item.videoId} className="align-top">
                          <td className="whitespace-nowrap px-3 py-2.5 text-meta text-ink-mute">
                            {item.sourceRow > 0
                              ? (item.sourceSheet ? item.sourceSheet + ' ' : '') +
                                '第 ' +
                                item.sourceRow +
                                ' 行'
                              : '—'}
                          </td>
                          <td className="max-w-[260px] px-3 py-2.5">
                            <p className="truncate text-xs font-medium text-ink" title={item.title}>
                              {item.title || item.videoId}
                            </p>
                            <p className="mt-0.5 font-mono text-meta text-ink-mute">
                              {item.videoId}
                            </p>
                          </td>
                          <td className="whitespace-nowrap px-3 py-2.5">
                            <Chip tone={stageTone(item.stage)}>
                              {STAGE_LABEL[item.stage ?? 'pending'] ?? item.stage}
                            </Chip>
                          </td>
                          <td className="max-w-[260px] px-3 py-2.5 text-meta leading-relaxed text-ink-soft">
                            {itemProgressText(item)}
                          </td>
                          <td className="whitespace-nowrap px-3 py-2.5">
                            {item.itemId ? (
                              <Button
                                size="sm"
                                variant="ghost"
                                onClick={() =>
                                  navigate(
                                    '/teardown/items/' +
                                      encodeURIComponent(item.itemId) +
                                      (item.reportId
                                        ? '?report=' + encodeURIComponent(item.reportId)
                                        : ''),
                                  )
                                }
                              >
                                {item.reportId ? '查看报告' : '查看视频'}
                              </Button>
                            ) : (
                              <span className="text-meta text-ink-mute">—</span>
                            )}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </Panel>
          </>
        )}
      </div>
    </div>
  );
}

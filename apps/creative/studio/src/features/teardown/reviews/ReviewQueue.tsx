import { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { ClipboardCheck } from 'lucide-react';
import {
  Chip,
  EmptyState,
  ErrorState,
  Pager,
  Panel,
  PanelHeader,
  Skeleton,
  Tabs,
} from '@/shared/ui';
import { useReviewOrders } from '@app/entities/teardown/api/teardown.queries';
import { formatDateTime } from '@app/entities/teardown/model/format';
import { formatWait, reviewStatusMeta } from './meta';

type QueueFilter = 'all' | 'pending' | 'recheck';

const PAGE_SIZE = 30;

export function ReviewQueue({ selectedId }: { selectedId?: string }) {
  const navigate = useNavigate();
  const [filter, setFilter] = useState<QueueFilter>('all');
  const [page, setPage] = useState(1);
  const q = useReviewOrders({
    only: filter,
    scriptId: '',
    versionId: '',
    page,
    pageSize: PAGE_SIZE,
  });
  const items = q.data?.items ?? [];
  const counts = q.data?.counts;
  const total = q.data?.total ?? 0;
  const totalPages = Math.max(1, Math.ceil(total / PAGE_SIZE));
  const tabs = [
    { value: 'all', label: `全部 ${counts?.total ?? 0}` },
    { value: 'pending', label: `待审 ${counts?.pending ?? 0}` },
    { value: 'recheck', label: `复审 ${counts?.recheck ?? 0}` },
  ];

  return (
    <Panel>
      <PanelHeader title="审稿队列" meta={`${counts?.total ?? 0} 条`} />
      <Tabs
        items={tabs}
        value={filter}
        onChange={(value) => {
          setFilter(value as QueueFilter);
          setPage(1);
        }}
      />
      <div className="mt-3">
        {q.isLoading ? (
          <div className="flex flex-col gap-2">
            <Skeleton className="h-20 w-full" />
            <Skeleton className="h-20 w-full" />
            <Skeleton className="h-20 w-full" />
          </div>
        ) : q.isError ? (
          <ErrorState title="审稿队列加载失败" error={q.error} onRetry={() => void q.refetch()} />
        ) : items.length === 0 ? (
          <EmptyState
            icon={<ClipboardCheck size={22} />}
            title={filter === 'all' ? '还没有审稿单' : '这个状态下没有审稿单'}
            description="卡审送审单通过后，会自动为那个版本生成审稿单。"
          />
        ) : (
          <ul className="flex flex-col gap-2">
            {items.map((item) => {
              const status = reviewStatusMeta(item.status);
              const selected = item.id === selectedId;
              return (
                <li key={item.id}>
                  <button
                    type="button"
                    aria-label={`${item.code} ${item.scriptTitle ?? ''}`}
                    onClick={() => navigate(`/teardown/reviews/${encodeURIComponent(item.id)}`)}
                    className={`w-full rounded-md border px-3 py-2.5 text-left transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/70 ${
                      selected
                        ? 'border-primary-line bg-primary-soft/40'
                        : 'border-line-soft bg-panel-soft/30 hover:bg-panel-soft/60'
                    }`}
                  >
                    <span className="flex flex-wrap items-center gap-1.5">
                      <span className="font-mono text-meta text-ink-mute">{item.code}</span>
                      <Chip tone={status.tone}>{status.label}</Chip>
                      <span className="ml-auto text-meta text-ink-mute">
                        第 {item.roundNo ?? 1} 轮
                      </span>
                    </span>
                    <span className="mt-1 block text-xs font-medium text-ink">
                      {item.scriptTitle || '未命名脚本'} · v{item.versionNo ?? 0}
                    </span>
                    <span className="mt-1 flex flex-wrap items-center gap-x-2 gap-y-0.5 text-meta text-ink-mute">
                      {item.frameworkCode && (
                        <span className="font-mono text-ink-soft">{item.frameworkCode}</span>
                      )}
                      {item.submittedByName && <span>{item.submittedByName}</span>}
                      {item.qCode && <span className="text-ok-deep">{item.qCode} ✓</span>}
                      <span>{formatWait(item.submittedAt)}</span>
                    </span>
                    <span className="mt-1 block text-meta text-ink-mute">
                      {item.assigneeName
                        ? `审稿人：${item.assigneeName}`
                        : '未认领'}
                      {item.submittedAt ? ` · ${formatDateTime(item.submittedAt)} 提交` : ''}
                    </span>
                  </button>
                </li>
              );
            })}
          </ul>
        )}
        {totalPages > 1 && (
          <div className="mt-3">
            <Pager page={page} totalPages={totalPages} busy={q.isFetching} onChange={setPage} />
          </div>
        )}
      </div>
    </Panel>
  );
}

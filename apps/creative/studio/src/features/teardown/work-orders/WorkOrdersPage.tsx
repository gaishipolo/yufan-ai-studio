import { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { ClipboardList, Plus } from 'lucide-react';
import {
  Button,
  Chip,
  EmptyState,
  ErrorState,
  PageHeader,
  Pager,
  Panel,
  Select,
  Skeleton,
} from '@/shared/ui';
import { useCan } from '@/shared/access';
import { useWorkOrders } from '@app/entities/teardown/api/teardown.queries';
import { formatDateTime } from '@app/entities/teardown/model/format';
import { TeardownShell } from '@app/features/teardown/ui/TeardownShell';
import { CreateWorkOrderModal } from '@app/features/teardown/work-orders/CreateWorkOrderModal';
import {
  WORK_ORDER_FILTER_OPTIONS,
  progressText,
  workOrderStatusMeta,
} from '@app/features/teardown/work-orders/meta';

const PAGE_SIZE = 20;

export default function WorkOrdersPage() {
  const navigate = useNavigate();
  const canProduce = useCan('teardown:produce');
  const [status, setStatus] = useState('all');
  const [page, setPage] = useState(1);
  const [createOpen, setCreateOpen] = useState(false);
  const q = useWorkOrders({ status, page, pageSize: PAGE_SIZE });
  const items = q.data?.items ?? [];
  const total = q.data?.total ?? 0;
  const totalPages = Math.max(1, Math.ceil(total / PAGE_SIZE));

  const openCreate = () => {
    if (!canProduce) return;
    setCreateOpen(true);
  };

  return (
    <TeardownShell>
      <PageHeader
        title="制作单"
        actions={
          <Button
            size="sm"
            variant="primary"
            icon={<Plus size={13} />}
            disabled={!canProduce}
            title={!canProduce ? '需要制作单编辑权限（teardown:produce）' : undefined}
            onClick={openCreate}
          >
            新建制作单
          </Button>
        }
      />

      <div className="mt-4 flex flex-wrap items-center gap-2">
        <Select
          aria-label="状态筛选"
          value={status}
          options={WORK_ORDER_FILTER_OPTIONS}
          onChange={(e) => {
            setStatus(e.target.value);
            setPage(1);
          }}
          className="w-36"
        />
      </div>

      <div className="mt-3">
        {q.isLoading ? (
          <div className="flex flex-col gap-2">
            <Skeleton className="h-16 w-full" />
            <Skeleton className="h-16 w-full" />
            <Skeleton className="h-16 w-full" />
          </div>
        ) : q.isError ? (
          <ErrorState title="制作单加载失败" error={q.error} onRetry={() => void q.refetch()} />
        ) : items.length === 0 ? (
          <EmptyState
            icon={<ClipboardList size={22} />}
            title={status === 'all' ? '还没有制作单' : '这个状态下没有制作单'}
            description="审稿通过后，在制作单页新建制作单并按段派发。"
            action={
              canProduce && status === 'all' ? (
                <Button size="sm" variant="primary" icon={<Plus size={13} />} onClick={openCreate}>
                  新建制作单
                </Button>
              ) : undefined
            }
          />
        ) : (
          <Panel>
            <ul>
              {items.map((item) => {
                const meta = workOrderStatusMeta(item.status);
                return (
                  <li key={item.id} className="border-b border-line-soft last:border-b-0">
                    <button
                      type="button"
                      aria-label={`${item.code} ${item.scriptTitle ?? ''}`}
                      onClick={() => navigate(`/teardown/work-orders/${encodeURIComponent(item.id)}`)}
                      className="flex w-full items-start gap-3 px-1 py-3 text-left transition-colors hover:bg-panel-soft/50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/70"
                    >
                      <span className="min-w-0 flex-1">
                        <span className="flex flex-wrap items-center gap-1.5">
                          <span className="font-mono text-meta text-ink-mute">{item.code}</span>
                          <Chip tone={meta.tone}>{meta.label}</Chip>
                          <span className="text-xs font-medium text-ink">
                            {item.scriptTitle || '未命名脚本'} · v{item.versionNo ?? 0}
                          </span>
                          {item.frameworkCode && (
                            <span className="font-mono text-meta text-ink-soft">
                              {item.frameworkCode}
                            </span>
                          )}
                        </span>
                        <span className="mt-1 flex flex-wrap items-center gap-x-2 gap-y-0.5 text-meta text-ink-mute">
                          <span>{progressText(item.progress)}</span>
                          {item.qCode && <span>{item.qCode} 已过</span>}
                          {item.pCode && <span>{item.pCode} 已通过</span>}
                          {item.ownerName && <span>{item.ownerName}</span>}
                          {item.dueAt && <span>交期 {item.dueAt}</span>}
                          <span>更新 {formatDateTime(item.updatedAt)}</span>
                        </span>
                      </span>
                    </button>
                  </li>
                );
              })}
            </ul>
          </Panel>
        )}
        {totalPages > 1 && (
          <div className="mt-3">
            <Pager page={page} totalPages={totalPages} busy={q.isFetching} onChange={setPage} />
          </div>
        )}
      </div>

      <CreateWorkOrderModal open={createOpen} onClose={() => setCreateOpen(false)} />
    </TeardownShell>
  );
}

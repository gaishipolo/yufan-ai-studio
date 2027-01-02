import { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { Film, Plus } from 'lucide-react';
import {
  Button,
  Chip,
  EmptyState,
  ErrorState,
  PageHeader,
  Pager,
  Panel,
  Skeleton,
} from '@/shared/ui';
import { useCan } from '@/shared/access';
import { useDeliverables } from '@app/entities/teardown/api/teardown.queries';
import { formatDateTime } from '@app/entities/teardown/model/format';
import { TeardownShell } from '@app/features/teardown/ui/TeardownShell';
import { CreateDeliverableModal } from '@app/features/teardown/deliverables/CreateDeliverableModal';
import {
  actualMethodMeta,
  formatDuration,
} from '@app/features/teardown/deliverables/meta';

const PAGE_SIZE = 20;

export default function DeliverablesPage() {
  const navigate = useNavigate();
  const canProduce = useCan('teardown:produce');
  const [page, setPage] = useState(1);
  const [createOpen, setCreateOpen] = useState(false);
  const q = useDeliverables({ workOrderId: '', scriptId: '', page, pageSize: PAGE_SIZE });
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
        title="成片"
        actions={
          <Button
            size="sm"
            variant="primary"
            icon={<Plus size={13} />}
            disabled={!canProduce}
            title={!canProduce ? '需要成片回填权限（teardown:produce）' : undefined}
            onClick={openCreate}
          >
            回填成片
          </Button>
        }
      />

      <div className="mt-4">
        {q.isLoading ? (
          <div className="flex flex-col gap-2">
            <Skeleton className="h-16 w-full" />
            <Skeleton className="h-16 w-full" />
            <Skeleton className="h-16 w-full" />
          </div>
        ) : q.isError ? (
          <ErrorState title="成片加载失败" error={q.error} onRetry={() => void q.refetch()} />
        ) : items.length === 0 ? (
          <EmptyState
            icon={<Film size={22} />}
            title="还没有成片"
            description="制作单派发完成后，回填第一条成片。"
            action={
              canProduce ? (
                <Button size="sm" variant="primary" icon={<Plus size={13} />} onClick={openCreate}>
                  回填成片
                </Button>
              ) : undefined
            }
          />
        ) : (
          <Panel>
            <ul>
              {items.map((item) => {
                const method = actualMethodMeta(item.actualMethod);
                return (
                  <li key={item.id} className="border-b border-line-soft last:border-b-0">
                    <button
                      type="button"
                      aria-label={`${item.code} ${item.scriptTitle ?? ''}`}
                      onClick={() =>
                        navigate(`/teardown/deliverables/${encodeURIComponent(item.id)}`)
                      }
                      className="flex w-full items-start gap-3 px-1 py-3 text-left transition-colors hover:bg-panel-soft/50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/70"
                    >
                      <span className="min-w-0 flex-1">
                        <span className="flex flex-wrap items-center gap-1.5">
                          <span className="font-mono text-meta text-ink-mute">{item.code}</span>
                          <Chip tone={method.tone}>{method.label}</Chip>
                          <span className="text-xs font-medium text-ink">
                            {item.scriptTitle || '未命名脚本'} · v{item.versionNo ?? 0}
                          </span>
                          {item.workOrderCode && (
                            <span className="font-mono text-meta text-ink-soft">
                              {item.workOrderCode}
                            </span>
                          )}
                        </span>
                        <span className="mt-1 flex flex-wrap items-center gap-x-2 gap-y-0.5 text-meta text-ink-mute">
                          {item.durationSec != null && <span>{formatDuration(item.durationSec)}</span>}
                          {item.linkUrl && <span>已填链接</span>}
                          {item.storageKey && <span>已传文件{item.fileName ? ` ${item.fileName}` : ''}</span>}
                          {item.deliveredByName && <span>{item.deliveredByName} 回填</span>}
                          {item.deliveredAt && <span>{formatDateTime(item.deliveredAt)}</span>}
                        </span>
                        {item.note && (
                          <span className="mt-1 block break-words text-meta text-ink-soft">
                            {item.note}
                          </span>
                        )}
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

      {createOpen && <CreateDeliverableModal onClose={() => setCreateOpen(false)} />}
    </TeardownShell>
  );
}

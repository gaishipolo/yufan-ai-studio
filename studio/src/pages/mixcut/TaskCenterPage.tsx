import { useMemo } from 'react';
import { useNavigate, useSearchParams } from 'react-router-dom';
import { Check, ListChecks, Plus, RefreshCw } from 'lucide-react';
import {
  useMixcutOrders,
  useMixcutReviewers,
} from '@/entities/mixcut/api/mixcut.queries';
import { useCan, useSubject } from '@/shared/access/use-access';
import { MixcutOrderCard } from '@/features/mixcut/ui/MixcutOrderCard';
import { MixcutSidebar } from '@/features/mixcut/ui/MixcutSidebar';
import { OrderDetailPanel } from '@/features/mixcut/ui/OrderDetailPanel';
import { ORDER_STATUS_OPTIONS } from '@/features/mixcut/model/status';
import { Button, EmptyState, PageHeader, Pager } from '@/shared/ui';

const PAGE_SIZE = 12;

export default function MixcutTaskCenterPage() {
  const [params, setParams] = useSearchParams();
  const status = params.get('status') ?? '';
  const mine = params.get('mine') === '1';
  const page = Math.max(1, Number(params.get('page') ?? 1) || 1);
  const orderId = params.get('order');
  const navigate = useNavigate();
  const canReview = useCan('mixcut:review');
  const canCreateOrder = useCan('mixcut:order:create');
  const subject = useSubject();
  const reviewers = useMixcutReviewers(canCreateOrder);
  const list = useMixcutOrders({
    status: status || undefined,
    mine,
    page,
    pageSize: PAGE_SIZE,
  });
  const items = list.data?.items ?? [];
  const total = list.data?.total ?? 0;
  const totalPages = Math.ceil(total / PAGE_SIZE);

  const reviewerName = useMemo(
    () => new Map((reviewers.data ?? []).map((reviewer) => [reviewer.id, reviewer.name])),
    [reviewers.data],
  );
  const sidebarItems = useMemo(
    () => ORDER_STATUS_OPTIONS.map((option) => ({ value: option.value, label: option.label })),
    [],
  );

  const update = (key: string, value: string) => {
    const next = new URLSearchParams(params);
    if (value) next.set(key, value);
    else next.delete(key);
    if (key !== 'page') next.delete('page');
    setParams(next, { replace: true });
  };

  if (orderId) {
    return (
      <OrderDetailPanel
        orderId={orderId}
        onBack={() => {
          const next = new URLSearchParams(params);
          next.delete('order');
          setParams(next, { replace: true });
        }}
      />
    );
  }

  return (
    <div className="flex flex-col gap-4">
      <PageHeader title="任务中心" meta={`${total} 张工单`} />

      <div className="flex flex-col gap-4 xl:grid xl:grid-cols-[190px_minmax(0,1fr)] xl:items-start">
        <MixcutSidebar
          title="工单状态"
          items={sidebarItems}
          value={status}
          onChange={(value) => update('status', value)}
          footer={
            <button
              type="button"
              aria-pressed={mine}
              onClick={() => update('mine', mine ? '' : '1')}
              className={
                mine
                  ? 'flex w-full items-center justify-between gap-2 rounded-md bg-panel-soft px-2 py-1.5 text-xs font-semibold text-ink'
                  : 'flex w-full items-center justify-between gap-2 rounded-md px-2 py-1.5 text-xs text-ink-soft hover:bg-panel-soft hover:text-ink'
              }
            >
              <span>只看我的</span>
              {mine && <Check size={12} />}
            </button>
          }
        />

        <div className="flex min-w-0 flex-col gap-3">
          <div className="flex flex-wrap items-center gap-2">
            <label className="flex items-center gap-1.5 text-meta text-ink-mute">
              <input type="checkbox" disabled />
              自动补齐（后续）
            </label>
            <label className="flex items-center gap-1.5 text-meta text-ink-mute">
              <input type="checkbox" disabled />
              显示内部测试（后续）
            </label>
            <div className="ml-auto flex gap-1.5">
              <Button
                size="sm"
                icon={<RefreshCw size={13} />}
                loading={list.isFetching}
                onClick={() => void list.refetch()}
              >
                刷新
              </Button>
              <Button
                size="sm"
                variant="primary"
                icon={<Plus size={13} />}
                onClick={() => navigate('/mixcut/create')}
              >
                新建工单
              </Button>
            </div>
          </div>

          {list.isLoading ? (
            <div className="grid gap-3 md:grid-cols-2 2xl:grid-cols-3">
              {Array.from({ length: 6 }, (_, index) => (
                <div key={index} className="h-56 animate-pulse rounded-panel bg-panel-soft" />
              ))}
            </div>
          ) : items.length === 0 ? (
            <EmptyState
              icon={<ListChecks size={28} />}
              title="没有符合条件的工单"
              description="换个筛选，或去创建工单。"
            />
          ) : (
            <div className="grid gap-3 md:grid-cols-2 2xl:grid-cols-3">
              {items.map((order) => {
                const cuts = order.cuts ?? [];
                const approved = cuts.filter((cut) => cut.status === 'approved');
                const pending = cuts.filter((cut) => cut.status === 'pending_review').length;
                const firstAsset = approved.find(
                  (cut) => cut.render?.libraryAssetId,
                )?.render?.libraryAssetId;
                return (
                  <MixcutOrderCard
                    key={order.id}
                    order={order}
                    ownerLabel={order.ownerId === subject?.id ? '我' : '—'}
                    reviewerLabel={reviewerName.get(order.reviewerId) ?? '—'}
                    onOpen={() => update('order', order.id)}
                    actions={
                      <>
                        <Button size="sm" variant="ghost" disabled title="后续支持">
                          改名
                        </Button>
                        <Button size="sm" variant="ghost" disabled title="后续支持">
                          日志
                        </Button>
                        {pending > 0 && canReview && (
                          <Button
                            size="sm"
                            onClick={() => navigate(`/mixcut/review?order=${order.id}`)}
                          >
                            去审片
                          </Button>
                        )}
                        {firstAsset && (
                          <Button
                            size="sm"
                            variant="primary"
                            onClick={() => navigate(`/library?asset=${firstAsset}`)}
                          >
                            看成片（{approved.length} 条）
                          </Button>
                        )}
                      </>
                    }
                  />
                );
              })}
            </div>
          )}

          {totalPages > 1 && (
            <Pager
              page={page}
              totalPages={totalPages}
              busy={list.isFetching}
              onChange={(next) => update('page', String(next))}
            />
          )}
        </div>
      </div>
    </div>
  );
}
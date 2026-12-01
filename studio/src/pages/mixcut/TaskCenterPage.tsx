import { useSearchParams } from 'react-router-dom';
import { ListChecks } from 'lucide-react';
import { useMixcutOrders } from '@/entities/mixcut/api/mixcut.queries';
import { OrderDetailPanel } from '@/features/mixcut/ui/OrderDetailPanel';
import { ORDER_STATUS_OPTIONS, orderStatusLabel } from '@/features/mixcut/model/status';
import { formatDateTime } from '@/shared/lib/format';
import { Button, Chip, EmptyState, PageHeader, Pager, Panel, Tabs } from '@/shared/ui';

const PAGE_SIZE = 12;

export default function MixcutTaskCenterPage() {
  const [params, setParams] = useSearchParams();
  const status = params.get('status') ?? '';
  const mine = params.get('mine') === '1';
  const page = Math.max(1, Number(params.get('page') ?? 1) || 1);
  const orderId = params.get('order');
  const list = useMixcutOrders({
    status: status || undefined,
    mine,
    page,
    pageSize: PAGE_SIZE,
  });
  const items = list.data?.items ?? [];
  const total = list.data?.total ?? 0;
  const totalPages = Math.ceil(total / PAGE_SIZE);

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
      <PageHeader
        title="任务中心"
        meta={`${total} 张工单`}
        actions={
          <Button
            variant={mine ? 'primary' : 'secondary'}
            onClick={() => update('mine', mine ? '' : '1')}
          >
            只看我的
          </Button>
        }
      />

      <Tabs
        items={ORDER_STATUS_OPTIONS.map((option) => ({
          value: option.value,
          label: option.label,
        }))}
        value={status}
        onChange={(value) => update('status', value)}
      />

      {list.isLoading ? (
        <div className="grid gap-3 xl:grid-cols-2">
          {Array.from({ length: 4 }, (_, index) => (
            <div key={index} className="h-28 animate-pulse rounded-panel bg-panel-soft" />
          ))}
        </div>
      ) : items.length === 0 ? (
        <EmptyState
          icon={<ListChecks size={28} />}
          title="没有符合条件的工单"
          description="换个筛选，或去创建工单。"
        />
      ) : (
        <div className="grid gap-3 xl:grid-cols-2">
          {items.map((order) => (
            <button
              key={order.id}
              type="button"
              onClick={() => update('order', order.id)}
              className="text-left"
            >
              <Panel className="flex h-full flex-col gap-2 hover:border-ink-soft">
                <div className="flex items-start justify-between gap-2">
                  <div className="min-w-0">
                    <h3 className="truncate text-sm font-semibold text-ink">{order.title}</h3>
                    <p className="mt-0.5 text-meta text-ink-mute">
                      {order.cuts?.length ?? 0} 条 · {formatDateTime(order.createdAt)}
                    </p>
                  </div>
                  <Chip tone={order.status === 'failed' ? 'danger' : 'primary'}>
                    {orderStatusLabel(order.status)}
                  </Chip>
                </div>
                <p className="text-meta text-ink-mute">
                  已通过 {(order.cuts ?? []).filter((cut) => cut.status === 'approved').length}
                  {' · '}
                  待审 {(order.cuts ?? []).filter((cut) => cut.status === 'pending_review').length}
                </p>
                <div className="mt-auto flex items-center justify-between text-meta text-ink-mute">
                  <span>{order.error || '点击查看每条成片与操作'}</span>
                  <span>查看详情 →</span>
                </div>
              </Panel>
            </button>
          ))}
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
  );
}
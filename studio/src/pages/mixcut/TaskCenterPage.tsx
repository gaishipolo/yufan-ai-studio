import { useNavigate } from 'react-router-dom';
import { ListChecks } from 'lucide-react';
import { useMixcutOrders } from '@/entities/mixcut/api/mixcut.queries';
import { Button, Chip, EmptyState, PageHeader } from '@/shared/ui';

const STATUS_LABEL: Record<string, string> = {
  draft: '草稿',
  rendering: '生成中',
  pending_review: '待审',
  completed: '已完成',
  failed: '失败',
  discarded: '已废弃',
};

export default function MixcutTaskCenterPage() {
  const orders = useMixcutOrders();
  const navigate = useNavigate();
  const items = orders.data ?? [];

  return (
    <div className="flex flex-col gap-4">
      <PageHeader title="任务中心" meta={`${items.length} 张工单`} />

      {items.length === 0 ? (
        <EmptyState
          icon={<ListChecks size={28} />}
          title="还没有混剪工单"
          description="从创建工单选一个框架，预估能出几条后提交。"
          action={
            <Button variant="primary" onClick={() => navigate('/mixcut/create')}>
              去创建工单
            </Button>
          }
        />
      ) : (
        <div className="grid gap-3 xl:grid-cols-2">
          {items.map((order) => (
            <div
              key={order.id}
              className="flex flex-col gap-2 rounded-panel border border-line bg-panel p-3"
            >
              <div className="flex items-start justify-between gap-2">
                <div className="min-w-0">
                  <h3 className="truncate text-sm font-semibold text-ink">{order.title}</h3>
                  <p className="mt-0.5 text-meta text-ink-mute">
                    {order.cutCount} 条 · {new Date(order.createdAt).toLocaleString()}
                  </p>
                </div>
                <Chip tone={order.status === 'draft' ? 'default' : 'primary'}>
                  {STATUS_LABEL[order.status] ?? order.status}
                </Chip>
              </div>

              <div className="flex flex-col gap-1.5">
                {(order.cuts ?? []).map((cut) => (
                  <div
                    key={cut.id}
                    className="rounded-md border border-line-soft bg-panel-soft px-2.5 py-1.5"
                  >
                    <div className="flex items-center justify-between text-xs">
                      <span className="font-semibold text-ink">第 {cut.index + 1} 条</span>
                      <span className="text-meta text-ink-mute">
                        {STATUS_LABEL[cut.status] ?? cut.status}
                      </span>
                    </div>
                    <p className="mt-0.5 truncate text-meta text-ink-mute">
                      {(cut.picks ?? []).map((pick) => pick.name).join(' / ') || '尚未选材'}
                    </p>
                  </div>
                ))}
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
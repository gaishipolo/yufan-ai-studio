import { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { ListChecks } from 'lucide-react';
import type { MixcutOrderOut, MixcutRenderOut } from '@/shared/api/schema';
import {
  useMixcutOrders,
  useCancelMixcutOrder,
  useMixcutTaxonomy,
  useMixcutRenderVideo,
  useRetryMixcutCut,
  useSubmitMixcutOrder,
} from '@/entities/mixcut/api/mixcut.queries';
import { EditDraftModal } from '@/features/mixcut/ui/EditDraftModal';
import { toast } from '@/shared/lib/toast';
import { Button, Chip, EmptyState, PageHeader } from '@/shared/ui';

const STATUS_LABEL: Record<string, string> = {
  draft: '草稿',
  rendering: '生成中',
  pending_review: '待审',
  completed: '已完成',
  failed: '失败',
  discarded: '已废弃',
};

function RenderVideo({ render }: { render: MixcutRenderOut }) {
  const { url } = useMixcutRenderVideo(render.videoUrl ? render.id : null);
  if (!url) return null;
  return (
    <video
      src={url}
      controls
      playsInline
      className="mt-1.5 aspect-video w-full rounded-md bg-black"
    >
      <track kind="captions" />
    </video>
  );
}

export default function MixcutTaskCenterPage() {
  const orders = useMixcutOrders();
  const submit = useSubmitMixcutOrder();
  const retry = useRetryMixcutCut();
  const cancel = useCancelMixcutOrder();
  const taxonomy = useMixcutTaxonomy();
  const [editing, setEditing] = useState<MixcutOrderOut | null>(null);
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
                <div className="flex items-center gap-1.5">
                  <Chip tone={order.status === 'failed' ? 'danger' : 'primary'}>
                    {STATUS_LABEL[order.status] ?? order.status}
                  </Chip>
                  {order.status === 'draft' && (
                    <Button size="sm" onClick={() => setEditing(order)}>
                      编辑
                    </Button>
                  )}
                  {order.status === 'draft' && (
                    <Button
                      size="sm"
                      variant="ghost"
                      loading={cancel.isPending}
                      onClick={() =>
                        cancel.mutate(order.id, {
                          onSuccess: () => toast('工单已取消'),
                          onError: (error) =>
                            toast(error instanceof Error ? error.message : '取消失败'),
                        })
                      }
                    >
                      取消
                    </Button>
                  )}
                  {order.status === 'rendering' && (
                    <Button
                      size="sm"
                      variant="ghost"
                      loading={cancel.isPending}
                      onClick={() =>
                        cancel.mutate(order.id, {
                          onSuccess: () => toast('工单已取消'),
                          onError: (error) =>
                            toast(error instanceof Error ? error.message : '取消失败'),
                        })
                      }
                    >
                      取消
                    </Button>
                  )}
                  {order.status === 'draft' && (
                    <Button
                      size="sm"
                      variant="primary"
                      loading={submit.isPending}
                      onClick={() =>
                        submit.mutate(order.id, {
                          onSuccess: () => toast('已提交生成'),
                          onError: (error) =>
                            toast(error instanceof Error ? error.message : '提交失败'),
                        })
                      }
                    >
                      开始生成
                    </Button>
                  )}
                </div>
              </div>

              <div className="flex flex-col gap-1.5">
                {(order.cuts ?? []).map((cut) => (
                  <div
                    key={cut.id}
                    className="rounded-md border border-line-soft bg-panel-soft px-2.5 py-1.5"
                  >
                    <div className="flex items-center justify-between text-xs">
                      <span className="font-semibold text-ink">第 {cut.index + 1} 条</span>
                      <div className="flex items-center gap-1.5">
                        <span className="text-meta text-ink-mute">
                          {STATUS_LABEL[cut.status] ?? cut.status}
                        </span>
                        {cut.status === 'failed' && (
                          <Button
                            size="sm"
                            loading={retry.isPending}
                            onClick={() =>
                              retry.mutate(cut.id, {
                                onSuccess: () => toast('已重新排队'),
                                onError: (error) =>
                                  toast(error instanceof Error ? error.message : '重试失败'),
                              })
                            }
                          >
                            重试
                          </Button>
                        )}
                      </div>
                    </div>
                    <p className="mt-0.5 truncate text-meta text-ink-mute">
                      {(cut.picks ?? []).map((pick) => pick.name).join(' / ') || '尚未选材'}
                    </p>
                    {cut.render && cut.render.status !== 'succeeded' && (
                      <div className="mt-1.5 h-1 overflow-hidden rounded-full bg-line-soft">
                        <div
                          className="h-full bg-primary transition-all"
                          style={{ width: `${Math.max(3, cut.render.progress)}%` }}
                        />
                      </div>
                    )}
                    {cut.render?.status === 'failed' && (
                      <p className="mt-1 text-meta text-danger">{cut.render.error}</p>
                    )}
                    {cut.render?.videoUrl && <RenderVideo render={cut.render} />}
                  </div>
                ))}
              </div>
            </div>
          ))}
        </div>
      )}

      <EditDraftModal
        open={!!editing}
        order={editing}
        categories={taxonomy.data?.categories ?? []}
        tags={taxonomy.data?.tags ?? []}
        onClose={() => setEditing(null)}
      />
    </div>
  );
}
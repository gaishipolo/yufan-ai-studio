import { useState } from 'react';
import { BadgeCheck } from 'lucide-react';
import type { MixcutRenderOut } from '@/shared/api/schema';
import {
  useApproveAllMixcutCuts,
  useMixcutRenderVideo,
  useMixcutReviewOrders,
  useReviewMixcutCut,
} from '@/entities/mixcut/api/mixcut.queries';
import { toast } from '@/shared/lib/toast';
import { Button, Chip, EmptyState, Modal, PageHeader } from '@/shared/ui';

function ReviewVideo({ render }: { render: MixcutRenderOut }) {
  const { url } = useMixcutRenderVideo(render.videoUrl ? render.id : null);
  if (!url) return null;
  return (
    <video src={url} controls playsInline className="aspect-video w-full rounded-md bg-black">
      <track kind="captions" />
    </video>
  );
}

export default function MixcutReviewPage() {
  const orders = useMixcutReviewOrders();
  const review = useReviewMixcutCut();
  const approveAll = useApproveAllMixcutCuts();
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [rejecting, setRejecting] = useState<{ cutId: string; reason: string; action: 'remake' | 'discard' } | null>(null);

  const items = orders.data ?? [];
  const selected = items.find((order) => order.id === selectedId) ?? null;

  return (
    <div className="flex flex-col gap-4">
      <PageHeader
        title="审片"
        meta={`${items.length} 张待审工单`}
        actions={
          selected ? (
            <div className="flex gap-1.5">
              <Button onClick={() => setSelectedId(null)}>返回列表</Button>
              <Button
                variant="primary"
                loading={approveAll.isPending}
                onClick={() =>
                  approveAll.mutate(selected.id, {
                    onSuccess: (result) => {
                      const failed = (result.results ?? []).filter((item) => !item.ok).length;
                      toast(failed ? `通过完成，${failed} 条失败` : '剩余成片已全部通过');
                    },
                    onError: (error) =>
                      toast(error instanceof Error ? error.message : '批量通过失败'),
                  })
                }
              >
                一键全部通过
              </Button>
            </div>
          ) : null
        }
      />

      {!selected ? (
        items.length === 0 ? (
          <EmptyState
            icon={<BadgeCheck size={28} />}
            title="没有待审的成片"
            description="工单渲染完成后，指派给你的成片会在这里等待审核。"
          />
        ) : (
          <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
            {items.map((order) => (
              <button
                key={order.id}
                type="button"
                onClick={() => setSelectedId(order.id)}
                className="flex flex-col gap-2 rounded-panel border border-line bg-panel p-3 text-left hover:border-ink-soft"
              >
                <span className="truncate text-sm font-semibold text-ink">{order.title}</span>
                <span className="text-meta text-ink-mute">
                  {order.cutCount} 条 · {new Date(order.createdAt).toLocaleString()}
                </span>
                <Chip tone="primary">待审</Chip>
              </button>
            ))}
          </div>
        )
      ) : (
        <div className="grid gap-3 xl:grid-cols-2">
          {(selected.cuts ?? []).map((cut) => (
            <div key={cut.id} className="flex flex-col gap-2 rounded-panel border border-line bg-panel p-3">
              <div className="flex items-center justify-between">
                <span className="text-sm font-semibold text-ink">第 {cut.index + 1} 条</span>
                <Chip>{cut.status === 'approved' ? '已通过' : cut.status === 'discarded' ? '已废弃' : '待审'}</Chip>
              </div>
              {cut.render?.videoUrl && <ReviewVideo render={cut.render} />}
              <p className="truncate text-meta text-ink-mute">
                {(cut.picks ?? []).map((pick) => pick.name).join(' / ')}
              </p>
              {cut.status === 'pending_review' && (
                <div className="flex justify-end gap-1.5">
                  <Button
                    size="sm"
                    variant="danger"
                    disabled={review.isPending}
                    onClick={() =>
                      setRejecting({ cutId: cut.id, reason: '', action: 'remake' })
                    }
                  >
                    驳回
                  </Button>
                  <Button
                    size="sm"
                    variant="primary"
                    disabled={review.isPending}
                    onClick={() =>
                      review.mutate(
                        { id: cut.id, body: { decision: 'approve' } },
                        {
                          onSuccess: () => toast('已通过并入库'),
                          onError: (error) =>
                            toast(error instanceof Error ? error.message : '通过失败'),
                        },
                      )
                    }
                  >
                    通过
                  </Button>
                </div>
              )}
            </div>
          ))}
        </div>
      )}

      <Modal
        open={!!rejecting}
        onClose={() => setRejecting(null)}
        title="驳回这条成片"
        width={520}
      >
        <div className="flex flex-col gap-3">
          <label className="flex flex-col gap-1 text-xs text-ink-soft">
            原因
            <textarea
              rows={3}
              maxLength={300}
              value={rejecting?.reason ?? ''}
              onChange={(event) =>
                setRejecting((current) =>
                  current ? { ...current, reason: event.target.value } : current,
                )
              }
              className="rounded-md border border-line bg-panel px-2 py-1.5 text-xs outline-none"
            />
          </label>
          <div className="flex gap-4 text-xs text-ink-soft">
            {(['remake', 'discard'] as const).map((action) => (
              <label key={action} className="flex items-center gap-1.5">
                <input
                  type="radio"
                  name="reject-action"
                  checked={rejecting?.action === action}
                  onChange={() =>
                    setRejecting((current) => (current ? { ...current, action } : current))
                  }
                />
                {action === 'remake' ? '用原配置重做' : '废弃这条'}
              </label>
            ))}
          </div>
          <div className="flex justify-end gap-2">
            <Button onClick={() => setRejecting(null)}>取消</Button>
            <Button
              variant="danger"
              disabled={!rejecting?.reason.trim()}
              loading={review.isPending}
              onClick={() => {
                if (!rejecting) return;
                review.mutate(
                  {
                    id: rejecting.cutId,
                    body: {
                      decision: 'reject',
                      reason: rejecting.reason.trim(),
                      onReject: rejecting.action,
                    },
                  },
                  {
                    onSuccess: () => {
                      toast(rejecting.action === 'remake' ? '已重做排队' : '已废弃');
                      setRejecting(null);
                    },
                    onError: (error) =>
                      toast(error instanceof Error ? error.message : '驳回失败'),
                  },
                );
              }}
            >
              确认驳回
            </Button>
          </div>
        </div>
      </Modal>
    </div>
  );
}
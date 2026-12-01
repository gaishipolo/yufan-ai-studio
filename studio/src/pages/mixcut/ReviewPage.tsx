import { useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { BadgeCheck } from 'lucide-react';
import {
  useApproveAllMixcutCuts,
  useMixcutReviewDetail,
  useMixcutReviewOrders,
  useReviewMixcutCut,
} from '@/entities/mixcut/api/mixcut.queries';
import { cutStatusLabel } from '@/features/mixcut/model/status';
import { RenderVideo } from '@/features/mixcut/ui/RenderVideo';
import { formatDateTime } from '@/shared/lib/format';
import { toast } from '@/shared/lib/toast';
import { Button, Chip, ConfirmDialog, EmptyState, Modal, PageHeader, Panel } from '@/shared/ui';

export default function MixcutReviewPage() {
  const [params, setParams] = useSearchParams();
  const selectedId = params.get('order');
  const orders = useMixcutReviewOrders();
  const detail = useMixcutReviewDetail(selectedId);
  const review = useReviewMixcutCut();
  const approveAll = useApproveAllMixcutCuts();
  const [rejecting, setRejecting] = useState<{
    cutId: string;
    reason: string;
    action: 'remake' | 'discard';
  } | null>(null);
  const [confirmApproveAll, setConfirmApproveAll] = useState(false);

  const items = orders.data ?? [];
  const order = detail.data?.order;
  const cuts = order?.cuts ?? [];

  const select = (id: string | null) => {
    const next = new URLSearchParams(params);
    if (id) next.set('order', id);
    else next.delete('order');
    setParams(next, { replace: true });
  };

  return (
    <div className="flex flex-col gap-4">
      <PageHeader
        title="审片"
        meta={
          order
            ? `已通过 ${detail.data?.approvedCount ?? 0} · 已驳回 ${detail.data?.rejectedCount ?? 0} · 待审 ${detail.data?.pendingCount ?? 0}`
            : `${items.length} 张待审工单`
        }
        actions={
          order ? (
            <div className="flex flex-wrap gap-1.5">
              <Button onClick={() => select(null)}>返回列表</Button>
              {(detail.data?.pendingCount ?? 0) > 0 && (
                <Button variant="primary" onClick={() => setConfirmApproveAll(true)}>
                  一键全部通过
                </Button>
              )}
            </div>
          ) : null
        }
      />

      {!order ? (
        selectedId ? (
          <p className="py-16 text-center text-xs text-ink-mute">审片数据加载中…</p>
        ) : items.length === 0 ? (
          <EmptyState
            icon={<BadgeCheck size={28} />}
            title="没有待审的成片"
            description="工单渲染完成后，指派给你的成片会在这里等待审核。"
          />
        ) : (
          <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
            {items.map((item) => (
              <button
                key={item.id}
                type="button"
                onClick={() => select(item.id)}
                className="text-left"
              >
                <Panel className="flex h-full flex-col gap-2 hover:border-ink-soft">
                  <span className="truncate text-sm font-semibold text-ink">{item.title}</span>
                  <span className="text-meta text-ink-mute">
                    {item.cutCount} 条 · {formatDateTime(item.createdAt)}
                  </span>
                  <Chip>待审</Chip>
                </Panel>
              </button>
            ))}
          </div>
        )
      ) : (
        <div className="grid gap-3 xl:grid-cols-2">
          {cuts.map((cut) => (
            <Panel key={cut.id} className="flex flex-col gap-2">
              <div className="flex items-center justify-between">
                <span className="text-sm font-semibold text-ink">第 {cut.index + 1} 条</span>
                <div className="flex items-center gap-1.5">
                  {cut.render && (
                    <span className="text-meta text-ink-mute">
                      第 {cut.render.attempt} 次生成
                    </span>
                  )}
                  <Chip
                    tone={
                      cut.status === 'discarded' || cut.status === 'failed' ? 'danger' : 'default'
                    }
                  >
                    {cutStatusLabel(cut.status)}
                  </Chip>
                </div>
              </div>
              {cut.status === 'pending_review' && cut.render?.videoUrl && (
                <RenderVideo render={cut.render} />
              )}
              <p className="truncate text-meta text-ink-mute">
                {(cut.picks ?? []).map((pick) => pick.name).join(' / ')}
              </p>
              {cut.status === 'pending_review' && (
                <div className="flex justify-end gap-1.5">
                  <Button size="sm" disabled variant="ghost">
                    编辑成片
                  </Button>
                  <Button
                    size="sm"
                    variant="danger"
                    disabled={review.isPending && review.variables?.id === cut.id}
                    onClick={() => setRejecting({ cutId: cut.id, reason: '', action: 'remake' })}
                  >
                    驳回
                  </Button>
                  <Button
                    size="sm"
                    variant="primary"
                    loading={review.isPending && review.variables?.id === cut.id}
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
            </Panel>
          ))}
        </div>
      )}

      {detail.data && (detail.data.reviews ?? []).length > 0 && (
        <div className="rounded-panel border border-line bg-panel-soft p-3">
          <p className="mb-1.5 text-xs font-semibold text-ink">审核记录</p>
          <ul className="flex flex-col gap-1 text-meta text-ink-mute">
            {(detail.data.reviews ?? []).map((row) => (
              <li key={row.id}>
                {formatDateTime(row.createdAt)} · {row.decision === 'approve' ? '通过' : '驳回'}
                {row.reason ? ` · ${row.reason}` : ''}
              </li>
            ))}
          </ul>
        </div>
      )}

      <Modal
        open={!!rejecting}
        onClose={() => setRejecting(null)}
        title="驳回这条成片"
        width={520}
      >
        <div className="flex flex-col gap-3 p-4.5">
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
              loading={!!rejecting && review.isPending && review.variables?.id === rejecting.cutId}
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

      <ConfirmDialog
        open={confirmApproveAll}
        title="通过这张工单剩余的全部成片？"
        description="通过的成片会立即进入你的素材库并处于可用状态。"
        details={[
          { label: '工单', value: order?.title ?? '' },
          { label: '待审', value: `${detail.data?.pendingCount ?? 0} 条` },
        ]}
        busy={approveAll.isPending}
        onCancel={() => setConfirmApproveAll(false)}
        onConfirm={() => {
          if (!order) return;
          approveAll.mutate(order.id, {
            onSuccess: (result) => {
              const failed = (result.results ?? []).filter((item) => !item.ok).length;
              toast(failed ? `通过完成，${failed} 条失败` : '剩余成片已全部通过');
              setConfirmApproveAll(false);
            },
            onError: (error) => {
              toast(error instanceof Error ? error.message : '批量通过失败');
              setConfirmApproveAll(false);
            },
          });
        }}
      />
    </div>
  );
}
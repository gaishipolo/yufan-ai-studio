import { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { ArrowLeft } from 'lucide-react';
import type { WorkOrderSegmentOut, WorkOrderUpdateIn } from '@/shared/api/schema';
import {
  Button,
  Chip,
  ErrorState,
  Notice,
  Panel,
  PanelHeader,
  Select,
  Skeleton,
  TextInput,
} from '@/shared/ui';
import { useCan } from '@/shared/access';
import { toast } from '@/shared/lib/toast';
import {
  useDeliverables,
  useUpdateWorkOrder,
  useUpdateWorkOrderSegments,
  useWorkOrder,
} from '@app/entities/teardown/api/teardown.queries';
import { LibraryPicker } from '@/entities/library/ui/LibraryPicker';
import { formatDateTime } from '@app/entities/teardown/model/format';
import { TeardownShell } from '@app/features/teardown/ui/TeardownShell';
import { CreateDeliverableModal } from '@app/features/teardown/deliverables/CreateDeliverableModal';
import { actualMethodLabel } from '@app/features/teardown/deliverables/meta';
import {
  SEGMENT_METHOD_OPTIONS,
  SEGMENT_STATUS_OPTIONS,
  WORK_ORDER_STATUS_OPTIONS,
  progressText,
  workOrderStatusMeta,
} from './meta';

export default function WorkOrderDetailPage({ workOrderId }: { workOrderId: string }) {
  const q = useWorkOrder(workOrderId);
  if (q.isLoading) {
    return (
      <TeardownShell>
        <div className="flex flex-col gap-3">
          <Skeleton className="h-10 w-64" />
          <Skeleton className="h-32 w-full" />
          <Skeleton className="h-64 w-full" />
        </div>
      </TeardownShell>
    );
  }
  if (q.isError) {
    return (
      <TeardownShell>
        <ErrorState title="制作单加载失败" error={q.error} onRetry={() => void q.refetch()} />
      </TeardownShell>
    );
  }
  if (!q.data) return null;
  return (
    <TeardownShell>
      <WorkOrderDetailBody key={q.data.id} data={q.data} />
    </TeardownShell>
  );
}

function WorkOrderDetailBody({
  data,
}: {
  data: NonNullable<ReturnType<typeof useWorkOrder>['data']>;
}) {
  const navigate = useNavigate();
  const canProduce = useCan('teardown:produce');
  const updateOrder = useUpdateWorkOrder();
  const updateSegments = useUpdateWorkOrderSegments();
  const [orderStatus, setOrderStatus] = useState<NonNullable<WorkOrderUpdateIn['status']>>(
    (data.status ?? 'pending_dispatch') as NonNullable<WorkOrderUpdateIn['status']>,
  );
  const [dueAt, setDueAt] = useState(data.dueAt ?? '');
  const [note, setNote] = useState(data.note ?? '');
  const [orderError, setOrderError] = useState('');
  const [segments, setSegments] = useState<WorkOrderSegmentOut[]>(
    () => (data.segments ?? []).map((item) => ({ ...item })),
  );
  const [assetNames, setAssetNames] = useState<Record<string, string>>({});
  const [pickingSegmentId, setPickingSegmentId] = useState<string | null>(null);
  const [createDeliverableOpen, setCreateDeliverableOpen] = useState(false);
  const deliverablesQ = useDeliverables({
    workOrderId: data.id,
    scriptId: '',
    page: 1,
    pageSize: 20,
  });
  const deliverables = deliverablesQ.data?.items ?? [];
  const statusMeta = workOrderStatusMeta(orderStatus);
  const canEdit = canProduce && data.status !== 'cancelled';
  const pickingSegment = segments.find((item) => item.id === pickingSegmentId);

  const patchSegment = (id: string, patch: Partial<WorkOrderSegmentOut>) => {
    setSegments((prev) =>
      prev.map((item) => {
        if (item.id !== id) return item;
        const next = { ...item, ...patch };
        if (next.method !== 'existing') {
          next.libraryAssetId = '';
        }
        return next;
      }),
    );
  };

  const saveOrder = async () => {
    if (!canEdit) return;
    setOrderError('');
    try {
      await updateOrder.mutateAsync({
        id: data.id,
        body: { status: orderStatus, dueAt, note: note.trim() },
      });
      toast('已保存制作单', 'success');
    } catch (e) {
      const message = e instanceof Error ? e.message : '保存制作单失败';
      setOrderError(message);
      toast(message, 'error');
    }
  };

  const saveSegments = async () => {
    if (!canEdit) return;
    try {
      await updateSegments.mutateAsync({
        id: data.id,
        body: {
          segments: segments.map((item) => ({
            id: item.id,
            method: (item.method ?? '') as '' | 'aigc' | 'live' | 'edit' | 'existing',
            assigneeId: item.assigneeId ?? '',
            dueAt: item.dueAt ?? '',
            status: (item.status ?? 'pending') as
              | 'pending'
              | 'in_progress'
              | 'delivered'
              | 'accepted',
            libraryAssetId: item.libraryAssetId ?? '',
            note: item.note ?? '',
          })),
        },
      });
      toast('已保存段位派发', 'success');
    } catch (e) {
      toast(e instanceof Error ? e.message : '保存段位派发失败', 'error');
    }
  };

  return (
    <div className="flex flex-col gap-3">
      <div className="flex flex-wrap items-center gap-2">
        <Button
          size="sm"
          variant="ghost"
          icon={<ArrowLeft size={13} />}
          onClick={() => navigate('/teardown/work-orders')}
        >
          返回列表
        </Button>
        <div className="min-w-0 flex-1">
          <h1 className="text-h1 font-serif font-light leading-[1.12] tracking-[-.01em] text-ink">
            {data.scriptTitle || '未命名脚本'} · v{data.versionNo ?? 0}
          </h1>
          <div className="mt-1.5 flex flex-wrap items-center gap-1.5 text-meta text-ink-mute">
            <span className="font-mono">{data.code}</span>
            <Chip tone={statusMeta.tone}>{statusMeta.label}</Chip>
            {data.ownerName && <span>下单：{data.ownerName}</span>}
            {data.qCode && <Chip tone="ok">{data.qCode} 已过</Chip>}
            {data.pCode && <Chip tone="ok">{data.pCode} 已通过</Chip>}
            {data.frameworkCode && (
              <span className="font-mono text-ink-soft">{data.frameworkCode}</span>
            )}
            <span>{progressText(data.progress)}</span>
          </div>
        </div>
      </div>

      {!canProduce && (
        <Notice tone="info">只读：当前账号没有制作单编辑权限（teardown:produce）。</Notice>
      )}
      {data.status === 'cancelled' && (
        <Notice tone="warning">制作单已取消，不能再修改。</Notice>
      )}

      <Panel>
        <PanelHeader title="制作单" meta={data.code} />
        <div className="grid gap-2 sm:grid-cols-3">
          <div>
            <p className="text-meta text-ink-mute">状态</p>
            <Select
              aria-label="制作单状态"
              value={orderStatus}
              disabled={!canEdit}
              options={WORK_ORDER_STATUS_OPTIONS}
              onChange={(e) =>
                setOrderStatus(e.target.value as NonNullable<WorkOrderUpdateIn['status']>)
              }
              className="mt-1"
            />
          </div>
          <div>
            <p className="text-meta text-ink-mute">整单交期</p>
            <TextInput
              aria-label="整单交期"
              type="date"
              value={dueAt}
              disabled={!canEdit}
              onChange={(e) => setDueAt(e.target.value)}
              className="mt-1"
            />
          </div>
          <div>
            <p className="text-meta text-ink-mute">备注</p>
            <TextInput
              aria-label="制作单备注"
              value={note}
              disabled={!canEdit}
              onChange={(e) => setNote(e.target.value)}
              maxLength={500}
              className="mt-1"
            />
          </div>
        </div>
        {orderError && (
          <p role="alert" className="mt-2 text-meta text-danger">
            {orderError}
          </p>
        )}
        {canEdit && (
          <div className="mt-3 flex justify-end">
            <Button
              size="sm"
              variant="secondary"
              loading={updateOrder.isPending}
              onClick={() => void saveOrder()}
            >
              保存制作单
            </Button>
          </div>
        )}
      </Panel>

      <Panel>
        <PanelHeader title="段位派发" meta={`${segments.length} 段`} />
        {segments.length === 0 ? (
          <p className="text-meta text-ink-mute">这张制作单没有段位。</p>
        ) : (
          <div className="flex flex-col gap-3">
            {segments.map((seg) => (
              <article
                key={seg.id}
                className="rounded-md border border-line-soft px-3 py-2.5"
                aria-label={`${seg.segmentKey ?? ''} 段派发`}
              >
                <header className="flex flex-wrap items-center gap-2">
                  <span className="font-mono text-meta text-ink-mute">
                    {seg.segmentKey}
                  </span>
                  <span className="text-xs font-medium text-ink">{seg.title}</span>
                </header>
                <div className="mt-2 grid gap-2 rounded-md bg-panel-soft/40 px-2.5 py-2 text-meta sm:grid-cols-3">
                  <div>
                    <p className="text-ink-mute">口播</p>
                    <p className="mt-0.5 whitespace-pre-wrap break-words leading-relaxed text-ink">
                      {seg.content || '—'}
                    </p>
                  </div>
                  <div>
                    <p className="text-ink-mute">画面</p>
                    <p className="mt-0.5 whitespace-pre-wrap break-words leading-relaxed text-ink-soft">
                      {seg.visual || '—'}
                    </p>
                  </div>
                  <div>
                    <p className="text-ink-mute">字幕</p>
                    <p className="mt-0.5 whitespace-pre-wrap break-words leading-relaxed text-ink-soft">
                      {seg.subtitle || '—'}
                    </p>
                  </div>
                </div>

                <div className="mt-2 grid gap-2 sm:grid-cols-2 lg:grid-cols-5">
                  <div>
                    <p className="text-meta text-ink-mute">做法</p>
                    <Select
                      aria-label={`${seg.segmentKey ?? ''} 段做法`}
                      value={seg.method ?? ''}
                      disabled={!canEdit}
                      options={SEGMENT_METHOD_OPTIONS}
                      onChange={(e) => patchSegment(seg.id, { method: e.target.value })}
                      className="mt-1"
                    />
                  </div>
                  <div>
                    <p className="text-meta text-ink-mute">执行人</p>
                    <TextInput
                      aria-label={`${seg.segmentKey ?? ''} 段执行人`}
                      value={seg.assigneeId ?? ''}
                      disabled={!canEdit}
                      onChange={(e) => patchSegment(seg.id, { assigneeId: e.target.value })}
                      maxLength={80}
                      placeholder="如：阿强"
                      className="mt-1"
                    />
                  </div>
                  <div>
                    <p className="text-meta text-ink-mute">段交期</p>
                    <TextInput
                      aria-label={`${seg.segmentKey ?? ''} 段交期`}
                      type="date"
                      value={seg.dueAt ?? ''}
                      disabled={!canEdit}
                      onChange={(e) => patchSegment(seg.id, { dueAt: e.target.value })}
                      className="mt-1"
                    />
                    {!seg.dueAt && data.dueAt && (
                      <p className="mt-1 text-meta text-ink-mute">沿用整单 {data.dueAt}</p>
                    )}
                  </div>
                  <div>
                    <p className="text-meta text-ink-mute">状态</p>
                    <Select
                      aria-label={`${seg.segmentKey ?? ''} 段状态`}
                      value={seg.status ?? 'pending'}
                      disabled={!canEdit}
                      options={SEGMENT_STATUS_OPTIONS}
                      onChange={(e) => patchSegment(seg.id, { status: e.target.value })}
                      className="mt-1"
                    />
                  </div>
                  <div>
                    <p className="text-meta text-ink-mute">备注</p>
                    <TextInput
                      aria-label={`${seg.segmentKey ?? ''} 段备注`}
                      value={seg.note ?? ''}
                      disabled={!canEdit}
                      onChange={(e) => patchSegment(seg.id, { note: e.target.value })}
                      maxLength={500}
                      className="mt-1"
                    />
                  </div>
                </div>

                {seg.method === 'existing' && (
                  <div className="mt-2 flex flex-wrap items-center gap-2 text-meta text-ink-soft">
                    <span>
                      引用素材：
                      {seg.libraryAssetId
                        ? assetNames[seg.id] ?? seg.libraryAssetId
                        : '未选择'}
                    </span>
                    {canEdit && (
                      <Button size="sm" onClick={() => setPickingSegmentId(seg.id)}>
                        {seg.libraryAssetId ? '更换素材' : '选择已有素材'}
                      </Button>
                    )}
                  </div>
                )}
              </article>
            ))}
          </div>
        )}
        {canEdit && segments.length > 0 && (
          <div className="mt-3 flex justify-end">
            <Button
              size="sm"
              variant="primary"
              loading={updateSegments.isPending}
              onClick={() => void saveSegments()}
            >
              保存派发
            </Button>
          </div>
        )}
      </Panel>

      <Panel>
        <PanelHeader
          title="本单成片"
          meta={`${deliverablesQ.data?.total ?? 0} 条`}
          actions={
            canEdit ? (
              <Button
                size="sm"
                variant="primary"
                onClick={() => setCreateDeliverableOpen(true)}
              >
                回填成片
              </Button>
            ) : undefined
          }
        />
        {deliverablesQ.isError ? (
          <ErrorState
            title="成片加载失败"
            error={deliverablesQ.error}
            onRetry={() => void deliverablesQ.refetch()}
          />
        ) : deliverables.length === 0 ? (
          <p className="text-meta text-ink-mute">本单还没有成片。</p>
        ) : (
          <ul className="flex flex-col gap-1.5">
            {deliverables.map((item) => (
              <li key={item.id}>
                <button
                  type="button"
                  aria-label={`${item.code} ${item.scriptTitle ?? ''}`}
                  onClick={() =>
                    navigate(`/teardown/deliverables/${encodeURIComponent(item.id)}`)
                  }
                  className="w-full rounded-md border border-line-soft px-2.5 py-2 text-left text-meta transition-colors hover:bg-panel-soft/60 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/70"
                >
                  <span className="flex flex-wrap items-center gap-1.5">
                    <span className="font-mono text-ink-mute">{item.code}</span>
                    <span className="text-ink-soft">{actualMethodLabel(item.actualMethod)}</span>
                    {item.deliveredAt && (
                      <span className="ml-auto text-ink-mute">
                        {formatDateTime(item.deliveredAt)}
                      </span>
                    )}
                  </span>
                  {item.note && (
                    <span className="mt-0.5 block text-ink-soft">{item.note}</span>
                  )}
                </button>
              </li>
            ))}
          </ul>
        )}
      </Panel>

      {pickingSegmentId && pickingSegment && (
        <LibraryPicker
          open
          multiple={false}
          title="选择已有素材"
          value={pickingSegment.libraryAssetId ? [pickingSegment.libraryAssetId] : []}
          onClose={() => setPickingSegmentId(null)}
          onConfirm={(assets) => {
            const picked = assets[0];
            if (picked) {
              patchSegment(pickingSegmentId, { libraryAssetId: picked.id });
              setAssetNames((prev) => ({ ...prev, [pickingSegmentId]: picked.name }));
            }
            setPickingSegmentId(null);
          }}
        />
      )}
      {createDeliverableOpen && (
        <CreateDeliverableModal
          fixedWorkOrderId={data.id}
          onClose={() => setCreateDeliverableOpen(false)}
        />
      )}
    </div>
  );
}

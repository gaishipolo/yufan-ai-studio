import { useEffect, useMemo, useState } from 'react';
import { useNavigate, useSearchParams } from 'react-router-dom';
import { BadgeCheck } from 'lucide-react';
import {
  useApproveAllMixcutCuts,
  useMixcutReviewDetail,
  useMixcutReviewOrders,
  useMixcutTaxonomy,
  useReviewMixcutCut,
} from '@/entities/mixcut/api/mixcut.queries';
import { useCan, useSubject } from '@/shared/access/use-access';
import { cn } from '@/shared/lib/cn';
import { formatDateTime, formatDuration } from '@/shared/lib/format';
import { toast } from '@/shared/lib/toast';
import {
  Button,
  Chip,
  ConfirmDialog,
  CoverImage,
  EmptyState,
  Modal,
  PageHeader,
  Panel,
  Tabs,
} from '@/shared/ui';
import { MixcutOrderCard } from '@/features/mixcut/ui/MixcutOrderCard';
import { cutStatusLabel } from '@/features/mixcut/model/status';
import { RenderVideo } from '@/features/mixcut/ui/RenderVideo';

type CutFilter = 'pending' | 'approved' | 'discarded' | 'all';

const DOT_TONE: Record<string, string> = {
  approved: 'bg-ok',
  pending_review: 'bg-ink',
  rendering: 'bg-brand',
  queued: 'bg-ink-mute',
  failed: 'bg-danger',
  discarded: 'bg-danger',
};

export default function MixcutReviewPage() {
  const [params, setParams] = useSearchParams();
  const selectedId = params.get('order');
  const navigate = useNavigate();
  const orders = useMixcutReviewOrders();
  const detail = useMixcutReviewDetail(selectedId);
  // 审片人可能没有素材库页面权限：没有 asset:read 时不请求词表（否则 403）。
  // 类别名由审片详情接口随 pick 返回（pick.categoryName）。
  const canReadTaxonomy = useCan('mixcut:asset:read');
  const taxonomy = useMixcutTaxonomy({}, { enabled: canReadTaxonomy });
  const subject = useSubject();
  const review = useReviewMixcutCut();
  const approveAll = useApproveAllMixcutCuts();
  const [rejecting, setRejecting] = useState<{
    cutId: string;
    reason: string;
    action: 'remake' | 'discard';
  } | null>(null);
  const [confirmApproveAll, setConfirmApproveAll] = useState(false);
  const [cutFilter, setCutFilter] = useState<CutFilter | null>(null);
  const [selectedCutId, setSelectedCutId] = useState<string | null>(null);

  useEffect(() => {
    setCutFilter(null);
    setSelectedCutId(null);
  }, [selectedId]);

  const items = orders.data ?? [];
  const order = detail.data?.order;
  const cuts = order?.cuts ?? [];
  const categoryName = useMemo(
    () =>
      new Map(
        (taxonomy.data?.categories ?? []).map((category) => [category.id, category.name]),
      ),
    [taxonomy.data?.categories],
  );

  const approvedCount = cuts.filter((cut) => cut.status === 'approved').length;
  const pendingCount = cuts.filter((cut) => cut.status === 'pending_review').length;
  const discardedCount = cuts.filter((cut) => cut.status === 'discarded').length;
  // 重做/重试后 cut 进入 queued/rendering（失败则 failed）：既不是待审也不是已通过，
  // 单独计数，避免「待审 0」看起来像什么都没发生。
  const remakingCount = cuts.filter((cut) =>
    ['queued', 'rendering', 'failed'].includes(cut.status),
  ).length;
  const activeFilter: CutFilter =
    cutFilter ?? (pendingCount > 0 ? 'pending' : 'all');
  const visibleCuts = cuts.filter((cut) => {
    if (activeFilter === 'all') return true;
    if (activeFilter === 'pending') return cut.status === 'pending_review';
    if (activeFilter === 'approved') return cut.status === 'approved';
    return cut.status === 'discarded';
  });
  const selectedCut =
    visibleCuts.find((cut) => cut.id === selectedCutId) ?? visibleCuts[0] ?? null;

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
            ? `已通过 ${approvedCount} · 已驳回 ${discardedCount} · 待审 ${pendingCount}${
                remakingCount > 0 ? ` · 重做中 ${remakingCount}` : ''
              } · 生成人 ${order.ownerName || '其他用户'}`
            : `${items.length} 张待审工单`
        }
        actions={
          order ? (
            <div className="flex flex-wrap gap-1.5">
              <Button onClick={() => select(null)}>返回列表</Button>
              {pendingCount > 0 && (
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
          <div className="grid gap-3 md:grid-cols-2 2xl:grid-cols-3">
            {items.map((item) => (
              <MixcutOrderCard
                key={item.id}
                order={item}
                ownerLabel={item.ownerId === subject?.id ? '我' : item.ownerName || '其他用户'}
                reviewerLabel={item.reviewerId === subject?.id ? '我' : '—'}
                onOpen={() => select(item.id)}
              />
            ))}
          </div>
        )
      ) : (
        <div className="flex flex-col gap-3">
          <Tabs
            items={[
              { value: 'pending', label: '待审', count: pendingCount },
              { value: 'approved', label: '通过', count: approvedCount },
              { value: 'discarded', label: '淘汰', count: discardedCount },
              { value: 'all', label: '全部', count: cuts.length },
            ]}
            value={activeFilter}
            onChange={(value) => {
              setCutFilter(value as CutFilter);
              setSelectedCutId(null);
            }}
          />

          <div className="grid gap-3 xl:grid-cols-[168px_minmax(0,1fr)_320px] xl:items-start">
            <div className="flex max-h-[70vh] flex-col gap-1 overflow-auto rounded-panel border border-line bg-panel p-2">
              {visibleCuts.length === 0 ? (
                <p className="px-2 py-8 text-center text-meta text-ink-mute">
                  这个状态下没有成片
                </p>
              ) : (
                visibleCuts.map((cut) => {
                  const active = selectedCut?.id === cut.id;
                  return (
                    <button
                      key={cut.id}
                      type="button"
                      aria-pressed={active}
                      onClick={() => setSelectedCutId(cut.id)}
                      className={cn(
                        'flex items-center gap-2 rounded-md px-1.5 py-1.5 text-left transition-colors',
                        active ? 'bg-panel-soft' : 'hover:bg-panel-soft',
                      )}
                    >
                      <CoverImage
                        seed={cut.id}
                        className="h-9 w-14 shrink-0 rounded-sm"
                      />
                      <span className="min-w-0 flex-1">
                        <span className="block truncate text-xs font-semibold text-ink">
                          第 {cut.index + 1} 条
                        </span>
                        <span className="text-meta text-ink-mute">
                          {cutStatusLabel(cut.status)}
                        </span>
                      </span>
                      <span
                        aria-hidden="true"
                        className={cn(
                          'h-1.5 w-1.5 shrink-0 rounded-full',
                          DOT_TONE[cut.status] ?? 'bg-ink-mute',
                        )}
                      />
                    </button>
                  );
                })
              )}
            </div>

            <Panel className="flex min-w-0 flex-col gap-2">
              {!selectedCut ? (
                <p className="py-16 text-center text-xs text-ink-mute">
                  选择左侧一条成片查看
                </p>
              ) : (
                <>
                  <div className="flex items-center justify-between">
                    <span className="text-sm font-semibold text-ink">
                      第 {selectedCut.index + 1} 条
                    </span>
                    <div className="flex items-center gap-1.5">
                      {selectedCut.render && (
                        <span className="text-meta text-ink-mute">
                          第 {selectedCut.render.attempt} 次生成
                        </span>
                      )}
                      <Chip tone={cutTone(selectedCut.status)}>
                        {cutStatusLabel(selectedCut.status)}
                      </Chip>
                    </div>
                  </div>

                  {selectedCut.status === 'pending_review' && selectedCut.render?.videoUrl ? (
                    <RenderVideo render={selectedCut.render} />
                  ) : (
                    <div className="relative">
                      <CoverImage
                        seed={selectedCut.id}
                        className="aspect-video w-full rounded-md"
                      />
                      <div className="absolute inset-0 flex items-center justify-center text-xs text-ink-mute">
                        {selectedCut.status === 'approved'
                          ? '成片已通过并入库'
                          : selectedCut.status === 'discarded'
                            ? '这条已淘汰'
                            : selectedCut.status === 'failed'
                              ? '这条生成失败'
                              : selectedCut.status === 'rendering' ||
                                  selectedCut.status === 'queued'
                                ? '正在生成…'
                                : '暂无可预览的成片'}
                      </div>
                    </div>
                  )}

                  {selectedCut.status === 'approved' && selectedCut.render?.libraryAssetId && (
                    <div className="flex justify-end">
                      <Button
                        size="sm"
                        onClick={() =>
                          navigate(`/library?asset=${selectedCut.render?.libraryAssetId}`)
                        }
                      >
                        查看成片
                      </Button>
                    </div>
                  )}

                  {selectedCut.render?.status === 'failed' && (
                    <p className="text-meta text-danger">{selectedCut.render.error}</p>
                  )}
                  {(selectedCut.status === 'rendering' || selectedCut.status === 'queued') &&
                    selectedCut.render && (
                      <div className="h-1 overflow-hidden rounded-full bg-line-soft">
                        <div
                          className="h-full bg-primary transition-all"
                          style={{ width: `${Math.max(3, selectedCut.render.progress)}%` }}
                        />
                      </div>
                    )}
                  {selectedCut.status === 'discarded' && selectedCut.reviewReason && (
                    <p className="text-meta text-danger">
                      淘汰原因：{selectedCut.reviewReason}
                    </p>
                  )}
                </>
              )}
            </Panel>

            <aside className="flex flex-col gap-3 rounded-panel border border-line bg-panel p-3">
              {selectedCut ? (
                <>
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-sm font-semibold text-ink">
                      第 {selectedCut.index + 1} 条
                    </span>
                    <Chip tone={cutTone(selectedCut.status)}>
                      {cutStatusLabel(selectedCut.status)}
                    </Chip>
                  </div>

                  {selectedCut.status === 'pending_review' ? (
                    <div className="flex gap-2">
                      <Button
                        block
                        variant="danger"
                        disabled={review.isPending && review.variables?.id === selectedCut.id}
                        onClick={() =>
                          setRejecting({
                            cutId: selectedCut.id,
                            reason: '',
                            action: 'remake',
                          })
                        }
                      >
                        驳回
                      </Button>
                      <Button
                        block
                        variant="primary"
                        loading={
                          review.isPending && review.variables?.id === selectedCut.id
                        }
                        onClick={() =>
                          review.mutate(
                            { id: selectedCut.id, body: { decision: 'approve' } },
                            {
                              onSuccess: () => toast('已通过并入库'),
                              onError: (error) =>
                                toast(
                                  error instanceof Error ? error.message : '通过失败',
                                ),
                            },
                          )
                        }
                      >
                        通过
                      </Button>
                    </div>
                  ) : (
                    <p className="text-meta text-ink-mute">
                      这条已经处理过了，不再显示通过/驳回。
                    </p>
                  )}

                  <div className="border-t border-line-soft pt-2.5">
                    <p className="mb-1.5 text-xs font-semibold text-ink">用了哪些素材</p>
                    <div className="flex flex-col gap-1.5">
                      {(selectedCut.picks ?? []).length === 0 ? (
                        <p className="text-meta text-ink-mute">还没有选材记录。</p>
                      ) : (
                        (selectedCut.picks ?? []).map((pick) => (
                          <div
                            key={`${pick.segmentKey}-${pick.assetId}`}
                            className="flex items-center gap-2"
                          >
                            <CoverImage
                              seed={pick.assetId}
                              className="h-9 w-14 shrink-0 rounded-sm"
                            />
                            <div className="min-w-0 flex-1">
                              <p className="truncate text-xs text-ink" title={pick.name}>
                                {pick.name}
                              </p>
                              <p className="text-meta text-ink-mute">
                                {pick.categoryName ?? categoryName.get(pick.categoryId) ?? '未分类'}
                                {pick.durationSec
                                  ? ` · ${formatDuration(pick.durationSec)}`
                                  : ''}
                              </p>
                            </div>
                          </div>
                        ))
                      )}
                    </div>
                  </div>

                  <div className="border-t border-line-soft pt-2.5">
                    <p className="text-xs font-semibold text-ink">媒体</p>
                    {order?.config.subtitle ? (
                      <p className="mt-1 text-meta text-ink-mute">
                        字幕：{order.config.subtitle.name || '未命名字幕'}（
                        {(order.config.subtitle.format ?? 'srt').toUpperCase()}）
                      </p>
                    ) : null}
                    {order?.config.music ? (
                      <p className="mt-1 text-meta text-ink-mute">
                        配乐：{order.config.music.name || order.config.music.assetId} · 音量{' '}
                        {Math.round((order.config.music.volume ?? 0.3) * 100)}%
                      </p>
                    ) : null}
                    {!order?.config.subtitle && !order?.config.music ? (
                      <p className="mt-1 text-meta text-ink-mute">没有字幕或配乐</p>
                    ) : null}
                  </div>
                </>
              ) : (
                <p className="py-10 text-center text-meta text-ink-mute">
                  选择一条成片查看素材与操作
                </p>
              )}
            </aside>
          </div>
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

function cutTone(status: string): 'default' | 'ok' | 'danger' | 'brand' {
  if (status === 'approved') return 'ok';
  if (status === 'failed' || status === 'discarded') return 'danger';
  if (status === 'rendering' || status === 'queued') return 'brand';
  return 'default';
}
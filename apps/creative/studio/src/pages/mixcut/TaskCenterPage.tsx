import { useMemo, useState } from 'react';
import { useNavigate, useSearchParams } from 'react-router-dom';
import { domAnimation, LazyMotion, m, MotionConfig } from 'framer-motion';
import { Check, ListChecks, Plus, RefreshCw } from 'lucide-react';
import { useMixcutOrderSummaries } from '@app/entities/mixcut/api/task';
import { useCan, useSubject } from '@/shared/access/use-access';
import { MixcutOrderCard } from '@app/features/mixcut/ui/MixcutOrderCard';
import { MixcutOrderCardSkeleton } from '@app/features/mixcut/ui/MixcutOrderCardSkeleton';
import { MixcutSidebar } from '@app/features/mixcut/ui/MixcutSidebar';
import { OrderDetailPanel } from '@app/features/mixcut/ui/OrderDetailPanel';
import { ApprovedCutsDialog } from '@app/features/mixcut/ui/ApprovedCutsDialog';
import { ORDER_PHASE_OPTIONS, orderFooterMeta } from '@app/features/mixcut/model/status';
import { Button, EmptyState, ErrorState, PageHeader, Pager } from '@/shared/ui';

const PAGE_SIZE = 12;

/* 只做透明度 + 4px 位移：不改高度、不做布局动画；reducedMotion 由
   MotionConfig 统一交给系统偏好（`user`）。 */
const LIST_VARIANTS = {
  hidden: {},
  show: { transition: { staggerChildren: 0.025 } },
};
const ITEM_VARIANTS = {
  hidden: { opacity: 0, y: 4 },
  show: { opacity: 1, y: 0 },
};

export default function MixcutTaskCenterPage() {
  const [params, setParams] = useSearchParams();
  const phase = params.get('phase') ?? '';
  // 旧链接仍可带 `status`：只在没有 phase 时下发，二者永不双发（后端也会 400）。
  const legacyStatus = params.get('status') ?? '';
  const mine = params.get('mine') === '1';
  const page = Math.max(1, Number(params.get('page') ?? 1) || 1);
  const orderId = params.get('order');
  const navigate = useNavigate();
  const canReview = useCan('mixcut:review');
  const subject = useSubject();
  const [viewing, setViewing] = useState<{ orderId: string; title: string } | null>(null);
  const list = useMixcutOrderSummaries({
    phase: phase || undefined,
    status: phase ? undefined : legacyStatus || undefined,
    mine,
    page,
    pageSize: PAGE_SIZE,
  });
  const items = list.data?.items ?? [];
  const total = list.data?.total ?? 0;
  const totalPages = Math.ceil(total / PAGE_SIZE);
  const phaseCounts = useMemo(
    () => list.data?.phaseCounts ?? {},
    [list.data?.phaseCounts],
  );
  const allCount = useMemo(
    () => Object.values(phaseCounts).reduce((sum, count) => sum + count, 0),
    [phaseCounts],
  );
  const sidebarItems = useMemo(
    () =>
      ORDER_PHASE_OPTIONS.map((option) => ({
        value: option.value,
        label: option.label,
        count: option.value ? (phaseCounts[option.value] ?? 0) : allCount,
      })),
    [phaseCounts, allCount],
  );

  const update = (key: string, value: string) => {
    const next = new URLSearchParams(params);
    if (value) next.set(key, value);
    else next.delete(key);
    if (key !== 'page') next.delete('page');
    setParams(next, { replace: true });
  };

  /** 选 phase 时清掉旧 status，避免「status+phase 双发」被后端 400。 */
  const selectPhase = (value: string) => {
    const next = new URLSearchParams(params);
    next.delete('status');
    if (value) next.set('phase', value);
    else next.delete('phase');
    next.delete('page');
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
    <LazyMotion features={domAnimation}>
      <MotionConfig reducedMotion="user">
        <div className="flex flex-col gap-4">
          <PageHeader title="任务中心" meta={`${total} 张工单`} />

          <div className="flex flex-col gap-4 xl:grid xl:grid-cols-[190px_minmax(0,1fr)] xl:items-start">
            <MixcutSidebar
              title="工单阶段"
              items={sidebarItems}
              value={phase}
              onChange={selectPhase}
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

              {list.isError ? (
                <ErrorState
                  title="任务列表加载失败"
                  error={list.error}
                  retrying={list.isFetching}
                  onRetry={() => void list.refetch()}
                />
              ) : list.isPending ? (
                <div className="grid gap-3 md:grid-cols-2 2xl:grid-cols-3">
                  {/* 与 PAGE_SIZE 对齐：12 条数据到达时行数不增加，页面高度稳定。 */}
                  {Array.from({ length: PAGE_SIZE }, (_, index) => (
                    // 任务中心卡片常态带操作条：footer 预留 35px，行高 259 与真实一致
                    <MixcutOrderCardSkeleton key={index} withActions />
                  ))}
                </div>
              ) : items.length === 0 ? (
                <EmptyState
                  icon={<ListChecks size={28} />}
                  title="没有符合条件的工单"
                  description="换个筛选，或去创建工单。"
                />
              ) : (
                <m.div
                  variants={LIST_VARIANTS}
                  initial="hidden"
                  animate="show"
                  className="grid gap-3 md:grid-cols-2 2xl:grid-cols-3"
                >
                  {items.map((order) => {
                    const canOpenReview =
                      (order.pendingCount ?? 0) > 0 && canReview;
                    const hasActions =
                      canOpenReview || !!order.firstApprovedLibraryAssetId;
                    return (
                      <m.div key={order.id} variants={ITEM_VARIANTS}>
                        <MixcutOrderCard
                          order={order}
                          ownerLabel={
                            order.ownerId === subject?.id
                              ? '我'
                              : order.ownerName || '未知用户'
                          }
                          reviewerLabel={
                            order.reviewerId === subject?.id
                              ? '我'
                              : order.reviewerName || '未指派'
                          }
                          onOpen={() => update('order', order.id)}
                          actions={
                            hasActions ? (
                              <>
                                {canOpenReview && (
                                  <Button
                                    size="sm"
                                    onClick={() =>
                                      navigate(`/mixcut/review?order=${order.id}`)
                                    }
                                  >
                                    去审片
                                  </Button>
                                )}
                                {order.firstApprovedLibraryAssetId && (
                                  <Button
                                    size="sm"
                                    variant="primary"
                                    onClick={() =>
                                      setViewing({ orderId: order.id, title: order.title })
                                    }
                                  >
                                    看成片（{order.approvedCount ?? 0} 条）
                                  </Button>
                                )}
                              </>
                            ) : undefined
                          }
                          // 没有按钮的卡不留空 footer：用真实时间/审片人补齐 259。
                          meta={hasActions ? undefined : orderFooterMeta(order)}
                        />
                      </m.div>
                    );
                  })}
                </m.div>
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

          <ApprovedCutsDialog
            open={viewing !== null}
            orderId={viewing?.orderId ?? ''}
            orderTitle={viewing?.title}
            onClose={() => setViewing(null)}
          />
        </div>
      </MotionConfig>
    </LazyMotion>
  );
}

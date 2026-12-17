import type { ReactNode } from 'react';
import type { MixcutOrderSummaryOut } from '@/shared/api/schema';
import { cn } from '@/shared/lib/cn';
import { formatDateTime } from '@/shared/lib/format';
import { Chip } from '@/shared/ui';
import { orderPhaseLabel } from '../model/status';
import { OrderCoverStrip } from './OrderCoverStrip';

interface MixcutOrderCardProps {
  /** 轻量 summary：列表不再携带 cuts/picks/renders，计数由后端算好。 */
  order: MixcutOrderSummaryOut;
  ownerLabel: string;
  reviewerLabel: string;
  onOpen: () => void;
  actions?: ReactNode;
  /**
   * 无操作时 footer 显示的真实业务元数据（任务中心用于补齐到 259px）。
   * 有 `actions` 时操作条优先，meta 不渲染。
   */
  meta?: ReactNode;
  className?: string;
}

const PHASE_TONE: Record<
  string,
  'default' | 'brand' | 'warn' | 'ok' | 'danger'
> = {
  draft: 'default',
  queued: 'brand',
  rendering: 'brand',
  pending_review: 'warn',
  rejected: 'danger',
  cancelled: 'default',
  completed: 'ok',
  failed: 'danger',
};

export function MixcutOrderCard({
  order,
  ownerLabel,
  reviewerLabel,
  onOpen,
  actions,
  meta,
  className,
}: MixcutOrderCardProps) {
  const hasFooter = !!actions || !!meta;
  const approved = order.approvedCount ?? 0;
  const pending = order.pendingCount ?? 0;
  const rejected = order.rejectedCount ?? 0;
  const rendering = order.renderingCount ?? 0;
  const queued = order.queuedCount ?? 0;
  // 封面：summary 带最多 3 张 picks 原片缩略图地址（coverUrls）；缺省时用 id 派生稳定
  // 种子画渐变占位，不再只有色块。
  const seeds = [order.id, `${order.id}-2`, `${order.id}-3`];

  return (
    <div
      className={cn(
        /* 固定最小高度：审片列表（无操作条）与任务中心（有操作条）共用同一骨架高度，
           加载→数据时卡片高度不缩水（内容多时仍可自然增高）。 */
        'group flex flex-col overflow-hidden rounded-panel border border-line bg-panel transition-colors hover:border-ink-soft',
        // 任务中心所有卡固定 259（footer 承载操作条或真实元数据），长标题/长错误
        // 限行截断后不再把卡片撑高；审片列表无 footer 保持 224（内容可自然增高）。
        hasFooter ? 'h-[259px]' : 'min-h-[224px]',
        className,
      )}
    >
      <button
        type="button"
        onClick={onOpen}
        className="flex flex-1 flex-col text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary focus-visible:ring-inset"
      >
        <div className="relative">
          <OrderCoverStrip seeds={seeds} covers={order.coverUrls} className="h-24 w-full" />
          <Chip
            tone={PHASE_TONE[order.phase] ?? 'default'}
            className="absolute right-2 top-2"
          >
            {orderPhaseLabel(order.phase)}
          </Chip>
        </div>
        <div className="flex flex-1 flex-col gap-1.5 p-3">
          <div className="min-w-0">
            <h3 className="truncate text-sm font-semibold text-ink" title={order.title}>
              {order.title}
            </h3>
            <p className="text-meta text-ink-mute">
              {order.cutCount} 条 · {formatDateTime(order.createdAt)}
            </p>
          </div>
          <p className="truncate text-meta text-ink-mute">
            生成人：{ownerLabel} · 审片人：{reviewerLabel}
          </p>
          <p className="text-meta text-ink-soft">
            已通过 {approved} 条
            {rendering + queued > 0 ? `（生成中 ${rendering + queued}）` : ''}
            {' · '}待审 {pending}
            {rejected > 0 ? ` · 淘汰 ${rejected}` : ''}
          </p>
          {order.error && (
            /* 错误只留一行摘要；全文在详情/错误弹窗查看（用户拍板限行）。 */
            <p className="truncate text-meta text-danger" title={order.error}>
              {order.error}
              {order.latestErrorCode ? ` · ${order.latestErrorCode}` : ''}
              {order.latestErrorCode ? ' · 查看详情' : ''}
            </p>
          )}
        </div>
      </button>
      {actions ? (
        <div className="flex flex-wrap items-center gap-1.5 border-t border-line-soft px-3 py-2">
          {actions}
        </div>
      ) : meta ? (
        /* 真实元数据 footer：32px = 227 卡身 + 32 = 259（与操作条卡/骨架总高一致）。 */
        <div className="flex h-[32px] shrink-0 items-center border-t border-line-soft px-3 text-micro text-ink-mute">
          <span
            className="truncate"
            title={typeof meta === 'string' ? meta : undefined}
          >
            {meta}
          </span>
        </div>
      ) : null}
    </div>
  );
}

import type { ReactNode } from 'react';
import type { MixcutOrderOut } from '@/shared/api/schema';
import { cn } from '@/shared/lib/cn';
import { formatDateTime } from '@/shared/lib/format';
import { Chip } from '@/shared/ui';
import { orderStatusLabel } from '../model/status';
import { OrderCoverStrip } from './OrderCoverStrip';

interface MixcutOrderCardProps {
  order: MixcutOrderOut;
  ownerLabel: string;
  reviewerLabel: string;
  onOpen: () => void;
  actions?: ReactNode;
  className?: string;
}

export function MixcutOrderCard({
  order,
  ownerLabel,
  reviewerLabel,
  onOpen,
  actions,
  className,
}: MixcutOrderCardProps) {
  const cuts = order.cuts ?? [];
  const approved = cuts.filter((cut) => cut.status === 'approved').length;
  const pending = cuts.filter((cut) => cut.status === 'pending_review').length;
  // 草稿里的 cut 可能已是 queued（详情显示「排队中」），但工单还没提交：
  // 「生成中」统计只在工单确实处于 rendering 时展示，与状态徽标及筛选口径一致。
  const rendering =
    order.status === 'rendering'
      ? cuts.filter((cut) => cut.status === 'rendering' || cut.status === 'queued').length
      : 0;
  const discarded = cuts.filter((cut) => cut.status === 'discarded').length;
  const seeds = cuts.length
    ? cuts.slice(0, 3).map((cut) => cut.id)
    : [order.id, `${order.id}-2`, `${order.id}-3`];

  return (
    <div
      className={cn(
        'group flex flex-col overflow-hidden rounded-panel border border-line bg-panel transition-colors hover:border-ink-soft',
        className,
      )}
    >
      <button
        type="button"
        onClick={onOpen}
        className="flex flex-1 flex-col text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary focus-visible:ring-inset"
      >
        <div className="relative">
          <OrderCoverStrip seeds={seeds} className="h-24 w-full" />
          <Chip
            tone={
              order.status === 'failed' || order.status === 'discarded'
                ? 'danger'
                : order.status === 'rendering'
                  ? 'brand'
                  : order.status === 'completed'
                    ? 'ok'
                    : 'default'
            }
            className="absolute right-2 top-2"
          >
            {orderStatusLabel(order.status)}
          </Chip>
        </div>
        <div className="flex flex-1 flex-col gap-1.5 p-3">
          <div className="min-w-0">
            <h3 className="truncate text-sm font-semibold text-ink">{order.title}</h3>
            <p className="text-meta text-ink-mute">
              {cuts.length} 条 · {formatDateTime(order.createdAt)}
            </p>
          </div>
          <p className="truncate text-meta text-ink-mute">
            生成人：{ownerLabel} · 审片人：{reviewerLabel}
          </p>
          <p className="text-meta text-ink-soft">
            已通过 {approved} 条
            {rendering > 0 ? `（生成中 ${rendering}）` : ''}
            {' · '}待审 {pending}
            {discarded > 0 ? ` · 淘汰 ${discarded}` : ''}
          </p>
          {order.error && <p className="truncate text-meta text-danger">{order.error}</p>}
        </div>
      </button>
      {actions && (
        <div className="flex flex-wrap items-center gap-1.5 border-t border-line-soft px-3 py-2">
          {actions}
        </div>
      )}
    </div>
  );
}
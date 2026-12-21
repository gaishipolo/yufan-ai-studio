import { cn } from '@/shared/lib/cn';
import { Skeleton } from '@/shared/ui';

/**
 * 工单卡片骨架：基础高度 224px（与无操作条的审片卡一致）。
 *
 * `withActions` 时多出与真实操作条等高的 35px footer（224+35=259）：
 * 任务中心的工单常态带「去审片 / 看成片」操作条，不预留会把 6 行各撑高
 * 35px；审片列表没有操作条，保持 224px。
 *
 * shimmer 继续用 CSS `animate-pulse`；Framer 只负责列表项淡入，不做骨架动画。
 */
export function MixcutOrderCardSkeleton({
  className,
  withActions = false,
}: {
  className?: string;
  /** 是否预留操作条 footer（任务中心 true；审片列表 false） */
  withActions?: boolean;
}) {
  return (
    <div
      data-testid="mixcut-order-card-skeleton"
      className={cn(
        /* 有 footer 时整卡 259（224 卡身 + 35 操作条）；无 footer 保持 224。 */
        'flex flex-col overflow-hidden rounded-panel border border-line bg-panel',
        withActions ? 'min-h-[259px]' : 'min-h-[224px]',
        className,
      )}
    >
      <Skeleton className="h-24 w-full rounded-none" />
      <div className="flex flex-1 flex-col gap-2 p-3">
        <Skeleton className="h-4 w-2/3" />
        <Skeleton className="h-3 w-1/2" />
        <Skeleton className="h-3 w-4/5" />
        <Skeleton className="mt-auto h-3 w-3/5" />
      </div>
      {withActions && (
        <div
          data-testid="mixcut-order-card-skeleton-actions"
          className="flex h-[35px] shrink-0 items-center gap-1.5 border-t border-line-soft px-3"
        >
          <Skeleton className="h-5 w-16 rounded-pill" />
          <Skeleton className="h-5 w-20 rounded-pill" />
        </div>
      )}
    </div>
  );
}

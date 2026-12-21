import type { MixcutFrameworkOut } from '@/shared/api/schema';
import { cn } from '@/shared/lib/cn';
import { formatDateTime } from '@/shared/lib/format';
import { Button, Chip, Notice } from '@/shared/ui';

/**
 * 框架卡片列表：内联入口与「选择框架」弹窗共用同一份实现与文案。
 *
 * - `inline`：铺在创建页入口区，固定最小高度并在超长时内部滚动；
 * - `modal`：弹窗内容区，沿用原 `max-h-[62vh]` 滚动口径。
 *
 * 应用逻辑不在这里：调用方传 `onApply`（面板里唯一的 `applyFramework`）。
 */
export function FrameworkPicker({
  frameworks,
  categoryName,
  activeId,
  variant,
  isLoading,
  isError,
  error,
  onApply,
  onRetry,
  onManage,
  className,
}: {
  frameworks: MixcutFrameworkOut[];
  categoryName: Map<string, string>;
  activeId: string;
  variant: 'inline' | 'modal';
  isLoading: boolean;
  isError: boolean;
  error: unknown;
  onApply: (id: string) => void;
  onRetry: () => void;
  onManage?: () => void;
  className?: string;
}) {
  const inline = variant === 'inline';
  const empty = !isLoading && !isError && frameworks.length === 0;

  return (
    <div
      role={inline ? 'group' : undefined}
      aria-label={inline ? '框架卡片' : undefined}
      className={cn(
        'flex flex-col gap-2 overflow-auto',
        inline
          ? // 固定高度：加载/空态/多卡都不改变入口区高度，超长内部滚动
            'h-64 sm:h-72 rounded-panel border border-line bg-panel-soft p-3'
          : 'max-h-[62vh]',
        className,
      )}
    >
      {isError && (
        <Notice tone="error" title="框架加载失败">
          {error instanceof Error ? error.message : '请稍后重试。'}
          <div className="mt-2">
            <Button size="sm" onClick={onRetry}>
              重试
            </Button>
          </div>
        </Notice>
      )}
      {isLoading && frameworks.length === 0 && (
        <p className="py-10 text-center text-xs text-ink-mute">框架加载中…</p>
      )}
      {empty && inline && (
        <div className="flex flex-1 flex-col items-center justify-center gap-2 py-6 text-center">
          <p className="text-xs text-ink-mute">
            还没有框架。先在「管理框架」里建一个，再回来套用。
          </p>
          {onManage && (
            <Button size="sm" onClick={onManage}>
              打开框架管理
            </Button>
          )}
        </div>
      )}
      {empty && !inline && (
        <p className="py-10 text-center text-xs text-ink-mute">
          还没有框架。先在「管理框架」里建一个，再回来套用。
        </p>
      )}
      {frameworks.map((framework) => {
        const active = framework.id === activeId;
        const cap = framework.config.limits?.assetMaxUsesPerOrder ?? 0;
        return (
          <button
            key={framework.id}
            type="button"
            aria-pressed={active}
            onClick={() => onApply(framework.id)}
            className={cn(
              'flex flex-col gap-1 rounded-panel border p-3 text-left transition-colors',
              active
                ? 'border-primary bg-panel-soft'
                : 'border-line bg-panel hover:border-ink-soft',
            )}
          >
            <div className="flex items-start justify-between gap-2">
              <span className="min-w-0 truncate text-sm font-semibold text-ink">
                {framework.name}
              </span>
              <span className="flex gap-1">
                <Chip>{framework.config.segments.length} 段</Chip>
              </span>
            </div>
            <p className="text-meta text-ink-mute">
              段落：
              {framework.config.segments
                .map((segment) => categoryName.get(segment.categoryId) ?? '未分类')
                .join(' → ')}
            </p>
            <p className="text-meta text-ink-mute">
              {cap > 0 ? `同一素材一批最多用 ${cap} 次` : '同一素材一批不限次数'}
              {framework.lastUsedAt
                ? ` · 最近使用 ${formatDateTime(framework.lastUsedAt)}`
                : ' · 尚未使用'}
            </p>
          </button>
        );
      })}
    </div>
  );
}
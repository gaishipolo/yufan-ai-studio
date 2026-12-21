import { useEffect, useLayoutEffect, useMemo, useRef, useState, type CSSProperties } from 'react';
import { createPortal } from 'react-dom';
import { ChevronDown, RefreshCw, X } from 'lucide-react';
import type { TaskTagDimensionOut } from '@/shared/api/schema';
import { useDropPlacement } from '@/shared/hooks/useDropPlacement';
import { cn } from '@/shared/lib/cn';

export interface TaskTagFilterProps {
  /** 当前选中的标签 id（二级取值或孤立一级） */
  value: string | null;
  dimensions: TaskTagDimensionOut[];
  loading?: boolean;
  error?: unknown;
  onRetry?: () => void;
  onChange: (tagId: string | null) => void;
  /** 选项在后台刷新（切换 scope / placeholder）。只换图标，不改外框尺寸。 */
  refreshing?: boolean;
}

/** 浮层宽度：与 trigger 同宽档，390px 下仍由左侧 clamp 兜住。 */
const PANEL_WIDTH = 256;
/** 与 MultiSelect 一致的浮层层级：高于 Modal 的 100 + 栈位偏移。 */
const POPOVER_Z_INDEX = 300;
/** 浮层大致高度：给上下翻转一个下限，实际高度由 useDropPlacement 量。 */
const POPOVER_MIN_SPACE = 200;

/** 控件外框：未选中 / 选中 / 清除 / loading / error 五种状态共用这一套尺寸。 */
const CONTROL_FRAME = 'flex h-7 w-44 items-center';
/** 与同排 Select 一致的触发器样式（h-7 / rounded-lg / text-xs / focus ring）。 */
const TRIGGER_CLASS = cn(
  'flex h-7 min-w-0 flex-1 items-center justify-between gap-1.5 rounded-lg border px-2.5 text-xs',
  'transition-colors focus-visible:border-primary-line focus-visible:outline-none',
  'focus-visible:ring-2 focus-visible:ring-primary/70',
);

/**
 * 任务中心的「按标签筛选」下拉：单选取值，可清除。
 *
 * 一级维度只作分组；二级取值是真正能筛的词。孤立一级（`values` 为空）
 * 本身就是可筛的叶子。标签只覆盖视频任务，生图不参与 —— 这条说明固定
 * 摆在面板底部，不是错误提示。
 *
 * 外框尺寸固定（`CONTROL_FRAME`）：选中/清除/加载/失败都占同一块，
 * 下面的筛选条不会因为状态切换换行。清除按钮的槽位常驻，只是未选中时为空。
 */
export function TaskTagFilter({
  value,
  dimensions,
  loading = false,
  error,
  onRetry,
  onChange,
  refreshing = false,
}: TaskTagFilterProps) {
  const [open, setOpen] = useState(false);
  const [expanded, setExpanded] = useState<string | null>(null);
  const rootRef = useRef<HTMLDivElement>(null);
  const panelRef = useRef<HTMLDivElement>(null);

  /* Portal 到 body 后不能用 absolute 挂锚点：祖先的 overflow 会裁掉浮层。
     与 MultiSelect 同一范式：useDropPlacement 量方向，自己记锚点视口坐标。 */
  const { side, space } = useDropPlacement(rootRef, panelRef, open, POPOVER_MIN_SPACE);
  const dropUp = side === 'top';
  const [anchorRect, setAnchorRect] = useState<DOMRect | null>(null);

  useLayoutEffect(() => {
    if (!open) {
      setAnchorRect(null);
      return undefined;
    }
    const measure = () => {
      const rect = rootRef.current?.getBoundingClientRect();
      if (rect) setAnchorRect(rect);
    };
    measure();
    window.addEventListener('scroll', measure, true);
    window.addEventListener('resize', measure);
    return () => {
      window.removeEventListener('scroll', measure, true);
      window.removeEventListener('resize', measure);
    };
  }, [open]);

  useEffect(() => {
    if (!open) return undefined;
    const onPointerDown = (event: PointerEvent) => {
      const target = event.target as Node;
      /* Portal 浮层不在 rootRef 子树里：不把 panelRef 算进来，
         点选项会被当成点在外面，浮层当场收起。 */
      if (!rootRef.current?.contains(target) && !panelRef.current?.contains(target)) {
        setOpen(false);
      }
    };
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        event.stopPropagation();
        setOpen(false);
      }
    };
    document.addEventListener('pointerdown', onPointerDown);
    document.addEventListener('keydown', onKeyDown, true);
    return () => {
      document.removeEventListener('pointerdown', onPointerDown);
      document.removeEventListener('keydown', onKeyDown, true);
    };
  }, [open]);

  const label = useMemo(() => {
    if (!value) return '';
    for (const dimension of dimensions) {
      if (dimension.id === value && !dimension.values?.length) return dimension.name;
      const hit = dimension.values?.find((item) => item.id === value);
      if (hit) return hit.name;
    }
    // 首屏带着 ?tag= 时选项还没回来：先说「筛选中」，别把原始 id 当时标签名。
    return refreshing ? '标签筛选中…' : value;
  }, [dimensions, value, refreshing]);

  // 只有真正选中的值变了，分组展开态才需要跟着展开到它所在的维度。
  useEffect(() => {
    if (!value) return;
    const parent = dimensions.find((dimension) =>
      dimension.values?.some((item) => item.id === value),
    );
    if (parent) setExpanded(parent.id);
  }, [dimensions, value]);

  const pick = (tagId: string) => {
    onChange(tagId === value ? null : tagId);
    setOpen(false);
  };

  /* 清除按钮槽位常驻：未选中时留空、不渲染按钮，外框总宽不变。 */
  const clearSlot = (
    <span className="ml-1 flex h-5 w-5 shrink-0 items-center justify-center">
      {value && !error && (
        <button
          type="button"
          aria-label="清除标签筛选"
          title="清除标签筛选"
          onClick={() => onChange(null)}
          className="flex h-5 w-5 items-center justify-center rounded text-ink-mute transition-colors hover:bg-panel-soft hover:text-ink"
        >
          <X size={12} />
        </button>
      )}
    </span>
  );

  if (error) {
    return (
      <div
        data-testid="tag-filter-control"
        data-state="error"
        title={error instanceof Error ? error.message : undefined}
        className={cn(CONTROL_FRAME, 'gap-1 rounded-lg border border-line bg-panel pl-2.5 pr-1')}
      >
        <span className="min-w-0 flex-1 truncate text-xs text-danger">标签选项加载失败</span>
        {onRetry && (
          <button
            type="button"
            onClick={onRetry}
            className="h-5 shrink-0 rounded px-1 text-micro text-ink-mute transition-colors hover:bg-panel-soft hover:text-ink"
          >
            重试
          </button>
        )}
      </div>
    );
  }

  if (loading && dimensions.length === 0) {
    return (
      <div data-testid="tag-filter-control" data-state="loading" className={CONTROL_FRAME}>
        <button
          type="button"
          disabled
          aria-label="标签筛选加载中…"
          className={cn(TRIGGER_CLASS, 'border-line bg-panel text-ink-mute opacity-60')}
        >
          <span className="min-w-0 flex-1 truncate">加载中…</span>
          <ChevronDown size={12} className="shrink-0 text-ink-mute" />
        </button>
        {clearSlot}
      </div>
    );
  }

  const panelWidth =
    typeof window === 'undefined' ? PANEL_WIDTH : Math.min(PANEL_WIDTH, window.innerWidth - 16);
  const panelLeft =
    typeof window === 'undefined'
      ? 0
      : Math.min(Math.max(8, anchorRect?.left ?? 0), window.innerWidth - panelWidth - 8);

  return (
    <div
      ref={rootRef}
      data-testid="tag-filter-control"
      data-state={value ? 'selected' : 'empty'}
      className={CONTROL_FRAME}
    >
      <button
        type="button"
        aria-haspopup="dialog"
        aria-expanded={open}
        aria-label="按标签筛选"
        aria-busy={refreshing || undefined}
        title={value ? label : undefined}
        onClick={() => setOpen((current) => !current)}
        className={cn(
          TRIGGER_CLASS,
          value
            ? 'border-primary-line bg-primary-soft/40 text-ink'
            : 'border-line bg-panel text-ink-soft hover:border-line-strong',
        )}
      >
        <span className="min-w-0 flex-1 truncate">{value ? label : '按标签筛选'}</span>
        {refreshing ? (
          <RefreshCw size={12} aria-hidden className="shrink-0 animate-spin text-ink-mute" />
        ) : (
          <ChevronDown size={12} className="shrink-0 text-ink-mute" />
        )}
      </button>
      {clearSlot}

      {open && anchorRect && createPortal(
        <div
          ref={panelRef}
          role="dialog"
          aria-label="标签筛选选项"
          data-placement={dropUp ? 'top' : 'bottom'}
          style={{
            position: 'fixed',
            left: panelLeft,
            width: panelWidth,
            zIndex: POPOVER_Z_INDEX,
            maxHeight: Math.max(96, space),
            ...(dropUp
              ? { bottom: window.innerHeight - anchorRect.top + 4 }
              : { top: anchorRect.bottom + 4 }),
          } satisfies CSSProperties}
          className="flex flex-col overflow-hidden rounded-lg border border-line bg-panel text-xs shadow-pop"
        >
          <div className="min-h-0 flex-1 overflow-auto p-1.5">
            {dimensions.length === 0 ? (
              <p className="px-1.5 py-2 text-meta text-ink-mute">
                当前可见任务还没有可筛选的标签
              </p>
            ) : (
              dimensions.map((dimension) => {
                const values = dimension.values ?? [];
                if (values.length === 0) {
                  return (
                    <button
                      key={dimension.id}
                      type="button"
                      aria-pressed={value === dimension.id}
                      onClick={() => pick(dimension.id)}
                      className={cn(
                        'flex w-full items-center justify-between rounded-lg px-2 py-1.5 text-left text-xs transition-colors',
                        value === dimension.id
                          ? 'bg-primary-soft text-primary-deep'
                          : 'text-ink-soft hover:bg-panel-soft',
                      )}
                    >
                      <span className="truncate">{dimension.name}</span>
                    </button>
                  );
                }
                const isOpen = expanded === dimension.id;
                return (
                  <div key={dimension.id}>
                    <button
                      type="button"
                      aria-expanded={isOpen}
                      onClick={() => setExpanded(isOpen ? null : dimension.id)}
                      className="flex w-full items-center justify-between rounded-lg px-2 py-1.5 text-left text-xs text-ink-soft transition-colors hover:bg-panel-soft"
                    >
                      <span className="truncate">{dimension.name}</span>
                      <ChevronDown
                        size={12}
                        className={cn('shrink-0 text-ink-mute', isOpen && 'rotate-180')}
                      />
                    </button>
                    {isOpen && (
                      <div className="pl-2">
                        {values.map((item) => (
                          <button
                            key={item.id}
                            type="button"
                            aria-pressed={value === item.id}
                            onClick={() => pick(item.id)}
                            className={cn(
                              'flex w-full items-center justify-between rounded-lg px-2 py-1.5 text-left text-xs transition-colors',
                              value === item.id
                                ? 'bg-primary-soft text-primary-deep'
                                : 'text-ink-soft hover:bg-panel-soft',
                            )}
                          >
                            <span className="truncate">{item.name}</span>
                          </button>
                        ))}
                      </div>
                    )}
                  </div>
                );
              })
            )}
          </div>
          <p className="shrink-0 border-t border-line-soft px-1.5 py-1.5 text-micro text-ink-mute">
            标签筛选只适用于视频；生图不参与
          </p>
        </div>,
        document.body,
      )}
    </div>
  );
}
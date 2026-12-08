import { useEffect, useMemo, useRef, useState } from 'react';
import { ChevronDown, X } from 'lucide-react';
import type { TaskTagDimensionOut } from '@/shared/api/schema';
import { cn } from '@/shared/lib/cn';

export interface TaskTagFilterProps {
  /** 当前选中的标签 id（二级取值或孤立一级） */
  value: string | null;
  dimensions: TaskTagDimensionOut[];
  loading?: boolean;
  error?: unknown;
  onRetry?: () => void;
  onChange: (tagId: string | null) => void;
}

/**
 * 任务中心的「按标签筛选」下拉：单选取值，可清除。
 *
 * 一级维度只作分组；二级取值是真正能筛的词。孤立一级（`values` 为空）
 * 本身就是可筛的叶子。标签只覆盖视频任务，生图不参与 —— 这条说明固定
 * 摆在面板底部，不是错误提示。
 */
export function TaskTagFilter({
  value,
  dimensions,
  loading = false,
  error,
  onRetry,
  onChange,
}: TaskTagFilterProps) {
  const [open, setOpen] = useState(false);
  const [expanded, setExpanded] = useState<string | null>(null);
  const rootRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return undefined;
    const onPointerDown = (event: PointerEvent) => {
      if (!rootRef.current?.contains(event.target as Node)) setOpen(false);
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
    return value;
  }, [dimensions, value]);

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

  if (error) {
    return (
      <div className="flex items-center gap-1.5 text-xs">
        <span className="text-danger">标签选项加载失败</span>
        {onRetry && (
          <button
            type="button"
            onClick={onRetry}
            className="rounded-pill px-2 py-1 text-meta text-ink-mute transition-colors hover:bg-panel-soft hover:text-ink"
          >
            重试
          </button>
        )}
      </div>
    );
  }

  if (loading && dimensions.length === 0) {
    return (
      <button
        type="button"
        disabled
        className="h-8 rounded-md border border-line bg-panel px-2.5 text-xs text-ink-mute opacity-60"
      >
        标签筛选加载中…
      </button>
    );
  }

  return (
    <div className="relative" ref={rootRef}>
      <div className="flex items-center">
        <button
          type="button"
          aria-haspopup="dialog"
          aria-expanded={open}
          aria-label="按标签筛选"
          onClick={() => setOpen((current) => !current)}
          className={cn(
            'flex h-8 min-w-28 max-w-44 items-center justify-between gap-1.5 rounded-md border px-2.5 text-xs transition-colors',
            value
              ? 'border-primary-line bg-primary-soft/40 text-ink'
              : 'border-line bg-panel text-ink-soft hover:border-line-strong',
          )}
        >
          <span className="truncate">{value ? label : '按标签筛选'}</span>
          <ChevronDown size={12} className="shrink-0 text-ink-mute" />
        </button>
        {value && (
          <button
            type="button"
            aria-label="清除标签筛选"
            title="清除标签筛选"
            onClick={() => onChange(null)}
            className="ml-1 rounded p-0.5 text-ink-mute transition-colors hover:bg-panel-soft hover:text-ink"
          >
            <X size={12} />
          </button>
        )}
      </div>

      {open && (
        <div
          role="dialog"
          aria-label="标签筛选选项"
          className="absolute left-0 top-9 z-30 max-h-72 w-64 overflow-auto rounded-md border border-line bg-panel p-1.5 shadow-lg"
        >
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
                      'flex w-full items-center justify-between rounded px-1.5 py-1 text-left text-meta transition-colors hover:bg-panel-soft',
                      value === dimension.id ? 'text-primary-deep' : 'text-ink-soft',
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
                    className="flex w-full items-center justify-between rounded px-1.5 py-1 text-left text-meta text-ink-soft transition-colors hover:bg-panel-soft"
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
                            'flex w-full items-center justify-between rounded px-1.5 py-1 text-left text-meta transition-colors hover:bg-panel-soft',
                            value === item.id ? 'text-primary-deep' : 'text-ink-soft',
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
          <p className="mt-1 border-t border-line-soft px-1.5 pt-1.5 text-micro text-ink-mute">
            标签筛选只适用于视频；生图不参与
          </p>
        </div>
      )}
    </div>
  );
}
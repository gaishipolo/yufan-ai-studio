import type { ButtonHTMLAttributes, HTMLAttributes, ReactNode } from 'react';
import { cn } from '@/shared/lib/cn';

/** 目录树、管理弹窗、移动选择器共用的缩进步长。 */
export const FOLDER_INDENT_STEP = 14;

interface FolderRowProps {
  depth: number;
  /** 行内的展开/收起按钮或对齐占位，放在可点击区域外。 */
  leading?: ReactNode;
  icon?: ReactNode;
  label: ReactNode;
  /** 自定义输入控件（改名）不要把 label 再包一层 truncate。 */
  inlineLabel?: boolean;
  meta?: ReactNode;
  trailing?: ReactNode;
  selected?: boolean;
  disabled?: boolean;
  onSelect?: () => void;
  rowClassName?: string;
  rowProps?: HTMLAttributes<HTMLDivElement>;
  buttonProps?: ButtonHTMLAttributes<HTMLButtonElement>;
}

/**
 * 目录行的唯一实现。
 *
 * 三处（树导航 / 管理目录 / 移动到…）只决定行里放什么，不再各自维护缩进和
 * 选中/悬停/焦点样式；缩进步长由 `FOLDER_INDENT_STEP` 统一。
 */
export function FolderRow({
  depth,
  leading,
  icon,
  label,
  inlineLabel = false,
  meta,
  trailing,
  selected = false,
  disabled = false,
  onSelect,
  rowClassName,
  rowProps,
  buttonProps,
}: FolderRowProps) {
  const content = (
    <>
      {icon}
      {inlineLabel ? label : <span className="min-w-0 flex-1 truncate">{label}</span>}
      {meta}
      {trailing}
    </>
  );
  const rowClass = cn(
    'flex min-w-0 flex-1 flex-wrap items-center gap-2 rounded-md px-2 py-1.5 text-left text-xs transition-colors',
    selected
      ? 'bg-panel-soft font-semibold text-ink'
      : disabled
        ? 'cursor-not-allowed text-ink-mute opacity-50'
        : 'text-ink-soft hover:bg-panel-soft hover:text-ink',
    'focus-ring',
  );

  return (
    <div
      style={{ paddingLeft: depth * FOLDER_INDENT_STEP }}
      className={cn('flex min-w-0 items-center gap-1.5 rounded-md', rowClassName)}
      {...rowProps}
    >
      {leading}
      {onSelect ? (
        <button
          type="button"
          aria-pressed={selected}
          disabled={disabled}
          onClick={onSelect}
          className={rowClass}
          {...buttonProps}
        >
          {content}
        </button>
      ) : (
        <div className={rowClass}>{content}</div>
      )}
    </div>
  );
}
import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { cn } from '@/shared/lib/cn';

export interface ExplorerMenuItem {
  key: string;
  label: string;
  /** 快捷键提示（只展示，实际按键由页面统一处理） */
  shortcut?: string;
  disabled?: boolean;
  danger?: boolean;
  onSelect: () => void;
}

interface ExplorerContextMenuProps {
  /** 菜单左上角坐标（视口坐标）；null = 关闭 */
  position: { x: number; y: number } | null;
  items: ExplorerMenuItem[];
  onClose: () => void;
}

const MENU_WIDTH = 216;

/**
 * 资源管理器右键菜单：只做「当前这一下」，不常驻。
 *
 * 位置用视口坐标并夹在窗口内；点击外部、按 Escape、滚动或改变窗口大小都会关闭，
 * 避免菜单浮在一个已经滚走的卡片上。
 */
export function ExplorerContextMenu({ position, items, onClose }: ExplorerContextMenuProps) {
  const menuRef = useRef<HTMLDivElement>(null);
  const [adjusted, setAdjusted] = useState({ x: 0, y: 0 });

  /* 先测量再摆位：右/下边缘放不下时向内收，而不是让菜单被裁掉。 */
  useLayoutEffect(() => {
    if (!position) return;
    const height = menuRef.current?.offsetHeight ?? items.length * 30;
    setAdjusted({
      x: Math.max(8, Math.min(position.x, window.innerWidth - MENU_WIDTH - 8)),
      y: Math.max(8, Math.min(position.y, window.innerHeight - height - 8)),
    });
  }, [items.length, position]);

  useEffect(() => {
    if (!position) return undefined;
    menuRef.current?.focus();
    const close = () => onClose();
    const onPointerDown = (event: MouseEvent) => {
      if (menuRef.current && event.target instanceof Node && menuRef.current.contains(event.target)) {
        return;
      }
      onClose();
    };
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        event.stopPropagation();
        onClose();
        return;
      }
      if (event.key !== 'ArrowDown' && event.key !== 'ArrowUp') return;
      event.preventDefault();
      const nodes = Array.from(
        menuRef.current?.querySelectorAll<HTMLElement>('[role="menuitem"]:not([disabled])') ?? [],
      );
      if (nodes.length === 0) return;
      const index = nodes.indexOf(document.activeElement as HTMLElement);
      const next = event.key === 'ArrowDown' ? index + 1 : index - 1;
      nodes[(next + nodes.length) % nodes.length]?.focus();
    };
    window.addEventListener('mousedown', onPointerDown);
    window.addEventListener('keydown', onKeyDown);
    window.addEventListener('scroll', close, true);
    window.addEventListener('resize', close);
    return () => {
      window.removeEventListener('mousedown', onPointerDown);
      window.removeEventListener('keydown', onKeyDown);
      window.removeEventListener('scroll', close, true);
      window.removeEventListener('resize', close);
    };
  }, [onClose, position]);

  if (!position) return null;

  return createPortal(
    <div
      ref={menuRef}
      role="menu"
      aria-label="素材库操作"
      tabIndex={-1}
      style={{ top: adjusted.y, left: adjusted.x, width: MENU_WIDTH }}
      className="fixed z-popover flex flex-col rounded-panel border border-line bg-panel p-1 shadow-pop outline-none"
    >
      {items.map((item) => (
        <button
          key={item.key}
          type="button"
          role="menuitem"
          disabled={item.disabled}
          onClick={() => {
            onClose();
            item.onSelect();
          }}
          className={cn(
            'flex items-center justify-between gap-3 rounded-md px-2.5 py-1.5 text-left text-xs transition-colors focus-ring',
            item.disabled
              ? 'cursor-not-allowed text-ink-mute/60'
              : item.danger
                ? 'text-danger hover:bg-danger-soft'
                : 'text-ink-soft hover:bg-panel-soft hover:text-ink',
          )}
        >
          <span className="min-w-0 truncate">{item.label}</span>
          {item.shortcut && (
            <span className="shrink-0 font-mono text-meta text-ink-mute">{item.shortcut}</span>
          )}
        </button>
      ))}
    </div>,
    document.body,
  );
}
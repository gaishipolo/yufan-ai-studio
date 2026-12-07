import { useEffect, useId, useLayoutEffect, useRef, useState, type ReactNode } from 'react';
import { createPortal } from 'react-dom';
import { X } from 'lucide-react';
import { cn } from '@/shared/lib/cn';

/* 弹窗栈：多层弹窗叠加时，只有**最上面**那个能响应 Escape，也只有它决定 z-index。
   以前这里只有个引用计数，Escape 是每个弹窗各自监听 window —— 两层叠着时按一次
   Escape 会把两层一起关掉，用户填了一半的表单就没了。
   叠层本身不是新需求：「建号弹窗里开「新建角色」」这种场景已经存在，
   只是以前没人把入口摆在弹窗里。 */
const modalStack: symbol[] = [];
let savedOverflow = '';
/* 当前打开的弹窗层（backdrop 元素）。背景与下层弹窗要 inert，
   否则键盘/读屏仍能走到被遮住的页面上。 */
const modalLayers: HTMLElement[] = [];

function syncModalLayers() {
  const top = modalLayers[modalLayers.length - 1];
  /* 只锁页面内容，不锁 Toaster：弹窗里触发的提示仍要能读、能关。
     没有内容容器时退回 #root（测试与嵌入式用法）。 */
  const background =
    document.getElementById('app-content') ?? document.getElementById('root');
  if (background) {
    if (modalLayers.length > 0) background.setAttribute('inert', '');
    else background.removeAttribute('inert');
  }
  for (const layer of modalLayers) {
    if (layer === top) {
      layer.removeAttribute('inert');
    } else {
      layer.setAttribute('inert', '');
    }
  }
}

/** 栈顶弹窗的 z-index 基准；每层往上加 10，保证叠放顺序与 DOM 顺序无关 */
const Z_BASE = 100;

export interface ModalProps {
  open: boolean;
  onClose: () => void;
  title?: ReactNode;
  /** 说明文字（如确认框的 description）的 id，供读屏在打开时一起念出。 */
  describedBy?: string;
  children: ReactNode;
  width?: number;
  className?: string;
  /**
   * 替换另一个弹窗时跳过入场动画：遮罩若从透明重新淡入，
   * 页面会先亮一下再变暗，看起来像闪屏。首次打开仍保留动画。
   */
  instant?: boolean;
}

export function Modal({
  open,
  onClose,
  title,
  describedBy,
  children,
  width = 780,
  className,
  instant = false,
}: ModalProps) {
  const closeRef = useRef(onClose);
  closeRef.current = onClose;

  const dialogRef = useRef<HTMLDivElement>(null);
  const backdropRef = useRef<HTMLDivElement>(null);
  const titleId = useId();
  /* 栈里的身份：同一个弹窗的多次开关要认得出是「同一个」，否则栈会脏。 */
  const selfId = useRef(Symbol('modal'));
  /* 栈位要进 state：z-index 在 render 期就得算出来，不能等 effect 跑完。 */
  const [stackIndex, setStackIndex] = useState(0);

  /* 用 layout effect 而不是 useEffect：栈位必须在**绘制前**算好，
     否则叠层的第一帧会用底层那个的 z-index 画出来，闪一下。 */
  useLayoutEffect(() => {
    if (!open) return undefined;

    /* 局部副本：cleanup 里要用的是「入栈时那个」的身份，
       直接读 `selfId.current` 会被 lint 判成「ref 可能已变」。 */
    const id = selfId.current;
    if (modalStack.length === 0) savedOverflow = document.body.style.overflow;
    modalStack.push(id);
    setStackIndex(modalStack.length - 1);
    document.body.style.overflow = 'hidden';

    return () => {
      const at = modalStack.indexOf(id);
      if (at >= 0) modalStack.splice(at, 1);
      if (modalStack.length === 0) document.body.style.overflow = savedOverflow;
    };
  }, [open]);

  useLayoutEffect(() => {
    if (!open) return undefined;
    const layer = backdropRef.current;
    if (!layer) return undefined;
    modalLayers.push(layer);
    syncModalLayers();
    return () => {
      const at = modalLayers.indexOf(layer);
      if (at >= 0) modalLayers.splice(at, 1);
      syncModalLayers();
    };
  }, [open]);

  useEffect(() => {
    if (!open) return undefined;

    const id = selfId.current;
    const onKeyDown = (e: KeyboardEvent) => {
      /* 只有栈顶响应：下面那层是「背景」，用户按 Esc / Tab 针对的是眼前这层 */
      if (modalStack[modalStack.length - 1] !== id) return;
      if (e.key === 'Escape') {
        closeRef.current();
        return;
      }
      if (e.key !== 'Tab') return;
      const dialog = dialogRef.current;
      if (!dialog) return;
      const focusables = Array.from(
        dialog.querySelectorAll<HTMLElement>(
          'a[href], button:not([disabled]), textarea:not([disabled]), ' +
            'input:not([disabled]), select:not([disabled]), [tabindex]:not([tabindex="-1"])',
        ),
      ).filter(el => el.getAttribute('aria-hidden') !== 'true' && !el.hasAttribute('hidden'));
      if (focusables.length === 0) {
        e.preventDefault();
        dialog.focus();
        return;
      }
      const first = focusables[0]!;
      const last = focusables[focusables.length - 1]!;
      const active = document.activeElement as HTMLElement | null;
      const inside = active !== null && dialog.contains(active);
      if (!inside) {
        e.preventDefault();
        (e.shiftKey ? last : first).focus();
      } else if (e.shiftKey && active === first) {
        e.preventDefault();
        last.focus();
      } else if (!e.shiftKey && active === last) {
        e.preventDefault();
        first.focus();
      }
    };
    window.addEventListener('keydown', onKeyDown);

    /* 焦点进入弹窗、关闭后归还触发元素（CODE_STYLE 3.7） */
    const previouslyFocused = document.activeElement as HTMLElement | null;
    const focusTimer = window.setTimeout(() => dialogRef.current?.focus(), 0);

    return () => {
      window.removeEventListener('keydown', onKeyDown);
      window.clearTimeout(focusTimer);
      previouslyFocused?.focus?.();
    };
  }, [open]);

  if (!open) return null;

  /* z-index 按栈位算：叠层时后开的那个一定在上面，跟它在 DOM 里的位置无关。 */
  const zIndex = Z_BASE + stackIndex * 10;

  return createPortal(
    <div
      ref={backdropRef}
      role="presentation"
      style={{ zIndex }}
      className={cn(
        'fixed inset-0 grid place-items-center overflow-auto bg-scrim/[0.55] p-6 backdrop-blur-[3px]',
        !instant && 'animate-fadeIn',
      )}
      onMouseDown={(e) => {
        if (e.target === e.currentTarget) closeRef.current();
      }}
    >
      <div
        ref={dialogRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby={title ? titleId : undefined}
        aria-describedby={describedBy}
        tabIndex={-1}
        style={{ width }}
        className={cn(
/* 弹窗是「压在台面上的东西」：它靠 shadow-pop 与遮罩浮在别的东西上面，
             半径不参与这件事 —— 圆角刻度里弹窗与白卡同为 4px（rounded-2xl）。
             浮不浮起来看投影，不看圆角。 */
          'max-h-[88vh] max-w-[94vw] overflow-auto rounded-2xl bg-panel shadow-pop',
          !instant && 'animate-popIn',
          'outline-none',
          className,
        )}
      >
        <div className="sticky top-0 z-10 flex items-center justify-between border-b border-line-soft bg-panel px-4.5 py-[15px]">
          <div id={titleId} className="font-serif text-lead font-semibold text-ink">
            {title}
          </div>
          <button
            type="button"
            aria-label="关闭"
            onClick={onClose}
            className="grid h-[26px] w-[26px] place-items-center rounded-lg text-ink-mute transition-colors hover:bg-panel-soft hover:text-ink"
          >
            <X size={15} />
          </button>
        </div>
        {children}
      </div>
    </div>,
    document.body,
  );
}

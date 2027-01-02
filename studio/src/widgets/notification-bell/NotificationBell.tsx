import { useEffect, useId, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { Bell } from 'lucide-react';
import { useInboxSummary, useMarkMessageRead } from '@/entities/inbox/api/inbox.queries';
import type { InboxRecentItem } from '@/entities/inbox/model/types';
import { useCan } from '@/shared/access/use-access';
import { cn } from '@/shared/lib/cn';
import { formatRelative } from '@/shared/lib/format';
import { isKnownRoutePath } from '@/shared/registry/products';
import { useOptionalRegistry } from '@/shared/registry/use-registry';

/** 角标超过 9 条显示 9+，避免两位数把圆点撑变形 */
const MAX_BADGE = 9;

/** 消息与待办页的路由（`inbox` 模块声明，两个应用共用） */
const INBOX_PATH = '/messages';

/**
 * 顶栏铃铛：未读总数 = 未读消息 + 待处理待办。
 *
 * 下拉先看最近 3 条未读（由 `/inbox/summary` 给出），点条目优先跳到它的 `linkUrl`；
 * 链接为空或未命中当前应用注册路由时，回落到消息与待办页对应页签。
 * 「查看全部」进消息与待办页。没有 `inbox:read` 权限时不渲染，也不发请求。
 */
export function NotificationBell() {
  const allowed = useCan('inbox:read');
  const registry = useOptionalRegistry();
  const navigate = useNavigate();
  const { data } = useInboxSummary(allowed);
  const markRead = useMarkMessageRead();

  const [open, setOpen] = useState(false);
  const rootRef = useRef<HTMLDivElement>(null);
  const buttonRef = useRef<HTMLButtonElement>(null);
  const panelId = useId();

  useEffect(() => {
    if (!open) return undefined;

    const onPointerDown = (event: MouseEvent) => {
      if (!rootRef.current?.contains(event.target as Node)) setOpen(false);
    };
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key !== 'Escape') return;
      setOpen(false);
      buttonRef.current?.focus();
    };

    document.addEventListener('mousedown', onPointerDown);
    document.addEventListener('keydown', onKeyDown);
    return () => {
      document.removeEventListener('mousedown', onPointerDown);
      document.removeEventListener('keydown', onKeyDown);
    };
  }, [open]);

  if (!allowed) return null;

  const count = data?.count ?? 0;
  const recent = data?.recent ?? [];
  const badge = count > MAX_BADGE ? `${MAX_BADGE}+` : String(count);

  const openItem = (item: InboxRecentItem) => {
    if (item.kind === 'message') markRead.mutate(item.id);
    setOpen(false);
    if (registry && isKnownRoutePath(registry.routes, item.linkUrl)) {
      navigate(item.linkUrl ?? INBOX_PATH);
      return;
    }
    navigate(item.kind === 'todo' ? `${INBOX_PATH}?tab=todos` : INBOX_PATH);
  };

  return (
    <div ref={rootRef} className="relative">
      <button
        ref={buttonRef}
        type="button"
        onClick={() => setOpen((value) => !value)}
        aria-expanded={open}
        aria-controls={panelId}
        aria-label={count > 0 ? `消息与待办，${count} 条未读` : '消息与待办'}
        className="relative grid h-[30px] w-[30px] place-items-center rounded-full text-ink-soft transition-colors hover:bg-panel-soft hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/70"
      >
        <Bell size={16} aria-hidden />
        {count > 0 && (
          <span
            aria-hidden
            className="absolute -right-0.5 -top-0.5 grid h-[18px] min-w-[18px] place-items-center rounded-full bg-danger px-1 text-micro font-semibold leading-none tabular-nums text-white"
          >
            {badge}
          </span>
        )}
      </button>

      {open && (
        <div
          id={panelId}
          className="absolute right-0 top-[calc(100%+8px)] z-50 w-[300px] overflow-hidden rounded-xl border border-line-soft bg-panel shadow-pop animate-popIn"
        >
          <div className="flex items-center justify-between border-b border-line-soft px-3 py-2.5">
            <span className="text-xs font-semibold text-ink">消息与待办</span>
            {count > 0 && (
              <span className="text-meta tabular-nums text-ink-mute">{count} 条未读</span>
            )}
          </div>

          {recent.length === 0 ? (
            <p className="px-3 py-6 text-center text-meta text-ink-mute">暂无未读</p>
          ) : (
            <ul className="divide-y divide-line-soft">
              {recent.map((item) => (
                <li key={`${item.kind}:${item.id}`}>
                  <button
                    type="button"
                    onClick={() => openItem(item)}
                    className="flex w-full items-start gap-2 px-3 py-2.5 text-left transition-colors hover:bg-panel-soft"
                  >
                    <span
                      className={cn(
                        'mt-0.5 shrink-0 rounded-xs px-1.5 py-0.5 text-micro',
                        'bg-panel-soft text-ink-mute',
                      )}
                    >
                      {item.kind === 'todo' ? '待办' : '消息'}
                    </span>
                    <span className="min-w-0 flex-1">
                      <span className="block truncate text-xs text-ink">{item.title}</span>
                      <span className="mt-0.5 block text-micro text-ink-mute">
                        {formatRelative(item.createdAt)}
                      </span>
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          )}

          <button
            type="button"
            onClick={() => {
              setOpen(false);
              navigate(INBOX_PATH);
            }}
            className="block w-full border-t border-line-soft px-3 py-2.5 text-center text-xs text-primary transition-colors hover:bg-panel-soft focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/70"
          >
            查看全部
          </button>
        </div>
      )}
    </div>
  );
}

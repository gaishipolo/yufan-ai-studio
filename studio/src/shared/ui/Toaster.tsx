import { AlertTriangle, CheckCircle2, Info, X, XCircle } from 'lucide-react';
import { cn } from '@/shared/lib/cn';
import { useToastStore, type ToastTone } from '@/shared/lib/toast';

const MAX_VISIBLE = 4;

const TONE_META: Record<
  ToastTone,
  { className: string; Icon: typeof Info; label: string }
> = {
  info: { className: 'bg-stage/90 text-white border border-gold-line', Icon: Info, label: '提示' },
  success: { className: 'bg-ok-deep/95 text-white border border-ok-line/40', Icon: CheckCircle2, label: '成功' },
  warning: { className: 'bg-warn-deep/95 text-white border border-warn-line/40', Icon: AlertTriangle, label: '警告' },
  error: { className: 'bg-danger/95 text-white border border-danger-line/40', Icon: XCircle, label: '错误' },
};

export function Toaster() {
  const items = useToastStore((s) => s.items);
  const dismiss = useToastStore((s) => s.dismiss);
  const pause = useToastStore((s) => s.pause);
  const resume = useToastStore((s) => s.resume);

  if (!items.length) return null;

  return (
    <div
      /* 避开 60px 玻璃顶栏，防止通知浮层遮挡品牌名与产品切换器 */
      className="pointer-events-none fixed left-1/2 top-[74px] z-toast flex w-[min(92vw,560px)] -translate-x-1/2 flex-col gap-2"
    >
      {items.slice(-MAX_VISIBLE).map((item) => {
        const { className, Icon, label } = TONE_META[item.tone];
        return (
          <div
            key={item.id}
            role={item.tone === 'error' ? 'alert' : 'status'}
            data-tone={item.tone}
            onMouseEnter={() => pause(item.id)}
            onMouseLeave={() => resume(item.id)}
            onFocus={() => pause(item.id)}
            onBlur={(event) => {
              if (!event.currentTarget.contains(event.relatedTarget as Node | null)) {
                resume(item.id);
              }
            }}
            className={cn(
              'animate-popIn pointer-events-auto flex w-full items-start gap-2.5 rounded-xl px-4 py-2.5 text-xs shadow-pop backdrop-blur-xl',
              className,
            )}
          >
            <Icon size={15} className="mt-0.5 shrink-0 opacity-90" aria-hidden />
            <span className="min-w-0 flex-1">
              <span className="sr-only">{label}：</span>
              {item.message}
            </span>
            {item.action && (
              <button
                type="button"
                onClick={() => {
                  dismiss(item.id);
                  item.action?.onClick();
                }}
                className="shrink-0 whitespace-nowrap rounded-xs bg-white/15 px-2.5 py-0.5 text-meta font-medium transition-colors hover:bg-white/25"
              >
                {item.action.label}
              </button>
            )}
            <button
              type="button"
              aria-label="关闭提示"
              onClick={() => dismiss(item.id)}
              className="shrink-0 rounded-full p-0.5 opacity-65 transition-opacity hover:opacity-100"
            >
              <X size={13} />
            </button>
          </div>
        );
      })}
    </div>
  );
}

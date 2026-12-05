import type { ReactNode } from 'react';
import { RotateCcw } from 'lucide-react';
import { Button } from '@/shared/ui';

interface DebugPanelShellProps {
  ariaLabel: string;
  title: string;
  status?: ReactNode;
  onRestore: () => void;
  restoreDisabled?: boolean;
  children: ReactNode;
}

/** 标题 + 生产配置摘要 + 恢复按钮 + 业务表单。 */
export function DebugPanelShell({
  ariaLabel,
  title,
  status,
  onRestore,
  restoreDisabled,
  children,
}: DebugPanelShellProps) {
  return (
    <section
      className="rounded-card border border-line-soft bg-panel p-4"
      aria-label={ariaLabel}
    >
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <h2 className="text-body font-medium text-ink">{title}</h2>
          {status && (
            <p className="mt-1 font-mono text-micro text-ink-mute">{status}</p>
          )}
        </div>
        <Button
          size="sm"
          variant="ghost"
          onClick={onRestore}
          disabled={restoreDisabled}
        >
          <RotateCcw size={13} /> 恢复已保存
        </Button>
      </div>
      {children}
    </section>
  );
}
import type { MixcutVoiceoverStatusOut } from '@/shared/api/schema';
import { cn } from '@/shared/lib/cn';
import { Button, Notice } from '@/shared/ui';

/**
 * 语音转写自动准备提示（ADR-0017 D11）：进度行或失败 Notice + 重试。
 *
 * 不再提供手动准备入口；转写由页面在需要时自动触发，
 * 失败后由用户显式重试（`failed>0` 时带 `retryFailed=true` 重试失败素材）。
 */
export function AsrAutoNotice({
  status,
  error,
  onRetry,
  className,
}: {
  status: MixcutVoiceoverStatusOut | null;
  error: string;
  onRetry: (retryFailed: boolean) => void;
  className?: string;
}) {
  const failed = status?.failed ?? 0;
  if (error || failed > 0) {
    return (
      <Notice tone="error" title="语音转写失败" className={className}>
        <div className="flex flex-wrap items-center gap-2">
          <span>{error || `有 ${failed} 条素材语音转写失败`}</span>
          <Button size="sm" onClick={() => onRetry(failed > 0)}>
            重试
          </Button>
        </div>
      </Notice>
    );
  }
  const total = Math.max(0, (status?.total ?? 0) - (status?.noAudio ?? 0));
  const succeeded = status?.succeeded ?? 0;
  return (
    <p role="status" className={cn('text-meta text-ink-mute', className)}>
      {status
        ? `正在自动转写语音（已转写 ${succeeded}/${total}）…`
        : '正在自动转写语音…'}
    </p>
  );
}

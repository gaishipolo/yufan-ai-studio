import type { MixcutVoiceoverStatusOut } from '@/shared/api/schema';
import { Button, Notice } from '@/shared/ui';
import { type VoiceoverMode } from '../model/voiceover';
import { type VoiceoverPreparation } from './useVoiceoverPreparation';

const FAILED_PREVIEW = 5;

function Metric({ label, value }: { label: string; value: number }) {
  return (
    <div className="flex items-baseline justify-between gap-2">
      <span className="text-ink-mute">{label}</span>
      <span className="font-mono tabular-nums text-ink">{value}</span>
    </div>
  );
}

/**
 * 口播转写准备面板（受控展示组件）。
 *
 * 轮询与状态全部由 `useVoiceoverPreparation` 驱动；面板只负责渲染与触发
 * `run(retryFailed)`。`voiceover === 'off'` 时不渲染。状态区固定高度，
 * 计数变化不推动下方表单。
 */
export function MixcutVoiceoverPanel({
  productId,
  voiceover,
  preparation,
}: {
  productId?: string;
  voiceover: VoiceoverMode;
  preparation: VoiceoverPreparation;
}) {
  if (voiceover === 'off') return null;

  const { status, error, polling, pending, run } = preparation;

  const failedIds = (status?.failedAssetIds ?? []).slice(0, FAILED_PREVIEW);
  const failedCount = status?.failed ?? 0;
  const failedMore = Math.max(0, failedCount - failedIds.length);
  const ready = status?.ready === true;

  return (
    <div className="flex flex-col gap-2 rounded-md border border-line-soft bg-panel-soft px-3 py-2 text-xs">
      <div className="flex flex-wrap items-center gap-2">
        <span className="font-semibold text-ink-soft">口播转写</span>
        <Button
          size="sm"
          disabled={!productId || pending}
          loading={pending}
          onClick={() => run(false)}
        >
          准备口播转写
        </Button>
        <span className="text-meta text-ink-mute">
          提交将只使用已转写素材；未准备会少条
        </span>
      </div>

      {!productId && (
        <p className="text-meta text-ink-mute">先选择产品，才能准备口播转写。</p>
      )}
      {error && (
        <Notice tone="error" title="准备口播转写失败">
          {error}
        </Notice>
      )}

      {/* 固定高度 + 内部滚动：轮询计数、失败列表变化都不推动下方表单。 */}
      <div
        data-testid="voiceover-status"
        aria-live="polite"
        className="h-32 overflow-auto rounded-sm bg-panel px-3 py-2 text-meta"
      >
        {!status ? (
          <p className="text-ink-mute">尚未准备口播转写；首次使用请先准备。</p>
        ) : (
          <StatusBody
            status={status}
            polling={polling}
            ready={ready}
            failedCount={failedCount}
            failedIds={failedIds}
            failedMore={failedMore}
            productId={productId}
            pending={pending}
            onRetry={() => run(true)}
          />
        )}
      </div>
    </div>
  );
}

function StatusBody({
  status,
  polling,
  ready,
  failedCount,
  failedIds,
  failedMore,
  productId,
  pending,
  onRetry,
}: {
  status: MixcutVoiceoverStatusOut;
  polling: boolean;
  ready: boolean;
  failedCount: number;
  failedIds: string[];
  failedMore: number;
  productId?: string;
  pending: boolean;
  onRetry: () => void;
}) {
  return (
    <div className="flex flex-col gap-1.5">
      <div className="grid grid-cols-2 gap-x-4 gap-y-1 sm:grid-cols-4">
        <Metric label="总数" value={status.total ?? 0} />
        <Metric label="成功" value={status.succeeded ?? 0} />
        <Metric label="待转写" value={status.pending ?? 0} />
        <Metric label="进行中" value={status.running ?? 0} />
        <Metric label="失败" value={status.failed ?? 0} />
        <Metric label="无音轨" value={status.noAudio ?? 0} />
        <Metric label="本次入队" value={status.enqueued ?? 0} />
      </div>
      <p className={ready ? 'text-ok' : 'text-ink-mute'}>
        {ready
          ? '已就绪，可以提交'
          : polling
            ? '正在准备，每 2 秒自动刷新…'
            : failedCount > 0
              ? '有转写失败，重试后继续'
              : '未就绪'}
      </p>
      {(status.noAudio ?? 0) > 0 && (
        <p className="text-ink-mute">
          无音轨素材 {status.noAudio} 条不参与口播判重。
        </p>
      )}
      {failedIds.length > 0 && (
        <p className="break-all text-ink-mute">
          失败素材：{failedIds.join('、')}
          {failedMore > 0 ? ` 等 ${failedMore} 条` : ''}
        </p>
      )}
      {failedCount > 0 && (
        <Button
          size="sm"
          variant="ghost"
          disabled={!productId || pending}
          onClick={onRetry}
        >
          重试失败
        </Button>
      )}
    </div>
  );
}
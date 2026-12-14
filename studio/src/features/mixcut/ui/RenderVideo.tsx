import type { MixcutRenderOut } from '@/shared/api/schema';
import { useMixcutRenderVideo } from '@/entities/mixcut/api/task';
import { Button } from '@/shared/ui';

/**
 * 临时成片播放器：把「没有 URL / 正在加载 / 加载失败 / 可播放」四种情况
 * 都说清楚，不再用 `return null` 留一块空白。
 */
export function RenderVideo({ render }: { render: MixcutRenderOut }) {
  const { url, isPending, isError, refetch } = useMixcutRenderVideo(
    render.videoUrl ? render.id : null,
  );

  if (!render.videoUrl) {
    return (
      <div className="mt-1.5 flex aspect-video w-full items-center justify-center rounded-md bg-panel-soft text-xs text-ink-mute">
        这次生成没有可播放的临时视频
      </div>
    );
  }

  if (isError) {
    return (
      <div className="mt-1.5 flex aspect-video w-full flex-col items-center justify-center gap-2 rounded-md bg-panel-soft text-xs text-ink-mute">
        <span>成片加载失败，可能已被清理或网络中断。</span>
        <Button size="sm" onClick={() => void refetch()}>
          重试
        </Button>
      </div>
    );
  }

  if (isPending || !url) {
    return (
      <div
        role="status"
        aria-label="正在加载成片"
        className="mt-1.5 flex aspect-video w-full items-center justify-center rounded-md bg-panel-soft text-xs text-ink-mute"
      >
        正在加载成片…
      </div>
    );
  }

  return (
    <video
      src={url}
      controls
      playsInline
      className="mt-1.5 aspect-video w-full rounded-md bg-black"
    >
      <track kind="captions" />
    </video>
  );
}

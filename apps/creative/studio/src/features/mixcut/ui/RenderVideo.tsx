import type { MixcutRenderOut } from '@/shared/api/schema';
import { useMixcutCutVideo, useMixcutRenderVideo } from '@app/entities/mixcut/api/task';
import { Button } from '@/shared/ui';

interface RenderVideoProps {
  /** 待审/临时成片：走 render 临时文件接口。 */
  render?: MixcutRenderOut | null;
  /** 已通过成片：按 cut 走混剪域成片通道（可读资产库存档，不查资产库 ACL）。 */
  cutId?: string | null;
  /** 挂载后自动播放（由用户的点击触发时使用）。 */
  autoPlay?: boolean;
}

/**
 * 成片播放器：把「没有 URL / 正在加载 / 加载失败 / 可播放」四种情况
 * 都说清楚，不再用 `return null` 留一块空白。
 */
export function RenderVideo({ render, cutId, autoPlay = false }: RenderVideoProps) {
  const renderQuery = useMixcutRenderVideo(render?.videoUrl ? render.id : null);
  const cutQuery = useMixcutCutVideo(cutId ?? null);
  const active = cutId ? cutQuery : renderQuery;
  const { url, isPending, isError, refetch, error } = active;

  if (!cutId && !render?.videoUrl) {
    return (
      <div className="mt-1.5 flex aspect-video w-full items-center justify-center rounded-md bg-panel-soft text-xs text-ink-mute">
        这次生成没有可播放的临时视频
      </div>
    );
  }

  if (isError) {
    return (
      <div className="mt-1.5 flex aspect-video w-full flex-col items-center justify-center gap-2 rounded-md bg-panel-soft text-xs text-ink-mute">
        <span>
          {error instanceof Error && error.message
            ? error.message
            : '成片加载失败，可能已被清理或网络中断。'}
        </span>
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
      autoPlay={autoPlay}
      className="mt-1.5 aspect-video w-full rounded-md bg-black"
    >
      <track kind="captions" />
    </video>
  );
}

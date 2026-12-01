import type { MixcutRenderOut } from '@/shared/api/schema';
import { useMixcutRenderVideo } from '@/entities/mixcut/api/mixcut.queries';

export function RenderVideo({ render }: { render: MixcutRenderOut }) {
  const { url } = useMixcutRenderVideo(render.videoUrl ? render.id : null);
  if (!url) return null;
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
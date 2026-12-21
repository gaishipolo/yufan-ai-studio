import { useMixcutAssetDetail, useMixcutAssetVideo } from '@app/entities/mixcut/api/mixcut.queries';
import { formatDuration } from '@/shared/lib/format';
import { Modal, Notice, ProtectedCoverImage } from '@/shared/ui';

interface AssetPreviewModalProps {
  open: boolean;
  referenceId: string | null;
  onClose: () => void;
}

/** 只读预览：视频直接播，图片放大看；编辑入口仍在卡片底部的编辑按钮。 */
export function AssetPreviewModal({ open, referenceId, onClose }: AssetPreviewModalProps) {
  const detail = useMixcutAssetDetail(open ? referenceId : null);
  const asset = detail.data;
  const video = useMixcutAssetVideo(
    open && asset?.kind === 'video' && asset.valid ? (asset.streamUrl ?? null) : null,
  );

  return (
    <Modal
      open={open}
      onClose={onClose}
      title={asset?.kind === 'video' ? '播放素材' : '素材预览'}
      width={960}
    >
      <div className="flex flex-col gap-3 p-4.5">
        {/* 失败态必须盖住「加载中」：请求已经结束，再转圈就是骗人 */}
        {detail.isError ? (
          <Notice tone="error" title="素材读取失败">
            {detail.error instanceof Error ? detail.error.message : '读取失败'}
          </Notice>
        ) : !asset ? (
          <p className="py-16 text-center text-xs text-ink-mute">加载中…</p>
        ) : (
          <>
            {asset.kind === 'video' && asset.valid && video.url ? (
              <video
                src={video.url}
                controls
                autoPlay
                muted
                playsInline
                className="max-h-[70vh] w-full rounded-md bg-black"
              >
                <track kind="captions" />
              </video>
            ) : (
              <ProtectedCoverImage
                src={asset.coverUrl ?? undefined}
                seed={asset.libraryAssetId}
                alt={asset.name}
                className="aspect-video max-h-[70vh] w-full rounded-md"
              />
            )}
            <div className="flex items-center justify-between gap-3">
              <span className="min-w-0 truncate text-sm font-semibold text-ink">
                {asset.name}
              </span>
              <span className="shrink-0 text-meta text-ink-mute">
                {asset.kind === 'video' ? '视频' : '图片'}
                {asset.durationSec ? ` · ${formatDuration(asset.durationSec)}` : ''}
                {asset.valid ? '' : ' · 已失效'}
              </span>
            </div>
          </>
        )}
      </div>
    </Modal>
  );
}
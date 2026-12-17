import { useLibraryLargePreview } from '@/entities/library/api/library.queries';
import { HoverPreview } from '@/shared/ui/HoverPreview';
import { useHoverPreviewArmed } from '@/shared/ui/useHoverPreview';

export {
  HOVER_PREVIEW_DELAY_MS,
  HOVER_PREVIEW_MAX_HEIGHT,
  HOVER_PREVIEW_WIDTH,
} from '@/shared/ui/HoverPreview';

/**
 * 悬浮大图（素材版）：鼠标停在缩略图上时，在旁边浮出能看清细节的那一张。
 *
 * 网格里的缩略图用的是封面（后端 `create_preview` 缩到 360×240），
 * 在几十像素的格子里只剩色块 —— 产品图的走线、缝线、logo 全看不清。
 * 用户挑素材靠的是「看清再选」，所以另备一档长边 1280 的派生图。
 *
 * 延迟、贴边翻转、`pointer-events-none` 不接管点击由 `HoverPreview` 统一提供；
 * 这里只负责「悬停够久才去拉大图字节」这一件事。
 */

export interface AssetHoverPreviewProps {
  /** 悬停中的资产 id。`null` = 没有悬停任何一张（浮层不出现）。 */
  assetId: string | null;
  /** 素材名：浮层底部给一行标题，鼠标悬停时也能确认是哪一条 */
  name?: string;
  /**
   * 原图的宽高（像素）。用来算浮层该有多高。
   *
   * **必须传**：竖图（三视图 720×1280）与横图要占的高度差好几倍，
   * 一刀切限高就会把竖图裁掉一半 —— 而用户悬浮恰恰是为了看全图。
   * 列表出参本来就带 `width` / `height`，直接传，不用探尺寸。
   */
  width?: number | null;
  height?: number | null;
  /** 鼠标位置（视口坐标）—— 浮层跟着它走 */
  pointer: { x: number; y: number } | null;
  /** 浮层宽。默认 `HOVER_PREVIEW_WIDTH`。 */
  boxWidth?: number;
}

export function AssetHoverPreview({
  assetId,
  name,
  width: assetWidth,
  height: assetHeight,
  pointer,
  boxWidth,
}: AssetHoverPreviewProps) {
  const armed = useHoverPreviewArmed(assetId);

  /* 只有浮层真的要显示时才取字节：网格里几十张图，
     悬停一张才拉那一张 —— `enabled` 跟着 `armed` 走。 */
  const large = useLibraryLargePreview(assetId, armed);

  return (
    <HoverPreview
      src={assetId && armed ? large.url : undefined}
      name={name}
      width={assetWidth}
      height={assetHeight}
      pointer={pointer}
      boxWidth={boxWidth}
    />
  );
}

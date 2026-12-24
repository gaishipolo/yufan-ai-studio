import { useEffect, useRef } from 'react';
import { createPortal } from 'react-dom';
import {
  HOVER_PREVIEW_MAX_HEIGHT,
  HOVER_PREVIEW_WIDTH,
} from './useHoverPreview';

export {
  HOVER_PREVIEW_DELAY_MS,
  HOVER_PREVIEW_MAX_HEIGHT,
  HOVER_PREVIEW_WIDTH,
} from './useHoverPreview';

/**
 * 悬浮大图：鼠标停在缩略图上时，在旁边浮出能看清细节的那一张。
 *
 * ## 为什么需要它
 *
 * 网格里的缩略图只有几十像素，产品图的走线、缝线、logo 全看不清。
 * 用户挑素材 / 挑候选帧靠的是「看清再选」，所以悬停时另浮一张大图。
 *
 * ## 三个不肯让步的点
 *
 * 1. **点一下仍然是选中**。浮层是 `pointer-events-none`：它绝不接管点击，
 *    鼠标事件穿透到下面的缩略图，用户不需要「先关掉浮层再点」。
 * 2. **浮层不挡路**。贴着鼠标显示，靠近视口右/下边缘时翻转方向，
 *    免得图被裁掉一半。
 * 3. **不许在鼠标快速划过时狂发请求**。悬停有延迟（`HOVER_PREVIEW_DELAY_MS`），
 *    移开立即撤销 —— 划过一排格子不该产生十几个请求。
 *
 * 本组件只负责「有图（src）才浮出来」；字节从哪来由调用方决定：
 * 素材网格走 `AssetHoverPreview`（悬停才拉长边 1280 的派生图），
 * 替换帧候选直接用缩略图已经在手的同一个 object URL，不重复发请求。
 */

/** 浮层与鼠标的间距 */
const OFFSET = 16;

export interface HoverPreviewVideo {
  /** 要播放的视频地址（镜头详情页传主播放器地址） */
  src: string;
  /** 镜头起止时间（秒）：进入后跳到 startSec，播到 endSec 自动回到 startSec 循环 */
  startSec: number;
  endSec: number;
}

export interface HoverPreviewProps {
  /** 要大图显示的地址（object URL / blob URL）。没有图时不渲染浮层。 */
  src?: string;
  /** 可选：悬停时自动循环播放的镜头片段（静音）；不传则只显示大图 */
  video?: HoverPreviewVideo | null;
  /** 浮层底部给一行标题，鼠标悬停时也能确认是哪一条 */
  name?: string;
  /**
   * 原图的宽高（像素）。用来算浮层该有多高。
   *
   * **必须传**：竖图（三视图 720×1280）与横图要占的高度差好几倍，
   * 一刀切限高就会把竖图裁掉一半 —— 而用户悬浮恰恰是为了看全图。
   */
  width?: number | null;
  height?: number | null;
  /** 鼠标位置（视口坐标）—— 浮层跟着它走 */
  pointer: { x: number; y: number } | null;
  /** 浮层宽。默认 `HOVER_PREVIEW_WIDTH`。 */
  boxWidth?: number;
}

/**
 * 悬停时的镜头视频：静音自动播，播到镜头结束点回到起点循环。
 * 浏览器拦截自动播放时 poster 兜底显示关键帧大图；指针在浮层外（pointer-events-none），
 * 移开缩略图整块卸载，视频随之暂停。
 */
function HoverVideo({
  video,
  poster,
  height,
  objectFit,
}: {
  video: HoverPreviewVideo;
  poster: string;
  height: number;
  objectFit: 'contain' | 'cover';
}) {
  const ref = useRef<HTMLVideoElement | null>(null);

  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const start = Math.max(0, video.startSec);
    const end = video.endSec > start ? video.endSec : null;
    const restart = () => {
      try {
        el.currentTime = start;
      } catch {
        /* 元数据未就绪时赋值可能失败，等 loadedmetadata 再跳 */
      }
      try {
        const played = el.play();
        if (played && typeof played.catch === 'function') played.catch(() => {});
      } catch {
        /* jsdom / 自动播放被拦截：保留 poster */
      }
    };
    const onMeta = () => restart();
    const onTime = () => {
      if (end !== null && el.currentTime >= end - 0.03) restart();
    };
    el.addEventListener('loadedmetadata', onMeta);
    el.addEventListener('timeupdate', onTime);
    el.addEventListener('ended', onMeta);
    if (el.readyState >= 1) onMeta();
    return () => {
      el.removeEventListener('loadedmetadata', onMeta);
      el.removeEventListener('timeupdate', onTime);
      el.removeEventListener('ended', onMeta);
      try {
        el.pause();
      } catch {
        /* 卸载瞬间暂停失败可忽略 */
      }
    };
  }, [video.src, video.startSec, video.endSec]);

  return (
    <video
      ref={ref}
      src={video.src}
      poster={poster}
      muted
      autoPlay
      playsInline
      preload="auto"
      aria-hidden
      className="block w-full rounded-t-xl bg-black"
      style={{ height, objectFit }}
    />
  );
}

export function HoverPreview({
  src,
  video,
  name,
  width: assetWidth,
  height: assetHeight,
  pointer,
  boxWidth = HOVER_PREVIEW_WIDTH,
}: HoverPreviewProps) {
  if (!src || !pointer) return null;

  /*
   * 竖图不能一刀切限高：高度由**原图比例**算，不是由大图算 ——
   * 大图长边就是 1280，比例与原图一致，所以两者等价。
   */
  const ratio = assetWidth && assetHeight ? assetWidth / assetHeight : 1;
  /* 取整：亚像素高度会让浏览器按小数排版，边缘发虚。 */
  const naturalHeight = Math.round(boxWidth / ratio);
  /* 只有真的超高才限：限了仍然用 contain，图片完整显示（两侧留白），
     不会像 cover 那样把上下裁掉。 */
  const capped = naturalHeight > HOVER_PREVIEW_MAX_HEIGHT;
  const shownHeight = capped ? HOVER_PREVIEW_MAX_HEIGHT : naturalHeight;

  /* 贴边翻转：右边放不下就往左放，下边放不下就往上放。
     算的是**浮层的右/下边缘**能不能进视口，不是中心点。
     下边用实际显示高度（`shownHeight`），不是最大高度 —— 否则矮图
     会被判定成「放不下」，无缘无故往上翻。 */
  const viewportWidth = typeof window === 'undefined' ? 1024 : window.innerWidth;
  const viewportHeight = typeof window === 'undefined' ? 768 : window.innerHeight;
  const flipLeft = pointer.x + OFFSET + boxWidth > viewportWidth - 8;
  const flipUp = pointer.y + OFFSET + shownHeight > viewportHeight - 8;
  let left = flipLeft ? pointer.x - OFFSET - boxWidth : pointer.x + OFFSET;
  let top = flipUp ? pointer.y - OFFSET - shownHeight : pointer.y + OFFSET;

  /* 上下都放不下时（竖图比视口还高、鼠标又在中间）：
     贴到视口顶边，**不要**让它跑到视口外面去 ——
     负坐标的浮层上半截看不见，用户看到的是「图少了一截」，
     比「图小一点」更难解释。 */
  if (top < 8) top = 8;
  if (top + shownHeight > viewportHeight - 8) {
    top = Math.max(8, viewportHeight - 8 - shownHeight);
  }
  /* 左右同理：贴边而不是出屏 */
  if (left < 8) left = 8;
  if (left + boxWidth > viewportWidth - 8) {
    left = Math.max(8, viewportWidth - 8 - boxWidth);
  }

  return createPortal(
    <div
      /* `pointer-events-none`：浮层绝不接管点击，点一下仍然是选中。 */
      className="pointer-events-none fixed z-popover rounded-xl border border-line-soft bg-panel shadow-float animate-fadeIn"
      style={{ left, top, width: boxWidth }}
      aria-hidden
    >
      {video?.src ? (
        <HoverVideo
          video={video}
          poster={src}
          height={shownHeight}
          objectFit={capped ? 'contain' : 'cover'}
        />
      ) : (
        <img
          src={src}
          alt={name ?? ''}
          className="block w-full rounded-t-xl bg-white"
          style={{ height: shownHeight, objectFit: capped ? 'contain' : 'cover' }}
        />
      )}
      {name && (
        <div className="truncate border-t border-line-soft px-2.5 py-1.5 text-micro text-ink-soft">
          {name}
        </div>
      )}
    </div>,
    document.body,
  );
}

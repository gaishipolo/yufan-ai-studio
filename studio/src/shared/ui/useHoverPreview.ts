import { useEffect, useRef, useState } from 'react';

/** 浮层宽度（px）。比网格格子的 3 倍略小，够看清又不至于盖满半个屏幕。 */
export const HOVER_PREVIEW_WIDTH = 320;
/**
 * 浮层最大高度。
 *
 * **这个数是按「竖图要能看全」定的**：产品三视图是竖长图（720×1280），
 * 320 宽按比例是 569px 高。上限低于它，竖图就只能看上面半截 ——
 * 而用户悬浮恰恰是为了看「背面长什么样」，裁掉等于没做这个功能。
 *
 * 600 够放下标准三视图（569px），同时占 900px 视口的 67%，网格还在旁边看得见。
 * 再高的图（极长竖图）会被限高并用 contain 完整显示（两侧留白，不裁）。
 */
export const HOVER_PREVIEW_MAX_HEIGHT = 600;
/** 鼠标停住多久才出图。快速划过不触发。 */
export const HOVER_PREVIEW_DELAY_MS = 220;

/**
 * 悬停延迟：`activeKey` 连续 `HOVER_PREVIEW_DELAY_MS` 不变才返回 `true`；
 * 变成 `null` 立即撤销。
 *
 * 计时器只认 `activeKey`，**不认 pointer**。鼠标一动 pointer 就变新对象，
 * 计时器跟着重置的话，图永远出不来（用户得把鼠标钉在原地不动，等于不让用）。
 */
export function useHoverPreviewArmed(activeKey: string | null): boolean {
  const [armed, setArmed] = useState(false);
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);

  useEffect(() => {
    if (!activeKey) {
      setArmed(false);
      if (timer.current) {
        clearTimeout(timer.current);
        timer.current = undefined;
      }
      return undefined;
    }
    timer.current = setTimeout(() => setArmed(true), HOVER_PREVIEW_DELAY_MS);
    return () => {
      if (timer.current) {
        clearTimeout(timer.current);
        timer.current = undefined;
      }
    };
  }, [activeKey]);

  return armed;
}

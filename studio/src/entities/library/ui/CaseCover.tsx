import { ImageOff } from 'lucide-react';
import { cn } from '@/shared/lib/cn';
import { AssetPreview } from './AssetPreview';
import { CoverImage } from '@/shared/ui';

/**
 * 展示案例封面：有案例给图（视频悬停自动播），没有就是兜底渐变 + 「暂无案例」。
 *
 * 模板库的卡片和模板库列表里的卡片必须长得一样 —— 同一张模板在两个页面上是
 * 两种封面，用户会以为其中一边没加载出来。空态也不摆虚线框：那圈虚线比图还显眼，
 * 还会被读成"加载失败"。
 *
 * 2026-12-05 视觉重做时按这条决定**只把占位调轻**（去掉图标圆底座、字改淡），
 * 没有改成虚线框 —— 提案里的「虚线版面占位稿」与这条既有决定相反，没采纳。
 */
export function CaseCover({
  assetId,
  seed,
  className,
  hoverPlay,
  active,
}: {
  assetId: string | null | undefined;
  /** 兜底渐变的种子，传模板 key：同一张模板每次都同一个色，不会闪 */
  seed: string;
  className?: string;
  /** 视频卡片：鼠标移上去自动静音循环，取流只在 hover 时发生 */
  hoverPlay?: boolean;
  /** 悬停态由卡片控制（整张卡进/出），不传则由封面自己监听 */
  active?: boolean;
}) {
  if (!assetId) {
    return (
      <div className={cn('relative overflow-hidden', className)}>
        <CoverImage seed={seed || 'template'} className="h-full w-full" />
        {/* 占位只调轻，不改语义：虚线框那圈线比图还显眼，还会被读成「加载失败」
            （这条是既有决定，见本文件头注释）。所以保留渐变底，但不再给图标套一圈
            底座 —— 那圈底座正是「灰盒」的来源。 */}
        <span className="absolute inset-0 flex flex-col items-center justify-center gap-1 text-ink-mute">
          <ImageOff size={12} />
          <span className="text-micro tracking-wide">暂无案例</span>
        </span>
      </div>
    );
  }
  return (
    <AssetPreview
      assetId={assetId}
      className={className}
      {...(hoverPlay ? {hoverPlay: true} : {})}
      {...(active === undefined ? {} : {active})}
    />
  );
}

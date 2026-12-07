import type { ReactNode } from 'react';
import { cn } from '@/shared/lib/cn';
import { CoverImage } from './CoverImage';

/**
 * 纸卡：全站内容卡片的共同语言。
 *
 * 之前每个页面各写各的卡：任务卡有状态角标与封面下缘的斜纹带，资产卡用渐变条
 * 压类型名，镜头库把时长做成右上角的药丸，分镜库什么角标都没有。同一屏里摆着
 * 两种卡，就看得出是两次做的 —— 扫一屏的卡片，角标的位置、字、形状都不一样。
 *
 * 这里定下三件事，各页照着摆：
 * - **左上角 = 状态或类型**（`CardBadge`）：墨块 = 已落定，朱红 = 需要注意，
 *   描边空心 = 排队/在等或只是类型说明。
 * - **右下角 = 规格数据**（等宽 + tabular）：画幅、时长、尺寸、比例。数据用等宽字，
 *   一列数字才能竖着扫。
 * - **标题 = 衬线 16px**（`text-num`）：与 13px 正文差一档，标题才立得住。
 *
 * 不做的事：不改信息架构，不动各页的操作区与勾选逻辑 —— 卡片壳只管「长什么样」。
 */

/** 角标的语气：墨块 / 朱红 / 描边空心。 */
export type CardBadgeTone =
  /** 墨块 = 已落定（纸面上也是墨块反白，与页面级页签同一语言）。 */
  | 'ink'
  /** 朱红实心 = 需要你注意（正在跑）。 */
  | 'brand'
  /** 深朱红 = 坏了。 */
  | 'danger'
  /** 描边虚线 = 还在等（只用于压在封面上）。 */
  | 'quiet'
  /** 半透明暗场 = 兜底：后端冒出没见过的状态时，至少能看见（只用于压封面）。 */
  | 'muted'
  /** 纸面描边 = 中性说明（来源、类型），压在浅色纸上用。 */
  | 'outline'
  /** 纸面朱红描边 = 纸面上也要喊一句（未配置、有问题）。 */
  | 'brandOutline'
  /** 纸面淡描边 = 弱化状态（已停用、不适用）。 */
  | 'faint';

const BADGE_TONE: Record<CardBadgeTone, string> = {
  ink: 'bg-primary text-white',
  brand: 'bg-brand text-white',
  danger: 'bg-brand-deep text-white',
  quiet: 'border border-dashed border-white/70 bg-scrim/40 text-white',
  muted: 'bg-scrim/[0.58] text-white',
  outline: 'border border-line-strong bg-panel text-ink-soft',
  brandOutline: 'border border-brand-line bg-brand-soft text-brand-deep',
  faint: 'border border-line-soft bg-panel-soft text-ink-mute',
};

/**
 * 封面角标。压在图上，所以一律带底色或描边 —— 白字落在浅色封面上会糊掉。
 * 等宽 + 字距是状态语言的一部分：状态是**标签**，不是句子。
 *
 * 压在**纸面**上（浅色底）时用 `outline` / `brandOutline`：白字那一组（quiet / muted）
 * 是给封面用的，落到纸面上会糊成一块看不清的白底。
 */
export function CardBadge({
  tone = 'quiet',
  children,
  className,
}: {
  tone?: CardBadgeTone;
  children: ReactNode;
  className?: string;
}) {
  return (
    <span
      className={cn(
        'pointer-events-none inline-flex items-center gap-1 rounded-xs px-1.5 py-px font-mono text-micro font-semibold tracking-[.06em] text-white backdrop-blur-[6px]',
        BADGE_TONE[tone],
        className,
      )}
    >
      {children}
    </span>
  );
}

/**
 * 右下角的规格角标：画幅、时长、尺寸、比例。
 * 与状态角标分开，是因为「这条片子是什么规格」和「它现在什么状态」是两件事，
 * 挤在一个角标里会互相盖掉。
 */
export function CardSpec({ children, className }: { children: ReactNode; className?: string }) {
  return (
    <span
      className={cn(
        'pointer-events-none absolute bottom-2 right-2 rounded-xs bg-scrim/50 px-1.5 py-px font-mono text-micro tabular-nums text-white backdrop-blur-[6px]',
        className,
      )}
    >
      {children}
    </span>
  );
}

export interface ContentCardProps {
  title: string;
  /** 封面图；没有就落到渐变占位。 */
  coverUrl?: string | null;
  /** 兜底渐变的随机种子，一般传 id。 */
  seed: string;
  alt?: string;
  /** 封面比例，默认 4:3。 */
  coverClassName?: string;
  /** 左上角：状态或类型角标。 */
  badge?: ReactNode;
  /** 右下角：规格数据。 */
  spec?: ReactNode;
  /** 封面下缘：进行中的斜纹进度带这类。 */
  coverFooter?: ReactNode;
  /** 标题下的内容（元信息、标签、操作区）。 */
  children?: ReactNode;
  /** 给了就把整张卡做成可点。 */
  onOpen?: () => void;
  /** 整卡可点时的读屏名。 */
  openLabel?: string;
  /** 失败态：纸卡描边转朱红 —— 失败是唯一需要「整张卡」一起喊的情况。 */
  alert?: boolean;
  className?: string;
}

export function ContentCard({
  title,
  coverUrl,
  seed,
  alt,
  coverClassName = 'aspect-[4/3]',
  badge,
  spec,
  coverFooter,
  children,
  onOpen,
  openLabel,
  alert,
  className,
}: ContentCardProps) {
  /* 整卡可点时不用 `<button>` 包住整张卡：按钮里塞 div/p 不是合法的
     phrasing content，读屏与键盘行为也各不相同。改成「铺在卡上的真实按钮」
     —— 与任务卡同一套做法（TaskCardShell）：按钮只负责命中与朗读，
     画面部分不接收指针事件。 */
  const openButton = onOpen ? (
    <button
      type="button"
      aria-label={openLabel ?? title}
      onClick={onOpen}
      className={cn(
        'absolute inset-0 z-media cursor-pointer rounded-card focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/70',
      )}
    />
  ) : null;

  return (
    <article
      className={cn(
        'group relative flex flex-col overflow-hidden rounded-card border bg-panel transition-colors',
        alert ? 'border-brand' : 'border-line-soft hover:border-line-strong',
        className,
      )}
    >
      {openButton}
      {/* 画面部分不接收指针事件：命中一律落到上面那张铺满的按钮上。 */}
      <div className={cn('relative', onOpen ? 'pointer-events-none' : '')}>
        <CoverImage
          src={coverUrl ?? undefined}
          seed={seed}
          alt={alt ?? title}
          className={cn('w-full', coverClassName)}
          imgClassName="transition-transform duration-300 ease-smooth group-hover:scale-[1.03]"
        />
        {badge ? <span className="absolute left-2 top-2">{badge}</span> : null}
        {spec}
        {coverFooter}
      </div>
      <div className={cn('flex min-w-0 flex-col gap-1 p-3', onOpen ? 'pointer-events-none' : '')}>
        {/* 标题升到衬线 16px：与 13px 正文差一档，标题和说明才分得开。 */}
        <p className="line-clamp-2 break-words font-serif text-num leading-[1.25] text-ink">
          {title}
        </p>
        {children}
      </div>
    </article>
  );
}

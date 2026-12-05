import type { ReactNode } from 'react';
import { Check } from 'lucide-react';
import { cn } from '@/shared/lib/cn';
import { CoverImage } from '@/shared/ui';

/**
 * 任务卡骨架：视频卡与生图卡共用同一套「封面 + 角标 + 勾选 + 标题」。
 *
 * 两套卡此前各写一份遮罩、选中环和勾选按钮，改一处状态色要在两个文件里找；
 * 这里只保留**两类卡真的不同**的部分：封面上摆什么角标（overlay）、
 * 标题下面那行信息（footer）。其余交互与视觉不再分叉。
 */
export interface TaskCardShellProps {
  /** 读屏里的对象名：查看任务 / 查看生图、选择任务 / 选择生图。 */
  kindLabel: string;
  title: string;
  coverUrl?: string | null;
  seed: string;
  selected: boolean;
  onToggleSelect: () => void;
  onOpen: () => void;
  /** 压在封面上的角标们；位置与层级由调用方决定。 */
  overlay?: ReactNode;
  /** 归属人：只在他人任务上传入，自己的任务不重复显示。 */
  ownerName?: string | null;
  /** 标题区下方的内容（进度、模型、时间…）。 */
  children: ReactNode;
}

export function TaskCardShell({
  kindLabel,
  title,
  coverUrl,
  seed,
  selected,
  onToggleSelect,
  onOpen,
  overlay,
  ownerName,
  children,
}: TaskCardShellProps) {
  return (
    <article
      className={cn(
        'group relative cursor-pointer overflow-hidden rounded-card border bg-panel transition-colors duration-200',
        selected
          ? 'border-primary shadow-selected'
          : 'border-line-soft hover:border-line-strong',
      )}
    >
      {/* 整卡可点击区：用真实 button 铺满，键盘与读屏都能到（CODE_STYLE 3.7） */}
      <button
        type="button"
        aria-label={`查看${kindLabel}：${title}`}
        onClick={onOpen}
        className="absolute inset-0 z-media rounded-card focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/70"
      />

      {/* 封面与角标只负责显示：不接收指针事件，点击一律落到整卡按钮上。
          这样即使 z-index token 还没被 Tailwind 重建出来，也不会挡住开卡。 */}
      <div className="pointer-events-none relative">
        <CoverImage
          src={coverUrl ?? undefined}
          seed={seed}
          alt={title}
          /* 封面加一圈内描边：浅色封面直接贴在白卡片上，边界会糊掉 */
          className="aspect-[4/5] w-full ring-1 ring-inset ring-scrim/10"
          imgClassName="transition-transform duration-300 group-hover:scale-[1.04]"
        />

        {/* 上下渐隐遮罩，保证角标可读；比上一版轻一档，浅色封面不再发灰 */}
        <div className="pointer-events-none absolute inset-0 bg-cover-shade" />
        {overlay}

        {/* 勾选是独立动作：浮在整卡按钮之上，阻止冒泡开卡 */}
        {/* 勾选框**常显**：原来未选中是 `opacity-0 group-hover:opacity-100`，
            触屏没有 hover —— 这个按钮永远不出现，「批量选择」这条能力等于没有。
            命中区从 17px 提到 24px（DESIGN.md 的触控目标下限）。
            描边与底色照抄资产卡（features/library/LibraryCard.tsx）：白底 + 深描边 +
            白色外晕 + 投影，压在深浅两种封面上都看得见。 */}
        <button
          type="button"
          aria-label={selected ? `取消选择：${title}` : `选择${kindLabel}：${title}`}
          aria-pressed={selected}
          onClick={event => {
            event.stopPropagation();
            onToggleSelect();
          }}
          className={cn(
            'absolute right-2 top-2 z-overlay grid h-6 w-6 pointer-events-auto place-items-center rounded-md border-2 transition-colors',
            'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/70',
            selected
              ? 'border-primary bg-primary text-white shadow-pick-on'
              : 'border-scrim/[0.55] bg-white/95 text-transparent shadow-pick-off hover:border-scrim/[0.72]',
          )}
        >
          <Check size={14} strokeWidth={3} />
        </button>
      </div>

      <div className="relative px-3 pb-3 pt-2.5">
        <p className="line-clamp-2 min-h-10 break-all text-body leading-snug text-ink">{title}</p>
        {ownerName ? (
          <p className="mt-1 truncate text-meta text-ink-mute">归属 {ownerName}</p>
        ) : null}
        {children}
      </div>
    </article>
  );
}
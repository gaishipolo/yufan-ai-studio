import { useLayoutEffect, useRef, useState, type KeyboardEvent } from 'react';

import { cn } from '@/shared/lib/cn';

export interface SegmentedOption<T extends string = string> {
  value: T;
  label: string;
}

export interface SegmentedProps<T extends string = string> {
  options: SegmentedOption<T>[];
  value: T;
  onChange: (value: T) => void;
  /** 每个选项的语义说明，作为 `title` 挂在按钮上（悬浮才看得到）。 */
  hints?: Partial<Record<T, string>>;
  /**
   * 不可选的项。**仍然显示**（用户要知道有这个档），但点不动。
   *
   * 与「干脆不渲染这一项」的区别：不渲染等于这个能力不存在，用户不会去问
   * 「为什么别人有我没有」；显示但禁用才需要一句原因，否则就是一个死按钮。
   */
  disabledValues?: readonly T[];
  className?: string;
  /** 无障碍标签 */
  'aria-label'?: string;
}

/**
 * 分段控件：一排互斥的选项，选中的那一格被按下。
 *
 * 与 `Tabs` 的区别：`Tabs` 是**换内容**（页面级），这个是**改同一件事的
 * 做法**（一个开关有三种模式）。选中态用一块纸白滑块：控件是压进纸面的
 * 凹槽（`bg-panel-soft` + 发丝线），选中项像一张压在槽上的小纸片
 * （`bg-panel` + `shadow-switch`），与 `Tabs` 的「栏目下划线」区分开。
 *
 * ## 为什么要有那个会滑的块
 *
 * 以前是「每格自己改字色」：三级小字之间只差明暗，切过去几乎看不出
 * 发生了什么，用户**不知道自己的点击生效了没有**。只加深描边也好不了
 * 多少：那仍然是「两个静止状态之间的跳变」，没有方向。
 *
 * 现在是一块纸白滑块在槽里**平移**过去：位移本身就在说「从这一档换到了
 * 那一档」。位移用 200ms（`ease-smooth`）——150ms 看不出在动，300ms 显得拖沓。
 * 系统开了「减少动态效果」时只保留落位、不做过渡。
 *
 * 位置是从按钮**实测**来的（`offsetLeft/offsetWidth`），不按 `1/N` 均分算：
 * 「全部 (27)」和「否」这种长短不一的选项在 auto 宽度下并不等宽，按比例算的
 * 滑块会压在两个按钮的接缝上。
 *
 * 解释文字归**调用点**管，不写在组件里：能靠布局表达的（切到「均衡」时可选
 * 槽位直接从右栏消失）就别写；差别在**结果**上、布局表达不了的（模板库那三档：
 * 人物变不变、台词变不变），才由调用点在控件下面挂一行随档位变化的小字。
 */
export function Segmented<T extends string = string>({
  options,
  value,
  onChange,
  hints,
  disabledValues,
  className,
  'aria-label': ariaLabel,
}: SegmentedProps<T>) {
  const trackRef = useRef<HTMLDivElement>(null);
  const buttonRefs = useRef<(HTMLButtonElement | null)[]>([]);
  const [thumb, setThumb] = useState<{ left: number; width: number } | null>(null);
  const activeIndex = options.findIndex(option => option.value === value);
  const enabled = options
    .map((option, index) => ({ option, index }))
    .filter(({ option }) => !(disabledValues?.includes(option.value) ?? false));
  /* radiogroup 只应有一个 Tab 停靠点：选中项；没有选中时用第一个可用的。 */
  const roving = enabled.find(entry => entry.option.value === value) ?? enabled[0];

  const onKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    const delta =
      event.key === 'ArrowRight' || event.key === 'ArrowDown'
        ? 1
        : event.key === 'ArrowLeft' || event.key === 'ArrowUp'
          ? -1
          : event.key === 'Home'
            ? -Infinity
            : event.key === 'End'
              ? Infinity
              : 0;
    if (!delta || enabled.length === 0) return;
    event.preventDefault();
    const current = enabled.findIndex(entry => entry.option.value === value);
    const base = current >= 0 ? current : delta > 0 ? -1 : 0;
    const next =
      delta === -Infinity
        ? enabled[0]
        : delta === Infinity
          ? enabled[enabled.length - 1]
          : enabled[(base + delta + enabled.length) % enabled.length];
    if (!next) return;
    onChange(next.option.value);
    buttonRefs.current[next.index]?.focus();
  };

  useLayoutEffect(() => {
    const measure = () => {
      const track = trackRef.current;
      if (!track) return;
      const buttons = track.querySelectorAll<HTMLElement>('[data-segment]');
      const target = activeIndex >= 0 ? buttons[activeIndex] : undefined;
      setThumb(target ? { left: target.offsetLeft, width: target.offsetWidth } : null);
    };
    measure();
    // 窗口缩放、侧栏开合都会改变每格宽度；不重测的话滑块会停在旧位置上。
    window.addEventListener('resize', measure);
    return () => window.removeEventListener('resize', measure);
  }, [activeIndex, options.length, value]);

  return (
    <div
      role="radiogroup"
      aria-label={ariaLabel}
      aria-orientation="horizontal"
      tabIndex={-1}
      onKeyDown={onKeyDown}
      className={cn(
        /* 轨道也是 pill：分段控件与页签、按钮同属「能点的东西」，
           形状统一成药丸，这一屏里就不会同时出现方槽和药丸两种语汇。
           它仍是滑块（不是实心蓝页签）—— 实心蓝在这个语言里
           表示「这里有个主按钮」，分段控件不该冒充主按钮。 */
        'rounded-pill bg-panel-soft p-0.5 ring-1 ring-inset ring-line',
        className,
      )}
    >
      <div ref={trackRef} className="relative flex">
        {/* 实测到之前不渲染：插进来时带着最终位置，就不会有一进页面从最左边
            滑过去的假动作。存在时位置一变就有过渡，正是切换那一下。 */}
        {thumb ? (
          <span
            aria-hidden="true"
            className="pointer-events-none absolute top-0 bottom-0 left-0 rounded-pill bg-panel shadow-switch ring-1 ring-inset ring-line-strong transition-transform duration-200 ease-smooth motion-reduce:transition-none"
            style={{transform: `translateX(${thumb.left}px)`, width: thumb.width}}
          />
        ) : null}
        {options.map((option, index) => {
          const active = option.value === value;
          const hint = hints?.[option.value];
          const disabled = disabledValues?.includes(option.value) ?? false;
          return (
            <button
              key={option.value}
              ref={element => {
                buttonRefs.current[index] = element;
              }}
              type="button"
              role="radio"
              data-segment=""
              tabIndex={roving?.index === index ? 0 : -1}
              aria-checked={active}
              aria-disabled={disabled || undefined}
              disabled={disabled}
              title={hint}
              onClick={() => onChange(option.value)}
              className={cn(
                // `relative` 是为了让文字压在滑块**上面**：绝对定位的兄弟默认
                // 画在流内内容之上，不加这一句字会被那块滑块盖住。
                //
                // `whitespace-nowrap` 不是装饰：按钮是 `flex-1`（basis 0），容器
                // 按内容宽度收缩时，文字一旦能换行，min-content 就塌成一个字宽 ——
                // 结果是「近 30 天」被拆成两行，滑块的实测位置也跟着错位。
                'relative flex-1 whitespace-nowrap rounded-pill px-3 py-1 text-xs transition-colors duration-150',
                'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/70',
                active ? 'font-semibold text-ink' : 'text-ink-mute hover:text-ink-soft',
                disabled && 'cursor-not-allowed opacity-45 hover:text-ink-mute',
              )}
            >
              {option.label}
            </button>
          );
        })}
      </div>
    </div>
  );
}

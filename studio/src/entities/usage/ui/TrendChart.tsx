import { useEffect, useRef } from 'react';
import type { UsageTrendPointOut } from '../model/types';
import { cn } from '@/shared/lib/cn';

export interface TrendChartProps {
  points: UsageTrendPointOut[];
  /** X 轴标签是「日」还是「周」 */
  granularity: 'day' | 'week';
  className?: string;
}

/**
 * 趋势柱状图（堆叠）。
 *
 * 为什么自己画而不是引图表库：这个看板只有「按天的三段堆叠柱」这一种图，
 * 为它引入 recharts 之类的依赖要多背一份包体和一个版本升级的活。柱子的比例
 * 用 flex + 百分比高度实现，浏览器自己算。
 *
 * 三段从下到上：已产出（墨实）/ 失败（朱红）/ 进行中（墨网点）。堆叠而不是分组 ——
 * 分组的话「这一天一共发起了多少次」要靠眼睛把三根柱加起来，堆叠一眼就是总数。
 *
 * ## 视觉语言（提案 §2.3）
 *
 * - **画布高固定 240**：以前高度跟着最大值走，最后一天数据一多就成了一块黑砖。
 * - **左侧三级刻度 + 横向发丝网格**：没有刻度，柱子的比例只是「看着高」，
 *   不是「读得出是多少」。
 * - **零产出日画基线短杠**：以前为了「不留大片空白」把前导空桶整段砍掉，
 *   结果只剩两天有数据时两根柱子撑满画布 —— 空白没了，比例也没了。
 *   现在整段都画：没有产出的那天画一条 1px 短线，读者能分清
 *   「那天真的没有」和「这里漏了」。
 * - **颜色喊话，纹理表态**：已产出=墨实、失败=朱红、进行中=墨网点。
 *   纸面只有一种彩，状态靠质感区分。
 */

/** 刻度三级：0 / 中值 / 最大。再多就不是图，是表。 */
function buildTicks(max: number): number[] {
  if (max <= 0) return [0];
  return Array.from(new Set([0, Math.ceil(max / 2), max])).sort((a, b) => a - b);
}

export function TrendChart({ points, granularity, className }: TrendChartProps) {
  const max = points.reduce((acc, point) => Math.max(acc, point.total), 0);
  const ticks = buildTicks(max);
  const scale = (value: number) => (max > 0 ? (value / max) * 100 : 0);

  const scrollerRef = useRef<HTMLDivElement>(null);

  /* 窄屏横向滚动时，默认停在**最右**：时间轴的右端才是「最近」，
     而最近的数据才是用户进这一页要看的。停在左边等于让他先划过一片空白。 */
  useEffect(() => {
    const el = scrollerRef.current;
    if (el && el.scrollWidth > el.clientWidth) el.scrollLeft = el.scrollWidth;
  }, [points]);

  // 峰值桶：第一个达到最大值的桶。值相同就标第一个，避免一排重复的数字。
  const peakIndex = points.findIndex((point) => point.total === max);

  // X 轴标签太多会挤成一团：均匀取 5 个（首尾一定保留）
  const labelStep = Math.max(1, Math.ceil(points.length / 5));
  const shownLabels = points
    .map((point, index) => ({ point, index }))
    .filter(({ index }) => index % labelStep === 0 || index === points.length - 1)
    .map(({ point, index }) => ({ point, isLast: index === points.length - 1 }));

  /* 桶多的时候柱子收窄：30 根柱子各占 1/30 宽会连成一块黑 ——
     和「只有两天有数据」时那两根巨柱是同一个毛病。 */
  const barMaxWidth = points.length > 20 ? 16 : 36;

  return (
    <div className={cn('w-full', className)}>
      {/* 窄屏放不下所有桶时横向滑动，而不是把柱子压成看不见的一条线。
          `pt-12` 是留给悬停浮层与峰值标注的：满高柱的浮层还要往上伸 50 多像素；
          overflow-x-auto 会在 padding box 裁剪，不留这段会被切掉。 */}
      <div ref={scrollerRef} className="overflow-x-auto pt-12">
        <div className="min-w-[420px]">
          <div className="flex gap-2">
            {/* y 轴刻度：数字对齐在网格线上，读者把线平移过来就知道多高 */}
            <div className="relative h-60 w-8 shrink-0">
              {ticks.map((tick) => (
                <span
                  key={tick}
                  className="absolute right-1 -translate-y-1/2 font-mono text-micro tabular-nums text-ink-mute"
                  style={{ bottom: `${max > 0 ? (tick / max) * 100 : 0}%` }}
                >
                  {tick}
                </span>
              ))}
            </div>

            {/* 绘图区 */}
            <div className="relative h-60 min-w-0 flex-1">
              {ticks.map((tick) => (
                <div
                  key={tick}
                  aria-hidden
                  className="absolute inset-x-0 border-t border-line-soft"
                  style={{ bottom: `${max > 0 ? (tick / max) * 100 : 0}%` }}
                />
              ))}

              <div
                className="flex h-full items-end gap-[3px]"
                role="group"
                aria-label={`生成量趋势图（按${granularity === 'week' ? '周' : '日'}）`}
              >
                {points.map((point, index) => {
                  const total = point.total;
                  const share = (value: number) => (total > 0 ? (value / total) * 100 : 0);
                  const tooltipAlign =
                    index === 0
                      ? 'left-0 translate-x-0'
                      : index === points.length - 1
                        ? 'right-0 left-auto translate-x-0'
                        : 'left-1/2 -translate-x-1/2';
                  return (
                    <div
                      key={point.bucket}
                      className="group relative flex h-full min-w-0 flex-1 flex-col items-center justify-end"
                      role="img"
                      aria-label={`${point.bucket}：发起 ${point.total} 次，产出 ${point.succeeded} 次，失败 ${point.failed} 次，进行中 ${point.pending} 次`}
                    >
                      {total > 0 ? (
                        <div
                          className="relative flex w-full flex-col-reverse"
                          style={{ height: `${scale(total)}%`, maxWidth: `${barMaxWidth}px` }}
                        >
                          <span className="w-full bg-primary transition-colors duration-150 group-hover:bg-primary-deep" style={{ height: `${share(point.succeeded)}%` }} />
                          <span className="w-full bg-brand transition-colors duration-150 group-hover:bg-brand-deep" style={{ height: `${share(point.failed)}%` }} />
                          <span className="w-full bg-line-strong tex-dots transition-colors duration-150 group-hover:bg-line" style={{ height: `${share(point.pending)}%` }} />

                          {/* 峰值标注：只标一个 */}
                          {index === peakIndex && max > 0 && (
                            <span className="absolute inset-x-0 -top-4 text-center font-mono text-micro tabular-nums text-ink-soft">
                              {point.total}
                            </span>
                          )}

                          {/* 悬停浮层：贴着柱顶。触屏没有 hover，直接不显示（`hover:none`）。 */}
                          <span
                            className={cn(
                              'pointer-events-none absolute bottom-full z-10 mb-1.5 hidden w-max max-w-[13rem] flex-col gap-0.5 rounded-lg bg-ink px-2.5 py-1.5 text-micro leading-relaxed text-white shadow-float group-hover:flex [@media(hover:none)]:hidden',
                              tooltipAlign,
                            )}
                          >
                            <span className="font-mono tabular-nums text-white/70">{point.bucket}</span>
                            <span className="whitespace-nowrap">
                              发起 {point.total} · 产出 {point.succeeded} · 失败 {point.failed} · 进行中{' '}
                              {point.pending}
                            </span>
                          </span>
                        </div>
                      ) : (
                        /* 零产出日：画一条 1px 基线短杠。
                           空白要能读成「那天真的没有」，而不是「这里漏了数据」。 */
                        <span aria-hidden className="w-full bg-line-soft" style={{ height: 1, maxWidth: `${barMaxWidth}px` }} />
                      )}
                    </div>
                  );
                })}
              </div>
            </div>
          </div>

          {/* 标签只给「要显示的那几个」，两端对齐、中间均分。
              每个桶都放一个标签的位置是不够宽的：桶宽 13px，「10-24」要 28px，
              于是每个标签都被截成「1…」。这里让标签自己占位，宽度就回来了。 */}
          <div className="ml-10 mt-1.5 flex justify-between">
            {shownLabels.map(({ point, isLast }) => (
              <span
                key={point.bucket}
                className={cn(
                  'font-mono text-micro tabular-nums text-ink-mute',
                  isLast ? 'text-right' : 'text-center',
                )}
              >
                {point.bucket.slice(5)}
              </span>
            ))}
          </div>
        </div>
      </div>

      <div className="mt-2.5 flex flex-wrap items-center gap-x-4 gap-y-1.5 text-meta text-ink-mute">
        <span className="inline-flex items-center gap-1.5">
          <i className="inline-block h-2 w-2 rounded-xs bg-primary" />已产出
        </span>
        <span className="inline-flex items-center gap-1.5">
          <i className="inline-block h-2 w-2 rounded-xs bg-brand" />失败
        </span>
        <span className="inline-flex items-center gap-1.5">
          <i className="inline-block h-2 w-2 rounded-xs bg-line-strong tex-dots" />进行中
        </span>
        {/* 没有产出的日子画成基线短杠 —— 说清楚这是「零」，不是漏了 */}
        <span>没有产出的日子记作基线短线</span>
        {max === 0 && <span>这段时间没有产出记录</span>}
      </div>
    </div>
  );
}

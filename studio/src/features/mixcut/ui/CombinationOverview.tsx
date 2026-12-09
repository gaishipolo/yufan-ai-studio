import { useMemo, useState } from 'react';
import type { MixcutCutOut } from '@/shared/api/schema';
import { Chip, type ChipTone } from '@/shared/ui';
import { cn } from '@/shared/lib/cn';
import { formatSeconds } from '../model/duration';
import { cutStatusLabel } from '../model/status';

/**
 * 成片组合总览（B3）：只读展示「这一单会出的每一条」——段顺序、素材名、类别、
 * 每段时长与整条状态。数据来自详情接口已返回的 `cuts[].picks/render`，
 * 不自取数据、不放任何操作（审核/播放/重试仍在各自面板）。
 *
 * 默认折叠到前 6 条：50 条的工单不需要把详情页拉成一条长卷；展开后在
 * `max-h` 容器里内部滚动，且容器可键盘聚焦（方向键滚动）。
 */
export function CombinationOverview({
  cuts,
  categoryName,
}: {
  cuts: MixcutCutOut[];
  categoryName: Map<string, string>;
}) {
  const [expanded, setExpanded] = useState(false);

  const summaries = useMemo(
    () =>
      cuts.map((cut) => {
        const picks = cut.picks ?? [];
        const pickedTotal = picks.reduce(
          (total, pick) => total + (pick.durationSec ?? 0),
          0,
        );
        // 渲染完成后的时长更真实；没有渲染结果时退回 picks 之和。
        const total =
          typeof cut.render?.durationSec === 'number'
            ? cut.render.durationSec
            : picks.length > 0
              ? pickedTotal
              : null;
        return { cut, picks, total };
      }),
    [cuts],
  );

  const hasSelection = summaries.some((item) => item.picks.length > 0);
  const visible = expanded ? summaries : summaries.slice(0, 6);
  const hasMore = summaries.length > 6;

  return (
    <section
      aria-label="组合总览"
      className="flex flex-col gap-2 rounded-panel border border-line bg-panel p-4"
    >
      <div className="flex flex-wrap items-center gap-2">
        <h3 className="text-xs font-semibold text-ink">组合总览</h3>
        <Chip>共 {summaries.length} 条</Chip>
        <span className="text-meta text-ink-mute">只读：用哪几段、每条多长</span>
      </div>

      {!hasSelection ? (
        <p className="text-meta text-ink-mute">还没有选材记录</p>
      ) : (
        <>
          <ol
            aria-label="成片组合列表"
            // 展开后是内部滚动区：让其可聚焦，键盘方向键才能滚动（可滚动区域模式）。
            // eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex
            tabIndex={expanded ? 0 : undefined}
            className={cn(
              'flex flex-col gap-2',
              expanded && 'max-h-[60vh] overflow-auto pr-1',
              'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/70',
            )}
          >
            {visible.map(({ cut, picks, total }) => (
              <li
                key={cut.id}
                className="flex flex-col gap-1 rounded-md border border-line-soft bg-panel-soft px-3 py-2"
              >
                <div className="flex flex-wrap items-center gap-2">
                  <span className="text-xs font-semibold text-ink">
                    第 {cut.index + 1} 条
                  </span>
                  <Chip tone={cutTone(cut.status)}>{cutStatusLabel(cut.status)}</Chip>
                  <span className="ml-auto text-meta text-ink-mute">
                    {total === null ? '总时长 —' : `总时长 ${formatSeconds(total)}`}
                  </span>
                </div>
                {picks.length === 0 ? (
                  <p className="text-meta text-ink-mute">还没有选材记录</p>
                ) : (
                  <ol className="flex flex-col gap-0.5">
                    {picks.map((pick, at) => (
                      <li
                        key={`${cut.id}:${pick.segmentKey}:${at}`}
                        className="flex flex-wrap items-baseline gap-1.5 text-meta text-ink-soft"
                      >
                        <span className="font-mono text-ink-mute">{at + 1}.</span>
                        <span>{categoryName.get(pick.categoryId) ?? '未分类'}</span>
                        <span className="min-w-0 truncate" title={pick.name}>
                          {pick.name}
                        </span>
                        {pick.durationSec != null && (
                          <span className="text-ink-mute">
                            （{formatSeconds(pick.durationSec)}）
                          </span>
                        )}
                        {pick.startSec != null && pick.startSec > 0 && (
                          <span className="text-ink-mute">
                            入点 {formatSeconds(pick.startSec)}
                          </span>
                        )}
                        {pick.clipDurationSec != null && (
                          <span className="text-ink-mute">
                            片段 {formatSeconds(pick.clipDurationSec)}
                          </span>
                        )}
                      </li>
                    ))}
                  </ol>
                )}
              </li>
            ))}
          </ol>
          {hasMore && (
            <button
              type="button"
              aria-expanded={expanded}
              onClick={() => setExpanded((value) => !value)}
              className="self-start text-meta text-ink-soft underline-offset-2 hover:text-ink hover:underline focus-ring"
            >
              {expanded ? '收起' : `展开全部（${summaries.length} 条）`}
            </button>
          )}
        </>
      )}
    </section>
  );
}

function cutTone(status: string): ChipTone {
  if (status === 'failed' || status === 'discarded') return 'danger';
  if (status === 'approved') return 'ok';
  if (status === 'pending_review') return 'warn';
  if (status === 'rendering' || status === 'queued') return 'brand';
  return 'default';
}
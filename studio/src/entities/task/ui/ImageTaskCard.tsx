import { memo } from 'react';
import { Images } from 'lucide-react';
import type { ImageFeedItem } from '@/shared/api/schema';
import { cn } from '@/shared/lib/cn';
import { formatDateTime } from '@/shared/lib/format';
import { Chip } from '@/shared/ui';
import { useSessionStore } from '@/shared/access/session';
import { costLabel, costTitle } from '../model/cost';
import type { TaskCost } from '../model/types';
import { ownerLabel } from '../model/owner';
import { TaskCardShell } from './TaskCardShell';

export interface ImageTaskCardProps {
  item: ImageFeedItem;
  selected: boolean;
  onToggleSelect: (id: string) => void;
  onOpen: (id: string) => void;
  /**
   * 花费挂在 feed 条目上，不在 `ImageFeedItem` 里：生图记录本身不知道钱怎么算的，
   * 计费端口是按 source 分开查的（后端 `feed_service` 也是这么组装的）。
   */
  cost?: TaskCost;
}

const STATUS_LABEL: Record<string, string> = {
  queued: '排队中',
  running: '生成中',
  succeeded: '已完成',
  failed: '生成失败',
};

/* 角标底色与视频卡同一套语言：在飞 = 深色遮罩 + 朱红点，失败 = 实朱红。 */
const STATUS_STYLE: Record<string, string> = {
  queued: 'bg-scrim/[0.62]',
  running: 'bg-scrim/[0.62]',
  succeeded: 'bg-scrim/[0.62]',
  failed: 'bg-brand/[0.92]',
};

/** 任务中心里的生图卡片：与视频卡同栅格、同样可勾选（批量删除 / 下载都支持）。 */
export const ImageTaskCard = memo(function ImageTaskCard({
  item,
  selected,
  onToggleSelect,
  onOpen,
  cost,
}: ImageTaskCardProps) {
  const currentUserId = useSessionStore(state => state.subject.id);
  const owner = ownerLabel(item.ownerId, item.ownerName, currentUserId);
  const inFlight = item.status === 'queued' || item.status === 'running';
  const cover = item.coverUrl || item.outputUrl || '';

  return (
    <TaskCardShell
      kindLabel="生图"
      title={item.title}
      coverUrl={cover}
      seed={item.id}
      selected={selected}
      onToggleSelect={() => onToggleSelect(item.id)}
      onOpen={() => onOpen(item.id)}
      ownerName={owner}
      overlay={
        <>
          <span className="absolute left-2 top-2 inline-flex items-center gap-1 rounded-pill bg-scrim/50 px-1.5 py-px text-micro text-white backdrop-blur-[6px]">
            <Images size={9} aria-hidden />
            生图
          </span>
          {(item.status !== 'succeeded' || item.group === 'attention') && (
            <span
              className={cn(
                'absolute bottom-2 left-2 inline-flex items-center gap-1 rounded-xs px-1.5 py-px font-mono text-micro font-semibold tracking-[.06em] text-white backdrop-blur-[6px]',
                STATUS_STYLE[item.status] ?? 'bg-scrim/[0.58]',
              )}
            >
              {inFlight && (
                <i className="h-1.5 w-1.5 animate-pulse rounded-full bg-brand motion-reduce:animate-none" aria-hidden />
              )}
              {item.group === 'attention'
                ? '成图待恢复'
                : (STATUS_LABEL[item.status] ?? item.status)}
            </span>
          )}
          <span className="absolute bottom-2 right-2 rounded-xs bg-scrim/50 px-1.5 py-px font-mono text-micro tabular-nums text-white">
            {/* 后端 size 是 `1024x1024`：x 换成乘号，和模板库参数区同一写法 */}
            {(item.size ?? '').replace('x', '×')} · ×{item.count ?? 1}
          </span>
        </>
      }
    >
      {inFlight ? (
        <>
          <div className="mt-2 h-[3px] overflow-hidden rounded-xs bg-line-soft">
            <i
              /* 进度条是「在飞」—— 全站唯一的彩色，朱红。 */
              className="block h-full rounded-xs bg-gradient-to-r from-brand to-brand-deep transition-[width] duration-500"
              style={{ width: `${item.progress ?? 0}%` }}
            />
          </div>
          <div className="mt-2 flex items-center justify-between gap-2 text-meta text-ink-mute">
            {/* 模型名是内容不是状态：中性 chip，把颜色让给状态 */}
            <Chip className="max-w-[70%] truncate">{item.model}</Chip>
            <span className="shrink-0 font-mono tabular-nums">{item.progress ?? 0}%</span>
          </div>
        </>
      ) : (
        /* 与视频卡同一套节奏：模型在左、时间在右，规格已经在封面角标上 */
        <div className="mt-2 flex items-center justify-between gap-2 text-meta text-ink-mute">
          <Chip className="max-w-[62%] truncate">{item.model}</Chip>
          {/* 时间是数据：等宽 + tabular */}
          <span className="shrink-0 truncate font-mono tabular-nums">
            {formatDateTime(item.createdAt)}
          </span>
        </div>
      )}
      {/* 与视频卡同一条花费行：每种状态都占住 16px，没数字时留空 */}
      <p
        className="mt-1 min-h-4 truncate font-mono text-micro tabular-nums text-ink-mute"
        title={costTitle(cost)}
      >
        {costLabel(cost)}
      </p>
    </TaskCardShell>
  );
});

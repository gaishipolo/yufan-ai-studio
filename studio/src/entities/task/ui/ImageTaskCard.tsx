import { memo } from 'react';
import { Images } from 'lucide-react';
import type { ImageFeedItem } from '@/shared/api/schema';
import { formatDateTime } from '@/shared/lib/format';
import { CardBadge, Chip } from '@/shared/ui';
import type { CardBadgeTone } from '@/shared/ui';
import { useSessionStore } from '@/shared/access/session';
import { costHeadline, costTitle } from '../model/cost';
import type { TaskCost } from '../model/types';
import { ownerLabel } from '../model/owner';
import { MaterialTags } from './MaterialTags';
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

/* 状态语言（提案 §1.4）：与视频卡同一套 ——
   排队＝虚线空心框，生成中＝朱红实心，已完成＝墨块，失败＝深朱红。
   角标的实现共用 `CardBadge`，与视频卡、资产库、生图页是同一份代码。 */
const STATUS_TONE: Record<string, CardBadgeTone> = {
  queued: 'quiet',
  running: 'brand',
  succeeded: 'ink',
  failed: 'danger',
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
  /* 与视频卡同一份判定：口径词与金额分开拿。 */
  const costLine = costHeadline(cost, { showConversionNote: false });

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
      /* 进度带压在封面下缘：朱红喊话，斜纹表态。 */
      coverFooter={
        inFlight ? (
          <div className="absolute inset-x-0 bottom-0 h-[3px] bg-line-soft">
            <i
              className="block h-full bg-brand tex-stripe-brand transition-[width] duration-500"
              style={{ width: `${item.progress ?? 0}%` }}
            />
          </div>
        ) : null
      }
      alert={item.status === 'failed'}
      /* 与视频卡同一处：素材标签压在封面上，正文区结构固定。 */
      coverTags={<MaterialTags tags={item.materialTags} />}
      overlay={
        <>
          {/* 类型标记（这是生图不是视频）挪到左下 —— 与资产库的类型角标同位置，
              状态角标让出左上给状态语言：全站卡片一律「左上状态 · 左下类型 · 右下规格」。 */}
          <span className="absolute bottom-2 left-2 inline-flex items-center gap-1 rounded-xs bg-scrim/50 px-1.5 py-px font-mono text-micro text-white backdrop-blur-[6px]">
            <Images size={10} aria-hidden />
            生图
          </span>
          {/* 状态角标常显：完成是墨块、生成中是朱红、排队是虚线框。 */}
          <span className="absolute left-2 top-2">
            <CardBadge
              tone={
                item.group === 'attention'
                  ? 'brand'
                  : (STATUS_TONE[item.status] ?? 'muted')
              }
            >
              {item.group === 'attention'
                ? '成图待恢复'
                : (STATUS_LABEL[item.status] ?? item.status)}
            </CardBadge>
          </span>
          <span className="absolute bottom-2 right-2 rounded-xs bg-scrim/50 px-1.5 py-px font-mono text-micro tabular-nums text-white">
            {/* 后端 size 是 `1024x1024`：x 换成乘号，和模板库参数区同一写法 */}
            {(item.size ?? '').replace('x', '×')} · ×{item.count ?? 1}
          </span>
        </>
      }
    >
      {/* 与视频卡同一套节奏：底部信息组整组钉在卡片底部，各卡的基线才对得齐 */}
      <div className="mt-auto pt-2">
        {inFlight ? (
          <>
            {/* 进度带已经挪到封面下缘；这里只剩数据行。 */}
            <div className="flex items-center justify-between gap-2 text-meta text-ink-mute">
              {/* 模型名是内容不是状态：中性 chip，把颜色让给状态 */}
              <Chip className="max-w-[70%] truncate">{item.model}</Chip>
              <span className="shrink-0 font-mono tabular-nums text-brand">{item.progress ?? 0}%</span>
            </div>
          </>
        ) : (
          /* 与视频卡同一套节奏：模型在左、时间在右，规格已经在封面角标上 */
          <div className="flex items-center justify-between gap-2 text-meta text-ink-mute">
            <Chip className="max-w-[62%] truncate">{item.model}</Chip>
            {/* 时间是数据：等宽 + tabular */}
            <span className="shrink-0 truncate font-mono tabular-nums">
              {formatDateTime(item.createdAt)}
            </span>
          </div>
        )}
        {/* 与视频卡同一条花费行：每种状态都占住这一行，没数字时留空 */}
        <p className="mt-1 min-h-5 truncate text-body text-ink" title={costTitle(cost)}>
          {costLine.label ? <span className="text-ink-soft">{costLine.label}</span> : null}
          {costLine.label && costLine.amount ? ' ' : null}
          {costLine.amount ? (
            <span
              className={costLine.isValue ? 'font-mono tabular-nums' : 'font-mono text-ink-mute'}
            >
              {costLine.amount}
            </span>
          ) : null}
          {costLine.note ? <span className="text-ink-soft">（{costLine.note}）</span> : null}
        </p>
      </div>
    </TaskCardShell>
  );
});

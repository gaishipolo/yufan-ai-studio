import { memo } from 'react';
import { Play } from 'lucide-react';
import { cn } from '@/shared/lib/cn';
import { formatDateTime, formatDuration } from '@/shared/lib/format';
import { Chip } from '@/shared/ui';
import { useSessionStore } from '@/shared/access/session';
import { TASK_STATUS_LABEL, type VideoTask } from '../model/types';
import { costLabel, costTitle } from '../model/cost';
import { ownerLabel } from '../model/owner';
import { TaskCardShell } from './TaskCardShell';

export interface TaskCardProps {
  task: VideoTask;
  selected: boolean;
  onToggleSelect: (id: string) => void;
  onOpen: (id: string) => void;
  /**
   * 上游排队情况的一句话（如「0 积分队列 3/10」），由任务中心按上游 task_id 查好后传进来。
   *
   * 卡片本身**不去查**：一页 48 张卡各发一次请求，等于把一个批量接口用成 48 个；
   * 而且「排队第几」属于生成链路的细节，卡片只负责显示。
   */
  queueHint?: string | null;
  /** 上游实时进度覆盖值（进行中优先显示来自 LibTV 的最新百分比）。 */
  liveProgress?: number;
}

/* 封面角标的底色：
   - 在飞（排队中 / 生成中）= 深色遮罩 + 一颗朱红点（全站唯一彩色 = 需要你注意）。
   - 失败 = 实朱红（失败必须一眼看到）。
   - 完成 = 不摆角标（画面上没东西可失败，就别占位置）。 */
/* 状态语言（提案 §1.4）：颜色喊话，纹理表态。
   - 排队中：虚线空心框 —— 在等，还没开始；
   - 生成中：朱红实心 —— 需要你注意；
   - 已完成：墨块 —— 已落定，安静待着；
   - 失败：深朱红 —— 配合纸卡描边转朱红，整张卡都在喊。 */
const STATUS_STYLE: Record<VideoTask['status'], string> = {
  queued: 'border border-dashed border-white/70 bg-scrim/40',
  running: 'bg-brand',
  failed: 'bg-brand-deep',
  completed: 'bg-primary',
  cancelled: 'border border-dashed border-white/70 bg-scrim/40',
};

export const TaskCard = memo(function TaskCard({
  task,
  selected,
  onToggleSelect,
  onOpen,
  queueHint,
  liveProgress,
}: TaskCardProps) {
  // 自己的任务不标归属：任务中心里大多数卡片都是自己的，重复名字只是噪声
  const currentUserId = useSessionStore(state => state.subject.id);
  const owner = ownerLabel(task.authorId, task.authorName, currentUserId);
  const inFlight = task.status === 'running' || task.status === 'queued';
  const erase = task.subtitleErase ?? null;
  const eraseRunning = erase?.status === 'queued' || erase?.status === 'running';
  const shownProgress = liveProgress ?? task.progress;

  return (
    <TaskCardShell
      kindLabel="任务"
      title={task.title}
      coverUrl={task.coverUrl}
      seed={task.id}
      selected={selected}
      onToggleSelect={() => onToggleSelect(task.id)}
      onOpen={() => onOpen(task.id)}
      ownerName={owner}
      /* 进度带压在封面下缘：它是「在飞」的第一眼信号 ——
         朱红喊话，斜纹表态（还在动）。 */
      coverFooter={
        inFlight ? (
          <div className="absolute inset-x-0 bottom-0 h-[3px] bg-line-soft">
            <i
              className="block h-full bg-brand tex-stripe-brand transition-[width] duration-500"
              style={{ width: `${shownProgress}%` }}
            />
          </div>
        ) : null
      }
      alert={task.status === 'failed'}
      overlay={
        <>
          {/* 状态角标常显：完成是墨块、生成中是朱红、排队是虚线框 ——
              扫一屏就能分出「哪条还在跑」。 */}
          <span
            className={cn(
              'absolute left-2 top-2 inline-flex items-center gap-1 rounded-xs px-1.5 py-px font-mono text-micro font-semibold tracking-[.06em] text-white backdrop-blur-[6px]',
              STATUS_STYLE[task.status],
            )}
          >
            {TASK_STATUS_LABEL[task.status]}
          </span>

          {task.status !== 'failed' && task.status !== 'cancelled' && (
            <span className="absolute bottom-2 left-2 inline-flex items-center gap-1 rounded-xs border border-white/20 bg-scrim/50 px-1.5 py-px text-micro text-white opacity-0 backdrop-blur-[6px] transition-opacity group-hover:opacity-100 focus-within:opacity-100">
              <Play size={9} className="fill-current" />
              预览
            </span>
          )}

          {!inFlight && task.status !== 'failed' && task.status !== 'cancelled' && (
            /* 画幅与时长合并成一个角标：它们都是"这条片子是什么规格"，
               分成两个 pill 会把封面右下角塞满。失败的任务没有片子，不摆这张标签。 */
            <span className="absolute bottom-2 right-2 rounded-xs bg-scrim/50 px-1.5 py-px font-mono text-micro tabular-nums text-white">
              {task.aspectRatio} · {formatDuration(task.durationSec)}
            </span>
          )}
        </>
      }
    >
      {inFlight ? (
        <>
          {/* 进度带已经挪到封面下缘；这里只剩数据行 —— 模型是内容，百分比是「在飞」。 */}
          <div className="mt-2 flex items-center justify-between gap-2 text-meta text-ink-mute">
            {/* 模型名是**内容**，不是状态：中性 chip。 */}
            <Chip className="max-w-[70%] truncate">{task.model}</Chip>
            <span className="shrink-0 font-mono tabular-nums text-brand">{shownProgress}%</span>
          </div>
          {/* 「48% 卡了半小时」和「排第 3 位」看起来完全一样，差别只有上游知道。
              有排队信息时就补一行，没有就不占位。 */}
          {queueHint ? (
            <p className="mt-1 truncate text-micro text-warn-deep" title={queueHint}>
              {queueHint}
            </p>
          ) : null}
        </>
      ) : (
        /* 规格已经搬到封面角标上，这一行只留「哪个模型」和「什么时候」 */
        <div className="mt-2 flex items-center justify-between gap-2 text-meta text-ink-mute">
          <Chip className="max-w-[52%] truncate">{task.model}</Chip>
          {erase?.status === 'completed' ? (
            <Chip tone="brand" className="shrink-0">
              去字幕
            </Chip>
          ) : null}
          {/* 时间是数据：等宽 + tabular，跟下面那列的数字对得上 */}
          <span className="ml-auto shrink-0 truncate font-mono tabular-nums">
            {formatDateTime(task.createdAt)}
          </span>
        </div>
      )}
      {eraseRunning ? (
        <p className="mt-1 truncate text-micro text-brand-deep">
          去字幕 {erase?.progress ?? 0}%
        </p>
      ) : null}
      {erase?.status === 'failed' ? (
        <p className="mt-1 truncate text-micro text-danger" title={erase.errorMessage ?? undefined}>
          去字幕失败：{erase.errorMessage || '请打开详情重试'}
        </p>
      ) : null}
      {/* 花费行在**每种状态**下都占住这 16px：预估与未知也会出现，没数字时留空，
          卡片高度才不会随结算状态跳一下（CODE_STYLE 3.10 布局稳定）。金额是数据，
          用等宽字与右侧时间戳同一列对齐。 */}
      <p
        className="mt-1 min-h-4 truncate font-mono text-micro tabular-nums text-ink-mute"
        title={costTitle(task.cost)}
      >
        {costLabel(task.cost)}
      </p>
    </TaskCardShell>
  );
});

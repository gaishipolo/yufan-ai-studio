import { memo } from 'react';
import { Play } from 'lucide-react';
import { formatDateTime, formatDuration } from '@/shared/lib/format';
import { CardBadge, Chip } from '@/shared/ui';
import type { CardBadgeTone } from '@/shared/ui';
import { useSessionStore } from '@/shared/access/session';
import { TASK_STATUS_LABEL, type VideoTask } from '../model/types';
import { costHeadline, costTitle } from '../model/cost';
import { ownerLabel } from '../model/owner';
import { MaterialTags } from './MaterialTags';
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

/* 状态语言（提案 §1.4）：颜色喊话，纹理表态。
   - 排队中：虚线空心框 —— 在等，还没开始；
   - 生成中：朱红实心 —— 需要你注意；
   - 已完成：墨块 —— 已落定，安静待着；
   - 失败：深朱红 —— 配合纸卡描边转朱红，整张卡都在喊。
   角标的**实现**与全站共用 `CardBadge`：同一份代码，别再各写一套样式 ——
   两处各写一次，改一次颜色就要在两个文件里找。 */
const STATUS_TONE: Record<VideoTask['status'], CardBadgeTone> = {
  queued: 'quiet',
  running: 'brand',
  failed: 'danger',
  completed: 'ink',
  cancelled: 'quiet',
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
  /* 花费行：口径词与金额分开拿 —— 金额是数据（等宽体），口径词是字（正文体）。 */
  const costLine = costHeadline(task.cost, { showConversionNote: false });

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
      /* 素材标签压在封面上：正文区只留标题与数据行，卡片结构才固定。 */
      coverTags={<MaterialTags tags={task.materialTags} />}
      overlay={
        <>
          {/* 状态角标常显：完成是墨块、生成中是朱红、排队是虚线框 ——
              扫一屏就能分出「哪条还在跑」。位置与规格角标分居封面的左上与右下。 */}
          <span className="absolute left-2 top-2">
            <CardBadge tone={STATUS_TONE[task.status]}>
              {TASK_STATUS_LABEL[task.status]}
            </CardBadge>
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
      {/* 底部信息组（模型 / 时间 / 花费）整组钉在卡片底部：各卡的内容高度
          不一样（有没有素材标签、有没有排队提示），不钉住的话同一行里
          这几行的基线会错开，一眼看过去不成一条线。 */}
      <div className="mt-auto pt-2">
        {inFlight ? (
          <>
            {/* 进度带已经挪到封面下缘；这里只剩数据行 —— 模型是内容，百分比是「在飞」。 */}
            <div className="flex items-center justify-between gap-2 text-meta text-ink-mute">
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
          <div className="flex items-center justify-between gap-2 text-meta text-ink-mute">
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
          <p
            className="mt-1 truncate text-micro text-danger"
            title={erase.errorMessage ?? undefined}
          >
            去字幕失败：{erase.errorMessage || '请打开详情重试'}
          </p>
        ) : null}
        {/* 花费行在**每种状态**下都占住这一行：预估与未知也会出现，没数字时留空，
            卡片高度才不会随结算状态跳一下（CODE_STYLE 3.10 布局稳定）。
            钱是这行的主角：口径词用正文体、比正文暗一档，金额用等宽体 +
            正文墨色，整行 13px —— 比原来那行 10px 灰字显眼得多。 */}
        <p className="mt-1 min-h-5 truncate text-body text-ink" title={costTitle(task.cost)}>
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

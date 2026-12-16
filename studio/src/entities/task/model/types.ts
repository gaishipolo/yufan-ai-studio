/** 任务状态机：queued → running → completed | failed | cancelled */
import type { Paginated } from '@/shared/api/types';
import type { TaskCostOut } from '@/shared/api/schema';

export type TaskStatus = 'queued' | 'running' | 'completed' | 'failed' | 'cancelled';

/**
 * 单次生成的花费投影。
 *
 * 形状以生成物为准（CODE_STYLE 3.1）：后端 `TaskCostOut` 的字段全是可选的
 * （未知时省略），手写一份「全必填」的副本永远无法和它互相赋值，编译器也就不报错。
 * 这里只给它一个前端好用的名字，读的地方按「字段可能缺失」处理。
 */
export type TaskCost = TaskCostOut;

export type AspectRatio = '9:16' | '16:9' | '1:1';

/** 派生任务：目前只有「去字幕版」 */
export interface SubtitleErase {
  id: string;
  status: TaskStatus;
  progress: number;
  /** 去字幕成片地址；未完成时为 null */
  outputUrl?: string | null;
  errorMessage?: string | null;
}

/** 视频生成任务（后端 /tasks 资源） */
export interface VideoTask {
  id: string;
  title: string;
  status: TaskStatus;
  /** 模型名，如 Seedance 2.5（后端归一后的可读名） */
  model: string;
  /** 模型目录 id，与 `GET /models` 的 id 对齐；历史数据可能为空 */
  modelId?: string | null;
  /** 视频时长（秒） */
  durationSec: number;
  aspectRatio: AspectRatio;
  /** 风格预设与参考图（创建时提交，详情回显） */
  stylePreset?: string | null;
  /** 参考图的**资产库 v2** 资产 id，顺序即提交顺序（对应提示词里的 `{{Mixed N}}`） */
  referenceLibraryIds?: string[];
  /** 绑定的文本资产 id，顺序即提示词里 `{{Text N}}` 的编号 */
  textLibraryIds?: string[];
  /** 0-100，仅 running 时有意义 */
  progress: number;
  coverUrl: string;
  /** 生成参数快照，供详情页/重试使用 */
  prompt: string;
  authorId: string;
  authorName: string;
  favorited: boolean;
  downloadable: boolean;
  /** 当前状态是否允许取消（不含权限判断；权限由页面另行判断） */
  canCancel?: boolean;
  errorMessage?: string;
  createdAt: string;
  updatedAt: string;
  /** 开始生成时间：进度按「已耗时 / 预计耗时」推算 */
  startedAt?: string;
  /**
   * 上游任务标识 `<归档工作区>:<上游 task_id>`。
   *
   * 只在查「排队第几」「限流多久」时用：那些状态只存在上游，我们的库里没有，
   * 硬存一份快照只会让它和上游越走越远。
   */
  externalId?: string | null;
  /** 去字幕版：没有派生过时为 null；卡片与弹窗据此显示进度和「原片/去字幕」切换 */
  subtitleErase?: SubtitleErase | null;
  /** 本次生成的花费；没有计费数据时 `state` 为 unknown —— 别当 0 显示 */
  cost?: TaskCost;
  /**
   * 本次生成所用素材（参考图 / 原片）上的标签名（短名）。
   *
   * 后端在出参里补好（`TaskOut.materialTags`）：素材若当前账号读不到、
   * 或已进回收站，后端就不给它的标签 —— 前端不必再判一遍。
   */
  materialTags?: string[];
}

export type TaskSort = 'createdAt_desc' | 'createdAt_asc' | 'title_asc';
export type TaskScope = 'mine' | 'team' | 'all';

export interface TaskListParams {
  status?: TaskStatus | 'all';
  keyword?: string;
  sort?: TaskSort;
  scope?: TaskScope;
  onlyAuthorized?: boolean;
  /** 只筛引用素材带该标签的视频任务（生图不参与） */
  tagId?: string;
  page?: number;
  pageSize?: number;
}

/**
 * `POST /tasks/{id}/retry` 出参（后端 `TaskRetryOut`）。
 *
 * **不是**整份 `VideoTask`：重试是一个动作，后端只回 `{id, status, updatedAt}`
 * （`task:retry:any` 与 `task:read:all` 是两个开关，替别人重跑一次
 * 不该顺带拿到那份任务的 prompt 与作者）。所以这里单独一个类型，
 * 免得有人按 `VideoTask` 读 `data.title` —— 那会是 `undefined` 且编译通过。
 */
export interface TaskRetryResult {
  id: string;
  /** 重试后的状态，正常为 queued */
  status: TaskStatus;
  /** 状态变更时间（UTC），即重新排队的时间 */
  updatedAt: string;
}

export interface CreateTaskPayload {
  title?: string;
  prompt: string;
  /** 一次提交意图的幂等键：双击/超时重试只创建一条，不重复计费。 */
  idempotencyKey?: string;
  model: string;
  /** 模板库提交时的来源身份（仅统计）。 */
  templateKey?: string;
  templateVersion?: number;
  templateName?: string;
  /**
   * 视频时长（秒）。
   *
   * **可以不传**：有些模型压根不声明 `durationSec`（它有自己的出片时长），
   * 传一个编出来的 5 秒过去反而覆盖了它。后端在模型声明了时才校验档位。
   */
  durationSec?: number;
  aspectRatio: AspectRatio;
  /** 参考图：资产库 v2 的资产 id，顺序即提交顺序（后端按顺序解析，不是所有权凭证） */
  referenceLibraryIds?: string[];
  /** 帧替换选中的候选帧 id（来自模板帧候选批次，追加在库参考之后） */
  frameReferenceIds?: string[];
  /** 提示词 {{Text N}} 对应的文本资产 id，顺序即编号顺序；与参考素材互不混用 */
  textLibraryIds?: string[];
  stylePreset?: string;
  /**
   * 计费模式：`free` 免费队列 / `credits` 积分加速。
   *
   * 只在模型声明了 `billingMode` 参数时可传（当前是 LibTV）；未声明的模型
   * 传这个字段会被后端 400 —— 界面上也不会给这个选项。
   */
  billingMode?: string;
  /**
   * 模型声明的**其余**参数，键与 `GET /models` 的 `paramSchema` 一致
   * （如 `quality` / `seed`）。
   *
   * 后端按模型 schema 校验：**未声明的键会 400**，不是静默忽略。
   * 顶层那几个键（`durationSec` / `aspectRatio` / `stylePreset` /
   * `billingMode`）走各自的字段，不进这里。
   */
  params?: Record<string, string | number | boolean>;
}

export const TASK_STATUS_LABEL: Record<TaskStatus, string> = {
  queued: '排队中',
  running: '生成中',
  completed: '已完成',
  failed: '生成失败',
  cancelled: '已取消',
};

/** 状态为「未结束」→ 列表需要继续轮询 */
export const isTaskInFlight = (task: VideoTask): boolean =>
  task.status === 'running' || task.status === 'queued';

/** 各状态任务数（不受状态筛选影响，受搜索/范围影响） */
export interface TaskStats {
  all: number;
  queued: number;
  running: number;
  completed: number;
  failed: number;
  cancelled: number;
}

export interface TaskListResult extends Paginated<VideoTask> {
  stats: TaskStats;
  /** 当前账号是否有 `task:read:all`：没有时后端会把 all/team 降级为「只看自己」 */
  canReadAll: boolean;
}

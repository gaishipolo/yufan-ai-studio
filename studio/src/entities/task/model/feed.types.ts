import type { ImageFeedItem } from '@/shared/api/schema';
import type { Paginated } from '@/shared/api/types';
import type { TaskCost, TaskListParams, VideoTask } from './types';

export type TaskFeedStatus =
  | 'all'
  | 'queued'
  | 'running'
  | 'completed'
  | 'failed'
  | 'attention'
  | 'cancelled';
export type TaskFeedSource = 'all' | 'video' | 'image';
export interface TaskFeedParams extends Omit<TaskListParams, 'status'> {
  source?: TaskFeedSource;
  status?: TaskFeedStatus;
  /** 只取统计，不组装条目：侧栏角标等常驻组件的轮询口径 */
  statsOnly?: boolean;
}
export interface TaskFeedItem {
  key: string;
  id: string;
  source: Exclude<TaskFeedSource, 'all'>;
  title: string;
  status: string;
  group: TaskFeedStatus;
  createdAt: string;
  progress: number;
  sourceName: string;
  outputUrl?: string | null;
  errorMessage?: string | null;
  detailUrl?: string | null;
  video?: VideoTask | null;
  /** 生图任务的详细投影（尺寸 / 张数 / 提示词 / 现签地址），其他来源为 null */
  image?: ImageFeedItem | null;
  /**
   * 这一条的花费。视频与生图都挂在这里（后端按 source 各查一次计费端口），
   * 生图记录本身不带计费信息，所以卡片和弹窗都从这里取。
   */
  cost?: TaskCost;
}
export interface TaskFeedResult extends Paginated<TaskFeedItem> {
  stats: {
    all: number;
    running: number;
    completed: number;
    failed: number;
    attention: number;
    cancelled: number;
  };
  canReadAll: boolean;
  warnings: string[];
}

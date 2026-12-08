import { api } from '@/shared/api/http';
import type {
  ConfigListOut,
  ConfigUpdateIn,
  ConfigUpdateOut,
  RefreshOut,
  TagDimensionsOut,
} from '@/shared/api/schema';

/**
 * 驱动运维 API —— 目前只有「刷新驱动目录」一个动作。
 *
 * 刷新是**进程级**的：只影响被打到的那个实例，多实例靠各自的 5 分钟周期
 * 刷新收敛。这个语义由后端决定，前端不假装「刷新一次全集群都生效」。
 *
 * 审计（谁在何时刷了什么）后端目前只有日志、没有可查询接口，所以页面不提供
 * 历史列表 —— 摆一个查不出东西的入口比没有更糟。
 */
export const driverApi = {
  refresh: () => api.post<RefreshOut>('/model-driver/refresh'),
  /** 运行时配置清单：密钥只有指纹，不回显明文 */
  config: () => api.get<ConfigListOut>('/model-driver/config'),
  updateConfig: (payload: ConfigUpdateIn) =>
    api.put<ConfigUpdateOut>('/model-driver/config', payload),
  /**
   * 任务中心卡片显示哪些标签、能按哪些标签筛选：当前配置 + 词表里可选的一级维度。
   *
   * 这一项同时管**显示与筛选** —— 勾了「产品」，卡片上就只摆产品这个维度下面的
   * 二级取值，标签筛选也只列这些取值；不勾任何，卡片照旧显示素材上的全部标签，
   * 筛选可选全部。
   */
  tagDimensions: () => api.get<TagDimensionsOut>('/model-driver/tag-dimensions'),
  updateTagDimensions: (dimensionIds: string[]) =>
    api.put<TagDimensionsOut>('/model-driver/tag-dimensions', { dimensionIds }),
};

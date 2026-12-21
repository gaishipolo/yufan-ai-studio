import { api } from '@/shared/api/http';
import type {
  TeardownLlmDebugIn,
  TeardownLlmDebugOptionsOut,
  TeardownLlmDebugOut,
  TeardownLlmFeatureOut,
  TeardownLlmSettingsIn,
} from '@/shared/api/schema';

/** 创意拆解调试接口（路由挂在拆解模块，权限沿用 llm_config:write）。 */
export const teardownLlmApi = {
  /** 创意拆解各功能的 LLM 配置与可调试样例（已完成报告 / 模板 / 脚本草稿）。 */
  options: () => api.get<TeardownLlmDebugOptionsOut>('/teardown/llm-debug/options'),
  /** 用样例运行一次创意拆解某项功能：只调模型，不创建任务、不改生产配置。 */
  run: (payload: TeardownLlmDebugIn) =>
    api.post<TeardownLlmDebugOut>('/teardown/llm-debug/run', payload, {
      // 后端单次调用超时 180s，前端留出余量。
      timeout: 210_000,
    }),
  /** 显式保存某项功能的生产配置；下一轮正式任务生效。 */
  saveFeature: (feature: string, payload: TeardownLlmSettingsIn) =>
    api.put<TeardownLlmFeatureOut>(
      `/teardown/llm-debug/features/${encodeURIComponent(feature)}`,
      payload,
    ),
};

export type {
  TeardownLlmDebugIn,
  TeardownLlmDebugOptionsOut,
  TeardownLlmDebugOut,
  TeardownLlmFeatureOut,
  TeardownLlmSettingsIn,
};

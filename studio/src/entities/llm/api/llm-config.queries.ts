import { useQuery } from '@tanstack/react-query';
import { llmConfigApi } from './llm-config.api';

/**
 * 素材分类生产配置的查询键与 hook。
 *
 * 键收在实体里：LLM 配置测试页与素材库发起确认都从同一处取，避免各页面
 * 手写 `['llm', ...]` 后缓存对不上。两个接口的权限口径不同：
 *
 * - `classificationSettings` 是完整配置（提示词 / 参数 / 预算），`llm_config:read`；
 * - `classificationModel` 只回模型 id，`mixcut:asset:classify`，给发起确认用。
 */
export const llmConfigKeys = {
  all: ['llm'] as const,
  classificationSettings: ['llm', 'classification-settings'] as const,
  classificationModel: ['llm', 'classification-model'] as const,
};

/** 完整生产配置：LLM 配置页「素材分类测试」预填表单用。 */
export function useClassificationSettings() {
  return useQuery({
    queryKey: llmConfigKeys.classificationSettings,
    queryFn: llmConfigApi.classificationSettings,
  });
}

/**
 * 当前生产模型 id：素材库发起确认用，classify 权限即可读。
 *
 * 只回答「会调用哪个付费模型」；没保存过时 `model` 为空串，确认按钮据此禁用。
 */
export function useClassificationModel() {
  return useQuery({
    queryKey: llmConfigKeys.classificationModel,
    queryFn: llmConfigApi.classificationModel,
    staleTime: 30_000,
  });
}

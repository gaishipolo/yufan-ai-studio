import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  mixcutClassificationApi,
  type MixcutClassificationSettingsIn,
} from './classification.api';

/**
 * 素材分类生产配置的查询键与 hook。
 *
 * 键收在实体里：分类测试面板与素材库发起确认都从同一处取，避免各页面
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

/** 完整生产配置：分类测试面板预填表单用。 */
export function useClassificationSettings() {
  return useQuery({
    queryKey: llmConfigKeys.classificationSettings,
    queryFn: mixcutClassificationApi.classificationSettings,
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
    queryFn: mixcutClassificationApi.classificationModel,
    staleTime: 30_000,
  });
}

/**
 * 覆盖生产配置，并把**两份缓存一起**处理。
 *
 * 保存成功既写回完整配置（同一份数据的完整视图，省一次请求），也失效
 * 轻量模型查询；后者带 30s staleTime，不失效会让确认弹窗显示旧模型。
 */
export function useSaveClassificationSettings() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (payload: MixcutClassificationSettingsIn) =>
      mixcutClassificationApi.saveClassificationSettings(payload),
    onSuccess: (saved) => {
      client.setQueryData(llmConfigKeys.classificationSettings, saved);
      void client.invalidateQueries({ queryKey: llmConfigKeys.classificationModel });
    },
  });
}

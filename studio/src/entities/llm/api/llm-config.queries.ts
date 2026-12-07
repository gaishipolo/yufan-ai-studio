import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { llmConfigApi, type MixcutClassificationSettingsIn } from './llm-config.api';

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

/**
 * 覆盖生产配置，并把**两份缓存一起**处理。
 *
 * 只刷 `classificationSettings` 不够：模型 id 走的是另一条查询，还带 30s
 * staleTime——保存完再打开素材库确认弹窗，会在这 30s 里显示刚被换掉的旧模型。
 * 所以保存成功既写回完整配置（同一份数据的完整视图，省一次请求），也失效
 * 轻量模型查询（它可能没挂载：弹窗关着，失效后下次打开才重取）。
 */
export function useSaveClassificationSettings() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (payload: MixcutClassificationSettingsIn) =>
      llmConfigApi.saveClassificationSettings(payload),
    onSuccess: (saved) => {
      client.setQueryData(llmConfigKeys.classificationSettings, saved);
      void client.invalidateQueries({ queryKey: llmConfigKeys.classificationModel });
    },
  });
}

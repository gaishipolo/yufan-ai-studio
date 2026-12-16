import { api } from '@/shared/api/http';
import type {
  FetchModelsIn,
  FetchModelsOut,
  LlmModelOut,
  LlmProviderOut,
  LlmProvidersOut,
  MixcutClassificationSettingsIn,
  MixcutClassificationSettingsOut,
  MixcutClassifyModelOut,
  MixcutClassifyTestIn,
  MixcutClassifyTestOut,
  ProviderTestOut,
  RandomRewriteSettingsIn,
  RandomRewriteSettingsOut,
  RewriteDebugIn,
  RewriteDebugOptionsOut,
  RewriteDebugOut,
  SaveProviderIn,
  TeardownLlmDebugIn,
  TeardownLlmDebugOptionsOut,
  TeardownLlmDebugOut,
  TeardownLlmFeatureOut,
  TeardownLlmSettingsIn,
} from '@/shared/api/schema';

/** LLM 供应商配置 API：密钥明文永不回显，只有掩码与指纹。 */
export const llmConfigApi = {
  list: () => api.get<LlmProvidersOut>('/llm-config/providers'),
  save: (payload: SaveProviderIn) => api.put<LlmProviderOut>('/llm-config/providers', payload),
  remove: (name: string) => api.delete<LlmProvidersOut>(`/llm-config/providers/${name}`),
  /** 重命名供应商：后端同步迁移 env 键、模型前缀与降级链。 */
  rename: (name: string, newName: string) =>
    api.post<LlmProviderOut>(`/llm-config/providers/${name}/rename`, {name: newName}),
  /** 保存默认模型与降级顺序：第一项为默认模型。 */
  saveModelChain: (models: string[]) =>
    api.put<LlmProvidersOut>('/llm-config/model-chain', { models }),
  /** 从网关 GET /models 拉真实模型 id（只读外网请求）；草稿可带未保存的网关/密钥。 */
  fetchModels: (name: string, draft: FetchModelsIn = {}) =>
    api.post<FetchModelsOut>(`/llm-config/providers/${name}/models:fetch`, draft),
  /** 发一条最小请求验文本往返，不是只看 HTTP 200。 */
  test: (name: string, modelId: string = '') =>
    api.post<ProviderTestOut>(
      `/llm-config/providers/${name}/test?modelId=${encodeURIComponent(modelId)}`,
    ),
  /**
   * 随机改写调试：路由挂在模板模块（要读模板并做编译预览），权限沿用
   * `llm_config:write`。只调模型 + 编译，不创建任务。
   */
  debugTemplates: () =>
    api.get<RewriteDebugOptionsOut>('/template-specs/debug/templates'),
  debugRewrite: (payload: RewriteDebugIn) =>
    api.post<RewriteDebugOut>('/template-specs/debug/rewrite', payload, {
      // 与正式编译同预算：后端总预算 180s，前端留出余量。
      timeout: 210_000,
    }),
  /** 把当前 system prompt / 温度 / 模型保存为生产随机改写配置。 */
  saveRandomSettings: (payload: RandomRewriteSettingsIn) =>
    api.put<RandomRewriteSettingsOut>('/template-specs/debug/settings', payload),

  /* ------------------------------------------------------------------
   * 素材分类测试：路由挂在混剪模块（要读词表与素材原片），权限仍是
   * `llm_config:write`，与随机改写调试同一个习惯 —— 请求写在调用方实体里。
   * ------------------------------------------------------------------ */

  /**
   * 用一条现有剪辑素材跑一次视频分类。
   *
   * 只读：不写素材、不写建议、不改生产配置。模型回复解析失败也是 HTTP 200 +
   * `ok=false`（调用本身成功且已计费），页面必须同时展示原始响应与原因。
   */
  classificationTest: (payload: MixcutClassifyTestIn) =>
    api.post<MixcutClassifyTestOut>('/mixcut/classification/test', payload, {
      // 后端总预算上限 600s，再算上整段视频 base64 上传的时间，前端留出余量。
      timeout: 620_000,
    }),
  /** 读取分类生产配置；没保存过时返回代码默认值（`customized=false`）。 */
  classificationSettings: () =>
    api.get<MixcutClassificationSettingsOut>('/mixcut/classification/settings'),
  /**
   * 只读当前生产分类模型 id（`mixcut:asset:classify`）。
   *
   * 素材库发起确认只需要摊开「会调用哪个付费模型」，不该因此拿到提示词与
   * 采样参数；完整的生产配置仍走 `classificationSettings`（`llm_config:read`）。
   */
  classificationModel: () =>
    api.get<MixcutClassifyModelOut>('/mixcut/classification/model'),
  /** 显式覆盖生产配置：只有点「覆盖生产配置」才写，测试运行不经过这里。 */
  saveClassificationSettings: (payload: MixcutClassificationSettingsIn) =>
    api.put<MixcutClassificationSettingsOut>('/mixcut/classification/settings', payload),

  /* ------------------------------------------------------------------
   * 创意拆解调试：路由挂在拆解模块（要读报告 / 模板 / 词表），权限仍是
   * `llm_config:write`，与随机改写调试同一个习惯。
   * ------------------------------------------------------------------ */

  /** 创意拆解各功能的 LLM 配置与可调试样例（已完成报告 / 模板 / 脚本草稿）。 */
  teardownDebugOptions: () =>
    api.get<TeardownLlmDebugOptionsOut>('/teardown/llm-debug/options'),
  /** 用样例运行一次创意拆解某项功能：只调模型，不创建任务、不改生产配置。 */
  teardownDebugRun: (payload: TeardownLlmDebugIn) =>
    api.post<TeardownLlmDebugOut>('/teardown/llm-debug/run', payload, {
      // 后端单次调用超时 180s，前端留出余量。
      timeout: 210_000,
    }),
  /** 显式保存某项功能的生产配置；下一轮正式任务生效。 */
  saveTeardownFeature: (feature: string, payload: TeardownLlmSettingsIn) =>
    api.put<TeardownLlmFeatureOut>(
      `/teardown/llm-debug/features/${encodeURIComponent(feature)}`,
      payload,
    ),
};

export type {
  LlmModelOut,
  LlmProviderOut,
  MixcutClassificationSettingsIn,
  MixcutClassificationSettingsOut,
  MixcutClassifyModelOut,
  MixcutClassifyTestIn,
  MixcutClassifyTestOut,
  RandomRewriteSettingsIn,
  RandomRewriteSettingsOut,
  RewriteDebugIn,
  RewriteDebugOptionsOut,
  RewriteDebugOut,
  TeardownLlmDebugIn,
  TeardownLlmDebugOptionsOut,
  TeardownLlmDebugOut,
  TeardownLlmFeatureOut,
  TeardownLlmSettingsIn,
};

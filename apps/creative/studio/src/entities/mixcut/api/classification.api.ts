import { api } from '@/shared/api/http';
import type {
  MixcutClassificationSettingsIn,
  MixcutClassificationSettingsOut,
  MixcutClassifyModelOut,
  MixcutClassifyTestIn,
  MixcutClassifyTestOut,
} from '@/shared/api/schema';

/** 混剪素材分类的 LLM 配置 / 测试接口（路由挂在混剪模块，权限沿用 llm_config:*）。 */
export const mixcutClassificationApi = {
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
};

export type {
  MixcutClassificationSettingsIn,
  MixcutClassificationSettingsOut,
  MixcutClassifyModelOut,
  MixcutClassifyTestIn,
  MixcutClassifyTestOut,
};

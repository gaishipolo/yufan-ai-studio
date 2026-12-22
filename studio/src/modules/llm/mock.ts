import type { MockContext, MockRoute } from '@/mocks/kernel';
import type { LlmModelOut, LlmProviderOut } from '@/shared/api/schema';

/**
 * LLM 配置页的 mock。
 *
 * 这一屏原先在 mock 模式下也是「未实现的接口」红框，供应商卡片、默认模型与
 * 降级顺序都看不到。补上之后，这一页才有内容可看、可截图、可验状态语言：
 * - `GET    /llm-config/providers`            供应商清单 + 默认模型链
 * - `PUT    /llm-config/providers`            新增 / 更新供应商
 * - `DELETE /llm-config/providers/:name`      删除供应商
 * - `POST   /llm-config/providers/:name/rename` 改名（连同模型前缀一起改）
 * - `PUT    /llm-config/model-chain`           保存默认模型与降级顺序
 * - `POST   /llm-config/providers/:name/models:fetch` 拉取上游模型
 * - `POST   /llm-config/providers/:name/test`  发一条最小请求验往返
 *
 * 密钥与真后端一致：**只给掩码，不回显明文**。
 */

const PROVIDERS: LlmProviderOut[] = [
  {
    name: 'openai',
    baseUrl: 'https://api.openai.com/v1',
    apiKeyConfigured: true,
    apiKeyMasked: 'sk-••••••••3f9a',
    apiKeyFingerprint: 'sha256:1a2b…9c0d',
    source: 'environment',
    models: [
      { id: 'openai/gpt-4o', upstream: 'gpt-4o' },
      { id: 'openai/gpt-4o-mini', upstream: 'gpt-4o-mini' },
      { id: 'openai/o4-mini', upstream: 'o4-mini' },
    ],
  },
  {
    name: 'anthropic',
    baseUrl: 'https://api.anthropic.com/v1',
    apiKeyConfigured: true,
    apiKeyMasked: 'sk-ant-••••••••7c21',
    apiKeyFingerprint: 'sha256:4e5f…1b2c',
    source: 'database',
    models: [
      { id: 'anthropic/claude-3-5-sonnet', upstream: 'claude-3-5-sonnet-20241022' },
      { id: 'anthropic/claude-3-5-haiku', upstream: 'claude-3-5-haiku-20241022' },
    ],
  },
  {
    name: 'dashscope',
    baseUrl: 'https://dashscope.aliyuncs.com/compatible-mode/v1',
    apiKeyConfigured: false,
    source: 'default',
    configError: '未配置密钥，调用会直接失败',
    models: [{ id: 'dashscope/qwen-max', upstream: 'qwen-max' }],
  },
];

/** 默认模型与降级顺序：第一项是默认模型。 */
let MODEL_CHAIN: string[] = [
  'openai/gpt-4o',
  'anthropic/claude-3-5-sonnet',
  'openai/gpt-4o-mini',
];

function providerOf(name: string): LlmProviderOut | undefined {
  return PROVIDERS.find(provider => provider.name === name);
}

function providersOut() {
  return { providers: PROVIDERS, modelChain: [...MODEL_CHAIN] };
}

/** 调试页签可选的模板（与后端一致的形状：key / name / version / status）。 */
const DEBUG_TEMPLATES = [
  { key: 'product-replace', name: '商品替换', version: 3, status: 'published' },
  { key: 'person-swap', name: '人物替换', version: 2, status: 'published' },
  { key: 'scene-restyle', name: '场景重绘', version: 1, status: 'draft' },
] as const;

const DEFAULT_SYSTEM_PROMPT =
  '你是短视频分镜编剧。把用户输入改写成结构化的分镜描述，保持主体、镜头与氛围三段。';

/** 当前生效的随机改写配置（页面读它当「现在的值」）。 */
const CURRENT_SETTINGS = {
  model: 'openai/gpt-4o',
  systemPrompt: DEFAULT_SYSTEM_PROMPT,
  temperature: 0.7,
  maxTokens: 8000,
  callTimeoutSec: 120,
  totalBudgetSec: 180,
};

/** 模型 id 里供应商前缀的第一段。 */
function vendorOf(modelId: string): string {
  return modelId.split('/')[0] ?? '';
}

export const routes: MockRoute[] = [
  {
    method: 'GET',
    pattern: /^\/llm-config\/providers$/,
    handler: () => providersOut(),
  },
  {
    method: 'PUT',
    pattern: /^\/llm-config\/providers$/,
    handler: (ctx: MockContext) => {
      const name = String(ctx.body.name ?? '').trim().toLowerCase();
      const baseUrl = String(ctx.body.baseUrl ?? '');
      const apiKey = typeof ctx.body.apiKey === 'string' ? ctx.body.apiKey : '';
      const models = (ctx.body.models ?? []) as LlmModelOut[];
      const existing = providerOf(name);
      const next: LlmProviderOut = {
        ...(existing ?? { name, apiKeyConfigured: false, source: 'database' }),
        name,
        baseUrl,
        models,
      };
      if (apiKey) {
        next.apiKeyConfigured = true;
        next.apiKeyMasked = 'sk-••••••••' + apiKey.slice(-4);
        next.apiKeyFingerprint = 'sha256:mock…' + apiKey.slice(-4);
      }
      delete next.configError;
      const index = PROVIDERS.findIndex(provider => provider.name === name);
      if (index >= 0) PROVIDERS[index] = next;
      else PROVIDERS.push(next);
      return next;
    },
  },
  {
    method: 'DELETE',
    pattern: /^\/llm-config\/providers\/([^/]+)$/,
    handler: (ctx: MockContext) => {
      const name = ctx.path.split('/')[3] ?? '';
      const index = PROVIDERS.findIndex(provider => provider.name === name);
      if (index < 0) return providersOut();
      PROVIDERS.splice(index, 1);
      MODEL_CHAIN = MODEL_CHAIN.filter(modelId => vendorOf(modelId) !== name);
      return providersOut();
    },
  },
  {
    method: 'POST',
    pattern: /^\/llm-config\/providers\/([^/]+)\/rename$/,
    handler: (ctx: MockContext) => {
      const oldName = ctx.path.split('/')[3] ?? '';
      const newName = String(ctx.body.name ?? '').trim().toLowerCase();
      const provider = providerOf(oldName);
      if (!provider) return providersOut();
      provider.name = newName;
      provider.models = (provider.models ?? []).map(model => ({
        ...model,
        id: model.id.startsWith(oldName + '/')
          ? newName + '/' + model.id.slice(oldName.length + 1)
          : model.id,
      }));
      MODEL_CHAIN = MODEL_CHAIN.map(modelId =>
        modelId.startsWith(oldName + '/')
          ? newName + '/' + modelId.slice(oldName.length + 1)
          : modelId,
      );
      return provider;
    },
  },
  {
    method: 'PUT',
    pattern: /^\/llm-config\/model-chain$/,
    handler: (ctx: MockContext) => {
      const models = (ctx.body.models ?? []) as string[];
      MODEL_CHAIN = models;
      return providersOut();
    },
  },
  {
    method: 'POST',
    pattern: /^\/llm-config\/providers\/([^/]+)\/models:fetch$/,
    handler: (ctx: MockContext) => {
      const name = ctx.path.split('/')[3] ?? '';
      const provider = providerOf(name);
      if (!provider) {
        return { models: [] };
      }
      return { models: provider.models ?? [] };
    },
  },
  {
    /* 「随机改写调试」页签的三个接口。路由挂在模板模块（要读模板并做编译预览），
       但入口是 LLM 配置页、权限也跟它走，所以放在这里的 mock 里。 */
    method: 'GET',
    pattern: /^\/template-specs\/debug\/templates$/,
    handler: () => ({
      templates: DEBUG_TEMPLATES,
      defaultSystemPrompt: DEFAULT_SYSTEM_PROMPT,
      defaultTemperature: 0.7,
      maxSourceChars: 4000,
      currentSettings: CURRENT_SETTINGS,
      customized: false,
    }),
  },
  {
    method: 'POST',
    pattern: /^\/template-specs\/debug\/rewrite$/,
    handler: (ctx: MockContext) => {
      const templateKey = String(ctx.body.templateKey ?? '');
      const source = String(ctx.body.systemPrompt ?? DEFAULT_SYSTEM_PROMPT);
      return {
        ok: true,
        requestedModel: String(ctx.body.model ?? CURRENT_SETTINGS.model),
        systemPrompt: source,
        userPayload: '{\n  "subject": "暴雨中的汽车特写",\n  "duration": 5,\n  "ratio": "9:16"\n}',
        requestParams: {
          model: String(ctx.body.model ?? CURRENT_SETTINGS.model),
          temperature: ctx.body.temperature ?? CURRENT_SETTINGS.temperature,
          max_tokens: ctx.body.maxTokens ?? CURRENT_SETTINGS.maxTokens,
        },
        rawOutput: '{\n  "rewritten": true,\n  "template": "' + templateKey + '"\n}',
        rewrittenTexts: {
          prompt: '雨夜里的城市街道，一辆黑色轿车停在霓虹灯牌下，车窗反射出流动的光斑，镜头由远及近缓推至前保险杠，雨滴顺着车身滑落。',
          negative: '避免过曝、避免车牌清晰、避免畸变手部',
        },
        finalPrompt:
          '【主体】暴雨中的汽车特写\n【镜头】中景缓推\n【氛围】雨夜霓虹，冷调高对比\n【时长】5 秒\n【画幅】9:16 竖版',
        referenceLibraryIds: ['lib_001', 'lib_004'],
        textLibraryIds: ['txt_002'],
        compiledParams: { duration: 5, ratio: '9:16' },
        /* 面板底部那一行读的字段：平台模型 / 上游模型 / finish / 耗时 / tokens。
           少了它们，页面上一排就是「—」，看不出这次改写到底走了哪条链路。 */
        llmPlatformModel: 'openai/gpt-4o',
        llmModel: 'gpt-4o',
        finishReason: 'stop',
        latencyMs: 842,
        usage: { promptTokens: 216, completionTokens: 94, totalTokens: 310 },
        promptLength: 96,
        promptLimit: 4000,
        capability: 'text',
      };
    },
  },
  {
    method: 'PUT',
    pattern: /^\/template-specs\/debug\/settings$/,
    handler: (ctx: MockContext) => {
      CURRENT_SETTINGS.model = String(ctx.body.model ?? CURRENT_SETTINGS.model);
      CURRENT_SETTINGS.systemPrompt = String(ctx.body.systemPrompt ?? CURRENT_SETTINGS.systemPrompt);
      CURRENT_SETTINGS.temperature = Number(
        ctx.body.temperature ?? CURRENT_SETTINGS.temperature,
      );
      CURRENT_SETTINGS.maxTokens = Number(
        ctx.body.maxTokens ?? CURRENT_SETTINGS.maxTokens,
      );
      CURRENT_SETTINGS.callTimeoutSec = Number(
        ctx.body.callTimeoutSec ?? CURRENT_SETTINGS.callTimeoutSec,
      );
      CURRENT_SETTINGS.totalBudgetSec = Number(
        ctx.body.totalBudgetSec ?? CURRENT_SETTINGS.totalBudgetSec,
      );
      return { ...CURRENT_SETTINGS };
    },
  },
  {
    method: 'POST',
    pattern: /^\/llm-config\/providers\/([^/]+)\/test$/,
    handler: (ctx: MockContext) => {
      const name = ctx.path.split('/')[3] ?? '';
      const provider = providerOf(name);
      if (!provider) {
        return { model: '', text: '', finishReason: 'error' };
      }
      const modelId = String(ctx.params.modelId ?? '') || provider.models?.[0]?.id || '';
      return {
        model: modelId,
        text: '连接正常',
        finishReason: 'stop',
        promptTokens: 12,
        completionTokens: 6,
      };
    },
  },
];

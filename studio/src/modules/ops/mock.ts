import type { MockContext, MockRoute } from '@/mocks/kernel';
import type { ConfigItemOut } from '@/shared/api/schema';

/**
 * 运维页的 mock。
 *
 * 之前这一屏在 mock 模式下只有一条「未实现的接口」红框 —— 视觉没法看，
 * 状态语言（配置分组、密钥掩码、开关）也就没法验。补上之后：
 * - `GET  /model-driver/config`  运行时配置清单（密钥只给掩码，不回显明文）
 * - `PUT  /model-driver/config`  保存配置（返回本次改动的键）
 * - `POST /model-driver/refresh` 刷新驱动目录
 *
 * 数据形状与后端契约一致（`shared/api/schema.ts` 的 ConfigListOut / RefreshOut），
 * 免得前端在 mock 下看到一套形状、连上真后端又变一套。
 */

/** 运行时配置项：白名单、供应商接入、功能开关三组。 */
const CONFIG_ITEMS: ConfigItemOut[] = [
  {
    key: 'MODEL_ALLOWLIST',
    label: '模型白名单',
    group: '白名单',
    secret: false,
    value: 'seedance-2.5,seedance-2.0,vidu-q1,agnes-image-2.5',
    configured: true,
    source: 'database',
    editable: true,
    required: true,
    hint: '逗号分隔；留空会让落盘与外部入库静默降级',
  },
  {
    key: 'MODEL_DRIVER_DIR',
    label: '模型驱动目录',
    group: '白名单',
    secret: false,
    value: './drivers',
    configured: true,
    source: 'default',
    editable: false,
  },
  {
    key: 'OPENAI_API_KEY',
    label: 'OpenAI 密钥',
    group: '供应商接入',
    secret: true,
    configured: true,
    masked: 'sk-••••••••3f9a',
    fingerprint: 'sha256:1a2b…9c0d',
    source: 'environment',
    editable: false,
    hint: '由进程环境变量提供，页面改动不会影响生效值',
  },
  {
    key: 'ANTHROPIC_API_KEY',
    label: 'Anthropic 密钥',
    group: '供应商接入',
    secret: true,
    configured: false,
    masked: '未配置',
    source: 'database',
    editable: true,
    hint: '留空表示不改',
  },
  {
    key: 'LIBTV_API_KEY',
    label: 'LibTV 密钥',
    group: '供应商接入',
    secret: true,
    configured: true,
    masked: 'ltv_••••••••7c21',
    fingerprint: 'sha256:4e5f…1b2c',
    source: 'database',
    editable: true,
  },
  {
    key: 'LIBTV_FREE_QUEUE_ENABLED',
    label: 'LibTV 免费队列',
    group: '功能开关',
    secret: false,
    value: 'false',
    configured: true,
    source: 'database',
    editable: true,
    inputType: 'boolean',
    hint: '开启后走免费队列，优先级低于付费队列',
  },
  {
    key: 'LIBTV_MAX_CONCURRENCY',
    label: 'LibTV 最大并发',
    group: '功能开关',
    secret: false,
    value: '2',
    configured: true,
    source: 'database',
    editable: true,
    inputType: 'number',
    hint: '单个副本同时在飞的 LibTV 任务数',
  },
  {
    key: 'TEMPLATE_RANDOM_REWRITE',
    label: '模板随机改写',
    group: '功能开关',
    secret: false,
    value: 'true',
    configured: true,
    source: 'database',
    editable: true,
    inputType: 'boolean',
  },
];

export const routes: MockRoute[] = [
  {
    method: 'GET',
    pattern: /^\/model-driver\/config$/,
    handler: () => ({
      items: CONFIG_ITEMS,
      envFile: '.env',
      groups: ['白名单', '供应商接入', '功能开关'],
    }),
  },
  {
    method: 'PUT',
    pattern: /^\/model-driver\/config$/,
    handler: (ctx: MockContext) => {
      const values = (ctx.body.values ?? {}) as Record<string, string>;
      const updated: string[] = [];
      const unchanged: string[] = [];
      for (const item of CONFIG_ITEMS) {
        if (!(item.key in values)) continue;
        if (values[item.key] === (item.value ?? '')) {
          unchanged.push(item.key);
          continue;
        }
        item.value = values[item.key];
        item.configured = true;
        updated.push(item.key);
      }
      return { updated, unchanged, skipped: [] };
    },
  },
  {
    method: 'POST',
    pattern: /^\/model-driver\/refresh$/,
    handler: () => ({
      added: [],
      kept: ['seedance', 'vidu', 'agnes', 'libtv'],
      changedFiles: [],
      missingHandlers: [],
      errors: [],
      operator: 'admin',
      refreshedAt: '2026-12-06T13:20:00Z',
    }),
  },
];

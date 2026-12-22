import { useEffect, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { ChevronDown, ChevronUp, Plus, Trash2 } from 'lucide-react';
import { asrConfigApi, type AsrProviderOut } from '@/entities/asr/api/asr-config.api';
import type { AsrHttpConfigIn } from '@/shared/api/schema';
import {
  Button,
  CardBadge,
  ConfirmDialog,
  FormField,
  IconButton,
  Modal,
  Notice,
  PageHeader,
  Select,
  TextInput,
} from '@/shared/ui';
import { ApiError } from '@/shared/api/types';
import { useCan } from '@/shared/access/use-access';

/** 通用 HTTP ASR 供应商配置页：填接口地址、同步/异步、请求模板与返回映射，配置降级链。 */

interface ConfigForm {
  model: string;
  mode: 'sync' | 'async';
  url: string;
  method: string;
  headersText: string;
  authHeader: string;
  authPrefix: string;
  contentType: 'json' | 'multipart';
  bodyTemplate: string;
  formFieldsText: string;
  fileField: string;
  language: string;
  timeoutSec: string;
  maxDurationSec: string;
  maxBytes: string;
  textPath: string;
  segmentsPath: string;
  segmentText: string;
  segmentStart: string;
  segmentEnd: string;
  timeUnit: 'sec' | 'ms';
  languagePath: string;
  taskIdPath: string;
  pollUrl: string;
  pollMethod: string;
  pollHeadersText: string;
  statusPath: string;
  successValuesText: string;
  failureValuesText: string;
  resultUrlPath: string;
  pollIntervalSec: string;
  pollTimeoutSec: string;
}

interface Draft extends ConfigForm {
  name: string;
  apiKey: string;
  apiKeyMasked: string;
}

const emptyForm = (): ConfigForm => ({
  model: '',
  mode: 'sync',
  url: '',
  method: 'POST',
  headersText: '{}',
  authHeader: 'Authorization',
  authPrefix: 'Bearer ',
  contentType: 'json',
  bodyTemplate: '',
  formFieldsText: '{}',
  fileField: 'file',
  language: '',
  timeoutSec: '120',
  maxDurationSec: '0',
  maxBytes: '0',
  textPath: '',
  segmentsPath: '',
  segmentText: 'text',
  segmentStart: 'start',
  segmentEnd: 'end',
  timeUnit: 'sec',
  languagePath: '',
  taskIdPath: '',
  pollUrl: '',
  pollMethod: 'GET',
  pollHeadersText: '{}',
  statusPath: '',
  successValuesText: 'SUCCEEDED',
  failureValuesText: 'FAILED, CANCELED',
  resultUrlPath: '',
  pollIntervalSec: '3',
  pollTimeoutSec: '300',
});

const emptyDraft = (): Draft => ({
  ...emptyForm(),
  name: '',
  apiKey: '',
  apiKeyMasked: '',
});

const QWEN_SYNC_BODY = JSON.stringify(
  {
    model: '{{model}}',
    input: {
      messages: [
        {
          role: 'user',
          content: [
            { type: 'input_audio', input_audio: { data: '{{audio_data_uri}}' } },
          ],
        },
      ],
    },
    parameters: { format: 'wav', sample_rate: '16000' },
  },
  null,
  2,
);

interface Preset {
  key: string;
  label: string;
  name: string;
  patch: Partial<ConfigForm>;
}

const PRESETS: Preset[] = [
  {
    key: 'minimax',
    label: 'MiniMax ASR（multipart 上传，同步）',
    name: 'minimax',
    patch: {
      model: 'asr-1.0',
      mode: 'sync',
      url: 'https://api.minimax.cn/v1/speech_to_text',
      contentType: 'multipart',
      formFieldsText: JSON.stringify(
        { model: '{{model}}', response_format: 'verbose_json' },
        null,
        2,
      ),
      fileField: 'file',
      textPath: 'text',
      segmentsPath: 'segments',
      segmentStart: 'start',
      segmentEnd: 'end',
      timeUnit: 'sec',
      maxDurationSec: '500',
      maxBytes: '52428800',
    },
  },
  {
    key: 'qwen-sync',
    label: '千问 ASR 同步（JSON + Base64 Data URI）',
    name: 'qwen',
    patch: {
      model: 'qwen-audio-3.1-asr-flash',
      mode: 'sync',
      url: 'https://cn-beijing.maas.qianwenaiapi.com/api/v1/services/aigc/multimodal-generation/generation',
      headersText: JSON.stringify({ 'X-DashScope-SSE': 'disable' }, null, 2),
      contentType: 'json',
      bodyTemplate: QWEN_SYNC_BODY,
      textPath: 'output.text',
      segmentsPath: 'output.sentence.words',
      segmentStart: 'begin_time',
      segmentEnd: 'end_time',
      timeUnit: 'ms',
      maxDurationSec: '300',
    },
  },
  {
    key: 'openai-compatible',
    label: 'OpenAI 兼容转写（multipart 上传，同步）',
    name: 'whisper',
    patch: {
      model: 'whisper-1',
      mode: 'sync',
      url: 'https://api.openai.com/v1/audio/transcriptions',
      contentType: 'multipart',
      formFieldsText: JSON.stringify(
        { model: '{{model}}', response_format: 'verbose_json' },
        null,
        2,
      ),
      fileField: 'file',
      textPath: 'text',
      segmentsPath: 'segments',
      segmentStart: 'start',
      segmentEnd: 'end',
      timeUnit: 'sec',
      maxBytes: '25000000',
    },
  },
  {
    key: 'qwen-async',
    label: '千问 ASR 异步 filetrans（音频公网 URL）',
    name: 'qwen_async',
    patch: {
      model: 'qwen-audio-3.1-asr-flash-filetrans',
      mode: 'async',
      url: 'https://cn-beijing.maas.qianwenaiapi.com/api/v1/services/audio/asr/transcription',
      headersText: JSON.stringify({ 'X-DashScope-Async': 'enable' }, null, 2),
      contentType: 'json',
      bodyTemplate: JSON.stringify(
        {
          model: '{{model}}',
          input: { file_urls: ['{{audio_url}}'] },
          parameters: {},
        },
        null,
        2,
      ),
      textPath: 'transcripts[0].text',
      segmentsPath: 'transcripts[0].sentences',
      segmentStart: 'begin_time',
      segmentEnd: 'end_time',
      timeUnit: 'ms',
      taskIdPath: 'output.task_id',
      pollUrl: 'https://cn-beijing.maas.qianwenaiapi.com/api/v1/tasks/{{task_id}}',
      pollMethod: 'GET',
      statusPath: 'output.task_status',
      successValuesText: 'SUCCEEDED',
      failureValuesText: 'FAILED, CANCELED',
      resultUrlPath: 'output.results[0].transcription_url',
      pollIntervalSec: '3',
      pollTimeoutSec: '600',
    },
  },
];

function toForm(cfg: AsrHttpConfigIn | null | undefined): ConfigForm {
  const base = emptyForm();
  if (!cfg) return base;
  return {
    model: cfg.model ?? base.model,
    mode: cfg.mode === 'async' ? 'async' : 'sync',
    url: cfg.url ?? base.url,
    method: cfg.method ?? base.method,
    headersText: JSON.stringify(cfg.headers ?? {}, null, 2),
    authHeader: cfg.authHeader ?? base.authHeader,
    authPrefix: cfg.authPrefix ?? base.authPrefix,
    contentType: cfg.contentType === 'multipart' ? 'multipart' : 'json',
    bodyTemplate: cfg.bodyTemplate ?? '',
    formFieldsText: JSON.stringify(cfg.formFields ?? {}, null, 2),
    fileField: cfg.fileField ?? base.fileField,
    language: cfg.language ?? '',
    timeoutSec: String(cfg.timeoutSec ?? 120),
    maxDurationSec: String(cfg.maxDurationSec ?? 0),
    maxBytes: String(cfg.maxBytes ?? 0),
    textPath: cfg.textPath ?? '',
    segmentsPath: cfg.segmentsPath ?? '',
    segmentText: cfg.segmentText ?? base.segmentText,
    segmentStart: cfg.segmentStart ?? base.segmentStart,
    segmentEnd: cfg.segmentEnd ?? base.segmentEnd,
    timeUnit: cfg.timeUnit === 'ms' ? 'ms' : 'sec',
    languagePath: cfg.languagePath ?? '',
    taskIdPath: cfg.taskIdPath ?? '',
    pollUrl: cfg.pollUrl ?? '',
    pollMethod: cfg.pollMethod ?? base.pollMethod,
    pollHeadersText: JSON.stringify(cfg.pollHeaders ?? {}, null, 2),
    statusPath: cfg.statusPath ?? '',
    successValuesText: (cfg.successValues ?? ['SUCCEEDED']).join(', '),
    failureValuesText: (cfg.failureValues ?? ['FAILED', 'CANCELED']).join(', '),
    resultUrlPath: cfg.resultUrlPath ?? '',
    pollIntervalSec: String(cfg.pollIntervalSec ?? 3),
    pollTimeoutSec: String(cfg.pollTimeoutSec ?? 300),
  };
}

function parseJsonMap(label: string, text: string): Record<string, string> {
  const trimmed = text.trim();
  if (!trimmed) return {};
  let parsed: unknown;
  try {
    parsed = JSON.parse(trimmed);
  } catch {
    throw new Error(`${label} 不是合法 JSON`);
  }
  if (typeof parsed !== 'object' || parsed === null || Array.isArray(parsed)) {
    throw new Error(`${label} 必须是 JSON 对象（如 {"key": "value"}）`);
  }
  const result: Record<string, string> = {};
  for (const [key, value] of Object.entries(parsed as Record<string, unknown>)) {
    if (typeof value !== 'string') {
      throw new Error(`${label}. ${key} 的值必须是字符串`);
    }
    result[key] = value;
  }
  return result;
}

function toNumber(label: string, text: string, fallback: number): number {
  const trimmed = text.trim();
  if (!trimmed) return fallback;
  const value = Number(trimmed);
  if (!Number.isFinite(value)) throw new Error(`${label} 必须是数字`);
  return value;
}

function splitList(text: string): string[] {
  return text
    .split(/[,，\n]/)
    .map((item) => item.trim())
    .filter(Boolean);
}

function toPayload(form: ConfigForm): AsrHttpConfigIn {
  return {
    model: form.model.trim(),
    mode: form.mode,
    url: form.url.trim(),
    method: form.method,
    headers: parseJsonMap('请求头', form.headersText),
    authHeader: form.authHeader.trim(),
    authPrefix: form.authPrefix,
    contentType: form.contentType,
    bodyTemplate: form.bodyTemplate,
    formFields: parseJsonMap('表单字段', form.formFieldsText),
    fileField: form.fileField.trim() || 'file',
    language: form.language.trim(),
    timeoutSec: toNumber('超时秒数', form.timeoutSec, 120),
    maxDurationSec: toNumber('单次最长时长', form.maxDurationSec, 0),
    maxBytes: toNumber('最大字节数', form.maxBytes, 0),
    textPath: form.textPath.trim(),
    segmentsPath: form.segmentsPath.trim(),
    segmentText: form.segmentText.trim() || 'text',
    segmentStart: form.segmentStart.trim() || 'start',
    segmentEnd: form.segmentEnd.trim() || 'end',
    timeUnit: form.timeUnit,
    languagePath: form.languagePath.trim(),
    taskIdPath: form.taskIdPath.trim(),
    pollUrl: form.pollUrl.trim(),
    pollMethod: form.pollMethod,
    pollHeaders: parseJsonMap('轮询请求头', form.pollHeadersText),
    statusPath: form.statusPath.trim(),
    successValues: splitList(form.successValuesText),
    failureValues: splitList(form.failureValuesText),
    resultUrlPath: form.resultUrlPath.trim(),
    pollIntervalSec: toNumber('轮询间隔', form.pollIntervalSec, 3),
    pollTimeoutSec: toNumber('轮询超时', form.pollTimeoutSec, 300),
  };
}

const TEXTAREA_CLASS =
  'w-full rounded-lg border border-line bg-panel p-2 font-mono text-meta text-ink outline-none transition-colors placeholder:text-ink-mute hover:border-primary/50 focus:border-primary focus:ring-2 focus:ring-primary/70';

function FormTextarea({
  id,
  value,
  onChange,
  rows = 4,
  placeholder,
  ariaLabel,
}: {
  id: string;
  value: string;
  onChange: (value: string) => void;
  rows?: number;
  placeholder?: string;
  ariaLabel?: string;
}) {
  return (
    <textarea
      id={id}
      value={value}
      rows={rows}
      placeholder={placeholder}
      aria-label={ariaLabel}
      spellCheck={false}
      className={TEXTAREA_CLASS}
      onChange={(event) => onChange(event.target.value)}
    />
  );
}

function ProviderEditor({
  open,
  initial,
  onClose,
  onSave,
  saving,
  error,
}: {
  open: boolean;
  initial: Draft;
  onClose: () => void;
  onSave: (draft: Draft) => void;
  saving: boolean;
  error: string | null;
}) {
  const [draft, setDraft] = useState<Draft>(initial);
  useEffect(() => {
    setDraft(initial);
  }, [initial]);
  const set = <K extends keyof Draft>(key: K, value: Draft[K]) =>
    setDraft((prev) => ({ ...prev, [key]: value }));

  const applyPreset = (key: string) => {
    const preset = PRESETS.find((item) => item.key === key);
    if (!preset) return;
    setDraft((prev) => ({
      ...emptyDraft(),
      name: prev.name || preset.name,
      apiKey: prev.apiKey,
      apiKeyMasked: prev.apiKeyMasked,
      ...preset.patch,
    }));
  };

  return (
    <Modal open={open} onClose={onClose} title={initial.name ? '编辑语音识别供应商' : '新增语音识别供应商'} width={760}>
      <form
        className="flex max-h-[75vh] flex-col gap-4 overflow-y-auto px-4.5 py-4"
        onSubmit={(event) => {
          event.preventDefault();
          onSave(draft);
        }}
      >
        <FormField label="预设（仅用于填表）" htmlFor="asr-preset" hint="填入后仍可修改任意字段">
          <Select
            id="asr-preset"
            block
            value=""
            options={[
              { value: '', label: '选择预设快速填入…' },
              ...PRESETS.map((item) => ({ value: item.key, label: item.label })),
            ]}
            onChange={(event) => applyPreset(event.target.value)}
          />
        </FormField>

        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <FormField label="供应商名" htmlFor="asr-name" required hint="小写字母/数字/下划线">
            <TextInput
              id="asr-name"
              value={draft.name}
              onChange={(event) => set('name', event.target.value)}
              placeholder="minimax"
              disabled={Boolean(initial.name)}
              required
            />
          </FormField>
          <FormField label="API Key" htmlFor="asr-key" hint="留空表示不改已有密钥">
            <TextInput
              id="asr-key"
              type="password"
              autoComplete="off"
              value={draft.apiKey}
              onChange={(event) => set('apiKey', event.target.value)}
              placeholder={initial.apiKeyMasked || '填写供应商 API Key'}
            />
          </FormField>
        </div>

        <fieldset className="flex flex-col gap-3 rounded-card border border-line-soft p-3">
          <legend className="px-1 text-meta font-medium text-ink-soft">请求</legend>
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
            <FormField label="模式" htmlFor="asr-mode">
              <Select
                id="asr-mode"
                block
                value={draft.mode}
                options={[
                  { value: 'sync', label: '同步（一次请求返回结果）' },
                  { value: 'async', label: '异步（提交 → 轮询 → 结果）' },
                ]}
                onChange={(event) => set('mode', event.target.value as ConfigForm['mode'])}
              />
            </FormField>
            <FormField label="模型名" htmlFor="asr-model" required hint="请求里的 {{model}}">
              <TextInput
                id="asr-model"
                value={draft.model}
                onChange={(event) => set('model', event.target.value)}
                placeholder="asr-1.0"
                required
              />
            </FormField>
            <FormField label="请求方法" htmlFor="asr-method">
              <Select
                id="asr-method"
                block
                value={draft.method}
                options={[
                  { value: 'POST', label: 'POST' },
                  { value: 'GET', label: 'GET' },
                  { value: 'PUT', label: 'PUT' },
                ]}
                onChange={(event) => set('method', event.target.value)}
              />
            </FormField>
          </div>
          <FormField
            label={draft.mode === 'async' ? '提交任务地址' : '接口地址'}
            htmlFor="asr-url"
            required
            hint="完整 http(s) URL"
          >
            <TextInput
              id="asr-url"
              value={draft.url}
              onChange={(event) => set('url', event.target.value)}
              placeholder="https://api.example.com/v1/speech_to_text"
              className="font-mono text-meta"
              required
            />
          </FormField>
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <FormField label="鉴权头名" htmlFor="asr-auth-header" hint="留空 = 免鉴权">
              <TextInput
                id="asr-auth-header"
                value={draft.authHeader}
                onChange={(event) => set('authHeader', event.target.value)}
                placeholder="Authorization"
                className="font-mono text-meta"
              />
            </FormField>
            <FormField label="鉴权前缀" htmlFor="asr-auth-prefix">
              <TextInput
                id="asr-auth-prefix"
                value={draft.authPrefix}
                onChange={(event) => set('authPrefix', event.target.value)}
                placeholder="Bearer "
                className="font-mono text-meta"
              />
            </FormField>
          </div>
          <FormField label="额外请求头（JSON）" htmlFor="asr-headers" hint="值可用 {{model}} {{language}} 等占位符">
            <FormTextarea
              id="asr-headers"
              value={draft.headersText}
              onChange={(value) => set('headersText', value)}
              rows={2}
              ariaLabel="额外请求头"
            />
          </FormField>
          <FormField label="请求体类型" htmlFor="asr-content-type">
            <Select
              id="asr-content-type"
              block
              value={draft.contentType}
              options={[
                { value: 'json', label: 'JSON（模板里用 {{audio_data_uri}} / {{audio_base64}} / {{audio_url}}）' },
                { value: 'multipart', label: 'multipart/form-data（文件上传 + 表单字段）' },
              ]}
              onChange={(event) =>
                set('contentType', event.target.value as ConfigForm['contentType'])
              }
            />
          </FormField>
          {draft.contentType === 'json' ? (
            <FormField
              label="JSON 请求体模板"
              htmlFor="asr-body"
              required
              hint="可用占位符：{{model}} {{language}} {{format}} {{filename}} {{audio_base64}} {{audio_data_uri}} {{audio_url}}"
            >
              <FormTextarea
                id="asr-body"
                value={draft.bodyTemplate}
                onChange={(value) => set('bodyTemplate', value)}
                rows={7}
                ariaLabel="JSON 请求体模板"
                placeholder='{"model":"{{model}}","input":{"audio":"{{audio_data_uri}}"}}'
              />
            </FormField>
          ) : (
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <FormField label="文件字段名" htmlFor="asr-file-field" required>
                <TextInput
                  id="asr-file-field"
                  value={draft.fileField}
                  onChange={(event) => set('fileField', event.target.value)}
                  placeholder="file"
                  className="font-mono text-meta"
                />
              </FormField>
              <FormField label="表单字段（JSON 对象）" htmlFor="asr-form-fields" required hint="字符串值，可用占位符">
                <FormTextarea
                  id="asr-form-fields"
                  value={draft.formFieldsText}
                  onChange={(value) => set('formFieldsText', value)}
                  rows={3}
                  ariaLabel="表单字段"
                />
              </FormField>
            </div>
          )}
          <FormField label="默认语种" htmlFor="asr-language" hint="留空 = 跟随调用方（拆解自动识别）；不写进模板就不传">
            <TextInput
              id="asr-language"
              value={draft.language}
              onChange={(event) => set('language', event.target.value)}
              placeholder="zh"
            />
          </FormField>
        </fieldset>

        <fieldset className="flex flex-col gap-3 rounded-card border border-line-soft p-3">
          <legend className="px-1 text-meta font-medium text-ink-soft">返回映射</legend>
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <FormField label="整段文本字段路径" htmlFor="asr-text-path" hint="如 output.text / text">
              <TextInput
                id="asr-text-path"
                value={draft.textPath}
                onChange={(event) => set('textPath', event.target.value)}
                placeholder="text"
                className="font-mono text-meta"
              />
            </FormField>
            <FormField label="逐句列表字段路径" htmlFor="asr-segments-path" hint="如 segments / output.sentences / transcripts[0].sentences">
              <TextInput
                id="asr-segments-path"
                value={draft.segmentsPath}
                onChange={(event) => set('segmentsPath', event.target.value)}
                placeholder="segments"
                className="font-mono text-meta"
              />
            </FormField>
          </div>
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
            <FormField label="句内文本字段" htmlFor="asr-seg-text">
              <TextInput
                id="asr-seg-text"
                value={draft.segmentText}
                onChange={(event) => set('segmentText', event.target.value)}
                className="font-mono text-meta"
              />
            </FormField>
            <FormField label="开始时间字段" htmlFor="asr-seg-start">
              <TextInput
                id="asr-seg-start"
                value={draft.segmentStart}
                onChange={(event) => set('segmentStart', event.target.value)}
                className="font-mono text-meta"
              />
            </FormField>
            <FormField label="结束时间字段" htmlFor="asr-seg-end">
              <TextInput
                id="asr-seg-end"
                value={draft.segmentEnd}
                onChange={(event) => set('segmentEnd', event.target.value)}
                className="font-mono text-meta"
              />
            </FormField>
          </div>
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <FormField label="时间单位" htmlFor="asr-time-unit">
              <Select
                id="asr-time-unit"
                block
                value={draft.timeUnit}
                options={[
                  { value: 'sec', label: '秒（如 1.25）' },
                  { value: 'ms', label: '毫秒（如 1250）' },
                ]}
                onChange={(event) => set('timeUnit', event.target.value as ConfigForm['timeUnit'])}
              />
            </FormField>
            <FormField label="语种字段路径（可选）" htmlFor="asr-language-path">
              <TextInput
                id="asr-language-path"
                value={draft.languagePath}
                onChange={(event) => set('languagePath', event.target.value)}
                placeholder="output.language"
                className="font-mono text-meta"
              />
            </FormField>
          </div>
        </fieldset>

        <fieldset className="flex flex-col gap-3 rounded-card border border-line-soft p-3">
          <legend className="px-1 text-meta font-medium text-ink-soft">上限与超时</legend>
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
            <FormField label="请求超时（秒）" htmlFor="asr-timeout">
              <TextInput
                id="asr-timeout"
                type="number"
                value={draft.timeoutSec}
                onChange={(event) => set('timeoutSec', event.target.value)}
              />
            </FormField>
            <FormField label="单次最长时长（秒）" htmlFor="asr-max-duration" hint="0 = 不限；超出自动切段">
              <TextInput
                id="asr-max-duration"
                type="number"
                value={draft.maxDurationSec}
                onChange={(event) => set('maxDurationSec', event.target.value)}
              />
            </FormField>
            <FormField label="单次最大字节" htmlFor="asr-max-bytes" hint="0 = 不限；如 50MB = 52428800">
              <TextInput
                id="asr-max-bytes"
                type="number"
                value={draft.maxBytes}
                onChange={(event) => set('maxBytes', event.target.value)}
              />
            </FormField>
          </div>
        </fieldset>

        {draft.mode === 'async' && (
          <fieldset className="flex flex-col gap-3 rounded-card border border-line-soft p-3">
            <legend className="px-1 text-meta font-medium text-ink-soft">异步任务</legend>
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <FormField label="任务 id 字段路径" htmlFor="asr-task-id-path" required>
                <TextInput
                  id="asr-task-id-path"
                  value={draft.taskIdPath}
                  onChange={(event) => set('taskIdPath', event.target.value)}
                  placeholder="output.task_id"
                  className="font-mono text-meta"
                />
              </FormField>
              <FormField label="状态字段路径" htmlFor="asr-status-path" required>
                <TextInput
                  id="asr-status-path"
                  value={draft.statusPath}
                  onChange={(event) => set('statusPath', event.target.value)}
                  placeholder="output.task_status"
                  className="font-mono text-meta"
                />
              </FormField>
            </div>
            <FormField label="查询地址" htmlFor="asr-poll-url" required hint="用 {{task_id}} 占位">
              <TextInput
                id="asr-poll-url"
                value={draft.pollUrl}
                onChange={(event) => set('pollUrl', event.target.value)}
                placeholder="https://api.example.com/tasks/{{task_id}}"
                className="font-mono text-meta"
              />
            </FormField>
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
              <FormField label="查询方法" htmlFor="asr-poll-method">
                <Select
                  id="asr-poll-method"
                  block
                  value={draft.pollMethod}
                  options={[
                    { value: 'GET', label: 'GET' },
                    { value: 'POST', label: 'POST' },
                  ]}
                  onChange={(event) => set('pollMethod', event.target.value)}
                />
              </FormField>
              <FormField label="成功状态值" htmlFor="asr-success" hint="逗号分隔">
                <TextInput
                  id="asr-success"
                  value={draft.successValuesText}
                  onChange={(event) => set('successValuesText', event.target.value)}
                />
              </FormField>
              <FormField label="失败状态值" htmlFor="asr-failure" hint="逗号分隔">
                <TextInput
                  id="asr-failure"
                  value={draft.failureValuesText}
                  onChange={(event) => set('failureValuesText', event.target.value)}
                />
              </FormField>
            </div>
            <FormField label="查询请求头（JSON）" htmlFor="asr-poll-headers">
              <FormTextarea
                id="asr-poll-headers"
                value={draft.pollHeadersText}
                onChange={(value) => set('pollHeadersText', value)}
                rows={2}
                ariaLabel="查询请求头"
              />
            </FormField>
            <FormField
              label="结果地址字段路径（可选）"
              htmlFor="asr-result-url"
              hint="状态成功后再下载该地址的 JSON；留空则直接用查询响应"
            >
              <TextInput
                id="asr-result-url"
                value={draft.resultUrlPath}
                onChange={(event) => set('resultUrlPath', event.target.value)}
                placeholder="output.results[0].transcription_url"
                className="font-mono text-meta"
              />
            </FormField>
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <FormField label="轮询间隔（秒）" htmlFor="asr-poll-interval">
                <TextInput
                  id="asr-poll-interval"
                  type="number"
                  step="0.1"
                  value={draft.pollIntervalSec}
                  onChange={(event) => set('pollIntervalSec', event.target.value)}
                />
              </FormField>
              <FormField label="轮询超时（秒）" htmlFor="asr-poll-timeout">
                <TextInput
                  id="asr-poll-timeout"
                  type="number"
                  value={draft.pollTimeoutSec}
                  onChange={(event) => set('pollTimeoutSec', event.target.value)}
                />
              </FormField>
            </div>
          </fieldset>
        )}

        {error && (
          <p className="rounded-md border border-line-soft bg-panel-soft px-2 py-1.5 text-meta text-danger-deep" role="alert">
            {error}
          </p>
        )}

        <div className="sticky bottom-0 flex justify-end gap-2 border-t border-line-soft bg-panel pt-3">
          <Button type="button" variant="ghost" onClick={onClose}>
            取消
          </Button>
          <Button type="submit" disabled={saving}>
            {saving ? '保存中…' : '保存'}
          </Button>
        </div>
      </form>
    </Modal>
  );
}

function ProviderCard({
  provider,
  editable,
  onEdit,
  onDelete,
}: {
  provider: AsrProviderOut;
  editable: boolean;
  onEdit: () => void;
  onDelete: () => void;
}) {
  return (
    <section
      className="rounded-card border border-line-soft bg-panel p-4"
      aria-label={`语音识别供应商 ${provider.name}`}
    >
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <h2 className="font-serif text-num leading-[1.25] text-ink">{provider.name}</h2>
            <CardBadge tone="outline">
              {provider.config?.mode === 'async' ? '异步' : '同步'}
            </CardBadge>
            <CardBadge tone={provider.available ? 'ink' : 'brandOutline'}>
              {provider.available ? '可用' : '不可用'}
            </CardBadge>
            {provider.source === 'environment' ? (
              <CardBadge tone="outline">环境变量</CardBadge>
            ) : null}
          </div>
          <p className="mt-0.5 truncate font-mono text-meta text-ink-mute" title={provider.config?.url ?? ''}>
            {provider.config?.url || '未配置接口地址'}
          </p>
        </div>
        {editable && (
          <div className="flex shrink-0 items-center gap-1">
            <Button variant="ghost" size="sm" onClick={onEdit}>
              编辑
            </Button>
            <IconButton
              icon={<Trash2 size={14} />}
              label={`删除供应商 ${provider.name}`}
              onClick={onDelete}
            />
          </div>
        )}
      </div>
      <dl className="mt-3 flex flex-wrap items-center gap-x-6 gap-y-1.5 text-meta">
        <div className="flex items-center gap-1.5">
          <dt className="text-ink-mute">模型</dt>
          <dd className="font-mono text-ink">{provider.config?.model || '—'}</dd>
        </div>
        <div className="flex items-center gap-1.5">
          <dt className="text-ink-mute">密钥</dt>
          <dd className="font-mono text-ink">
            {provider.apiKeyConfigured ? provider.apiKeyMasked : '未配置'}
          </dd>
        </div>
        <div className="flex items-center gap-1.5">
          <dt className="text-ink-mute">上限</dt>
          <dd className="text-ink-soft">
            {provider.config?.maxDurationSec ? `${provider.config.maxDurationSec} 秒` : '不限时长'}
            {' · '}
            {provider.config?.maxBytes ? `${Math.round(provider.config.maxBytes / 1024 / 1024)} MB` : '不限大小'}
          </dd>
        </div>
      </dl>
      {provider.reason ? (
        <p className="mt-2 rounded-md border border-line-soft bg-panel-soft px-2 py-1 text-meta text-danger-deep">
          {provider.configError ? `配置有误：${provider.configError}` : provider.reason}
        </p>
      ) : null}
    </section>
  );
}

export default function AsrConfigPage() {
  const queryClient = useQueryClient();
  const canWrite = useCan('asr_config:write');
  const { data, isLoading, error } = useQuery({
    queryKey: ['asr', 'providers'],
    queryFn: asrConfigApi.list,
  });
  const providers = data?.providers ?? [];
  const [chainDraft, setChainDraft] = useState<string[]>([]);
  const [editor, setEditor] = useState<{ initial: Draft } | null>(null);
  const [deleting, setDeleting] = useState<AsrProviderOut | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [saveError, setSaveError] = useState<string | null>(null);

  useEffect(() => {
    setChainDraft(data?.chain ?? []);
  }, [data?.chain]);

  const invalidate = () => queryClient.invalidateQueries({ queryKey: ['asr', 'providers'] });
  const reportError = (err: unknown) =>
    setNotice(err instanceof ApiError ? err.message : '操作失败，请查看后端日志');

  const saveMutation = useMutation({
    mutationFn: async (draft: Draft) => {
      const config = toPayload(draft);
      return asrConfigApi.save({
        name: draft.name.trim().toLowerCase(),
        apiKey: draft.apiKey,
        config,
      });
    },
    onSuccess: () => {
      setEditor(null);
      setSaveError(null);
      setNotice(null);
      invalidate();
    },
    onError: (err: unknown) => {
      setSaveError(err instanceof ApiError ? err.message : '保存失败，请查看后端日志');
    },
  });

  const deleteMutation = useMutation({
    mutationFn: (name: string) => asrConfigApi.remove(name),
    onSuccess: () => {
      setDeleting(null);
      invalidate();
    },
    onError: (err: unknown) => {
      setDeleting(null);
      reportError(err);
    },
  });

  const saveChainMutation = useMutation({
    mutationFn: (chain: string[]) => asrConfigApi.saveChain(chain),
    onSuccess: () => {
      setNotice('默认供应商与降级顺序已保存');
      invalidate();
    },
    onError: reportError,
  });

  const openEditor = (provider?: AsrProviderOut) => {
    setSaveError(null);
    setEditor({
      initial: provider
        ? {
            ...toForm(provider.config),
            name: provider.name,
            apiKey: '',
            apiKeyMasked: provider.apiKeyMasked ?? '',
          }
        : emptyDraft(),
    });
  };

  const moveChain = (index: number, delta: number) => {
    setChainDraft((prev) => {
      const next = [...prev];
      const target = index + delta;
      if (target < 0 || target >= next.length) return prev;
      const [item] = next.splice(index, 1);
      if (item === undefined) return prev;
      next.splice(target, 0, item);
      return next;
    });
  };

  const chainLabel = (name: string) => {
    if (name === 'local') return '本地 faster-whisper';
    const provider = providers.find((item) => item.name === name);
    return provider ? `${provider.name}（${provider.config?.model || '未配置模型'}）` : name;
  };
  const chainAvailable = (name: string) => {
    if (name === 'local') return data?.local?.available ?? false;
    return providers.find((item) => item.name === name)?.available ?? false;
  };
  const chainReason = (name: string) => {
    if (name === 'local') return data?.local?.reason ?? '';
    return providers.find((item) => item.name === name)?.reason ?? '';
  };

  const allProviders = ['local', ...providers.map((item) => item.name)];
  const availableToAdd = allProviders.filter((name) => !chainDraft.includes(name));
  const status = data?.status;

  return (
    <>
      <PageHeader
        title="语音识别配置"
        actions={
          canWrite ? (
            <Button onClick={() => openEditor()}>
              <Plus size={14} /> 新增供应商
            </Button>
          ) : undefined
        }
      />

      {notice && (
        <Notice tone="info" title="操作结果" onClose={() => setNotice(null)}>
          {notice}
        </Notice>
      )}
      {error instanceof Error && (
        <Notice tone="error" title="加载失败">
          {error.message}
        </Notice>
      )}
      {isLoading && <p className="text-meta text-ink-mute">加载中…</p>}

      <div className="mt-3 flex flex-col gap-3.5">
        <section
          className="rounded-card border border-line-soft bg-panel p-4"
          aria-label="默认供应商与降级顺序"
        >
          <div className="flex items-start justify-between gap-3">
            <div className="min-w-0">
              <h2 className="text-body font-medium text-ink">默认供应商与降级顺序</h2>
              <p className="mt-1 text-meta text-ink-soft">
                当前生效：
                {status?.provider ? (
                  <>
                    <code className="font-mono">{status.provider}</code>
                    {' · '}
                    {status.available ? '可用' : '不可用'}
                    {status.reason ? `（${status.reason}）` : ''}
                  </>
                ) : (
                  '未配置'
                )}
              </p>
            </div>
            {canWrite && (
              <Button
                size="sm"
                onClick={() => saveChainMutation.mutate(chainDraft)}
                disabled={saveChainMutation.isPending}
              >
                {saveChainMutation.isPending ? '保存中…' : '保存降级顺序'}
              </Button>
            )}
          </div>

          {data?.chainError && (
            <p className="mt-2 rounded-md border border-line-soft bg-panel-soft px-2 py-1 text-meta text-danger-deep">
              当前降级顺序配置有误：{data.chainError}。保存一条新的顺序会覆盖它。
            </p>
          )}

          {chainDraft.length === 0 ? (
            <p className="mt-3 text-meta text-ink-mute">未配置</p>
          ) : (
            <ol className="mt-3 flex flex-col gap-1.5">
              {chainDraft.map((name, index) => (
                <li
                  key={name}
                  className="flex items-center gap-2 rounded-md border border-line-soft bg-panel-soft px-2 py-1.5 text-meta"
                >
                  <span className="w-14 shrink-0 text-ink-mute">
                    {index === 0 ? '默认' : `降级 ${index}`}
                  </span>
                  <code className="text-ink">{chainLabel(name)}</code>
                  <span className={chainAvailable(name) ? 'text-ink-soft' : 'text-danger-deep'}>
                    {chainAvailable(name) ? '可用' : `不可用：${chainReason(name) || '原因未知'}`}
                  </span>
                  {canWrite && (
                    <span className="ml-auto flex items-center gap-1">
                      <IconButton
                        icon={<ChevronUp size={14} />}
                        label={`上移 ${name}`}
                        disabled={index === 0}
                        onClick={() => moveChain(index, -1)}
                      />
                      <IconButton
                        icon={<ChevronDown size={14} />}
                        label={`下移 ${name}`}
                        disabled={
                          index === chainDraft.length - 1 ||
                          name === 'local' ||
                          chainDraft[index + 1] === 'local'
                        }
                        onClick={() => moveChain(index, 1)}
                      />
                      <IconButton
                        icon={<Trash2 size={14} />}
                        label={`从降级链移除 ${name}`}
                        disabled={name === 'local'}
                        onClick={() =>
                          setChainDraft((prev) => prev.filter((item) => item !== name))
                        }
                      />
                    </span>
                  )}
                </li>
              ))}
            </ol>
          )}

          {canWrite && availableToAdd.length > 0 && (
            <div className="mt-3">
              <ul className="flex flex-wrap gap-1.5">
                {availableToAdd.map((name) => (
                  <li key={name}>
                    <button
                      type="button"
                      onClick={() =>
                        setChainDraft((prev) => (prev.includes(name) ? prev : [...prev, name]))
                      }
                      title={`把 ${name} 加进降级顺序`}
                      className="rounded-md border border-line-soft bg-panel px-2 py-1 text-meta text-ink-soft transition-colors hover:border-primary-line hover:text-primary"
                    >
                      + {chainLabel(name)}
                    </button>
                  </li>
                ))}
              </ul>
            </div>
          )}
          <p className="mt-2 text-micro text-ink-mute">
            本地 faster-whisper 永远垫底：没配链时默认只用本地；保存时若列表里没有本地会自动补到末尾。
          </p>

          {data?.recentFallbacks && data.recentFallbacks.length > 0 && (
            <div className="mt-3 border-t border-line-soft pt-3">
              <h3 className="text-meta font-medium text-ink-soft">最近降级记录</h3>
              <ul className="mt-1.5 flex flex-col gap-1">
                {data.recentFallbacks
                  .slice()
                  .reverse()
                  .slice(0, 5)
                  .map((item, index) => (
                    <li key={`${item.at}-${item.provider}-${index}`} className="text-micro text-ink-soft">
                      <span className="font-mono text-ink-mute">{item.at}</span>
                      {' · '}
                      <code className="font-mono text-ink">{item.provider}</code>
                      {' · '}
                      <span className="text-danger-deep">{item.error}</span>
                    </li>
                  ))}
              </ul>
            </div>
          )}
        </section>

        {providers.map((provider) => (
          <ProviderCard
            key={provider.name}
            provider={provider}
            editable={canWrite}
            onEdit={() => openEditor(provider)}
            onDelete={() => setDeleting(provider)}
          />
        ))}
        {!isLoading && providers.length === 0 && (
          <p className="text-meta text-ink-mute">
            还没有云端供应商；未配置时沿用本地 faster-whisper。
          </p>
        )}
      </div>

      {editor && (
        <ProviderEditor
          open
          initial={editor.initial}
          onClose={() => setEditor(null)}
          onSave={(draft) => saveMutation.mutate(draft)}
          saving={saveMutation.isPending}
          error={saveError}
        />
      )}

      {deleting && (
        <ConfirmDialog
          open
          title="删除供应商"
          description="这会删掉该供应商的接口配置与密钥，并把它们从降级链里移除。"
          details={[{ label: '供应商', value: deleting.name }]}
          confirmLabel="删除"
          confirmTone="danger"
          onCancel={() => setDeleting(null)}
          onConfirm={() => deleteMutation.mutate(deleting.name)}
        />
      )}
    </>
  );
}

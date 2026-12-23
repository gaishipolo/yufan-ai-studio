import { useEffect, useRef, useState } from 'react';
import { useMutation } from '@tanstack/react-query';
import { Play, Save } from 'lucide-react';
import {
  mixcutClassificationApi,
  type MixcutClassificationSettingsOut,
  type MixcutClassifyTestIn,
  type MixcutClassifyTestOut,
} from '@app/entities/mixcut/api/classification.api';
import {
  useClassificationSettings,
  useSaveClassificationSettings,
} from '@app/entities/mixcut/api/classification.queries';
import { useMixcutAssets } from '@app/entities/mixcut/api/mixcut.queries';
import type { MixcutAssetOut } from '@/shared/api/schema';
import { useDebouncedValue } from '@/shared/hooks/useDebouncedValue';
import { cn } from '@/shared/lib/cn';
import { formatDuration } from '@/shared/lib/format';
import { Button, Chip, FormField, Notice, SearchInput, Select, TextInput } from '@/shared/ui';
import {
  DEBUG_CODE_BOX as CODE_BOX,
  debugErrorText as errorText,
} from '@/features/debug-panel/debugPanelShared';
import { DebugPanelShell } from '@/features/debug-panel/DebugPanelShell';

/**
 * 素材分类测试：选一条**现有**剪辑素材，用视频模型跑一次真实分类。
 *
 * 页面的两条边界与后端一致：
 * - 测试只读：不写素材、不写建议、不改生产配置；
 * - 只有「覆盖生产配置」会把表单里的模型 / 提示词 / 参数写进分类生产配置。
 *
 * 解析失败（HTTP 200 + `ok=false`）是**测试结果**而不是传输错误：调用本身已计费，
 * 所以原始响应和解析原因必须同时显示，否则用户分不清是模型问题还是解析问题。
 */

/**
 * 与后端 `classification_config.MAX_SYSTEM_PROMPT` 一致；改一处要一起改。
 * 只约束**保存生产配置**：`MixcutClassifyTestIn.system_prompt` 没有 max_length。
 */
const MAX_SYSTEM_PROMPT = 20_000;
/** 用户指令模板可用占位符（与后端 `USER_PROMPT_PLACEHOLDERS` 一致）。 */
const USER_PROMPT_PLACEHOLDERS = ['taxonomy', 'asset_name', 'duration_sec'] as const;
const USER_PROMPT_PLACEHOLDER_RE = /\{\{\s*([a-zA-Z0-9_]+)\s*\}\}/g;
const MAX_TOKENS_LIMIT = 128_000;
const TIMEOUT_LIMIT_SEC = 600;
/** 样本素材一次列多少条：只为挑一条，不做素材浏览器。 */
const ASSET_PAGE_SIZE = 20;

interface ModelOption {
  id: string;
  label: string;
}

interface FormState {
  model: string;
  fallbackModel: string;
  systemPrompt: string;
  userPromptTemplate: string;
  temperature: string;
  maxTokens: string;
  timeoutSec: string;
  budgetSec: string;
  extraParams: string;
}

function formOf(settings: MixcutClassificationSettingsOut): Partial<FormState> {
  return {
    fallbackModel: settings.fallbackModel ?? '',
    systemPrompt: settings.systemPrompt,
    userPromptTemplate: settings.userPromptTemplate ?? '',
    temperature: String(settings.temperature),
    maxTokens: String(settings.maxTokens ?? 1024),
    timeoutSec: String(settings.timeoutSec ?? 120),
    budgetSec: String(settings.budgetSec ?? 180),
    extraParams:
      settings.extraParams && Object.keys(settings.extraParams).length
        ? JSON.stringify(settings.extraParams, null, 2)
        : '',
  };
}

function assetDuration(asset: MixcutAssetOut): string {
  return typeof asset.durationSec === 'number' && asset.durationSec > 0
    ? formatDuration(asset.durationSec)
    : '时长未知';
}

/** 用量缺失时显示「—」：0 token 是真实结果，缺字段不是。 */
function tokensText(usage: MixcutClassifyTestOut['usage']): string {
  if (!usage) return '—';
  return `${usage.promptTokens} / ${usage.completionTokens}（合计 ${usage.totalTokens}）`;
}

function elapsedText(elapsedMs: MixcutClassifyTestOut['elapsedMs']): string {
  return typeof elapsedMs === 'number' ? `${elapsedMs} ms` : '—';
}

function ResultField({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex gap-1.5">
      <dt className="text-ink-mute">{label}</dt>
      <dd className="text-ink">{value}</dd>
    </div>
  );
}

function ClassifyResult({ result }: { result: MixcutClassifyTestOut }) {
  const parsed = result.result ?? null;
  const tags = parsed
    ? parsed.tagNames?.length
      ? parsed.tagNames
      : parsed.tagIds?.length
        ? parsed.tagIds
        : ['（无标签）']
    : [];
  return (
    <div className="mt-4 flex flex-col gap-3 border-t border-line-soft pt-3">
      <Notice
        tone={result.ok ? 'success' : 'error'}
        title={result.ok ? '解析成功' : '解析失败'}
      >
        {result.ok
          ? '模型回复已解析为下面的类别与标签；本次测试没有写素材库。'
          : result.error || '未知错误'}
      </Notice>

      <dl className="flex flex-wrap gap-x-6 gap-y-1 text-meta text-ink-soft">
        <ResultField label="平台模型" value={result.model || '—'} />
        <ResultField
          label="类别"
          value={
            parsed
              ? parsed.categoryName || parsed.categoryId || '模型判断不出'
              : '—'
          }
        />
        <ResultField label="标签" value={parsed ? tags.join('、') : '—'} />
        <ResultField
          label="置信度"
          value={parsed ? parsed.confidence.toFixed(2) : '—'}
        />
        <ResultField label="finish" value={result.finishReason || '—'} />
        <ResultField label="tokens" value={tokensText(result.usage)} />
        <ResultField label="耗时" value={elapsedText(result.elapsedMs)} />
      </dl>

      {parsed?.reason && (
        <p className="text-meta text-ink-soft">理由：{parsed.reason}</p>
      )}

      <div>
        <h3 className="mb-1 text-meta font-medium text-ink">原始响应</h3>
        <pre className={CODE_BOX}>{result.rawResponse || '（无）'}</pre>
      </div>
    </div>
  );
}

function unknownUserPromptPlaceholders(template: string): string[] {
  const allowed = new Set<string>(USER_PROMPT_PLACEHOLDERS);
  const unknown = new Set<string>();
  for (const match of template.matchAll(USER_PROMPT_PLACEHOLDER_RE)) {
    const name = match[1] ?? '';
    if (!allowed.has(name)) unknown.add(name);
  }
  return [...unknown];
}

export function ClassificationTestPanel({
  videoModels,
  allModelIds,
}: {
  videoModels: ModelOption[];
  allModelIds: string[];
}) {
  const settings = useClassificationSettings();

  const [form, setForm] = useState<FormState>({
    model: '',
    fallbackModel: '',
    systemPrompt: '',
    userPromptTemplate: '',
    temperature: '0.2',
    maxTokens: '1024',
    timeoutSec: '120',
    budgetSec: '180',
    extraParams: '',
  });
  const [assetQuery, setAssetQuery] = useState('');
  const [asset, setAsset] = useState<MixcutAssetOut | null>(null);
  const [localError, setLocalError] = useState('');
  const [saved, setSaved] = useState('');
  const loadedRef = useRef(false);
  /** 保存时把总预算钳到「不小于单次超时」，成功提示要说清改了什么。 */
  const budgetClampedRef = useRef(false);

  const debouncedQuery = useDebouncedValue(assetQuery, 250);
  const assets = useMixcutAssets(
    { q: debouncedQuery.trim() || undefined, pageSize: ASSET_PAGE_SIZE },
    { keepPreviousData: false },
  );

  const patch = (next: Partial<FormState>) =>
    setForm((prev) => ({ ...prev, ...next }));

  /* 首次拿到生产配置时**无条件覆盖**初始的代码默认值；之后 refetch 不再覆盖用户编辑
     （否则保存成功后 refetch 会把刚改的值再洗一遍）。 */
  useEffect(() => {
    const current = settings.data;
    if (!current || loadedRef.current) return;
    loadedRef.current = true;
    setForm((prev) => ({ ...prev, ...formOf(current), model: current.model ?? '' }));
  }, [settings.data]);

  const run = useMutation({
    mutationFn: (payload: MixcutClassifyTestIn) =>
      mixcutClassificationApi.classificationTest(payload),
  });
  /* 保存走实体的 hook：它同时写回完整配置并失效轻量模型查询，
     否则素材库确认弹窗会在 30s staleTime 里继续显示刚换掉的旧模型。 */
  const save = useSaveClassificationSettings();

  const options: ModelOption[] = [{ id: '', label: videoModels.length ? '请选择视频模型' : '没有视频模型可测' }];
  for (const model of videoModels) options.push(model);
  const storedModelMissing = !!form.model && !allModelIds.includes(form.model);
  // 模型还在、只是没标视频：照样列出来，让用户看得见而不是被静默清空。
  // 模型已经被删掉时不再把它塞回下拉，否则会诱导用户继续选一个不存在的模型。
  if (form.model && !storedModelMissing && !videoModels.some((model) => model.id === form.model)) {
    options.push({ id: form.model, label: `${form.model}（未标记「视频」能力）` });
  }

  const modelIsVideo = videoModels.some((model) => model.id === form.model);
  const fallbackOptions: ModelOption[] = [{ id: '', label: '不使用备用模型' }];
  for (const model of videoModels) {
    if (model.id !== form.model) fallbackOptions.push(model);
  }
  if (
    form.fallbackModel &&
    !fallbackOptions.some((model) => model.id === form.fallbackModel)
  ) {
    fallbackOptions.push({
      id: form.fallbackModel,
      label: form.fallbackModel + '（当前配置）',
    });
  }

  /**
   * 表单 → 可提交的数字与参数。
   *
   * `mode` 只差在**保存契约**（后端 `save_classification_settings` /
   * `MixcutClassificationSettingsIn`）：生产配置的 prompt 不能为空、不能超过
   * 20000 字；总预算不能小于单次超时（保存时钳到下限，表单一起改）。
   *
   * 运行测试的请求体（`MixcutClassifyTestIn`）没有这三条约束：prompt 留空用内置
   * 默认提示词、没有 max_length，总预算就是后端的 deadline——比单次超时小是合法的
   * 「只给这么多时间」。所以运行侧不复制保存规则，否则会拒掉后端接受的请求。
   */
  const buildSettings = (mode: 'run' | 'save') => {
    if (!modelIsVideo) {
      setLocalError(
        '模型必须是标记了「视频」能力的模型；下拉里只列视频模型，请先在「供应商配置」为它勾选视频能力',
      );
      return null;
    }
    if (form.fallbackModel) {
      if (form.fallbackModel === form.model) {
        setLocalError('备用模型不能与主模型相同');
        return null;
      }
      if (!videoModels.some((model) => model.id === form.fallbackModel)) {
        setLocalError('备用模型必须是标记了「视频」能力的模型');
        return null;
      }
    }
    if (mode === 'save') {
      if (!form.systemPrompt.trim()) {
        setLocalError('System prompt 不能为空（生产分类必须有角色说明）');
        return null;
      }
      if (form.systemPrompt.length > MAX_SYSTEM_PROMPT) {
        setLocalError(
          `System prompt 最多 ${MAX_SYSTEM_PROMPT} 字才能存为生产配置，当前 ${form.systemPrompt.length} 字；运行测试不受这条限制`,
        );
        return null;
      }
      if (!form.userPromptTemplate.trim()) {
        setLocalError('用户指令模板不能为空（生产分类必须有用户指令）');
        return null;
      }
      if (form.userPromptTemplate.length > MAX_SYSTEM_PROMPT) {
        setLocalError(
          `用户指令模板最多 ${MAX_SYSTEM_PROMPT} 字才能存为生产配置，当前 ${form.userPromptTemplate.length} 字；运行测试不受这条限制`,
        );
        return null;
      }
    }
    if (form.userPromptTemplate.trim()) {
      const unknown = unknownUserPromptPlaceholders(form.userPromptTemplate);
      if (unknown.length) {
        setLocalError(
          `用户指令模板包含未知占位符：${unknown.map((name) => `{{${name}}}`).join('、')}；可用占位符：${USER_PROMPT_PLACEHOLDERS.map((name) => `{{${name}}}`).join('、')}`,
        );
        return null;
      }
    }
    const temperature = Number(form.temperature);
    if (!Number.isFinite(temperature) || temperature < 0 || temperature > 2) {
      setLocalError('temperature 必须在 0–2 之间');
      return null;
    }
    const maxTokens = Number(form.maxTokens);
    if (
      !Number.isInteger(maxTokens) ||
      maxTokens < 1 ||
      maxTokens > MAX_TOKENS_LIMIT
    ) {
      setLocalError(`max tokens 必须是 1–${MAX_TOKENS_LIMIT} 之间的整数`);
      return null;
    }
    const timeoutSec = Number(form.timeoutSec);
    if (!Number.isFinite(timeoutSec) || timeoutSec <= 0) {
      setLocalError('单次超时必须大于 0 秒');
      return null;
    }
    if (timeoutSec > TIMEOUT_LIMIT_SEC) {
      setLocalError(`单次超时最多 ${TIMEOUT_LIMIT_SEC} 秒`);
      return null;
    }
    let budgetSec = Number(form.budgetSec);
    if (!Number.isFinite(budgetSec) || budgetSec <= 0) {
      setLocalError('总预算必须大于 0 秒');
      return null;
    }
    if (budgetSec > TIMEOUT_LIMIT_SEC) {
      setLocalError(`总预算最多 ${TIMEOUT_LIMIT_SEC} 秒`);
      return null;
    }
    let clamped = false;
    if (mode === 'save' && budgetSec < timeoutSec) {
      // 保存契约要求总预算 ≥ 单次超时：提交前钳到下限，表单同步改过来，
      // 不留下「看到的 60 秒、存进去的 120 秒」这种对不上的状态。
      // 运行测试不钳也不报错：预算就是后端的一次 deadline，短于单次超时是合法选择。
      budgetSec = timeoutSec;
      clamped = true;
      patch({ budgetSec: String(budgetSec) });
    }
    let extraParams: Record<string, unknown> = {};
    if (form.extraParams.trim()) {
      try {
        const parsed: unknown = JSON.parse(form.extraParams);
        if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
          throw new Error('必须是 JSON 对象');
        }
        extraParams = parsed as Record<string, unknown>;
      } catch (error) {
        setLocalError(`额外参数不是合法 JSON：${errorText(error)}`);
        return null;
      }
    }
    return { temperature, maxTokens, timeoutSec, budgetSec, extraParams, clamped };
  };

  const submit = () => {
    setLocalError('');
    setSaved('');
    run.reset();
    save.reset();
    if (!asset) {
      setLocalError('先选一条现有素材作为样本');
      return;
    }
    const values = buildSettings('run');
    if (!values) return;
    run.mutate({
      assetId: asset.id,
      modelId: form.model,
      fallbackModel: form.fallbackModel,
      // 留空 = 后端用内置默认提示词；任务说明与 JSON schema 始终内置。
      systemPrompt: form.systemPrompt,
      userPromptTemplate: form.userPromptTemplate,
      temperature: values.temperature,
      maxTokens: values.maxTokens,
      timeoutSec: values.timeoutSec,
      budgetSec: values.budgetSec,
      extraParams: values.extraParams,
    });
  };

  const saveSettings = () => {
    setLocalError('');
    setSaved('');
    run.reset();
    save.reset();
    const values = buildSettings('save');
    if (!values) return;
    budgetClampedRef.current = values.clamped;
    save.mutate(
      {
        model: form.model,
        fallbackModel: form.fallbackModel,
        systemPrompt: form.systemPrompt.trim(),
        userPromptTemplate: form.userPromptTemplate.trim(),
        temperature: values.temperature,
        maxTokens: values.maxTokens,
        timeoutSec: values.timeoutSec,
        budgetSec: values.budgetSec,
        extraParams: values.extraParams,
      },
      {
        onSuccess: (data) => {
          // 保存后的服务端值是权威（总预算可能被钳过），表单跟着它走。
          setForm((prev) => ({
            ...prev,
            ...formOf(data),
            model: data.model ?? prev.model,
            fallbackModel: data.fallbackModel ?? prev.fallbackModel,
          }));
          setSaved(
            budgetClampedRef.current
              ? `已覆盖生产配置；总预算按「不小于单次超时」钳到 ${data.budgetSec} 秒`
              : '已覆盖生产配置；下一次素材分类立即使用这份模型与提示词',
          );
        },
      },
    );
  };

  const restoreSaved = () => {
    const current = save.data ?? settings.data;
    if (!current) return;
    setForm((prev) => ({ ...prev, ...formOf(current), model: current.model ?? '' }));
    setLocalError('');
    setSaved('已恢复当前保存的生产配置');
  };

  const requestError = run.error ? errorText(run.error) : '';
  const saveError = save.error ? errorText(save.error) : '';
  const shownError = localError || requestError || saveError;
  const errorTitle = localError ? '操作失败' : requestError ? '测试失败' : '保存失败';
  /* 分类测试只接受视频：素材列表里的图片/音频不列出来，免得选了才吃后端 400。
     过滤在客户端做——`/mixcut/assets` 没有按 kind 筛选的参数。 */
  const results = (assets.data?.items ?? []).filter((item) => item.kind === 'video');

  return (
    <DebugPanelShell
      ariaLabel="素材分类测试"
      title="素材分类测试"
      status={
        settings.data ? (
          <>
            {settings.data.customized ? '已自定义' : '默认'} ·{' '}
            {settings.data.model || '未选模型'} · temperature{' '}
            {settings.data.temperature} · max tokens {settings.data.maxTokens} ·
            超时 {settings.data.timeoutSec}s / 预算 {settings.data.budgetSec}s
          </>
        ) : undefined
      }
      onRestore={restoreSaved}
      restoreDisabled={!settings.data}
    >

      {settings.isError && (
        <Notice tone="error" title="生产配置读取失败">
          {errorText(settings.error)}
        </Notice>
      )}

      {storedModelMissing && (
        <Notice tone="warning" title="生产配置里的模型已不存在">
          生产分类配置仍指向 <span className="font-mono">{form.model}</span>，但供应商里已经没有这个模型。
          请重新选择一个视频模型并点「覆盖生产配置」；在此之前运行或保存都会被拒绝。
        </Notice>
      )}

      {videoModels.length === 0 && (
        <Notice tone="warning" title="没有可用的视频模型">
          还没有标记「视频」能力的模型：先到「供应商配置」为要用的模型勾选视频能力，
          再回来运行测试；分类测试不接受文本或图片模型。
        </Notice>
      )}

      <div className="mt-3 grid gap-3 md:grid-cols-2 xl:grid-cols-3">
        <FormField label="模型" htmlFor="classify-model">
          <Select
            id="classify-model"
            block
            value={form.model}
            onChange={(event) => patch({ model: event.target.value })}
            options={options.map((model) => ({ value: model.id, label: model.label }))}
          />
        </FormField>
        <FormField label="备用模型（可选）" htmlFor="classify-fallback-model">
          <Select
            id="classify-fallback-model"
            block
            value={form.fallbackModel}
            onChange={(event) => patch({ fallbackModel: event.target.value })}
            options={fallbackOptions.map((model) => ({ value: model.id, label: model.label }))}
          />
          <p className="mt-1 text-micro text-ink-mute">
            主模型调用或解析失败后再用备用模型试一次；不选则不启用
          </p>
        </FormField>
        <FormField label="temperature" htmlFor="classify-temperature">
          <TextInput
            id="classify-temperature"
            type="number"
            min={0}
            max={2}
            step={0.1}
            value={form.temperature}
            onChange={(event) => patch({ temperature: event.target.value })}
          />
        </FormField>
        <FormField label="max tokens" htmlFor="classify-max-tokens">
          <TextInput
            id="classify-max-tokens"
            type="number"
            min={1}
            step={1}
            value={form.maxTokens}
            onChange={(event) => patch({ maxTokens: event.target.value })}
          />
        </FormField>
        <FormField label="单次超时（秒）" htmlFor="classify-timeout">
          <TextInput
            id="classify-timeout"
            type="number"
            min={1}
            max={TIMEOUT_LIMIT_SEC}
            step={1}
            value={form.timeoutSec}
            onChange={(event) => patch({ timeoutSec: event.target.value })}
          />
        </FormField>
        <FormField label="总预算（秒）" htmlFor="classify-budget">
          <TextInput
            id="classify-budget"
            type="number"
            min={1}
            max={TIMEOUT_LIMIT_SEC}
            step={1}
            value={form.budgetSec}
            onChange={(event) => patch({ budgetSec: event.target.value })}
          />
        </FormField>
      </div>

      <fieldset className="mt-3 flex flex-col gap-1.5">
        <legend className="text-meta text-ink-soft">样本素材</legend>
        <p className="-mt-0.5 text-micro text-ink-mute">
          从现有剪辑素材里挑一条（只读引用，不上传本地文件）。原片 ≤50MB、时长
          ≤30 秒，超限在发送前就会被拒绝。
        </p>
        <SearchInput
          aria-label="搜索样本素材"
          placeholder="搜索素材名…"
          value={assetQuery}
          onChange={(event) => setAssetQuery(event.target.value)}
          wrapperClassName="max-w-sm"
        />
        <div className="max-h-48 overflow-auto rounded-md border border-line-soft bg-panel-soft p-1.5">
          {assets.isError ? (
            <p className="px-1 py-1 text-meta text-danger-deep">
              素材列表加载失败：{errorText(assets.error)}
            </p>
          ) : assets.isLoading ? (
            <p className="px-1 py-1 text-meta text-ink-mute">素材加载中…</p>
          ) : results.length === 0 ? (
            <p className="px-1 py-1 text-meta text-ink-mute">没有匹配的视频素材</p>
          ) : (
            <ul className="flex flex-col gap-1">
              {results.map((item) => {
                const selected = asset?.id === item.id;
                return (
                  <li key={item.id}>
                    <button
                      type="button"
                      aria-pressed={selected}
                      onClick={() => setAsset(item)}
                      title={`选「${item.name}」作为样本`}
                      className={cn(
                        'flex w-full items-center gap-2 rounded-md border px-2 py-1 text-left text-meta transition-colors',
                        selected
                          ? 'border-primary-line bg-panel text-ink'
                          : 'border-transparent text-ink-soft hover:border-line-soft hover:bg-panel',
                      )}
                    >
                      <span className="min-w-0 flex-1 truncate">{item.name}</span>
                      <Chip className="shrink-0">视频</Chip>
                      <span className="shrink-0 tabular-nums text-ink-mute">
                        {assetDuration(item)}
                      </span>
                    </button>
                  </li>
                );
              })}
            </ul>
          )}
        </div>
        <p className="text-meta text-ink-soft">
          {asset ? (
            <>
              已选：<span className="text-ink">{asset.name}</span> ·{' '}
              {assetDuration(asset)}
            </>
          ) : (
            '还没有选样本素材'
          )}
        </p>
      </fieldset>

      <FormField
        label="System prompt"
        htmlFor="classify-system"
        hint="运行测试不限长度；存为生产配置最多 20000 字"
      >
        <textarea
          id="classify-system"
          className={cn(
            'min-h-[180px] w-full rounded-lg border border-line bg-panel p-3 font-mono text-micro leading-relaxed text-ink',
            'outline-none focus:border-primary-line focus:ring-2 focus:ring-primary/70',
          )}
          placeholder="留空 = 用内置默认提示词（任务说明与 JSON schema 始终内置）"
          value={form.systemPrompt}
          onChange={(event) => patch({ systemPrompt: event.target.value })}
        />
      </FormField>

      <FormField
        label="用户指令模板"
        htmlFor="classify-user-prompt"
        hint="可用占位符：{{taxonomy}} 现有类别与标签、{{asset_name}} 素材文件名、{{duration_sec}} 素材时长（秒）；运行测试不限长度，存为生产配置最多 20000 字"
      >
        <textarea
          id="classify-user-prompt"
          className={cn(
            'min-h-[180px] w-full rounded-lg border border-line bg-panel p-3 font-mono text-micro leading-relaxed text-ink',
            'outline-none focus:border-primary-line focus:ring-2 focus:ring-primary/70',
          )}
          placeholder="留空 = 用内置默认用户指令模板"
          value={form.userPromptTemplate}
          onChange={(event) => patch({ userPromptTemplate: event.target.value })}
        />
      </FormField>

      <details className="mt-3 rounded-lg border border-line-soft bg-panel-soft px-3 py-2">
        <summary className="cursor-pointer select-none text-meta text-ink-soft">
          额外参数（JSON）
        </summary>
        <textarea
          id="classify-extra"
          aria-label="额外参数（JSON）"
          className={cn(
            'mt-2 h-24 w-full rounded-lg border border-line bg-panel p-2.5 font-mono text-micro text-ink',
            'outline-none focus:border-primary-line focus:ring-2 focus:ring-primary/70',
          )}
          placeholder='{"top_p": 0.9}'
          value={form.extraParams}
          onChange={(event) => patch({ extraParams: event.target.value })}
        />
      </details>

      <div className="mt-3 flex flex-wrap items-center gap-2">
        <Button
          onClick={submit}
          disabled={run.isPending || save.isPending || videoModels.length === 0}
        >
          <Play size={14} /> {run.isPending ? '测试中…' : '运行测试'}
        </Button>
        <Button
          variant="ghost"
          onClick={saveSettings}
          disabled={save.isPending || run.isPending || videoModels.length === 0}
        >
          <Save size={14} /> {save.isPending ? '保存中…' : '覆盖生产配置'}
        </Button>
        <span className="text-micro text-ink-mute">
          测试只调用模型：不写素材库、不写建议、不改生产配置。
        </span>
      </div>

      {saved && (
        <Notice tone="info" title="配置已保存">
          {saved}
        </Notice>
      )}

      {shownError && (
        <Notice tone="error" title={errorTitle}>
          {shownError}
        </Notice>
      )}

      {run.data && <ClassifyResult result={run.data} />}
    </DebugPanelShell>
  );
}

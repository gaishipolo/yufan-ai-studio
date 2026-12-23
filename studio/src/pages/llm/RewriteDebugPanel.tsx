import {useEffect, useMemo, useRef, useState} from 'react';
import {useMutation, useQuery} from '@tanstack/react-query';
import {Play, Save} from 'lucide-react';
import {
  llmConfigApi,
  type RandomRewriteSettingsIn,
  type RandomRewriteSettingsOut,
  type RewriteDebugIn,
  type RewriteDebugOut,
} from '@/entities/llm/api/llm-config.api';
import {Button, FormField, Notice, Select, TextInput} from '@/shared/ui';
import {cn} from '@/shared/lib/cn';
import {
  DEBUG_CODE_BOX as CODE_BOX,
  debugErrorText as errorText,
} from '@/features/debug-panel/debugPanelShared';
import { DebugPanelShell } from '@/features/debug-panel/DebugPanelShell';

interface ModelOption {
  id: string;
  label: string;
}

/** LLM 调试台：选模板 / 模型，改 system prompt / 参数，看原文与最终提示词。 */
export function RewriteDebugPanel({models}: {models: ModelOption[]}) {
  const options = useQuery({
    queryKey: ['llm-debug-templates'],
    queryFn: llmConfigApi.debugTemplates,
  });
  const templates = useMemo(() => options.data?.templates ?? [], [options.data]);

  const [templateKey, setTemplateKey] = useState('');
  const [model, setModel] = useState('llm/default');
  const [fallbackModel, setFallbackModel] = useState('');
  const [systemPrompt, setSystemPrompt] = useState('');
  const [temperature, setTemperature] = useState('1');
  const [maxTokens, setMaxTokens] = useState('8000');
  const [callTimeout, setCallTimeout] = useState('120');
  const [totalBudget, setTotalBudget] = useState('180');
  const [extraParams, setExtraParams] = useState('');
  const [localError, setLocalError] = useState('');
  const [saved, setSaved] = useState('');
  const [savedConfig, setSavedConfig] = useState<RandomRewriteSettingsOut | null>(null);
  const loadedRef = useRef(false);

  const modelOptions = useMemo(() => {
    const seen = new Set<string>();
    const result: ModelOption[] = [{id: 'llm/default', label: '平台默认（降级链）'}];
    seen.add('llm/default');
    for (const item of models) {
      if (seen.has(item.id)) continue;
      seen.add(item.id);
      result.push(item);
    }
    return result;
  }, [models]);
  const fallbackOptions = useMemo(() => {
    const result: ModelOption[] = [{ id: '', label: '不使用备用模型' }];
    const seen = new Set(['']);
    for (const item of models) {
      if (item.id === 'llm/default' || item.id === model || seen.has(item.id)) continue;
      seen.add(item.id);
      result.push(item);
    }
    if (fallbackModel && !seen.has(fallbackModel)) {
      result.push({ id: fallbackModel, label: fallbackModel + '（当前配置）' });
    }
    return result;
  }, [models, model, fallbackModel]);

  const applySaved = () => {
    const current = savedConfig ?? options.data?.currentSettings;
    if (!current) return;
    setModel(current.model);
    setFallbackModel(current.fallbackModel ?? '');
    setSystemPrompt(current.systemPrompt);
    setTemperature(String(current.temperature));
    setMaxTokens(String(current.maxTokens ?? 8000));
    setCallTimeout(String(current.callTimeoutSec ?? 120));
    setTotalBudget(String(current.totalBudgetSec ?? 180));
    setExtraParams(
      current.extraParams && Object.keys(current.extraParams).length
        ? JSON.stringify(current.extraParams, null, 2)
        : '',
    );
    setLocalError('');
    setSaved('已恢复当前保存的生产配置');
  };

  useEffect(() => {
    if (!options.data) return;
    const current = options.data.currentSettings;
    setSavedConfig(current);
    // 首次拿到保存配置时**无条件覆盖**初始的代码默认值；之后 refetch 不再覆盖用户编辑。
    if (loadedRef.current) return;
    loadedRef.current = true;
    setModel(current.model);
    setFallbackModel(current.fallbackModel ?? '');
    setSystemPrompt(current.systemPrompt);
    setTemperature(String(current.temperature));
    setMaxTokens(String(current.maxTokens ?? 8000));
    setCallTimeout(String(current.callTimeoutSec ?? 120));
    setTotalBudget(String(current.totalBudgetSec ?? 180));
    setExtraParams(
      current.extraParams && Object.keys(current.extraParams).length
        ? JSON.stringify(current.extraParams, null, 2)
        : '',
    );
    setTemplateKey(templates[0]?.key || '');
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [options.data]);

  const selected = useMemo(
    () => templates.find(item => item.key === templateKey),
    [templates, templateKey],
  );

  const run = useMutation({
    mutationFn: (payload: RewriteDebugIn) => llmConfigApi.debugRewrite(payload),
  });
  const save = useMutation({
    mutationFn: (payload: RandomRewriteSettingsIn) =>
      llmConfigApi.saveRandomSettings(payload),
    onSuccess: data => {
      setSavedConfig(data);
      setModel(data.model);
      setFallbackModel(data.fallbackModel ?? '');
      setSystemPrompt(data.systemPrompt);
      setTemperature(String(data.temperature));
      setMaxTokens(String(data.maxTokens ?? 8000));
      setCallTimeout(String(data.callTimeoutSec ?? 120));
      setTotalBudget(String(data.totalBudgetSec ?? 180));
      setExtraParams(
        data.extraParams && Object.keys(data.extraParams).length
          ? JSON.stringify(data.extraParams, null, 2)
          : '',
      );
      setSaved('已覆盖生产配置；下一次随机档编译立即生效');
      void options.refetch();
    },
  });

  const buildSettings = (): RandomRewriteSettingsIn | null => {
    if (!systemPrompt.trim()) {
      setLocalError('System prompt 不能为空');
      return null;
    }
    if (fallbackModel && fallbackModel === model) {
      setLocalError('备用模型不能与主模型相同');
      return null;
    }
    const temp = Number(temperature);
    if (!Number.isFinite(temp) || temp < 0 || temp > 2) {
      setLocalError('temperature 必须在 0–2 之间');
      return null;
    }
    let extra: Record<string, unknown> = {};
    if (extraParams.trim()) {
      try {
        const parsed: unknown = JSON.parse(extraParams);
        if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
          throw new Error('必须是 JSON 对象');
        }
        extra = parsed as Record<string, unknown>;
      } catch (error) {
        setLocalError(`额外参数不是合法 JSON：${errorText(error)}`);
        return null;
      }
    }
    const tokens = Number(maxTokens);
    if (!Number.isInteger(tokens) || tokens < 1) {
      setLocalError('max tokens 必须是正整数');
      return null;
    }
    const call = Number(callTimeout);
    const total = Number(totalBudget);
    if (!Number.isFinite(call) || call < 1) {
      setLocalError('单次超时必须至少 1 秒');
      return null;
    }
    if (!Number.isFinite(total) || total < 1) {
      setLocalError('总预算必须至少 1 秒');
      return null;
    }
    if (total < call) {
      setLocalError('总预算不能小于单次超时');
      return null;
    }
    if (call > 3600 || total > 3600) {
      setLocalError('超时不能超过 3600 秒');
      return null;
    }
    return {
      model,
      fallbackModel,
      systemPrompt,
      temperature: temp,
      maxTokens: tokens,
      callTimeoutSec: call,
      totalBudgetSec: total,
      extraParams: extra,
    };
  };

  const submit = () => {
    setLocalError('');
    setSaved('');
    run.reset();
    save.reset();
    if (!selected) {
      setLocalError('先选一个模板');
      return;
    }
    const settings = buildSettings();
    if (!settings) return;
    run.mutate({...settings, templateKey: selected.key, version: selected.version});
  };

  const saveSettings = () => {
    setLocalError('');
    setSaved('');
    save.reset();
    const settings = buildSettings();
    if (settings) save.mutate(settings);
  };

  const result = run.data;
  const requestError = run.error ? errorText(run.error) : '';
  const saveError = save.error ? errorText(save.error) : '';
  const shownError = localError || requestError || saveError;

  return (
    <DebugPanelShell
      ariaLabel="随机改写调试"
      title="随机改写调试"
      status={
        options.data ? (
          <>
            {options.data.customized ? '已自定义' : '默认'} ·{' '}
            {options.data.currentSettings.model} · 备用{' '}
            {options.data.currentSettings.fallbackModel || '未配置'} · temperature{' '}
            {options.data.currentSettings.temperature} · max tokens{' '}
            {options.data.currentSettings.maxTokens ?? 8000} · 超时{' '}
            {options.data.currentSettings.callTimeoutSec ?? 120}s / 预算{' '}
            {options.data.currentSettings.totalBudgetSec ?? 180}s
          </>
        ) : undefined
      }
      onRestore={applySaved}
    >

      {options.isError && (
        <Notice tone="error" title="模板列表加载失败">
          {errorText(options.error)}
        </Notice>
      )}
      {!options.isLoading && templates.length === 0 && (
        <Notice tone="info" title="没有可调试的模板">
          先发布一个模板，再回来调试随机改写。
        </Notice>
      )}

      <div className="mt-3 grid gap-3 md:grid-cols-2 xl:grid-cols-3">
        <FormField label="模型" htmlFor="llm-debug-model">
          <Select
            id="llm-debug-model"
            block
            value={model}
            onChange={event => setModel(event.target.value)}
            options={modelOptions.map(item => ({value: item.id, label: item.label}))}
          />
        </FormField>
        <FormField label="备用模型（可选）" htmlFor="llm-debug-fallback-model">
          <Select
            id="llm-debug-fallback-model"
            block
            value={fallbackModel}
            onChange={event => setFallbackModel(event.target.value)}
            options={fallbackOptions.map(item => ({value: item.id, label: item.label}))}
          />
          <p className="mt-1 text-micro text-ink-mute">
            主模型调用或输出不可用后再用备用模型试一次；不选则不启用
          </p>
        </FormField>
        <FormField label="模板" htmlFor="llm-debug-template">
          <Select
            id="llm-debug-template"
            block
            value={templateKey}
            onChange={event => setTemplateKey(event.target.value)}
            options={templates.map(item => ({
              value: item.key,
              label: `${item.name}（${item.key} · v${item.version}）`,
            }))}
          />
        </FormField>
        <FormField label="temperature" htmlFor="llm-debug-temperature">
          <TextInput
            id="llm-debug-temperature"
            type="number"
            min={0}
            max={2}
            step={0.1}
            value={temperature}
            onChange={event => setTemperature(event.target.value)}
          />
        </FormField>
        <FormField label="max tokens" htmlFor="llm-debug-max-tokens">
          <TextInput
            id="llm-debug-max-tokens"
            type="number"
            min={1}
            step={1}
            placeholder="8000"
            value={maxTokens}
            onChange={event => setMaxTokens(event.target.value)}
          />
        </FormField>
        <FormField label="单次超时（秒）" htmlFor="llm-debug-call-timeout">
          <TextInput
            id="llm-debug-call-timeout"
            type="number"
            min={1}
            step={1}
            value={callTimeout}
            onChange={event => setCallTimeout(event.target.value)}
          />
        </FormField>
        <FormField label="总预算（秒）" htmlFor="llm-debug-total-budget">
          <TextInput
            id="llm-debug-total-budget"
            type="number"
            min={1}
            step={1}
            value={totalBudget}
            onChange={event => setTotalBudget(event.target.value)}
          />
        </FormField>
      </div>

      <FormField label="System prompt" htmlFor="llm-debug-system">
        <textarea
          id="llm-debug-system"
          className={cn('min-h-[220px] w-full rounded-lg border border-line bg-panel p-3 font-mono text-micro leading-relaxed text-ink', 'outline-none focus:border-primary-line focus:ring-2 focus:ring-primary/70')}
          value={systemPrompt}
          onChange={event => setSystemPrompt(event.target.value)}
        />
      </FormField>

      <details className="mt-3 rounded-lg border border-line-soft bg-panel-soft px-3 py-2">
        <summary className="cursor-pointer select-none text-meta text-ink-soft">
          额外参数（JSON）
        </summary>
        <textarea
          id="llm-debug-extra"
          aria-label="额外参数（JSON）"
          className={cn('mt-2 h-24 w-full rounded-lg border border-line bg-panel p-2.5 font-mono text-micro text-ink', 'outline-none focus:border-primary-line focus:ring-2 focus:ring-primary/70')}
          placeholder='{"top_p": 0.9}'
          value={extraParams}
          onChange={event => setExtraParams(event.target.value)}
        />
      </details>

      <div className="mt-3 flex flex-wrap items-center gap-2">
        <Button onClick={submit} disabled={run.isPending || save.isPending || !selected}>
          <Play size={14} /> {run.isPending ? '改写中…' : '运行改写（不生成）'}
        </Button>
        <Button variant="ghost" onClick={saveSettings} disabled={save.isPending || run.isPending}>
          <Save size={14} /> {save.isPending ? '保存中…' : '覆盖生产配置'}
        </Button>
      </div>

      {saved && (
        <Notice tone="info" title="配置已保存">
          {saved}
        </Notice>
      )}

      {shownError && (
        <Notice tone="error" title="操作失败">
          {shownError}
        </Notice>
      )}
      {result && <DebugResult result={result} />}
    </DebugPanelShell>
  );
}

function DebugResult({result}: {result: RewriteDebugOut}) {
  const usage = result.usage;
  const overLimit =
    (result.promptLength ?? 0) > (result.promptLimit ?? Number.MAX_SAFE_INTEGER);
  return (
    <div className="mt-4 flex flex-col gap-3 border-t border-line-soft pt-3">
      {!result.ok && (
        <Notice tone="error" title="模型稿未通过校验">
          {result.error || '未知错误'}
        </Notice>
      )}
      {!result.ok && result.requestedModel !== 'llm/default' && (
        <p className="text-meta text-ink-soft">
          当前是显式模型，不参与降级链；想测降级请把模型切到「平台默认（降级链）」。
        </p>
      )}

      <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-meta text-ink-soft">
        <span>请求模型：{result.requestedModel || '—'}</span>
        <span>平台模型：{result.llmPlatformModel || result.llmModel || '—'}</span>
        <span>上游模型：{result.llmModel || '—'}</span>
        <span>finish：{result.finishReason || '—'}</span>
        <span>耗时：{result.latencyMs ?? 0} ms</span>
        <span>
          tokens：{usage?.promptTokens ?? 0} / {usage?.completionTokens ?? 0}
        </span>
        {result.promptLimit != null && (
          <span className={cn(overLimit && 'text-danger-deep')}>
            最终提示词：{result.promptLength ?? 0} / {result.promptLimit} 字
            {overLimit ? '（超过执行上限）' : ''}
          </span>
        )}
      </div>

      {result.syntheticSlots && result.syntheticSlots.length > 0 && (
        <p className="text-micro text-ink-mute">
          必填槽位用调试占位素材展开：{result.syntheticSlots.join('、')}。
          占位只影响编号与段落，不会创建任务。
        </p>
      )}

      <div>
        <h3 className="mb-1 text-meta font-medium text-ink">模型原始输出</h3>
        <pre className={CODE_BOX}>{result.rawOutput || '（无）'}</pre>
      </div>

      <div>
        <h3 className="mb-1 text-meta font-medium text-ink">
          最终提示词（传给生成模型之前）
        </h3>
        <pre className={CODE_BOX}>{result.finalPrompt || '（模型稿未通过校验，没有最终提示词）'}</pre>
      </div>

      <details className="text-meta text-ink-soft">
        <summary className="cursor-pointer select-none">改写后的槽位文案</summary>
        <pre className={cn(CODE_BOX, 'mt-1')}>
          {JSON.stringify(result.rewrittenTexts ?? {}, null, 2)}
        </pre>
      </details>

      <details className="text-meta text-ink-soft">
        <summary className="cursor-pointer select-none">实际发给 LLM 的 system / user / 参数</summary>
        <div className="mt-1">
          <p className="mb-1 text-micro text-ink-mute">system</p>
          <pre className={CODE_BOX}>{result.systemPrompt || '（无）'}</pre>
          <p className="mb-1 mt-2 text-micro text-ink-mute">request params</p>
          <pre className={CODE_BOX}>{JSON.stringify(result.requestParams ?? {}, null, 2)}</pre>
          <p className="mb-1 mt-2 text-micro text-ink-mute">user payload</p>
          <pre className={CODE_BOX}>{result.userPayload || '（无）'}</pre>
        </div>
      </details>

      <details className="text-meta text-ink-soft">
        <summary className="cursor-pointer select-none">编译产物（素材 id 与参数）</summary>
        <pre className={cn(CODE_BOX, 'mt-1')}>
          {JSON.stringify(
            {
              referenceLibraryIds: result.referenceLibraryIds ?? [],
              textLibraryIds: result.textLibraryIds ?? [],
              params: result.compiledParams ?? {},
            },
            null,
            2,
          )}
        </pre>
      </details>
    </div>
  );
}
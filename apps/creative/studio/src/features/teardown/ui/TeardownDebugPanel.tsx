import { useEffect, useMemo, useRef, useState, type ChangeEvent } from 'react';
import { useMutation, useQuery } from '@tanstack/react-query';
import { Play, RotateCcw, Save } from 'lucide-react';
import {
  teardownLlmApi,
  type TeardownLlmDebugIn,
  type TeardownLlmDebugOut,
  type TeardownLlmFeatureOut,
  type TeardownLlmSettingsIn,
} from '@app/entities/teardown/api/teardown-llm.api';
import { teardownApi } from '@app/entities/teardown/api/teardown.api';
import {
  MAX_SHOT_SECONDS,
  defaultShotRange,
  formatSeconds,
  indexesBetween,
  isContiguousShotIndexes,
  rangeTotalFor,
  restoreRange,
  validEndsFor,
  type ShotTiming,
} from '@app/entities/teardown/model/shotRange';
import { normalizeShotSelection } from '@app/entities/teardown/model/shotClip';
import { Button, FormField, Notice, Select, TextInput } from '@/shared/ui';
import { cn } from '@/shared/lib/cn';
import {
  DEBUG_CODE_BOX as CODE_BOX,
  debugErrorText as errorText,
} from '@/features/debug-panel/debugPanelShared';
import { DebugPanelShell } from '@/features/debug-panel/DebugPanelShell';

/**
 * 创意拆解调试：把工作台里 7 处大模型调用（外文翻译 / 逐镜头视觉分析 / 整条综合 /
 * 拆片对比 / AI 洞察归纳 / 同款脚本正文 / 分镜提示词）做成可配置、可试跑的一个页签。
 *
 * 与随机改写调试、素材分类测试同一边界：
 * - 试跑只调模型：不创建拆解/对比/脚本任务、不写业务数据；
 * - 只有点「保存为生产配置」才写该功能的生产配置，下一次正式任务生效；
 * - 解析失败是测试结果（HTTP 200 + ok=false + 原始输出），原始输出与原因都要展示。
 */

export interface TeardownModelOption {
  id: string;
  label: string;
  capabilities: string[];
}

const TEXTAREA_CLASS = cn(
  'w-full rounded-lg border border-line bg-panel p-3 font-mono text-micro leading-relaxed text-ink',
  'outline-none focus:border-primary-line focus:ring-2 focus:ring-primary/70',
);

const MAX_IMAGE_BYTES = 8 * 1024 * 1024;
const MAX_TOKENS_LIMIT = 128_000;
const MAX_INSIGHT_REPORTS = 20;

interface FormState {
  model: string;
  fallbackModel: string;
  systemPrompt: string;
  userPromptTemplate: string;
  temperature: string;
  maxTokens: string;
  concurrency: string;
}

interface BriefForm {
  productName: string;
  sellingPoints: string;
  audience: string;
  extra: string;
  durationSec: string;
  shotIndices: number[];
  insightNotes: string;
}

const EMPTY_BRIEF: BriefForm = {
  productName: '',
  sellingPoints: '',
  audience: '',
  extra: '',
  durationSec: '15',
  shotIndices: [],
  insightNotes: '',
};

function shotsOfReport(report: { result?: { shots?: unknown } | null } | undefined): ShotTiming[] {
  const raw = report?.result?.shots;
  if (!Array.isArray(raw)) return [];
  const shots: ShotTiming[] = [];
  for (const item of raw) {
    if (!item || typeof item !== 'object') continue;
    const data = item as Record<string, unknown>;
    const index = Number(data.index);
    const startSec = Number(data.startSec ?? data.start_sec);
    const endSec = Number(data.endSec ?? data.end_sec);
    if (Number.isFinite(index) && index > 0 && Number.isFinite(startSec) && Number.isFinite(endSec)) {
      shots.push({ index, startSec, endSec });
    }
  }
  return shots.sort((a, b) => a.index - b.index);
}

function shotsOfJson(text: string): ShotTiming[] {
  const trimmed = text.trim();
  if (!trimmed) return [];
  try {
    const parsed: unknown = JSON.parse(trimmed);
    if (!parsed || typeof parsed !== 'object') return [];
    const shots = (parsed as { shots?: unknown }).shots;
    if (!Array.isArray(shots)) return [];
    const result: ShotTiming[] = [];
    for (const item of shots) {
      if (!item || typeof item !== 'object') continue;
      const data = item as Record<string, unknown>;
      const index = Number(data.index);
      const startSec = Number(data.startSec ?? data.start_sec);
      const endSec = Number(data.endSec ?? data.end_sec);
      if (Number.isFinite(index) && index > 0 && Number.isFinite(startSec) && Number.isFinite(endSec)) {
        result.push({ index, startSec, endSec });
      }
    }
    return result.sort((a, b) => a.index - b.index);
  } catch {
    return [];
  }
}

function formOf(feature: TeardownLlmFeatureOut): FormState {
  return {
    model: feature.model ?? '',
    fallbackModel: feature.fallbackModel ?? '',
    systemPrompt: feature.systemPrompt,
    userPromptTemplate: feature.userPromptTemplate,
    temperature: String(feature.temperature),
    maxTokens: String(feature.maxTokens),
    concurrency: String(feature.concurrency ?? feature.defaultConcurrency ?? 1),
  };
}

function BriefFields({
  brief,
  onChange,
  shots,
}: {
  brief: BriefForm;
  onChange: (patch: Partial<BriefForm>) => void;
  shots: ShotTiming[];
}) {
  const start = brief.shotIndices[0] ?? null;
  const end = brief.shotIndices[brief.shotIndices.length - 1] ?? null;
  const selectedTotal =
    start != null && end != null ? rangeTotalFor(shots, start, end) : 0;
  const startOptions = shots
    .filter((shot) => shot.endSec - shot.startSec <= MAX_SHOT_SECONDS + 0.001)
    .map((shot) => ({ value: String(shot.index), label: `镜 ${shot.index}` }));
  const endOptions =
    start == null
      ? []
      : validEndsFor(shots, start).map((index) => ({
          value: String(index),
          label: `镜 ${index}（${formatSeconds(rangeTotalFor(shots, start, index))} 秒）`,
        }));
  return (
    <div className="mt-2 flex flex-col gap-3">
      <FormField label="复刻镜头（连续一段，合计不超过 15 秒）" required>
        {shots.length === 0 ? (
          <p className="text-meta text-ink-mute">
            先选择有镜头数据的参考报告，或填写包含 shots 的拆解结果 JSON
          </p>
        ) : startOptions.length === 0 ? (
          <p className="text-meta text-danger">没有不超过 15 秒的单个镜头可选</p>
        ) : (
          <div className="flex flex-wrap items-center gap-2">
            <Select
              aria-label="起始镜头"
              value={start == null ? '' : String(start)}
              options={startOptions}
              onChange={(event) => {
                const nextStart = Number(event.target.value);
                const ends = validEndsFor(shots, nextStart);
                const nextEnd = end != null && ends.includes(end) ? end : nextStart;
                onChange({
                  shotIndices: indexesBetween(nextStart, nextEnd),
                  durationSec: formatSeconds(rangeTotalFor(shots, nextStart, nextEnd)),
                });
              }}
              className="w-36"
            />
            <span className="text-meta text-ink-mute">到</span>
            <Select
              aria-label="结束镜头"
              value={end == null ? '' : String(end)}
              options={endOptions}
              onChange={(event) => {
                if (start == null) return;
                const nextEnd = Number(event.target.value);
                onChange({
                  shotIndices: indexesBetween(start, nextEnd),
                  durationSec: formatSeconds(rangeTotalFor(shots, start, nextEnd)),
                });
              }}
              className="w-44"
            />
            <span className="font-mono text-meta tabular-nums text-ink-mute">
              已选 {brief.shotIndices.length} 镜 · {selectedTotal} / {MAX_SHOT_SECONDS} 秒
            </span>
          </div>
        )}
      </FormField>
      <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-4">
        <FormField label="产品名" htmlFor="td-brief-product">
          <TextInput
            id="td-brief-product"
            value={brief.productName}
            placeholder="我们的产品"
            onChange={(event) => onChange({ productName: event.target.value })}
          />
        </FormField>
        <FormField label="目标时长（秒）" htmlFor="td-brief-duration">
          <TextInput
            id="td-brief-duration"
            type="number"
            min={1}
            max={15}
            step={0.5}
            value={brief.durationSec}
            onChange={(event) => onChange({ durationSec: event.target.value })}
          />
        </FormField>
        <FormField label="目标人群" htmlFor="td-brief-audience">
          <TextInput
            id="td-brief-audience"
            value={brief.audience}
            placeholder="目标人群"
            onChange={(event) => onChange({ audience: event.target.value })}
          />
        </FormField>
        <FormField label="额外要求" htmlFor="td-brief-extra">
          <TextInput
            id="td-brief-extra"
            value={brief.extra}
            placeholder="可选，例如：替换场景"
            onChange={(event) => onChange({ extra: event.target.value })}
          />
        </FormField>
      </div>
      <FormField label="核心卖点（用逗号、顿号或换行分隔）" htmlFor="td-brief-points">
        <textarea
          id="td-brief-points"
          className={cn(TEXTAREA_CLASS, 'min-h-[60px]')}
          value={brief.sellingPoints}
          onChange={(event) => onChange({ sellingPoints: event.target.value })}
        />
      </FormField>
      <FormField label="可借鉴打法与建议（一行一条，可选）" htmlFor="td-brief-notes">
        <textarea
          id="td-brief-notes"
          className={cn(TEXTAREA_CLASS, 'min-h-[60px]')}
          value={brief.insightNotes}
          onChange={(event) => onChange({ insightNotes: event.target.value })}
        />
      </FormField>
    </div>
  );
}

function DebugResult({ result }: { result: TeardownLlmDebugOut }) {
  const usage = result.usage;
  return (
    <div className="mt-4 flex flex-col gap-3 border-t border-line-soft pt-3">
      <Notice
        tone={result.ok ? 'success' : 'error'}
        title={result.ok ? '模型返回已解析为 JSON' : '调用或解析失败'}
      >
        {result.ok
          ? '本次调试只调用模型，没有创建任务、没有写业务数据。'
          : result.error || '未知错误'}
      </Notice>
      <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-meta text-ink-soft">
        <span>请求模型：{result.requestedModel || '自动'}</span>
        <span>实际模型：{result.model || '—'}</span>
        <span>平台模型：{result.platformModel || '—'}</span>
        <span>finish：{result.finishReason || '—'}</span>
        <span>耗时：{result.latencyMs ?? 0} ms</span>
        <span>
          tokens：{usage?.promptTokens ?? 0} / {usage?.completionTokens ?? 0}（合计{' '}
          {usage?.totalTokens ?? 0}）
        </span>
        {result.hasImage && <span>含图片</span>}
      </div>
      <details className="text-meta text-ink-soft" open>
        <summary className="cursor-pointer select-none">渲染后的提示词</summary>
        <p className="mb-1 mt-1 text-micro text-ink-mute">system</p>
        <pre className={CODE_BOX}>{result.systemPrompt || '（无）'}</pre>
        <p className="mb-1 mt-2 text-micro text-ink-mute">user</p>
        <pre className={CODE_BOX}>{result.userPrompt || '（无）'}</pre>
      </details>
      <div>
        <h3 className="mb-1 text-meta font-medium text-ink">模型原始输出</h3>
        <pre className={CODE_BOX}>{result.rawOutput || '（无）'}</pre>
      </div>
      <details className="text-meta text-ink-soft" open={result.ok}>
        <summary className="cursor-pointer select-none">解析结果（JSON）</summary>
        <pre className={cn(CODE_BOX, 'mt-1')}>
          {JSON.stringify(result.parsed ?? {}, null, 2)}
        </pre>
      </details>
    </div>
  );
}

export function TeardownDebugPanel({ models }: { models: TeardownModelOption[] }) {
  const options = useQuery({
    queryKey: ['teardown-llm-debug-options'],
    queryFn: teardownLlmApi.options,
  });
  const features = useMemo(() => options.data?.features ?? [], [options.data]);
  const reports = useMemo(() => options.data?.reports ?? [], [options.data]);
  const templates = useMemo(() => options.data?.templates ?? [], [options.data]);
  const scripts = useMemo(() => options.data?.scripts ?? [], [options.data]);

  const [featureKey, setFeatureKey] = useState('translate');
  const [form, setForm] = useState<FormState>({
    model: '',
    fallbackModel: '',
    systemPrompt: '',
    userPromptTemplate: '',
    temperature: '0.2',
    maxTokens: '4000',
    concurrency: '1',
  });
  const [brief, setBrief] = useState<BriefForm>(EMPTY_BRIEF);
  const [localError, setLocalError] = useState('');
  const [saved, setSaved] = useState('');
  const loadedFor = useRef('');

  // 外文翻译样例
  const [linesText, setLinesText] = useState('');
  // 逐镜头视觉分析样例
  const [visualMode, setVisualMode] = useState('report');
  const [visualReportId, setVisualReportId] = useState('');
  const [visualShotIndex, setVisualShotIndex] = useState('1');
  const [visualTranscript, setVisualTranscript] = useState('');
  const [visualImage, setVisualImage] = useState('');
  const [visualTemplateId, setVisualTemplateId] = useState('');
  const [visualDuration, setVisualDuration] = useState('3');
  // 整条综合样例
  const [macroMode, setMacroMode] = useState('report');
  const [macroReportId, setMacroReportId] = useState('');
  const [macroShotsJson, setMacroShotsJson] = useState('');
  const [macroTemplateId, setMacroTemplateId] = useState('');
  const [macroDuration, setMacroDuration] = useState('30');
  // 拆片对比样例
  const [compareMode, setCompareMode] = useState('report');
  const [compareLeftId, setCompareLeftId] = useState('');
  const [compareRightId, setCompareRightId] = useState('');
  const [compareLeftTitle, setCompareLeftTitle] = useState('');
  const [compareRightTitle, setCompareRightTitle] = useState('');
  const [compareLeftJson, setCompareLeftJson] = useState('');
  const [compareRightJson, setCompareRightJson] = useState('');
  // AI 洞察样例
  const [insightMode, setInsightMode] = useState('reports');
  const [insightReportIds, setInsightReportIds] = useState<string[]>([]);
  const [insightStatsJson, setInsightStatsJson] = useState('');
  const [insightVideosJson, setInsightVideosJson] = useState('');
  // 同款脚本样例
  const [scriptMode, setScriptMode] = useState('report');
  const [scriptReportId, setScriptReportId] = useState('');
  const [scriptResultJson, setScriptResultJson] = useState('');
  const [scriptItemTitle, setScriptItemTitle] = useState('');
  // 分镜提示词样例
  const [promptSource, setPromptSource] = useState('script');
  const [promptScriptId, setPromptScriptId] = useState('');
  const [promptScriptJson, setPromptScriptJson] = useState('');
  const [promptRefMode, setPromptRefMode] = useState('report');
  const [promptReportId, setPromptReportId] = useState('');
  const [promptResultJson, setPromptResultJson] = useState('');
  const [promptItemTitle, setPromptItemTitle] = useState('');

  const feature = useMemo(
    () => features.find((item) => item.key === featureKey),
    [features, featureKey],
  );

  useEffect(() => {
    if (!options.data) return;
    const target = (options.data.features ?? []).find((item) => item.key === featureKey);
    if (!target) return;
    if (loadedFor.current === featureKey) return;
    loadedFor.current = featureKey;
    setForm(formOf(target));
  }, [options.data, featureKey]);

  const reportOptions = useMemo(
    () => [
      { value: '', label: '请选择报告' },
      ...reports.map((report) => ({
        value: report.id,
        label: (report.title || '未命名视频') + '（' + String(report.shots ?? 0) + ' 镜头）',
      })),
    ],
    [reports],
  );
  const templateOptions = useMemo(
    () => [
      { value: '', label: '内置默认模板' },
      ...templates.map((template) => ({ value: template.id, label: template.name || template.id })),
    ],
    [templates],
  );
  const scriptOptions = useMemo(
    () => [
      { value: '', label: '请选择脚本草稿' },
      ...scripts.map((script) => ({
        value: script.id,
        label: (script.title || '未命名脚本') + ' · 报告 ' + script.reportId.slice(0, 8),
      })),
    ],
    [scripts],
  );
  const modelOptions = useMemo(() => {
    const needImage = feature?.requiresImage ?? false;
    const result = [{ value: '', label: '自动（按全局默认模型与能力）' }];
    const seen = new Set(['']);
    for (const item of models) {
      const caps = item.capabilities;
      const capable = needImage
        ? caps.includes('image') && caps.includes('text')
        : caps.includes('text');
      if (!capable || seen.has(item.id)) continue;
      seen.add(item.id);
      result.push({ value: item.id, label: item.label });
    }
    if (form.model && !seen.has(form.model)) {
      result.push({ value: form.model, label: form.model + '（当前配置）' });
    }
    return result;
  }, [models, feature, form.model]);
  const fallbackOptions = useMemo(() => {
    const needImage = feature?.requiresImage ?? false;
    const options = [{ value: '', label: '不使用备用模型' }];
    const seen = new Set(['']);
    for (const item of models) {
      const caps = item.capabilities;
      const capable = needImage
        ? caps.includes('image') && caps.includes('text')
        : caps.includes('text');
      if (!capable || item.id === form.model || seen.has(item.id)) continue;
      seen.add(item.id);
      options.push({ value: item.id, label: item.label });
    }
    if (form.fallbackModel && !seen.has(form.fallbackModel)) {
      options.push({ value: form.fallbackModel, label: form.fallbackModel + '（当前配置）' });
    }
    return options;
  }, [models, feature, form.model, form.fallbackModel]);

  const shotQuery = useQuery({
    queryKey: ['teardown', 'report', visualReportId],
    queryFn: () => teardownApi.reports.get(visualReportId),
    enabled: featureKey === 'visual' && visualMode === 'report' && Boolean(visualReportId),
  });
  const shotOptions = useMemo(() => {
    const shots = shotQuery.data?.result?.shots ?? [];
    const result = shots.map((shot) => ({
      value: String(shot.index),
      label:
        '镜头 ' +
        String(shot.index) +
        '（' +
        String(shot.startSec) +
        '–' +
        String(shot.endSec) +
        's）',
    }));
    return result.length > 0 ? result : [{ value: '1', label: '镜头 1' }];
  }, [shotQuery.data]);

  const scriptReportQ = useQuery({
    queryKey: ['teardown', 'report', scriptReportId],
    queryFn: () => teardownApi.reports.get(scriptReportId),
    enabled: featureKey === 'script' && scriptMode === 'report' && Boolean(scriptReportId),
  });
  const promptReportQ = useQuery({
    queryKey: ['teardown', 'report', promptReportId],
    queryFn: () => teardownApi.reports.get(promptReportId),
    enabled:
      featureKey === 'prompt' &&
      promptSource === 'manual' &&
      promptRefMode === 'report' &&
      Boolean(promptReportId),
  });
  const scriptShots = useMemo<ShotTiming[]>(() => {
    if (scriptMode === 'report') return shotsOfReport(scriptReportQ.data);
    return shotsOfJson(scriptResultJson);
  }, [scriptMode, scriptReportQ.data, scriptResultJson]);
  const promptShots = useMemo<ShotTiming[]>(() => {
    if (promptRefMode === 'report') return shotsOfReport(promptReportQ.data);
    return shotsOfJson(promptResultJson);
  }, [promptRefMode, promptReportQ.data, promptResultJson]);

  useEffect(() => {
    if (featureKey !== 'script' || scriptShots.length === 0) return;
    setBrief((prev) => {
      if (restoreRange(scriptShots, prev.shotIndices)) return prev;
      const range = defaultShotRange(scriptShots);
      if (!range) return { ...prev, shotIndices: [] };
      const total = rangeTotalFor(scriptShots, range.start, range.end);
      return {
        ...prev,
        shotIndices: indexesBetween(range.start, range.end),
        durationSec: formatSeconds(total),
      };
    });
  }, [featureKey, scriptShots]);

  useEffect(() => {
    if (featureKey !== 'prompt' || promptSource !== 'manual' || promptShots.length === 0) return;
    setBrief((prev) => {
      if (restoreRange(promptShots, prev.shotIndices)) return prev;
      const range = defaultShotRange(promptShots);
      if (!range) return { ...prev, shotIndices: [] };
      const total = rangeTotalFor(promptShots, range.start, range.end);
      return {
        ...prev,
        shotIndices: indexesBetween(range.start, range.end),
        durationSec: formatSeconds(total),
      };
    });
  }, [featureKey, promptSource, promptShots]);

  const run = useMutation({
    mutationFn: (payload: TeardownLlmDebugIn) => teardownLlmApi.run(payload),
  });
  const save = useMutation({
    mutationFn: (payload: TeardownLlmSettingsIn) =>
      teardownLlmApi.saveFeature(featureKey, payload),
    onSuccess: (data) => {
      setForm(formOf(data));
      setLocalError('');
      setSaved('已保存为生产配置；下一次正式任务使用新配置');
      void options.refetch();
    },
  });

  const parseCommon = (): {
    model: string;
    fallbackModel: string;
    systemPrompt: string;
    userPromptTemplate: string;
    temperature: number;
    maxTokens: number;
    concurrency: number;
  } | null => {
    if (!form.systemPrompt.trim()) {
      setLocalError('System prompt 不能为空');
      return null;
    }
    if (!form.userPromptTemplate.trim()) {
      setLocalError('用户指令模板不能为空');
      return null;
    }
    const temperature = Number(form.temperature);
    if (!Number.isFinite(temperature) || temperature < 0 || temperature > 2) {
      setLocalError('temperature 必须在 0–2 之间');
      return null;
    }
    const maxTokens = Number(form.maxTokens);
    if (!Number.isInteger(maxTokens) || maxTokens < 1 || maxTokens > MAX_TOKENS_LIMIT) {
      setLocalError('max tokens 必须是 1–' + String(MAX_TOKENS_LIMIT) + ' 的整数');
      return null;
    }
    const concurrency = Number(form.concurrency);
    if (!Number.isInteger(concurrency) || concurrency < 1 || concurrency > 8) {
      setLocalError('并发数必须是 1–8 的整数');
      return null;
    }
    return {
      model: form.model,
      fallbackModel: form.fallbackModel,
      systemPrompt: form.systemPrompt,
      userPromptTemplate: form.userPromptTemplate,
      temperature,
      maxTokens,
      concurrency,
    };
  };

  const buildBrief = (shots: ShotTiming[]): NonNullable<TeardownLlmDebugIn['brief']> | null => {
    const duration = Number(brief.durationSec);
    if (!Number.isFinite(duration) || duration < 1 || duration > 15) {
      setLocalError('目标时长需在 1～15 秒之间');
      return null;
    }
    if (!brief.shotIndices.length || !isContiguousShotIndexes(brief.shotIndices)) {
      setLocalError('请选择要复刻的连续镜头');
      return null;
    }
    const total = rangeTotalFor(
      shots,
      brief.shotIndices[0],
      brief.shotIndices[brief.shotIndices.length - 1],
    );
    if (total > MAX_SHOT_SECONDS + 0.001) {
      setLocalError(`所选镜头合计 ${total} 秒，超过 ${MAX_SHOT_SECONDS} 秒上限`);
      return null;
    }
    return {
      productName: brief.productName,
      sellingPoints: brief.sellingPoints,
      audience: brief.audience,
      extra: brief.extra,
      durationSec: duration,
      shotIndices: normalizeShotSelection(brief.shotIndices),
      insightNotes: brief.insightNotes
        .split(/\r?\n/)
        .map((line) => line.trim())
        .filter(Boolean),
    };
  };

  const buildPayload = (): TeardownLlmDebugIn | null => {
    const common = parseCommon();
    if (!common) return null;
    const payload: TeardownLlmDebugIn = {
      feature: featureKey,
      model: common.model,
      systemPrompt: common.systemPrompt,
      userPromptTemplate: common.userPromptTemplate,
      temperature: common.temperature,
      maxTokens: common.maxTokens,
    };
    const fail = (message: string): null => {
      setLocalError(message);
      return null;
    };
    if (featureKey === 'translate') {
      const lines = linesText
        .split(/\r?\n/)
        .map((line) => line.trim())
        .filter(Boolean);
      if (lines.length === 0) return fail('请填写待翻译的台词（一行一句）');
      payload.lines = lines;
    } else if (featureKey === 'visual') {
      if (visualMode === 'report') {
        if (!visualReportId) return fail('请选择一份已完成的拆解报告');
        payload.reportId = visualReportId;
        payload.shotIndex = Number(visualShotIndex) || 1;
        if (visualTranscript.trim()) payload.transcript = visualTranscript.trim();
        if (visualImage) payload.imageBase64 = visualImage;
      } else {
        if (!visualImage) return fail('请上传一张图片（jpg / png / webp）');
        payload.imageBase64 = visualImage;
        payload.transcript = visualTranscript;
        payload.templateId = visualTemplateId;
        payload.durationSec = Number(visualDuration) || 3;
        payload.shotIndex = 1;
      }
    } else if (featureKey === 'macro') {
      if (macroMode === 'report') {
        if (!macroReportId) return fail('请选择一份已完成的拆解报告');
        payload.reportId = macroReportId;
      } else {
        if (!macroShotsJson.trim()) return fail('请填写逐镜头结果 JSON');
        const duration = Number(macroDuration);
        if (!Number.isFinite(duration) || duration <= 0) {
          return fail('请填写视频总时长（秒）');
        }
        payload.shotsJson = macroShotsJson;
        payload.templateId = macroTemplateId;
        payload.durationSec = duration;
      }
    } else if (featureKey === 'compare') {
      if (compareMode === 'report') {
        if (!compareLeftId || !compareRightId) return fail('请选择左右两份拆解报告');
        payload.leftReportId = compareLeftId;
        payload.rightReportId = compareRightId;
      } else {
        if (!compareLeftJson.trim() || !compareRightJson.trim()) {
          return fail('请填写左右两份拆解结果 JSON');
        }
        payload.leftResultJson = compareLeftJson;
        payload.rightResultJson = compareRightJson;
        payload.leftTitle = compareLeftTitle;
        payload.rightTitle = compareRightTitle;
      }
    } else if (featureKey === 'insight') {
      if (insightMode === 'reports') {
        if (insightReportIds.length === 0) return fail('请至少勾选一份拆解报告');
        payload.reportIds = insightReportIds;
      } else {
        if (!insightVideosJson.trim()) return fail('请填写视频要点 JSON');
        payload.videosJson = insightVideosJson;
        payload.statsJson = insightStatsJson;
      }
    } else if (featureKey === 'script') {
      if (scriptMode === 'report') {
        if (!scriptReportId) return fail('请选择参考拆解报告');
        payload.reportId = scriptReportId;
      } else {
        if (!scriptResultJson.trim()) return fail('请填写拆解结果 JSON');
        payload.resultJson = scriptResultJson;
        payload.itemTitle = scriptItemTitle;
      }
      if (!brief.sellingPoints.trim()) return fail('请填写核心卖点');
      const briefPayload = buildBrief(scriptShots);
      if (!briefPayload) return null;
      payload.brief = briefPayload;
    } else if (featureKey === 'prompt') {
      if (promptSource === 'script') {
        if (!promptScriptId) return fail('请选择已有脚本草稿');
        payload.scriptId = promptScriptId;
      } else {
        if (!promptScriptJson.trim()) return fail('请填写脚本分镜 JSON');
        payload.scriptJson = promptScriptJson;
        if (promptRefMode === 'report') {
          if (!promptReportId) return fail('请选择参考拆解报告');
          payload.reportId = promptReportId;
        } else {
          if (!promptResultJson.trim()) return fail('请填写拆解结果 JSON');
          payload.resultJson = promptResultJson;
          payload.itemTitle = promptItemTitle;
        }
        const briefPayload = buildBrief(promptShots);
        if (!briefPayload) return null;
        payload.brief = briefPayload;
      }
    }
    return payload;
  };

  const submit = () => {
    setLocalError('');
    setSaved('');
    run.reset();
    save.reset();
    const payload = buildPayload();
    if (!payload) return;
    run.mutate(payload);
  };

  const saveSettings = () => {
    setLocalError('');
    setSaved('');
    save.reset();
    run.reset();
    const common = parseCommon();
    if (!common) return;
    save.mutate(common);
  };

  const restoreSaved = () => {
    if (!feature) return;
    loadedFor.current = featureKey;
    setForm(formOf(feature));
    setLocalError('');
    setSaved('');
    run.reset();
    save.reset();
  };

  /** 把模型、提示词、参数填回代码默认值（只改表单；保存后才覆盖生产配置）。 */
  const restoreDefaults = () => {
    if (!feature) return;
    loadedFor.current = featureKey;
    setForm({
      model: '',
      fallbackModel: '',
      systemPrompt: feature.defaultSystemPrompt,
      userPromptTemplate: feature.defaultUserPromptTemplate,
      temperature: String(feature.defaultTemperature),
      maxTokens: String(feature.defaultMaxTokens),
      concurrency: String(feature.defaultConcurrency ?? 1),
    });
    setLocalError('');
    setSaved('');
    run.reset();
    save.reset();
  };

  const changeFeature = (key: string) => {
    setFeatureKey(key);
    setLocalError('');
    setSaved('');
    run.reset();
    save.reset();
  };

  const handleImageFile = (event: ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0];
    if (!file) return;
    if (file.size > MAX_IMAGE_BYTES) {
      setLocalError('图片太大（上限 8MB）');
      return;
    }
    const reader = new FileReader();
    reader.onload = () => {
      setVisualImage(typeof reader.result === 'string' ? reader.result : '');
      setLocalError('');
    };
    reader.onerror = () => setLocalError('读取图片失败');
    reader.readAsDataURL(file);
  };

  const toggleInsightReport = (id: string) => {
    setInsightReportIds((prev) => {
      if (prev.includes(id)) return prev.filter((item) => item !== id);
      if (prev.length >= MAX_INSIGHT_REPORTS) return prev;
      return [...prev, id];
    });
  };

  const patchBrief = (patch: Partial<BriefForm>) =>
    setBrief((prev) => ({ ...prev, ...patch }));

  const patchForm = (patch: Partial<FormState>) =>
    setForm((prev) => ({ ...prev, ...patch }));

  const shownError =
    localError ||
    (run.error ? errorText(run.error) : '') ||
    (save.error ? errorText(save.error) : '');

  return (
    <DebugPanelShell
      ariaLabel="创意拆解调试"
      title="创意拆解调试"
      status={
        feature ? (
          <>
            {feature.customized ? '已自定义' : '默认'} · 模型 {feature.model || '自动'} ·
            temperature {feature.temperature} · max tokens {feature.maxTokens}
          </>
        ) : undefined
      }
      onRestore={restoreSaved}
      restoreDisabled={!feature}
    >
      {options.isError && (
        <Notice tone="error" title="配置加载失败">
          {errorText(options.error)}
        </Notice>
      )}
      {options.isLoading && <p className="text-meta text-ink-mute">加载中…</p>}

      {feature && (
        <>
          <div className="mt-3 grid gap-3 md:grid-cols-2 xl:grid-cols-4">
            <FormField label="功能" htmlFor="td-llm-feature">
              <Select
                id="td-llm-feature"
                block
                value={featureKey}
                onChange={(event) => changeFeature(event.target.value)}
                options={features.map((item) => ({
                  value: item.key,
                  label:
                    item.group && !item.label.startsWith(item.group)
                      ? item.group + ' · ' + item.label
                      : item.label,
                }))}
              />
            </FormField>
            <FormField label="模型" htmlFor="td-llm-model">
              <Select
                id="td-llm-model"
                block
                value={form.model}
                onChange={(event) => patchForm({ model: event.target.value })}
                options={modelOptions}
              />
            </FormField>
            <FormField label="备用模型（可选）" htmlFor="td-llm-fallback-model">
              <Select
                id="td-llm-fallback-model"
                block
                value={form.fallbackModel}
                onChange={(event) => patchForm({ fallbackModel: event.target.value })}
                options={fallbackOptions}
              />
              <p className="mt-1 text-micro text-ink-mute">
                主模型这一轮失败后再用备用模型试一轮；不选则不启用
              </p>
            </FormField>
            <FormField label="temperature" htmlFor="td-llm-temperature">
              <TextInput
                id="td-llm-temperature"
                type="number"
                min={0}
                max={2}
                step={0.1}
                value={form.temperature}
                onChange={(event) => patchForm({ temperature: event.target.value })}
              />
            </FormField>
            <FormField label="max tokens" htmlFor="td-llm-max-tokens">
              <TextInput
                id="td-llm-max-tokens"
                type="number"
                min={1}
                step={1}
                value={form.maxTokens}
                onChange={(event) => patchForm({ maxTokens: event.target.value })}
              />
            </FormField>
            {feature.key === 'visual' && (
              <FormField label="并发数（1–8）" htmlFor="td-llm-concurrency">
                <TextInput
                  id="td-llm-concurrency"
                  type="number"
                  min={1}
                  max={8}
                  step={1}
                  value={form.concurrency}
                  onChange={(event) => patchForm({ concurrency: event.target.value })}
                />
              </FormField>
            )}
          </div>
          {feature.description && (
            <p className="mt-1 text-micro text-ink-mute">
              {feature.description}
              {feature.requiresImage ? '（需要同时标记文本 + 图片能力的模型）' : ''}
              {feature.key === 'visual'
                ? ' · 并发数控制同时调用视觉模型的镜头数（默认 6，上限 8；越大越快，但更容易触发上游限流）'
                : ''}
            </p>
          )}

          <FormField label="System prompt" htmlFor="td-llm-system">
            <textarea
              id="td-llm-system"
              aria-label="System prompt"
              className={cn(TEXTAREA_CLASS, 'min-h-[100px]')}
              value={form.systemPrompt}
              onChange={(event) => patchForm({ systemPrompt: event.target.value })}
            />
          </FormField>

          <FormField label="用户指令模板" htmlFor="td-llm-user-template">
            <textarea
              id="td-llm-user-template"
              aria-label="用户指令模板"
              className={cn(TEXTAREA_CLASS, 'min-h-[220px]')}
              value={form.userPromptTemplate}
              onChange={(event) => patchForm({ userPromptTemplate: event.target.value })}
            />
            <p className="mt-1 text-micro text-ink-mute">
              用双大括号占位符注入数据，例如{' '}
              {(feature.placeholders ?? []).map((name, index) => (
                <span key={name}>
                  {index > 0 ? '、' : ''}
                  <code>{'{{' + name + '}}'}</code>
                </span>
              ))}
              {(feature.placeholders ?? []).length === 0 ? '（本功能无可用占位符）' : ''}
              ；未识别的占位符会在保存或运行前报错。
            </p>
          </FormField>

          <section
            className="mt-4 rounded-lg border border-line-soft bg-panel-soft p-3"
            aria-label="样例输入"
          >
            <h3 className="text-meta font-medium text-ink">样例输入</h3>

            {featureKey === 'translate' && (
              <FormField label="待翻译台词（一行一句）" htmlFor="td-lines">
                <textarea
                  id="td-lines"
                  className={cn(TEXTAREA_CLASS, 'min-h-[120px]')}
                  placeholder="每行一句，例如：This is a test."
                  value={linesText}
                  onChange={(event) => setLinesText(event.target.value)}
                />
              </FormField>
            )}

            {featureKey === 'visual' && (
              <>
                <div className="mt-2 grid gap-3 md:grid-cols-2 xl:grid-cols-3">
                  <FormField label="样例来源" htmlFor="td-visual-mode">
                    <Select
                      id="td-visual-mode"
                      block
                      value={visualMode}
                      onChange={(event) => setVisualMode(event.target.value)}
                      options={[
                        { value: 'report', label: '复用拆解报告的镜头' },
                        { value: 'manual', label: '手填 / 上传图片' },
                      ]}
                    />
                  </FormField>
                  {visualMode === 'report' ? (
                    <>
                      <FormField label="拆解报告" htmlFor="td-visual-report">
                        <Select
                          id="td-visual-report"
                          block
                          value={visualReportId}
                          onChange={(event) => {
                            setVisualReportId(event.target.value);
                            setVisualShotIndex('1');
                          }}
                          options={reportOptions}
                        />
                      </FormField>
                      <FormField label="镜头" htmlFor="td-visual-shot">
                        <Select
                          id="td-visual-shot"
                          block
                          value={visualShotIndex}
                          onChange={(event) => setVisualShotIndex(event.target.value)}
                          options={shotOptions}
                        />
                      </FormField>
                    </>
                  ) : (
                    <>
                      <FormField label="模板" htmlFor="td-visual-template">
                        <Select
                          id="td-visual-template"
                          block
                          value={visualTemplateId}
                          onChange={(event) => setVisualTemplateId(event.target.value)}
                          options={templateOptions}
                        />
                      </FormField>
                      <FormField label="镜头时长（秒）" htmlFor="td-visual-duration">
                        <TextInput
                          id="td-visual-duration"
                          type="number"
                          min={0.5}
                          step={0.5}
                          value={visualDuration}
                          onChange={(event) => setVisualDuration(event.target.value)}
                        />
                      </FormField>
                      <FormField label="关键帧图片" htmlFor="td-visual-image">
                        <input
                          id="td-visual-image"
                          aria-label="关键帧图片"
                          type="file"
                          accept="image/png,image/jpeg,image/webp"
                          className="text-micro text-ink-soft"
                          onChange={handleImageFile}
                        />
                      </FormField>
                    </>
                  )}
                </div>
                {visualMode === 'report' && shotQuery.isLoading && (
                  <p className="mt-1 text-micro text-ink-mute">加载报告镜头…</p>
                )}
                {visualMode === 'report' && shotQuery.isError && (
                  <p className="mt-1 text-micro text-danger-deep">
                    {errorText(shotQuery.error)}
                  </p>
                )}
                {visualImage && (
                  <p className="mt-1 text-micro text-ink-mute">
                    已选择图片（约 {Math.max(1, Math.round(visualImage.length / 1024))} KB）
                  </p>
                )}
                <FormField
                  label={
                    visualMode === 'report'
                      ? '台词（留空则用报告里该镜头的台词）'
                      : '台词'
                  }
                  htmlFor="td-visual-transcript"
                >
                  <textarea
                    id="td-visual-transcript"
                    className={cn(TEXTAREA_CLASS, 'min-h-[70px]')}
                    value={visualTranscript}
                    onChange={(event) => setVisualTranscript(event.target.value)}
                  />
                </FormField>
              </>
            )}

            {featureKey === 'macro' && (
              <>
                <div className="mt-2 grid gap-3 md:grid-cols-2 xl:grid-cols-3">
                  <FormField label="样例来源" htmlFor="td-macro-mode">
                    <Select
                      id="td-macro-mode"
                      block
                      value={macroMode}
                      onChange={(event) => setMacroMode(event.target.value)}
                      options={[
                        { value: 'report', label: '复用拆解报告' },
                        { value: 'manual', label: '手填逐镜头 JSON' },
                      ]}
                    />
                  </FormField>
                  {macroMode === 'report' ? (
                    <FormField label="拆解报告" htmlFor="td-macro-report">
                      <Select
                        id="td-macro-report"
                        block
                        value={macroReportId}
                        onChange={(event) => setMacroReportId(event.target.value)}
                        options={reportOptions}
                      />
                    </FormField>
                  ) : (
                    <>
                      <FormField label="模板" htmlFor="td-macro-template">
                        <Select
                          id="td-macro-template"
                          block
                          value={macroTemplateId}
                          onChange={(event) => setMacroTemplateId(event.target.value)}
                          options={templateOptions}
                        />
                      </FormField>
                      <FormField label="视频总时长（秒）" htmlFor="td-macro-duration">
                        <TextInput
                          id="td-macro-duration"
                          type="number"
                          min={1}
                          step={1}
                          value={macroDuration}
                          onChange={(event) => setMacroDuration(event.target.value)}
                        />
                      </FormField>
                    </>
                  )}
                </div>
                {macroMode === 'manual' && (
                  <FormField label="逐镜头结果 JSON（数组）" htmlFor="td-macro-shots">
                    <textarea
                      id="td-macro-shots"
                      className={cn(TEXTAREA_CLASS, 'min-h-[140px]')}
                      value={macroShotsJson}
                      onChange={(event) => setMacroShotsJson(event.target.value)}
                    />
                  </FormField>
                )}
              </>
            )}

            {featureKey === 'compare' && (
              <>
                <div className="mt-2 grid gap-3 md:grid-cols-2 xl:grid-cols-3">
                  <FormField label="样例来源" htmlFor="td-compare-mode">
                    <Select
                      id="td-compare-mode"
                      block
                      value={compareMode}
                      onChange={(event) => setCompareMode(event.target.value)}
                      options={[
                        { value: 'report', label: '复用两份拆解报告' },
                        { value: 'manual', label: '手填两份结果 JSON' },
                      ]}
                    />
                  </FormField>
                  {compareMode === 'report' ? (
                    <>
                      <FormField label="左侧报告（A）" htmlFor="td-compare-left">
                        <Select
                          id="td-compare-left"
                          block
                          value={compareLeftId}
                          onChange={(event) => setCompareLeftId(event.target.value)}
                          options={reportOptions}
                        />
                      </FormField>
                      <FormField label="右侧报告（B）" htmlFor="td-compare-right">
                        <Select
                          id="td-compare-right"
                          block
                          value={compareRightId}
                          onChange={(event) => setCompareRightId(event.target.value)}
                          options={reportOptions}
                        />
                      </FormField>
                    </>
                  ) : (
                    <>
                      <FormField label="左侧标题（A）" htmlFor="td-compare-left-title">
                        <TextInput
                          id="td-compare-left-title"
                          value={compareLeftTitle}
                          placeholder="视频 A"
                          onChange={(event) => setCompareLeftTitle(event.target.value)}
                        />
                      </FormField>
                      <FormField label="右侧标题（B）" htmlFor="td-compare-right-title">
                        <TextInput
                          id="td-compare-right-title"
                          value={compareRightTitle}
                          placeholder="视频 B"
                          onChange={(event) => setCompareRightTitle(event.target.value)}
                        />
                      </FormField>
                    </>
                  )}
                </div>
                {compareMode === 'manual' && (
                  <div className="mt-2 grid gap-3 md:grid-cols-2">
                    <FormField label="左侧拆解结果 JSON" htmlFor="td-compare-left-json">
                      <textarea
                        id="td-compare-left-json"
                        className={cn(TEXTAREA_CLASS, 'min-h-[140px]')}
                        value={compareLeftJson}
                        onChange={(event) => setCompareLeftJson(event.target.value)}
                      />
                    </FormField>
                    <FormField label="右侧拆解结果 JSON" htmlFor="td-compare-right-json">
                      <textarea
                        id="td-compare-right-json"
                        className={cn(TEXTAREA_CLASS, 'min-h-[140px]')}
                        value={compareRightJson}
                        onChange={(event) => setCompareRightJson(event.target.value)}
                      />
                    </FormField>
                  </div>
                )}
              </>
            )}

            {featureKey === 'insight' && (
              <>
                <div className="mt-2 grid gap-3 md:grid-cols-2 xl:grid-cols-3">
                  <FormField label="样例来源" htmlFor="td-insight-mode">
                    <Select
                      id="td-insight-mode"
                      block
                      value={insightMode}
                      onChange={(event) => setInsightMode(event.target.value)}
                      options={[
                        { value: 'reports', label: '勾选已完成的拆解报告' },
                        { value: 'manual', label: '手填统计与视频要点 JSON' },
                      ]}
                    />
                  </FormField>
                </div>
                {insightMode === 'reports' ? (
                  <div className="mt-2">
                    <p className="text-micro text-ink-mute">
                      最多勾选 {MAX_INSIGHT_REPORTS} 份报告
                    </p>
                    <ul className="mt-1 flex max-h-48 flex-col gap-1 overflow-y-auto rounded-md border border-line-soft bg-panel p-2">
                      {reports.map((report) => (
                        <li key={report.id}>
                          <label className="flex cursor-pointer items-center gap-2 text-meta text-ink-soft">
                            <input
                              type="checkbox"
                              className="h-3 w-3 accent-primary"
                              checked={insightReportIds.includes(report.id)}
                              onChange={() => toggleInsightReport(report.id)}
                            />
                            {(report.title || '未命名视频') +
                              ' · ' +
                              String(report.shots ?? 0) +
                              ' 镜头'}
                          </label>
                        </li>
                      ))}
                      {reports.length === 0 && (
                        <li className="text-micro text-ink-mute">还没有已完成的拆解报告</li>
                      )}
                    </ul>
                  </div>
                ) : (
                  <div className="mt-2 grid gap-3 md:grid-cols-2">
                    <FormField
                      label="统计 JSON（留空则按视频要点自动聚合）"
                      htmlFor="td-insight-stats"
                    >
                      <textarea
                        id="td-insight-stats"
                        className={cn(TEXTAREA_CLASS, 'min-h-[120px]')}
                        value={insightStatsJson}
                        onChange={(event) => setInsightStatsJson(event.target.value)}
                      />
                    </FormField>
                    <FormField
                      label="视频要点 JSON（数组，含 title / result）"
                      htmlFor="td-insight-videos"
                    >
                      <textarea
                        id="td-insight-videos"
                        className={cn(TEXTAREA_CLASS, 'min-h-[120px]')}
                        value={insightVideosJson}
                        onChange={(event) => setInsightVideosJson(event.target.value)}
                      />
                    </FormField>
                  </div>
                )}
              </>
            )}

            {featureKey === 'script' && (
              <>
                <div className="mt-2 grid gap-3 md:grid-cols-2 xl:grid-cols-3">
                  <FormField label="参考报告来源" htmlFor="td-script-mode">
                    <Select
                      id="td-script-mode"
                      block
                      value={scriptMode}
                      onChange={(event) => {
                        setScriptMode(event.target.value);
                        patchBrief({ shotIndices: [], durationSec: '15' });
                      }}
                      options={[
                        { value: 'report', label: '复用拆解报告' },
                        { value: 'manual', label: '手填拆解结果 JSON' },
                      ]}
                    />
                  </FormField>
                  {scriptMode === 'report' ? (
                    <FormField label="参考拆解报告" htmlFor="td-script-report">
                      <Select
                        id="td-script-report"
                        block
                        value={scriptReportId}
                        onChange={(event) => {
                          setScriptReportId(event.target.value);
                          patchBrief({ shotIndices: [], durationSec: '15' });
                        }}
                        options={reportOptions}
                      />
                    </FormField>
                  ) : (
                    <FormField label="参考视频标题" htmlFor="td-script-title">
                      <TextInput
                        id="td-script-title"
                        value={scriptItemTitle}
                        placeholder="参考视频"
                        onChange={(event) => setScriptItemTitle(event.target.value)}
                      />
                    </FormField>
                  )}
                </div>
                {scriptMode === 'manual' && (
                  <FormField label="拆解结果 JSON" htmlFor="td-script-result">
                    <textarea
                      id="td-script-result"
                      className={cn(TEXTAREA_CLASS, 'min-h-[120px]')}
                      value={scriptResultJson}
                      onChange={(event) => setScriptResultJson(event.target.value)}
                    />
                  </FormField>
                )}
                <BriefFields brief={brief} onChange={patchBrief} shots={scriptShots} />
              </>
            )}

            {featureKey === 'prompt' && (
              <>
                <div className="mt-2 grid gap-3 md:grid-cols-2 xl:grid-cols-3">
                  <FormField label="脚本来源" htmlFor="td-prompt-source">
                    <Select
                      id="td-prompt-source"
                      block
                      value={promptSource}
                      onChange={(event) => {
                        setPromptSource(event.target.value);
                        patchBrief({ shotIndices: [], durationSec: '15' });
                      }}
                      options={[
                        { value: 'script', label: '复用已有脚本草稿' },
                        { value: 'manual', label: '手填脚本 JSON' },
                      ]}
                    />
                  </FormField>
                  {promptSource === 'script' ? (
                    <FormField label="脚本草稿" htmlFor="td-prompt-script">
                      <Select
                        id="td-prompt-script"
                        block
                        value={promptScriptId}
                        onChange={(event) => setPromptScriptId(event.target.value)}
                        options={scriptOptions}
                      />
                    </FormField>
                  ) : (
                    <FormField label="参考报告来源" htmlFor="td-prompt-ref-mode">
                      <Select
                        id="td-prompt-ref-mode"
                        block
                        value={promptRefMode}
                        onChange={(event) => {
                          setPromptRefMode(event.target.value);
                          patchBrief({ shotIndices: [], durationSec: '15' });
                        }}
                        options={[
                          { value: 'report', label: '复用拆解报告' },
                          { value: 'manual', label: '手填拆解结果 JSON' },
                        ]}
                      />
                    </FormField>
                  )}
                </div>
                {promptSource === 'manual' && (
                  <>
                    {promptRefMode === 'report' ? (
                      <FormField label="参考拆解报告" htmlFor="td-prompt-report">
                        <Select
                          id="td-prompt-report"
                          block
                          value={promptReportId}
                          onChange={(event) => {
                            setPromptReportId(event.target.value);
                            patchBrief({ shotIndices: [], durationSec: '15' });
                          }}
                          options={reportOptions}
                        />
                      </FormField>
                    ) : (
                      <div className="mt-2 grid gap-3 md:grid-cols-2">
                        <FormField label="参考视频标题" htmlFor="td-prompt-title">
                          <TextInput
                            id="td-prompt-title"
                            value={promptItemTitle}
                            placeholder="参考视频"
                            onChange={(event) => setPromptItemTitle(event.target.value)}
                          />
                        </FormField>
                        <FormField label="拆解结果 JSON" htmlFor="td-prompt-result">
                          <textarea
                            id="td-prompt-result"
                            className={cn(TEXTAREA_CLASS, 'min-h-[100px]')}
                            value={promptResultJson}
                            onChange={(event) => setPromptResultJson(event.target.value)}
                          />
                        </FormField>
                      </div>
                    )}
                    <FormField label="脚本分镜 JSON" htmlFor="td-prompt-script-json">
                      <textarea
                        id="td-prompt-script-json"
                        className={cn(TEXTAREA_CLASS, 'min-h-[120px]')}
                        value={promptScriptJson}
                        onChange={(event) => setPromptScriptJson(event.target.value)}
                      />
                    </FormField>
                    <BriefFields brief={brief} onChange={patchBrief} shots={promptShots} />
                  </>
                )}
              </>
            )}
          </section>

          <div className="mt-3 flex flex-wrap items-center gap-2">
            <Button onClick={submit} disabled={run.isPending || save.isPending}>
              <Play size={14} /> {run.isPending ? '运行中…' : '运行调试（不创建任务）'}
            </Button>
            <Button variant="ghost" onClick={saveSettings} disabled={save.isPending || run.isPending}>
              <Save size={14} /> {save.isPending ? '保存中…' : '保存为生产配置'}
            </Button>
            <Button
              variant="ghost"
              onClick={restoreDefaults}
              title="把模型、提示词与参数填回代码默认值；保存为生产配置后才覆盖生产"
            >
              <RotateCcw size={14} /> 恢复默认
            </Button>
          </div>

          <section
            className="mt-4 rounded-lg border border-line-soft bg-panel-soft p-3"
            aria-label="占位符注入说明"
          >
            <h3 className="text-meta font-medium text-ink">占位符注入说明</h3>
            <p className="mt-1 text-micro text-ink-mute">
              模板里写双大括号占位符，运行时会替换成下面的数据；不写某个占位符，对应数据就不会传入。
            </p>
            <dl className="mt-2 flex flex-col gap-1.5">
              {(feature.placeholderDocs ?? []).map((doc) => (
                <div key={doc.name} className="flex flex-wrap gap-x-2 text-meta">
                  <dt className="shrink-0 font-mono text-micro text-ink-soft">
                    {'{{' + doc.name + '}}'}
                  </dt>
                  <dd className="min-w-0 text-ink-soft">{doc.description}</dd>
                </div>
              ))}
            </dl>
          </section>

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
          {run.data && <DebugResult result={run.data} />}
        </>
      )}
    </DebugPanelShell>
  );
}
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import type {
  MixcutCategoryOut,
  MixcutEstimateOut,
  MixcutFrameworkOut,
  MixcutOrderConfig,
  MixcutTagOut,
  MixcutVoiceoverStatusOut,
} from '@/shared/api/schema';
import {
  useCreateMixcutOrder,
  useEstimateMixcutOrder,
  useMixcutFolders,
  useMixcutFrameworks,
  useMixcutProducts,
  useSaveMixcutFramework,
} from '@app/entities/mixcut/api/mixcut.queries';
import { toast } from '@/shared/lib/toast';
import { Button, Chip, ConfirmDialog, Modal, Notice, Select, Switch } from '@/shared/ui';
import {
  asFrameworkConfig,
  asOrderConfig,
  defaultOrderConfig,
  normalizeDedupe,
} from '../model/defaults';
import { formatDurationRange } from '../model/duration';
import { describeMixcutError } from '../model/errors';
import { clampWholeNumber } from '../model/number';
import { voiceoverModeOf, voiceoverPoolSignature } from '../model/voiceover';
import { ReviewerSelect } from './ReviewerSelect';
import { SegmentEditor, type SegmentRangeRow } from './SegmentEditor';
import { MixcutLimitFields } from './MixcutLimitFields';
import { MixcutDedupeFields } from './MixcutDedupeFields';
import { useVoiceoverPreparation } from './useVoiceoverPreparation';
import { AsrAutoNotice } from './AsrAutoNotice';
import { FrameworkPicker } from './FrameworkPicker';
import { LibraryPicker } from '@/entities/library/ui/LibraryPicker';

/** “已修改”比较用：结构稳定序列化，字幕/配乐是工单资源，不参与框架覆盖判断。 */
function configSignature(config: MixcutOrderConfig): string {
  return JSON.stringify({
    schemaVersion: config.schemaVersion,
    segments: config.segments,
    limits: config.limits,
    settings: config.settings,
    dedupe: config.dedupe,
  });
}

export interface CustomOrderPreset {
  title: string;
  /** 复用旧工单时默认沿用原产品；换成别的产品要清空目录与手选例外 */
  productId: string;
  config: MixcutOrderConfig;
  cutCount: number;
  reviewerId: string;
  /**
   * 「同款再下单」的来源工单：产品没改时才发给后端。
   * 归档产品只能靠它新建（后端会校验来源可读且同产品）。
   */
  reuseOrderId?: string;
}

export function CustomOrderPanel({
  categories,
  tags,
  frameworks = [],
  preset,
  onManageFrameworks,
}: {
  categories: MixcutCategoryOut[];
  tags: MixcutTagOut[];
  frameworks?: MixcutFrameworkOut[];
  preset?: CustomOrderPreset;
  onManageFrameworks?: () => void;
}) {
  const initialConfigRef = useRef<MixcutOrderConfig>(
    preset
      ? { ...preset.config, dedupe: normalizeDedupe(preset.config.dedupe) }
      : defaultOrderConfig(categories),
  );
  const [title, setTitle] = useState(preset?.title ?? '');
  const [productId, setProductId] = useState(preset?.productId ?? '');
  const [config, setConfig] = useState<MixcutOrderConfig>(initialConfigRef.current);
  const [baselineConfig, setBaselineConfig] = useState<MixcutOrderConfig>(
    initialConfigRef.current,
  );
  const [cutCount, setCutCount] = useState(preset?.cutCount ?? 1);
  const [reviewerId, setReviewerId] = useState(preset?.reviewerId ?? '');
  const [templateId, setTemplateId] = useState('');
  const [confirmApplyId, setConfirmApplyId] = useState<string | null>(null);
  const [saveOpen, setSaveOpen] = useState(false);
  const [frameworkName, setFrameworkName] = useState('');
  // 「开始生成」自动准备的状态机：preparing → estimating → submitting → idle。
  const [autoPhase, setAutoPhase] = useState<
    'idle' | 'preparing' | 'estimating' | 'submitting'
  >('idle');
  const [asrCancelled, setAsrCancelled] = useState(false);
  const autoPhaseRef = useRef(autoPhase);
  const autoRunIdRef = useRef(0);
  const autoSnapshotRef = useRef<{
    runId: number;
    productId: string;
    config: MixcutOrderConfig;
    cutCount: number;
  } | null>(null);
  // 带上归档产品只为「同款再下单」：归档产品新建会被后端拒绝，但复用要先显示它
  const products = useMixcutProducts({ includeArchived: true });
  const folders = useMixcutFolders(productId, { enabled: !!productId });
  // 与页面同一个 query key：React Query 去重，不会多打一次网络；这里拿状态做
  // 加载/失败/真空三态，页面不必为框架列表的失败态额外传 props。
  const frameworkQuery = useMixcutFrameworks();
  const estimate = useEstimateMixcutOrder();
  const { mutate: estimateOrder } = estimate;
  const create = useCreateMixcutOrder();
  const saveFramework = useSaveMixcutFramework();
  const navigate = useNavigate();

  // 新建只能用未归档产品；只有「同款再下单」的来源产品可以在下拉里保留（显示为已归档），
  // 否则复用预填时下拉选不中来源产品，用户会以为产品丢了。
  const productOptions = useMemo(
    () =>
      (products.data ?? []).filter(
        (product) => !product.archived || product.id === preset?.productId,
      ),
    [products.data, preset?.productId],
  );
  const frameworkItems = frameworkQuery.data ?? frameworks;

  // 先选产品再谈范围：**只有一个**产品时直接选中，省一次点击；多产品时首屏
  // 保持「请选择产品」——产品是段池硬边界，替用户默认绑一个会悄悄换掉候选池。
  useEffect(() => {
    if (productId || productOptions.length !== 1) return;
    setProductId(productOptions[0].id);
  }, [productId, productOptions]);

  useEffect(() => {
    if (!productId) return;
    estimateOrder({ productId, config, cutCount });
  }, [productId, config, cutCount, estimateOrder]);

  const categoryName = useMemo(
    () => new Map(categories.map((category) => [category.id, category.name])),
    [categories],
  );
  const maxCuts = estimate.data?.maxCuts ?? 0;
  // 预估失败时 estimate.data 还是上一次成功的结果 —— 不能拿它放行提交
  const canSubmit =
    !!productId && !!estimate.data && !estimate.isError && maxCuts >= cutCount;
  const voiceoverMode = voiceoverModeOf(config);
  const subtitleAuto = config.subtitle?.mode === 'auto';
  // 口播或自动字幕需要语音转写；estimate 还没回来（voiceover 为 null）同样按未就绪处理。
  const asrNeeded = voiceoverMode !== 'off' || subtitleAuto;
  const voiceoverNeedsPrepare =
    asrNeeded &&
    !!estimate.data &&
    !estimate.isError &&
    estimate.data.voiceover?.ready !== true;
  // 「开始生成」比「存草稿」多放行一种情况：口播/自动字幕未就绪但可自动准备。
  const canStartGeneration =
    !!productId &&
    !!estimate.data &&
    !estimate.isError &&
    (maxCuts >= cutCount || voiceoverNeedsPrepare);
  // 自动流程在回调里要判断「配置是否还是点击时那份」；对象引用比深比较更严格。
  const latestRef = useRef({ productId, config, cutCount });
  latestRef.current = { productId, config, cutCount };
  // 与 EditDraftModal 同一口径：预估条数不足以覆盖「要出的条数」时，
  // 禁用的按钮必须说明原因，而不是只把两个数字散落在摘要里。
  // 后端若因重合率限制回传了 shortage.reason，要把它带出来 —— 只说
  // 「最多可出 N 条」会让用户以为是素材不够。
  const shortageReason = estimate.isError
    ? ''
    : (estimate.data?.shortages
        ?.map((shortage) => shortage.reason?.trim())
        .find(Boolean) ?? '');
  const blockedBase =
    productId && estimate.data && !estimate.isError && maxCuts < cutCount
      ? `当前范围最多可出 ${maxCuts} 条，少于要出的 ${cutCount} 条`
      : '';
  const estimateBlockedReason = blockedBase
    ? shortageReason
      ? `${shortageReason}（${blockedBase}）`
      : blockedBase
    : '';
  // 预估失败时 estimate.data 可能还是上一次成功的结果 —— 拿旧数字继续显示，
  // 用户会以为这些数字是这次的。失败就让它们消失。
  const estimateFailed = estimate.isError;
  const poolCounts = useMemo(() => {
    const counts: Record<string, number> = {};
    for (const segment of estimate.data?.segments ?? []) {
      counts[segment.segmentKey] = segment.candidateCount;
    }
    return estimate.data && !estimateFailed ? counts : undefined;
  }, [estimate.data, estimateFailed]);
  // 片段是完整原片（ADR-0001）：每段抽到哪条就多长，只能给时长区间
  const poolDurations = useMemo(() => {
    const durations: Record<string, { min: number | null; max: number | null }> = {};
    for (const segment of estimate.data?.segments ?? []) {
      durations[segment.segmentKey] = {
        min: segment.minDurationSec ?? null,
        max: segment.maxDurationSec ?? null,
      };
    }
    return estimate.data && !estimateFailed ? durations : undefined;
  }, [estimate.data, estimateFailed]);
  // 失败时的缺口行也是上一次的结果 —— 失败就别显示它
  const shortSegments = (estimate.isError ? [] : (estimate.data?.segments ?? [])).filter(
    (segment) => (segment.shortage ?? 0) > 0,
  );
  // 输入上界只能用**运维全局**上限（`globalCutMaxDurationSec`）。估算同时回传
  // 生效值 `cutMaxDurationSec = min(本单 override, 全局)`，但拿它当上界会形成
  // 单向棘轮——先填 60 后上界变 60，再也填不到 80。
  const globalCutMaxDurationSec = estimateFailed
    ? null
    : (estimate.data?.globalCutMaxDurationSec ?? null);
  // 时长说不准就不加这半句 —— 留一个悬空的「；成片」比不写更糟
  const range = estimate.data
    ? formatDurationRange(
        estimate.data.minDurationSec,
        estimate.data.maxDurationSec,
      )
    : '';
  const totalDuration = range ? `；成片${range}` : '';
  const summary = !productId
    ? '先选一个产品，再为每段圈范围。'
    : estimate.isPending
      ? '正在预估能出几条…'
      : estimate.isError
        ? '预估失败，请调整范围'
        : `按 ${config.segments
            .map((segment) => categoryName.get(segment.categoryId) ?? '未分类')
            .join(' → ')} 拼，每段挑一块；预计最多可出 ${maxCuts} 条${totalDuration}。`;

  const selectedFramework =
    frameworkItems.find((framework) => framework.id === templateId) ?? null;
  const isDirty = configSignature(config) !== configSignature(baselineConfig);
  const isModified = !!templateId && isDirty;

  const applyFrameworkNow = (id: string) => {
    const framework = frameworkItems.find((item) => item.id === id);
    if (!framework) return;
    // 字幕/配乐是工单资源，不在框架配方里；套框架必须保留已选媒体。
    const next = {
      ...asOrderConfig(framework.config),
      subtitle: config.subtitle,
      music: config.music,
    };
    setTemplateId(id);
    setConfig(next);
    setBaselineConfig(next);
  };

  const requestApplyFramework = (id: string) => {
    const framework = frameworkItems.find((item) => item.id === id);
    if (!framework) return;
    const next = {
      ...asOrderConfig(framework.config),
      subtitle: config.subtitle,
      music: config.music,
    };
    if (isDirty && configSignature(next) !== configSignature(config)) {
      setConfirmApplyId(id);
      return;
    }
    applyFrameworkNow(id);
  };

  const confirmApplyFramework = () => {
    if (confirmApplyId) applyFrameworkNow(confirmApplyId);
    setConfirmApplyId(null);
  };

  const clearFramework = () => {
    // 只解除来源关联，保留当前字段；把当前 config 记为新的自定义基线。
    setTemplateId('');
    setBaselineConfig(config);
  };

  const changeProduct = (nextId: string) => {
    setProductId(nextId);
    // 换了产品，旧产品的目录与手选例外都不再合法：清空它们；类别/标签是配方，保留。
    // 本来就没有范围/手选时保持原对象，避免把「只选了产品」误算成配置已修改。
    setConfig((current) => {
      const hasScope = current.segments.some(
        (segment) =>
          (segment.folderIds?.length ?? 0) > 0 ||
          (segment.includeAssetIds?.length ?? 0) > 0 ||
          (segment.excludeAssetIds?.length ?? 0) > 0,
      );
      if (!hasScope) return current;
      return {
        ...current,
        segments: current.segments.map((segment) => ({
          ...segment,
          folderIds: [],
          includeAssetIds: [],
          excludeAssetIds: [],
        })),
      };
    });
    // 框架不绑产品；保留当前来源，让“已修改”能反映这次范围变化。
  };

  const updateSegments = (rows: SegmentRangeRow[]) => {
    setConfig((current) => ({
      ...current,
      segments: rows.map((row) => ({
        key: row.key,
        categoryId: row.categoryId,
        tagIds: row.tagIds,
        ...(row.clipDurationSec == null
          ? {}
          : { clipDurationSec: row.clipDurationSec }),
        ...(row.speed == null || row.speed === 1 ? {} : { speed: row.speed }),
        ...(row.volume == null || row.volume === 1 ? {} : { volume: row.volume }),
        ...(row.transition && row.transition !== 'none'
          ? { transition: row.transition }
          : {}),
        ...(row.visualRequirement ? { visualRequirement: row.visualRequirement } : {}),
        folderIds: row.folderIds ?? [],
        includeAssetIds: row.includeAssetIds ?? [],
        excludeAssetIds: row.excludeAssetIds ?? [],
      })),
    }));
    // 编辑段只产生“已修改”，不清除当前框架来源。
  };

  // 只在产品没改时承认「这是同一张工单的复用」：换了产品就是新范围
  const reuseOrderId =
    preset?.reuseOrderId && productId === preset.productId
      ? preset.reuseOrderId
      : undefined;

  const updateAutoPhase = useCallback(
    (phase: 'idle' | 'preparing' | 'estimating' | 'submitting') => {
      autoPhaseRef.current = phase;
      setAutoPhase(phase);
    },
    [],
  );

  const cancelAutoRun = useCallback(() => {
    autoRunIdRef.current += 1;
    autoSnapshotRef.current = null;
    updateAutoPhase('idle');
  }, [updateAutoPhase]);

  const runCreate = (
    submit: boolean,
    data: MixcutEstimateOut | null | undefined = estimate.data,
  ) => {
    if (!data || !productId || create.isPending) return;
    create.mutate(
      {
        title: title.trim() || undefined,
        productId,
        config,
        cutCount,
        previewSeed: data.previewSeed,
        reviewerId: reviewerId || undefined,
        submit,
        reuseOrderId,
      },
      {
        onSuccess: (order) => {
          updateAutoPhase('idle');
          toast(submit ? '工单已提交生成' : '草稿已保存');
          navigate(submit ? `/mixcut/tasks?order=${order.id}` : '/mixcut/tasks');
        },
        onError: (error) => {
          updateAutoPhase('idle');
          toast(describeMixcutError(error));
        },
      },
    );
  };

  const retryEstimate = () => {
    if (!productId) return;
    estimateOrder({ productId, config, cutCount });
  };

  const handleVoiceoverReady = () => {
    if (autoPhaseRef.current !== 'preparing') {
      retryEstimate();
      return;
    }
    const snapshot = autoSnapshotRef.current;
    const current = latestRef.current;
    if (
      !snapshot ||
      snapshot.productId !== current.productId ||
      snapshot.config !== current.config ||
      snapshot.cutCount !== current.cutCount
    ) {
      cancelAutoRun();
      return;
    }
    updateAutoPhase('estimating');
    estimateOrder(
      {
        productId: snapshot.productId,
        config: snapshot.config,
        cutCount: snapshot.cutCount,
      },
      {
        onSuccess: (fresh) => {
          if (
            autoRunIdRef.current !== snapshot.runId ||
            autoPhaseRef.current !== 'estimating'
          ) {
            return;
          }
          const latest = latestRef.current;
          if (
            latest.productId !== snapshot.productId ||
            latest.config !== snapshot.config ||
            latest.cutCount !== snapshot.cutCount
          ) {
            cancelAutoRun();
            return;
          }
          if (fresh.maxCuts >= snapshot.cutCount && fresh.voiceover?.ready !== false) {
            updateAutoPhase('submitting');
            runCreate(true, fresh);
          } else {
            updateAutoPhase('idle');
          }
        },
        onError: () => {
          if (autoRunIdRef.current !== snapshot.runId) return;
          cancelAutoRun();
        },
      },
    );
  };

  const handleVoiceoverStatus = (data: MixcutVoiceoverStatusOut) => {
    if (autoPhaseRef.current !== 'preparing') return;
    const active = (data.pending ?? 0) + (data.running ?? 0) > 0;
    if (active || data.ready === true) return;
    // 没有在途任务又不 ready：失败/空池。停止自动流程，重试由用户显式点「重试失败」。
    cancelAutoRun();
  };

  const preparation = useVoiceoverPreparation({
    productId: productId || undefined,
    frameworkId: templateId || undefined,
    config,
    onReady: handleVoiceoverReady,
    onStatus: handleVoiceoverStatus,
    onError: () => {
      if (autoPhaseRef.current === 'preparing') cancelAutoRun();
    },
  });
  const {
    cancel: cancelPreparation,
    run: runPreparation,
    polling: preparationPolling,
    pending: preparationPending,
    status: preparationStatus,
    error: preparationError,
  } = preparation;
  const poolSignature = voiceoverPoolSignature(
    productId || undefined,
    templateId || null,
    config,
  );
  const autoPreparedSigRef = useRef<string | null>(null);

  // 任何产品/框架/配置/条数变化都让点击时的快照失效；段池变化由 hook 自己重置。
  useEffect(() => {
    cancelAutoRun();
  }, [productId, templateId, config, cutCount, cancelAutoRun]);

  useEffect(() => {
    if (!asrNeeded) cancelPreparation();
  }, [asrNeeded, cancelPreparation]);

  // 未就绪自动触发转写：同一池签名只自动触发一次（失败后不自动重试，需显式点重试）。
  useEffect(() => {
    if (!asrNeeded || !productId || !estimate.data || estimate.isError) return;
    if (estimate.data.voiceover?.ready === true) return;
    if (preparationPolling || preparationPending) return;
    if (autoPreparedSigRef.current === poolSignature) return;
    autoPreparedSigRef.current = poolSignature;
    setAsrCancelled(false);
    runPreparation(false);
  }, [
    asrNeeded,
    productId,
    estimate.data,
    estimate.isError,
    poolSignature,
    preparationPolling,
    preparationPending,
    runPreparation,
  ]);

  const startGeneration = () => {
    if (!canStartGeneration || create.isPending || autoPhaseRef.current !== 'idle') {
      return;
    }
    if (!voiceoverNeedsPrepare) {
      runCreate(true);
      return;
    }
    const runId = autoRunIdRef.current + 1;
    autoRunIdRef.current = runId;
    autoSnapshotRef.current = { runId, productId, config, cutCount };
    autoPreparedSigRef.current = poolSignature;
    setAsrCancelled(false);
    updateAutoPhase('preparing');
    preparation.run(false);
  };

  const autoStatusText =
    autoPhase === 'estimating'
      ? '正在准备中，请稍候…'
      : autoPhase === 'submitting'
        ? '正在提交…'
        : '';
  const asrFailed =
    preparationError !== '' || (preparationStatus?.failed ?? 0) > 0;
  const showAsrNotice =
    asrNeeded &&
    !!productId &&
    !asrCancelled &&
    (asrFailed ||
      (!!estimate.data &&
        !estimate.isError &&
        estimate.data.voiceover?.ready !== true &&
        preparationStatus?.ready !== true &&
        autoPhase !== 'estimating' &&
        autoPhase !== 'submitting'));

  return (
    <div className="flex flex-col gap-4">
      {products.isError && (
        <Notice tone="error" title="产品加载失败">
          {products.error instanceof Error ? products.error.message : '请稍后重试。'}
          <div className="mt-2">
            <Button size="sm" onClick={() => void products.refetch()}>
              重试
            </Button>
          </div>
        </Notice>
      )}
      {!products.isLoading && !products.isError && productOptions.length === 0 && (
        <Notice tone="warning" title="还没有产品">
          去素材库建一个产品，把素材归档进去，再回来选它下单。产品是工单的硬边界。
        </Notice>
      )}

      <section className="flex flex-col gap-3 rounded-panel border border-line bg-panel p-4">
        <div className="flex flex-wrap items-center gap-2 text-xs text-ink-soft">
          <span className="w-16 shrink-0">产品</span>
          <Select
            aria-label="工单产品"
            aria-describedby="mixcut-order-product-hint"
            block={false}
            className="min-w-56"
            value={productId}
            disabled={products.isLoading || productOptions.length === 0}
            options={[
              { value: '', label: products.isLoading ? '正在读取产品…' : '请选择产品' },
              ...productOptions.map((product) => ({
                value: product.id,
                label: product.archived ? `${product.name}（已归档）` : product.name,
              })),
            ]}
            onChange={(event) => changeProduct(event.target.value)}
          />
          <span id="mixcut-order-product-hint" className="text-meta text-ink-mute">
            一张工单只混一个产品的素材；框架不绑产品，可以换产品复用
          </span>
        </div>

        <div className="flex flex-wrap items-center gap-2 text-xs text-ink-soft">
          <span className="w-16 shrink-0 font-semibold text-ink">框架模板</span>
          <span data-testid="framework-current" className="min-w-0 truncate font-semibold text-ink">
            当前框架：
            {templateId
              ? selectedFramework?.name ?? '原框架已不可用'
              : '自定义配置'}
          </span>
          {isModified && <Chip tone="warn">已修改</Chip>}
          {templateId && (
            <Button size="sm" variant="ghost" onClick={clearFramework}>
              清除框架
            </Button>
          )}
          <Button size="sm" onClick={() => setSaveOpen(true)}>
            保存为框架
          </Button>
          <span className="text-meta text-ink-mute">应用后可自由编辑</span>
        </div>

        {/* 入口槽固定高度：框架卡片始终可见；不选框架就是自定义配置。 */}
        <div data-testid="framework-entry-slot" className="h-64 shrink-0 sm:h-72">
          <FrameworkPicker
            frameworks={frameworkItems}
            categoryName={categoryName}
            activeId={templateId}
            variant="inline"
            isLoading={frameworkQuery.isLoading}
            isError={frameworkQuery.isError}
            error={frameworkQuery.error}
            onApply={requestApplyFramework}
            onRetry={() => void frameworkQuery.refetch()}
            onManage={onManageFrameworks}
          />
        </div>

        <label className="flex flex-wrap items-center gap-2 text-xs text-ink-soft">
          <span className="w-16 shrink-0">工单名</span>
          <input
            value={title}
            maxLength={120}
            placeholder="不填则按日期命名"
            onChange={(event) => setTitle(event.target.value)}
            className="h-8 min-w-48 flex-1 rounded-md border border-line bg-panel px-2 text-xs outline-none"
          />
          <span className="text-meta text-ink-mute">不填按日期命名</span>
        </label>
      </section>

      <section className="flex flex-col gap-3 rounded-panel border border-line bg-panel p-4">
        {productId && folders.isError && (
          <Notice tone="error" title="目录加载失败">
            {folders.error instanceof Error ? folders.error.message : '请稍后重试。'}
            <div className="mt-2">
              <Button size="sm" onClick={() => void folders.refetch()}>
                重试
              </Button>
            </div>
          </Notice>
        )}
        {productId && folders.isLoading && (
          <p className="text-meta text-ink-mute">目录加载中…</p>
        )}
        <SegmentEditor
          segments={config.segments}
          categories={categories}
          tags={tags}
          // 没选产品就没有「本产品的目录」；有缓存就继续传（refetch 失败不清空），
          // 只有真的没有数据时才传 undefined —— 传 [] 会渲染成「还没有目录」的假空态。
          folders={productId ? folders.data : undefined}
          productId={productId || undefined}
          poolCounts={poolCounts}
          poolDurations={poolDurations}
          onChange={updateSegments}
        />
      </section>

      <section className="flex flex-col gap-3 rounded-panel border border-line bg-panel p-4">
        <MixcutDedupeFields
          dedupe={config.dedupe}
          assetMaxUsesPerOrder={config.limits?.assetMaxUsesPerOrder ?? 0}
          context="order"
          onChange={(dedupe) => setConfig((current) => ({ ...current, dedupe }))}
        />

        <OrderMediaFields
          config={config}
          onChange={(patch) => setConfig((current) => ({ ...current, ...patch }))}
        />

        <div className="flex flex-wrap items-center gap-x-6 gap-y-2 text-xs">
          <label className="flex items-center gap-2 text-ink-soft">
            <span className="w-16 shrink-0">条数</span>
            <input
              type="number"
              min={1}
              max={50}
              aria-label="出几条成片"
              value={cutCount}
              onChange={(event) =>
                setCutCount(clampWholeNumber(event.target.value, 1, 50))
              }
              className="h-8 w-20 rounded-md border border-line bg-panel px-2 text-xs outline-none"
            />
            <span className="text-ink-mute">条</span>
          </label>
        </div>

        <MixcutLimitFields
          limits={config.limits}
          globalCutMaxDurationSec={globalCutMaxDurationSec}
          onChange={(limits) => setConfig((current) => ({ ...current, limits }))}
        />

        <div className="flex flex-wrap items-center gap-2 text-xs">
          <span className="w-16 shrink-0 text-ink-soft">审片人</span>
          <ReviewerSelect inline value={reviewerId} onChange={setReviewerId} />
        </div>
      </section>

      <div className="flex flex-col gap-2 rounded-panel border border-line bg-panel-soft px-4 py-3">
        <p className="min-h-9 text-xs text-ink-soft sm:min-h-0">{summary}</p>
        <p className="text-meta text-ink-mute">预估仅供参考，以提交时素材为准</p>
        <div className="flex flex-wrap items-center justify-end gap-2">
          <Button
            size="sm"
            loading={estimate.isPending}
            disabled={!productId}
            onClick={() => estimateOrder({ productId, config, cutCount })}
          >
            先看看能出几条
          </Button>
          <Button
            size="sm"
            disabled={!canSubmit || create.isPending}
            title={estimateBlockedReason || undefined}
            onClick={() => {
              // 准备中保存草稿：先取消自动流程，避免 ready 后自动提交劫持。
              cancelAutoRun();
              preparation.cancel();
              setAsrCancelled(true);
              runCreate(false);
            }}
          >
            存草稿
          </Button>
          <Button
            variant="primary"
            loading={create.isPending || autoPhase === 'submitting'}
            disabled={!canStartGeneration || create.isPending || autoPhase !== 'idle'}
            title={estimateBlockedReason || undefined}
            onClick={startGeneration}
          >
            开始生成
          </Button>
        </div>
        {/* 固定高度状态行：自动准备/提交的提示出现或消失都不推动按钮行。 */}
        <div className="min-h-5 text-meta text-ink-mute">
          {autoStatusText ? <p role="status">{autoStatusText}</p> : null}
          {showAsrNotice && (
            <AsrAutoNotice
              status={preparationStatus}
              error={preparationError}
              onRetry={(retryFailed) => {
                autoPreparedSigRef.current = poolSignature;
                setAsrCancelled(false);
                runPreparation(retryFailed);
              }}
            />
          )}
        </div>
        {/* 条件反馈放在按钮之后：按钮的位置只由 summary/提示决定，预估三态切换不推动按钮行。 */}
        {estimateBlockedReason && (
          <p className="text-meta text-danger">{estimateBlockedReason}</p>
        )}
        {estimate.isError && (
          <p className="text-meta text-danger">{describeMixcutError(estimate.error)}</p>
        )}
        {shortSegments.length > 0 && (
          <p className="text-meta text-warn-deep">
            {shortSegments
              .map(
                (segment) =>
                  `${segment.segmentKey} 段差 ${segment.shortage} 条（候选 ${segment.candidateCount}）`,
              )
              .join('；')}
          </p>
        )}
      </div>

      <ConfirmDialog
        open={!!confirmApplyId}
        title="应用框架会覆盖当前配置？"
        description="会覆盖段落、上限、视觉扰动、口播；字幕/配乐、产品、标题、条数、审片人保留；目录与手选例外会清空。"
        confirmLabel="应用"
        cancelLabel="取消"
        onCancel={() => setConfirmApplyId(null)}
        onConfirm={confirmApplyFramework}
      />

      <Modal open={saveOpen} onClose={() => setSaveOpen(false)} title="保存为框架" width={420}>
        <div className="flex flex-col gap-3 p-4.5">
          <p className="text-meta text-ink-mute">
            框架只保存段、类别、标签、上限、视觉扰动与口播；产品、目录和手选例外属于这张工单，不会存进框架。
          </p>
          <input
            value={frameworkName}
            maxLength={80}
            placeholder="框架名称"
            onChange={(event) => setFrameworkName(event.target.value)}
            className="h-8 rounded-md border border-line bg-panel px-2 text-xs outline-none"
          />
          <div className="flex justify-end gap-2">
            <Button onClick={() => setSaveOpen(false)}>取消</Button>
            <Button
              variant="primary"
              loading={saveFramework.create.isPending}
              disabled={!frameworkName.trim()}
              onClick={() =>
                saveFramework.create.mutate(
                  { name: frameworkName.trim(), config: asFrameworkConfig(config) },
                  {
                    onSuccess: () => {
                      toast('框架已保存');
                      setSaveOpen(false);
                      setFrameworkName('');
                    },
                    onError: (error) => toast(describeMixcutError(error)),
                  },
                )
              }
            >
              保存
            </Button>
          </div>
        </div>
      </Modal>
    </div>
  );
}

/**
 * 工单媒体（字幕开关 / 配乐 / 配乐音量，ADR-0006 / ADR-0016）。
 *
 * 字幕默认关；打开即 `{mode:'auto'}` 自动字幕（素材语音转写，渲染时生成 SRT），
 * 关闭写 `subtitle: null`。旧工单的人工字幕（`mode` 缺省 manual）保留展示与移除，
 * 不再提供人工上传入口。配乐引用素材库音频，循环裁剪后与原声混音。框架配方不携带这两项。
 */
export function OrderMediaFields({
  config,
  onChange,
}: {
  config: MixcutOrderConfig;
  onChange: (patch: Partial<MixcutOrderConfig>) => void;
}) {
  const [pickerOpen, setPickerOpen] = useState(false);
  const subtitle = config.subtitle ?? null;
  const subtitleMode = subtitle ? (subtitle.mode ?? 'manual') : 'off';
  const legacyManual = subtitleMode === 'manual';
  const music = config.music ?? null;

  return (
    <div className="flex flex-col gap-2 rounded-md border border-line-soft bg-panel-soft px-3 py-2 text-xs">
      <div className="flex flex-wrap items-center gap-2">
        <span className="w-16 shrink-0 text-ink-soft">字幕</span>
        {legacyManual && subtitle ? (
          <span className="flex items-center gap-1.5 text-meta text-ink-mute">
            <span className="max-w-60 truncate" title={subtitle.name}>
              {`已有人工字幕：${subtitle.name || '字幕文件'}（${(subtitle.format ?? 'srt').toUpperCase()}，${(subtitle.content ?? '').length} 字符）`}
            </span>
            <Button size="sm" variant="ghost" onClick={() => onChange({ subtitle: null })}>
              移除字幕
            </Button>
          </span>
        ) : (
          <Switch
            checked={subtitleMode === 'auto'}
            onChange={(checked) =>
              onChange({ subtitle: checked ? { mode: 'auto' } : null })
            }
          >
            自动字幕（语音识别）
          </Switch>
        )}
      </div>
      <p className="text-meta text-ink-mute">
        {legacyManual
          ? '旧工单的人工字幕保留原样烧录；移除后可改为自动字幕。'
          : subtitleMode === 'auto'
            ? '从素材音频识别语音并烧录；系统会自动转写语音，只从已转写素材出片。无音轨/静音段不出字幕。'
            : '字幕默认关闭；打开后自动识别素材语音并烧录。'}
      </p>

      <div className="flex flex-wrap items-center gap-2">
        <span className="w-16 shrink-0 text-ink-soft">配乐</span>
        <Button size="sm" onClick={() => setPickerOpen(true)}>
          选择配乐
        </Button>
        {music ? (
          <span className="flex items-center gap-1.5 text-meta text-ink-mute">
            <span className="max-w-40 truncate" title={music.name}>
              {music.name || music.assetId}
            </span>
            <Button size="sm" variant="ghost" onClick={() => onChange({ music: null })}>
              移除配乐
            </Button>
          </span>
        ) : (
          <span className="text-meta text-ink-mute">未选择（只支持音频素材）</span>
        )}
        <label className="flex items-center gap-1.5 text-meta text-ink-mute">
          <span>配乐音量</span>
          <input
            type="number"
            min={0}
            max={100}
            step={1}
            aria-label="配乐音量（%）"
            disabled={!music}
            value={Math.round((music?.volume ?? 0.3) * 100)}
            onChange={(event) => {
              if (!music) return;
              const percent = Number(event.target.value);
              const volume = Number.isFinite(percent)
                ? Math.min(100, Math.max(0, Math.round(percent))) / 100
                : 0.3;
              onChange({ music: { ...music, volume } });
            }}
            className="h-7 w-14 rounded-md border border-line bg-panel px-1.5 text-xs outline-none focus-ring disabled:opacity-60"
          />
          <span>%</span>
        </label>
      </div>

      <LibraryPicker
        open={pickerOpen}
        title="选择配乐"
        multiple={false}
        kinds={['audio']}
        value={music ? [music.assetId] : []}
        onClose={() => setPickerOpen(false)}
        onConfirm={(assets) => {
          const picked = assets[0];
          if (picked) {
            onChange({
              music: {
                assetId: picked.id,
                name: picked.name,
                volume: music?.volume ?? 0.3,
              },
            });
          }
          setPickerOpen(false);
        }}
      />
    </div>
  );
}

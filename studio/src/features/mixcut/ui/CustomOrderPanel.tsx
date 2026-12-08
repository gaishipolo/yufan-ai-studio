import { useEffect, useMemo, useState, type ReactNode } from 'react';
import { useNavigate } from 'react-router-dom';
import type {
  MixcutCategoryOut,
  MixcutFrameworkOut,
  MixcutOrderConfig,
  MixcutTagOut,
} from '@/shared/api/schema';
import {
  useCreateMixcutOrder,
  useEstimateMixcutOrder,
  useMixcutFolders,
  useMixcutFrameworks,
  useMixcutProducts,
  useSaveMixcutFramework,
} from '@/entities/mixcut/api/mixcut.queries';
import { toast } from '@/shared/lib/toast';
import { cn } from '@/shared/lib/cn';
import { formatDateTime } from '@/shared/lib/format';
import { Button, Chip, Modal, Notice, Segmented, Select } from '@/shared/ui';
import {
  asFrameworkConfig,
  asOrderConfig,
  defaultOrderConfig,
} from '../model/defaults';
import { formatDurationRange } from '../model/duration';
import { describeMixcutError } from '../model/errors';
import { clampWholeNumber } from '../model/number';
import { ReviewerSelect } from './ReviewerSelect';
import { SegmentEditor, type SegmentRangeRow } from './SegmentEditor';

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
  const [title, setTitle] = useState(preset?.title ?? '');
  const [productId, setProductId] = useState(preset?.productId ?? '');
  const [config, setConfig] = useState<MixcutOrderConfig>(
    () => preset?.config ?? defaultOrderConfig(categories),
  );
  const [cutCount, setCutCount] = useState(preset?.cutCount ?? 1);
  const [reviewerId, setReviewerId] = useState(preset?.reviewerId ?? '');
  const [templateId, setTemplateId] = useState('');
  const [frameworkOpen, setFrameworkOpen] = useState(false);
  const [saveOpen, setSaveOpen] = useState(false);
  const [frameworkName, setFrameworkName] = useState('');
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
  const cutMaxInputMax =
    globalCutMaxDurationSec === null
      ? null
      : Math.max(1, Math.floor(globalCutMaxDurationSec));
  const orderCutMaxDurationSec = config.limits?.cutMaxDurationSec ?? null;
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

  const applyFramework = (id: string) => {
    setTemplateId(id);
    const framework = frameworkItems.find((item) => item.id === id);
    if (framework) setConfig(asOrderConfig(framework.config));
  };

  const changeProduct = (nextId: string) => {
    setProductId(nextId);
    // 换了产品，旧产品的目录与手选例外都不再合法：清空它们；类别/标签是配方，保留。
    setConfig((current) => ({
      ...current,
      segments: current.segments.map((segment) => ({
        ...segment,
        folderIds: [],
        includeAssetIds: [],
        excludeAssetIds: [],
      })),
    }));
    setTemplateId('');
  };

  const updateSegments = (rows: SegmentRangeRow[]) => {
    setConfig((current) => ({
      ...current,
      segments: rows.map((row) => ({
        key: row.key,
        categoryId: row.categoryId,
        tagIds: row.tagIds,
        folderIds: row.folderIds ?? [],
        includeAssetIds: row.includeAssetIds ?? [],
        excludeAssetIds: row.excludeAssetIds ?? [],
      })),
    }));
    if (templateId) setTemplateId('');
  };

  // 只在产品没改时承认「这是同一张工单的复用」：换了产品就是新范围
  const reuseOrderId =
    preset?.reuseOrderId && productId === preset.productId
      ? preset.reuseOrderId
      : undefined;

  const runCreate = (submit: boolean) => {
    if (!estimate.data || !productId) return;
    create.mutate(
      {
        title: title.trim() || undefined,
        productId,
        config,
        cutCount,
        previewSeed: estimate.data.previewSeed,
        reviewerId: reviewerId || undefined,
        submit,
        reuseOrderId,
      },
      {
        onSuccess: (order) => {
          toast(submit ? '工单已提交生成' : '草稿已保存');
          navigate(submit ? `/mixcut/tasks?order=${order.id}` : '/mixcut/tasks');
        },
        onError: (error) => toast(describeMixcutError(error)),
      },
    );
  };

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
          <Button size="sm" className="max-w-56" onClick={() => setFrameworkOpen(true)}>
            <span className="truncate">
              {selectedFramework ? selectedFramework.name : '选择框架'}
            </span>
          </Button>
          <Button size="sm" onClick={() => setSaveOpen(true)}>
            保存为框架
          </Button>
          <span className="text-meta text-ink-mute">套用后仍可逐段修改</span>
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

        <label className="flex flex-wrap items-center gap-2 text-xs text-ink-soft">
          <span className="w-16 shrink-0">成片命名</span>
          <input
            disabled
            aria-label="成片命名（后续支持）"
            placeholder="如：你真帅（后续支持）"
            className="h-8 min-w-48 flex-1 rounded-md border border-line bg-panel px-2 text-xs outline-none disabled:opacity-60"
          />
          <span className="text-meta text-ink-mute">后续支持按「名称+序号」命名</span>
        </label>

        <FutureRow label="拼法" hint="整条拼接后续支持">
          <Segmented
            aria-label="拼法"
            options={[
              { value: 'framework', label: '按框架拼' },
              { value: 'whole', label: '整条拼接' },
            ]}
            value="framework"
            disabledValues={['whole']}
            onChange={() => {}}
          />
        </FutureRow>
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
        <FutureRow label="口播去重" hint="同一句台词只说一次（后续支持）">
          <Segmented
            aria-label="口播去重"
            options={[
              { value: 'strict', label: '严格' },
              { value: 'standard', label: '标准' },
              { value: 'none', label: '不限' },
            ]}
            value="standard"
            disabledValues={['strict', 'standard', 'none']}
            onChange={() => {}}
          />
        </FutureRow>

        <FutureRow label="素材去重" hint="限制与已出片段的重复率（后续支持）">
          <Segmented
            aria-label="素材去重"
            options={[
              { value: 'max', label: '最强' },
              { value: 'strong', label: '强' },
              { value: 'mid', label: '中' },
              { value: 'soft', label: '弱' },
              { value: 'min', label: '最弱' },
              { value: 'none', label: '不去重' },
            ]}
            value="strong"
            disabledValues={['max', 'strong', 'mid', 'soft', 'min', 'none']}
            onChange={() => {}}
          />
        </FutureRow>

        <FutureRow label="字幕" hint="烧录字幕后续支持">
          <Segmented
            aria-label="字幕"
            options={[
              { value: 'none', label: '不烧字幕' },
              { value: 'burn', label: '烧录字幕' },
            ]}
            value="none"
            disabledValues={['none', 'burn']}
            onChange={() => {}}
          />
        </FutureRow>

        <FutureRow label="配乐" hint="自动配乐后续支持">
          <Segmented
            aria-label="配乐"
            options={[
              { value: 'auto', label: '自动配乐' },
              { value: 'none', label: '不配乐' },
            ]}
            value="none"
            disabledValues={['auto', 'none']}
            onChange={() => {}}
          />
        </FutureRow>

        <FutureRow label="配乐音量" hint="配乐音量后续支持">
          <Segmented
            aria-label="配乐音量"
            options={[
              { value: 'small', label: '小' },
              { value: 'mid', label: '适中' },
              { value: 'large', label: '大' },
            ]}
            value="mid"
            disabledValues={['small', 'mid', 'large']}
            onChange={() => {}}
          />
        </FutureRow>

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
          <label className="flex items-center gap-2 text-ink-soft">
            <span className="w-16 shrink-0">成片上限</span>
            <input
              type="number"
              min={1}
              max={cutMaxInputMax ?? undefined}
              placeholder={cutMaxInputMax ? String(cutMaxInputMax) : ''}
              aria-label="单条成片时长上限（秒）"
              value={orderCutMaxDurationSec ?? ''}
              onChange={(event) => {
                const raw = event.target.value;
                setConfig((current) => ({
                  ...current,
                  limits: {
                    ...current.limits,
                    // 留空 = 继承运维全局；填了就是这一单的上限（不超过生效的全局上限）
                    cutMaxDurationSec:
                      raw === ''
                        ? undefined
                        : clampWholeNumber(raw, 1, cutMaxInputMax),
                  },
                }));
              }}
              className="h-8 w-20 rounded-md border border-line bg-panel px-2 text-xs outline-none"
            />
            <span className="text-ink-mute">
              {orderCutMaxDurationSec === null
                ? cutMaxInputMax
                  ? `秒（留空继承全局 ${cutMaxInputMax} 秒；本次不超过该值）`
                  : '秒（暂时拿不到全局上限；留空继承，预估成功后再核对）'
                : cutMaxInputMax
                  ? `秒（这一单的上限；当前全局上限 ${cutMaxInputMax} 秒）`
                  : '秒（这一单的上限；暂时拿不到全局上限）'}
            </span>
          </label>
        </div>

        <div className="flex flex-wrap items-center gap-2 text-xs">
          <span className="w-16 shrink-0 text-ink-soft">同一素材最多用</span>
          <input
            type="number"
            min={1}
            max={50}
            aria-label="同一素材全单最多使用次数"
            value={config.limits?.assetMaxUsesPerOrder ?? 1}
            onChange={(event) =>
              setConfig((current) => ({
                ...current,
                limits: {
                  ...current.limits,
                  assetMaxUsesPerOrder: clampWholeNumber(event.target.value, 1, 50),
                },
              }))
            }
            className="h-8 w-16 rounded-md border border-line bg-panel px-2 text-xs outline-none"
          />
          <span className="text-ink-mute">次（整张工单）</span>
        </div>

        <div className="flex flex-wrap items-center gap-2 text-xs">
          <span className="w-16 shrink-0 text-ink-soft">审片人</span>
          <ReviewerSelect inline value={reviewerId} onChange={setReviewerId} />
        </div>
      </section>

      <div className="flex flex-col gap-2 rounded-panel border border-line bg-panel-soft px-4 py-3">
        <p className="text-xs text-ink-soft">{summary}</p>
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
            onClick={() => runCreate(false)}
          >
            存草稿
          </Button>
          <Button
            variant="primary"
            loading={create.isPending}
            disabled={!canSubmit}
            onClick={() => runCreate(true)}
          >
            开始生成
          </Button>
        </div>
      </div>

      <Modal
        open={frameworkOpen}
        onClose={() => setFrameworkOpen(false)}
        title="选择框架"
        width={720}
      >
        <div className="flex max-h-[62vh] flex-col gap-2 overflow-auto p-4.5">
          {frameworkQuery.isError && (
            <Notice tone="error" title="框架加载失败">
              {frameworkQuery.error instanceof Error
                ? frameworkQuery.error.message
                : '请稍后重试。'}
              <div className="mt-2">
                <Button size="sm" onClick={() => void frameworkQuery.refetch()}>
                  重试
                </Button>
              </div>
            </Notice>
          )}
          {frameworkQuery.isLoading && frameworkItems.length === 0 && (
            <p className="py-10 text-center text-xs text-ink-mute">框架加载中…</p>
          )}
          {!frameworkQuery.isLoading &&
            !frameworkQuery.isError &&
            frameworkItems.length === 0 && (
              <p className="py-10 text-center text-xs text-ink-mute">
                还没有框架。先在「管理框架」里建一个，再回来套用。
              </p>
            )}
          {frameworkItems.map((framework) => {
              const active = framework.id === templateId;
              return (
                <button
                  key={framework.id}
                  type="button"
                  aria-pressed={active}
                  onClick={() => {
                    applyFramework(framework.id);
                    setFrameworkOpen(false);
                  }}
                  className={cn(
                    'flex flex-col gap-1 rounded-panel border p-3 text-left transition-colors',
                    active
                      ? 'border-primary bg-panel-soft'
                      : 'border-line bg-panel hover:border-ink-soft',
                  )}
                >
                  <div className="flex items-start justify-between gap-2">
                    <span className="min-w-0 truncate text-sm font-semibold text-ink">
                      {framework.name}
                    </span>
                    <span className="flex gap-1">
                      <Chip>{framework.config.segments.length} 段</Chip>
                    </span>
                  </div>
                  <p className="text-meta text-ink-mute">
                    段落：
                    {framework.config.segments
                      .map((segment) => categoryName.get(segment.categoryId) ?? '未分类')
                      .join(' → ')}
                  </p>
                  <p className="text-meta text-ink-mute">
                    同一素材一批最多用{' '}
                    {framework.config.limits?.assetMaxUsesPerOrder ?? 1} 次
                    {framework.lastUsedAt
                      ? ` · 最近使用 ${formatDateTime(framework.lastUsedAt)}`
                      : ' · 尚未使用'}
                  </p>
                </button>
              );
            })}
          <div className="flex items-center justify-between gap-2 pt-1">
            {onManageFrameworks ? (
              <Button
                size="sm"
                onClick={() => {
                  setFrameworkOpen(false);
                  onManageFrameworks();
                }}
              >
                新建 / 管理框架
              </Button>
            ) : (
              <span />
            )}
            <Button onClick={() => setFrameworkOpen(false)}>取消</Button>
          </div>
        </div>
      </Modal>

      <Modal open={saveOpen} onClose={() => setSaveOpen(false)} title="保存为框架" width={420}>
        <div className="flex flex-col gap-3 p-4.5">
          <p className="text-meta text-ink-mute">
            框架只保存段、类别、标签与上限；产品、目录和手选例外属于这张工单，不会存进框架。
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

function FutureRow({
  label,
  hint,
  children,
}: {
  label: string;
  hint: string;
  children: ReactNode;
}) {
  return (
    <div className="flex flex-wrap items-center gap-2 text-xs">
      <span className="w-16 shrink-0 text-ink-soft">{label}</span>
      {children}
      <span className="text-meta text-ink-mute">{hint}</span>
    </div>
  );
}
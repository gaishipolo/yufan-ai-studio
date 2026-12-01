import { useEffect, useMemo, useState, type ReactNode } from 'react';
import { useNavigate } from 'react-router-dom';
import type {
  MixcutCategoryOut,
  MixcutFrameworkConfig,
  MixcutFrameworkOut,
  MixcutTagOut,
} from '@/shared/api/schema';
import {
  useCreateMixcutOrder,
  useEstimateMixcutOrder,
  useSaveMixcutFramework,
} from '@/entities/mixcut/api/mixcut.queries';
import { toast } from '@/shared/lib/toast';
import { cn } from '@/shared/lib/cn';
import { formatDateTime } from '@/shared/lib/format';
import { Button, Chip, Modal, Notice, Segmented } from '@/shared/ui';
import { defaultConfig } from '../model/defaults';
import { ReviewerSelect } from './ReviewerSelect';
import { ScopePicker } from './ScopePicker';
import { SegmentEditor } from './SegmentEditor';

export interface CustomOrderPreset {
  title: string;
  config: MixcutFrameworkConfig;
  cutCount: number;
  scopeAssetIds: string[];
  reviewerId: string;
  droppedScopeAssetIds: string[];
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
  const [config, setConfig] = useState<MixcutFrameworkConfig>(
    () => preset?.config ?? defaultConfig(categories),
  );
  const [cutCount, setCutCount] = useState(preset?.cutCount ?? 1);
  const [scope, setScope] = useState<string[]>(preset?.scopeAssetIds ?? []);
  const [scopeOpen, setScopeOpen] = useState(false);
  const [reviewerId, setReviewerId] = useState(preset?.reviewerId ?? '');
  const [templateId, setTemplateId] = useState('');
  const [frameworkOpen, setFrameworkOpen] = useState(false);
  const [saveOpen, setSaveOpen] = useState(false);
  const [frameworkName, setFrameworkName] = useState('');
  const estimate = useEstimateMixcutOrder();
  const { mutate: estimateOrder } = estimate;
  const create = useCreateMixcutOrder();
  const saveFramework = useSaveMixcutFramework();
  const navigate = useNavigate();

  useEffect(() => {
    estimateOrder({ config, cutCount, scopeAssetIds: scope });
  }, [config, cutCount, scope, estimateOrder]);

  const categoryName = useMemo(
    () => new Map(categories.map((category) => [category.id, category.name])),
    [categories],
  );
  const maxCuts = estimate.data?.maxCuts ?? 0;
  const canSubmit = !!estimate.data && maxCuts >= cutCount;
  const summary = estimate.isPending
    ? '正在预估能出几条…'
    : estimate.isError
      ? '预估失败，请调整配置'
      : `按 ${config.segments
          .map((segment) => categoryName.get(segment.categoryId) ?? '未分类')
          .join(' → ')} 拼，每段挑一块；预计最多可出 ${maxCuts} 条。`;

  const selectedFramework =
    frameworks.find((framework) => framework.id === templateId) ?? null;

  const applyFramework = (id: string) => {
    setTemplateId(id);
    const framework = frameworks.find((item) => item.id === id);
    if (framework) setConfig(framework.config);
  };

  const runCreate = (submit: boolean) => {
    if (!estimate.data) return;
    create.mutate(
      {
        title: title.trim() || undefined,
        config,
        cutCount,
        scopeAssetIds: scope,
        previewSeed: estimate.data.previewSeed,
        reviewerId: reviewerId || undefined,
        submit,
      },
      {
        onSuccess: (order) => {
          toast(submit ? '工单已提交生成' : '草稿已保存');
          navigate(submit ? `/mixcut/tasks?order=${order.id}` : '/mixcut/tasks');
        },
        onError: (error) => toast(error instanceof Error ? error.message : '保存失败'),
      },
    );
  };

  return (
    <div className="flex flex-col gap-4">
      {preset && preset.droppedScopeAssetIds.length > 0 && (
        <Notice tone="warning">
          原素材范围有 {preset.droppedScopeAssetIds.length} 条素材已失效或不可用，已自动移除；请确认当前范围后再提交。
        </Notice>
      )}

      <section className="flex flex-col gap-3 rounded-panel border border-line bg-panel p-4">
        <div className="flex flex-wrap items-center gap-2 text-xs">
          <span className="w-16 shrink-0 text-ink-soft">素材</span>
          <span className="text-ink-mute">
            {scope.length ? `已选 ${scope.length} 条` : '全库'}
          </span>
          <Button size="sm" onClick={() => setScopeOpen(true)}>
            去勾选
          </Button>
          {scope.length > 0 && (
            <Button size="sm" variant="ghost" onClick={() => setScope([])}>
              清空
            </Button>
          )}
          <div className="flex flex-wrap gap-1.5">
            {categories.map((category) => (
              <Chip key={category.id}>
                {category.name} {category.assetCount}
              </Chip>
            ))}
          </div>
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
        <div className="flex flex-wrap items-center gap-2 text-xs text-ink-soft">
          <span className="font-semibold text-ink">框架模板</span>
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
        <SegmentEditor
          config={config}
          categories={categories}
          tags={tags}
          onChange={(next) => {
            setConfig(next);
            if (templateId) setTemplateId('');
          }}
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
              value={cutCount}
              onChange={(event) => setCutCount(Math.max(1, Number(event.target.value) || 1))}
              className="h-8 w-20 rounded-md border border-line bg-panel px-2 text-xs outline-none"
            />
            <span className="text-ink-mute">条</span>
          </label>
          <div className="flex flex-wrap items-center gap-2 text-ink-mute">
            <span className="w-16 shrink-0 text-ink-soft">时长</span>
            <input
              disabled
              value="35"
              aria-label="最短时长（后续支持）"
              className="h-8 w-16 rounded-md border border-line bg-panel px-2 text-xs outline-none disabled:opacity-60"
            />
            <span>秒到</span>
            <input
              disabled
              value="45"
              aria-label="最长时长（后续支持）"
              className="h-8 w-16 rounded-md border border-line bg-panel px-2 text-xs outline-none disabled:opacity-60"
            />
            <span>秒（后续支持）</span>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2 text-xs">
          <span className="w-16 shrink-0 text-ink-soft">审片人</span>
          <ReviewerSelect inline value={reviewerId} onChange={setReviewerId} />
        </div>
      </section>

      <div className="flex flex-col gap-2 rounded-panel border border-line bg-panel-soft px-4 py-3">
        <p className="text-xs text-ink-soft">{summary}</p>
        <div className="flex flex-wrap items-center justify-end gap-2">
          <Button size="sm" variant="ghost" onClick={() => setScopeOpen(true)}>
            改素材
          </Button>
          <Button
            size="sm"
            loading={estimate.isPending}
            onClick={() => estimateOrder({ config, cutCount, scopeAssetIds: scope })}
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
          {frameworks.length === 0 ? (
            <p className="py-10 text-center text-xs text-ink-mute">
              还没有框架。先在「管理框架」里建一个，再回来套用。
            </p>
          ) : (
            frameworks.map((framework) => {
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
                    <Chip>{framework.config.segments.length} 段</Chip>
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
            })
          )}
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
                  { name: frameworkName.trim(), config },
                  {
                    onSuccess: () => {
                      toast('框架已保存');
                      setSaveOpen(false);
                      setFrameworkName('');
                    },
                    onError: (error) =>
                      toast(error instanceof Error ? error.message : '保存失败'),
                  },
                )
              }
            >
              保存
            </Button>
          </div>
        </div>
      </Modal>

      <ScopePicker
        open={scopeOpen}
        value={scope}
        onClose={() => setScopeOpen(false)}
        onConfirm={setScope}
      />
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
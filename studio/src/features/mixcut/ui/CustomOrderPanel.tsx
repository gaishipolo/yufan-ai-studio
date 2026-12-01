import { useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import type { MixcutCategoryOut, MixcutFrameworkConfig, MixcutTagOut } from '@/shared/api/schema';
import {
  useCreateMixcutOrder,
  useEstimateMixcutOrder,
  useSaveMixcutFramework,
} from '@/entities/mixcut/api/mixcut.queries';
import { toast } from '@/shared/lib/toast';
import { Button, Modal, Notice } from '@/shared/ui';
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
  preset,
}: {
  categories: MixcutCategoryOut[];
  tags: MixcutTagOut[];
  preset?: CustomOrderPreset;
}) {
  const [title, setTitle] = useState(preset?.title ?? '');
  const [config, setConfig] = useState<MixcutFrameworkConfig>(
    () => preset?.config ?? defaultConfig(categories),
  );
  const [cutCount, setCutCount] = useState(preset?.cutCount ?? 1);
  const [scope, setScope] = useState<string[]>(preset?.scopeAssetIds ?? []);
  const [scopeOpen, setScopeOpen] = useState(false);
  const [reviewerId, setReviewerId] = useState(preset?.reviewerId ?? '');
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

  const maxCuts = estimate.data?.maxCuts ?? 0;
  const canSubmit = !!estimate.data && maxCuts >= cutCount;

  return (
    <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_300px]">
      {preset && preset.droppedScopeAssetIds.length > 0 && (
        <Notice tone="warning" className="xl:col-span-2">
          原素材范围有 {preset.droppedScopeAssetIds.length} 条素材已失效或不可用，已自动移除；请确认当前范围后再提交。
        </Notice>
      )}
      <div className="rounded-panel border border-line bg-panel p-3">
        <SegmentEditor config={config} categories={categories} tags={tags} onChange={setConfig} />
      </div>

      <aside className="flex flex-col gap-3 rounded-panel border border-line bg-panel p-3">
        <label className="flex flex-col gap-1 text-xs text-ink-soft">
          工单名
          <input
            value={title}
            maxLength={120}
            placeholder="不填则按日期命名"
            onChange={(event) => setTitle(event.target.value)}
            className="h-8 rounded-md border border-line bg-panel px-2 text-xs outline-none"
          />
        </label>
        <label className="flex flex-col gap-1 text-xs text-ink-soft">
          出几条
          <input
            type="number"
            min={1}
            max={50}
            value={cutCount}
            onChange={(event) => setCutCount(Math.max(1, Number(event.target.value) || 1))}
            className="h-8 w-24 rounded-md border border-line bg-panel px-2 text-xs outline-none"
          />
        </label>
        <div className="rounded-md border border-line-soft bg-panel-soft p-2 text-xs">
          {estimate.isPending ? (
            <span className="text-ink-mute">预估中…</span>
          ) : estimate.isError ? (
            <span className="text-danger">预估失败，请调整配置</span>
          ) : (
            <span>
              预计可出 <b className="text-ink">{maxCuts}</b> 条
            </span>
          )}
        </div>
        <div className="flex gap-2">
          <Button
            size="sm"
            disabled={!canSubmit || create.isPending}
            onClick={() => {
              if (!estimate.data) return;
              create.mutate(
                {
                  title: title.trim() || undefined,
                  config,
                  cutCount,
                  scopeAssetIds: scope,
                  previewSeed: estimate.data.previewSeed,
                  reviewerId: reviewerId || undefined,
                },
                {
                  onSuccess: () => {
                    toast('草稿已保存');
                    navigate('/mixcut/tasks');
                  },
                  onError: (error) =>
                    toast(error instanceof Error ? error.message : '保存失败'),
                },
              );
            }}
          >
            存草稿
          </Button>
          <Button
            size="sm"
            variant="primary"
            loading={create.isPending}
            disabled={!canSubmit}
            onClick={() => {
              if (!estimate.data) return;
              create.mutate(
                {
                  title: title.trim() || undefined,
                  config,
                  cutCount,
                  scopeAssetIds: scope,
                  previewSeed: estimate.data.previewSeed,
                  reviewerId: reviewerId || undefined,
                  submit: true,
                },
                {
                  onSuccess: (order) => {
                    toast('工单已提交生成');
                    navigate(`/mixcut/tasks?order=${order.id}`);
                  },
                  onError: (error) =>
                    toast(error instanceof Error ? error.message : '提交失败'),
                },
              );
            }}
          >
            提交工单
          </Button>
        </div>
        <ReviewerSelect value={reviewerId} onChange={setReviewerId} />
        <label className="flex items-center gap-2 text-xs text-ink-mute">
          <input type="checkbox" disabled />
          烧录字幕（后续）
        </label>

        <div className="flex flex-wrap items-center gap-2 text-xs text-ink-mute">
          <span>{scope.length ? `范围：已选 ${scope.length} 条` : '范围：全库'}</span>
          <Button size="sm" onClick={() => setScopeOpen(true)}>
            选范围
          </Button>
          {scope.length > 0 && (
            <Button size="sm" variant="ghost" onClick={() => setScope([])}>
              清空
            </Button>
          )}
        </div>
        <Button size="sm" onClick={() => setSaveOpen(true)}>
          保存为框架
        </Button>
      </aside>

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
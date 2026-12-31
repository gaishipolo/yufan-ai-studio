import { useEffect, useMemo, useRef, useState } from 'react';
import { Plus } from 'lucide-react';
import { useCan } from '@/shared/access';
import {
  Button,
  Chip,
  ConfirmDialog,
  ErrorState,
  FormField,
  Modal,
  MultiSelect,
  Panel,
  Select,
  Skeleton,
  TextInput,
} from '@/shared/ui';
import type { ReviewExperimentOut, ReviewItemRefOut } from '@/shared/api/schema';
import {
  useCreateReviewExperiment,
  useDeleteReviewExperiment,
  useReviewExperiments,
  useUpdateReviewExperiment,
} from '@app/entities/teardown/api/teardown.queries';

/** 当前选中的 维度×取值×指标：新建建议时作为来源预填，并作为关联成片的候选集。 */
export interface ExperimentSource {
  dimension: string;
  dimensionName: string;
  term: string;
  metric: string;
  metricName: string;
  lift: number | null;
  items: ReviewItemRefOut[];
}

const STATUS_META: Record<string, { label: string; tone: 'default' | 'primary' | 'ok' }> = {
  suggested: { label: '待采纳', tone: 'default' },
  adopted: { label: '已采纳', tone: 'primary' },
  done: { label: '已有结果', tone: 'ok' },
  dropped: { label: '已放弃', tone: 'default' },
};

const STATUS_OPTIONS = [
  { value: 'suggested', label: '待采纳' },
  { value: 'adopted', label: '已采纳' },
  { value: 'done', label: '已有结果' },
  { value: 'dropped', label: '已放弃' },
];

const RESULT_METRICS: { key: string; label: string }[] = [
  { key: 'rate_3s', label: '前 3 秒' },
  { key: 'rate_5s', label: '前 5 秒' },
  { key: 'rate_10s', label: '前 10 秒' },
  { key: 'play_over_rate', label: '完播' },
  { key: 'ctr', label: '点击率' },
  { key: 'cvr', label: '转化率' },
  { key: 'roi', label: 'ROI' },
];

function liftText(v: number | null | undefined): string {
  if (v == null) return '—';
  const pct = (v - 1) * 100;
  const rounded = Math.round(pct * 10) / 10;
  if (rounded === 0) return '0.0%';
  return (rounded > 0 ? '+' : '') + rounded.toFixed(1) + '%';
}

function metricValue(metric: string, v: number | null | undefined): string {
  if (v == null) return '—';
  if (metric === 'roi') return v.toFixed(2);
  if (metric.startsWith('rate_')) return v.toFixed(1) + '%';
  return (v * 100).toFixed(2) + '%';
}

function money(v: number | null | undefined): string {
  if (v == null) return '—';
  return '¥' + v.toLocaleString('zh-CN', { maximumFractionDigits: 0 });
}

function sourceText(row: ReviewExperimentOut): string {
  const parts = [row.sourceDimensionName, row.sourceTerm, row.sourceMetricName].filter(Boolean);
  if (parts.length === 0) return '';
  const lift = row.sourceLift != null ? ' · lift ' + liftText(row.sourceLift) : '';
  return parts.join(' · ') + lift;
}

export function ExperimentPanel({
  startDate,
  endDate,
  source,
  refreshTick = 0,
}: {
  startDate: string;
  endDate: string;
  source: ExperimentSource | null;
  /** 页面顶部「刷新」累加的计数：变化时把台账一起重拉 */
  refreshTick?: number;
}) {
  const canManage = useCan('teardown:manage');
  const params = useMemo(() => ({ startDate, endDate }), [startDate, endDate]);
  const listQ = useReviewExperiments(params);
  const seenTick = useRef(0);
  useEffect(() => {
    if (refreshTick <= 0 || refreshTick === seenTick.current) return;
    seenTick.current = refreshTick;
    void listQ.refetch();
  });
  const createM = useCreateReviewExperiment();
  const updateM = useUpdateReviewExperiment();
  const deleteM = useDeleteReviewExperiment();

  const [modal, setModal] = useState<
    { mode: 'create' } | { mode: 'edit'; row: ReviewExperimentOut } | null
  >(null);
  const [confirm, setConfirm] = useState<ReviewExperimentOut | null>(null);
  const [title, setTitle] = useState('');
  const [hypothesis, setHypothesis] = useState('');
  const [owner, setOwner] = useState('');
  const [status, setStatus] = useState('suggested');
  const [resultNote, setResultNote] = useState('');
  const [itemIds, setItemIds] = useState<string[]>([]);
  const [formError, setFormError] = useState('');
  const [actionError, setActionError] = useState('');

  const rows = listQ.data ?? [];

  const openCreate = () => {
    setModal({ mode: 'create' });
    setTitle('');
    setHypothesis('');
    setOwner('');
    setStatus('suggested');
    setResultNote('');
    setItemIds([]);
    setFormError('');
  };

  const openEdit = (row: ReviewExperimentOut) => {
    setModal({ mode: 'edit', row });
    setTitle(row.title);
    setHypothesis(row.hypothesis ?? '');
    setOwner(row.owner ?? '');
    setStatus(row.status);
    setResultNote(row.resultNote ?? '');
    setItemIds((row.items ?? []).map((it) => it.id));
    setFormError('');
  };

  const itemOptions = useMemo(() => {
    const seen = new Map<string, string>();
    for (const it of source?.items ?? []) seen.set(it.id, it.name);
    if (modal?.mode === 'edit') {
      for (const it of modal.row.items ?? []) {
        if (!seen.has(it.id)) seen.set(it.id, it.name);
      }
    }
    return Array.from(seen, ([value, label]) => ({ value, label }));
  }, [source, modal]);

  const saving = createM.isPending || updateM.isPending;

  const submit = async () => {
    const trimmed = title.trim();
    if (!trimmed) {
      setFormError('建议标题不能为空');
      return;
    }
    setFormError('');
    try {
      if (modal?.mode === 'create') {
        await createM.mutateAsync({
          title: trimmed,
          hypothesis,
          owner,
          itemIds,
          sourceDimension: source?.dimension ?? '',
          sourceTerm: source?.term ?? '',
          sourceMetric: source?.metric ?? '',
          sourceLift: source?.lift ?? null,
        });
      } else if (modal?.mode === 'edit') {
        await updateM.mutateAsync({
          id: modal.row.id,
          body: { title: trimmed, hypothesis, owner, status, resultNote, itemIds },
        });
      }
      setModal(null);
    } catch (err) {
      setFormError(err instanceof Error ? err.message : '保存失败');
    }
  };

  const quickStatus = async (row: ReviewExperimentOut, next: string) => {
    setActionError('');
    try {
      await updateM.mutateAsync({ id: row.id, body: { status: next } });
    } catch (err) {
      setActionError(err instanceof Error ? err.message : '更新失败');
    }
  };

  const removeRow = async () => {
    if (!confirm) return;
    setActionError('');
    try {
      await deleteM.mutateAsync(confirm.id);
      const removedId = confirm.id;
      setConfirm(null);
      if (modal?.mode === 'edit' && modal.row.id === removedId) setModal(null);
    } catch (err) {
      setActionError(err instanceof Error ? err.message : '删除失败');
    }
  };

  return (
    <Panel className="flex flex-col gap-3 p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
          <h2 className="text-sm font-medium text-ink">内容实验台账</h2>
          <span className="text-micro text-ink-mute">
            记下值得试的结论 → 采纳 → 用关联成片的投放数据回看结果（按当前日期区间实时聚合）
          </span>
        </div>
        {canManage ? (
          <Button size="sm" variant="primary" onClick={openCreate}>
            <Plus className="h-3.5 w-3.5" />
            新建建议
          </Button>
        ) : null}
      </div>

      {actionError ? (
        <p className="text-meta text-danger" role="alert">
          {actionError}
        </p>
      ) : null}

      {listQ.isLoading ? (
        <Skeleton className="h-24 w-full" />
      ) : listQ.isError ? (
        <ErrorState
          title="实验台账加载失败"
          error={listQ.error}
          onRetry={() => void listQ.refetch()}
        />
      ) : rows.length === 0 ? (
        <p className="text-micro text-ink-mute">
          {canManage
            ? '还没有实验记录。看到一条值得试的结论后点「新建建议」记下来，采纳后关联成片就能看到结果。'
            : '还没有实验记录。'}
        </p>
      ) : (
        <div className="flex flex-col gap-2">
          {rows.map((row) => {
            const meta = STATUS_META[row.status] ?? STATUS_META.suggested;
            const result = row.result;
            const metrics = result?.metrics ?? {};
            const metricParts = RESULT_METRICS.filter(
              (item) => metrics[item.key] != null,
            ).map((item) => item.label + ' ' + metricValue(item.key, metrics[item.key]));
            const src = sourceText(row);
            const names = (row.items ?? []).map((it) => it.name);
            return (
              <div
                key={row.id}
                className="flex flex-col gap-1.5 rounded-xl border border-line-soft bg-surface px-4 py-3"
              >
                <div className="flex flex-wrap items-center gap-2">
                  <Chip tone={meta.tone}>{meta.label}</Chip>
                  <span className="text-sm font-medium text-ink">{row.title}</span>
                  {row.owner ? (
                    <span className="text-micro text-ink-mute">负责人 {row.owner}</span>
                  ) : null}
                  <span className="ml-auto flex flex-wrap items-center gap-1.5">
                    {canManage ? (
                      <>
                    {row.status === 'suggested' ? (
                      <>
                        <Button
                          size="sm"
                          variant="primary"
                          onClick={() => void quickStatus(row, 'adopted')}
                        >
                          采纳
                        </Button>
                        <Button
                          size="sm"
                          variant="ghost"
                          onClick={() => void quickStatus(row, 'dropped')}
                        >
                          放弃
                        </Button>
                      </>
                    ) : null}
                    {row.status === 'adopted' ? (
                      <>
                        <Button
                          size="sm"
                          variant="primary"
                          onClick={() => void quickStatus(row, 'done')}
                        >
                          标记有结果
                        </Button>
                        <Button
                          size="sm"
                          variant="ghost"
                          onClick={() => void quickStatus(row, 'dropped')}
                        >
                          放弃
                        </Button>
                      </>
                    ) : null}
                    <Button size="sm" variant="secondary" onClick={() => openEdit(row)}>
                      编辑
                    </Button>
                    <Button size="sm" variant="ghost" onClick={() => setConfirm(row)}>
                      删除
                    </Button>
                      </>
                    ) : null}
                  </span>
                </div>
                {row.hypothesis ? (
                  <p className="text-micro text-ink-soft">{row.hypothesis}</p>
                ) : null}
                {src ? <p className="text-micro text-ink-mute">依据：{src}</p> : null}
                {names.length > 0 ? (
                  <p className="truncate text-micro text-ink-mute" title={names.join('、')}>
                    关联成片（{names.length}）：{names.join('、')}
                  </p>
                ) : null}
                {result && (result.n ?? 0) > 0 ? (
                  <p className="text-micro text-ink">
                    {row.status === 'done' ? '结果' : '关联成片数据'}：{result.n} 条 · 消耗{' '}
                    {money(result.cost)}
                    {metricParts.length > 0 ? ' · ' + metricParts.join(' · ') : ''}
                  </p>
                ) : (
                  <p className="text-micro text-ink-mute">
                    {row.status === 'done' ? '结果' : '关联成片数据'}：在当前日期区间没有投放数据
                  </p>
                )}
                {row.resultNote ? (
                  <p className="rounded-lg bg-panel-soft px-3 py-1.5 text-micro text-ink-soft">
                    结论：{row.resultNote}
                  </p>
                ) : null}
              </div>
            );
          })}
        </div>
      )}

      <Modal
        open={modal !== null}
        onClose={() => setModal(null)}
        title={modal?.mode === 'edit' ? '编辑实验' : '新建实验建议'}
        width={640}
      >
        {modal ? (
          <div className="flex flex-col gap-3">
            {modal.mode === 'create' && source ? (
              <p className="rounded-lg bg-panel-soft px-3 py-2 text-micro text-ink-soft">
                依据：{source.dimensionName} · {source.term} · {source.metricName}（lift{' '}
                {liftText(source.lift)}）
              </p>
            ) : null}
            <FormField label="建议标题" htmlFor="exp-title" required>
              <TextInput
                id="exp-title"
                value={title}
                onChange={(e) => setTitle(e.target.value)}
                placeholder="例如：开头前 3 秒改用「新鲜猎奇」钩子"
                maxLength={120}
              />
            </FormField>
            <FormField label="假设 / 做法" htmlFor="exp-hypothesis">
              <textarea
                id="exp-hypothesis"
                className="min-h-[72px] w-full rounded-lg border border-line bg-panel p-3 text-body leading-relaxed text-ink outline-none focus:border-primary-line focus:ring-2 focus:ring-primary/70"
                value={hypothesis}
                onChange={(e) => setHypothesis(e.target.value)}
                placeholder="下一批准备怎么改、预期看什么指标"
              />
            </FormField>
            <FormField label="负责人" htmlFor="exp-owner">
              <TextInput
                id="exp-owner"
                value={owner}
                onChange={(e) => setOwner(e.target.value)}
                maxLength={60}
              />
            </FormField>
            {modal.mode === 'edit' ? (
              <FormField label="状态" htmlFor="exp-status">
                <Select
                  id="exp-status"
                  value={status}
                  onChange={(e) => setStatus(e.target.value)}
                  options={STATUS_OPTIONS}
                />
              </FormField>
            ) : null}
            <FormField
              label="关联成片"
              hint={
                source
                  ? '候选来自当前选中的维度取值'
                  : '先在维度列表里选一个取值，再把成片关联进来'
              }
            >
              <MultiSelect
                options={itemOptions}
                value={itemIds}
                onChange={setItemIds}
                placeholder={itemOptions.length ? '不关联也行' : '暂无可选成片'}
                disabled={itemOptions.length === 0}
                ariaLabel="关联成片"
                searchable
                searchPlaceholder="搜成片标题…"
              />
            </FormField>
            {modal.mode === 'edit' ? (
              <FormField label="结果备注" htmlFor="exp-result">
                <textarea
                  id="exp-result"
                  className="min-h-[72px] w-full rounded-lg border border-line bg-panel p-3 text-body leading-relaxed text-ink outline-none focus:border-primary-line focus:ring-2 focus:ring-primary/70"
                  value={resultNote}
                  onChange={(e) => setResultNote(e.target.value)}
                  placeholder="例如：两周后 3 秒播放率 +8%，比大盘高 5 个点"
                />
              </FormField>
            ) : null}
            {formError ? (
              <p className="text-meta text-danger" role="alert">
                {formError}
              </p>
            ) : null}
            <div className="flex justify-end gap-2">
              <Button variant="ghost" onClick={() => setModal(null)} disabled={saving}>
                取消
              </Button>
              <Button variant="primary" loading={saving} onClick={() => void submit()}>
                保存
              </Button>
            </div>
          </div>
        ) : null}
      </Modal>

      <ConfirmDialog
        open={confirm !== null}
        title="删除这条实验记录？"
        description={confirm ? '删除后不可恢复：' + confirm.title : ''}
        confirmTone="danger"
        confirmLabel="删除"
        busy={deleteM.isPending}
        onCancel={() => setConfirm(null)}
        onConfirm={() => void removeRow()}
      />
    </Panel>
  );
}

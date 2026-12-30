import { useMemo, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { Button, Chip, Panel, Select, Skeleton } from '@/shared/ui';
import { useCan } from '@/shared/access';
import {
  useScriptModuleFacets,
  useScriptModules,
} from '@app/entities/teardown/api/teardown.queries';
import type { ScriptSegmentModuleOut } from '@/shared/api/schema';
import AssembleModal from './AssembleModal';
import { money, pct } from './scriptFormat';

const PAGE_SIZE = 20;
const STAGE_LABEL: Record<string, string> = { opening: '开头', middle: '中段', ending: '结尾' };
const STAGE_OPTIONS = [
  { value: '', label: '全部阶段' },
  { value: 'opening', label: '开头' },
  { value: 'middle', label: '中段' },
  { value: 'ending', label: '结尾' },
];
const FUNCTION_LABEL: Record<string, string> = {
  pain: '痛点',
  selling: '卖点',
  proof: '证据',
  price: '价格',
  guide: '引导',
};
const UNLABELED_OPTIONS = [
  { value: '', label: '含未标段落' },
  { value: 'only', label: '只看未标段落' },
  { value: 'exclude', label: '排除未标段落' },
];
const SORT_OPTIONS = [
  { value: 'cost', label: '按消耗' },
  { value: 'rate3s', label: '按 3s 播放率' },
  { value: 'rate5s', label: '按 5s 播放率' },
  { value: 'rate10s', label: '按 10s 播放率' },
];

export default function ModuleLibrary() {
  const navigate = useNavigate();
  const canAnalyze = useCan('teardown:analyze');
  const facetsQ = useScriptModuleFacets();
  const [segment, setSegment] = useState('');
  const [stage, setStage] = useState('');
  const [technique, setTechnique] = useState('');
  const [unlabeled, setUnlabeled] = useState('');
  const [sort, setSort] = useState('cost');
  const [page, setPage] = useState(1);
  const [selected, setSelected] = useState<Record<string, ScriptSegmentModuleOut>>({});
  const [assembleOpen, setAssembleOpen] = useState(false);

  const params = useMemo(() => {
    const out: Record<string, unknown> = { sort, page, pageSize: PAGE_SIZE };
    if (segment) out.segment = segment;
    if (stage) out.stage = stage;
    if (technique) out.technique = technique;
    if (unlabeled === 'only') out.unlabeled = true;
    if (unlabeled === 'exclude') out.unlabeled = false;
    return out;
  }, [segment, stage, technique, unlabeled, sort, page]);

  const q = useScriptModules(params);
  const facets = facetsQ.data;
  const data = q.data;
  const items = data?.items ?? [];
  const total = data?.total ?? 0;
  const pages = Math.max(1, Math.ceil(total / PAGE_SIZE));

  const update = (setter: (value: string) => void) => (value: string) => {
    setter(value);
    setPage(1);
  };

  const toggle = (m: ScriptSegmentModuleOut, checked: boolean) => {
    setSelected((prev) => {
      const next = { ...prev };
      if (checked) next[m.id] = m;
      else delete next[m.id];
      return next;
    });
  };
  const chosen = Object.values(selected);

  return (
    <div className="flex flex-col gap-3">
      <Panel className="p-3">
        <div className="flex flex-wrap items-center gap-2">
          <Select
            aria-label="模块段落"
            value={segment}
            onChange={(e) => update(setSegment)(e.target.value)}
            options={[
              { value: '', label: '全部段落' },
              ...(facets?.segments ?? []).map((s) => ({ value: s, label: s })),
            ]}
          />
          <Select
            aria-label="模块阶段"
            value={stage}
            onChange={(e) => update(setStage)(e.target.value)}
            options={STAGE_OPTIONS}
          />
          <Select
            aria-label="模块手法"
            value={technique}
            onChange={(e) => update(setTechnique)(e.target.value)}
            options={[
              { value: '', label: '全部手法' },
              ...(facets?.techniques ?? []).map((t) => ({ value: t, label: t })),
            ]}
          />
          <Select
            aria-label="未标段落"
            value={unlabeled}
            onChange={(e) => update(setUnlabeled)(e.target.value)}
            options={UNLABELED_OPTIONS}
          />
          <Select
            aria-label="模块排序"
            value={sort}
            onChange={(e) => update(setSort)(e.target.value)}
            options={SORT_OPTIONS}
          />
        </div>
      </Panel>

      {chosen.length > 0 && (
        <Panel className="sticky bottom-3 z-10 flex items-center justify-between gap-2 p-3">
          <span className="text-meta text-ink-soft">已选 {chosen.length} 个模块</span>
          <span className="flex items-center gap-1.5">
            <Button size="sm" variant="ghost" onClick={() => setSelected({})}>
              清空
            </Button>
            <Button
              size="sm"
              variant="primary"
              disabled={!canAnalyze}
              title={!canAnalyze ? '需要拆解权限' : undefined}
              onClick={() => setAssembleOpen(true)}
            >
              拼装生成
            </Button>
          </span>
        </Panel>
      )}

      {q.isLoading ? (
        <div className="flex flex-col gap-2.5">
          {Array.from({ length: 3 }).map((_, i) => (
            <Skeleton key={i} className="h-24 w-full" />
          ))}
        </div>
      ) : items.length === 0 ? (
        <Panel className="p-6 text-center text-meta text-ink-mute">没有匹配的段落模块</Panel>
      ) : (
        <div className="flex flex-col gap-2.5">
          {items.map((m) => (
            <article key={m.id} className="rounded-xl border border-line bg-panel p-3">
              <div className="flex flex-wrap items-center gap-1.5">
                <input
                  type="checkbox"
                  aria-label={`选择模块 ${m.label || '未标段落'} ${m.itemTitle || ''}`.trim()}
                  checked={Boolean(selected[m.id])}
                  disabled={!selected[m.id] && chosen.length >= 20}
                  title={
                    !selected[m.id] && chosen.length >= 20 ? '一次最多拼装 20 个模块' : undefined
                  }
                  onChange={(e) => toggle(m, e.target.checked)}
                />
                {m.unlabeled ? <Chip tone="warn">未标段落</Chip> : <Chip>{m.label}</Chip>}
                {m.stage && <Chip>{STAGE_LABEL[m.stage] ?? m.stage}</Chip>}
                {(m.techniques ?? []).map((t) => (
                  <Chip key={t}>{t}</Chip>
                ))}
                <span className="ml-auto text-meta text-ink-mute">
                  {m.matched
                    ? `消耗 ${money(m.cost)} · 3s ${pct(m.rate3s)}`
                    : '无投放数据'}
                </span>
              </div>
              <p className="mt-1.5 flex flex-wrap items-center gap-x-2 text-meta text-ink-mute">
                <button
                  type="button"
                  className="text-primary-deep underline underline-offset-2"
                  onClick={() =>
                    navigate(
                      '/teardown/items/' +
                        encodeURIComponent(m.itemId) +
                        '?report=' +
                        encodeURIComponent(m.reportId),
                    )
                  }
                >
                  {m.itemTitle || '原报告'}
                </button>
                <span>
                  {m.durationSec ?? 0} 秒 · {m.shotCount ?? 0} 镜头
                </span>
              </p>
              {(m.fields ?? []).length > 0 && (
                <p className="mt-1 line-clamp-2 text-meta text-ink-soft">
                  {(m.fields ?? [])
                    .map((f) => {
                      const value = Array.isArray(f.value)
                        ? f.value.join('、')
                        : (f.value ?? '');
                      return `${f.label || f.key}：${value}`;
                    })
                    .join('；')}
                </p>
              )}
              {(m.sentences ?? []).length > 0 && (
                <ul className="mt-1.5 flex flex-col gap-1">
                  {(m.sentences ?? []).slice(0, 4).map((s, i) => (
                    <li
                      key={(s.sentenceIndex ?? i) + '-' + i}
                      className="flex items-start gap-1.5 text-meta text-ink"
                    >
                      {s.function ? (
                        <Chip>{FUNCTION_LABEL[s.function] ?? s.function}</Chip>
                      ) : null}
                      <span className="min-w-0 flex-1">{s.text}</span>
                    </li>
                  ))}
                </ul>
              )}
              {(m.sentences ?? []).length > 4 && (
                <p className="mt-1 text-meta text-ink-mute">
                  还有 {(m.sentences ?? []).length - 4} 句
                </p>
              )}
            </article>
          ))}
        </div>
      )}

      {data && (
        <div className="flex items-center justify-between text-meta text-ink-mute">
          <span>
            共 {total} 条 · 统计 {data.startDate} ~ {data.endDate}
          </span>
          {pages > 1 && (
            <span className="flex items-center gap-1.5">
              <Button size="sm" disabled={page <= 1} onClick={() => setPage(page - 1)}>
                上一页
              </Button>
              <span>
                {page}/{pages}
              </span>
              <Button size="sm" disabled={page >= pages} onClick={() => setPage(page + 1)}>
                下一页
              </Button>
            </span>
          )}
        </div>
      )}

      {assembleOpen && (
        <AssembleModal
          modules={chosen}
          onClose={() => setAssembleOpen(false)}
          onDone={(id) => {
            setAssembleOpen(false);
            navigate('/teardown/scripts/' + encodeURIComponent(id));
          }}
        />
      )}
    </div>
  );
}

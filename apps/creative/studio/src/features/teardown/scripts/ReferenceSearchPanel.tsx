import { useMemo, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { Button, Chip, Select, Skeleton, TextInput } from '@/shared/ui';
import {
  useScriptReferenceFacets,
  useScriptReferenceSentences,
} from '@app/entities/teardown/api/teardown.queries';
import type { ScriptReferenceSentenceOut } from '@/shared/api/schema';
import { money, pct } from './scriptFormat';
import { referenceSourceFromSample, writeReferenceDrag } from './shotReference';

const PAGE_SIZE = 20;
const STAGE_LABEL: Record<string, string> = { opening: '开头', middle: '中段', ending: '结尾' };
const TYPE_LABEL: Record<string, string> = {
  question: '疑问',
  exclamation: '感叹',
  imperative: '祈使',
  statement: '陈述',
};
const STAGE_OPTIONS = [
  { value: '', label: '全部阶段' },
  { value: 'opening', label: '开头' },
  { value: 'middle', label: '中段' },
  { value: 'ending', label: '结尾' },
];
const TYPE_OPTIONS = [
  { value: '', label: '全部句式' },
  { value: 'question', label: '疑问' },
  { value: 'exclamation', label: '感叹' },
  { value: 'imperative', label: '祈使' },
  { value: 'statement', label: '陈述' },
];
const QUESTION_OPTIONS = [
  { value: '', label: '是否提问：不限' },
  { value: 'true', label: '有提问' },
  { value: 'false', label: '无提问' },
];
const PRICE_OPTIONS = [
  { value: '', label: '含价格：不限' },
  { value: 'true', label: '含价格' },
  { value: 'false', label: '不含价格' },
];
const SORT_OPTIONS = [
  { value: 'cost', label: '按消耗' },
  { value: 'rate3s', label: '按 3s 播放率' },
  { value: 'rate5s', label: '按 5s 播放率' },
  { value: 'rate10s', label: '按 10s 播放率' },
];

interface Filters {
  segment: string;
  stage: string;
  technique: string;
  functionTag: string;
  sentenceType: string;
  isQuestion: string;
  hasPrice: string;
  emotion: string;
  sort: string;
}

const EMPTY_FILTERS: Filters = {
  segment: '',
  stage: '',
  technique: '',
  functionTag: '',
  sentenceType: '',
  isQuestion: '',
  hasPrice: '',
  emotion: '',
  sort: 'cost',
};

function withAll(first: string, values?: string[]) {
  return [{ value: '', label: first }, ...(values ?? []).map((v) => ({ value: v, label: v }))];
}

export default function ReferenceSearchPanel({
  onInsert,
}: {
  /** 把句子插到写作台末尾一行（标「参考」）；不传则不显示插入按钮 */
  onInsert?: (sample: ScriptReferenceSentenceOut) => void;
} = {}) {
  const navigate = useNavigate();
  const facetsQ = useScriptReferenceFacets();
  const [filters, setFilters] = useState<Filters>(EMPTY_FILTERS);
  const [keywordInput, setKeywordInput] = useState('');
  const [keyword, setKeyword] = useState('');
  const [page, setPage] = useState(1);

  const setFilter = (key: keyof Filters, value: string) => {
    setFilters((prev) => ({ ...prev, [key]: value }));
    setPage(1);
  };

  const params = useMemo(() => {
    const out: Record<string, unknown> = { sort: filters.sort, page, pageSize: PAGE_SIZE };
    if (keyword) out.q = keyword;
    if (filters.segment) out.segment = filters.segment;
    if (filters.stage) out.stage = filters.stage;
    if (filters.technique) out.technique = filters.technique;
    if (filters.functionTag) out.functionTag = filters.functionTag;
    if (filters.sentenceType) out.sentenceType = filters.sentenceType;
    if (filters.isQuestion) out.isQuestion = filters.isQuestion === 'true';
    if (filters.hasPrice) out.hasPrice = filters.hasPrice === 'true';
    if (filters.emotion) out.emotion = filters.emotion;
    return out;
  }, [filters, keyword, page]);

  const listQ = useScriptReferenceSentences(params);
  const facets = facetsQ.data;
  const data = listQ.data;
  const items = data?.items ?? [];
  const total = data?.total ?? 0;
  const pages = Math.max(1, Math.ceil(total / PAGE_SIZE));

  return (
    <section
      aria-label="找参考"
      className="flex flex-col gap-3 rounded-xl border border-line bg-panel p-3"
    >
      <div className="flex items-center justify-between gap-2">
        <h2 className="text-sm font-medium text-ink">找参考</h2>
        <Select
          aria-label="排序"
          value={filters.sort}
          onChange={(e) => setFilter('sort', e.target.value)}
          options={SORT_OPTIONS}
        />
      </div>
      <form
        className="flex items-center gap-1.5"
        onSubmit={(e) => {
          e.preventDefault();
          setKeyword(keywordInput.trim());
          setPage(1);
        }}
      >
        <TextInput
          value={keywordInput}
          onChange={(e) => setKeywordInput(e.target.value)}
          placeholder="搜句子关键词"
          aria-label="句子关键词"
          maxLength={100}
          className="min-w-0 flex-1"
        />
        <Button size="sm" type="submit">
          搜
        </Button>
      </form>
      <div className="grid grid-cols-2 gap-1.5">
        <Select
          aria-label="段落"
          value={filters.segment}
          onChange={(e) => setFilter('segment', e.target.value)}
          options={withAll('全部段落', facets?.segments)}
        />
        <Select
          aria-label="阶段"
          value={filters.stage}
          onChange={(e) => setFilter('stage', e.target.value)}
          options={STAGE_OPTIONS}
        />
        <Select
          aria-label="手法"
          value={filters.technique}
          onChange={(e) => setFilter('technique', e.target.value)}
          options={withAll('全部手法', facets?.techniques)}
        />
        <Select
          aria-label="镜头功能"
          value={filters.functionTag}
          onChange={(e) => setFilter('functionTag', e.target.value)}
          options={withAll('全部功能', facets?.functionTags)}
        />
        <Select
          aria-label="句式"
          value={filters.sentenceType}
          onChange={(e) => setFilter('sentenceType', e.target.value)}
          options={TYPE_OPTIONS}
        />
        <Select
          aria-label="情绪词"
          value={filters.emotion}
          onChange={(e) => setFilter('emotion', e.target.value)}
          options={withAll('全部情绪词', facets?.emotions)}
        />
        <Select
          aria-label="是否提问"
          value={filters.isQuestion}
          onChange={(e) => setFilter('isQuestion', e.target.value)}
          options={QUESTION_OPTIONS}
        />
        <Select
          aria-label="是否含价格"
          value={filters.hasPrice}
          onChange={(e) => setFilter('hasPrice', e.target.value)}
          options={PRICE_OPTIONS}
        />
      </div>

      {listQ.isLoading ? (
        <Skeleton className="h-24 w-full" />
      ) : items.length === 0 ? (
        <p className="text-meta text-ink-mute">没有匹配的句子</p>
      ) : (
        <div className="flex flex-col gap-2">
          {items.map((s, i) => (
            <article
              key={(s.reportId ?? '') + '-' + (s.sentenceIndex ?? i)}
              draggable
              onDragStart={(e) => {
                const ref = referenceSourceFromSample(s);
                if (ref) writeReferenceDrag(e.dataTransfer, ref);
              }}
              className="rounded-lg border border-line-soft bg-panel-soft/40 p-2"
            >
              <p className="text-body text-ink">{s.text}</p>
              <div className="mt-1 flex flex-wrap items-center gap-1 text-meta text-ink-mute">
                <Chip>{s.segmentLabel || '未标段落'}</Chip>
                {s.stage && <Chip>{STAGE_LABEL[s.stage] ?? s.stage}</Chip>}
                <Chip>{TYPE_LABEL[s.sentenceType ?? ''] ?? s.sentenceType}</Chip>
                {s.isQuestion && <Chip>提问</Chip>}
                {s.hasPrice && <Chip>含价格</Chip>}
                {(s.emotionWords ?? []).map((w) => (
                  <Chip key={w}>{w}</Chip>
                ))}
              </div>
              {((s.techniques?.length ?? 0) > 0 || (s.functionTags?.length ?? 0) > 0) && (
                <p className="mt-1 text-meta text-ink-mute">
                  {s.techniques?.length ? `手法 ${s.techniques.join(' / ')}` : ''}
                  {s.techniques?.length && s.functionTags?.length ? ' · ' : ''}
                  {s.functionTags?.length ? `功能 ${s.functionTags.join(' / ')}` : ''}
                </p>
              )}
              <div className="mt-1 flex flex-wrap items-center justify-between gap-2 text-meta text-ink-mute">
                <span>
                  {s.itemTitle || '—'}
                  {s.matched ? ` · 消耗 ${money(s.cost)} · 3s ${pct(s.rate3s)}` : ' · 无投放数据'}
                </span>
                <span className="flex shrink-0 items-center gap-2">
                  {onInsert && (
                    <Button size="sm" variant="ghost" onClick={() => onInsert(s)}>
                      插入
                    </Button>
                  )}
                  <button
                    type="button"
                    className="text-primary-deep underline underline-offset-2"
                    onClick={() =>
                      navigate(
                        '/teardown/items/' +
                          encodeURIComponent(s.itemId ?? '') +
                          '?report=' +
                          encodeURIComponent(s.reportId ?? ''),
                      )
                    }
                  >
                    原报告
                  </button>
                </span>
              </div>
            </article>
          ))}
        </div>
      )}

      {data && (
        <div className="flex items-center justify-between gap-2 text-meta text-ink-mute">
          <span>
            共 {total} 条 · 统计 {data.startDate} ~ {data.endDate}
          </span>
          {pages > 1 && (
            <span className="flex items-center gap-1">
              <Button
                size="sm"
                variant="ghost"
                disabled={page <= 1}
                onClick={() => setPage((p) => Math.max(1, p - 1))}
              >
                上一页
              </Button>
              <span>
                {page}/{pages}
              </span>
              <Button
                size="sm"
                variant="ghost"
                disabled={page >= pages}
                onClick={() => setPage((p) => Math.min(pages, p + 1))}
              >
                下一页
              </Button>
            </span>
          )}
        </div>
      )}
    </section>
  );
}

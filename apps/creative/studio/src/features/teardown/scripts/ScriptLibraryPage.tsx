import { useEffect, useMemo, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { CopyPlus, Plus, SearchX } from 'lucide-react';
import {
  Button,
  Chip,
  EmptyState,
  ErrorState,
  FormField,
  Modal,
  PageHeader,
  Panel,
  SearchInput,
  Select,
  Skeleton,
  TextInput,
} from '@/shared/ui';
import { useCan } from '@/shared/access';
import { toast } from '@/shared/lib/toast';
import {
  useCopyCreativeScript,
  useCreateCreativeScript,
  useCreativeScripts,
} from '@app/entities/teardown/api/teardown.queries';
import { formatDateTime } from '@app/entities/teardown/model/format';
import type { CreativeScriptOut } from '@/shared/api/schema';
import { TeardownShell } from '@app/features/teardown/ui/TeardownShell';
import ModuleLibrary from './ModuleLibrary';
import { defaultRange, money, pct } from './scriptFormat';

type StatusKey = 'draft' | 'pending_review' | 'changes_requested' | 'approved';
type Tone = 'default' | 'primary' | 'warn' | 'ok';

const STATUS_TABS: { value: string; label: string }[] = [
  { value: '', label: '全部' },
  { value: 'draft', label: '草稿' },
  { value: 'pending_review', label: '待审' },
  { value: 'changes_requested', label: '需改' },
  { value: 'approved', label: '通过' },
];

const STATUS_META: Record<StatusKey, { label: string; tone: Tone }> = {
  draft: { label: '草稿', tone: 'default' },
  pending_review: { label: '待审', tone: 'primary' },
  changes_requested: { label: '需改', tone: 'warn' },
  approved: { label: '通过', tone: 'ok' },
};

const SORT_OPTIONS = [
  { value: 'fix', label: '需改优先' },
  { value: 'time', label: '最近更新' },
  { value: 'cost', label: '消耗' },
  { value: 'rate3s', label: '3s 播放率' },
  { value: 'rate5s', label: '5s 播放率' },
  { value: 'rate10s', label: '10s 播放率' },
];

const PAGE_SIZE = 20;

function statusMeta(status: string | undefined): { label: string; tone: Tone } {
  return STATUS_META[(status ?? 'draft') as StatusKey] ?? STATUS_META.draft;
}

function firstLine(item: CreativeScriptOut): string {
  for (const shot of item.body?.shots ?? []) {
    const text = (shot.voiceover ?? '').trim();
    if (text) return text;
  }
  return '';
}

function segmentsOf(item: CreativeScriptOut): string[] {
  const out: string[] = [];
  for (const shot of item.body?.shots ?? []) {
    const seg = (shot.segment ?? '').trim();
    if (seg && !out.includes(seg)) out.push(seg);
  }
  return out;
}

/** 脚本级效果文案：没有关联成片 / 有数据 / 部分关联（标注「关联 n 条，不代表全部投放」）。 */
function effectLines(item: CreativeScriptOut): { primary: string; note: string } {
  const e = item.effect;
  const count = item.videoCount ?? 0;
  if (count === 0 || !e) return { primary: '未关联成片', note: '' };
  const matched = e.matchedCount ?? 0;
  if (matched === 0) {
    return { primary: '关联成片暂无投放数据', note: '关联 ' + count + ' 条，不代表全部投放' };
  }
  const parts = [money(e.cost)];
  if (e.rate3s != null) parts.push('3s ' + pct(e.rate3s));
  if (e.passBase) parts.push('达标 ' + e.passed + '/' + e.passBase);
  const note =
    matched < count
      ? '关联 ' + count + ' 条，不代表全部投放'
      : '关联 ' + count + ' 条 · ' + e.startDate + ' ~ ' + e.endDate;
  return { primary: parts.join(' · '), note };
}

function ScriptRow({
  item,
  onOpen,
  onCopy,
  copying,
  canCopy,
}: {
  item: CreativeScriptOut;
  onOpen: () => void;
  onCopy: () => void;
  copying: boolean;
  canCopy: boolean;
}) {
  const meta = statusMeta(item.status);
  const line = firstLine(item);
  const segs = segmentsOf(item);
  const eff = effectLines(item);
  return (
    <article className="flex items-start gap-3 border-b border-line-soft p-3.5 last:border-b-0">
      <div className="min-w-0 flex-1">
        <button
          type="button"
          onClick={onOpen}
          className="line-clamp-1 rounded-xs text-left text-xs font-medium text-ink hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/70"
        >
          {item.title || '未命名脚本'}
        </button>
        <p className="mt-1 flex flex-wrap items-center gap-x-2 gap-y-0.5 text-meta text-ink-mute">
          <Chip tone={meta.tone}>{meta.label}</Chip>
          <span>{item.category || '未分类'}</span>
          <span>{item.ownerName || '—'}</span>
          <span>更新 {formatDateTime(item.updatedAt)}</span>
        </p>
        <p className="mt-1.5 line-clamp-1 text-meta text-ink-soft">
          {line || '（还没写台词）'}
        </p>
        <p className="mt-1 flex flex-wrap items-center gap-x-2 text-meta">
          <span className={item.videoCount ? 'text-ink-soft' : 'text-ink-mute'}>{eff.primary}</span>
          {eff.note && <span className="text-ink-mute">{eff.note}</span>}
        </p>
        {segs.length > 0 && (
          <div className="mt-1.5 flex flex-wrap gap-1">
            {segs.map((seg) => (
              <Chip key={seg}>{seg}</Chip>
            ))}
          </div>
        )}
      </div>
      <div className="flex shrink-0 items-center gap-1.5">
        <Button size="sm" onClick={onOpen}>
          打开
        </Button>
        <Button
          size="sm"
          variant="ghost"
          icon={<CopyPlus size={13} />}
          loading={copying}
          disabled={!canCopy}
          title={!canCopy ? '需要拆解权限' : undefined}
          onClick={onCopy}
        >
          复制改写
        </Button>
      </div>
    </article>
  );
}

export default function ScriptLibraryPage() {
  const navigate = useNavigate();
  const canAnalyze = useCan('teardown:analyze');
  const [status, setStatus] = useState('');
  const [scope, setScope] = useState<'all' | 'mine'>('all');
  const [hasVideos, setHasVideos] = useState('');
  const [sort, setSort] = useState('fix');
  const [keyword, setKeyword] = useState('');
  const [appliedQ, setAppliedQ] = useState('');
  const [page, setPage] = useState(1);
  const [view, setView] = useState<'scripts' | 'modules'>('scripts');
  const [createOpen, setCreateOpen] = useState(false);
  const [newTitle, setNewTitle] = useState('');
  const range = useMemo(() => defaultRange(), []);

  useEffect(() => {
    const timer = window.setTimeout(() => setAppliedQ(keyword.trim()), 250);
    return () => window.clearTimeout(timer);
  }, [keyword]);

  const params = useMemo<Record<string, unknown>>(() => {
    const p: Record<string, unknown> = {
      sort,
      page,
      pageSize: PAGE_SIZE,
      startDate: range.startDate,
      endDate: range.endDate,
    };
    if (status) p.status = status;
    if (scope === 'mine') p.scope = 'mine';
    if (hasVideos) p.hasVideos = hasVideos === 'true';
    if (appliedQ) p.q = appliedQ;
    return p;
  }, [status, scope, hasVideos, sort, page, appliedQ, range]);

  const listQ = useCreativeScripts(params);
  const create = useCreateCreativeScript();
  const copy = useCopyCreativeScript();
  const [copyingId, setCopyingId] = useState('');
  const items = listQ.data?.items ?? [];
  const total = listQ.data?.total ?? 0;
  // 筛出来 0 条和真的一篇都没有是两回事：前者要给「清除筛选」，不能诱导去新建
  const hasFilter = Boolean(status || scope === 'mine' || hasVideos || appliedQ);
  const clearFilters = () => {
    setStatus('');
    setScope('all');
    setHasVideos('');
    setKeyword('');
    setAppliedQ('');
    setPage(1);
  };

  const openScript = (id: string) => navigate('/teardown/scripts/' + encodeURIComponent(id));

  // 先问标题再建：以前点一下就落一条「未命名脚本」草稿，新手试玩会留下删不掉的空脚本
  const openCreate = () => {
    setNewTitle('');
    setCreateOpen(true);
  };

  const createScript = async () => {
    try {
      const res = await create.mutateAsync({
        title: newTitle.trim(),
        body: {
          shots: [
            { index: 1, segment: '', durationSec: 5, speaker: '', voiceover: '', visualPrompt: '' },
          ],
        },
      });
      setCreateOpen(false);
      openScript(res.id);
    } catch (e) {
      toast(e instanceof Error ? e.message : '新建失败', 'error');
    }
  };

  const copyScript = async (id: string) => {
    setCopyingId(id);
    try {
      const res = await copy.mutateAsync(id);
      toast('已复制成新草稿', 'success');
      openScript(res.id);
    } catch (e) {
      toast(e instanceof Error ? e.message : '复制失败', 'error');
    } finally {
      setCopyingId('');
    }
  };

  return (
    <TeardownShell>
      <PageHeader
        title="脚本库"
        meta={view === 'scripts' ? <span>共 {total} 条</span> : undefined}
        actions={
          view === 'scripts' ? (
            <Button
              size="sm"
              variant="primary"
              icon={<Plus size={13} />}
              disabled={!canAnalyze}
              title={!canAnalyze ? '需要拆解权限' : undefined}
              onClick={openCreate}
            >
              新建脚本
            </Button>
          ) : undefined
        }
      />

      <div className="mb-3 flex items-center gap-1">
        {(
          [
            { key: 'scripts', label: '脚本' },
            { key: 'modules', label: '段落模块' },
          ] as const
        ).map((tab) => (
          <button
            key={tab.key}
            type="button"
            aria-pressed={view === tab.key}
            onClick={() => setView(tab.key)}
            className={
              'rounded-full border px-3 py-1 text-meta transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/70 ' +
              (view === tab.key
                ? 'border-ink bg-panel-soft text-ink'
                : 'border-line-soft text-ink-mute hover:text-ink')
            }
          >
            {tab.label}
          </button>
        ))}
        <button
          type="button"
          onClick={() => navigate('/teardown/scripts/openings')}
          className="rounded-full border border-line-soft px-3 py-1 text-meta text-ink-mute transition-colors hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/70"
        >
          开头实验室
        </button>
      </div>

      {view === 'modules' ? (
        <ModuleLibrary />
      ) : (
        <>
      <Panel className="mb-3 p-3">
        <div className="flex flex-wrap items-center gap-2">
          <div className="flex items-center gap-1">
            {STATUS_TABS.map((tab) => (
              <button
                key={tab.value || 'all'}
                type="button"
                aria-pressed={status === tab.value}
                onClick={() => {
                  setStatus(tab.value);
                  setPage(1);
                }}
                className={
                  'rounded-full border px-2.5 py-1 text-meta transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/70 ' +
                  (status === tab.value
                    ? 'border-ink bg-panel-soft text-ink'
                    : 'border-line-soft text-ink-mute hover:text-ink')
                }
              >
                {tab.label}
              </button>
            ))}
          </div>
          <Select
            aria-label="范围"
            value={scope}
            onChange={(e) => {
              setScope(e.target.value === 'mine' ? 'mine' : 'all');
              setPage(1);
            }}
            options={[
              { value: 'all', label: '全部人' },
              { value: 'mine', label: '我的' },
            ]}
          />
          <Select
            aria-label="有无关联成片"
            value={hasVideos}
            onChange={(e) => {
              setHasVideos(e.target.value);
              setPage(1);
            }}
            options={[
              { value: '', label: '有无关联成片' },
              { value: 'true', label: '有关联成片' },
              { value: 'false', label: '未关联成片' },
            ]}
          />
          <Select
            aria-label="排序"
            value={sort}
            onChange={(e) => {
              setSort(e.target.value);
              setPage(1);
            }}
            options={SORT_OPTIONS}
          />
          <SearchInput
            aria-label="搜标题或台词"
            placeholder="搜标题或台词"
            value={keyword}
            onChange={(e) => {
              setKeyword(e.target.value);
              setPage(1);
            }}
            wrapperClassName="min-w-44 flex-1"
          />
        </div>
      </Panel>

      {listQ.isLoading ? (
        <div className="flex flex-col gap-2.5">
          {Array.from({ length: 3 }).map((_, i) => (
            <Skeleton key={i} className="h-20 w-full" />
          ))}
        </div>
      ) : listQ.isError ? (
        <ErrorState title="脚本库加载失败" error={listQ.error} onRetry={() => void listQ.refetch()} />
      ) : items.length === 0 ? (
        <Panel>
          {hasFilter ? (
            <EmptyState
              icon={<SearchX size={26} />}
              title="没有符合条件的脚本"
              description="换个关键词，或清除筛选条件再看看。"
              action={<Button onClick={clearFilters}>清除筛选</Button>}
            />
          ) : (
            <EmptyState
              icon={<CopyPlus size={26} />}
              title="还没有脚本"
              description="点右上角「新建脚本」，或者到拆解报告里引用一段再来写。"
              action={
                canAnalyze ? (
                  <Button variant="primary" onClick={openCreate}>
                    新建脚本
                  </Button>
                ) : undefined
              }
            />
          )}
        </Panel>
      ) : (
        <Panel className="overflow-hidden p-0">
          {items.map((item) => (
            <ScriptRow
              key={item.id}
              item={item}
              onOpen={() => openScript(item.id)}
              onCopy={() => void copyScript(item.id)}
              copying={copyingId === item.id}
              canCopy={canAnalyze}
            />
          ))}
        </Panel>
      )}

      {total > PAGE_SIZE && (
        <div className="mt-3 flex items-center justify-between text-meta text-ink-mute">
          <span>
            第 {page} / {Math.max(1, Math.ceil(total / PAGE_SIZE))} 页 · 共 {total} 条
          </span>
          <div className="flex items-center gap-1.5">
            <Button size="sm" disabled={page <= 1} onClick={() => setPage(page - 1)}>
              上一页
            </Button>
            <Button
              size="sm"
              disabled={page >= Math.ceil(total / PAGE_SIZE)}
              onClick={() => setPage(page + 1)}
            >
              下一页
            </Button>
          </div>
        </div>
      )}
        </>
      )}

      <Modal
        open={createOpen}
        onClose={() => {
          if (!create.isPending) setCreateOpen(false);
        }}
        title="新建脚本"
        width={460}
      >
        <form
          className="flex flex-col gap-3 p-4.5"
          onSubmit={(e) => {
            e.preventDefault();
            void createScript();
          }}
        >
          <FormField label="脚本标题" htmlFor="new-script-title" hint="留空则是「未命名脚本」">
            <TextInput
              id="new-script-title"
              value={newTitle}
              onChange={(e) => setNewTitle(e.target.value)}
              placeholder="例如：新鲜猎奇开头-聚拢文胸脚本"
              maxLength={160}
            />
          </FormField>
          <p className="text-meta text-ink-mute">创建后进入写作台填分类和分镜；标题之后也随时能改。</p>
          <div className="flex justify-end gap-2">
            <Button variant="ghost" disabled={create.isPending} onClick={() => setCreateOpen(false)}>
              取消
            </Button>
            <Button type="submit" variant="primary" loading={create.isPending}>
              创建草稿
            </Button>
          </div>
        </form>
      </Modal>
    </TeardownShell>
  );
}

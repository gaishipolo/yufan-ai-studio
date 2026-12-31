import { useEffect, useMemo, useRef, useState } from 'react';
import { useBlocker, useNavigate, useParams } from 'react-router-dom';
import { ArrowLeft, Plus, Save, Trash2 } from 'lucide-react';
import {
  Button,
  Chip,
  ConfirmDialog,
  ErrorState,
  Notice,
  PageHeader,
  Panel,
  Select,
  Skeleton,
  TextInput,
} from '@/shared/ui';
import { useCan, useSubject } from '@/shared/access';
import { toast } from '@/shared/lib/toast';
import {
  useCreateScriptTask,
  useCreativeScript,
  useLinkScriptVideos,
  useReviewCreativeScript,
  useScriptDuplicateCheck,
  useSubmitCreativeScript,
  useTagGroups,
  useUnlinkScriptVideo,
  useUpdateCreativeScript,
  useUpdateScriptTask,
} from '@app/entities/teardown/api/teardown.queries';
import { formatDateTime } from '@app/entities/teardown/model/format';
import type {
  CreativeScriptOut,
  CreativeScriptShotReferenceIn,
  DuplicateMatchOut,
  ScriptFormulaOut,
  ScriptReferenceSentenceOut,
} from '@/shared/api/schema';
import FunctionSamplesPanel from './FunctionSamplesPanel';
import OpeningComparisonPanel from './OpeningComparisonPanel';
import ReferenceSearchPanel from './ReferenceSearchPanel';
import ShotReferencePanel from './ShotReferencePanel';
import StructureFormulaPanel from './StructureFormulaPanel';
import { defaultRange, money, pct } from './scriptFormat';
import {
  legacyReferenceSources,
  readReferenceDrag,
  referenceSourceFromApi,
  referenceSourceFromSample,
  type ShotReferenceSource,
} from './shotReference';

const FALLBACK_SEGMENTS = [
  '场景钩子',
  '对比悬念',
  '痛点共情',
  '引出产品',
  '实测演示',
  '产品介绍',
  '场景痛点',
  '卖点强化',
  '信任背书',
  '价格福利',
  '引导直播间',
  '限时活动',
  '结尾收束',
];
const FALLBACK_CATEGORIES = [
  '口播',
  '剧情',
  '实测对比',
  '反差',
  '开箱测评',
  '伪实拍',
  '混剪',
  '场景种草',
  '其他',
];

interface ShotDraft {
  index: number;
  segment: string;
  durationSec: number;
  speaker: string;
  voiceover: string;
  visualPrompt: string;
  /** 从句式样本插入的行标「参考」；改写完由编导清除 */
  reference: boolean;
  /** 这一行左侧显示的参考来源（报告段落 / 镜头）；空 = 暂无参考 */
  referenceSource: ShotReferenceSource | null;
}

const inputCls =
  'w-full min-w-0 rounded-lg border border-line bg-panel px-3 py-2 text-body text-ink outline-none transition-colors placeholder:text-ink-mute hover:border-primary/50 focus:border-primary focus:ring-2 focus:ring-primary/70';
const dateCls =
  'rounded-lg border border-line bg-panel px-2 py-1 text-meta text-ink outline-none focus:border-primary focus:ring-2 focus:ring-primary/70';

const STATUS_LABEL: Record<string, string> = {
  draft: '草稿',
  pending_review: '待审',
  changes_requested: '需改',
  approved: '通过',
};

type TaskKind = 'shoot' | 'edit';
type TaskStatus = 'queued' | 'in_progress' | 'submitted' | 'cancelled';
type RefTab = 'search' | 'samples' | 'formula';
const REF_TABS: { key: RefTab; label: string }[] = [
  { key: 'search', label: '找参考' },
  { key: 'samples', label: '句式样本' },
  { key: 'formula', label: '结构公式' },
];
const TASK_KINDS: { value: TaskKind; label: string }[] = [
  { value: 'shoot', label: '拍摄 · AI 生成' },
  { value: 'edit', label: '剪辑 · 混剪工作台' },
];
const TASK_STATUSES: TaskStatus[] = ['queued', 'in_progress', 'submitted', 'cancelled'];

function taskKindLabel(kind: string | undefined): string {
  return TASK_KINDS.find((k) => k.value === kind)?.label ?? '拍摄 · AI 生成';
}

function taskStatusLabel(kind: string | undefined, status: string | undefined): string {
  if (status === 'queued') return kind === 'edit' ? '待剪辑' : '待拍';
  if (status === 'in_progress') return kind === 'edit' ? '剪辑中' : '拍摄中';
  if (status === 'submitted') return '已交片';
  if (status === 'cancelled') return '已取消';
  return status ?? '';
}

function taskStatusOptions(kind: string | undefined) {
  return TASK_STATUSES.map((value) => ({ value, label: taskStatusLabel(kind, value) }));
}

function shotFromApi(
  shot: {
    index?: number;
    segment?: string;
    durationSec?: number;
    speaker?: string;
    voiceover?: string;
    visualPrompt?: string;
    reference?: boolean;
    referenceSource?: CreativeScriptShotReferenceIn | null;
  },
  fallbackIndex: number,
): ShotDraft {
  return {
    index: shot.index ?? fallbackIndex,
    segment: shot.segment ?? '',
    durationSec: shot.durationSec ?? 3,
    speaker: shot.speaker ?? '',
    voiceover: shot.voiceover ?? '',
    visualPrompt: shot.visualPrompt ?? '',
    reference: Boolean(shot.reference),
    referenceSource: referenceSourceFromApi(shot.referenceSource),
  };
}

function blankShot(index: number): ShotDraft {
  return {
    index,
    segment: '',
    durationSec: 5,
    speaker: '',
    voiceover: '',
    visualPrompt: '',
    reference: false,
    referenceSource: null,
  };
}

function fromData(data: CreativeScriptOut): ShotDraft[] {
  // 旧版「按报告生成骨架」只在脚本级 references 里存了段落引用，这里回填到对应行
  const legacy = legacyReferenceSources(data);
  const shots = (data.body?.shots ?? []).map((s, i) => {
    const draft = shotFromApi(s, i + 1);
    return draft.referenceSource ? draft : { ...draft, referenceSource: legacy[i] ?? null };
  });
  return shots.length ? shots : [blankShot(1)];
}

function groupNames(
  groups:
    | { name: string; tags?: { name: string; active?: boolean; sortOrder?: number }[] }[]
    | undefined,
  groupName: string,
  fallback: string[],
): string[] {
  const group = (groups ?? []).find((g) => g.name === groupName);
  const names = (group?.tags ?? [])
    .filter((t) => t.active !== false && t.name)
    .slice()
    .sort((a, b) => (a.sortOrder ?? 0) - (b.sortOrder ?? 0))
    .map((t) => t.name);
  const uniq = Array.from(new Set(names));
  return uniq.length ? uniq : fallback;
}

export default function ScriptDeskPage() {
  const { scriptId } = useParams();
  const navigate = useNavigate();
  const canManage = useCan('teardown:manage');
  const canAnalyze = useCan('teardown:analyze');
  const subject = useSubject();
  const [range, setRange] = useState(() => defaultRange());
  const rangeParams = useMemo<Record<string, unknown>>(
    () => ({ startDate: range.startDate, endDate: range.endDate }),
    [range],
  );
  const scriptQ = useCreativeScript(scriptId, rangeParams);
  const groupsQ = useTagGroups();
  const update = useUpdateCreativeScript();
  const link = useLinkScriptVideos();
  const unlink = useUnlinkScriptVideo();
  const submit = useSubmitCreativeScript();
  const review = useReviewCreativeScript();
  const createTask = useCreateScriptTask();
  const patchTask = useUpdateScriptTask();
  const [commentShot, setCommentShot] = useState('0');
  const [commentText, setCommentText] = useState('');
  const [taskKind, setTaskKind] = useState<TaskKind>('shoot');
  const [taskDue, setTaskDue] = useState('');
  const [taskNote, setTaskNote] = useState('');
  const [confirmRef, setConfirmRef] = useState(false);
  const [pendingFormula, setPendingFormula] = useState<ScriptFormulaOut | null>(null);

  const [title, setTitle] = useState('');
  const [category, setCategory] = useState('');
  const [shots, setShots] = useState<ShotDraft[]>([blankShot(1)]);
  const [dirty, setDirty] = useState(false);
  const [dragOverShot, setDragOverShot] = useState<number | null>(null);
  const [refTab, setRefTab] = useState<RefTab>('search');
  const [dupLines, setDupLines] = useState<
    { shotIndex: number; segment: string; voiceover: string }[]
  >([]);
  const [videoInput, setVideoInput] = useState('');
  const [linking, setLinking] = useState(false);
  const loadedForRef = useRef('');

  useEffect(() => {
    const data = scriptQ.data;
    if (!data || loadedForRef.current === data.id) return;
    loadedForRef.current = data.id;
    setTitle(data.title ?? '');
    setCategory(data.category ?? '');
    setShots(fromData(data));
    setDirty(false);
  }, [scriptQ.data]);

  // 有未保存改动时，关标签页/刷新前让浏览器弹一次确认
  useEffect(() => {
    if (!dirty) return undefined;
    const onBeforeUnload = (event: BeforeUnloadEvent) => {
      event.preventDefault();
      event.returnValue = '';
    };
    window.addEventListener('beforeunload', onBeforeUnload);
    return () => window.removeEventListener('beforeunload', onBeforeUnload);
  }, [dirty]);

  // 实时查重：台词改完防抖 500ms 再查，避免每敲一个字都请求
  useEffect(() => {
    const timer = window.setTimeout(() => {
      const lines = shots
        .map((s, idx) => ({
          shotIndex: idx + 1,
          segment: s.segment,
          voiceover: s.voiceover.trim(),
        }))
        .filter((line) => line.voiceover.length >= 4);
      setDupLines(lines);
    }, 500);
    return () => window.clearTimeout(timer);
  }, [shots]);

  const dupBody = useMemo(
    () =>
      scriptQ.data?.id && dupLines.length > 0
        ? { scriptId: scriptQ.data.id, lines: dupLines }
        : null,
    [scriptQ.data?.id, dupLines],
  );
  const dupQ = useScriptDuplicateCheck(dupBody);

  const segmentOptions = useMemo(() => {
    const names = groupNames(groupsQ.data, '结构段落名', FALLBACK_SEGMENTS);
    return [{ value: '', label: '未标段落' }, ...names.map((n) => ({ value: n, label: n }))];
  }, [groupsQ.data]);

  const categoryOptions = useMemo(() => {
    const names = groupNames(groupsQ.data, '创意形式', FALLBACK_CATEGORIES);
    return [{ value: '', label: '未分类' }, ...names.map((n) => ({ value: n, label: n }))];
  }, [groupsQ.data]);

  const data = scriptQ.data;
  // 有未保存修改时拦下所有站内跳转（返回列表 / 查看原报告 / 侧栏 / 浏览器后退），统一由确认框决定 proceed 或 reset
  const blocker = useBlocker(
    ({ currentLocation, nextLocation }) =>
      dirty && currentLocation.pathname !== nextLocation.pathname,
  );
  const isOwner = Boolean(data && subject.id === data.ownerId);
  // 后端 update_script 只允许作者本人改（管理权也不行）：前端编辑控件同口径。
  const canEdit = canManage && isOwner;

  const patchShot = (i: number, patch: Partial<ShotDraft>) => {
    setShots((prev) => prev.map((s, idx) => (idx === i ? { ...s, ...patch } : s)));
    setDirty(true);
  };
  const addShot = () => {
    setShots((prev) => [...prev, blankShot(prev.length + 1)]);
    setDirty(true);
  };
  const removeShot = (i: number) => {
    if (shots.length <= 1) return;
    setShots((prev) =>
      prev
        .filter((_, idx) => idx !== i)
        .map((s, idx) => ({ ...s, index: idx + 1 })),
    );
    setDirty(true);
  };

  const save = () => {
    if (!data) return;
    update.mutate(
      {
        id: data.id,
        body: {
          title: title.trim(),
          category,
          body: { shots: shots.map((s, i) => ({ ...s, index: i + 1 })) },
        },
      },
      {
        onSuccess: () => {
          setDirty(false);
          toast('已保存', 'success');
        },
        onError: (e) => toast(e instanceof Error ? e.message : '保存失败', 'error'),
      },
    );
  };

  const linkVideo = async () => {
    const vid = videoInput.trim();
    if (!vid || !data) return;
    setLinking(true);
    try {
      await link.mutateAsync({ id: data.id, videoIds: [vid] });
      setVideoInput('');
      toast('已关联成片', 'success');
    } catch (e) {
      toast(e instanceof Error ? e.message : '关联失败', 'error');
    } finally {
      setLinking(false);
    }
  };

  const unlinkVideo = async (videoId: string) => {
    if (!data) return;
    try {
      await unlink.mutateAsync({ id: data.id, videoId });
      toast('已解除关联', 'success');
    } catch (e) {
      toast(e instanceof Error ? e.message : '解除失败', 'error');
    }
  };

  const submitReview = async () => {
    if (!data) return;
    try {
      await submit.mutateAsync(data.id);
      setConfirmRef(false);
      toast('已提交审核', 'success');
    } catch (e) {
      toast(e instanceof Error ? e.message : '提交失败', 'error');
    }
  };

  // 仍带「参考」标记的行：先列出并确认一次，不硬拦着提交
  const refRows = shots
    .map((s, i) => (s.reference ? i + 1 : 0))
    .filter((n) => n > 0);
  const trySubmitReview = async () => {
    if (refRows.length > 0 && !confirmRef) {
      setConfirmRef(true);
      return;
    }
    await submitReview();
  };

  const applyFormula = (formula: ScriptFormulaOut) => {
    const preserved: Record<string, string[]> = {};
    shots.forEach((s) => {
      const prompt = s.visualPrompt.trim();
      if (!prompt) return;
      const key = s.segment || '';
      (preserved[key] ||= []).push(prompt);
    });
    const next: ShotDraft[] = [];
    for (const seg of formula.segments ?? []) {
      const label = seg.label ?? '';
      const segmentName = label === '未标段落' ? '' : label;
      const count = Math.max(1, Math.round(seg.avgShotCount ?? 1));
      const total = (seg.avgDurationSec ?? 0) > 0 ? (seg.avgDurationSec ?? 0) : count * 3;
      const per = Math.round((total / count) * 10) / 10;
      for (let k = 0; k < count; k += 1) {
        const poolBySeg = preserved[segmentName];
        const visualPrompt =
          poolBySeg && poolBySeg.length > 0 ? (poolBySeg.shift() as string) : '';
        next.push({
          index: next.length + 1,
          segment: segmentName,
          durationSec: per > 0 ? per : 3,
          speaker: '',
          voiceover: '',
          visualPrompt,
          reference: false,
          referenceSource: null,
        });
      }
    }
    if (next.length === 0) return;
    setShots(next);
    setDirty(true);
    setPendingFormula(null);
    toast('已套用骨架，台词已清空', 'success');
  };

  const requestFormula = (formula: ScriptFormulaOut) => {
    // 已有台词会被清空：先确认一次；没有台词直接套用
    if (shots.some((s) => s.voiceover.trim())) {
      setPendingFormula(formula);
      return;
    }
    applyFormula(formula);
  };

  const insertSample = (sample: ScriptReferenceSentenceOut) => {
    setShots((prev) => [
      ...prev,
      {
        ...blankShot(prev.length + 1),
        segment: sample.segmentLabel ?? '',
        voiceover: sample.text ?? '',
        reference: true,
        referenceSource: referenceSourceFromSample(sample),
      },
    ]);
    setDirty(true);
    toast('已插入到末尾一行，标为参考', 'success');
  };

  const doReview = async (action: 'approve' | 'request_changes') => {
    if (!data) return;
    const text = commentText.trim();
    try {
      await review.mutateAsync({
        id: data.id,
        body: {
          action,
          comments: text ? [{ shotIndex: Number(commentShot) || 0, text }] : [],
          note: '',
        },
      });
      setCommentText('');
      toast(action === 'approve' ? '已通过' : '已退回修改', 'success');
    } catch (e) {
      toast(e instanceof Error ? e.message : '审核失败', 'error');
    }
  };

  const dispatchTask = async () => {
    if (!data) return;
    try {
      await createTask.mutateAsync({
        id: data.id,
        body: { kind: taskKind, dueDate: taskDue, note: taskNote.trim() },
      });
      setTaskNote('');
      toast('已派发', 'success');
    } catch (e) {
      toast(e instanceof Error ? e.message : '派发失败', 'error');
    }
  };

  const changeTaskStatus = async (taskId: string, status: TaskStatus) => {
    if (!data) return;
    try {
      await patchTask.mutateAsync({ id: data.id, taskId, body: { status } });
      toast('任务状态已更新', 'success');
    } catch (e) {
      toast(e instanceof Error ? e.message : '更新失败', 'error');
    }
  };

  if (scriptQ.isLoading) {
    return (
      <div className="flex flex-col gap-3">
        <Skeleton className="h-10 w-60" />
        <Skeleton className="h-64 w-full" />
      </div>
    );
  }
  if (scriptQ.isError) {
    return (
      <ErrorState
        title="脚本加载失败"
        error={scriptQ.error}
        onRetry={() => void scriptQ.refetch()}
      />
    );
  }
  if (!data) return null;

  const effect = data.effect;
  const videos = data.videos ?? [];
  const comments = data.comments ?? [];
  const statusLogs = data.statusLogs ?? [];
  const references = data.references ?? [];
  const dupMatches: Record<number, DuplicateMatchOut[]> = {};
  for (const row of dupQ.data?.items ?? []) {
    const ms = row.matches ?? [];
    if (ms.length > 0) dupMatches[row.shotIndex ?? 0] = ms;
  }
  const tasks = data.tasks ?? [];
  const canDispatch = canManage && data.status === 'approved';
  const canSubmit =
    isOwner && canAnalyze && (data.status === 'draft' || data.status === 'changes_requested');
  const canReview = canManage && data.status === 'pending_review';

  return (
    <div className="flex flex-col gap-4">
      <PageHeader
        title="写作台"
        meta={
          <span className="flex items-center gap-2">
            <Chip>{STATUS_LABEL[data.status ?? 'draft'] ?? '草稿'}</Chip>
            <span>{data.ownerName || '—'}</span>
          </span>
        }
        actions={
          <div className="flex items-center gap-1.5">
            <Button
              size="sm"
              variant="ghost"
              className="xl:hidden"
              onClick={() =>
                document.getElementById('desk-refs')?.scrollIntoView({ behavior: 'smooth', block: 'start' })
              }
            >
              参考素材
            </Button>
            <Button size="sm" icon={<ArrowLeft size={13} />} onClick={() => navigate('/teardown/scripts')}>
              返回列表
            </Button>
            {canSubmit && (
              <Button
                size="sm"
                loading={submit.isPending}
                disabled={dirty}
                title={dirty ? '先保存再提交' : undefined}
                onClick={() => void trySubmitReview()}
              >
                提交审核
              </Button>
            )}
            <Button
              size="sm"
              variant="primary"
              icon={<Save size={13} />}
              loading={update.isPending}
              disabled={!canEdit || !dirty}
              title={!canEdit ? (canManage ? '只能编辑自己的脚本' : '需要管理权限') : undefined}
              onClick={save}
            >
              保存
            </Button>
          </div>
        }
      />

      {!canEdit && (
        <Notice tone="warning">
          {canManage
            ? '只读：只能编辑自己的脚本（后端仅允许作者本人保存）。'
            : '只读：修改脚本需要「管理权限」（teardown:manage）。'}
        </Notice>
      )}

      <div className="grid grid-cols-1 gap-4 xl:grid-cols-[320px_minmax(0,1fr)] xl:items-start">
        {/* 编辑区在 DOM 里排在参考区前面：窄屏视觉顺序与键盘 Tab 顺序一致，不会先跳进屏幕外的参考面板 */}
        <div className="order-1 flex min-w-0 flex-col gap-4 xl:order-2">
      {canSubmit && confirmRef && refRows.length > 0 && (
        <Notice tone="warning" title={`仍有 ${refRows.length} 行标为「参考」`}>
          <div className="flex flex-wrap items-center gap-2">
            <span>镜 {refRows.join('、镜 ')} 建议改写成自己的话再提交。</span>
            <Button
              size="sm"
              variant="primary"
              loading={submit.isPending}
              onClick={() => void submitReview()}
            >
              仍然提交
            </Button>
            <Button size="sm" onClick={() => setConfirmRef(false)}>
              返回修改
            </Button>
          </div>
        </Notice>
      )}

      {pendingFormula && (
        <Notice tone="warning" title="套用骨架会清空现有台词">
          <div className="flex flex-wrap items-center gap-2">
            <span>按「{pendingFormula.formula}」重排分镜，已写的拍摄要求会按段落保留。</span>
            <Button size="sm" variant="primary" onClick={() => applyFormula(pendingFormula)}>
              仍然套用
            </Button>
            <Button size="sm" onClick={() => setPendingFormula(null)}>
              取消
            </Button>
          </div>
        </Notice>
      )}

      {canReview && (
        <Panel className="flex flex-col gap-2">
          <h2 className="text-sm font-medium text-ink">审核</h2>
          <div className="flex flex-wrap items-center gap-2">
            <Select
              aria-label="批注对象"
              value={commentShot}
              onChange={(e) => setCommentShot(e.target.value)}
              options={[
                { value: '0', label: '整条脚本' },
                ...shots.map((_, i) => ({ value: String(i + 1), label: `镜 ${i + 1}` })),
              ]}
            />
            <TextInput
              value={commentText}
              onChange={(e) => setCommentText(e.target.value)}
              placeholder="批注（选填，落到所选分镜行）"
              aria-label="审核批注"
              maxLength={1000}
              className="min-w-60 flex-1"
            />
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <Button size="sm" variant="primary" loading={review.isPending} onClick={() => void doReview('approve')}>
              通过
            </Button>
            <Button size="sm" loading={review.isPending} onClick={() => void doReview('request_changes')}>
              退回修改
            </Button>
          </div>
        </Panel>
      )}

      {references.length > 0 && (
        <Panel className="flex flex-col gap-2">
          <h2 className="text-sm font-medium text-ink">引用（来自拆解报告）</h2>
          {references.map((ref, i) => (
            <div
              key={(ref.reportId ?? '') + '-' + i}
              className="flex flex-wrap items-center gap-x-2 gap-y-1 text-meta"
            >
              <Chip tone={ref.stale ? 'warn' : 'default'}>
                {ref.stale ? '已失效' : ref.kind === 'shot' ? '镜头' : '段落'}
              </Chip>
              <span className="text-ink-soft">{ref.label || '未命名'}</span>
              {ref.excerpt && <span className="line-clamp-1 text-ink-mute">{ref.excerpt}</span>}
              <span className="text-ink-mute">· {ref.itemTitle || '来源视频'}</span>
              {ref.itemId && ref.reportId && (
                <button
                  type="button"
                  className="text-primary-deep underline underline-offset-2"
                  onClick={() =>
                    navigate(
                      '/teardown/items/' +
                        encodeURIComponent(ref.itemId ?? '') +
                        '?report=' +
                        encodeURIComponent(ref.reportId ?? ''),
                    )
                  }
                >
                  查看原报告
                </button>
              )}
              {ref.stale && (
                <span className="text-warn-deep">报告已重拆，引用失效，请重新选择</span>
              )}
            </div>
          ))}
        </Panel>
      )}

      <Panel className="flex flex-col gap-3">
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-[1fr_180px]">
          <div className="flex flex-col gap-1">
            <span className="text-meta text-ink-mute">标题</span>
            <input
              aria-label="标题"
              value={title}
              onChange={(e) => {
                setTitle(e.target.value);
                setDirty(true);
              }}
              maxLength={160}
              placeholder="未命名脚本"
              disabled={!canEdit}
              className="w-full rounded-lg border border-line bg-panel px-3 py-2 text-title font-semibold text-ink outline-none transition-colors placeholder:text-ink-mute hover:border-primary/50 focus:border-primary focus:ring-2 focus:ring-primary/70"
            />
          </div>
          <div className="flex flex-col gap-1">
            <span className="text-meta text-ink-mute">分类（创意形式）</span>
            <Select
              aria-label="分类"
              block
              value={category}
              disabled={!canEdit}
              onChange={(e) => {
                setCategory(e.target.value);
                setDirty(true);
              }}
              options={categoryOptions}
            />
          </div>
        </div>

        <div className="flex flex-col gap-2.5">
          {shots.map((shot, i) => (
            <article
              key={shot.index + '-' + i}
              className="rounded-lg border border-line-soft bg-panel-soft/40 p-3"
            >
              {comments
                .filter((c) => c.shotIndex === i + 1)
                .map((c) => (
                  <p key={c.id} className="mb-2 border-l-2 border-warn pl-2 text-meta text-ink-soft">
                    批注：{c.text}
                    <span className="ml-2 text-ink-mute">{c.authorName || '—'}</span>
                  </p>
                ))}
              <div className="mb-2 flex flex-wrap items-center gap-2">
                <span className="text-meta font-medium text-ink">镜 {i + 1}</span>
                {shot.reference && (
                  <>
                    <Chip tone="warn">参考</Chip>
                    <Button
                      size="sm"
                      variant="ghost"
                      aria-label={`第 ${i + 1} 镜已改写`}
                      disabled={!canEdit}
                      onClick={() => patchShot(i, { reference: false })}
                    >
                      已改写
                    </Button>
                  </>
                )}
                <Select
                  aria-label={`第 ${i + 1} 镜段落`}
                  value={shot.segment}
                  disabled={!canEdit}
                  onChange={(e) => patchShot(i, { segment: e.target.value })}
                  options={segmentOptions}
                />
                <label className="flex items-center gap-1 text-meta text-ink-mute">
                  <input
                    type="number"
                    min={0}
                    step={0.5}
                    value={shot.durationSec}
                    disabled={!canEdit}
                    onChange={(e) => patchShot(i, { durationSec: Number(e.target.value) || 0 })}
                    aria-label={`第 ${i + 1} 镜时长（秒）`}
                    className="w-16 rounded-lg border border-line bg-panel px-2 py-1 text-meta text-ink outline-none focus:border-primary focus:ring-2 focus:ring-primary/70"
                  />
                  秒
                </label>
                <TextInput
                  value={shot.speaker}
                  disabled={!canEdit}
                  onChange={(e) => patchShot(i, { speaker: e.target.value })}
                  placeholder="说话人"
                  aria-label={`第 ${i + 1} 镜说话人`}
                  maxLength={40}
                  className="w-28"
                />
                <Button
                  size="sm"
                  variant="ghost"
                  icon={<Trash2 size={13} />}
                  disabled={!canEdit || shots.length <= 1}
                  onClick={() => removeShot(i)}
                >
                  删除
                </Button>
              </div>
              <div className="grid grid-cols-1 gap-3 lg:grid-cols-2">
                <div
                  onDragOver={(e) => {
                    if (!canEdit) return;
                    e.preventDefault();
                    if (e.dataTransfer) e.dataTransfer.dropEffect = 'copy';
                    setDragOverShot((cur) => (cur === i ? cur : i));
                  }}
                  onDragLeave={(e) => {
                    const next = e.relatedTarget as Node | null;
                    if (next && e.currentTarget.contains(next)) return;
                    setDragOverShot((cur) => (cur === i ? null : cur));
                  }}
                  onDrop={(e) => {
                    if (!canEdit) return;
                    e.preventDefault();
                    setDragOverShot(null);
                    const ref = readReferenceDrag(e.dataTransfer);
                    if (!ref) return;
                    patchShot(i, { referenceSource: ref });
                    toast('已设为这一镜的参考', 'success');
                  }}
                  className={
                    'min-w-0 rounded-lg ' +
                    (dragOverShot === i ? 'ring-2 ring-primary/60' : '')
                  }
                >
                  <ShotReferencePanel
                    shotIndex={i + 1}
                    reference={shot.referenceSource}
                    dragActive={dragOverShot === i}
                  />
                </div>
                <div className="min-w-0">
                  <textarea
                    rows={2}
                    value={shot.voiceover}
                    disabled={!canEdit}
                    onChange={(e) => patchShot(i, { voiceover: e.target.value })}
                    placeholder="台词（口播）"
                    aria-label={`第 ${i + 1} 镜台词`}
                    maxLength={2000}
                    className={inputCls}
                  />
                  {(dupMatches[i + 1] ?? []).length > 0 && (
                    <div className="mt-1.5 flex flex-wrap items-center gap-1.5 text-meta text-ink-mute">
                      <span>相似</span>
                      {(dupMatches[i + 1] ?? []).map((m, mi) => (
                        <Chip key={mi} tone="warn">
                          {m.kind === 'script'
                            ? `库内脚本《${m.scriptTitle || '未命名'}》第 ${m.shotIndex ?? 0} 镜`
                            : `拆解报告《${m.itemTitle || '参考视频'}》${m.segmentLabel || '未标段落'}`}
                          {' · '}
                          {Math.round((m.similarity ?? 0) * 100)}%
                        </Chip>
                      ))}
                    </div>
                  )}
                  <input
                    value={shot.visualPrompt}
                    disabled={!canEdit}
                    onChange={(e) => patchShot(i, { visualPrompt: e.target.value })}
                    placeholder="拍摄要求 / 画面"
                    aria-label={`第 ${i + 1} 镜拍摄要求`}
                    maxLength={2000}
                    className={inputCls + ' mt-2'}
                  />
                </div>
              </div>
            </article>
          ))}
        </div>

        <div>
          <Button size="sm" icon={<Plus size={13} />} disabled={!canEdit} onClick={addShot}>
            加一个分镜
          </Button>
        </div>
      </Panel>

      {(canDispatch || tasks.length > 0) && (
        <Panel className="flex flex-col gap-3">
          <h2 className="text-sm font-medium text-ink">派发任务</h2>
          {canDispatch && (
            <div className="flex flex-wrap items-center gap-2">
              <Select
                aria-label="执行方"
                value={taskKind}
                onChange={(e) => setTaskKind(e.target.value as TaskKind)}
                options={TASK_KINDS}
              />
              <input
                type="date"
                aria-label="截止日期"
                value={taskDue}
                onChange={(e) => setTaskDue(e.target.value)}
                className={dateCls}
              />
              <TextInput
                value={taskNote}
                onChange={(e) => setTaskNote(e.target.value)}
                placeholder="备注（选填）"
                aria-label="派发备注"
                maxLength={200}
                className="min-w-48 flex-1"
              />
              <Button
                size="sm"
                variant="primary"
                loading={createTask.isPending}
                onClick={() => void dispatchTask()}
              >
                派发
              </Button>
            </div>
          )}
          {tasks.length > 0 && (
            <div className="flex flex-col">
              {tasks.map((t, i) => {
                const kind = t.kind ?? 'shoot';
                const logs = t.logs ?? [];
                return (
                  <div
                    key={t.id ?? i}
                    className="flex flex-col gap-1 border-t border-line-soft py-2 first:border-t-0"
                  >
                    <div className="flex flex-wrap items-center gap-2 text-meta">
                      <Chip>{taskKindLabel(kind)}</Chip>
                      {canManage ? (
                        <Select
                          aria-label={`任务 ${i + 1} 状态`}
                          value={t.status ?? 'queued'}
                          disabled={patchTask.isPending}
                          onChange={(e) =>
                            void changeTaskStatus(t.id ?? '', e.target.value as TaskStatus)
                          }
                          options={taskStatusOptions(kind)}
                        />
                      ) : (
                        <Chip
                          tone={
                            t.status === 'submitted'
                              ? 'ok'
                              : t.status === 'cancelled'
                                ? 'default'
                                : 'warn'
                          }
                        >
                          {taskStatusLabel(kind, t.status)}
                        </Chip>
                      )}
                      <span className="text-ink-mute">
                        {t.dueDate ? `截止 ${t.dueDate}` : '未定截止'}
                      </span>
                      {t.note && <span className="text-ink-soft">{t.note}</span>}
                    </div>
                    {logs.length > 0 && (
                      <div className="flex flex-col gap-0.5">
                        {logs.map((lg) => (
                          <p key={lg.id} className="text-meta text-ink-mute">
                            {formatDateTime(lg.createdAt)} · {lg.actorName || '—'} ·{' '}
                            {lg.fromStatus
                              ? `${taskStatusLabel(kind, lg.fromStatus)} → ${taskStatusLabel(kind, lg.toStatus)}`
                              : `派发为${taskStatusLabel(kind, lg.toStatus)}`}
                            {lg.note ? ` · ${lg.note}` : ''}
                          </p>
                        ))}
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          )}
        </Panel>
      )}

      <Panel className="flex flex-col gap-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-sm font-medium text-ink">脚本级效果</h2>
          <div className="flex flex-wrap items-center gap-2 text-meta text-ink-mute">
            <span>关联成片聚合</span>
            <input
              type="date"
              aria-label="统计开始日期"
              value={range.startDate}
              onChange={(e) => setRange((r) => ({ ...r, startDate: e.target.value }))}
              className={dateCls}
            />
            <span>~</span>
            <input
              type="date"
              aria-label="统计结束日期"
              value={range.endDate}
              onChange={(e) => setRange((r) => ({ ...r, endDate: e.target.value }))}
              className={dateCls}
            />
          </div>
        </div>

        {effect && (effect.videoCount ?? 0) > 0 ? (
          <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-meta text-ink-soft">
            <span>
              关联 <b className="text-ink">{effect.videoCount}</b> 条
            </span>
            <span>
              消耗 <b className="text-ink">{money(effect.cost)}</b>
            </span>
            <span>
              3s 播放率 <b className="text-ink">{pct(effect.rate3s)}</b>
            </span>
            <span>
              5s {pct(effect.rate5s)} · 10s {pct(effect.rate10s)}
            </span>
            <span>
              达标{' '}
              <b className="text-ink">
                {effect.passed}/{effect.passBase}
              </b>
            </span>
            <span>
              ROI {effect.roi == null ? '—' : effect.roi.toFixed(2)}（仅展示，不参与排序）
            </span>
          </div>
        ) : (
          <p className="text-meta text-ink-mute">
            还没有关联成片：在下面填一个成片 ID 关联后，这里按区间聚合消耗、播放率与达标。
          </p>
        )}

        {effect && (effect.videoCount ?? 0) > 0 && (effect.matchedCount ?? 0) < (effect.videoCount ?? 0) && (
          <Notice tone="warning">
            关联 {effect.videoCount} 条，不代表全部投放（其中{' '}
            {(effect.videoCount ?? 0) - (effect.matchedCount ?? 0)} 条没有投放数据）。
          </Notice>
        )}

        <div className="flex flex-wrap items-center gap-2">
          <TextInput
            value={videoInput}
            onChange={(e) => setVideoInput(e.target.value)}
            placeholder="填柚柚兔成片 ID"
            aria-label="要关联的成片 ID"
            disabled={!canManage}
            className="w-64"
          />
          <Button
            size="sm"
            loading={linking}
            disabled={!canManage || !videoInput.trim()}
            onClick={() => void linkVideo()}
          >
            关联成片
          </Button>
          {videos.length > 0 && (
            <span className="text-meta text-ink-mute">区间 {effect?.startDate} ~ {effect?.endDate}</span>
          )}
        </div>
        <p className="text-meta text-ink-mute">
          成片 ID 去哪找：数据复盘 → 投放报表 → 素材「详情」底部的「系统视频 ID」（可一键复制），或任务进度里的视频 ID。
        </p>

        {videos.length > 0 && (
          <div className="flex flex-col">
            {videos.map((v) => (
              <div
                key={v.videoId}
                className="flex flex-wrap items-center gap-x-3 gap-y-1 border-t border-line-soft py-2 text-meta first:border-t-0"
              >
                <span className="font-medium text-ink">{v.fileName || v.videoId}</span>
                <span className="font-mono text-ink-mute">{v.videoId}</span>
                {v.authorName && <span className="text-ink-mute">{v.authorName}</span>}
                {v.launchStatusText && <span className="text-ink-mute">{v.launchStatusText}</span>}
                {v.matched ? (
                  <>
                    <span>消耗 {money(v.cost)}</span>
                    <span>3s {pct(v.rate3s)}</span>
                    <Chip tone={v.passed === true ? 'ok' : v.passed === false ? 'warn' : 'default'}>
                      {v.passed === true ? '达标' : v.passed === false ? '未达标' : '无消耗'}
                    </Chip>
                  </>
                ) : (
                  <Chip>无投放数据</Chip>
                )}
                <Button
                  size="sm"
                  variant="ghost"
                  disabled={!canManage || unlink.isPending}
                  onClick={() => void unlinkVideo(v.videoId)}
                >
                  解除
                </Button>
              </div>
            ))}
          </div>
        )}
      </Panel>

      <OpeningComparisonPanel
        scriptId={data.id}
        startDate={range.startDate}
        endDate={range.endDate}
      />

      <Panel className="flex flex-col gap-2">
        <h2 className="text-sm font-medium text-ink">批注与记录</h2>
        {comments.length > 0 ? (
          <div className="flex flex-col gap-1">
            {comments.map((c) => (
              <p key={c.id} className="border-l-2 border-line-soft pl-2 text-meta text-ink-soft">
                <span className="text-ink">{c.shotIndex ? `镜 ${c.shotIndex}` : '整条'}：</span>
                {c.text}
                <span className="ml-2 text-ink-mute">
                  {c.authorName || '—'} · {formatDateTime(c.createdAt)}
                </span>
              </p>
            ))}
          </div>
        ) : (
          <p className="text-meta text-ink-mute">还没有批注</p>
        )}
        {statusLogs.length > 0 && (
          <div className="mt-1 flex flex-col gap-0.5">
            {statusLogs.map((lg) => (
              <p key={lg.id} className="text-meta text-ink-mute">
                {formatDateTime(lg.createdAt)} · {lg.actorName || '—'} ·{' '}
                {STATUS_LABEL[lg.fromStatus ?? ''] ?? lg.fromStatus} →{' '}
                {STATUS_LABEL[lg.toStatus ?? ''] ?? lg.toStatus}
                {lg.note ? ` · ${lg.note}` : ''}
              </p>
            ))}
          </div>
        )}
      </Panel>
        </div>

        {/* 参考区放在编辑区之后：宽屏（xl）用 order-1 回到左列并吸顶，窄屏自然排在下面 */}
        <aside
          id="desk-refs"
          className="order-2 scroll-mt-4 xl:order-1 xl:sticky xl:top-4 xl:max-h-[calc(100vh-2rem)] xl:overflow-y-auto"
        >
          <div className="flex flex-col gap-3">
            <div className="flex items-center gap-1" role="tablist" aria-label="参考面板">
              {REF_TABS.map((tab) => (
                <button
                  key={tab.key}
                  type="button"
                  role="tab"
                  aria-selected={refTab === tab.key}
                  onClick={() => setRefTab(tab.key)}
                  className={
                    'rounded-full border px-3 py-1 text-meta transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/70 ' +
                    (refTab === tab.key
                      ? 'border-ink bg-panel-soft text-ink'
                      : 'border-line-soft text-ink-mute hover:text-ink')
                  }
                >
                  {tab.label}
                </button>
              ))}
            </div>
            {/* 三个面板常驻挂载、用 hidden 切换：切走再切回不丢筛选、关键词与页码 */}
            <div hidden={refTab !== 'search'}>
              <ReferenceSearchPanel onInsert={insertSample} />
            </div>
            <div hidden={refTab !== 'samples'}>
              <FunctionSamplesPanel onInsert={insertSample} />
            </div>
            <div hidden={refTab !== 'formula'}>
              <StructureFormulaPanel onApply={requestFormula} />
            </div>
          </div>
        </aside>
      </div>

      <ConfirmDialog
        open={blocker.state === 'blocked'}
        title="还有未保存的修改"
        description="离开后本次修改不会保留。"
        notice="可以先取消回到写作台点「保存」；放弃后改动将丢失。"
        noticeTone="info"
        confirmTone="danger"
        confirmLabel="放弃修改并离开"
        cancelLabel="继续编辑"
        onCancel={() => {
          if (blocker.state === 'blocked') blocker.reset();
        }}
        onConfirm={() => {
          if (blocker.state === 'blocked') blocker.proceed();
        }}
      />
    </div>
  );
}

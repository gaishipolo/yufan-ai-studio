import { useEffect, useMemo, useRef, useState } from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import { ArrowLeft, Plus, Save, Trash2 } from 'lucide-react';
import {
  Button,
  Chip,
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
  useCreativeScript,
  useLinkScriptVideos,
  useReviewCreativeScript,
  useSubmitCreativeScript,
  useTagGroups,
  useUnlinkScriptVideo,
  useUpdateCreativeScript,
} from '@app/entities/teardown/api/teardown.queries';
import { formatDateTime } from '@app/entities/teardown/model/format';
import type { CreativeScriptOut } from '@/shared/api/schema';
import { defaultRange, money, pct } from './scriptFormat';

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

function shotFromApi(
  shot: {
    index?: number;
    segment?: string;
    durationSec?: number;
    speaker?: string;
    voiceover?: string;
    visualPrompt?: string;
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
  };
}

function blankShot(index: number): ShotDraft {
  return { index, segment: '', durationSec: 5, speaker: '', voiceover: '', visualPrompt: '' };
}

function fromData(data: CreativeScriptOut): ShotDraft[] {
  const shots = (data.body?.shots ?? []).map((s, i) => shotFromApi(s, i + 1));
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
  const [commentShot, setCommentShot] = useState('0');
  const [commentText, setCommentText] = useState('');

  const [title, setTitle] = useState('');
  const [category, setCategory] = useState('');
  const [shots, setShots] = useState<ShotDraft[]>([blankShot(1)]);
  const [dirty, setDirty] = useState(false);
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

  const segmentOptions = useMemo(() => {
    const names = groupNames(groupsQ.data, '结构段落名', FALLBACK_SEGMENTS);
    return [{ value: '', label: '未标段落' }, ...names.map((n) => ({ value: n, label: n }))];
  }, [groupsQ.data]);

  const categoryOptions = useMemo(() => {
    const names = groupNames(groupsQ.data, '创意形式', FALLBACK_CATEGORIES);
    return [{ value: '', label: '未分类' }, ...names.map((n) => ({ value: n, label: n }))];
  }, [groupsQ.data]);

  const data = scriptQ.data;
  const isOwner = Boolean(data && subject.id === data.ownerId);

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
      toast('已提交审核', 'success');
    } catch (e) {
      toast(e instanceof Error ? e.message : '提交失败', 'error');
    }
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
            <Button size="sm" icon={<ArrowLeft size={13} />} onClick={() => navigate('/teardown/scripts')}>
              返回列表
            </Button>
            {canSubmit && (
              <Button
                size="sm"
                loading={submit.isPending}
                disabled={dirty}
                title={dirty ? '先保存再提交' : undefined}
                onClick={() => void submitReview()}
              >
                提交审核
              </Button>
            )}
            <Button
              size="sm"
              variant="primary"
              icon={<Save size={13} />}
              loading={update.isPending}
              disabled={!canManage || !dirty}
              title={!canManage ? '需要管理权限' : undefined}
              onClick={save}
            >
              保存
            </Button>
          </div>
        }
      />

      {!canManage && (
        <Notice tone="warning">只读：修改脚本需要「管理权限」（teardown:manage）。</Notice>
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
              disabled={!canManage}
              className="w-full rounded-lg border border-line bg-panel px-3 py-2 text-title font-semibold text-ink outline-none transition-colors placeholder:text-ink-mute hover:border-primary/50 focus:border-primary focus:ring-2 focus:ring-primary/70"
            />
          </div>
          <div className="flex flex-col gap-1">
            <span className="text-meta text-ink-mute">分类（创意形式）</span>
            <Select
              aria-label="分类"
              block
              value={category}
              disabled={!canManage}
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
                <Select
                  aria-label={`第 ${i + 1} 镜段落`}
                  value={shot.segment}
                  disabled={!canManage}
                  onChange={(e) => patchShot(i, { segment: e.target.value })}
                  options={segmentOptions}
                />
                <label className="flex items-center gap-1 text-meta text-ink-mute">
                  <input
                    type="number"
                    min={0}
                    step={0.5}
                    value={shot.durationSec}
                    disabled={!canManage}
                    onChange={(e) => patchShot(i, { durationSec: Number(e.target.value) || 0 })}
                    aria-label={`第 ${i + 1} 镜时长（秒）`}
                    className="w-16 rounded-lg border border-line bg-panel px-2 py-1 text-meta text-ink outline-none focus:border-primary focus:ring-2 focus:ring-primary/70"
                  />
                  秒
                </label>
                <TextInput
                  value={shot.speaker}
                  disabled={!canManage}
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
                  disabled={!canManage || shots.length <= 1}
                  onClick={() => removeShot(i)}
                >
                  删除
                </Button>
              </div>
              <textarea
                rows={2}
                value={shot.voiceover}
                disabled={!canManage}
                onChange={(e) => patchShot(i, { voiceover: e.target.value })}
                placeholder="台词（口播）"
                aria-label={`第 ${i + 1} 镜台词`}
                maxLength={2000}
                className={inputCls}
              />
              <input
                value={shot.visualPrompt}
                disabled={!canManage}
                onChange={(e) => patchShot(i, { visualPrompt: e.target.value })}
                placeholder="拍摄要求 / 画面"
                aria-label={`第 ${i + 1} 镜拍摄要求`}
                maxLength={2000}
                className={inputCls + ' mt-2'}
              />
            </article>
          ))}
        </div>

        <div>
          <Button size="sm" icon={<Plus size={13} />} disabled={!canManage} onClick={addShot}>
            加一个分镜
          </Button>
        </div>
      </Panel>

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
  );
}

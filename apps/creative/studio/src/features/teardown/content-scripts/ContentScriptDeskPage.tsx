import { useEffect, useMemo, useRef, useState } from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import { ArrowLeft, GitCompareArrows, Plus, Save, Send } from 'lucide-react';
import {
  Button,
  Chip,
  EmptyState,
  ErrorState,
  Notice,
  PageHeader,
  Select,
  Skeleton,
} from '@/shared/ui';
import { useCan, useSubject } from '@/shared/access';
import { toast } from '@/shared/lib/toast';
import {
  useCardSubmissions,
  useContentScript,
  useContentScriptVersion,
  useReviewOrder,
  useReviewOrders,
  useRunComplianceCheck,
  useSaveContentScriptVersion,
} from '@app/entities/teardown/api/teardown.queries';
import type {
  ComplianceCheckOut,
  ContentScriptBenchmarkIn,
  ContentScriptDetailOut,
} from '@/shared/api/schema';
import { TeardownShell } from '@app/features/teardown/ui/TeardownShell';
import { CheckStats, HitList } from '@app/features/teardown/compliance/ComplianceHits';
import { submissionStatusMeta } from '@app/features/teardown/compliance/meta';
import { commentLocation, reviewStatusMeta } from '@app/features/teardown/reviews/meta';
import { ReferencePickerModal } from './ReferencePickerModal';
import { SegmentCard } from './SegmentCard';
import { SubmitCardModal } from './SubmitCardModal';
import { VersionCompareModal } from './VersionCompareModal';
import {
  MAX_BENCHMARKS_PER_SEGMENT,
  SEGMENT_KEYS,
  SEGMENT_META,
  newSegment,
  segmentsFromVersion,
  segmentsPayload,
  type EditableSegment,
  type SegmentKey,
} from './meta';

export default function ContentScriptDeskPage() {
  const { scriptId } = useParams<{ scriptId: string }>();
  const navigate = useNavigate();
  const q = useContentScript(scriptId);

  if (q.isLoading) {
    return (
      <TeardownShell>
        <div className="flex flex-col gap-3">
          <Skeleton className="h-10 w-60" />
          <Skeleton className="h-64 w-full" />
        </div>
      </TeardownShell>
    );
  }
  if (q.isError) {
    return (
      <TeardownShell>
        <ErrorState title="脚本加载失败" error={q.error} onRetry={() => void q.refetch()} />
      </TeardownShell>
    );
  }
  if (!q.data || !scriptId) return null;
  return (
    <TeardownShell>
      <DeskBody scriptId={scriptId} data={q.data} onBack={() => navigate('/teardown/scripts')} />
    </TeardownShell>
  );
}

function DeskBody({
  scriptId,
  data,
  onBack,
}: {
  scriptId: string;
  data: ContentScriptDetailOut;
  onBack: () => void;
}) {
  const canWrite = useCan('teardown:script_write');
  const subject = useSubject();
  const isOwner = Boolean(subject.id && data.ownerId && subject.id === data.ownerId);
  const canEdit = canWrite && isOwner;
  const versions = useMemo(() => data.versions ?? [], [data.versions]);
  const currentVersion = data.currentVersion ?? null;
  const [viewVersionId, setViewVersionId] = useState<string | null>(null);
  const [compareOpen, setCompareOpen] = useState(false);
  const activeVersionId =
    viewVersionId && versions.some((version) => version.id === viewVersionId)
      ? viewVersionId
      : currentVersion?.id ?? '';
  const viewingHistory = Boolean(
    currentVersion && activeVersionId && activeVersionId !== currentVersion.id,
  );
  const historyQ = useContentScriptVersion(
    scriptId,
    viewingHistory ? activeVersionId : undefined,
    viewingHistory,
  );
  const historySegments = useMemo(() => segmentsFromVersion(historyQ.data), [historyQ.data]);
  const activeMeta = versions.find((version) => version.id === activeVersionId);
  const shownVersionNo =
    activeMeta?.versionNo ?? currentVersion?.versionNo ?? data.currentVersionNo ?? 0;
  const versionOptions = versions.map((version) => ({
    value: version.id,
    label:
      version.id === currentVersion?.id ? `v${version.versionNo} · 当前` : `v${version.versionNo}`,
  }));

  return (
    <>
      <PageHeader
        title={data.title || '未命名脚本'}
        meta={
          <span className="flex flex-wrap items-center gap-2">
            <Chip tone="primary">v{shownVersionNo}</Chip>
            {data.frameworkCode && (
              <Chip className="font-mono">{data.frameworkCode}</Chip>
            )}
            {data.ownerName && <span>{data.ownerName}</span>}
          </span>
        }
        actions={
          <div className="flex flex-wrap items-center gap-1.5">
            <Button size="sm" variant="ghost" icon={<ArrowLeft size={13} />} onClick={onBack}>
              返回列表
            </Button>
            <Select
              aria-label="查看版本"
              value={activeVersionId}
              options={versionOptions}
              onChange={(e) => setViewVersionId(e.target.value)}
              disabled={versions.length === 0}
              className="w-36"
            />
            <Button
              size="sm"
              icon={<GitCompareArrows size={13} />}
              disabled={versions.length < 2}
              title={versions.length < 2 ? '至少保存两个版本才能对比' : undefined}
              onClick={() => setCompareOpen(true)}
            >
              版本对比
            </Button>
          </div>
        }
      />

      <div className="mt-4 flex flex-col gap-3">
        {viewingHistory ? (
          <>
            <Notice tone="info" title={`正在查看历史版本 v${historyQ.data?.versionNo ?? ''}（只读）`}>
              <Button size="sm" onClick={() => setViewVersionId(null)}>
                回到当前版本 v{currentVersion?.versionNo ?? ''}
              </Button>
            </Notice>
            {historyQ.isLoading ? (
              <div className="flex flex-col gap-3">
                <Skeleton className="h-28 w-full" />
                <Skeleton className="h-28 w-full" />
              </div>
            ) : historyQ.isError ? (
              <ErrorState
                title="历史版本加载失败"
                error={historyQ.error}
                onRetry={() => void historyQ.refetch()}
              />
            ) : historySegments.length === 0 ? (
              <EmptyState title="该版本没有段落" />
            ) : (
              <div className="flex flex-col gap-3">
                {historySegments.map((segment, index) => (
                  <SegmentCard key={segment.uid} segment={segment} index={index} readOnly />
                ))}
              </div>
            )}
          </>
        ) : currentVersion ? (
          <ScriptEditor
            key={currentVersion.id}
            scriptId={scriptId}
            data={data}
            canEdit={canEdit}
            canWrite={canWrite}
          />
        ) : (
          <EmptyState title="脚本还没有版本" />
        )}
      </div>

      {compareOpen && currentVersion && (
        <VersionCompareModal
          open
          onClose={() => setCompareOpen(false)}
          scriptId={scriptId}
          versions={versions}
        />
      )}
    </>
  );
}

function ScriptEditor({
  scriptId,
  data,
  canEdit,
  canWrite,
}: {
  scriptId: string;
  data: ContentScriptDetailOut;
  canEdit: boolean;
  canWrite: boolean;
}) {
  const version = data.currentVersion;
  const [segments, setSegments] = useState<EditableSegment[]>(() =>
    segmentsFromVersion(version),
  );
  const [pickingUid, setPickingUid] = useState<string | null>(null);
  const save = useSaveContentScriptVersion();
  const runCheck = useRunComplianceCheck();
  const runCheckAsync = runCheck.mutateAsync;
  const submissionsQ = useCardSubmissions({
    scriptId,
    versionId: version?.id ?? '',
    page: 1,
    pageSize: 10,
  });
  const navigate = useNavigate();
  const latestSubmission = (submissionsQ.data?.items ?? [])[0];
  const reviewOrdersQ = useReviewOrders({
    only: 'all',
    scriptId,
    versionId: version?.id ?? '',
    page: 1,
    pageSize: 5,
  });
  const latestReview = (reviewOrdersQ.data?.items ?? [])[0];
  const reviewDetailQ = useReviewOrder(latestReview?.id, Boolean(latestReview?.id));
  const [realtime, setRealtime] = useState<ComplianceCheckOut | null>(null);
  const [checkError, setCheckError] = useState('');
  const [submitOpen, setSubmitOpen] = useState(false);
  const requestSeq = useRef(0);
  const initialPayload = useMemo(
    () => JSON.stringify(segmentsPayload(segmentsFromVersion(version))),
    [version],
  );
  const dirty = useMemo(
    () => JSON.stringify(segmentsPayload(segments)) !== initialPayload,
    [segments, initialPayload],
  );

  useEffect(() => {
    if (!version) return;
    const seq = ++requestSeq.current;
    const timer = window.setTimeout(() => {
      void runCheckAsync({
        title: data.title,
        segments: segments.map((seg) => ({
          key: seg.key,
          content: seg.content,
          subtitle: seg.subtitle,
          visual: seg.visual,
        })),
        persist: false,
      })
        .then((res) => {
          if (seq === requestSeq.current) {
            setRealtime(res);
            setCheckError('');
          }
        })
        .catch((e: unknown) => {
          if (seq === requestSeq.current) {
            setCheckError(e instanceof Error ? e.message : '实时卡审失败');
          }
        });
    }, 450);
    return () => window.clearTimeout(timer);
  }, [version, data.title, segments, runCheckAsync]);

  if (!version) return null;

  const patchSegment = (uid: string, patch: Partial<EditableSegment>) => {
    setSegments((prev) => prev.map((seg) => (seg.uid === uid ? { ...seg, ...patch } : seg)));
  };
  const removeSegment = (uid: string) => {
    setSegments((prev) => prev.filter((seg) => seg.uid !== uid));
  };
  const addSegment = (key: SegmentKey) => {
    setSegments((prev) =>
      prev.some((seg) => seg.key === key) ? prev : [...prev, newSegment(key)],
    );
  };
  const addBenchmark = (uid: string, benchmark: ContentScriptBenchmarkIn) => {
    const target = segments.find((seg) => seg.uid === uid);
    if (target && target.benchmark.length >= MAX_BENCHMARKS_PER_SEGMENT) {
      toast(`每段最多 ${MAX_BENCHMARKS_PER_SEGMENT} 条对标`, 'error');
      return;
    }
    setSegments((prev) =>
      prev.map((seg) =>
        seg.uid === uid && seg.benchmark.length < MAX_BENCHMARKS_PER_SEGMENT
          ? { ...seg, benchmark: [...seg.benchmark, benchmark] }
          : seg,
      ),
    );
  };
  const removeBenchmark = (uid: string, benchmarkIndex: number) => {
    setSegments((prev) =>
      prev.map((seg) =>
        seg.uid === uid
          ? { ...seg, benchmark: seg.benchmark.filter((_, index) => index !== benchmarkIndex) }
          : seg,
      ),
    );
  };
  const onSave = async () => {
    if (!canEdit || !dirty) return;
    try {
      const saved = await save.mutateAsync({
        id: scriptId,
        body: { segments: segmentsPayload(segments) },
      });
      toast(`已保存为 v${saved.currentVersionNo ?? ''}`, 'success');
    } catch (e) {
      toast(e instanceof Error ? e.message : '保存失败', 'error');
    }
  };

  const submissionMeta = latestSubmission ? submissionStatusMeta(latestSubmission.status) : null;

  return (
    <div className="flex flex-col gap-3">
      {!canEdit && (
        <Notice tone="warning">
          {canWrite ? '只读：只能编辑自己的脚本' : '只读：当前账号没有创意脚本编辑权限'}
        </Notice>
      )}
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-meta text-ink-mute">当前版本 v{version.versionNo}</span>
        {dirty && <Chip tone="warn">有未保存修改</Chip>}
        <div className="ml-auto flex flex-wrap items-center gap-1.5">
          {canEdit &&
            SEGMENT_KEYS.map((key) => {
              const exists = segments.some((seg) => seg.key === key);
              return (
                <Button
                  key={key}
                  size="sm"
                  variant="ghost"
                  icon={<Plus size={13} />}
                  disabled={exists}
                  title={exists ? '该段位已存在' : undefined}
                  onClick={() => addSegment(key)}
                >
                  添加{SEGMENT_META[key].short}
                </Button>
              );
            })}
          {canEdit && (
            <Button
              size="sm"
              variant="primary"
              icon={<Save size={13} />}
              loading={save.isPending}
              disabled={!dirty}
              onClick={() => void onSave()}
            >
              保存新版本
            </Button>
          )}
          {canEdit && (
            <Button
              size="sm"
              icon={<Send size={13} />}
              disabled={dirty}
              title={dirty ? '请先保存新版本再提交卡审' : undefined}
              onClick={() => setSubmitOpen(true)}
            >
              提交卡审
            </Button>
          )}
        </div>
      </div>

      <div className="grid items-start gap-3 xl:grid-cols-[minmax(0,1fr)_320px]">
        <div className="flex flex-col gap-3">
          {segments.length === 0 ? (
            <div className="rounded-card border border-dashed border-line p-6 text-center text-meta text-ink-mute">
              还没有段落，点上方「添加…」开始写
            </div>
          ) : (
            segments.map((segment, index) => (
              <SegmentCard
                key={segment.uid}
                segment={segment}
                index={index}
                readOnly={!canEdit}
                unavailableKeys={segments
                  .filter((other) => other.uid !== segment.uid)
                  .map((other) => other.key)}
                onChange={(patch) => patchSegment(segment.uid, patch)}
                onRemove={() => removeSegment(segment.uid)}
                onPickBenchmark={() => setPickingUid(segment.uid)}
                onRemoveBenchmark={(benchmarkIndex) =>
                  removeBenchmark(segment.uid, benchmarkIndex)
                }
              />
            ))
          )}
        </div>

        <aside className="glass-panel rounded-card p-3.5" aria-label="卡审提示">
          <div className="flex flex-wrap items-center gap-1.5">
            <h2 className="text-xs font-medium text-ink">实时卡审</h2>
            {realtime && (
              <div className="ml-auto">
                <CheckStats
                  high={realtime.high}
                  medium={realtime.medium}
                  low={realtime.low}
                  passed={realtime.passed}
                />
              </div>
            )}
          </div>
          {checkError ? (
            <p role="alert" className="mt-2 text-meta text-danger">
              {checkError}
            </p>
          ) : realtime ? (
            <div className="mt-2">
              <HitList hits={realtime.hits} emptyText="没有命中" />
            </div>
          ) : (
            <p className="mt-2 text-meta text-ink-mute">修改口播、字幕后自动检查</p>
          )}

          <div className="mt-3 border-t border-line-soft pt-3">
            <h2 className="text-xs font-medium text-ink">当前版本送审单</h2>
            {latestSubmission && submissionMeta ? (
              <div className="mt-1.5 flex flex-col gap-1">
                <div className="flex flex-wrap items-center gap-1.5">
                  <span className="font-mono text-meta text-ink-mute">{latestSubmission.code}</span>
                  <Chip tone={submissionMeta.tone}>{submissionMeta.label}</Chip>
                </div>
                <p className="text-meta text-ink-mute">
                  {[latestSubmission.platform, latestSubmission.account].filter(Boolean).join(' / ')}
                </p>
                {latestSubmission.status === 'rejected' && latestSubmission.rejectText && (
                  <p className="rounded-md border border-danger-line bg-danger-soft/30 px-2 py-1.5 text-meta leading-relaxed text-ink-soft">
                    {latestSubmission.rejectText}
                  </p>
                )}
              </div>
            ) : (
              <p className="mt-1.5 text-meta text-ink-mute">当前版本还没有送审单</p>
            )}
          </div>

          <div className="mt-3 border-t border-line-soft pt-3">
            <div className="flex flex-wrap items-center gap-1.5">
              <h2 className="text-xs font-medium text-ink">审稿状态</h2>
              {latestReview && (
                <div className="ml-auto">
                  <Chip tone={reviewStatusMeta(latestReview.status).tone}>
                    {reviewStatusMeta(latestReview.status).label}
                  </Chip>
                </div>
              )}
            </div>
            {latestReview ? (
              <div className="mt-1.5 flex flex-col gap-1.5">
                <div className="flex flex-wrap items-center gap-1.5">
                  <span className="font-mono text-meta text-ink-mute">{latestReview.code}</span>
                  <span className="text-meta text-ink-mute">第 {latestReview.roundNo ?? 1} 轮</span>
                  {latestReview.status === 'approved' && <Chip tone="ok">审稿通过版</Chip>}
                </div>
                {latestReview.status === 'returned' && reviewDetailQ.data?.summaryNote && (
                  <p className="rounded-md border border-warn-line bg-warn-soft/40 px-2 py-1.5 text-meta leading-relaxed text-ink-soft">
                    {reviewDetailQ.data.summaryNote}
                  </p>
                )}
                {(reviewDetailQ.data?.comments ?? []).length > 0 && (
                  <ul className="flex flex-col gap-1">
                    {(reviewDetailQ.data?.comments ?? []).map((comment) => (
                      <li
                        key={comment.id}
                        className="rounded-md border border-line-soft bg-panel-soft/40 px-2 py-1.5 text-meta leading-relaxed text-ink-soft"
                      >
                        <span className="font-medium text-ink">{commentLocation(comment)}</span>
                        <span className="ml-1">{comment.issue}</span>
                        {comment.suggestion && (
                          <span className="block text-ink-mute">建议：{comment.suggestion}</span>
                        )}
                      </li>
                    ))}
                  </ul>
                )}
                <div>
                  <Button
                    size="sm"
                    variant="ghost"
                    onClick={() =>
                      navigate(`/teardown/reviews/${encodeURIComponent(latestReview.id)}`)
                    }
                  >
                    查看审稿单
                  </Button>
                </div>
              </div>
            ) : (
              <p className="mt-1.5 text-meta text-ink-mute">当前版本还没有审稿单</p>
            )}
          </div>
        </aside>
      </div>

      {pickingUid && (
        <ReferencePickerModal
          open
          onClose={() => setPickingUid(null)}
          onPick={(benchmark) => {
            addBenchmark(pickingUid, benchmark);
            setPickingUid(null);
          }}
        />
      )}
      {submitOpen && (
        <SubmitCardModal open versionId={version.id} onClose={() => setSubmitOpen(false)} />
      )}
    </div>
  );
}

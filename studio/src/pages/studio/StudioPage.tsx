import { useEffect, useMemo, useState } from 'react';
import { Link, useLocation, useNavigate } from 'react-router-dom';
import { Wand2 } from 'lucide-react';
import {
  BottomActionBar,
  Button,
  CardBadge,
  CoverImage,
  FormField,
  Notice,
  PageHeader,
  Panel,
  PanelHeader,
  ReferenceImages,
  Select,
} from '@/shared/ui';
import { cn } from '@/shared/lib/cn';
import { toast } from '@/shared/lib/toast';
import { useCreateTask, useTaskList, useTaskOutputUrl } from '@/entities/task/api/task.queries';
import { useModels } from '@/entities/model/api/model.queries';
import { useShots } from '@/entities/shot/api/shot.api';
import { LibraryFlyout } from '@/entities/library/ui/LibraryFlyout';
import { TextRefPicker } from '@/features/library/TextRefPicker';
import type { LibraryAssetKind } from '@/shared/api/schema';
import { useCan } from '@/shared/access/use-access';
import type { ScriptReferenceSlot, StudioPrefill } from '@/entities/teardown/model/types';
import { useMediaQuery } from '@/shared/hooks/useMediaQuery';
import { ParamFields } from '@/entities/model/ui/ParamFields';
import { GenerationModelSwitchDialog } from '@/features/generation-form/GenerationModelSwitchDialog';
import { TaskPreviewModal } from '@/features/task-preview/TaskPreviewModal';
import { useGenerationForm } from '@/features/generation-form/useGenerationForm';
import { useLibtvQueue } from '@/entities/libtv/api/libtv.queries';
import {
  inFlightLibtvIds,
  liveTaskProgress,
  queueLabel,
  upstreamTaskId,
} from '@/entities/libtv/model/types';
import {
  isTaskInFlight,
  type CreateTaskPayload,
  type VideoTask,
} from '@/entities/task/model/types';

export default function StudioPage() {
  const navigate = useNavigate();
  const location = useLocation();
  const [prefillTitle, setPrefillTitle] = useState('');
  const [prefillBanner, setPrefillBanner] = useState<string | null>(null);
  const [prefillRefSlots, setPrefillRefSlots] = useState<ScriptReferenceSlot[]>([]);
  const create = useCreateTask();
  const { data: shots } = useShots();
  const { data: recent } = useTaskList({ page: 1, pageSize: 3, scope: 'mine' });
  const models = useModels('video');
  const canReadLibrary = useCan('library:read');
  const canReadQueue = useCan('task:read');
  /* 「最近生成」点一条就该看到那一条：以前一律跳任务中心列表，
     用户想看的那条片子并没有被打开（2026-12-05 UX 评审 A3）。
     成片地址只在 feed 里现签，弹窗自己取详情，这里把地址喂给它。 */
  const [previewId, setPreviewId] = useState<string | null>(null);
  const { data: previewOutputUrl } = useTaskOutputUrl(previewId);

  const {
    prompt,
    setPrompt,
    currentModel,
    modelOptions,
    changeModel,
    pendingModelId,
    pendingModel,
    confirmModelChange,
    cancelModelChange,
    paramControls,
    paramValues,
    setParam,
    references,
    referenceKinds,
    referenceLimits,
    maxReferences,
    addReferences,
    addLibraryAsset,
    removeReference,
    textRefs,
    setTextRefs,
    libraryOpen,
    setLibraryOpen,
    uploading,
    error,
    submit,
    pending,
  } = useGenerationForm<VideoTask>({
    kind: 'video',
    models,
    canReadLibrary,
    titleFromPrompt: text => prefillTitle || text.slice(0, 40),
    submit: payload =>
      new Promise<VideoTask>((resolve, reject) => {
        create.mutate(payload as CreateTaskPayload, {
          onSuccess: resolve,
          onError: reject,
        });
      }),
    onSuccess: () => {
      toast('已提交生成，正在跳转任务中心', 'success');
      setPrefillTitle('');
      setPrefillBanner(null);
      setPrefillRefSlots([]);
      navigate('/tasks');
    },
    onError: message => toast(message, 'error'),
  });

  /* 从创意拆解工作台带入脚本：一次性预填提示词/标题/时长/画幅，不强制模型，不自动提交 */
  useEffect(() => {
    const state = location.state as { teardownPrefill?: StudioPrefill } | null;
    const prefill = state?.teardownPrefill;
    if (!prefill) return;
    setPrompt(prefill.prompt);
    setPrefillTitle(prefill.title);
    setPrefillBanner(prefill.title);
    setPrefillRefSlots(prefill.referenceSlots ?? []);
    const durCtrl = paramControls.find((c) => c.key === 'durationSec');
    if (durCtrl) {
      let v = prefill.durationSec;
      const opts = durCtrl.options.map((o) => Number(o.value)).filter((n) => Number.isFinite(n));
      if (opts.length > 0) {
        if (!opts.includes(v)) v = opts.reduce((best, cur) => (Math.abs(cur - v) < Math.abs(best - v) ? cur : best), opts[0]);
      } else {
        if (typeof durCtrl.min === 'number') v = Math.max(v, durCtrl.min);
        if (typeof durCtrl.max === 'number') v = Math.min(v, durCtrl.max);
      }
      setParam('durationSec', v);
    }
    if (paramControls.some((c) => c.key === 'aspectRatio')) setParam('aspectRatio', prefill.aspectRatio);
    navigate(location.pathname, { replace: true, state: null });
  }, [location.state, location.pathname, navigate, paramControls, setParam, setPrompt]);

  const clearTeardownPrefill = () => {
    setPrompt('');
    setPrefillTitle('');
    setPrefillBanner(null);
    setPrefillRefSlots([]);
    const dur = paramControls.find((c) => c.key === 'durationSec');
    const ratio = paramControls.find((c) => c.key === 'aspectRatio');
    if (dur) setParam('durationSec', dur.defaultValue);
    if (ratio) setParam('aspectRatio', ratio.defaultValue);
  };

  const recentLibtvIds = useMemo(
    () => inFlightLibtvIds(recent?.items ?? []),
    [recent?.items],
  );
  const { data: queueData } = useLibtvQueue(recentLibtvIds, canReadQueue);
  const queueByTask = useMemo(
    () => new Map((queueData?.items ?? []).map((item) => [item.taskId, item])),
    [queueData?.items],
  );

  const storyboard = useMemo(() => (shots?.items ?? []).slice(0, 4), [shots]);

  /* 窄屏（单列）时操作栏落到内容下方，提交按钮要滚完整页才够得着 ——
     把它钉在屏幕底部。宽屏仍留在面板里，不同时出现两个同名按钮。 */
  const isWide = useMediaQuery('(min-width: 1024px)');
  /* 素材库悬浮栏是 fixed 面板，底部固定条会压住它 —— 悬浮栏开着时先收底栏 */
  const flyoutOpen = libraryOpen && canReadLibrary && maxReferences > 0;
  const submitButton = (
    <Button
      variant="primary"
      size="lg"
      block
      className={cn(isWide && 'mt-1')}
      icon={<Wand2 size={15} />}
      loading={pending}
      onClick={() => void submit()}
    >
      生成视频任务
    </Button>
  );

  return (
    <>
      {/* 标题只说事：这一页叫什么。做什么、怎么用，页面里已经摆着输入框、
          参考图区和参数控件了 —— 再写一段话介绍一遍，是把看得见的东西
          重新念一遍。流程说明在顶部模块宫格里写着「描述→脚本→分镜→成片」，
          不用在这儿再抄一遍。 */}
      <PageHeader title="生成工作台" />

      {prefillBanner && (
        <div className="mt-3 flex flex-wrap items-center gap-2 rounded-lg border border-primary-line bg-panel px-3 py-2">
          <span className="min-w-0 flex-1 truncate text-xs text-ink-soft">已带入拆解脚本：{prefillBanner}</span>
          <Button size="sm" variant="ghost" onClick={clearTeardownPrefill}>
            清除
          </Button>
        </div>
      )}

      <div className={cn(
        'mt-5 grid gap-4.5',
        storyboard.length > 0
          ? 'lg:grid-cols-[minmax(0,1.55fr)_minmax(0,1fr)] xl:grid-cols-[minmax(0,1.35fr)_minmax(0,1fr)_minmax(0,1fr)]'
          : 'lg:grid-cols-[minmax(0,1.45fr)_minmax(0,1fr)]',
        !isWide && 'pb-24',
      )}>
        {/* 左：创作输入 */}
        <Panel className="self-start lg:row-span-2 xl:row-span-1">
          <PanelHeader title="创作输入" />

          {prefillRefSlots.length > 0 && (
            <Notice tone="info" className="mb-3">
              本提示词引用了 {prefillRefSlots.length} 张参考图，请按序号添加：
              <ul className="mt-1 flex flex-col gap-0.5">
                {prefillRefSlots.map((slot) => (
                  <li key={slot.index}>
                    参考图{slot.index}（{slot.role}）{slot.note ? '：' + slot.note : ''}
                  </li>
                ))}
              </ul>
            </Notice>
          )}

          {maxReferences > 0 && (
            <ReferenceImages
              items={references}
              max={maxReferences}
              kinds={referenceKinds}
              limits={referenceLimits}
              busy={uploading}
              onPick={addReferences}
              onRemove={removeReference}
              onAddAsset={addLibraryAsset}
              // 没有素材库查看权限时不画那个按钮：画出来点了只会弹一句「没有权限」
              onOpenLibrary={canReadLibrary ? () => setLibraryOpen((open) => !open) : undefined}
              libraryOpen={libraryOpen && canReadLibrary}
            />
          )}

          <FormField
            label="画面描述"
            htmlFor="studio-prompt"
            required
            error={error}
            className="mb-2.5"
          >
            <textarea
              id="studio-prompt"
              value={prompt}
              onChange={(e) => setPrompt(e.target.value)}
              rows={3}
              placeholder="例：超市抢购场景，手持镜头跟拍，人群涌动，暖色顶光，电影感浅景深，15 秒"
              className={cn(
                'w-full resize-y rounded-lg border bg-panel-soft px-2.5 py-2 text-body leading-relaxed outline-none transition placeholder:text-ink-mute focus:border-primary-line focus:bg-panel focus:shadow-ring',
                error ? 'border-danger' : 'border-line',
              )}
            />
          </FormField>

          <div className="mb-2.5">
            <TextRefPicker
              value={textRefs}
              onChange={setTextRefs}
              prompt={prompt}
              onPromptChange={setPrompt}
            />
          </div>

          <FormField
            label="生成模型"
            htmlFor="studio-model"
            hint={currentModel?.description}
            className="mb-3"
          >
            <Select
              id="studio-model"
              block
              options={modelOptions}
              value={currentModel?.id ?? ''}
              onChange={(e) => changeModel(e.target.value)}
            />
          </FormField>

          {/* 参数区完全由模型声明驱动：时长、画幅、计费模式……后端声明什么就渲染什么，
              没声明的不出现（省得提交时被 400）。 */}
          {paramControls.length > 0 && (
            <ParamFields
              className="mb-2.5"
              idPrefix="studio-param"
              controls={paramControls}
              values={paramValues}
              onChange={setParam}
            />
          )}

          {isWide && submitButton}
        </Panel>

        {storyboard.length > 0 && (
          <Panel className="self-start">
            <PanelHeader
              title="常用镜头"
              meta={storyboard.length}
              actions={
                <Link
                  to="/shots"
                  className="text-meta text-gold-deep transition-colors hover:text-ink"
                >
                  全部 →
                </Link>
              }
            />
            <div className="flex flex-col gap-2.5">
              {storyboard.map((shot, i) => (
                <button
                  key={shot.id}
                  type="button"
                  onClick={() => {
                    const frag = shot.promptFragment?.trim();
                    if (!frag) return;
                    setPrompt(
                      prompt.includes(frag)
                        ? prompt
                        : prompt.trim()
                          ? `${prompt.trim()}，${frag}`
                          : frag,
                    );
                    toast(`已插入镜头词条：${shot.name}`, 'info');
                  }}
                  className="group flex w-full items-center gap-2.5 rounded-lg border border-line-soft bg-panel/75 p-2 text-left transition-all duration-200 ease-smooth hover:-translate-y-px hover:border-gold-line hover:bg-panel focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/70"
                >
                  <div className="relative h-10 w-12 shrink-0 overflow-hidden rounded-sm">
                    <CoverImage src={shot.coverUrl} seed={shot.id} className="h-full w-full" />
                    <span className="absolute left-1 top-1 grid h-4 w-4 place-items-center rounded-xs bg-stage/75 font-mono text-micro font-semibold tabular-nums text-white backdrop-blur-sm">
                      {i + 1}
                    </span>
                  </div>
                  <div className="min-w-0 flex-1">
                    <b className="block truncate text-xs font-medium text-ink">{shot.name}</b>
                    <span className="block truncate text-meta text-ink-mute">{shot.promptFragment}</span>
                  </div>
                  <div className="flex shrink-0 flex-col items-end gap-1">
                    <span className="font-mono text-micro tabular-nums text-ink-mute">
                      {shot.durationSec}s
                    </span>
                    <span className="rounded-pill border border-gold-line bg-gold-soft px-2 py-px text-micro font-medium text-gold-deep opacity-80 transition-opacity group-hover:opacity-100">
                      + 插入
                    </span>
                  </div>
                </button>
              ))}
            </div>
          </Panel>
        )}

        <Panel className="self-start">
          <PanelHeader title="最近生成" />
          <div className="flex flex-col gap-2">
            {(recent?.items ?? []).map((task: VideoTask) => {
              const queueItem = queueByTask.get(upstreamTaskId(task.externalId) ?? '') ?? null;
              const hint = queueLabel(queueItem);
              const shownProgress = liveTaskProgress(task.progress, queueItem);
              const inFlight = isTaskInFlight(task);
              return (
                <button
                  key={task.id}
                  type="button"
                  onClick={() => setPreviewId(task.id)}
                  className="group flex flex-col gap-2 rounded-lg border border-line-soft bg-panel/75 p-2.5 text-left transition-all duration-200 ease-smooth hover:-translate-y-px hover:border-gold-line hover:bg-panel focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/70"
                >
                  <div className="flex items-center gap-2.5">
                    <CoverImage src={task.coverUrl} seed={task.id} className="h-10 w-12 shrink-0 rounded-sm" />
                    <div className="min-w-0 flex-1">
                      <b className="block truncate text-xs font-medium text-ink">{task.title}</b>
                      <span className="block truncate text-meta text-ink-mute">{task.model}</span>
                      {inFlight && hint ? (
                        <span className="block truncate text-micro text-warn-deep" title={hint}>
                          {hint}
                        </span>
                      ) : task.status === 'failed' && task.errorMessage ? (
                        <span
                          className="block truncate text-micro text-danger"
                          title={task.errorMessage}
                        >
                          {task.errorMessage}
                        </span>
                      ) : null}
                    </div>
                    <span className="shrink-0 font-mono text-micro tabular-nums text-ink-mute">
                      {task.aspectRatio}
                    </span>
                    <CardBadge
                      tone={
                        task.status === 'completed'
                          ? 'ink'
                          : task.status === 'failed'
                            ? 'danger'
                            : task.status === 'cancelled'
                              ? 'quiet'
                              : 'brand'
                      }
                    >
                      {task.status === 'completed'
                        ? '已完成'
                        : task.status === 'failed'
                          ? '失败'
                          : task.status === 'cancelled'
                            ? '已取消'
                            : `生成中 · ${shownProgress}%`}
                    </CardBadge>
                  </div>
                  {inFlight && (
                    <div className="h-1 w-full overflow-hidden rounded-full bg-gold-soft">
                      <div
                        className="relative h-full overflow-hidden rounded-full bg-gold transition-all duration-300"
                        style={{ width: `${Math.max(8, Math.min(100, shownProgress))}%` }}
                      >
                        <span className="absolute inset-0 animate-shimmer bg-white/35" />
                      </div>
                    </div>
                  )}
                </button>
              );
            })}
          </div>
        </Panel>
      </div>

      {/* 悬浮在页面之上、不加遮罩：遮罩会挡住左侧参考图区，拖拽就落不下去了 */}
      {flyoutOpen && (
        <LibraryFlyout
          onClose={() => setLibraryOpen(false)}
          max={maxReferences}
          pickedIds={references.map((item) => item.id)}
          onPick={addLibraryAsset}
          /* 素材库悬浮栏的候选类型也跟模型走：视频替换模型要「原片视频 +
             参考图 + 音频」，只给图片的话用户根本选不到原片。 */
          kinds={referenceKinds as LibraryAssetKind[]}
        />
      )}

      {/* 换模型要丢参考素材，先问一声；文案与事实清单由共享弹窗统一。 */}
      <GenerationModelSwitchDialog
        open={pendingModelId !== null}
        referenceCount={references.length}
        nextModelLabel={pendingModel?.label}
        onCancel={cancelModelChange}
        onConfirm={confirmModelChange}
      />

      {/* 窄屏把主按钮钉在底部：单列布局里它离提交点太远 */}
      {!isWide && !flyoutOpen && (
        <BottomActionBar>
          {submitButton}
        </BottomActionBar>
      )}

      {/* 「最近生成」点开的那条片子：就地看，不把人撵到任务中心再自己找一遍 */}
      <TaskPreviewModal
        taskId={previewId}
        outputUrl={previewOutputUrl}
        onClose={() => setPreviewId(null)}
      />
    </>
  );
}

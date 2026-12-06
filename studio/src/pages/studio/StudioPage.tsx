import { useMemo, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { Wand2 } from 'lucide-react';
import {
  BottomActionBar,
  Button,
  CardBadge,
  CoverImage,
  FormField,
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
    titleFromPrompt: text => text.slice(0, 40),
    submit: payload =>
      new Promise<VideoTask>((resolve, reject) => {
        create.mutate(payload as CreateTaskPayload, {
          onSuccess: resolve,
          onError: reject,
        });
      }),
    onSuccess: () => {
      toast('已提交生成，正在跳转任务中心', 'success');
      navigate('/tasks');
    },
    onError: message => toast(message, 'error'),
  });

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

      <div className={cn(
        'mt-4 grid gap-4 lg:grid-cols-[minmax(0,1.55fr)_minmax(0,1fr)] xl:grid-cols-[minmax(0,1.3fr)_minmax(0,1fr)_minmax(0,1fr)]',
        /* 底部操作条是 fixed，会盖住页面最后一块内容 —— 窄屏留出等高的下边距 */
        !isWide && 'pb-24',
      )}>
        {/* 左：创作输入 */}
        <Panel className="self-start lg:row-span-2 xl:row-span-1">
          <PanelHeader title="创作输入" />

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

          <div className="grid grid-cols-2 gap-2.5">
            {/* 模型是什么，写在它自己标签旁边：这一行只交代身份，
                至于它支持哪些时长画幅，下面那些控件自己会说。 */}
            <FormField
              label="生成模型"
              htmlFor="studio-model"
              hint={currentModel?.description}
              className="mb-2.5"
            >
              <Select
                id="studio-model"
                block
                options={modelOptions}
                value={currentModel?.id ?? ''}
                onChange={(e) => changeModel(e.target.value)}
              />
            </FormField>
          </div>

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

        {/* 右：常用镜头 + 最近生成（窄屏叠成一列，2xl 起并排铺满） */}
        <Panel className="self-start">
          {/* 这里列的是镜头库里的运镜词条，不是「系统把你这段话拆成了 4 个镜头」——
              以前标题写着「自动拆解」，是在替一个并不存在的机制吹牛。
              标题改成它真正是的东西，右边给一条去镜头库的路。 */}
          <PanelHeader
            title="常用镜头"
            meta={storyboard.length || undefined}
            actions={
              <Link
                to="/shots"
                className="text-meta text-ink-mute transition-colors hover:text-primary"
              >
                全部 →
              </Link>
            }
          />
          <div className="flex flex-col gap-2">
            {storyboard.map((shot, i) => (
              <div
                key={shot.id}
                className="flex items-center gap-2.5 rounded-lg border border-line-soft bg-panel p-[7px]"
              >
                <span className="grid h-5 w-5 shrink-0 place-items-center rounded-md bg-primary-soft font-mono text-micro font-bold tabular-nums text-primary-deep">
                  {i + 1}
                </span>
                <CoverImage src={shot.coverUrl} seed={shot.id} className="h-[34px] w-11 shrink-0 rounded-md" />
                <div className="min-w-0 flex-1">
                  <b className="block truncate text-body font-medium text-ink">{shot.name}</b>
                  {/* 运镜词条本身才是有用的内容 —— 以前这里写「运镜已编排」，
                      说了等于没说，用户看不到能插进提示词的那句话。 */}
                  <span className="block truncate text-micro text-ink-mute">{shot.promptFragment}</span>
                </div>
                <span className="shrink-0 font-mono text-micro tabular-nums text-ink-mute">
                  {shot.durationSec}s
                </span>
              </div>
            ))}
          </div>
        </Panel>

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
                  className="flex items-center gap-2.5 rounded-lg border border-line-soft bg-panel p-[7px] text-left transition-colors hover:border-line-strong"
                >
                  <CoverImage src={task.coverUrl} seed={task.id} className="h-[34px] w-11 shrink-0 rounded-md" />
                  <div className="min-w-0 flex-1">
                    <b className="block truncate text-body font-medium text-ink">{task.title}</b>
                    <span className="block truncate text-micro text-ink-mute">{task.model}</span>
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
                  {/* 画幅是规格不是文字：等宽排，一列竖着扫就对得上 */}
                  <span className="shrink-0 font-mono text-micro tabular-nums text-ink-mute">
                    {task.aspectRatio}
                  </span>
                  {/* 状态标签用全站同一套角标语言（墨块 / 朱红 / 深朱红 / 描边空心）。
                      原来这里是一枚彩色 Chip：完成是绿色「已完成」—— 纸面上多出
                      第二种颜色，绿色的意思也不明确（是「已完成」还是「可用」？）。 */}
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

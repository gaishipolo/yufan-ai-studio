import { useCallback, useEffect, useMemo, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { FolderOpen } from 'lucide-react';
import {
  CardSkeletonGrid,
  ConfirmDialog,
  EmptyState,
  ErrorState,
  PageHeader,
  Pager,
  Tabs,
  type TabItem,
} from '@/shared/ui';
import { toast } from '@/shared/lib/toast';
import { downloadUrl } from '@/shared/lib/download';
import { useCan } from '@/shared/access/use-access';
import { useDebouncedValue } from '@/shared/hooks/useDebouncedValue';
import { TaskCard } from '@/entities/task/ui/TaskCard';
import { ImageTaskCard } from '@/entities/task/ui/ImageTaskCard';
import { LibTvAccountStrips } from '@app/entities/libtv/ui/LibTvAccountStrip';
import { useLibtvAccount, useLibtvQueue } from '@app/entities/libtv/api/libtv.queries';
import { useModels } from '@/entities/model/api/model.queries';
import {
  isLibtvModelId,
  isQueued,
  liveTaskProgress,
  queueLabel,
  upstreamTaskId,
} from '@app/entities/libtv/model/types';
import {
  useDeleteImages,
  useDeleteTasks,
  useTaskFeed,
  useTaskTagOptions,
  useUpdateTask,
} from '@/entities/task/api/task.queries';
import type { TaskScope, TaskSort } from '@/entities/task/model/types';
import type { TaskFeedItem, TaskFeedParams, TaskFeedSource, TaskFeedStatus } from '@/entities/task/model/feed.types';
import { TaskFilterBar } from '@app/features/task-filter/ui/TaskFilterBar';
import { TaskBulkBar } from '@app/features/task-filter/ui/TaskBulkBar';
import { TaskPreviewModal } from '@app/features/task-preview/TaskPreviewModal';
import { ImagePreviewModal } from '@app/features/task-preview/ImagePreviewModal';
import { generatedFileName } from '@/shared/lib/format';
import { useSessionStore } from '@/shared/access/session';

type StatusFilter = TaskFeedStatus;

/**
 * 成片文件名：`作者-年-月-日-时-分-秒` + 真实后缀（见 `generatedFileName`）。
 *
 * 后缀按来源真实产物给：视频固定 mp4，生图看地址本身——写死会让 png 存成 .mp4，
 * 下载下来双击打不开。作者取任务作者，生图记录没有作者字段时用当前账号。
 */
function artifactName(item: TaskFeedItem, me: string): string {
  const url = item.outputUrl ?? '';
  const suffix =
    item.source === 'image'
      ? (/\.(png|jpe?g|webp|gif)/i.exec(url.split('?')[0] ?? '')?.[0] ?? '.png')
      : '.mp4';
  const author = item.video?.authorName || me;
  const at = item.video?.createdAt ?? item.image?.createdAt ?? item.createdAt;
  return generatedFileName(author, at, suffix);
}

export default function TaskCenterPage() {
  const [searchParams, setSearchParams] = useSearchParams();
  /* 已选中的条目记 **id → 来源**（video / image），不只是 id。
     来源必须跟着选择一起记下来：删除与收藏要按来源分流到 `/tasks` 与 `/images`
     （两套表），而来源原本是回**当前页**查的 —— 搜索把条目挤出当前页后，
     那些已选项就查不到来源，于是被静默丢掉：删除一个请求都不发，
     收藏则被当成「生图记录不支持收藏」。 */
  const [selected, setSelected] = useState<Map<string, TaskFeedSource>>(new Map());
  /* 批量删除是**硬删**（后端 `session.delete`），没有回收站可退。确认框不是
     客套：这一排按钮挨着「全选 / 收藏」，误点的成本是不可恢复的。 */
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [preview, setPreview] = useState<TaskFeedItem | null>(null);
  const canReadImages = useCan('image:read');
  // 写操作按权限藏起来：只读角色点到只会拿到 403（2026-11-15 审查 3.1）
  const canCollect = useCan('task:update');
  // 两个 hook 都要调用（`||` 短路会让第二个变成条件调用），再取或
  const canDeleteTask = useCan('task:delete');
  const canDeleteImage = useCan('image:delete');
  const canDelete = canDeleteTask || canDeleteImage;
  const me = useSessionStore(state => state.subject.name);

  /* ---------- 筛选条件全部由 URL 承载：可分享 / 可回退 / 刷新不丢 ---------- */
  const statusParam = searchParams.get('status') ?? 'all';
  const status = (
    ['all', 'queued', 'running', 'completed', 'failed', 'attention', 'cancelled'].includes(
      statusParam,
    )
      ? statusParam
      : 'all'
  ) as StatusFilter;
  const sourceParam = searchParams.get('source') ?? 'all';
  const source = (['all', 'video', 'image'].includes(sourceParam) ? sourceParam : 'all') as TaskFeedSource;
  const keyword = searchParams.get('keyword') ?? '';
  const sortParam = searchParams.get('sort') ?? 'createdAt_desc';
  const sort = (['createdAt_desc', 'createdAt_asc', 'title_asc'].includes(sortParam) ? sortParam : 'createdAt_desc') as TaskSort;
  const scope = (searchParams.get('scope') === 'all' ? 'all' : 'mine') as TaskScope;
  const onlyAuthorized = searchParams.get('auth') === '1';
  /* 标签筛选：URL 名用 `tag`，API 参数名用 `tagId`。 */
  const tagId = searchParams.get('tag') ?? '';
  /* 页码也放 URL：刷新/回退/分享要停在同一条记录上，和筛选条件同理 */
  const page = Math.max(1, Math.floor(Number(searchParams.get('page') ?? '1') || 1));
  const pageSize = 48;

  const patchParams = useCallback(
    (patch: Record<string, string | undefined>) => {
      const next = new URLSearchParams(searchParams);
      Object.entries(patch).forEach(([key, value]) => {
        if (value === undefined || value === '') next.delete(key);
        else next.set(key, value);
      });
      setSearchParams(next, { replace: true });
    },
    [searchParams, setSearchParams],
  );

  /* ---------- 搜索防抖：输入 → 300ms 后写回 URL ---------- */
  const [keywordInput, setKeywordInput] = useState(keyword);
  const debouncedKeyword = useDebouncedValue(keywordInput, 300);

  /** 改筛选条件就回到第 1 页：否则会出现「第 3 页但没有结果」。
   *
   * `keepSelection` 只给「在同一批结果里找」的场景用（输关键词）：
   * 换视图（状态页签、来源、范围、排序）清空选择是对的；
   * 输关键词清空是**静默**把用户勾好的一批任务扔了 —— 批量条整条消失，
   * 看起来像页面出错，而不是像「换一个筛选条件」。 */
  const patchFilter = useCallback(
    (
      patch: Record<string, string | undefined>,
      options?: { keepSelection?: boolean },
    ) => {
      if (!options?.keepSelection) setSelected(new Map());
      patchParams({ ...patch, page: undefined });
    },
    [patchParams],
  );

  /** 有没有筛选生效（不算状态页签 —— 那是浏览位置的切换，不是筛选）。 */
  const hasFilter =
    keyword.trim() !== '' ||
    source !== 'all' ||
    scope !== 'mine' ||
    sort !== 'createdAt_desc' ||
    onlyAuthorized ||
    tagId !== '';

  /** 一键清空筛选：搜索框是本地 state，要一起清。 */
  const resetFilter = useCallback(() => {
    setKeywordInput('');
    setSelected(new Map());
    patchParams({
      keyword: undefined,
      source: undefined,
      scope: undefined,
      sort: undefined,
      auth: undefined,
      tag: undefined,
      page: undefined,
    });
  }, [patchParams]);

  useEffect(() => {
    // 输关键词保留已选：搜索是在同一批结果里找，不是换一批
    if (debouncedKeyword !== keyword) {
      patchFilter({ keyword: debouncedKeyword }, { keepSelection: true });
    }
  }, [debouncedKeyword, keyword, patchFilter]);

  /* 反向同步（URL → 输入框）：浏览器回退 / 点「清空筛选」时 URL 变了，
     输入框里的旧词不跟着清，用户会看到"框里有字但没有筛"的矛盾状态。 */
  useEffect(() => {
    setKeywordInput(current => (current === keyword ? current : keyword));
  }, [keyword]);

  const tagOptions = useTaskTagOptions(scope);
  const tagDimensions = useMemo(
    () => tagOptions.data?.dimensions ?? [],
    [tagOptions.data],
  );
  /* 兼容旧后端/mock 缺路由：选项没成功加载前**不发送 tagId**，
     否则界面显示已筛、后端其实没筛。选项到了但当前 id 不在其中（运维改了
     配置）同样不发，交给下面的 effect 把 URL 里那条清掉。 */
  const tagKnown =
    tagId !== '' &&
    tagDimensions.some(
      (dimension) =>
        (!dimension.values?.length && dimension.id === tagId) ||
        dimension.values?.some((value) => value.id === tagId),
    );
  /* 兼容性门禁：选项**报错**（含旧后端 404）时绝不发送 tagId，也不假装已筛。
     首次加载/切换 scope 不再先丢掉标签：pending 期间继续应用 URL 里的 tag，
     触发器用细 spinner 标示刷新；真实选项到达后若 tag 不存在再由 effect 清 URL。 */
  const tagApplied = tagId !== '' && !tagOptions.isError && (!tagOptions.isSuccess || tagKnown);
  const params = useMemo<TaskFeedParams>(
    () => ({
      source,
      status,
      keyword,
      sort,
      scope,
      onlyAuthorized,
      ...(tagApplied ? { tagId } : {}),
      page,
      pageSize,
    }),
    [source, status, keyword, sort, scope, onlyAuthorized, tagApplied, tagId, page],
  );

  const { data, isLoading, isFetching, isError, error, refetch } = useTaskFeed(params);

  /* 运维改了维度配置 → 当前 tag 不在选项里：清一次，避免选中一个界面上不存在的标签。
     选项失败时不清（无法区分「配置变了」与「只是没读到」）。 */
  useEffect(() => {
    if (!tagOptions.isSuccess || !tagId || tagKnown) return;
    patchFilter({ tag: undefined });
  }, [tagOptions.isSuccess, tagId, tagKnown, patchFilter]);
  const deleteTasks = useDeleteTasks();
  const deleteImages = useDeleteImages();
  const updateTask = useUpdateTask();
  // 用 useMemo 稳住引用：`openPreview` 依赖 items，裸的 `?? []` 每次渲染都会换数组
  const items = useMemo(() => data?.items ?? [], [data?.items]);
  // 批量操作按来源分流：视频走 DELETE /tasks，生图走 DELETE /images。后端是两套表，
  // 一个端点认不了两种 id（生图 id 传进 /tasks 只会被 skipped）：
  // 来源跟着选择一起记在 `selected` 里，不回当前页查 ——
  // 搜索把条目挤出当前页后，off-page 的已选项照样分得清流。
  const deletableItems = useMemo(
    () => items.flatMap(item => (item.video || item.image ? [item] : [])),
    [items],
  );
  /** 已勾选、但不在当前页的条数：搜索之后结果集变了，这些项还在批量范围内，
      界面上却看不见 —— 说一句，别让批量条看着像只管眼前这些。 */
  const offPageCount = useMemo(() => {
    if (!selected.size) return 0;
    const visible = new Set(items.map(item => item.id));
    return [...selected.keys()].filter(id => !visible.has(id)).length;
  }, [selected, items]);
  const stats = data?.stats;
  /* 「任务范围」下拉该不该渲染，看**客户端权限**（首屏就有答案），
     而不是等接口里的 canReadAll —— 接口回来才渲染，这一行会被整体推走 96px：
     排序下拉和「只看有成片」跟着平移。用量看板的范围下拉是同一口径
     （useCan('usage:read:all')）。 */
  const canReadAll = useCan('task:read:all');
  /* 后端的说法仍是最终口径：没有跨用户权限时，URL 里残留的 scope=all 要回落。 */
  const serverCanReadAll = data?.canReadAll ?? false;

  /* ---------- LibTV 队列：把「卡在 48%」和「排队第 3 位」分开 ----------
     只有跑着的视频任务才需要问上游；一条批量请求问完这一页，别让 48 张卡各发一次。
     `externalId` 形如 `<归档工作区>:<上游 task_id>`，排队接口只认后面那半段。 */
  const canReadQueue = useCan('task:read');
  const canReadLibtvAccount = useCan('model_driver:read');
  const videoModels = useModels('video');
  const upstreamIds = useMemo(
    () =>
      items.flatMap(item => {
        if (item.source !== 'video' || item.group !== 'running') return [];
        // 只有 LibTV 的任务号能在那个接口上查：百炼的 externalId 是自己家的 UUID，
        // 拿去问 LibTV 只会得到空结果，白打一次上游。
        if (!isLibtvModelId(item.video?.modelId, videoModels)) return [];
        const id = upstreamTaskId(item.video?.externalId);
        return id ? [id] : [];
      }),
    [items, videoModels],
  );
  // 没权限就别发请求：排队位次要 `task:read`，额度条要 `model_driver:read`。
  // 以前不论有没有都发，普通角色每分钟收一个 403，还被 throwOnError 吞掉。
  const { data: queueData } = useLibtvQueue(upstreamIds, canReadQueue);
  const queueByTask = useMemo(
    () => new Map((queueData?.items ?? []).map(item => [item.taskId, item])),
    [queueData?.items],
  );
  const queuedCount = useMemo(
    () => (queueData?.items ?? []).filter(isQueued).length,
    [queueData?.items],
  );
  const { data: libtvAccount } = useLibtvAccount(canReadLibtvAccount);

  // 0 = 还不知道总数（加载中 / 失败）。越界回收统一由 Pager 做，这里只负责把"不知道"如实传下去
  const totalPages = data ? Math.max(1, Math.ceil(data.total / (data.pageSize ?? pageSize))) : 0;

  /* ---------- 无跨用户权限时，URL 里残留的 scope=all/team 要回落到 mine，
     否则后端静默降级、下拉里又没有对应选项，筛选状态会悬空 ---------- */
  useEffect(() => {
    if (data && !serverCanReadAll && scope !== 'mine') {
      patchFilter({ scope: 'mine' });
    }
  }, [data, serverCanReadAll, scope, patchFilter]);

  /* ---------- 选择：只有通用视频任务支持批量删除/收藏 ---------- */
  const toggleSelect = useCallback((id: string, source: TaskFeedSource) => {
    setSelected((prev) => {
      const next = new Map(prev);
      if (next.has(id)) next.delete(id);
      else next.set(id, source);
      return next;
    });
  }, []);
  /* 卡片按类型分派：视频卡走 video、生图卡走 image。
     引用保持稳定 —— 卡片是 memo 的，内联箭头会让整页卡片跟着重渲染。 */
  const toggleSelectVideo = useCallback(
    (id: string) => toggleSelect(id, 'video'),
    [toggleSelect],
  );
  const toggleSelectImage = useCallback(
    (id: string) => toggleSelect(id, 'image'),
    [toggleSelect],
  );

  /* 「全选」只动当前页：搜索后已选的 off-page 条目不该被顺手清掉。 */
  const toggleSelectAll = () => {
    setSelected((prev) => {
      const allSelected =
        deletableItems.length > 0 && deletableItems.every((item) => prev.has(item.id));
      const next = new Map(prev);
      for (const item of deletableItems) {
        if (allSelected) next.delete(item.id);
        else next.set(item.id, item.source);
      }
      return next;
    });
  };

  const openPreview = useCallback(
    (id: string) => setPreview(items.find(item => item.id === id) ?? null),
    [items],
  );

  const handleDownload = () => {
    if (!selected.size) return toast('请先勾选需要下载的任务', 'error');
    /* 只下当前页看得见的那几条：off-page 条目的成片地址不在手上，
       下面 toast 会把它们单独说清楚，不假装下过。 */
    const ready = items.filter(item => selected.has(item.id) && item.outputUrl);
    const withoutOutput = selected.size - ready.length - offPageCount;
    if (!ready.length) return toast('勾选的任务还没有成片', 'error');
    /* 每个都独立发起：`downloadUrl` 会先把字节取下来再存盘（跨源直链
       直接 `<a download>` 会被浏览器忽略、变成打开新标签）。
       不 `await` 整批：一个个等会让最后那个文件等前面全部下载完才动。 */
    for (const item of ready) {
      if (item.outputUrl) void downloadUrl(item.outputUrl, artifactName(item, me));
    }
    /* 「没下到」有两种，得分开说：搜索后勾选的任务可能已经不在当前页，
       笼统说成「暂无产物」会让人以为成片没了。 */
    const notes: string[] = [];
    if (withoutOutput > 0) notes.push(`${withoutOutput} 个暂无产物`);
    if (offPageCount > 0) notes.push(`${offPageCount} 个不在当前页`);
    toast(
      `开始下载 ${ready.length} 个产物${notes.length ? `，${notes.join('，')}` : ''}`,
      'success',
    );
  };

  const handleCollect = async () => {
    if (!selected.size) return toast('请先勾选需要收藏的任务', 'error');
    // 收藏只存在于视频任务（`PATCH /tasks/{id}`）；生图记录没有这个字段，
    // 混选时跳过它们并把话说清楚，而不是整批失败
    /* 来源跟着选择一起记着：off-page 的已选项也分得清是不是视频 */
    const videoIds = [...selected.keys()].filter(id => selected.get(id) === 'video');
    if (!videoIds.length) return toast('生图记录暂不支持收藏', 'error');
    try {
      await Promise.all(videoIds.map(id => updateTask.mutateAsync({ id, favorited: true })));
      const skipped = selected.size - videoIds.length;
      toast(
        `已收藏 ${videoIds.length} 个任务${skipped > 0 ? `；${skipped} 条生图记录不支持收藏` : ''}`,
        'success',
      );
      setSelected(new Map());
    } catch (e) {
      toast(e instanceof Error ? e.message : '收藏失败', 'error');
    }
  };

  const requestDelete = () => {
    if (!selected.size) return toast('请先勾选要删除的任务', 'error');
    setConfirmDelete(true);
  };

  const handleDelete = async () => {
    if (!selected.size) return toast('请先勾选要删除的任务', 'error');
    const ids = [...selected.keys()];
    const videoIds = ids.filter(id => selected.get(id) === 'video');
    const imageIds = ids.filter(id => selected.get(id) === 'image');
    try {
      let deleted = 0;
      const skipped: string[] = [];
      if (videoIds.length) {
        const result = await deleteTasks.mutateAsync(videoIds);
        deleted += result.deleted;
        skipped.push(...result.skipped);
      }
      if (imageIds.length) {
        const result = await deleteImages.mutateAsync(imageIds);
        deleted += result.deleted;
        skipped.push(...result.skipped);
      }
      toast(
        `已删除 ${deleted} 个任务${skipped.length ? `，${skipped.length} 个未删除` : ''}`,
        skipped.length ? 'error' : 'success',
      );
      setSelected(new Map());
    } catch (e) {
      toast(e instanceof Error ? e.message : '删除失败', 'error');
    }
  };

  /* 统计未知时不显示 0：请求失败时「全部 0」会让人以为任务被清空了 */
  const statusTabs: TabItem<StatusFilter>[] = [
    { value: 'all', label: '全部', count: stats?.all },
    { value: 'running', label: '进行中', count: stats?.running },
    { value: 'completed', label: '已完成', count: stats?.completed },
    { value: 'failed', label: '失败', count: stats?.failed },
    { value: 'cancelled', label: '已取消', count: stats?.cancelled },
    { value: 'attention', label: '待处理', count: stats?.attention },
  ];

  return (
    <>
      <PageHeader
        title="任务中心"
      />

      {/* 状态先于工具：账号队列这类横幅是「现在什么情况」，筛选条是「我要看什么」。
          以前顺序反着 —— 横幅夹在筛选条和页签中间，读的时候要跳着读。 */}

      {data?.warnings.map(warning => (
        <p key={warning} role="alert" className="mt-3 text-meta text-danger">
          {warning}
        </p>
      ))}

      {libtvAccount ? (
        <LibTvAccountStrips
          account={libtvAccount}
          queue={{ queued: queuedCount, limit: queueData?.items[0]?.queueLimit ?? 10 }}
        />
      ) : null}

      {/* 工具台：筛选条与页签收进同一块白面板。
          台面退成浅灰之后，浮在台面上的控件就没有落脚点了 ——
          一排输入框直接躺在灰地上，像没装完。收进白面板，
          「工具」和「内容」就分成两层，跟资产库一个规矩。 */}
      <div className="mt-3 space-y-3 rounded-card border border-line-soft bg-panel p-3">
        {/* 筛选一条：来源 / 范围 / 排序 / 仅可下载 / 搜索 / 刷新 / 条数 */}
        <div>
          <TaskFilterBar
            keyword={keywordInput}
            onKeywordChange={setKeywordInput}
            source={source}
            onSourceChange={v => patchFilter({ source: v === 'all' ? undefined : v })}
            canReadImages={canReadImages}
            tagId={tagApplied ? tagId : null}
            tagDimensions={tagDimensions}
            tagLoading={tagOptions.isPending && !tagId}
            tagRefreshing={tagOptions.isFetching || tagOptions.isPlaceholderData}
            tagError={tagOptions.isError ? (tagOptions.error ?? true) : undefined}
            onTagChange={v => patchFilter({ tag: v ?? undefined })}
            onTagRetry={() => void tagOptions.refetch()}
            scope={scope}
            onScopeChange={v => patchFilter({ scope: v === 'mine' ? undefined : v })}
            canReadAll={canReadAll}
            sort={sort}
            onSortChange={v => patchFilter({ sort: v === 'createdAt_desc' ? undefined : v })}
            onlyAuthorized={onlyAuthorized}
            onAuthorizedChange={v => patchFilter({ auth: v ? '1' : undefined })}
            onRefresh={() => void refetch()}
            isFetching={isFetching}
            total={isError ? undefined : data?.total}
            filtered={hasFilter}
            onReset={resetFilter}
          />
        </div>

        {/* 页签行右侧常驻「从模板生成」入口。
          批量条原来也在这行里（勾选后就地替换这个链接），勾一下它就插进文档流，
          把下面整排卡片顶下去 —— 现在批量条浮在页面底部，这一行不再随勾选状态变化。 */}
        <div className="flex flex-wrap items-center justify-between gap-2">
        {/* 状态页签用「墨块反白」：它筛的是「现在在看哪一类」，与左栏当前项同一套规则。 */}
        <Tabs variant="block" items={statusTabs} value={status} onChange={v => patchFilter({ status: v })} />
        <Link
          to="/templates/library"
          className="text-meta font-medium text-ink-mute transition-colors hover:text-primary"
        >
          从模板生成 →
        </Link>
        </div>
      </div>

      <div className="mt-3.5">
        {isLoading ? (
          <CardSkeletonGrid count={8} />
        ) : isError ? (
          <ErrorState error={error} title="任务加载失败" onRetry={() => void refetch()} />
        ) : items.length === 0 ? (
          <EmptyState
            icon={<FolderOpen size={40} strokeWidth={1.4} />}
            title="没有匹配的任务"
            /* 空态不承诺不存在的能力：这里**有**「重置筛选」按钮了
               （有筛选生效时才出现），所以指引就是那个按钮本身。 */
            description={
              hasFilter
                ? tagApplied && source === 'image'
                  ? '标签筛选只适用于视频；当前来源为生图，因此没有结果。切到「视频」或清除标签可查看生图。'
                  : '当前筛选条件下没有任务'
                : '还没有任务'
            }
          />
        ) : (
          <div className="grid grid-cols-[repeat(auto-fill,minmax(148px,1fr))] gap-2.5 md:grid-cols-[repeat(auto-fill,minmax(196px,1fr))] md:gap-3.5">
            {items.map((item) => {
              if (item.video) {
                const queueItem = queueByTask.get(upstreamTaskId(item.video.externalId) ?? '') ?? null;
                return (
                  <TaskCard
                    key={item.key}
                    task={item.video}
                    selected={selected.has(item.id)}
                    onToggleSelect={toggleSelectVideo}
                    onOpen={openPreview}
                    queueHint={queueLabel(queueItem)}
                    liveProgress={liveTaskProgress(item.video.progress, queueItem)}
                  />
                );
              }
              if (item.image) {
                return (
                  <ImageTaskCard
                    key={item.key}
                    item={item.image}
                    cost={item.cost}
                    selected={selected.has(item.id)}
                    onToggleSelect={toggleSelectImage}
                    onOpen={openPreview}
                  />
                );
              }
              return null;
            })}
          </div>
        )}
      </div>

      {/* 一页 48 条、标题显示 total（全量）：没有翻页入口时第 49 条起在界面上不存在 */}
      <Pager
        page={page}
        totalPages={totalPages}
        busy={isFetching}
        onChange={(next) => {setSelected(new Map()); patchParams({ page: next === 1 ? undefined : String(next) });}}
        className="mt-3 rounded-card border border-line-soft bg-panel"
      />

      {/* 批量条：勾选后才出现，浮在页面底部（不占文档流 ——
          勾选与取消勾选时，下面的卡片一像素都不动）。 */}
      <TaskBulkBar
        count={selected.size}
        note={offPageCount > 0 ? `其中 ${offPageCount} 项不在当前页` : undefined}
        busy={deleteTasks.isPending || deleteImages.isPending || updateTask.isPending}
        onSelectAll={toggleSelectAll}
        onClear={() => setSelected(new Map())}
        onDownload={handleDownload}
        onCollect={handleCollect}
        onDelete={requestDelete}
        canCollect={canCollect}
        canDelete={canDelete}
      />

      <ConfirmDialog
        open={confirmDelete}
        title="删除选中的任务？"
        description="删除后任务记录与其产出链接都会消失，无法恢复。"
        details={[
          {label: '总计', value: `${selected.size} 个`},
          {
            label: '视频',
            value: `${[...selected.keys()].filter(id => selected.get(id) === 'video').length} 个`,
          },
          {
            label: '生图',
            value: `${[...selected.keys()].filter(id => selected.get(id) === 'image').length} 个`,
          },
        ]}
        notice="已归档的成片字节不会被回收。"
        noticeTone="danger"
        confirmLabel="确认删除"
        busy={deleteTasks.isPending || deleteImages.isPending}
        onCancel={() => setConfirmDelete(false)}
        onConfirm={() => {
          setConfirmDelete(false);
          void handleDelete();
        }}
      />

      <TaskPreviewModal
        taskId={preview?.source === 'video' ? preview.id : null}
        outputUrl={preview?.outputUrl}
        onClose={() => setPreview(null)}
        showConversionNote={false}
      />
      <ImagePreviewModal
        item={preview?.source === 'image' ? preview : null}
        onClose={() => setPreview(null)}
        showConversionNote={false}
      />
    </>
  );
}

import { useEffect, useLayoutEffect, useState } from 'react';
import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import type {
  AssetPatchIn,
  BulkIn,
  DownloadIn,
  DraftDecisionIn,
  LibraryAssetKind,
  ShareDecisionIn,
  ShareRequestIn,
  TextAssetIn,
  TextAssetRestoreIn,
  TextAssetUpdateIn,
} from '@/shared/api/schema';
import { ApiError } from '@/shared/api/types';
import { saveBlob } from '@/shared/lib/download';
import { libraryApi, type LibraryListParams, type LibraryTagScope } from './library.api';

/**
 * 查询键第一段固定 `library`：并存期要能一次失效整块，且不能误伤
 * `archive-assets` / `packs` 那些旧库的缓存。
 */
export const libraryKeys = {
  all: ['library'] as const,
  lists: () => [...libraryKeys.all, 'list'] as const,
  list: (params: LibraryListParams) => [...libraryKeys.lists(), params] as const,
  facets: () => [...libraryKeys.all, 'facets'] as const,
  details: () => [...libraryKeys.all, 'detail'] as const,
  detail: (id: string) => [...libraryKeys.details(), id] as const,
  /** 媒体字节：按来源分流——视频取派生流（stream），其余取原片（file） */
  media: (id: string, source: 'stream' | 'file' = 'file') =>
    [...libraryKeys.all, 'media', id, source] as const,
  /** 悬浮大图：与 media 分开缓存，各自的字节来源不同 */
  large: (id: string) => [...libraryKeys.all, 'large', id] as const,
  /** 前缀：切入口只是换了计数范围，任一次写操作都要把所有范围的缓存失效 */
  tags: () => [...libraryKeys.all, 'tags'] as const,
  tagList: (scope: LibraryTagScope) => [...libraryKeys.tags(), scope] as const,
  groups: () => [...libraryKeys.all, 'groups'] as const,
  downloads: () => [...libraryKeys.all, 'downloads'] as const,
  download: (id: string) => [...libraryKeys.all, 'download', id] as const,
  requests: (scope: 'mine' | 'pending') => [...libraryKeys.all, 'requests', scope] as const,
  selections: () => [...libraryKeys.all, 'selection'] as const,
  selection: (params: object) => [...libraryKeys.selections(), params] as const,
  /** 文本正文按资产隔离：编辑保存后只失效这一条，不惊动别处 */
  texts: (id: string) => [...libraryKeys.all, 'text', id] as const,
  textVersions: (id: string) => [...libraryKeys.all, 'textVersions', id] as const,
  textVersion: (id: string, version: number) =>
    [...libraryKeys.textVersions(id), version] as const,
};

export function useLibraryList(params: LibraryListParams) {
  return useQuery({
    queryKey: libraryKeys.list(params),
    queryFn: () => libraryApi.list(params),
    /* 切换视图时保留上一屏，避免整页闪白；角标与列表来自同一次响应 */
    placeholderData: (previous) => previous,
  });
}

export function useLibraryFacets() {
  return useQuery({
    queryKey: libraryKeys.facets(),
    queryFn: libraryApi.facets,
    staleTime: 30_000,
  });
}

export function useLibraryDetail(id: string | null) {
  return useQuery({
    queryKey: libraryKeys.detail(id ?? ''),
    queryFn: () => libraryApi.detail(id ?? ''),
    enabled: !!id,
    /* 30 秒内不重拉：详情里有就地改名与标签编辑，聚焦窗口时刷新会把输入冲掉 */
    staleTime: 30_000,
  });
}

/**
 * 标签计数按入口变化，所以 scope 进 queryKey；不保留上一屏，避免个人/小组数字串味。
 *
 * `scope.tagIds` 是**候选范围**：只统计符合这组标签的素材。
 * 模板库用它显示「这批素材身上实际有的二级标签」——
 * 按全库算会列出一堆这批素材一个都没挂的标签，用户点了只得到空列表。
 */
export function useLibraryTags(scope: LibraryTagScope, options?: { enabled?: boolean }) {
  return useQuery({
    queryKey: libraryKeys.tagList(scope),
    queryFn: () => libraryApi.tags(scope),
    staleTime: 30_000,
    /* 默认沿用原行为（挂载即请求）；只有「按需出现」的调用方（选择器的标签筛选）
       才用 enabled=false 避免打开页就多打一次词表。 */
    enabled: options?.enabled ?? true,
  });
}

/** 选择器：硬过滤 `state=active` */
export function useLibrarySelection(params: {
  keyword?: string;
  kind?: string;
  tagIds?: string[];
  /** 服务端排除的资产 id（「已在该位置」）；不存在时不传这个键 */
  excludeLibraryAssetIds?: string[];
  page?: number;
  pageSize?: number;
  /** 一级入口：模板工作台用 `personal` / `team` 表达「我的 / 公共」 */
  library?: string;
  /** 只挑某一类来源（原片 = `template_source` + `imported`） */
  origin?: string[];
  /** 暂不需要这份候选时先不发请求 */
  enabled?: boolean;
}) {
  const { enabled = true, ...rest } = params;
  return useQuery({
    queryKey: libraryKeys.selection(rest),
    queryFn: () => libraryApi.selection(rest),
    placeholderData: (previous) => previous,
    enabled,
  });
}

/**
 * 侧栏悬浮选择器的数据源：滚动追加，不走「上一页 / 下一页」。
 *
 * 侧栏只有三百来像素宽，翻页会丢掉「刚才看到的那张在哪」，而拖拽恰恰依赖
 * 用户还看得见它。下一页由 `loaded >= total` 判定，不额外要 total_pages 字段。
 */
export function useLibrarySelectionInfinite(params: {
  keyword?: string;
  kind?: string;
  tagIds?: string[];
  purpose?: string;
  pageSize?: number;
  /** 「显示全部」之前不要发这些请求：每个槽位一挂载就翻页会把列表页打爆 */
  enabled?: boolean;
}) {
  const { enabled = true, ...rest } = params;
  return useInfiniteQuery({
    // 与 useLibrarySelection 共用 `selection` 前缀，但键里多一个 marks，避免命中缓存里
    // 那份「单页结构」的数据（两者形状不同，共用会让某一方读到 undefined）
    queryKey: libraryKeys.selection({ ...rest, infinite: true }),
    queryFn: ({ pageParam }) =>
      libraryApi.selection({ ...rest, page: pageParam }),
    enabled,
    initialPageParam: 1,
    getNextPageParam: (last) => {
      const loaded = (last.page ?? 1) * (last.pageSize ?? 24);
      return loaded < (last.total ?? 0) ? (last.page ?? 1) + 1 : undefined;
    },
  });
}

export function useMyGroups() {
  return useQuery({ queryKey: libraryKeys.groups(), queryFn: libraryApi.groups, staleTime: 60_000 });
}

/** 列表 / 分面 / 详情 / 标签计数一起失效：打标与去标会同时改这四处 */
function useInvalidateLibrary() {
  const client = useQueryClient();
  return () => {
    void client.invalidateQueries({ queryKey: libraryKeys.lists() });
    void client.invalidateQueries({ queryKey: libraryKeys.facets() });
    void client.invalidateQueries({ queryKey: libraryKeys.details() });
    void client.invalidateQueries({ queryKey: libraryKeys.tags() });
    void client.invalidateQueries({ queryKey: libraryKeys.selections() });
  };
}

export function usePatchAsset() {
  const invalidate = useInvalidateLibrary();
  return useMutation({
    mutationFn: ({ id, body }: { id: string; body: AssetPatchIn }) => libraryApi.patch(id, body),
    onSuccess: invalidate,
  });
}

export function useDeleteAsset() {
  const invalidate = useInvalidateLibrary();
  return useMutation({
    mutationFn: ({
      id,
      revokeOwnGroupShare,
      revokeShared,
      reason,
    }: {
      id: string;
      revokeOwnGroupShare?: boolean;
      revokeShared?: boolean;
      reason?: string;
    }) => libraryApi.remove(id, { revokeOwnGroupShare, revokeShared, reason }),
    onSuccess: invalidate,
  });
}

export function useDraftDecision() {
  const invalidate = useInvalidateLibrary();
  return useMutation({
    mutationFn: ({
      id,
      action,
      body,
    }: {
      id: string;
      action: 'approve' | 'reject';
      body: DraftDecisionIn;
    }) =>
      action === 'approve'
        ? libraryApi.approveDraft(id, body)
        : libraryApi.rejectDraft(id, body),
    onSuccess: invalidate,
  });
}

export function useRestoreAsset() {
  const invalidate = useInvalidateLibrary();
  return useMutation({ mutationFn: (id: string) => libraryApi.restore(id), onSuccess: invalidate });
}

export function usePurgeAsset() {
  const invalidate = useInvalidateLibrary();
  return useMutation({ mutationFn: (id: string) => libraryApi.purge(id), onSuccess: invalidate });
}

export function useBulkAction() {
  const invalidate = useInvalidateLibrary();
  return useMutation({
    mutationFn: (body: BulkIn) => libraryApi.bulk(body),
    onSettled: invalidate,
  });
}

export function useUploadAsset() {
  const invalidate = useInvalidateLibrary();
  return useMutation({
    mutationFn: ({
      file,
      kind,
      onProgress,
    }: {
      file: File;
      kind: 'image' | 'audio' | 'video' | 'text';
      onProgress?: (ratio: number) => void;
    }) => libraryApi.upload(file, kind, { onProgress }),
    onSuccess: invalidate,
  });
}

/** 原片视频上传：走后端 `/library/source-videos`，来源由服务端写死 `template_source`。 */
export function useUploadSourceVideo() {
  const invalidate = useInvalidateLibrary();
  return useMutation({
    mutationFn: ({
      file,
      onProgress,
    }: {
      file: File;
      onProgress?: (ratio: number) => void;
    }) => libraryApi.uploadSourceVideo(file, { onProgress }),
    onSuccess: invalidate,
  });
}

/**
 * 封装列表（模板库槽位选择器用）。
 *
 * `tagIds` 传**槽位的候选标签**：后端只返回「成员标签与之有交集」的包 ——
 * 这就是「这个包能不能填这一格」的判据，所以前端不需要自己筛成员。
 */
export function useLibraryPacks(
  params: {tagIds?: string[]; keyword?: string; mode?: 'any' | 'all'},
  enabled = true,
) {
  /* 依赖用**排序后拼串**：候选标签是一个集合，顺序不同不该触发重新请求，
    而数组作为 queryKey 的片段每次渲染都是新引用。 */
  const key = [...(params.tagIds ?? [])].sort().join(',');
  return useQuery({
    queryKey: [...libraryKeys.all, 'packs', key, params.keyword ?? '', params.mode ?? 'any'],
    queryFn: () => libraryApi.packsPage({...params, page: 1, pageSize: 100}),
    enabled,
  });
}

/** 单个封装详情（成员明细）：选包后按成员的标签分发到各槽位 */
export function useLibraryPack(id: string | null) {
  return useQuery({
    queryKey: [...libraryKeys.all, 'pack', id ?? ''],
    queryFn: () => libraryApi.pack(id as string),
    enabled: !!id,
  });
}

/**
 * 改封装（名字 / 成员）。
 *
 * 失效范围与建包一致：换成员会让包身上的标签重算、成员从列表消失/回来，
 * 选择器也要跟着改「已在封装里」的标注。
 */
export function useUpdatePack() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({id, ...body}: {id: string; name?: string; assetIds?: string[]}) =>
      libraryApi.updatePack(id, body),
    onSuccess: () => client.invalidateQueries({ queryKey: libraryKeys.all }),
  });
}

/**
 * 建封装。
 *
 * **失效范围要大**：建完之后成员从资产库列表消失（成员不单列），包的卡片
 * 出现在列表里，选择器要开始给它们标「已在封装里」。三处缓存任一没刷，
 * 用户看到的就是「我建了个包，但库里什么都没变 / 那几张图还在」。
 */
export function useCreatePack() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (body: {name: string; assetIds: string[]}) => libraryApi.createPack(body),
    /* 一刀切失效整个 `library` 前缀：建完之后变的东西太多 —— 列表多了包、
       成员从列表消失、侧栏角标变了、选择器要标「已在封装里」。逐个点名
       迟早漏一个，而漏掉的表现是「建了包但库里什么都没变」。建包是低频
       操作，多刷几次查询不心疼。 */
    onSuccess: () => client.invalidateQueries({ queryKey: libraryKeys.all }),
  });
}

export function useCreateTag() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ name, parentId }: { name: string; parentId?: string }) =>
      libraryApi.createTag(name, parentId),
    onSuccess: () => client.invalidateQueries({ queryKey: libraryKeys.tags() }),
  });
}

/** 改名 / 移动 / 删除都要让标签计数与所有打标选择器一起回流 */
function useInvalidateTags() {
  const client = useQueryClient();
  return () => {
    void client.invalidateQueries({ queryKey: libraryKeys.tags() });
    void client.invalidateQueries({ queryKey: libraryKeys.lists() });
    void client.invalidateQueries({ queryKey: libraryKeys.details() });
  };
}

export function useRenameTag() {
  const invalidate = useInvalidateTags();
  return useMutation({
    mutationFn: ({ id, name }: { id: string; name: string }) =>
      libraryApi.renameTag(id, name),
    onSuccess: invalidate,
  });
}

export function useMoveTag() {
  const invalidate = useInvalidateTags();
  return useMutation({
    mutationFn: ({ id, parentId }: { id: string; parentId: string | null }) =>
      libraryApi.moveTag(id, parentId),
    onSuccess: invalidate,
  });
}

export function useDeleteTag() {
  const invalidate = useInvalidateTags();
  return useMutation({
    mutationFn: (id: string) => libraryApi.deleteTag(id),
    onSuccess: invalidate,
  });
}

/* ------------------------------------------------------------------ 共享 */

export function useShareRequests(scope: 'mine' | 'pending', enabled = true) {
  return useQuery({
    queryKey: libraryKeys.requests(scope),
    queryFn: () => libraryApi.shareRequests(scope),
    enabled,
    staleTime: 15_000,
  });
}

function useInvalidateRequests() {
  const client = useQueryClient();
  const invalidate = useInvalidateLibrary();
  return () => {
    invalidate();
    void client.invalidateQueries({ queryKey: [...libraryKeys.all, 'requests'] });
  };
}

export function useCreateShareRequest() {
  const invalidate = useInvalidateRequests();
  return useMutation({
    mutationFn: (body: ShareRequestIn) => libraryApi.createShareRequest(body),
    onSuccess: invalidate,
  });
}

export function useDecideShareRequest() {
  const invalidate = useInvalidateRequests();
  return useMutation({
    mutationFn: ({
      id,
      approve,
      body,
    }: {
      id: string;
      approve: boolean;
      body: ShareDecisionIn;
    }) =>
      approve
        ? libraryApi.approveShareRequest(id, body)
        : libraryApi.rejectShareRequest(id, body),
    onSuccess: invalidate,
  });
}

export function useCancelShareRequest() {
  const invalidate = useInvalidateRequests();
  return useMutation({
    mutationFn: (id: string) => libraryApi.cancelShareRequest(id),
    onSuccess: invalidate,
  });
}

/* -------------------------------------------------------------- 批量下载 */

export function useDownloadJobs(enabled = true) {
  return useQuery({
    queryKey: libraryKeys.downloads(),
    queryFn: libraryApi.downloads,
    enabled,
    /* 有任务在跑时轮询，全部落定就停：每秒一次足够，别再拿 refetchInterval 猜 */
    refetchInterval: (query) =>
      (query.state.data ?? []).some((job) => job.status === 'queued' || job.status === 'running')
        ? 1_500
        : false,
  });
}

export function useCreateDownload() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (body: DownloadIn) => libraryApi.createDownload(body),
    onSuccess: () => client.invalidateQueries({ queryKey: libraryKeys.downloads() }),
  });
}

/**
 * 取打包好的 zip 并触发保存。
 *
 * mock 模式下适配器回的是 `{code,message,data}` 对象而不是二进制，
 * 这里显式拦一道：宁可提示「演示环境不生成压缩包」，也不给用户存下
 * 一个扩展名是 .zip、打开却报损坏的文件。
 */
export function useSaveDownload() {
  return useMutation({
    mutationFn: async ({ id, filename }: { id: string; filename: string }) => {
      const payload = await libraryApi.downloadFile(id);
      if (!(payload instanceof Blob)) {
        throw new ApiError('演示模式不会生成真实压缩包', -1);
      }
      saveBlob(payload, filename);
      return payload.size;
    },
  });
}

/* ------------------------------------------------------------------ 媒体 */

/**
 * 下载单个资产的原件。与打包下载共用同一道「mock 回的不是二进制」判定：
 * 宁可提示，也不写一个打不开的文件到用户磁盘上。
 */
export function useSaveAssetFile() {
  return useMutation({
    mutationFn: async ({ id, filename }: { id: string; filename: string }) => {
      const payload = await libraryApi.file(id);
      if (!(payload instanceof Blob)) {
        throw new ApiError('演示模式没有真实文件字节', -1);
      }
      saveBlob(payload, filename);
      return payload.size;
    },
  });
}

/**
 * 取受保护的媒体字节并转成 object URL（视频/音频预览用）。
 *
 * 不能直接把 `/library/assets/{id}/file` 塞进 `<video src>`：那个地址要 Bearer 头，
 * 浏览器发媒体请求时不会带上，结果是 401 而不是画面。
 *
 * **视频走 `/stream`（派生流），不走 `/file`（原片）**：原片可能是 10-bit HEVC /
 * H.264 High10，浏览器 `<video>` 解不出 → 画面是一块黑。派生的 H.264 8-bit
 * 流才是浏览器能播的。`/stream` 只对 video 有效，所以按 kind 分流：
 * 音频/图片仍是 `/file`。
 */
export function useLibraryMedia(
  assetId: string | null,
  enabled: boolean,
  kind?: LibraryAssetKind,
) {
  const client = useQueryClient();
  const source = kind === 'video' ? 'stream' : 'file';
  const queryKey = libraryKeys.media(assetId ?? '', source);
  const active = !!assetId && enabled;
  const query = useQuery({
    queryKey,
    enabled: active,
    staleTime: 5 * 60_000,
    /* 视频字节是大 Blob：卸载即释放，不在缓存里留 5 分钟 */
    gcTime: 0,
    queryFn: async () =>
      kind === 'video' ? libraryApi.stream(assetId ?? '') : libraryApi.file(assetId ?? ''),
  });

  /* 关闭/悬停结束时组件仍挂着，enabled=false 的查询照样被观察者订阅、Blob
     不会因 gcTime 回收；这里主动 reset 把数据清回 undefined（setQueryData 遇
     undefined 会跳过，必须用 resetQueries）。enabled=false 不算 active，不会触发重拉。 */
  useEffect(() => {
    if (!active) void client.resetQueries({ queryKey, exact: true });
    // queryKey 每次渲染都是新数组，按原始值作依赖（哈希后的 key 相同）。
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [client, assetId, source, active]);

  const [url, setUrl] = useState<string | undefined>();

  useEffect(() => {
    if (!(query.data instanceof Blob)) {
      setUrl(undefined);
      return undefined;
    }
    const objectUrl = URL.createObjectURL(query.data);
    setUrl(objectUrl);
    return () => URL.revokeObjectURL(objectUrl);
  }, [query.data]);

  return { url, ...query };
}

/**
 * 取悬浮大图并转成 object URL。
 *
 * **只在真的要显示时才发请求**：网格里几十张缩略图，悬停一张才拉那一张。
 * 保留 5 分钟缓存：模板库/模板封装之间来回切页时封面能立刻显示，不会每次
 * 重新拉 /large 导致整片卡片先空白一瞬（视频字节在 useLibraryMedia 里另算）。
 *
 * **用 useLayoutEffect 建 object URL**：缓存命中时第二次进页面，`useQuery`
 * 同步返回 Blob，但 `useEffect` 要等浏览器画完这一帧才执行 —— 中间那一帧
 * 调用方拿到的 `url` 是 undefined，会退回旧缩略图（视频是首帧），下一帧再
 * 跳到大图（代表帧）。layout effect 在绘制前同步 flush，用户看不到这一次
 * 回退；StrictMode 下清理后重新 setup 会再建一个 URL，不会留下被撤销的 blob。
 */
export function useLibraryLargePreview(assetId: string | null, enabled: boolean) {
  const query = useQuery({
    queryKey: libraryKeys.large(assetId ?? ''),
    enabled: !!assetId && enabled,
    staleTime: 5 * 60_000,
    queryFn: async () => libraryApi.large(assetId ?? ''),
  });

  const [url, setUrl] = useState<string | undefined>();

  useLayoutEffect(() => {
    if (!(query.data instanceof Blob)) {
      setUrl(undefined);
      return undefined;
    }
    const objectUrl = URL.createObjectURL(query.data);
    setUrl(objectUrl);
    return () => URL.revokeObjectURL(objectUrl);
  }, [query.data]);

  return { url, ...query };
}

/* -------------------------------------------------------------- 文本资产 */

/** 文本写操作会同时改「列表摘要 / 详情 / 正文 / 版本历史」四处缓存，一起失效 */
function useInvalidateText() {
  const client = useQueryClient();
  const invalidateLibrary = useInvalidateLibrary();
  return (id: string) => {
    invalidateLibrary();
    void client.invalidateQueries({ queryKey: libraryKeys.texts(id) });
    void client.invalidateQueries({ queryKey: libraryKeys.textVersions(id) });
  };
}

/** 读正文与当前内容版本。编辑器每次打开都重新取，保证 expectedVersion 是最新的。 */
export function useReadText(id: string | null, enabled = true) {
  return useQuery({
    queryKey: libraryKeys.texts(id ?? ''),
    queryFn: () => libraryApi.readText(id ?? ''),
    enabled: !!id && enabled,
  });
}

export function useTextVersions(id: string | null, enabled = true) {
  return useQuery({
    queryKey: libraryKeys.textVersions(id ?? ''),
    queryFn: () => libraryApi.listTextVersions(id ?? ''),
    enabled: !!id && enabled,
  });
}

export function useTextVersion(id: string | null, version: number | null, enabled = true) {
  return useQuery({
    queryKey: libraryKeys.textVersion(id ?? '', version ?? 0),
    queryFn: () => libraryApi.readTextVersion(id ?? '', version ?? 0),
    enabled: !!id && version != null && enabled,
  });
}

export function useCreateTextAsset() {
  const invalidate = useInvalidateLibrary();
  return useMutation({
    mutationFn: (body: TextAssetIn) => libraryApi.createTextAsset(body),
    onSuccess: invalidate,
  });
}

export function useUpdateText() {
  const invalidate = useInvalidateText();
  return useMutation({
    mutationFn: ({ id, body }: { id: string; body: TextAssetUpdateIn }) =>
      libraryApi.updateText(id, body),
    onSuccess: (_data, variables) => invalidate(variables.id),
  });
}

export function useRestoreTextVersion() {
  const invalidate = useInvalidateText();
  return useMutation({
    mutationFn: ({ id, body }: { id: string; body: TextAssetRestoreIn }) =>
      libraryApi.restoreTextVersion(id, body),
    onSuccess: (_data, variables) => invalidate(variables.id),
  });
}

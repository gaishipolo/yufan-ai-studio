import { useEffect, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useSessionStore } from '@/shared/access/session';
import { libraryApi } from '@/entities/library/api/library.api';
import type {
  FrameBatchIn,
  FrameBatchOut,
  FrameBatchRetryIn,
  FrameBatchSelectIn,
  SpecCompileIn,
  modules__template_pack__spec_schema__TagIn,
  modules__template_pack__spec_schema__TagParentIn,
} from '@/shared/api/schema';
import type {
  SpecDateField,
  SpecSortKey,
} from '@app/entities/template-spec/model/specFilters';
import { frameBatchPollInterval, specApi } from './spec.api';

/** 列表与详情共用一个前缀；发布/停用会改状态，失效范围覆盖同前缀。 */
export const specKeys = {
  all: (owner: string) => ['template-specs', owner] as const,
  list: (owner: string, status: string) => [...specKeys.all(owner), 'list', status] as const,
  detail: (owner: string, key: string) => [...specKeys.all(owner), 'detail', key] as const,
};

export interface SpecsListOptions {
  /** 按模板名称 / key 关键词筛（服务端过滤，翻页不会漏）。 */
  keyword?: string;
  sort?: SpecSortKey;
  dateField?: SpecDateField;
  dateFrom?: string;
  dateTo?: string;
  page?: number;
  pageSize?: number;
}

/**
 * 模板封装（本人列表）。
 *
 * 标签 / 关键词 / 状态 / 排序 / 日期范围全部进 queryKey 并走服务端过滤：
 * 缺一个都会「改了筛选却读到上一组缓存」或在分页里漏数据。
 */
export function useSpecs(
  status = '',
  tagIds: string[] = [],
  options: SpecsListOptions = {},
) {
  const owner = useSessionStore(s => s.subject.id);
  const sort = options.sort ?? '-updatedAt';
  const dateFrom = options.dateFrom ?? '';
  const dateTo = options.dateTo ?? '';
  const hasRange = Boolean(dateFrom || dateTo);
  const rangeField: SpecDateField = options.dateField ?? 'updatedAt';
  const dateField = hasRange ? rangeField : '';
  const keyword = options.keyword?.trim() ?? '';
  const page = Math.max(1, options.page ?? 1);
  const pageSize = options.pageSize ?? 100;
  return useQuery({
    queryKey: [
      ...specKeys.list(owner, status),
      'tags',
      tagIds,
      sort,
      dateField,
      dateFrom,
      dateTo,
      keyword,
      page,
      pageSize,
    ],
    queryFn: () =>
      specApi.list({
        status: status || undefined,
        tagIds: tagIds.length ? tagIds : undefined,
        sort,
        keyword: keyword || undefined,
        ...(hasRange
          ? {dateField: rangeField, dateFrom: dateFrom || undefined, dateTo: dateTo || undefined}
          : {}),
        page,
        pageSize,
      }),
  });
}

/** 回收站：已软删的规格。与「我的草稿」互斥，所以单开一个查询键。 */
export function useTrashedSpecs() {
  const owner = useSessionStore(s => s.subject.id);
  return useQuery({
    queryKey: [...specKeys.all(owner), 'trash'],
    queryFn: () => specApi.trash({pageSize: 100}),
  });
}

/**
 * 编辑页要显示的**上限**。
 *
 * 后端常量（`core/template_spec/models.py`），以前前端各抄一份 +
 * 一条「对着 openapi 读一遍」的漂移守卫。现在只有一处真值 —— 调上限只改后端。
 * 上限不会在会话中途变，所以缓存久一点（10 分钟）就够了。
 */
export function useSpecLimits() {
  return useQuery({
    queryKey: ['template-specs', 'limits'],
    queryFn: specApi.limits,
    staleTime: 10 * 60 * 1000,
  });
}

/** 帧候选批次的查询键：模板 key + 版本（列表）/批次 id（详情）/候选图。 */
export const frameBatchKeys = {
  all: (key: string) => ['template-specs', 'frame-batches', key] as const,
  list: (key: string, version?: number | null) =>
    ['template-specs', 'frame-batches', key, 'list', version ?? 'all'] as const,
  detail: (key: string, batchId: string) =>
    ['template-specs', 'frame-batches', key, 'detail', batchId] as const,
  candidateImage: (key: string, batchId: string, candidateId: string) =>
    ['template-specs', 'frame-batches', key, 'candidate-image', batchId, candidateId] as const,
  framePreview: (assetId: string, timeSec: number) =>
    ['library', 'frame-preview', assetId, timeSec] as const,
};

/** Blob → object URL（创建/撤销成对，组件卸载或数据变化时释放）。 */
function useBlobObjectUrl(data: unknown): string | undefined {
  const [url, setUrl] = useState<string | undefined>();
  useEffect(() => {
    if (!(data instanceof Blob)) {
      setUrl(undefined);
      return undefined;
    }
    if (typeof URL === 'undefined' || typeof URL.createObjectURL !== 'function') {
      setUrl(undefined);
      return undefined;
    }
    const objectUrl = URL.createObjectURL(data);
    setUrl(objectUrl);
    return () => {
      if (typeof URL.revokeObjectURL === 'function') URL.revokeObjectURL(objectUrl);
    };
  }, [data]);
  return url;
}

/** 某模板（某版本）的本人未过期/未丢弃批次列表（恢复用）。 */
export function useFrameBatches(
  key: string | null,
  version?: number | null,
  enabled = true,
) {
  return useQuery({
    queryKey: frameBatchKeys.list(key ?? '', version),
    queryFn: () => specApi.listFrameBatches(key ?? '', version ?? undefined),
    enabled: enabled && Boolean(key),
    staleTime: 5_000,
  });
}

/**
 * 帧候选批次详情。非终态（queued/running）每 3s 轮询，终态/过期/丢弃停止。
 */
export function useFrameBatch(
  key: string | null,
  batchId: string | null,
  enabled = true,
) {
  return useQuery({
    queryKey: frameBatchKeys.detail(key ?? '', batchId ?? ''),
    queryFn: () => specApi.getFrameBatch(key ?? '', batchId ?? ''),
    enabled: enabled && Boolean(key) && Boolean(batchId),
    refetchInterval: query =>
      frameBatchPollInterval(query.state.data as FrameBatchOut | undefined),
  });
}

export function useCreateFrameBatch(key: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (payload: FrameBatchIn) => specApi.createFrameBatch(key, payload),
    onSuccess: batch => {
      client.setQueryData(frameBatchKeys.detail(key, batch.id), batch);
      void client.invalidateQueries({queryKey: frameBatchKeys.list(key, batch.specVersion)});
    },
  });
}

export function useSelectFrameBatch(key: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({
      batchId,
      selections,
    }: {
      batchId: string;
      selections: FrameBatchSelectIn['selections'];
    }) => specApi.selectFrameBatch(key, batchId, {selections: selections ?? {}}),
    onSuccess: batch => {
      client.setQueryData(frameBatchKeys.detail(key, batch.id), batch);
    },
  });
}

export function useRetryFrameBatch(key: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({
      batchId,
      candidateIds,
    }: {
      batchId: string;
      candidateIds?: FrameBatchRetryIn['candidateIds'];
    }) => specApi.retryFrameBatch(key, batchId, candidateIds ? {candidateIds} : {}),
    onSuccess: batch => {
      client.setQueryData(frameBatchKeys.detail(key, batch.id), batch);
    },
  });
}

export function useDiscardFrameBatch(key: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (batchId: string) => specApi.discardFrameBatch(key, batchId),
    onSuccess: (_data, batchId) => {
      client.removeQueries({queryKey: frameBatchKeys.detail(key, batchId)});
      void client.invalidateQueries({queryKey: frameBatchKeys.all(key)});
    },
  });
}

/** 候选帧图片 blob → object URL（owner/未过期才可读）。 */
export function useFrameCandidateImage(
  key: string | null,
  batchId: string | null,
  candidateId: string | null,
  enabled = true,
) {
  const query = useQuery({
    queryKey: frameBatchKeys.candidateImage(
      key ?? '',
      batchId ?? '',
      candidateId ?? '',
    ),
    queryFn: () =>
      specApi.frameCandidateImage(key ?? '', batchId ?? '', candidateId ?? ''),
    enabled: enabled && Boolean(key) && Boolean(batchId) && Boolean(candidateId),
    staleTime: 5 * 60_000,
    retry: false,
  });
  return {url: useBlobObjectUrl(query.data), ...query};
}

/** 模板库帧源预览：`libraryApi.frame(assetId, timeSec)` blob → object URL。 */
export function useFramePreview(
  assetId: string | null,
  timeSec: number | null,
  enabled = true,
) {
  const query = useQuery({
    queryKey: frameBatchKeys.framePreview(assetId ?? '', timeSec ?? 0),
    queryFn: () => libraryApi.frame(assetId ?? '', timeSec ?? 0),
    enabled: enabled && Boolean(assetId) && timeSec !== null,
    staleTime: 5 * 60_000,
    retry: false,
  });
  return {url: useBlobObjectUrl(query.data), ...query};
}

/** 模板库（填表）的两个集合：已发布、测试中。 */
export type LibraryStatus = 'published' | 'testing';

export interface PublishedSpecsOptions {
  sort?: SpecSortKey;
  dateField?: SpecDateField;
  dateFrom?: string;
  dateTo?: string;
  /** 只看当前用户自己封装的模板（服务端按 owner 过滤：一页只有 100 条，前端筛会漏）。 */
  mine?: boolean;
  /** 按模板名称 / key 关键词筛（服务端过滤，翻页不会漏）。 */
  keyword?: string;
  /** 按封装人显示名或账号 id 筛（服务端过滤，翻页不会漏）。 */
  ownerKeyword?: string;
  /** 服务端分页页码（从 1 开始）；不传按第 1 页。 */
  page?: number;
  /** 每页条数（后端上限 100）；库内模板超过一页时靠它翻页。 */
  pageSize?: number;
}

/** 模板库（填表）读的是**已发布 / 测试中**的规格，与「我的草稿」不是一个集合。 */
export function usePublishedSpecs(
  tagIds: string[] = [],
  status: LibraryStatus = 'published',
  options: PublishedSpecsOptions = {},
) {
  const owner = useSessionStore(s => s.subject.id);
  const sort = options.sort ?? '-updatedAt';
  const dateFrom = options.dateFrom ?? '';
  const dateTo = options.dateTo ?? '';
  const hasRange = Boolean(dateFrom || dateTo);
  const rangeField: SpecDateField = options.dateField ?? 'updatedAt';
  const dateField = hasRange ? rangeField : '';
  const mine = options.mine ?? false;
  const keyword = options.keyword?.trim() ?? '';
  const ownerKeyword = options.ownerKeyword?.trim() ?? '';
  const page = Math.max(1, options.page ?? 1);
  const pageSize = options.pageSize ?? 100;
  return useQuery({
    queryKey: [
      ...specKeys.all(owner),
      'published',
      status,
      tagIds,
      sort,
      dateField,
      dateFrom,
      dateTo,
      mine,
      keyword,
      ownerKeyword,
      page,
      pageSize,
    ],
    queryFn: () =>
      specApi.published({
        status,
        tagIds: tagIds.length ? tagIds : undefined,
        sort,
        mine: mine || undefined,
        keyword: keyword || undefined,
        ownerKeyword: ownerKeyword || undefined,
        ...(hasRange
          ? {dateField: rangeField, dateFrom: dateFrom || undefined, dateTo: dateTo || undefined}
          : {}),
        page,
        pageSize,
      }),
    /* 切标签 / 翻页只换筛选，保留上一份结果；切状态 / 切「只看自己的」/ 切关键词或封装人
       是换集合，不能用上一份顶替。没有它切标签会整页进入 isLoading 骨架屏。 */
    placeholderData: (previous, previousQuery) =>
      previousQuery?.queryKey[3] === status &&
      previousQuery?.queryKey[9] === mine &&
      previousQuery?.queryKey[10] === keyword &&
      previousQuery?.queryKey[11] === ownerKeyword
        ? previous
        : undefined,
  });
}

/**
 * 模板独立标签词表。词表改动影响所有模板卡片，缓存 30 秒够用。
 *
 * `scope` 是**计数口径**，不是词表范围：词表始终是同一份，只是数字按入口
 * 对齐（模板封装=我的全部状态，模板库=已发布/测试中）——否则标签写 N、点进去不是 N。
 */
export function useTemplateTags(
  scope: 'all' | 'mine' | 'published' = 'all',
  status: LibraryStatus = 'published',
) {
  const countStatus = scope === 'published' ? status : null;
  return useQuery({
    queryKey: ['template-specs', 'tags', scope, countStatus],
    queryFn: () => specApi.tags(scope, status),
    staleTime: 30_000,
    /* 切模板库状态时保留标签栏；只有同一 scope 的旧数据才可顶替。 */
    placeholderData: (previous, previousQuery) =>
      previousQuery?.queryKey[2] === scope ? previous : undefined,
  });
}

/** 编译是纯映射（不落库、不建任务），所以没有失效范围要管。 */
export function useSpecCompile() {
  return useMutation({
    mutationFn: ({key, payload}: {key: string; payload: SpecCompileIn}) =>
      specApi.compile(key, payload),
  });
}

/**
 * 右栏的预估花费：这个模板（这一版、当前选中模型）近 30 天每次成功的平均净额。
 * 模型进 query key：同模板不同模型单价不同，换模型必须重新问。
 *
 * `enabled` 挂在 key 上：没选模板就不问。预估只是给人一个量级 —— 端口没接
 * （mock 环境）、样本不足都不该让右栏变成错误页，所以不做重试：失败一次就
 * 让调用方显示「样本不足」，这比连打三次后端更诚实。
 */
export function useSpecEstimatedCost(
  key: string | null,
  version: number | null,
  model: string | null,
  enabled = true,
) {
  const owner = useSessionStore(s => s.subject.id);
  return useQuery({
    queryKey: [...specKeys.all(owner), 'estimated-cost', key, version, model] as const,
    queryFn: () => specApi.estimatedCost(key as string, version ?? undefined, model ?? undefined),
    enabled: enabled && Boolean(key),
    staleTime: 60_000,
    retry: false,
  });
}

/**
 * 多模型模板的各模型预估：一次请求带回每个模型一份，前端算区间。
 * 只在模板声明了多款模型时启用；单模型仍走 `useSpecEstimatedCost`。
 */
export function useSpecEstimatedCostModels(
  key: string | null,
  version: number | null,
  models: string[],
) {
  const owner = useSessionStore(s => s.subject.id);
  const modelKey = models.join(',');
  return useQuery({
    queryKey: [...specKeys.all(owner), 'estimated-cost-models', key, version, modelKey] as const,
    queryFn: () =>
      specApi.estimatedCostModels(key as string, version ?? undefined, models),
    enabled: Boolean(key) && models.length > 1,
    staleTime: 60_000,
    retry: false,
  });
}

export function useSpecMutations() {
  const client = useQueryClient();
  const owner = useSessionStore(s => s.subject.id);
  const refresh = () => {
    // 一个前缀覆盖全部：`list` / `trash` / `published` 都挂在 `specKeys.all(owner)`
    // 下面，模板库（填表）读的正是 `published` 那一份，所以这里不需要第二句。
    // 曾经还失效过一个 `['template-library', owner]` —— 那个键**不存在**
    // （没有任何查询用它），空转却让人以为有第二个缓存命名空间（审查 3.5）。
    void client.invalidateQueries({queryKey: specKeys.all(owner)});
    /* 标签上的计数按入口分状态统计（模板库读的是「已发布 / 测试中」），
       发布/停用会让这些数字变，而 `['template-specs', 'tags', ...]` 不在
       `specKeys.all(owner)` 这棵前缀下面，得单独失效一次。 */
    void client.invalidateQueries({queryKey: ['template-specs', 'tags']});
  };
  return {
    validate: useMutation({mutationFn: specApi.validate}),
    save: useMutation({mutationFn: specApi.save, onSettled: refresh}),
    /* 409（revision 冲突）后的恢复路径：拉一次服务端最新详情，拿到真实 revision。 */
    refreshRevision: useMutation({mutationFn: (key: string) => specApi.detail(key)}),
    publish: useMutation({
      mutationFn: ({key, expectedRevision}: {key: string; expectedRevision?: number}) =>
        specApi.publish(key, expectedRevision),
      onSettled: refresh,
    }),
    publishTest: useMutation({
      mutationFn: ({
        key,
        expectedRevision,
      }: {
        key: string;
        expectedRevision?: number;
      }) => specApi.publishTest(key, expectedRevision),
      onSettled: refresh,
    }),
    disable: useMutation({mutationFn: specApi.disable, onSettled: refresh}),
    withdraw: useMutation({mutationFn: specApi.withdraw, onSettled: refresh}),
    remove: useMutation({mutationFn: specApi.remove, onSettled: refresh}),
    restore: useMutation({mutationFn: specApi.restore, onSettled: refresh}),
  };
}

/** 词表管理（改名/移动/删除会改所有模板卡片上的标签显示）。 */
export function useTemplateTagMutations() {
  const client = useQueryClient();
  const refresh = () => {
    void client.invalidateQueries({queryKey: ['template-specs', 'tags']});
    void client.invalidateQueries({queryKey: ['template-specs']});
  };
  return {
    create: useMutation({
      mutationFn: (payload: modules__template_pack__spec_schema__TagIn) => specApi.createTag(payload),
      onSettled: refresh,
    }),
    rename: useMutation({
      mutationFn: ({id, payload}: {id: string; payload: modules__template_pack__spec_schema__TagIn}) =>
        specApi.renameTag(id, payload),
      onSettled: refresh,
    }),
    move: useMutation({
      mutationFn: ({id, payload}: {id: string; payload: modules__template_pack__spec_schema__TagParentIn}) =>
        specApi.moveTag(id, payload),
      onSettled: refresh,
    }),
    remove: useMutation({
      mutationFn: (id: string) => specApi.deleteTag(id),
      onSettled: refresh,
    }),
  };
}

/** 给模板打标签：只改 head 的 tag_ids，不碰草稿/发布。 */
export function useSpecTagMutations() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({key, tagIds}: {key: string; tagIds: string[]}) =>
      specApi.setTags(key, {tagIds}),
    onSettled: () => {
      void client.invalidateQueries({queryKey: ['template-specs']});
    },
  });
}

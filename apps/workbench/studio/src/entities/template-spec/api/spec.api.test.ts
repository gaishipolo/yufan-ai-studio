import {beforeEach, describe, expect, it, vi} from 'vitest';
import {api} from '@/shared/api/http';
import {REPEATED_ARRAY} from '@/shared/api/query-params';
import {COMPILE_TIMEOUT_MS, specApi} from './spec.api';
import {useFrameBatch, usePublishedSpecs, useSpecs} from './spec.queries';

const queryMock = vi.hoisted(() => ({
  options: null as unknown,
}));

vi.mock('@tanstack/react-query', () => ({
  useQuery: (options: unknown) => {
    queryMock.options = options;
    return options;
  },
  useMutation: (options: unknown) => options,
  useQueryClient: () => ({}),
}));

vi.mock('@/shared/access/session', () => ({
  useSessionStore: (selector: (state: {subject: {id: string}}) => unknown) =>
    selector({subject: {id: 'u_owner'}}),
}));

vi.mock('@/shared/api/http', () => ({
  api: {
    get: vi.fn(),
    post: vi.fn(),
    patch: vi.fn(),
    delete: vi.fn(),
  },
}));

interface CapturedQuery {
  queryKey: unknown[];
  queryFn: () => Promise<unknown>;
  placeholderData?: (
    previous: unknown,
    previousQuery?: {queryKey: unknown[]},
  ) => unknown;
}

function lastQuery(): CapturedQuery {
  return queryMock.options as CapturedQuery;
}

describe('template spec api', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(api.post).mockResolvedValue({});
    vi.mocked(api.get).mockResolvedValue({items: [], total: 0});
  });

  it('compile 单独用 210s 超时，盖住后端 180s 预算', async () => {
    await specApi.compile('demo', {});

    expect(api.post).toHaveBeenCalledWith(
      '/template-specs/demo/compile',
      {},
      {timeout: COMPILE_TIMEOUT_MS},
    );
    expect(COMPILE_TIMEOUT_MS).toBe(210_000);
  });

  it('published 透传排序与日期范围参数', async () => {
    await specApi.published({
      status: 'published',
      sort: '-firstPublishedAt',
      dateField: 'firstPublishedAt',
      dateFrom: '2026-12-01T00:00:00.000Z',
      dateTo: '2026-12-16T00:00:00.000Z',
      pageSize: 100,
    });

    expect(api.get).toHaveBeenCalledWith(
      '/template-specs/published',
      {
        status: 'published',
        sort: '-firstPublishedAt',
        dateField: 'firstPublishedAt',
        dateFrom: '2026-12-01T00:00:00.000Z',
        dateTo: '2026-12-16T00:00:00.000Z',
        pageSize: 100,
      },
      {paramsSerializer: REPEATED_ARRAY},
    );
  });

  it('usePublishedSpecs 默认带 -updatedAt，不发日期字段', async () => {
    usePublishedSpecs();
    const options = lastQuery();
    expect(options.queryKey).toEqual([
      'template-specs',
      'u_owner',
      'published',
      'published',
      [],
      '-updatedAt',
      '',
      '',
      '',
      false,
      '',
      '',
      1,
      100,
    ]);
    await options.queryFn();
    const params = vi.mocked(api.get).mock.calls.at(-1)?.[1] as Record<string, unknown>;
    expect(params.status).toBe('published');
    expect(params.sort).toBe('-updatedAt');
    expect(params.pageSize).toBe(100);
    expect(params.page).toBe(1);
    expect(params.keyword).toBeUndefined();
    expect(params.ownerKeyword).toBeUndefined();
    expect(params.mine).toBeUndefined();
    expect(params).not.toHaveProperty('dateField');
    expect(params).not.toHaveProperty('dateFrom');
    expect(params).not.toHaveProperty('dateTo');
  });

  it('usePublishedSpecs 把排序和日期范围放进 queryKey 与请求，status 仍在下标 3', async () => {
    usePublishedSpecs(['tag-a'], 'testing', {
      sort: '-firstPublishedAt',
      dateField: 'firstPublishedAt',
      dateFrom: '2026-12-01T00:00:00.000Z',
      dateTo: '2026-12-16T00:00:00.000Z',
    });
    const options = lastQuery();
    expect(options.queryKey).toEqual([
      'template-specs',
      'u_owner',
      'published',
      'testing',
      ['tag-a'],
      '-firstPublishedAt',
      'firstPublishedAt',
      '2026-12-01T00:00:00.000Z',
      '2026-12-16T00:00:00.000Z',
      false,
      '',
      '',
      1,
      100,
    ]);
    expect(options.queryKey[3]).toBe('testing');
    await options.queryFn();
    expect(api.get).toHaveBeenLastCalledWith(
      '/template-specs/published',
      {
        status: 'testing',
        tagIds: ['tag-a'],
        sort: '-firstPublishedAt',
        dateField: 'firstPublishedAt',
        dateFrom: '2026-12-01T00:00:00.000Z',
        dateTo: '2026-12-16T00:00:00.000Z',
        page: 1,
        pageSize: 100,
      },
      {paramsSerializer: REPEATED_ARRAY},
    );
  });

  it('usePublishedSpecs 只有起始日期时只发 dateFrom，且不带 dateTo', async () => {
    usePublishedSpecs([], 'published', {dateFrom: '2026-12-01T00:00:00.000Z'});
    const options = lastQuery();
    expect(options.queryKey).toEqual([
      'template-specs',
      'u_owner',
      'published',
      'published',
      [],
      '-updatedAt',
      'updatedAt',
      '2026-12-01T00:00:00.000Z',
      '',
      false,
      '',
      '',
      1,
      100,
    ]);
    await options.queryFn();
    const params = vi.mocked(api.get).mock.calls.at(-1)?.[1] as Record<string, unknown>;
    expect(params.dateField).toBe('updatedAt');
    expect(params.dateFrom).toBe('2026-12-01T00:00:00.000Z');
    expect(params.dateTo).toBeUndefined();
  });

  it('usePublishedSpecs 兼容旧的 (tagIds, status) 两参调用', async () => {
    usePublishedSpecs(['tag-a'], 'testing');
    const options = lastQuery();
    expect(options.queryKey).toEqual([
      'template-specs',
      'u_owner',
      'published',
      'testing',
      ['tag-a'],
      '-updatedAt',
      '',
      '',
      '',
      false,
      '',
      '',
      1,
      100,
    ]);
    await options.queryFn();
    const params = vi.mocked(api.get).mock.calls.at(-1)?.[1] as Record<string, unknown>;
    expect(params.status).toBe('testing');
    expect(params.tagIds).toEqual(['tag-a']);
    expect(params.sort).toBe('-updatedAt');
    expect(params).not.toHaveProperty('dateField');
    expect(params).not.toHaveProperty('dateFrom');
    expect(params).not.toHaveProperty('dateTo');
  });

  it('usePublishedSpecs 的 placeholderData 按 queryKey[3] 的 status 与末尾的 mine 判定', () => {
    usePublishedSpecs();
    const options = lastQuery();
    const previous = {items: [], total: 0};
    expect(
      options.placeholderData?.(previous, {
        queryKey: [
          'template-specs',
          'u_owner',
          'published',
          'published',
          [],
          '-updatedAt',
          '',
          '',
          '',
          false,
          '',
          '',
          1,
          100,
        ],
      }),
    ).toBe(previous);
    expect(
      options.placeholderData?.(previous, {
        queryKey: [
          'template-specs',
          'u_owner',
          'published',
          'testing',
          [],
          '-updatedAt',
          '',
          '',
          '',
          false,
          '',
          '',
          1,
          100,
        ],
      }),
    ).toBeUndefined();
    /* 切「只看自己的」是换集合：不拿上一份（全部模板）数据顶替 */
    expect(
      options.placeholderData?.(previous, {
        queryKey: [
          'template-specs',
          'u_owner',
          'published',
          'published',
          [],
          '-updatedAt',
          '',
          '',
          '',
          true,
          '',
          '',
          1,
          100,
        ],
      }),
    ).toBeUndefined();
  });

  it('usePublishedSpecs 把 mine 放进 queryKey 与请求', async () => {
    usePublishedSpecs([], 'testing', {mine: true});
    const options = lastQuery();
    expect(options.queryKey).toEqual([
      'template-specs',
      'u_owner',
      'published',
      'testing',
      [],
      '-updatedAt',
      '',
      '',
      '',
      true,
      '',
      '',
      1,
      100,
    ]);
    await options.queryFn();
    const params = vi.mocked(api.get).mock.calls.at(-1)?.[1] as Record<string, unknown>;
    expect(params.status).toBe('testing');
    expect(params.mine).toBe(true);
  });

  it('usePublishedSpecs 把关键词、封装人与分页放进 queryKey 与请求', async () => {
    usePublishedSpecs(['tag-a'], 'published', {
      keyword: ' 分页 ',
      ownerKeyword: ' 小明 ',
      page: 2,
      pageSize: 12,
    });
    const options = lastQuery();
    expect(options.queryKey).toEqual([
      'template-specs',
      'u_owner',
      'published',
      'published',
      ['tag-a'],
      '-updatedAt',
      '',
      '',
      '',
      false,
      '分页',
      '小明',
      2,
      12,
    ]);
    await options.queryFn();
    const params = vi.mocked(api.get).mock.calls.at(-1)?.[1] as Record<string, unknown>;
    expect(params.keyword).toBe('分页');
    expect(params.ownerKeyword).toBe('小明');
    expect(params.page).toBe(2);
    expect(params.pageSize).toBe(12);
    expect(params.tagIds).toEqual(['tag-a']);
  });

  it('usePublishedSpecs 翻页保留上一份结果，切关键词/封装人则重取', () => {
    usePublishedSpecs([], 'published', {page: 1});
    const options = lastQuery();
    const previous = {items: [], total: 0};
    const baseKey = ['template-specs', 'u_owner', 'published', 'published', [], '-updatedAt', '', '', '', false];
    expect(
      options.placeholderData?.(previous, {
        queryKey: [...baseKey, '', '', 2, 12],
      }),
    ).toBe(previous);
    expect(
      options.placeholderData?.(previous, {
        queryKey: [...baseKey, '分页', '', 1, 12],
      }),
    ).toBeUndefined();
    expect(
      options.placeholderData?.(previous, {
        queryKey: [...baseKey, '', '小明', 1, 12],
      }),
    ).toBeUndefined();
  });
});

interface FrameQueryLike {
  refetchInterval?: (query: {state: {data: unknown}}) => number | false;
}

describe('template spec api · 帧候选批次', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(api.post).mockResolvedValue({});
    vi.mocked(api.get).mockResolvedValue({});
    vi.mocked(api.delete).mockResolvedValue(null);
  });

  it('帧批次的创建/列表/详情/选择/重试/丢弃/候选图路径与参数', async () => {
    await specApi.createFrameBatch('demo', {version: 3, slotValues: {hero: ['a1']}});
    expect(api.post).toHaveBeenCalledWith('/template-specs/demo/frame-batches', {
      version: 3,
      slotValues: {hero: ['a1']},
    });

    await specApi.listFrameBatches('demo', 3);
    expect(api.get).toHaveBeenCalledWith('/template-specs/demo/frame-batches', {
      version: 3,
    });
    await specApi.listFrameBatches('demo');
    expect(api.get).toHaveBeenLastCalledWith(
      '/template-specs/demo/frame-batches',
      undefined,
    );

    await specApi.getFrameBatch('demo', 'b1');
    expect(api.get).toHaveBeenLastCalledWith(
      '/template-specs/demo/frame-batches/b1',
    );

    await specApi.selectFrameBatch('demo', 'b1', {selections: {frame_1: 'c1'}});
    expect(api.post).toHaveBeenLastCalledWith(
      '/template-specs/demo/frame-batches/b1/select',
      {selections: {frame_1: 'c1'}},
    );

    await specApi.retryFrameBatch('demo', 'b1', {candidateIds: ['c1']});
    expect(api.post).toHaveBeenLastCalledWith(
      '/template-specs/demo/frame-batches/b1/retry',
      {candidateIds: ['c1']},
    );

    await specApi.discardFrameBatch('demo', 'b1');
    expect(api.delete).toHaveBeenCalledWith(
      '/template-specs/demo/frame-batches/b1',
    );

    await specApi.frameCandidateImage('demo', 'b1', 'c1');
    expect(api.get).toHaveBeenLastCalledWith(
      '/template-specs/demo/frame-batches/b1/candidates/c1/image',
      undefined,
      {responseType: 'blob', timeout: 600_000},
    );
  });

  it('useFrameBatch 非终态每 3s 轮询，终态/过期/丢弃停止', () => {
    useFrameBatch('demo', 'b1');
    const options = lastQuery() as CapturedQuery & FrameQueryLike;
    const interval = options.refetchInterval;
    expect(interval).toBeTypeOf('function');
    const at = (batch: unknown) => interval?.({state: {data: batch}});
    expect(
      at({
        status: 'queued',
        expiresAt: '2099-01-01T00:00:00Z',
      }),
    ).toBe(3000);
    expect(
      at({
        status: 'running',
        expiresAt: '2099-01-01T00:00:00Z',
      }),
    ).toBe(3000);
    expect(at({status: 'succeeded', expiresAt: '2099-01-01T00:00:00Z'})).toBe(false);
    expect(at({status: 'partial'})).toBe(false);
    expect(at({status: 'failed'})).toBe(false);
    expect(at({status: 'expired'})).toBe(false);
    expect(at({status: 'discarded'})).toBe(false);
    expect(
      at({status: 'queued', expiresAt: '2020-01-01T00:00:00Z'}),
    ).toBe(false);
    expect(at(undefined)).toBe(false);
  });

  it('useSpecs 把关键词 / 状态 / 排序 / 日期范围带进查询键与请求', async () => {
    useSpecs('testing', ['t1'], {
      keyword: ' 商品 ',
      sort: 'firstPublishedAt',
      dateField: 'firstPublishedAt',
      dateFrom: '2026-12-01T00:00:00.000Z',
      dateTo: '2026-12-16T00:00:00.000Z',
    });
    const options = lastQuery();
    expect(options.queryKey).toEqual([
      'template-specs',
      'u_owner',
      'list',
      'testing',
      'tags',
      ['t1'],
      'firstPublishedAt',
      'firstPublishedAt',
      '2026-12-01T00:00:00.000Z',
      '2026-12-16T00:00:00.000Z',
      '商品',
      1,
      100,
    ]);
    await options.queryFn();
    expect(api.get).toHaveBeenCalledWith(
      '/template-specs',
      {
        status: 'testing',
        tagIds: ['t1'],
        sort: 'firstPublishedAt',
        keyword: '商品',
        dateField: 'firstPublishedAt',
        dateFrom: '2026-12-01T00:00:00.000Z',
        dateTo: '2026-12-16T00:00:00.000Z',
        page: 1,
        pageSize: 100,
      },
      {paramsSerializer: REPEATED_ARRAY},
    );
  });

  it('useSpecs 默认按 -updatedAt、不发日期参数也不带 keyword', async () => {
    useSpecs();
    const options = lastQuery();
    await options.queryFn();
    const params = vi.mocked(api.get).mock.calls.at(-1)?.[1] as Record<string, unknown>;
    expect(params.sort).toBe('-updatedAt');
    expect(params.keyword).toBeUndefined();
    expect(params).not.toHaveProperty('dateField');
    expect(params).not.toHaveProperty('dateFrom');
    expect(params).not.toHaveProperty('dateTo');
    expect(params.pageSize).toBe(100);
  });
});

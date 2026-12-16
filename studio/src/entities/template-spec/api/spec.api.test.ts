import {beforeEach, describe, expect, it, vi} from 'vitest';
import {api} from '@/shared/api/http';
import {REPEATED_ARRAY} from '@/shared/api/query-params';
import {COMPILE_TIMEOUT_MS, specApi} from './spec.api';
import {usePublishedSpecs} from './spec.queries';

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
    ]);
    await options.queryFn();
    const params = vi.mocked(api.get).mock.calls.at(-1)?.[1] as Record<string, unknown>;
    expect(params.status).toBe('published');
    expect(params.sort).toBe('-updatedAt');
    expect(params.pageSize).toBe(100);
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

  it('usePublishedSpecs 的 placeholderData 仍按 queryKey[3] 的 status 判定', () => {
    usePublishedSpecs();
    const options = lastQuery();
    const previous = {items: [], total: 0};
    expect(
      options.placeholderData?.(previous, {
        queryKey: ['template-specs', 'u_owner', 'published', 'published'],
      }),
    ).toBe(previous);
    expect(
      options.placeholderData?.(previous, {
        queryKey: ['template-specs', 'u_owner', 'published', 'testing'],
      }),
    ).toBeUndefined();
  });
});
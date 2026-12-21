import { AxiosHeaders, type InternalAxiosRequestConfig } from 'axios';
import { describe, expect, it } from 'vitest';
import { mockAdapter } from '@/mocks/adapter';
import '@app/mocks-register';
import { db, MOCK_TAG_DIMENSIONS } from '@/mocks/db';
import type {
  PackOut,
  PackSummaryOut,
  TagOut,
  TemplateCaseListOut,
  TemplateCaseOut,
} from '@/shared/api/schema';
import type { ApiResponse } from '@/shared/api/types';
import type { TaskFeedResult } from '@/entities/task/model/feed.types';
import type { TaskListResult, VideoTask } from '@/entities/task/model/types';

interface MockResult<T> {
  status: number;
  body: ApiResponse<T> & { data: T };
}

/**
 * 直接把 axios 配置喂给 adapter，绕过网络层。
 * 这里必须断言：adapter 的入参是一个完整 InternalAxiosRequestConfig（含 headers），
 * 测试里只关心 url/method/params/data，因此用一次类型断言收窄，避免造一个假的请求对象。
 */
async function call<T>(
  method: string,
  url: string,
  options: { params?: Record<string, unknown>; data?: unknown } = {},
): Promise<MockResult<T>> {
  const config = {
    url,
    method,
    params: options.params,
    data: options.data === undefined ? undefined : JSON.stringify(options.data),
    headers: new AxiosHeaders(),
  } as unknown as InternalAxiosRequestConfig;

  const response = await mockAdapter(config);
  return { status: response.status, body: response.data as ApiResponse<T> & { data: T } };
}

const listTasks = (params: Record<string, unknown>) =>
  call<TaskListResult>('get', '/tasks', { params });

describe('mock adapter · 任务列表', () => {
  it('scope=mine 只返回本人任务（越权回归）', async () => {
    const { body } = await listTasks({ scope: 'mine', page: 1, pageSize: 50 });
    expect(body.data?.items.length).toBeGreaterThan(0);
    expect(body.data?.items.every((task) => task.authorId === 'u_001')).toBe(true);
  });

  it('scope=all 能看到他人任务，且总数不少于 mine', async () => {
    const mine = await listTasks({ scope: 'mine', pageSize: 50 });
    const all = await listTasks({ scope: 'all', pageSize: 50 });

    expect(all.body.data?.total).toBeGreaterThanOrEqual(mine.body.data?.total ?? 0);
    expect(all.body.data?.items.some((task) => task.authorId !== 'u_001')).toBe(true);
  });

  it('status 筛选只影响本次返回，不影响 stats 口径', async () => {
    const { body } = await listTasks({ status: 'failed', scope: 'all', pageSize: 50 });
    const items = body.data?.items ?? [];

    expect(items.every((task) => task.status === 'failed')).toBe(true);
    // stats 反映的是「筛选状态之前」的分布，因此 all 一定大于 failed
    expect(body.data?.stats.all).toBeGreaterThan(items.length);
    expect(body.data?.stats.failed).toBe(items.length);
  });

  it('keyword 命中标题 / 模型 / ID 三类字段', async () => {
    const { body } = await listTasks({ keyword: '冰川', scope: 'all', pageSize: 50 });
    const items = body.data?.items ?? [];

    expect(items.length).toBeGreaterThan(0);
    expect(
      items.every((task) => [task.title, task.model, task.id].some((field) => field.includes('冰川'))),
    ).toBe(true);
  });

  it('分页只切当前页，total 保持全集数量', async () => {
    const all = await listTasks({ scope: 'all', page: 1, pageSize: 100 });
    const first = await listTasks({ scope: 'all', page: 1, pageSize: 5 });
    const second = await listTasks({ scope: 'all', page: 2, pageSize: 5 });

    expect(first.body.data?.items).toHaveLength(5);
    expect(first.body.data?.total).toBe(all.body.data?.total);
    expect(first.body.data?.items[0].id).not.toBe(second.body.data?.items[0].id);
  });
});

describe('mock adapter · 单个任务', () => {
  it('详情按 id 命中', async () => {
    const list = await listTasks({ scope: 'all', pageSize: 1 });
    const id = list.body.data?.items[0].id as string;

    const { body } = await call<VideoTask>('get', `/tasks/${id}`);
    expect(body.data?.id).toBe(id);
  });

  it('不存在的任务返回 404 语义的业务错误', async () => {
    await expect(call('get', '/tasks/does-not-exist')).rejects.toThrow('任务不存在');
  });

  it('未实现的接口直接报错，不会静默返回空数据', async () => {
    await expect(call('get', '/unknown-endpoint')).rejects.toThrow(/未实现的接口/);
  });

  it('未实现的接口给 501：前端要能把它与「连不上服务」分开', async () => {
    /* 没有 response 的裸错误会被归一成 status < 0，界面于是说
       「连接不上服务 / 请确认后端已启动」—— 方向指错了。 */
    await expect(call('get', '/unknown-endpoint')).rejects.toMatchObject({
      response: { status: 501 },
    });
  });
});

describe('mock adapter · 模板规格', () => {
  /* templates 模块以前没有 mock，模板库与模板封装在 mock 模式下整页报
     「连接不上服务」。这里钉住：列表、详情、编译、标签、上限都能拿到。 */
  it('已发布列表与详情都能命中', async () => {
    const list = await call<{ items: { key: string }[]; total: number }>(
      'get',
      '/template-specs/published',
    );
    expect(list.body.data?.items.length).toBeGreaterThan(0);
    expect(list.body.data?.total).toBe(list.body.data?.items.length);

    const key = list.body.data?.items[0].key as string;
    const detail = await call<{ key: string }>('get', `/template-specs/${key}`);
    expect(detail.body.data?.key).toBe(key);
  });

  it('编译按模板给回提示词与模型', async () => {
    const { body } = await call<{ prompt: string; model: string }>(
      'post',
      '/template-specs/chaoshi/compile',
    );
    expect(body.data?.prompt).toContain('超市抢购');
    expect(body.data?.model).toBe('seedance-2.5');
  });

  it('标签词表与发布上限拿得到', async () => {
    const tags = await call<{ id: string }[]>('get', '/template-specs/tags');
    expect(tags.body.data?.length).toBeGreaterThan(0);

    const limits = await call<{ promptExecutionLimit: number }>('get', '/template-specs/limits');
    expect(limits.body.data?.promptExecutionLimit).toBeGreaterThan(0);
  });

  it('不存在的模板给 404 语义的业务错误，而不是空对象', async () => {
    await expect(call('get', '/template-specs/not-exist')).rejects.toThrow('模板不存在');
  });
});

describe('mock adapter · 写操作', () => {
  it('创建任务返回 201，且新任务出现在列表首位', async () => {
    const payload = {
      prompt: '测试用画面描述',
      model: 'seedance-2.5',
      durationSec: 5,
      aspectRatio: '9:16',
    };
    const created = await call<VideoTask>('post', '/tasks', { data: payload });

    expect(created.status).toBe(201);
    expect(created.body.data?.status).toBe('queued');

    const list = await listTasks({ scope: 'mine', page: 1, pageSize: 100 });
    expect(list.body.data?.items[0].id).toBe(created.body.data?.id);
  });

  it('缺少画面描述时拒绝创建', async () => {
    await expect(call('post', '/tasks', { data: { prompt: '   ' } })).rejects.toThrow(
      '画面描述不能为空',
    );
  });

  it('收藏是幂等切换：连续两次回到原值', async () => {
    const list = await listTasks({ scope: 'all', pageSize: 1 });
    const task = list.body.data?.items[0] as VideoTask;
    const before = task.favorited;

    const once = await call<VideoTask>('post', `/tasks/${task.id}/favorite`);
    // mock 的响应直接引用内存里的任务对象，必须在第二次请求前把值取出来
    const afterToggle = once.body.data?.favorited;
    const twice = await call<VideoTask>('post', `/tasks/${task.id}/favorite`);
    const afterSecondToggle = twice.body.data?.favorited;

    expect(afterToggle).toBe(!before);
    expect(afterSecondToggle).toBe(before);
  });
});

describe('mock adapter · 任务中心三路聚合与批量操作', () => {
  it('source=image 只返回生图，并带上生图投影', async () => {
    const { body } = await call<TaskFeedResult>('get', '/tasks/feed', {
      params: { source: 'image', pageSize: 100 },
    });
    const items = body.data?.items ?? [];
    expect(items.length).toBeGreaterThan(0);
    expect(items.every((item) => item.source === 'image' && item.image)).toBe(true);
    expect(body.data?.stats.all).toBe(items.length);
  });

  it('scope=mine 的生图也只返回本人记录，与视频同口径', async () => {
    const mine = await call<TaskFeedResult>('get', '/tasks/feed', {
      params: { source: 'image', scope: 'mine', pageSize: 100 },
    });
    expect(mine.body.data?.items.every((item) => item.image?.ownerId === 'u_001')).toBe(true);

    const all = await call<TaskFeedResult>('get', '/tasks/feed', {
      params: { source: 'image', scope: 'all', pageSize: 100 },
    });
    expect(all.body.data?.items.some((item) => item.image?.ownerId !== 'u_001')).toBe(true);
  });

  it('PATCH 显式置收藏是幂等置位，不是切换', async () => {
    const list = await listTasks({ scope: 'all', pageSize: 1 });
    const id = list.body.data?.items[0].id as string;
    const once = await call<VideoTask>('patch', `/tasks/${id}`, { data: { favorited: true } });
    const twice = await call<VideoTask>('patch', `/tasks/${id}`, { data: { favorited: true } });
    expect(once.body.data?.favorited).toBe(true);
    expect(twice.body.data?.favorited).toBe(true);
  });

  it('生图重试把失败记录重新排队，非失败记录被拒绝', async () => {
    const job = db.imageJobs[0];
    const snapshot = { ...job };
    job.status = 'failed';
    try {
      const { body } = await call<{ id: string; status: string }>(
        'post', `/images/${job.id}/retry`,
      );
      expect(body.data?.status).toBe('queued');
      await expect(call('post', `/images/${db.imageJobs[1].id}/retry`)).rejects.toThrow(
        '仅失败的生图任务可以重试',
      );
    } finally {
      Object.assign(job, snapshot);
    }
  });

  it('批量删除如实回报 skipped，不把不存在的 id 算成已删', async () => {
    const list = await listTasks({ scope: 'all', pageSize: 1 });
    const id = list.body.data?.items[0].id as string;
    const { body } = await call<{ deleted: number; skipped: string[] }>('delete', '/tasks', {
      data: { ids: [id, 'not-exist'] },
    });
    expect(body.data?.deleted).toBe(1);
    expect(body.data?.skipped).toEqual(['not-exist']);
  });
});

describe('mock adapter · 模板标签词表', () => {
  it('新建的标签立刻出现在词表里', async () => {
    /* 词表接口返回的是**活数组**（mock 直接给内存态），所以长度要当场取：
       留到后面再读，拿到的是新建之后的那个数组。 */
    const beforeCount =
      (await call<TagOut[]>('get', '/template-specs/tags')).body.data?.length ?? 0;
    const created = await call<TagOut>('post', '/template-specs/tags', {
      data: {name: '季节'},
    });

    expect(created.body.data?.name).toBe('季节');
    expect(created.body.data?.depth).toBe(1);

    const after = await call<TagOut[]>('get', '/template-specs/tags');
    expect(after.body.data?.some(tag => tag.id === created.body.data?.id)).toBe(true);
    expect(after.body.data?.length).toBe(beforeCount + 1);
  });

  it('改名只改名字；移动改父与层级', async () => {
    const created = await call<TagOut>('post', '/template-specs/tags', {
      data: {name: '临时维度'},
    });
    const id = created.body.data?.id as string;

    const renamed = await call<TagOut>('patch', `/template-specs/tags/${id}`, {
      data: {name: '正式维度'},
    });
    expect(renamed.body.data?.name).toBe('正式维度');
    expect(renamed.body.data?.depth).toBe(1);

    const moved = await call<TagOut>('patch', `/template-specs/tags/${id}/parent`, {
      data: {parentId: 'tag-product'},
    });
    expect(moved.body.data?.depth).toBe(2);
    expect(moved.body.data?.parentName).toBe('产品');
  });

  it('删词表：条目消失，模板身上挂的 id 一并清掉', async () => {
    const created = await call<TagOut>('post', '/template-specs/tags', {
      data: {name: '待删维度'},
    });
    const id = created.body.data?.id as string;

    /* 先把这个标签挂到模板上，删词表时模板身上的 id 也要跟着掉。 */
    const tagged = await call<{tagIds?: string[]}>('patch', '/template-specs/chaoshi/tags', {
      data: {tagIds: [id]},
    });
    expect(tagged.body.data?.tagIds).toEqual([id]);

    await call('delete', `/template-specs/tags/${id}`);

    const tags = await call<TagOut[]>('get', '/template-specs/tags');
    expect(tags.body.data?.some(tag => tag.id === id)).toBe(false);
    const spec = await call<{tagIds?: string[]}>('get', '/template-specs/chaoshi');
    expect(spec.body.data?.tagIds ?? []).not.toContain(id);

    /* 还原模板自己的标签，别把后面的用例带歪。 */
    await call('patch', '/template-specs/chaoshi/tags', {data: {tagIds: ['tag-product']}});
  });
});

describe('mock adapter · 模板案例库', () => {
  it('公共案例库只给已发布的；mine 档给本人全部', async () => {
    const library = await call<TemplateCaseListOut>('get', '/template-cases', {
      params: {scope: 'library'},
    });
    expect((library.body.data?.items ?? []).length).toBeGreaterThan(0);
    expect((library.body.data?.items ?? []).every(item => item.status === 'published')).toBe(
      true,
    );

    const mine = await call<TemplateCaseListOut>('get', '/template-cases', {
      params: {scope: 'mine'},
    });
    expect(mine.body.data?.total).toBeGreaterThanOrEqual(library.body.data?.total ?? 0);
  });

  it('发布案例：快照带上模板的槽位与提示词', async () => {
    const created = await call<TemplateCaseOut>('post', '/template-cases', {
      data: {specKey: 'chaoshi', name: '我的超市案例', category: '电商'},
    });

    expect(created.body.data?.specKey).toBe('chaoshi');
    const config = created.body.data?.config as {slots?: unknown[]; prompt?: string} | undefined;
    expect(config?.slots?.length).toBeGreaterThan(0);
    expect(config?.prompt).toBeTruthy();
  });

  it('下架 → 公共库看不见 → 重新上架 → 又看得见', async () => {
    const library = await call<TemplateCaseListOut>('get', '/template-cases', {
      params: {scope: 'library'},
    });
    const target = library.body.data?.items?.[0];
    const id = target?.id as string;

    await call('post', `/template-cases/${id}/offline`);
    const after = await call<TemplateCaseListOut>('get', '/template-cases', {
      params: {scope: 'library'},
    });
    expect((after.body.data?.items ?? []).some(item => item.id === id)).toBe(false);

    await call('post', `/template-cases/${id}/online`);
    const back = await call<TemplateCaseListOut>('get', '/template-cases', {
      params: {scope: 'library'},
    });
    expect((back.body.data?.items ?? []).some(item => item.id === id)).toBe(true);
  });

  it('删除是软删：进回收站，恢复后回来', async () => {
    const created = await call<TemplateCaseOut>('post', '/template-cases', {
      data: {specKey: 'chaoshi', name: '待删案例'},
    });
    const id = created.body.data?.id as string;

    await call('delete', `/template-cases/${id}`);
    const trash = await call<TemplateCaseListOut>('get', '/template-cases', {
      params: {scope: 'trash'},
    });
    expect((trash.body.data?.items ?? []).some(item => item.id === id)).toBe(true);

    await call('post', `/template-cases/${id}/restore`);
    const after = await call<TemplateCaseListOut>('get', '/template-cases', {
      params: {scope: 'trash'},
    });
    expect((after.body.data?.items ?? []).some(item => item.id === id)).toBe(false);
  });
});

describe('mock adapter · 素材封装包', () => {
  it('列表给摘要，详情带成员明细', async () => {
    const list = await call<PackSummaryOut[]>('get', '/library/packs');
    expect(list.body.data?.length).toBeGreaterThan(0);

    const first = list.body.data?.[0] as PackSummaryOut;
    const detail = await call<PackOut>('get', `/library/packs/${first.id}`);
    expect(detail.body.data?.members?.length).toBe(first.memberCount);
    expect(detail.body.data?.name).toBe(first.name);
  });

  it('按成员标签筛：mode=any 取交集，mode=all 要并集覆盖', async () => {
    const all = await call<PackSummaryOut[]>('get', '/library/packs');
    const target = (all.body.data ?? []).find(pack => (pack.tagIds ?? []).length >= 2);
    expect(target).toBeTruthy();
    const two = (target?.tagIds ?? []).slice(0, 2);

    const any = await call<PackSummaryOut[]>('get', '/library/packs', {
      params: {tagIds: two.join(',')},
    });
    expect(any.body.data?.length).toBeGreaterThan(0);

    const allMode = await call<PackSummaryOut[]>('get', '/library/packs', {
      params: {tagIds: two.join(','), mode: 'all'},
    });
    expect(allMode.body.data?.length).toBeLessThanOrEqual(any.body.data?.length ?? 0);
  });

  it('分页：page/pageSize 只切页，total 是全集', async () => {
    type PackPage = {items: PackSummaryOut[]; total: number; page: number; pageSize: number};

    const page1 = await call<PackPage>('get', '/library/packs/page', {
      params: {page: 1, pageSize: 1},
    });
    const page2 = await call<PackPage>('get', '/library/packs/page', {
      params: {page: 2, pageSize: 1},
    });

    expect(page1.body.data?.items).toHaveLength(1);
    expect(page2.body.data?.total).toBe(page1.body.data?.total);
    expect(page1.body.data?.items[0].id).not.toBe(page2.body.data?.items[0].id);
  });

  it('新建给 201；改名后版本号前进，用旧版本号来改给 409', async () => {
    const created = await call<PackOut>('post', '/library/packs', {
      data: {name: '新包', assetIds: []},
    });
    expect(created.status).toBe(201);
    const id = created.body.data?.id as string;

    const renamed = await call<PackOut>('patch', `/library/packs/${id}`, {
      data: {name: '改过的包'},
    });
    expect(renamed.body.data?.name).toBe('改过的包');
    expect(renamed.body.data?.stateVersion).toBe(2);

    await expect(
      call('patch', `/library/packs/${id}`, {data: {name: 'x', expectedVersion: 1}}),
    ).rejects.toThrow('已被别人改过');
  });
});
describe('mock adapter · 任务标签筛选', () => {
  it('tag-options 只列被任务实际用到的取值，并保留孤立一级', async () => {
    const { body } = await call<{ dimensions: Array<{ id: string; name: string; values?: Array<{ id: string; name: string }> }> }>(
      'get',
      '/tasks/feed/tag-options',
      { params: { scope: 'all' } },
    );
    const dimensions = body.data?.dimensions ?? [];
    expect(dimensions.length).toBeGreaterThan(0);

    const used = new Set(db.tasks.flatMap((task) => task.materialTags ?? []));
    for (const dimension of dimensions) {
      if (dimension.values?.length) continue;
      // 孤立一级没有下级，本身就是筛选值
      expect(used.has(dimension.name)).toBe(true);
    }
    const values = dimensions.flatMap((dimension) => dimension.values ?? []);
    expect(values.length).toBeGreaterThan(0);
    expect(values.every((value) => used.has(value.name))).toBe(true);
  });

  it('feed 传 tagId 时只回带该标签的视频，生图整组不参与', async () => {
    const tagId = MOCK_TAG_DIMENSIONS[0].values?.[0].id as string;
    const tagName = MOCK_TAG_DIMENSIONS[0].values?.[0].name as string;
    const { body } = await call<TaskFeedResult>('get', '/tasks/feed', {
      params: { tagId, scope: 'all', source: 'all', page: 1, pageSize: 100 },
    });
    const items = body.data?.items ?? [];

    expect(items.length).toBeGreaterThan(0);
    expect(items.every((item) => item.source === 'video')).toBe(true);
    expect(items.every((item) => item.video?.materialTags?.includes(tagName))).toBe(true);
    // stats 也只统计匹配到的视频
    expect(body.data?.stats.all).toBe(items.length);
  });
});

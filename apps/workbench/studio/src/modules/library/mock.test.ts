import '@app/mocks-register';
import { AxiosHeaders, type InternalAxiosRequestConfig } from 'axios';
import { describe, expect, it } from 'vitest';
import { mockAdapter } from '@/mocks/adapter';
import type { ApiResponse } from '@/shared/api/types';
import type {
  DownloadJobOut,
  LibraryAssetDetailOut,
  LibraryAssetPage,
  LibraryTagStatOut,
  ShareRequestOut,
} from '@/shared/api/schema';

/**
 * 资产库 v2 的 mock 契约。
 *
 * 断言的是**语义**而不是种子数据本身：草稿箱里只有草稿、团队入口只有团队库、
 * 已共享资产的删除会被 409 拦下并带上窄口提示。种子文案改了不该让这些用例红。
 */

async function call<T>(
  method: string,
  url: string,
  options: { params?: Record<string, unknown>; data?: unknown } = {},
): Promise<{ status: number; body: ApiResponse<T> & { data: T } }> {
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

async function failure(
  method: string,
  url: string,
  options: { data?: unknown } = {},
): Promise<{ status: number; message: string; details: unknown }> {
  try {
    await call(method, url, options);
    throw new Error(`预期失败但成功了：${method} ${url}`);
  } catch (error) {
    const err = error as {
      response?: { status: number; data: { message: string; details?: unknown } };
      message: string;
    };
    return {
      status: err.response?.status ?? -1,
      message: err.response?.data?.message ?? err.message,
      details: err.response?.data?.details,
    };
  }
}

describe('资产库 mock · 列表与可见范围', () => {
  it('草稿箱只返回草稿', async () => {
    const { body } = await call<LibraryAssetPage>('GET', '/library/assets', {
      params: { state: 'draft' },
    });
    expect(body.data.items?.length).toBeGreaterThan(0);
    expect(body.data.items?.every((item) => item.state === 'draft')).toBe(true);
  });

  it('团队入口只返回团队库资产', async () => {
    const { body } = await call<LibraryAssetPage>('GET', '/library/assets', {
      params: { state: 'active', library: 'team' },
    });
    expect(body.data.items?.every((item) => item.visibility === 'team')).toBe(true);
  });

  it('显式 library=all 与省略同口径，覆盖三种可见范围且角标等于条数', async () => {
    const all = await call<LibraryAssetPage>('GET', '/library/assets', {
      params: { state: 'active', library: 'all', pageSize: 100 },
    });
    const omitted = await call<LibraryAssetPage>('GET', '/library/assets', {
      params: { state: 'active', pageSize: 100 },
    });
    expect(all.body.data.total).toBe(omitted.body.data.total);
    expect(all.body.data.facets?.all).toBe(all.body.data.total);

    const items = all.body.data.items ?? [];
    expect(items.every((item) => item.state === 'active')).toBe(true);
    expect(new Set(items.map((item) => item.id)).size).toBe(items.length);
    const visibilities = new Set(items.map((item) => item.visibility));
    expect([...visibilities].sort()).toEqual(['group', 'personal', 'team']);
  });

  it('分面统计与列表同源，且各字段都是非负整数', async () => {
    const { body } = await call<LibraryAssetPage>('GET', '/library/assets', {
      params: { state: 'active' },
    });
    const facets = body.data.facets ?? {};
    expect(Object.keys(facets).sort()).toEqual(['all', 'drafts', 'group', 'personal', 'team', 'trash']);
    expect(Object.values(facets).every((value) => Number.isInteger(value) && value >= 0)).toBe(true);
  });

  it('关键词只匹配名称', async () => {
    const { body } = await call<LibraryAssetPage>('GET', '/library/assets', {
      params: { state: 'active', keyword: '人物' },
    });
    expect(body.data.items?.length).toBeGreaterThan(0);
    expect(body.data.items?.every((item) => item.name.includes('人物'))).toBe(true);
  });

  it('选择器里不出现草稿与回收站', async () => {
    const { body } = await call<LibraryAssetPage>('GET', '/library/selection');
    expect(body.data.items?.every((item) => item.state === 'active')).toBe(true);
  });

  it('标签筛选是「组内或、跨组且」：跨维度多选取交集，不是并集', async () => {
    /* 与真实后端 `tag_filter_clause` 同一口径：一条素材必须**同时**命中
       每个维度。演示词表里 t4=产品/3030、t6=画面类型/正面图，
       两者同挂在「超市抢购·主视觉 01」上 —— 交集应当只留它一条。 */
    const cross = await call<LibraryAssetPage>('GET', '/library/assets', {
      params: { state: 'active', tagIds: ['t4', 't6'], pageSize: 100 },
    });
    const crossNames = (cross.body.data.items ?? []).map((item) => item.name);
    expect(crossNames).toEqual(['超市抢购·主视觉 01']);

    /* 同维度多选是并集：t4 与 t5 都是「产品」下的取值 */
    const same = await call<LibraryAssetPage>('GET', '/library/assets', {
      params: { state: 'active', tagIds: ['t4', 't5'], pageSize: 100 },
    });
    const sameNames = (same.body.data.items ?? []).map((item) => item.name);
    expect(sameNames).toContain('超市抢购·主视觉 01');
    expect(sameNames).toContain('人物三视图 · v3');
    expect(sameNames.length).toBeGreaterThan(crossNames.length);
  });
});

describe('资产库 mock · 写操作的语义', () => {
  it('撤销共享不填理由直接 400', async () => {
    const result = await failure('POST', '/library/share-requests', {
      data: { assetId: 'a103', action: 'revoke', target: 'group', groupId: 'g1' },
    });
    expect(result.status).toBe(400);
    expect(result.message).toContain('理由');
  });

  it('删除已共享给小组的资产：409 并提示可一步撤销', async () => {
    const result = await failure('DELETE', '/library/assets/a103');
    expect(result.status).toBe(409);
    expect((result.details as { canRevokeAndDelete?: boolean }).canRevokeAndDelete).toBe(true);
  });

  it('打包任务把草稿放进 skipped，而不是整单失败', async () => {
    const drafts = await call<LibraryAssetPage>('GET', '/library/assets', {
      params: { state: 'draft' },
    });
    const draftId = drafts.body.data.items?.[0]?.id ?? '';
    const { body } = await call<DownloadJobOut>('POST', '/library/downloads', {
      data: { ids: ['a101', draftId] },
    });
    expect(body.data.status).toBe('succeeded');
    expect(body.data.skipped?.map((item) => item.id)).toContain(draftId);
  });

  it('共享申请先落待审批，审批通过后资产才真的换到目标库', async () => {
    const created = await call<ShareRequestOut>('POST', '/library/share-requests', {
      data: { assetId: 'a101', action: 'share', target: 'group', groupId: 'g2', reason: '同款活动' },
    });
    /* 与真实后端同口径：没有直共享权限时先落「待审批」，不立刻生效 */
    expect(created.body.data.status).toBe('pending');
    const before = await call<LibraryAssetDetailOut>('GET', '/library/assets/a101');
    expect(before.body.data.visibility).not.toBe('group');

    const approved = await call<ShareRequestOut>(
      'POST',
      `/library/share-requests/` + created.body.data.id + '/approve',
      { data: {} },
    );
    expect(approved.body.data.status).toBe('approved');
    const detail = await call<LibraryAssetDetailOut>('GET', '/library/assets/a101');
    expect(detail.body.data.visibility).toBe('group');
    expect(detail.body.data.groupIds).toContain('g2');
  });
});

describe('资产库 mock · 标签栏计数', () => {
  it('每个标签都带素材数与创建时间，按添加时间升序', async () => {
    const { body } = await call<LibraryTagStatOut[]>('GET', '/library/tags', {
      params: { state: 'active', library: 'personal' },
    });
    const tags = body.data;
    expect(tags.length).toBeGreaterThan(0);
    expect(tags.every((tag) => Number.isInteger(tag.assetCount ?? 0) && !!tag.createdAt)).toBe(true);
    const created = tags.map((tag) => tag.createdAt);
    expect(created).toEqual([...created].sort());
  });

  it('候选范围（tagIds）只统计符合范围的素材：范围外的标签计数掉到 0', async () => {
    /* 模板库的用法：作者圈了候选集之后，标签栏要显示的是
       「这批素材身上实际有的标签」——按全库算会列出一堆这批素材
       一个都没挂的标签，用户点了只得到空列表。 */
    const scope = { state: 'active', tagIds: ['t2', 't6'] };
    const scoped = (await call<LibraryTagStatOut[]>('GET', '/library/tags', { params: scope })).body.data;
    const listed = (await call<LibraryAssetPage>('GET', '/library/assets', {
      params: { ...scope, pageSize: 100 },
    })).body.data;

    /* 「正面图」是范围标签 → 范围内素材都挂它，计数 = 素材总数 */
    expect(scoped.find((tag) => tag.id === 't6')?.assetCount).toBe(listed.total);
    /* 候选集里的一级维度（画面类型）也计数 —— 一个标签 = 自身 + 全部下级，
       范围内素材挂了它的下级，所以祖先照样计入（与后端同一口径）。 */
    expect(scoped.find((tag) => tag.id === 't2')?.assetCount).toBe(listed.total);

    /* 全库口径下有素材、但范围内一条都没挂的标签 → 计数必须掉到 0。
       （否则模板库会列出点了得到空列表的标签。） */
    const all = (await call<LibraryTagStatOut[]>('GET', '/library/tags', {
      params: { state: 'active' },
    })).body.data;
    const dropped = all.filter((tag) => (tag.assetCount ?? 0) > 0);
    expect(dropped.length).toBeGreaterThan(0);
    for (const tag of dropped) {
      const after = scoped.find((item) => item.id === tag.id);
      expect((after?.assetCount ?? 0) <= (tag.assetCount ?? 0)).toBe(true);
    }
    /* 「角色 / 菜菜」在全库有素材，范围内一条都没有 → 归零 */
    expect(scoped.find((tag) => tag.id === 't7')?.assetCount).toBe(0);
    expect(scoped.find((tag) => tag.id === 't3')?.assetCount).toBe(0);
  });

  it('kind 只统计该类别：音频/图片各自计数，并与列表同口径', async () => {
    const audio = (
      await call<LibraryTagStatOut[]>('GET', '/library/tags', {
        params: { state: 'active', library: 'all', kind: 'audio' },
      })
    ).body.data;
    const image = (
      await call<LibraryTagStatOut[]>('GET', '/library/tags', {
        params: { state: 'active', library: 'all', kind: 'image' },
      })
    ).body.data;

    /* 「菜菜」只挂在音频素材上；「3030」挂在图片与视频上。 */
    expect(audio.find((tag) => tag.id === 't7')?.assetCount).toBe(1);
    expect(image.find((tag) => tag.id === 't7')?.assetCount).toBe(0);
    expect(image.find((tag) => tag.id === 't4')?.assetCount).toBe(1);
    expect(audio.find((tag) => tag.id === 't4')?.assetCount).toBe(0);

    const listed = (
      await call<LibraryAssetPage>('GET', '/library/assets', {
        params: {
          state: 'active',
          library: 'all',
          kind: 'audio',
          tagIds: ['t7'],
          pageSize: 100,
        },
      })
    ).body.data;
    expect(audio.find((tag) => tag.id === 't7')?.assetCount).toBe(listed.total);
  });

  it('用 PATCH 去掉一个标签后，计数同步减少', async () => {
    const scope = { state: 'active', library: 'personal' };
    const before = (await call<LibraryTagStatOut[]>('GET', '/library/tags', { params: scope })).body.data;
    /* 必须挑**叶子**（childCount=0）：一级是维度（分组），素材不会挂在它上面，
       去掉它也不会改变任何素材的实际标签。 */
    const tag = before.find((item) => (item.assetCount ?? 0) > 0 && (item.childCount ?? 0) === 0);
    if (!tag) throw new Error('演示数据里应该有一个非空的叶子标签');

    const listed = await call<LibraryAssetPage>('GET', '/library/assets', {
      params: { ...scope, tagIds: [tag.id], pageSize: 100 },
    });
    const assetId = listed.body.data.items?.[0]?.id ?? '';
    expect(assetId).toBeTruthy();

    const detail = await call<LibraryAssetDetailOut>('GET', `/library/assets/${assetId}`);
    const remaining = (detail.body.data.tags ?? [])
      .filter((item) => item.id !== tag.id)
      .map((item) => item.id);
    await call('PATCH', `/library/assets/${assetId}`, { data: { tagIds: remaining } });

    const after = (await call<LibraryTagStatOut[]>('GET', '/library/tags', { params: scope })).body.data;
    expect(after.find((item) => item.id === tag.id)?.assetCount).toBe((tag.assetCount ?? 0) - 1);
  });
});

describe('资产库 mock · 选择器排除已添加', () => {
  it('excludeLibraryAssetIds 在分页前过滤，支持数组/逗号串，空列表 no-op', async () => {
    const all = await call<LibraryAssetPage>('GET', '/library/selection', {
      params: { pageSize: 100 },
    });
    const ids = (all.body.data.items ?? []).map((item) => item.id);
    const baseline = all.body.data.total ?? 0;
    expect(ids.length).toBeGreaterThanOrEqual(2);
    const excludedIds = ids.slice(0, 2);

    const arrayForm = await call<LibraryAssetPage>('GET', '/library/selection', {
      params: { pageSize: 100, excludeLibraryAssetIds: excludedIds },
    });
    expect(arrayForm.body.data.total).toBe(baseline - excludedIds.length);
    expect(
      (arrayForm.body.data.items ?? []).some((item) => excludedIds.includes(item.id)),
    ).toBe(false);

    const commaForm = await call<LibraryAssetPage>('GET', '/library/selection', {
      params: { pageSize: 100, excludeLibraryAssetIds: excludedIds.join(',') },
    });
    expect(commaForm.body.data.total).toBe(baseline - excludedIds.length);

    const empty = await call<LibraryAssetPage>('GET', '/library/selection', {
      params: { pageSize: 100, excludeLibraryAssetIds: [] },
    });
    expect(empty.body.data.total).toBe(baseline);
  });
});

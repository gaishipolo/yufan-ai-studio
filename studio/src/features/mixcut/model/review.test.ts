import { describe, expect, it } from 'vitest';
import type {
  MixcutClassifySuggestionOut,
  MixcutTagOut,
} from '@/shared/api/schema';
import {
  buildApplyItems,
  changeReviewCategory,
  countSelectedSkips,
  initialReviewDraft,
  tagsForCategory,
} from './review';

const TAGS: MixcutTagOut[] = [
  { id: 'tag_front', name: '口播', categoryId: 'cat_front', sortOrder: 1, assetCount: 0 },
  { id: 'tag_front_2', name: '演示', categoryId: 'cat_front', sortOrder: 2, assetCount: 0 },
  { id: 'tag_back', name: '街拍', categoryId: 'cat_back', sortOrder: 3, assetCount: 0 },
];

function suggestion(
  patch: Partial<MixcutClassifySuggestionOut> & Pick<MixcutClassifySuggestionOut, 'id'>,
): MixcutClassifySuggestionOut {
  return { status: 'succeeded', assetId: `ref_${patch.id}`, ...patch };
}

const S1 = suggestion({
  id: 'sug_1',
  position: 0,
  categoryId: 'cat_front',
  tagIds: ['tag_front'],
});
const S2 = suggestion({ id: 'sug_2', position: 1, categoryId: 'cat_front', tagIds: [] });
const FAILED = suggestion({ id: 'sug_3', position: 2, status: 'failed' });

describe('审核建议编辑', () => {
  it('初始草稿沿用模型建议；判不出类别时标签一并清空', () => {
    expect(initialReviewDraft(S1)).toEqual({
      categoryId: 'cat_front',
      tagIds: ['tag_front'],
    });
    expect(initialReviewDraft(suggestion({ id: 'sug_x', categoryId: null, tagIds: [] }))).toEqual({
      categoryId: '',
      tagIds: [],
    });
  });

  it('切换类别时丢弃原类别标签，只保留新类别词表里的项', () => {
    expect(tagsForCategory(TAGS, 'cat_back').map((tag) => tag.id)).toEqual(['tag_back']);
    expect(tagsForCategory(TAGS, '').length).toBe(0);
    expect(
      changeReviewCategory(
        TAGS,
        { categoryId: 'cat_front', tagIds: ['tag_front', 'tag_back'] },
        'cat_back',
      ),
    ).toEqual({ categoryId: 'cat_back', tagIds: ['tag_back'] });
  });

  it('构造应用请求：只提交勾选且仍可应用的条目，未选类别是明确跳过', () => {
    const drafts = {
      sug_1: { categoryId: 'cat_back', tagIds: ['tag_front', 'tag_back'] },
      sug_2: { categoryId: '', tagIds: ['tag_front'] },
    };
    const items = buildApplyItems(
      [S1, S2, FAILED],
      drafts,
      new Set(['sug_1', 'sug_2', 'sug_3']),
      TAGS,
    );
    expect(items).toEqual([
      // 原类别标签被过滤掉，只剩新类别下的标签
      { suggestionId: 'sug_1', categoryId: 'cat_back', tagIds: ['tag_back'] },
      // 未选类别：null + 空标签（素材保持未分类）
      { suggestionId: 'sug_2', categoryId: null, tagIds: [] },
    ]);
  });

  it('只写类别不选标签也能提交；失败的条目不进入应用请求', () => {
    const items = buildApplyItems(
      [S1, S2, FAILED],
      { sug_1: { categoryId: 'cat_front', tagIds: [] } },
      new Set(['sug_1', 'sug_3']),
      TAGS,
    );
    expect(items).toEqual([{ suggestionId: 'sug_1', categoryId: 'cat_front', tagIds: [] }]);
  });

  it('统计已勾选但未选类别（将跳过）的条数', () => {
    expect(
      countSelectedSkips(
        [S1, S2],
        { sug_1: { categoryId: '', tagIds: [] }, sug_2: { categoryId: 'cat_front', tagIds: [] } },
        new Set(['sug_1', 'sug_2']),
        new Set(['cat_front', 'cat_back']),
      ),
    ).toBe(1);
  });

  it('原类别已删除的条目也算将跳过：提交必然被判类别不存在', () => {
    expect(
      countSelectedSkips(
        [S1, S2],
        { sug_1: { categoryId: 'cat_gone', tagIds: [] } },
        new Set(['sug_1', 'sug_2']),
        new Set(['cat_front', 'cat_back']),
      ),
    ).toBe(1);
  });
});

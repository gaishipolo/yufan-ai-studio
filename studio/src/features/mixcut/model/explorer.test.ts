import { describe, expect, it } from 'vitest';
import {
  canDropFolderInto,
  clipboardSummary,
  folderSubtreeIds,
  parentOf,
  pasteSummary,
} from './explorer';

const FOLDERS = [
  { id: 'a', parentId: '' },
  { id: 'b', parentId: 'a' },
  { id: 'c', parentId: 'b' },
  { id: 'd', parentId: 'a' },
];

describe('资源管理器拖拽判定', () => {
  it('子树包含自身与所有后代，不串到兄弟分支', () => {
    expect(folderSubtreeIds(FOLDERS, 'a')).toEqual(new Set(['a', 'b', 'c', 'd']));
    expect(folderSubtreeIds(FOLDERS, 'b')).toEqual(new Set(['b', 'c']));
    expect(folderSubtreeIds(FOLDERS, 'c')).toEqual(new Set(['c']));
  });

  it('拒绝移到自身与自己的子树，允许移到根目录或别的分支', () => {
    expect(canDropFolderInto(FOLDERS, 'a', 'a')).toEqual({
      ok: false,
      reason: '不能把目录移到自身',
    });
    expect(canDropFolderInto(FOLDERS, 'a', 'c')).toEqual({
      ok: false,
      reason: '不能把目录移到自己的子目录',
    });
    expect(canDropFolderInto(FOLDERS, 'b', '')).toEqual({ ok: true });
    expect(canDropFolderInto(FOLDERS, 'b', 'd')).toEqual({ ok: true });
    expect(parentOf(FOLDERS, 'c')).toBe('b');
    expect(parentOf(FOLDERS, 'missing')).toBe('');
  });
});

describe('剪贴板文案', () => {
  it('复制/剪切分别提示数量与目录名', () => {
    expect(
      clipboardSummary({ mode: 'copy', kind: 'assets', ids: ['1', '2'], source: { productId: '', folderId: '' } }),
    ).toBe('已复制 2 条素材');
    expect(
      clipboardSummary(
        { mode: 'cut', kind: 'folder', ids: ['f1'], source: { productId: 'p', folderId: '' } },
        '外套',
      ),
    ).toBe('已剪切目录「外套」');
  });

  it('粘贴结果把跳过条数说清楚，全跳过时不显示 0', () => {
    expect(pasteSummary('复制', 2, 0)).toBe('已复制 2 条素材');
    expect(pasteSummary('移动', 2, 1)).toBe(
      '已移动 2 条素材，1 条因目标位置已有同一原片跳过',
    );
    expect(pasteSummary('移动', 0, 1)).toBe('目标位置已有同一原片，1 条素材未移动');
    expect(pasteSummary('复制', 3, 0, '条引用')).toBe('已复制 3 条引用');
  });
});
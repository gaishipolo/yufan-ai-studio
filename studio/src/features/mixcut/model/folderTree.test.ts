import { describe, expect, it } from 'vitest';
import type { MixcutFolderOut } from '@/shared/api/schema';
import { flattenFolders, folderBreadcrumb } from './folderTree';

/**
 * 后端返回的是**平铺**文件夹列表（按 product / parent / sort 排过），
 * 前端负责按 `parentId` 拼回树序：父目录后面紧跟它的子目录。
 */
function folder(
  id: string,
  name: string,
  parentId = '',
  sortOrder = 0,
  assetCount = 0,
): MixcutFolderOut {
  return { id, productId: 'prod_1', parentId, name, sortOrder, assetCount };
}

describe('flattenFolders · 平铺列表 → 树序', () => {
  it('子目录紧跟父目录，深度逐层加一', () => {
    // 故意把子目录排在父目录前面：树序不能依赖后端返回顺序
    const rows = flattenFolders([
      folder('f_child', '子目录', 'f_root', 1),
      folder('f_root', '根目录', '', 1),
    ]);

    expect(rows.map((row) => [row.folder.id, row.depth])).toEqual([
      ['f_root', 0],
      ['f_child', 1],
    ]);
  });

  it('同级按 sortOrder 再按名称排，不受输入顺序影响', () => {
    const rows = flattenFolders([
      folder('f_c', 'C 目录', '', 2),
      folder('f_b', 'B 目录', '', 1),
      folder('f_a', 'A 目录', '', 1),
    ]);

    expect(rows.map((row) => row.folder.id)).toEqual(['f_a', 'f_b', 'f_c']);
  });

  it('父目录不在当前产品里的孤立节点落到尾部，不能静默吞掉', () => {
    const rows = flattenFolders([
      folder('f_root', '根目录', '', 0),
      folder('f_orphan', '别的产品的子目录', 'f_missing', 0),
    ]);

    expect(rows.map((row) => row.folder.id)).toEqual(['f_root', 'f_orphan']);
    expect(rows[1].depth).toBe(0);
  });

  it('空列表返回空树', () => {
    expect(flattenFolders([])).toEqual([]);
  });
});

describe('folderBreadcrumb · 当前目录的祖先链', () => {
  const folders = [
    folder('f_root', '根目录', '', 1),
    folder('f_mid', '中层', 'f_root', 1),
    folder('f_leaf', '叶子', 'f_mid', 1),
  ];

  it('从根到当前目录排列，不受输入顺序影响', () => {
    expect(folderBreadcrumb([...folders].reverse(), 'f_leaf').map((item) => item.id)).toEqual([
      'f_root',
      'f_mid',
      'f_leaf',
    ]);
  });

  it('空 id（全部目录 / 未归档）返回空数组', () => {
    expect(folderBreadcrumb(folders, '')).toEqual([]);
  });

  it('祖先缺失时保留当前目录、不编造不存在的祖先', () => {
    expect(
      folderBreadcrumb([folder('f_orphan', '孤儿', 'f_missing')], 'f_orphan').map(
        (item) => item.id,
      ),
    ).toEqual(['f_orphan']);
  });

  it('脏数据成环时不会死循环', () => {
    const cyclic = [
      folder('f_a', 'A', 'f_b'),
      folder('f_b', 'B', 'f_a'),
    ];
    expect(folderBreadcrumb(cyclic, 'f_a').map((item) => item.id)).toEqual(['f_b', 'f_a']);
  });
});

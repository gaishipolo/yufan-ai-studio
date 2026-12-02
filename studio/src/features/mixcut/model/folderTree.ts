import type { MixcutFolderOut } from '@/shared/api/schema';

export interface FlatFolder {
  folder: MixcutFolderOut;
  depth: number;
}

/**
 * 文件夹只读列表（`GET /mixcut/folders` 返回平铺数组）拍平成按树序排好的行。
 *
 * 后端按 `parent_id / sort_order / name` 排过序，但父目录可能晚于子目录出现，
 * 所以这里按父子关系重排：根目录在前，子目录紧跟父目录。孤立节点（父目录不在
 * 当前产品里）也要落到列表尾部，不能静默吞掉。
 */
export function flattenFolders(folders: MixcutFolderOut[]): FlatFolder[] {
  const byParent = new Map<string, MixcutFolderOut[]>();
  for (const folder of folders) {
    const parentId = folder.parentId ?? '';
    const siblings = byParent.get(parentId) ?? [];
    siblings.push(folder);
    byParent.set(parentId, siblings);
  }
  for (const siblings of byParent.values()) {
    siblings.sort(
      (a, b) => (a.sortOrder ?? 0) - (b.sortOrder ?? 0) || a.name.localeCompare(b.name),
    );
  }

  const rows: FlatFolder[] = [];
  const seen = new Set<string>();
  const walk = (parentId: string, depth: number) => {
    for (const folder of byParent.get(parentId) ?? []) {
      if (seen.has(folder.id)) continue;
      seen.add(folder.id);
      rows.push({ folder, depth });
      walk(folder.id, depth + 1);
    }
  };
  walk('', 0);
  for (const folder of folders) {
    if (!seen.has(folder.id)) rows.push({ folder, depth: 0 });
  }
  return rows;
}
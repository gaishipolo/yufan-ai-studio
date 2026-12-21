/** 资源管理器式交互的纯逻辑：拖拽合法性、剪贴板状态与提示文案。 */

export interface FolderLike {
  id: string;
  parentId?: string;
}

export interface LocationTarget {
  /** 目标产品；'' = 未归属产品（拖拽不会用到） */
  productId: string;
  /** 目标文件夹；'' = 产品根目录 / 未归档 */
  folderId: string;
}

export type ExplorerClipboardMode = 'copy' | 'cut';
export type ExplorerClipboardKind = 'assets' | 'folder';

export interface ExplorerClipboard {
  mode: ExplorerClipboardMode;
  kind: ExplorerClipboardKind;
  /** 素材：引用 id 列表；目录：单个目录 id */
  ids: string[];
  /** 剪贴板来源位置：跨产品粘贴时前端据此提示，但目标位置仍取当前产品 */
  source: LocationTarget;
}

/** 目录自身 + 所有子孙目录的 id（用于禁止把目录拖进自己的子树）。 */
export function folderSubtreeIds(folders: FolderLike[], folderId: string): Set<string> {
  const children = new Map<string, string[]>();
  for (const folder of folders) {
    const parent = folder.parentId ?? '';
    const siblings = children.get(parent) ?? [];
    siblings.push(folder.id);
    children.set(parent, siblings);
  }
  const result = new Set<string>();
  const stack = [folderId];
  while (stack.length > 0) {
    const current = stack.pop()!;
    if (result.has(current)) continue;
    result.add(current);
    for (const child of children.get(current) ?? []) stack.push(child);
  }
  return result;
}

export interface DropDecision {
  ok: boolean;
  reason?: string;
}

/**
 * 目录能否拖进目标位置。目标为空串 = 产品根目录（永远合法，除非拖的就是根下的自己，
 * 那是无操作，由调用方判定）。
 */
export function canDropFolderInto(
  folders: FolderLike[],
  draggedId: string,
  targetId: string,
): DropDecision {
  if (draggedId === targetId) return { ok: false, reason: '不能把目录移到自身' };
  if (targetId && folderSubtreeIds(folders, draggedId).has(targetId)) {
    return { ok: false, reason: '不能把目录移到自己的子目录' };
  }
  return { ok: true };
}

/** 当前目录的父级；根目录返回 ''。 */
export function parentOf(folders: FolderLike[], folderId: string): string {
  return folders.find((folder) => folder.id === folderId)?.parentId ?? '';
}

/**
 * 剪贴板提示文案。复制/剪切目录时带上目录名，粘贴后用户还能认出剪的是什么。
 */
export function clipboardSummary(
  clipboard: ExplorerClipboard,
  folderName?: string,
): string {
  const action = clipboard.mode === 'copy' ? '复制' : '剪切';
  if (clipboard.kind === 'folder') {
    return `已${action}目录${folderName ? `「${folderName}」` : ''}`;
  }
  return `已${action} ${clipboard.ids.length} 条素材`;
}

/** 粘贴结果的提示文案：跳过条数只在确实有重复时出现。 */
export function pasteSummary(
  action: '复制' | '移动',
  count: number,
  skipped: number,
  unit = '条素材',
): string {
  if (count === 0 && skipped > 0) {
    return `目标位置已有同一原片，${skipped} ${unit}未${action}`;
  }
  const base = `已${action} ${count} ${unit}`;
  return skipped > 0 ? `${base}，${skipped} 条因目标位置已有同一原片跳过` : base;
}
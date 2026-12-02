import { ApiError } from '@/shared/api/types';

/** 统一的操作失败文案（目录相关写操作的 toast 用）。 */
export function toMessage(error: unknown): string {
  return error instanceof Error ? error.message : '操作失败，请重试';
}

interface FolderInUseDetails {
  kind?: string;
  childFolders?: string[];
  assetCount?: number;
}

/**
 * 非空目录的 409 会在 `details` 里带占用明细（子目录名 + 引用数）。
 *
 * 只 toast 通用文案等于让用户自己猜「到底被谁占着」——AC2 要求把占用列出来，
 * 所以这里按 `details` 分支把明细拼进提示（同 `LibraryWorkspace` 的做法）。
 */
export function inUseMessage(error: unknown): string | null {
  if (!(error instanceof ApiError)) return null;
  const details = error.details as FolderInUseDetails | undefined;
  if (details?.kind !== 'folder') return null;
  const parts: string[] = [];
  const children = details.childFolders ?? [];
  if (children.length > 0) parts.push(`子目录：${children.join('、')}`);
  const assetCount = details.assetCount ?? 0;
  if (assetCount > 0) parts.push(`引用：${assetCount} 条`);
  return parts.length > 0 ? `${toMessage(error)}（${parts.join('；')}）` : null;
}

/** 目录写操作的提示：占用明细优先，其余透传后端消息。 */
export function folderErrorMessage(error: unknown): string {
  return inUseMessage(error) ?? toMessage(error);
}
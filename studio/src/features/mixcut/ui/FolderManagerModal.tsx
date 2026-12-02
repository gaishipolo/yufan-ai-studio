import { useMemo, useState } from 'react';
import type { MixcutFolderOut } from '@/shared/api/schema';
import { ApiError } from '@/shared/api/types';
import { useFolderMutations } from '@/entities/mixcut/api/mixcut.queries';
import { flattenFolders } from '@/features/mixcut/model/folderTree';
import { toast } from '@/shared/lib/toast';
import { Button, ConfirmDialog, Modal, Select } from '@/shared/ui';

interface FolderManagerModalProps {
  open: boolean;
  productId: string;
  folders: MixcutFolderOut[];
  onClose: () => void;
}

function toMessage(error: unknown): string {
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
function inUseMessage(error: unknown): string | null {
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

/**
 * 目录管理：在选定父目录下新建、改名、排序、删除空目录。
 *
 * 「移动目录」不在这个弹窗里：拖拽/剪贴板是 ticket 03；后端的 parent 更新已经
 * 带循环、深度与「同父级唯一（含产品根目录）」守卫，等交互落地时直接复用。
 */
export function FolderManagerModal({
  open,
  productId,
  folders,
  onClose,
}: FolderManagerModalProps) {
  const mutations = useFolderMutations();
  const rows = useMemo(() => flattenFolders(folders), [folders]);
  const [draft, setDraft] = useState('');
  const [parentId, setParentId] = useState('');
  const [editing, setEditing] = useState<{ id: string; name: string } | null>(null);
  const [pendingDelete, setPendingDelete] = useState<MixcutFolderOut | null>(null);
  const busy =
    mutations.create.isPending || mutations.update.isPending || mutations.remove.isPending;

  const fail = (error: unknown) => toast(inUseMessage(error) ?? toMessage(error));

  const parentOptions = [
    { value: '', label: '产品根目录' },
    ...rows.map(({ folder, depth }) => ({
      value: folder.id,
      label: `${'　'.repeat(depth)}${folder.name}`,
    })),
  ];

  return (
    <Modal open={open} onClose={onClose} title="管理目录" width={640}>
      <div className="flex flex-col gap-3 p-4.5">
        <p className="text-meta text-ink-mute">
          目录最多嵌套到运维配置的深度；同一父目录下不能重名。只能删除没有子目录和素材引用的空目录。
        </p>

        <div className="flex flex-wrap items-end gap-1.5">
          <input
            value={draft}
            maxLength={80}
            aria-label="新目录名称"
            placeholder="新目录名称"
            onChange={(event) => setDraft(event.target.value)}
            className="h-8 min-w-0 flex-1 rounded-md border border-line bg-panel px-2 text-xs outline-none focus:border-primary-line focus:ring-2 focus:ring-primary/70"
          />
          <Select
            aria-label="上级目录"
            value={parentId}
            options={parentOptions}
            onChange={(event) => setParentId(event.target.value)}
          />
          <Button
            size="sm"
            disabled={!draft.trim() || busy}
            onClick={() => {
              const name = draft.trim();
              mutations.create.mutate(
                { productId, parentId, name, sortOrder: rows.length + 1 },
                {
                  onError: fail,
                  onSuccess: () => {
                    setDraft('');
                    toast('目录已新建');
                  },
                },
              );
            }}
          >
            新建目录
          </Button>
        </div>

        {rows.length === 0 ? (
          <p className="py-6 text-center text-xs text-ink-mute">这个产品还没有目录</p>
        ) : (
          <ul className="flex flex-col divide-y divide-line">
            {rows.map(({ folder, depth }) => (
              <li
                key={folder.id}
                className="flex flex-wrap items-center gap-2 py-1.5"
                style={{ paddingLeft: depth * 14 }}
              >
                {editing?.id === folder.id ? (
                  <>
                    <input
                      value={editing.name}
                      maxLength={80}
                      aria-label={`${folder.name} 名称`}
                      onChange={(event) =>
                        setEditing({ ...editing, name: event.target.value })
                      }
                      className="h-7 min-w-0 flex-1 rounded-md border border-line bg-panel px-2 text-xs outline-none"
                    />
                    <Button
                      size="sm"
                      variant="primary"
                      disabled={!editing.name.trim() || busy}
                      onClick={() => {
                        const name = editing.name.trim();
                        mutations.update.mutate(
                          { id: folder.id, body: { name } },
                          {
                            onError: fail,
                            onSuccess: () => {
                              setEditing(null);
                              toast('目录已改名');
                            },
                          },
                        );
                      }}
                    >
                      保存
                    </Button>
                    <Button size="sm" onClick={() => setEditing(null)}>
                      取消
                    </Button>
                  </>
                ) : (
                  <>
                    <span className="min-w-0 flex-1 truncate text-xs text-ink">
                      {folder.name}
                    </span>
                    <span className="text-meta tabular-nums text-ink-mute">
                      {folder.assetCount ?? 0} 条引用
                    </span>
                    <input
                      type="number"
                      aria-label={`${folder.name} 排序`}
                      value={folder.sortOrder ?? 0}
                      onChange={(event) =>
                        mutations.update.mutate(
                          {
                            id: folder.id,
                            body: { sortOrder: Number(event.target.value) || 0 },
                          },
                          { onError: fail },
                        )
                      }
                      className="h-7 w-14 rounded-md border border-line bg-panel px-1 text-center text-meta"
                    />
                    <Button
                      size="sm"
                      onClick={() => setEditing({ id: folder.id, name: folder.name })}
                    >
                      改名
                    </Button>
                    <Button
                      size="sm"
                      variant="ghost"
                      disabled={busy}
                      onClick={() => setPendingDelete(folder)}
                    >
                      删除
                    </Button>
                  </>
                )}
              </li>
            ))}
          </ul>
        )}
      </div>

      <ConfirmDialog
        open={!!pendingDelete}
        title="删除这个目录？"
        description="只有空目录能删除；目录里还有子目录或素材引用时会被拒绝，请先把内容移走。"
        details={[
          { label: '目录', value: pendingDelete?.name ?? '' },
          { label: '引用数', value: `${pendingDelete?.assetCount ?? 0} 条` },
        ]}
        confirmTone="danger"
        confirmLabel="删除"
        busy={mutations.remove.isPending}
        onCancel={() => setPendingDelete(null)}
        onConfirm={() => {
          if (!pendingDelete) return;
          mutations.remove.mutate(pendingDelete.id, {
            onError: fail,
            onSuccess: () => toast('目录已删除'),
            onSettled: () => setPendingDelete(null),
          });
        }}
      />
    </Modal>
  );
}
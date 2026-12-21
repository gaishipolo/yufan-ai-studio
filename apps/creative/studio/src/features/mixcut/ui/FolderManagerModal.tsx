import { useMemo, useState } from 'react';
import { Folder } from 'lucide-react';
import type { MixcutFolderOut } from '@/shared/api/schema';
import { useFolderMutations } from '@app/entities/mixcut/api/mixcut.queries';
import { folderErrorMessage } from '@app/features/mixcut/model/folderMessages';
import { flattenFolders } from '@app/features/mixcut/model/folderTree';
import { toast } from '@/shared/lib/toast';
import { Button, ConfirmDialog, Modal, Notice, Select, TextInput } from '@/shared/ui';
import { FolderRow } from './FolderRow';
import { InlineNameInput } from './InlineNameInput';
import { ManagerListSkeleton } from './ManagerListSkeleton';

interface FolderManagerModalProps {
  open: boolean;
  productId: string;
  folders: MixcutFolderOut[];
  /** 调用方正在读取目录。列表为空时只铺骨架，不说「还没有目录」。 */
  loading?: boolean;
  /** 读取目录的失败原因（接口原文）。有它就只说失败，不说没有内容。 */
  error?: string | null;
  onClose: () => void;
}

/**
 * 目录管理：在选定父目录下新建、改名、排序、删除空目录。
 *
 * 「移动目录」不强制走这个弹窗：拖拽与剪贴板（ticket 03）复用同一个
 * `PATCH /folders` 的 parent 更新，后端带循环、深度与「同父级唯一（含产品根目录）」守卫。
 *
 * 读取中 / 读取失败 / 确实为空是三种状态，不能都收敛成「这个产品还没有目录」：
 * 目录读失败时说「没有目录」，用户会以为被删了，还可能顺手重建一遍。
 */
export function FolderManagerModal({
  open,
  productId,
  folders,
  loading = false,
  error = null,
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

  const fail = (error: unknown) => toast(folderErrorMessage(error));

  /**
   * 排序输入走本地草稿、失焦/回车才提交。
   * 逐键 PATCH 会把「1 → 12」这类中间值也写成请求，既刷屏又让列表按中间值重排。
   */
  const commitSort = (folder: MixcutFolderOut, next: number) => {
    if (next === (folder.sortOrder ?? 0)) return;
    mutations.update.mutate({ id: folder.id, body: { sortOrder: next } }, { onError: fail });
  };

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
          目录最多嵌套到运维配置的深度；同一父目录下不能重名。只能删除没有子目录和素材的空目录。
        </p>

        <div className="flex flex-wrap items-end gap-1.5">
          <TextInput
            value={draft}
            maxLength={80}
            aria-label="新目录名称"
            placeholder="新目录名称"
            onChange={(event) => setDraft(event.target.value)}
            className="h-8 min-w-0 flex-1 px-2 text-xs"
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

        {error && (
          <Notice tone="error" title="目录读取失败">
            {error}
          </Notice>
        )}

        {rows.length === 0 && loading && !error && (
          <ManagerListSkeleton label="正在读取目录" />
        )}

        {rows.length === 0 && !loading && !error && (
          <p className="flex min-h-[88px] items-center justify-center text-center text-xs text-ink-mute">
            这个产品还没有目录
          </p>
        )}

        {rows.length > 0 && (
          <ul className="flex min-h-[88px] flex-col divide-y divide-line">
            {rows.map(({ folder, depth }) => (
              <li key={folder.id}>
                <FolderRow
                  depth={depth}
                  icon={<Folder size={13} className="shrink-0 text-ink-mute" />}
                  label={
                    editing?.id === folder.id ? (
                      <InlineNameInput
                        label={`${folder.name} 名称`}
                        value={editing.name}
                        onChange={(name) => setEditing({ ...editing, name })}
                      />
                    ) : (
                      folder.name
                    )
                  }
                  inlineLabel={editing?.id === folder.id}
                  meta={
                    editing?.id === folder.id ? undefined : (
                      <span className="text-meta tabular-nums text-ink-mute">
                        {folder.assetCount ?? 0} 条素材
                      </span>
                    )
                  }
                  trailing={
                    editing?.id === folder.id ? (
                      <>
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
                        <TextInput
                          key={folder.sortOrder ?? 0}
                          type="number"
                          aria-label={`${folder.name} 排序`}
                          defaultValue={folder.sortOrder ?? 0}
                          onBlur={(event) => {
                            const raw = event.currentTarget.value.trim();
                            const next = Number(raw);
                            if (raw === '' || !Number.isFinite(next)) {
                              /* 清空等于取消：空值不能静默当成 0 写进去，恢复当前值。 */
                              event.currentTarget.value = String(folder.sortOrder ?? 0);
                              return;
                            }
                            commitSort(folder, next);
                          }}
                          onKeyDown={(event) => {
                            if (event.key === 'Enter') {
                              event.preventDefault();
                              event.currentTarget.blur();
                            } else if (event.key === 'Escape') {
                              /* 取消本次草稿：恢复原值再失焦，失焦比较相等就不会提交。 */
                              event.currentTarget.value = String(folder.sortOrder ?? 0);
                              event.currentTarget.blur();
                            }
                          }}
                          className="h-7 w-14 px-1 text-center text-meta"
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
                    )
                  }
                />
              </li>
            ))}
          </ul>
        )}
      </div>

      <ConfirmDialog
        open={!!pendingDelete}
        title="删除这个目录？"
        description="只有空目录能删除；目录里还有子目录或素材时会被拒绝，请先把内容移走。"
        details={[
          { label: '目录', value: pendingDelete?.name ?? '' },
          { label: '素材数', value: `${pendingDelete?.assetCount ?? 0} 条` },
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
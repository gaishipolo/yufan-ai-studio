import { useEffect, useState } from 'react';
import { Folder, FolderOpen } from 'lucide-react';
import type { MixcutFolderOut } from '@/shared/api/schema';
import { Button, Modal } from '@/shared/ui';
import { canDropFolderInto } from '@app/features/mixcut/model/explorer';
import { flattenFolders } from '@app/features/mixcut/model/folderTree';
import { FolderRow } from './FolderRow';

interface FolderMoveModalProps {
  folder: MixcutFolderOut | null;
  folders: MixcutFolderOut[];
  busy?: boolean;
  onClose: () => void;
  onMove: (targetId: string) => void;
}

/** 目录跨层移动：只列合法落点，移进自己/子树时禁用并说明原因。 */
export function FolderMoveModal({
  folder,
  folders,
  busy = false,
  onClose,
  onMove,
}: FolderMoveModalProps) {
  const [targetId, setTargetId] = useState(folder?.parentId ?? '');

  // 弹窗常驻挂载（folder 为 null 时只是不渲染）：换目录打开时重置目标，
  // 否则上一轮的落点会被带到新目录上，误点就把目录搬进不相干的位置。
  useEffect(() => {
    setTargetId(folder?.parentId ?? '');
  }, [folder?.id, folder?.parentId]);

  if (!folder) return null;
  const rows = flattenFolders(folders);
  const currentParent = folder.parentId ?? '';

  return (
    <Modal open onClose={onClose} title={`移动目录「${folder.name}」`} width={520}>
      <div className="space-y-3 p-4.5">
        <p className="text-meta leading-relaxed text-ink-mute">
          选择新位置。不能移进自己或自己的子目录；当前所在位置会标出来。
        </p>

        <div className="max-h-80 overflow-auto rounded-lg border border-line-soft bg-panel-soft p-1.5">
          <FolderRow
            depth={0}
            icon={<FolderOpen size={13} className="shrink-0 text-ink-mute" />}
            label="产品根目录"
            meta={
              currentParent === '' ? (
                <span className="text-micro text-ink-mute">当前位置</span>
              ) : undefined
            }
            selected={targetId === ''}
            onSelect={() => setTargetId('')}
          />
          {rows.map(({ folder: item, depth }) => {
            const decision = canDropFolderInto(folders, folder.id, item.id);
            const isCurrent = currentParent === item.id;
            return (
              <FolderRow
                key={item.id}
                depth={depth}
                icon={<Folder size={13} className="shrink-0 text-ink-mute" />}
                label={item.name}
                meta={
                  isCurrent ? <span className="text-micro text-ink-mute">当前位置</span> : undefined
                }
                selected={targetId === item.id}
                disabled={!decision.ok}
                onSelect={() => setTargetId(item.id)}
                buttonProps={{ title: decision.ok ? undefined : decision.reason }}
              />
            );
          })}
        </div>

        <div className="flex justify-end gap-1.5 border-t border-line-soft pt-3">
          <Button size="sm" variant="ghost" onClick={onClose} disabled={busy}>
            取消
          </Button>
          <Button
            size="sm"
            variant="primary"
            loading={busy}
            disabled={targetId === currentParent}
            onClick={() => onMove(targetId)}
          >
            移动到此处
          </Button>
        </div>
      </div>
    </Modal>
  );
}
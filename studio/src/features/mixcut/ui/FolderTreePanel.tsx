import { useEffect, useMemo, useRef, useState } from 'react';
import type { DragEvent as ReactDragEvent, MouseEvent as ReactMouseEvent } from 'react';
import { ChevronRight, Folder, FolderOpen, Settings2 } from 'lucide-react';
import type { MixcutFolderOut } from '@/shared/api/schema';
import { cn } from '@/shared/lib/cn';
import { flattenFolders } from '@/features/mixcut/model/folderTree';
import { canDropFolderInto } from '@/features/mixcut/model/explorer';
import { Button } from '@/shared/ui';
import { FolderRow } from './FolderRow';
import { SectionLabel } from './SectionLabel';

/** 拖拽载荷的 MIME：素材是引用 id 的 JSON 数组，目录是单个目录 id。 */
export const ASSET_DRAG_MIME = 'application/x-mixcut-assets';
export const FOLDER_DRAG_MIME = 'application/x-mixcut-folder';

/** 右键菜单的落点：真实目录或「未归档」；「全部目录」只是筛选视图，不是位置。 */
export type FolderMenuTarget =
  | { kind: 'unfiled' }
  | { kind: 'folder'; folder: MixcutFolderOut };

interface FolderTreePanelProps {
  folders: MixcutFolderOut[];
  /** '' = 全部目录；'unfiled' = 未归档；其余是文件夹 id */
  value: string;
  onChange: (value: string) => void;
  canManage: boolean;
  onManage: () => void;
  /** 素材拖到目录上（'' = 产品根目录 / 未归档） */
  onDropAssets?: (targetFolderId: string, referenceIds: string[]) => void;
  /** 目录拖到目录上（'' = 产品根目录） */
  onDropFolder?: (targetFolderId: string, draggedFolderId: string) => void;
  onFolderDragStart?: (folderId: string) => void;
  onFolderDragEnd?: () => void;
  /** 正在拖的目录：dragover 阶段读不到 dataTransfer 数据，用它实时判断能否落点。 */
  draggingFolderId?: string | null;
  onContextMenu?: (event: ReactMouseEvent, target: FolderMenuTarget) => void;
  /** 正在改名的目录（由 F2 / 右键菜单触发） */
  renamingId?: string | null;
  onRename?: (folder: MixcutFolderOut, name: string) => void;
  onRenameCancel?: () => void;
}

const UNFILED = 'unfiled';

function RenameInput({
  folder,
  onRename,
  onCancel,
}: {
  folder: MixcutFolderOut;
  onRename: (folder: MixcutFolderOut, name: string) => void;
  onCancel: () => void;
}) {
  const [done, setDone] = useState(false);
  const inputRef = useRef<HTMLInputElement>(null);
  /* 行内改名由键盘/菜单触发：挂载后主动聚焦并选中原名，直接输入即替换。 */
  useEffect(() => {
    inputRef.current?.focus();
    inputRef.current?.select();
  }, []);
  const commit = (raw: string) => {
    if (done) return;
    setDone(true);
    const name = raw.trim();
    if (!name || name === folder.name) onCancel();
    else onRename(folder, name);
  };
  return (
    <input
      ref={inputRef}
      defaultValue={folder.name}
      aria-label={`重命名 ${folder.name}`}
      onClick={(event) => event.stopPropagation()}
      onKeyDown={(event) => {
        if (event.key === 'Enter') {
          event.preventDefault();
          commit(event.currentTarget.value);
        } else if (event.key === 'Escape') {
          event.preventDefault();
          setDone(true);
          onCancel();
        }
      }}
      onBlur={(event) => commit(event.currentTarget.value)}
      className="min-w-0 flex-1 rounded-sm border border-line-strong bg-panel px-1 py-0.5 text-xs text-ink outline-none focus:border-primary"
    />
  );
}

/**
 * 产品内的目录树：可展开/收起，点一行按该目录筛素材。
 *
 * 资源管理器交互都在这里：目录行可拖拽、可作为素材/目录的落点（拖进自己的子树
 * 在 UI 上直接不接受），右键菜单与 F2 改名由外层把菜单内容传进来。新建/排序/删除
 * 仍可走「管理目录」弹窗；删除与改名同时有右键入口（03）。
 */
export function FolderTreePanel({
  folders,
  value,
  onChange,
  canManage,
  onManage,
  onDropAssets,
  onDropFolder,
  onFolderDragStart,
  onFolderDragEnd,
  draggingFolderId,
  onContextMenu,
  renamingId,
  onRename,
  onRenameCancel,
}: FolderTreePanelProps) {
  const [collapsed, setCollapsed] = useState<Set<string>>(new Set());
  const [dropKey, setDropKey] = useState<string | null>(null);
  const rows = useMemo(() => flattenFolders(folders), [folders]);
  const hasChildren = useMemo(
    () => new Set(folders.map((folder) => folder.parentId).filter(Boolean)),
    [folders],
  );
  const byId = useMemo(
    () => new Map(folders.map((folder) => [folder.id, folder])),
    [folders],
  );

  const visible = rows.filter(({ folder }) => {
    let parentId = folder.parentId ?? '';
    while (parentId) {
      if (collapsed.has(parentId)) return false;
      const parent = byId.get(parentId);
      if (!parent) break;
      parentId = parent.parentId ?? '';
    }
    return true;
  });

  const toggle = (folderId: string) => {
    setCollapsed((current) => {
      const next = new Set(current);
      if (next.has(folderId)) next.delete(folderId);
      else next.add(folderId);
      return next;
    });
  };

  /** 落点判断：目录拖拽按「不能进自己子树」拒绝，其余看 MIME。 */
  const acceptsDrop = (event: ReactDragEvent, targetFolderId: string): boolean => {
    const types = Array.from(event.dataTransfer?.types ?? []);
    if (types.includes(FOLDER_DRAG_MIME)) {
      if (!draggingFolderId) return false;
      return canDropFolderInto(folders, draggingFolderId, targetFolderId).ok;
    }
    return types.includes(ASSET_DRAG_MIME);
  };

  const dropProps = (key: string, targetFolderId: string) => ({
    onDragOver: (event: ReactDragEvent) => {
      if (!acceptsDrop(event, targetFolderId)) return;
      event.preventDefault();
      if (event.dataTransfer) event.dataTransfer.dropEffect = 'move';
      setDropKey(key);
    },
    onDragLeave: () => setDropKey((current) => (current === key ? null : current)),
    onDrop: (event: ReactDragEvent) => {
      event.preventDefault();
      setDropKey(null);
      const transfer = event.dataTransfer;
      if (!transfer) return;
      const draggedFolderId = transfer.getData(FOLDER_DRAG_MIME);
      if (draggedFolderId) {
        onDropFolder?.(targetFolderId, draggedFolderId);
        return;
      }
      const raw = transfer.getData(ASSET_DRAG_MIME);
      if (!raw) return;
      try {
        const ids = JSON.parse(raw) as unknown;
        if (Array.isArray(ids)) {
          const referenceIds = ids.filter((item): item is string => typeof item === 'string');
          if (referenceIds.length > 0) onDropAssets?.(targetFolderId, referenceIds);
        }
      } catch {
        /* 不是本页发出的拖拽载荷：忽略 */
      }
    },
  });

  const contextProps = (target: FolderMenuTarget, open: boolean) =>
    open && onContextMenu
      ? {
          onContextMenu: (event: ReactMouseEvent) => {
            event.preventDefault();
            onContextMenu(event, target);
          },
        }
      : {};

  return (
    <aside className="flex flex-col gap-2 rounded-panel border border-line bg-panel p-2">
      <div className="flex items-center justify-between gap-1 px-2 pt-1">
        <SectionLabel>目录</SectionLabel>
        {canManage && (
          <Button
            size="sm"
            variant="ghost"
            icon={<Settings2 size={12} />}
            onClick={onManage}
          >
            管理目录
          </Button>
        )}
      </div>

      <div className="flex flex-col">
        <FolderRow
          depth={0}
          icon={<FolderOpen size={13} className="shrink-0 text-ink-mute" />}
          label="全部目录"
          selected={value === ''}
          onSelect={() => onChange('')}
        />
        <FolderRow
          depth={0}
          icon={<Folder size={13} className="shrink-0 text-ink-mute" />}
          label="未归档"
          selected={value === UNFILED}
          onSelect={() => onChange(UNFILED)}
          rowClassName={dropKey === '__unfiled' ? 'bg-panel-soft ring-1 ring-line-strong' : undefined}
          rowProps={{
            ...dropProps('__unfiled', ''),
            ...contextProps({ kind: 'unfiled' }, canManage),
          }}
        />
      </div>

      {visible.length > 0 && (
        <ul aria-label="目录树" className="flex flex-col border-t border-line-soft pt-2">
          {visible.map(({ folder, depth }) => {
            const active = value === folder.id;
            const isCollapsed = collapsed.has(folder.id);
            const renaming = renamingId === folder.id;
            return (
              <li key={folder.id}>
                <FolderRow
                  depth={depth}
                  leading={
                    hasChildren.has(folder.id) ? (
                      <button
                        type="button"
                        aria-label={`${isCollapsed ? '展开' : '收起'} ${folder.name}`}
                        aria-expanded={!isCollapsed}
                        onClick={() => toggle(folder.id)}
                        className="shrink-0 rounded p-0.5 text-ink-mute hover:text-ink focus-ring"
                      >
                        <ChevronRight
                          size={12}
                          className={cn('transition-transform', !isCollapsed && 'rotate-90')}
                        />
                      </button>
                    ) : (
                      <span className="w-4 shrink-0" aria-hidden="true" />
                    )
                  }
                  icon={
                    isCollapsed ? (
                      <Folder size={13} className="shrink-0 text-ink-mute" />
                    ) : (
                      <FolderOpen size={13} className="shrink-0 text-ink-mute" />
                    )
                  }
                  label={
                    renaming ? (
                      <RenameInput
                        folder={folder}
                        onRename={(target, name) => onRename?.(target, name)}
                        onCancel={() => onRenameCancel?.()}
                      />
                    ) : (
                      folder.name
                    )
                  }
                  inlineLabel={renaming}
                  meta={
                    renaming ? undefined : (
                      <span className="font-mono text-meta tabular-nums text-ink-mute">
                        {folder.assetCount ?? 0}
                      </span>
                    )
                  }
                  selected={active}
                  onSelect={renaming ? undefined : () => onChange(folder.id)}
                  buttonProps={
                    renaming
                      ? undefined
                      : {
                          draggable: canManage,
                          onDragStart: (event) => {
                            if (!canManage) return;
                            event.dataTransfer?.setData(FOLDER_DRAG_MIME, folder.id);
                            if (event.dataTransfer) event.dataTransfer.effectAllowed = 'move';
                            onFolderDragStart?.(folder.id);
                          },
                          onDragEnd: () => onFolderDragEnd?.(),
                        }
                  }
                  rowClassName={cn(
                    active && 'bg-panel-soft',
                    dropKey === folder.id && 'ring-1 ring-line-strong',
                  )}
                  rowProps={{
                    ...dropProps(folder.id, folder.id),
                    ...contextProps({ kind: 'folder', folder }, canManage),
                  }}
                />
              </li>
            );
          })}
        </ul>
      )}
    </aside>
  );
}
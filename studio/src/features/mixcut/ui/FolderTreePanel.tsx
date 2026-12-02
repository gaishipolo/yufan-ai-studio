import { useMemo, useState } from 'react';
import { ChevronRight, Folder, FolderOpen, Settings2 } from 'lucide-react';
import type { MixcutFolderOut } from '@/shared/api/schema';
import { cn } from '@/shared/lib/cn';
import { flattenFolders } from '@/features/mixcut/model/folderTree';
import { Button } from '@/shared/ui';

interface FolderTreePanelProps {
  folders: MixcutFolderOut[];
  /** '' = 全部目录；'unfiled' = 未归档；其余是文件夹 id */
  value: string;
  onChange: (value: string) => void;
  canManage: boolean;
  onManage: () => void;
}

const UNFILED = 'unfiled';

/**
 * 产品内的目录树：可展开/收起，点一行按该目录筛素材。
 *
 * 只负责浏览与选择；新建/改名/排序/删除在「管理目录」弹窗里，避免树里塞满
 * 输入框和按钮（拖拽与剪贴板是后续工单）。
 */
export function FolderTreePanel({
  folders,
  value,
  onChange,
  canManage,
  onManage,
}: FolderTreePanelProps) {
  const [collapsed, setCollapsed] = useState<Set<string>>(new Set());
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

  const rowClass = (active: boolean) =>
    cn(
      'flex min-w-0 flex-1 items-center gap-1.5 rounded-md px-2 py-1.5 text-left text-xs transition-colors',
      active
        ? 'bg-panel-soft font-semibold text-ink'
        : 'text-ink-soft hover:bg-panel-soft hover:text-ink',
    );

  return (
    <aside className="flex flex-col gap-2 rounded-panel border border-line bg-panel p-2">
      <div className="flex items-center justify-between gap-1 px-2 pt-1">
        <p className="text-micro font-semibold tracking-[.1em] text-ink-mute">目录</p>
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
        <button
          type="button"
          aria-pressed={value === ''}
          onClick={() => onChange('')}
          className={rowClass(value === '')}
        >
          <FolderOpen size={13} className="shrink-0 text-ink-mute" />
          <span className="min-w-0 flex-1 truncate">全部目录</span>
        </button>
        <button
          type="button"
          aria-pressed={value === UNFILED}
          onClick={() => onChange(UNFILED)}
          className={rowClass(value === UNFILED)}
        >
          <Folder size={13} className="shrink-0 text-ink-mute" />
          <span className="min-w-0 flex-1 truncate">未归档</span>
        </button>
      </div>

      {visible.length > 0 && (
        <ul aria-label="目录树" className="flex flex-col border-t border-line-soft pt-2">
          {visible.map(({ folder, depth }) => {
            const active = value === folder.id;
            const isCollapsed = collapsed.has(folder.id);
            return (
              <li key={folder.id}>
                <div
                  className={cn('flex items-center gap-0.5', active && 'bg-panel-soft')}
                  style={{ paddingLeft: depth * 12 }}
                >
                  {hasChildren.has(folder.id) ? (
                    <button
                      type="button"
                      aria-label={`${isCollapsed ? '展开' : '收起'} ${folder.name}`}
                      aria-expanded={!isCollapsed}
                      onClick={() => toggle(folder.id)}
                      className="shrink-0 rounded p-0.5 text-ink-mute hover:text-ink"
                    >
                      <ChevronRight
                        size={12}
                        className={cn('transition-transform', !isCollapsed && 'rotate-90')}
                      />
                    </button>
                  ) : (
                    <span className="w-[17px] shrink-0" aria-hidden="true" />
                  )}
                  <button
                    type="button"
                    aria-pressed={active}
                    onClick={() => onChange(folder.id)}
                    className={rowClass(active)}
                  >
                    {isCollapsed ? (
                      <Folder size={13} className="shrink-0 text-ink-mute" />
                    ) : (
                      <FolderOpen size={13} className="shrink-0 text-ink-mute" />
                    )}
                    <span className="min-w-0 flex-1 truncate">{folder.name}</span>
                    <span className="font-mono text-meta tabular-nums text-ink-mute">
                      {folder.assetCount ?? 0}
                    </span>
                  </button>
                </div>
              </li>
            );
          })}
        </ul>
      )}
    </aside>
  );
}
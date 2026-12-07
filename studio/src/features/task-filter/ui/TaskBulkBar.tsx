import { Bookmark, Download, Trash2, X } from 'lucide-react';
import { Button } from '@/shared/ui';

/**
 * 选中后才出现的批量操作条。
 *
 * 以前「下载(0) / 收藏 / 删除 / 全选」常驻在页头：没选任何东西时它们是四个不可用的
 * 按钮，占着最显眼的位置。现在没选中就只有一个「从模板生成」的入口，选中后这一条
 * 才出现，并明确写着选了几项。
 *
 * 三种动作的能力边界不一样：下载和删除**视频与生图都支持**（删除由页面按来源分流到
 * `/tasks` 与 `/images`），收藏只有视频任务有（生图记录没有 favorited 字段）。
 */
export function TaskBulkBar({
  count,
  note,
  busy,
  onSelectAll,
  onClear,
  onDownload,
  onCollect,
  onDelete,
  canCollect = true,
  canDelete = true,
}: {
  count: number;
  /** 批量条上的一句补充（例如「其中 2 项不在当前页」）。 */
  note?: string;
  busy?: boolean;
  onSelectAll: () => void;
  onClear: () => void;
  onDownload: () => void;
  onCollect: () => void;
  onDelete: () => void;
  /** 没有写权限时整颗按钮不渲染：只读角色点到只会 403 */
  canCollect?: boolean;
  canDelete?: boolean;
}) {
  if (count <= 0) return null;
  return (
    /* 批量条是**浮在底部**的，不占文档流。
       它原来摆在页签那一行：勾选一下它就插进文档流，把下面整排卡片顶下去 11px
       （实测 layout-shift 0.00425，页签行自己都被带着往下挪）。
       资产库的批量条本来就是这个做法（sticky bottom-3），这里跟它一致。 */
    <div className="sticky bottom-3 z-20 mt-3 flex flex-wrap items-center gap-1.5 rounded-card border border-primary-line bg-panel px-2.5 py-2 shadow-float">
      <span className="text-body font-semibold tabular-nums text-ink">已选 {count} 项</span>
      {note ? <span className="text-micro text-ink-mute">{note}</span> : null}
      <span className="mx-0.5 h-3.5 w-px bg-line-soft" aria-hidden />
      <Button size="sm" variant="ghost" icon={<Download size={12} />} onClick={onDownload}>
        下载
      </Button>
      {canCollect && (
        <Button
          size="sm"
          variant="ghost"
          icon={<Bookmark size={12} />}
          disabled={busy}
          onClick={onCollect}
          title="只有视频任务支持收藏，生图记录会被跳过"
        >
          收藏
        </Button>
      )}
      {canDelete && (
        <Button
          size="sm"
          variant="ghost"
          icon={<Trash2 size={12} />}
          disabled={busy}
          onClick={onDelete}
          className="text-ink-soft hover:text-danger"
        >
          删除
        </Button>
      )}
      <span className="mx-0.5 h-3.5 w-px bg-line-soft" aria-hidden />
      <Button size="sm" variant="ghost" onClick={onSelectAll}>
        全选
      </Button>
      <button
        type="button"
        onClick={onClear}
        aria-label="取消选择"
        className="grid h-6 w-6 place-items-center rounded-md text-ink-mute transition-colors hover:bg-panel hover:text-ink"
      >
        <X size={12} />
      </button>
    </div>
  );
}

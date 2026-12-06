import { Check, Download, FileAudio, FileText, Film, Image as ImageIcon, Layers, Pencil, Plus, RotateCcw, Share2, Trash2, Undo2, X } from 'lucide-react';
import type { LucideIcon } from 'lucide-react';
import { Button, Chip, CoverImage, IconButton } from '@/shared/ui';
import { cn } from '@/shared/lib/cn';
import { formatBytes, formatDuration } from '@/shared/lib/format';
import type { LibraryAssetKind, LibraryAssetOut } from '@/shared/api/schema';
import {
  KIND_LABEL,
  ORIGIN_LABEL,
  canEditPack,
  deleteOffer,
  displayName,
  isTrashExpired,
  trashDaysLeft,
  type LibraryView,
  type LibraryViewer,
} from '@/entities/library/model/types';
import { tagLabel } from '@/entities/library/model/tagTree';

export type LibraryCardAction =
  | 'open'
  | 'share'
  | 'revoke'
  | 'delete'
  | 'restore'
  | 'purge'
  | 'approve'
  | 'reject'
  | 'download'
  | 'editPack';

export interface LibraryCardProps {
  asset: LibraryAssetOut;
  view: LibraryView;
  selected: boolean;
  viewer: LibraryViewer;
  /** 后端 PATCH 要 `library:update`，且只认本人 / `delete:any`；界面先少显示 × */
  canUpdate: boolean;
  /**
   * 能不能改这个封装（名字 / 成员）。后端 `PATCH /library/packs/{id}` 要的是
   * `library:create`（建包那条链），不是 `library:update` —— 判据跟着接口走，
   * 否则会出现「按钮在、点了 403」。
   */
  canCreatePack?: boolean;
  /** 能不能发起/撤销共享（后端要 `library:share`）。
   *  没有这个权限时**共享按钮不出现** —— 摆一个点了就 403 的按钮，
   *  再在旁边挂一句「共享需要权限」，那是拿小字替一个不该出现的控件发声。 */
  canShare?: boolean;
  /** 正在提交去标签时禁用所有 ×，避免连点发出几次互相覆盖的 PATCH */
  tagBusy?: boolean;
  onToggle: (id: string) => void;
  onAction: (action: LibraryCardAction, asset: LibraryAssetOut) => void;
  onRemoveTag: (asset: LibraryAssetOut, tagId: string) => void;
  onAddTag: (asset: LibraryAssetOut) => void;
}

/* 类型图标按后端 `kind` 取，取不到就退回图片图标：后端枚举里可能还有前端已下线
   的类型，而卡片上只需要一个能认出「这是什么」的形状。 */
const KIND_ICON: Partial<Record<LibraryAssetKind, LucideIcon>> = {
  // 封装用「叠起来的层」：它本身就是几张图叠成的一组，也比箱子更像「往里装东西」。
  pack: Layers,
  video: Film,
  audio: FileAudio,
  image: ImageIcon,
  text: FileText,
};

/**
 * 资产卡。
 *
 * 操作按钮**按入口变化**，不是按资产能力变化（设计 §8）：小组 / 团队入口
 * 不出现删除按钮，只给「取消共享」，因为在那两个入口删别人的东西本来就不允许；
 * 管理员多出来的「强制移入回收站」必须填理由，判定走 `deleteOffer`。
 */
export function LibraryCard({
  asset,
  view,
  selected,
  viewer,
  canUpdate,
  canShare = true,
  canCreatePack = false,
  tagBusy,
  onToggle,
  onAction,
  onRemoveTag,
  onAddTag,
}: LibraryCardProps) {
  const Icon = KIND_ICON[asset.kind] ?? ImageIcon;
  const canRemoveTags =
    canUpdate && (asset.ownerId === viewer.id || viewer.canDeleteAny);
  /* 编辑封装的判据与详情页共用 `canEditPack`，不再各自拼 owner / 权限。 */
  const canEditThisPack = canEditPack(asset, viewer, canCreatePack);
  const offer = deleteOffer(asset, viewer);
  const days = view === 'trash' ? trashDaysLeft(asset.trashExpiresAt) : null;
  const expired = view === 'trash' && isTrashExpired(asset.trashExpiresAt);
  /* 卡片上不带格式后缀：后缀由文件决定、用户改不了，摆在名字里只会让人以为
     能编辑（`displayName` 的注释里有完整口径）。`title` 仍给完整文件名，
     鼠标停一下能看到真实文件叫什么。 */
  const title = displayName(asset.name);
  const tags = asset.tags ?? [];

  /* 元信息拆两行：来源与作者同一行、体积与时长另一行。并成一行时 196px 的
     列宽只放得下前两项，`truncate` 会把体积时长直接截掉——而体积恰恰是用户
     在「挑一条素材去用」时最先比较的东西。 */
  const context = [ORIGIN_LABEL[asset.origin] ?? asset.origin, asset.ownerName || null].filter(
    Boolean,
  );
  /* 封装没有自己的字节（`sizeBytes` 是 0，落盘的是成员的），它的「有多大」
     就是「装了几张」——显示 `0 B` 只会让人以为这个包是空的。
     `sizeBytes` 用真值判断：0 字节的文本同样不该显示成 `0 B`。 */
  const facts = [
    asset.kind === 'pack' && asset.memberCount
      ? `${asset.memberCount} 张素材`
      : asset.sizeBytes
        ? formatBytes(asset.sizeBytes)
        : null,
    asset.durationSec ? formatDuration(asset.durationSec) : null,
  ].filter(Boolean);

  return (
    <article
      className={cn(
        'group relative flex flex-col overflow-hidden rounded-card border bg-panel',
        'transition-[box-shadow,border-color,transform] duration-200 ease-smooth',
        selected
          ? 'border-primary bg-primary-soft/25 ring-2 ring-primary/30'
          : 'border-line-soft hover:border-line-strong',
        expired && 'opacity-55',
      )}
    >
      <div className="relative">
        <button
          type="button"
          onClick={() => onAction('open', asset)}
          className={cn(
            'block w-full text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/70',
            /* 文本资产的预览与徽标都挪到了按钮外面，按钮自身没有内容 ——
               用比例撑住这块高度，位置与原来一致。 */
            asset.kind === 'text' && 'aspect-[4/3]',
          )}
          /* 无障碍名带上类型：按钮旁边的类型名是可见文本，
             axe's label-content-name-mismatch 要求它出现在无障碍名里。 */
          aria-label={`查看 ${title}（${KIND_LABEL[asset.kind] ?? ''}）`}
        >
          {asset.kind === 'text' ? null : (
            <>
              <CoverImage
                src={asset.coverUrl ?? undefined}
                seed={asset.id}
                className="aspect-[4/3]"
                imgClassName="transition-transform duration-300 ease-smooth group-hover:scale-[1.03]"
              />
              {/* 没有封面（音频、抽帧失败的视频）时给一个类型图标：空渐变块在网格里
                  看起来像加载失败，用户分不清「没有图」和「图挂了」。 */}
              {!asset.coverUrl && (
                <span className="pointer-events-none absolute inset-0 grid place-items-center">
                  <Icon size={30} className="text-white/75" strokeWidth={1.6} />
                </span>
              )}
            </>
          )}
        </button>

        {/* 预览、类型名、回收站天数都放在按钮**外面**。

            原因不是好看，是无障碍：按钮里的**可见文本**必须出现在它的无障碍名里
            （axe 的 label-content-name-mismatch，serious）。原来按钮里压着「图片」
            这类类型名，无障碍名却只有「查看 X」—— 扫描直接报违规。文本资产更极端：
            按钮里压着整段摘要，无障碍名不可能装下。

            挪出来之后：内容仍是卡片的内容（读屏读到的是摘要），
            按钮的无障碍名仍是「查看 X（文本）」，而按钮里没有可见文本可对。 */}
        {asset.kind === 'text' ? (
          <>
            {/* 文本资产没有缩略图：不去请求 /thumbnail，直接用摘要画一张文字卡。
                `pt-7` 让开左上角 20px 的勾选框、`right-1.5 top-1.5` 的类型徽标，
                否则首行开头会被勾选框压掉、行尾会被徽标吃掉（真机截图踩过）。 */}
            <div className="pointer-events-none absolute inset-0 flex flex-col overflow-hidden bg-panel-soft px-2.5 pb-2.5 pt-7">
              <pre className="line-clamp-5 whitespace-pre-wrap break-words font-sans text-xs text-ink-soft">
                {asset.textExcerpt?.trim() || '（空文本）'}
              </pre>
            </div>
            <span className="pointer-events-none absolute right-1.5 top-1.5 z-10 rounded-xs border border-line-soft bg-panel px-1.5 py-px font-mono text-micro text-ink-mute">
              文本
            </span>
          </>
        ) : (
          <>
            {/* 类型角标：与任务卡、镜头库的角标同一套语言（等宽 + 半透明底）。
                原来靠一条渐变条把类型名压在图的下沿，一屏几十张卡就是几十条渐变 ——
                纸面被压脏了，类型名反而看不清。 */}
            <span className="pointer-events-none absolute bottom-2 left-2 inline-flex items-center gap-1 rounded-xs bg-scrim/50 px-1.5 py-px font-mono text-micro text-white backdrop-blur-[6px]">
              <Icon size={10} />
              {KIND_LABEL[asset.kind]}
            </span>
            {view === 'trash' && days != null && (
              <span className="pointer-events-none absolute bottom-2 right-2 rounded-xs bg-scrim/50 px-1.5 py-px font-mono text-micro tabular-nums text-white">
                {expired ? '已过期' : `剩余 ${days} 天`}
              </span>
            )}
          </>
        )}
        {/* 文字卡是白底，那层深色渐变压上去只剩一条黑带、还会盖住摘要末行；
            右上角已经有「文本」徽标，其余信息不再重复。只有回收站的天数要留。 */}
        {asset.kind === 'text' && view === 'trash' && days != null ? (
          <span className="pointer-events-none absolute bottom-2 right-2 z-10 rounded-xs bg-scrim/50 px-1.5 py-px font-mono text-micro tabular-nums text-white">
            {expired ? '已过期' : `剩余 ${days} 天`}
          </span>
        ) : null}
        {/* 勾选框要在**任意**底图上都看得见。原来未选中是「白底 + 白边 + 只在
            hover 出现」，压在白色素材上整块消失，触屏也没有 hover 可等。
            现在用「白底 + 深描边 + 白色外晕 + 投影」：
            - 白素材上：深描边给出形状，外晕让它在半白区域也分离；
            - 深素材上：白底与外晕给出形状。
            语义也对：空心 = 未选中，不再是「一块深灰方块」（那看起来像已勾）。 */}
        <label
          className={cn(
            'absolute left-1.5 top-1.5 grid size-[24px] cursor-pointer place-items-center rounded-md border transition',
            'focus-within:ring-2 focus-within:ring-primary/70',
            selected
              ? 'border-2 border-primary bg-primary text-white shadow-pick-on'
              : 'border-2 border-scrim/[0.55] bg-white/95 text-transparent shadow-pick-off hover:border-scrim/[0.72] hover:bg-white',
          )}
          aria-label={`选择 ${title}`}
        >
          <input
            type="checkbox"
            className="sr-only"
            checked={selected}
            onChange={() => onToggle(asset.id)}
          />
          <Check size={14} strokeWidth={3} />
        </label>

        {asset.visibility !== 'personal' && view !== 'trash' && (
          /* 文本卡右上角已有「文本」徽标，共享徽标往下让一格，避免两块叠在一起 */
          <span className={cn('absolute right-1.5 drop-shadow-sm', asset.kind === 'text' ? 'top-9' : 'top-1.5')}>
            <Chip tone={asset.visibility === 'team' ? 'primary' : 'ok'}>
              {asset.visibility === 'team' ? '团队' : '小组'}
            </Chip>
          </span>
        )}
      </div>

      <div className="flex min-h-0 flex-1 flex-col gap-0.5 p-2.5">
        <button
          type="button"
          onClick={() => onAction('open', asset)}
          className="line-clamp-2 text-left font-serif text-num leading-[1.25] text-ink hover:text-primary-deep"
          title={asset.name}
        >
          {title}
        </button>
        <p className="truncate text-body leading-4 text-ink-mute">{context.join(' · ')}</p>
        {/* 体积与时长是数据：等宽 + tabular，一列数字能竖着扫。 */}
        <p className="min-h-4 truncate font-mono text-xs tabular-nums text-ink-mute">
          {facts.join(' · ')}
        </p>

        {/* 标签排在体积下方：先看「是什么、多大」，再看「归在哪一档」。
            全部摊开、允许换行，不再用「两枚 +N」把后面的标签藏起来；卡片会
            因为标签多而变高，但网格里每张都以 `mt-auto` 把操作行压在底部，
            不会出现按钮参差。× 就地去掉、+ 就地添加，两者共用 PATCH tagIds。
            一个标签都没有时也要留着 +，否则「给第一条素材打标」没有入口。 */}
        {(tags.length > 0 || canRemoveTags) && (
          <div className="flex flex-wrap items-center gap-1 pt-0.5">
            {tags.map((tag) => (
              <span
                key={tag.id}
                className="inline-flex max-w-full items-center gap-0.5 rounded-pill border border-line-soft bg-panel-soft px-1.5 py-px text-xs leading-tight text-ink-soft"
              >
                <span className="max-w-[110px] truncate" title={tagLabel(tag)}>
                  {tagLabel(tag)}
                </span>
                {canRemoveTags && (
                  <button
                    type="button"
                    disabled={tagBusy}
                    onClick={() => onRemoveTag(asset, tag.id)}
                    aria-label={`移除标签 ${tagLabel(tag)}`}
                    title={`移除标签 ${tagLabel(tag)}`}
                    className="grid size-[14px] shrink-0 place-items-center rounded-full text-ink-mute transition-colors hover:bg-danger-soft hover:text-danger-deep focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/70 disabled:opacity-40"
                  >
                    <X size={10} strokeWidth={2.5} />
                  </button>
                )}
              </span>
            ))}
            {canRemoveTags && (
              <button
                type="button"
                disabled={tagBusy}
                onClick={() => onAddTag(asset)}
                aria-label={`给 ${title} 添加标签`}
                title="添加标签"
                className="inline-flex size-[19px] shrink-0 items-center justify-center rounded-pill border border-dashed border-primary/50 bg-primary-soft/40 text-primary-deep transition-colors hover:border-primary hover:bg-primary-soft hover:text-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/70 disabled:opacity-40"
              >
                <Plus size={11} strokeWidth={2.5} />
              </button>
            )}
          </div>
        )}

        {/* 主操作（入库 / 驳回 / 恢复）保留文字：那是这个入口里唯一的动作，图标
            猜不出来。次要动作改成图标，四个文字按钮并排会把 196px 的卡片撑成两行
            换行，网格看上去参差不齐。 */}
        <div className="mt-auto flex items-center gap-1 pt-1.5">
          {view === 'drafts' ? (
            <>
              <Button size="sm" variant="primary" onClick={() => onAction('approve', asset)}>
                入库
              </Button>
              <Button size="sm" variant="ghost" onClick={() => onAction('reject', asset)}>
                驳回
              </Button>
            </>
          ) : null}

          {view === 'trash' ? (
            <>
              <Button
                size="sm"
                variant="secondary"
                icon={<RotateCcw size={12} />}
                onClick={() => onAction('restore', asset)}
              >
                恢复
              </Button>
              <Button
                size="sm"
                variant="ghost"
                className="text-danger hover:text-danger-deep"
                icon={<Trash2 size={12} />}
                onClick={() => onAction('purge', asset)}
              >
                彻底删除
              </Button>
            </>
          ) : null}

          <div className="ml-auto flex items-center gap-0.5">
            {/* 共享 / 撤销共享：没有 `library:share` 就不出现。
                原来摆着按钮、旁边挂一句「共享与删除操作需要权限」——
                那句小字在替一个**点了必然 403 的按钮**发声。
                按权限藏按钮（与 `Can` 组件的约定一致）比说明更干净。 */}
            {canShare && view !== 'drafts' && view !== 'trash' && (offer === 'revoke' || offer === 'revoke-trash') && (
              <IconButton
                icon={<Undo2 size={13} />}
                label="取消共享"
                onClick={() => onAction('revoke', asset)}
              />
            )}

            {canShare && view !== 'drafts' && view !== 'trash' && offer !== 'revoke' && offer !== 'revoke-trash' && (
              <IconButton
                icon={<Share2 size={13} />}
                label={asset.visibility === 'personal' ? '共享到…' : '改共享'}
                onClick={() => onAction('share', asset)}
              />
            )}

            {view !== 'drafts' && view !== 'trash' && (offer === 'trash' || offer === 'revoke-trash') && (
              <IconButton
                icon={<Trash2 size={13} />}
                label={offer === 'revoke-trash' ? '取消共享并移入回收站' : '移入回收站'}
                className="text-danger/80 hover:bg-danger-soft hover:text-danger-deep"
                onClick={() => onAction('delete', asset)}
              />
            )}

            {view !== 'drafts' && view !== 'trash' && offer === 'force' && (
              <IconButton
                icon={<Trash2 size={13} />}
                label="强制移入回收站"
                className="text-danger/80 hover:bg-danger-soft hover:text-danger-deep"
                onClick={() => onAction('delete', asset)}
              />
            )}

            {/* 封装的编辑入口。名字与成员都可改 —— 建完只能删了重建太笨，
                而「点进详情再点一次」是两步去做一件一眼就能做的事。 */}
            {view !== 'drafts' &&
              view !== 'trash' &&
              asset.state === 'active' &&
              asset.kind === 'pack' &&
              canEditThisPack && (
                <IconButton
                  icon={<Pencil size={13} />}
                  label="编辑封装"
                  onClick={() => onAction('editPack', asset)}
                />
              )}

            {/* 封装自己**没有字节**（`/file` 会明确报「此资产没有原文件」），
                但它能进打包任务：后端把封装展开成成员再压 zip（`_collect`）。
                所以这里不是一个必然失败的按钮，而是「把这一套图打包下来」——
                也是成员不再单列之后，那几张图唯一的下载途径。 */}
            {view !== 'drafts' && view !== 'trash' && asset.state === 'active' && (
              <IconButton
                icon={<Download size={13} />}
                label={
                  asset.kind === 'pack'
                    ? `打包下载（成员共 ${asset.memberCount ?? 0} 张）`
                    : '下载原文件'
                }
                onClick={() => onAction('download', asset)}
              />
            )}
          </div>
        </div>
      </div>

      {asset.state === 'draft' && (
        <span className="absolute right-1.5 top-1.5">
          <Chip tone="warn">草稿</Chip>
        </span>
      )}
      {view === 'trash' && (
        <span className="absolute right-1.5 top-1.5">
          <Chip tone="danger">回收站</Chip>
        </span>
      )}
    </article>
  );
}

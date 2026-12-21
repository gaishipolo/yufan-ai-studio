import { useMemo } from 'react';
import type { MixcutOrderSegment, MixcutTagOut } from '@/shared/api/schema';
import { useMixcutPoolPreview } from '@app/entities/mixcut/api/mixcut.queries';
import { formatDuration } from '@/shared/lib/format';
import { Button, Chip, Modal, Notice } from '@/shared/ui';

export interface SegmentPoolPreviewProps {
  open: boolean;
  /** 段序号（1 起），只用于文案 */
  index: number;
  productId: string;
  segment: MixcutOrderSegment;
  tags: MixcutTagOut[];
  onClose: () => void;
}

/**
 * 段范围的结果预览（**只读**）：这一段圈完之后，究竟会用到哪几条素材。
 *
 * 为什么要有它：段落范围那一列只给一个数字（「N 条可选」），用户改完目录与标签
 * 只能靠猜这个数背后是什么。数据源与「补充 / 取消」选择器同源（都是后端解析的
 * 候选池），所以这里看到的名单与真正建单时的候选池一致 —— 前端不自己复刻一遍
 * 软边界规则。
 *
 * 这里只看不改：要增减素材，回到段行上的「补 · 取」。
 */
export function SegmentPoolPreview({
  open,
  index,
  productId,
  segment,
  tags,
  onClose,
}: SegmentPoolPreviewProps) {
  const preview = useMixcutPoolPreview(productId, segment, {
    enabled: open && !!productId,
  });
  const tagName = useMemo(
    () => new Map(tags.map((tag) => [tag.id, tag.name])),
    [tags],
  );

  const data = preview.data;
  const scopeAssets = data?.scopeAssets ?? [];
  const outsideAssets = data?.outsideAssets ?? [];
  const pooled = scopeAssets.filter((asset) => asset.inPool);
  const cancelled = scopeAssets.filter((asset) => !asset.inPool);
  const added = outsideAssets.filter((asset) => asset.inPool);
  const restOutside = outsideAssets.filter((asset) => !asset.inPool).length;
  const poolTotal = pooled.length + added.length;

  return (
    <Modal
      open={open}
      onClose={onClose}
      title={`第 ${index} 段 · 会用到的素材`}
      width={720}
    >
      <div className="flex max-h-[70vh] flex-col gap-3 p-4.5">
        {preview.isError ? (
          <Notice tone="error" title="读取候选池失败">
            先调整目录与标签后再试，或到段行上重新看一眼候选数。
          </Notice>
        ) : preview.isLoading ? (
          <p className="py-10 text-center text-xs text-ink-mute">正在读取候选池…</p>
        ) : (
          <>
            <p className="text-meta text-ink-mute">
              这一段会进池 {poolTotal} 条：范围内 {pooled.length} 条、补充进来{' '}
              {added.length} 条。
              {cancelled.length > 0
                ? `另有 ${cancelled.length} 条范围内素材被手动取消，不进池。`
                : ''}
            </p>
            {(data?.scopeTruncated || data?.outsideTruncated) && (
              <p className="text-meta text-ink-mute">
                候选太多，这里只列前几条；完整名单可在「补 · 取」里翻。
              </p>
            )}

            {poolTotal === 0 && cancelled.length === 0 ? (
              <p className="py-10 text-center text-xs text-ink-mute">
                这一段当前圈不到素材：放宽目录或标签，或手动补充几条。
              </p>
            ) : (
              <div className="min-h-32 flex-1 overflow-auto rounded-panel border border-line-soft">
                <ul className="divide-y divide-line-soft">
                  {[...pooled, ...added, ...cancelled].map((asset) => (
                    <li
                      key={asset.libraryAssetId}
                      className="flex flex-wrap items-center gap-2 px-3 py-2 text-xs"
                    >
                      <span className="min-w-0 flex-1">
                        <span className="block truncate text-ink" title={asset.name}>
                          {asset.name}
                        </span>
                        <span className="flex flex-wrap items-center gap-1 pt-0.5">
                          <span className="text-meta text-ink-mute">
                            {asset.durationSec
                              ? `时长 ${formatDuration(asset.durationSec)}`
                              : '时长未知'}
                          </span>
                          <span className="text-meta text-ink-mute">
                            {asset.folderName ? `目录：${asset.folderName}` : '未归档'}
                          </span>
                          {(asset.tagIds ?? []).slice(0, 3).map((id) => (
                            <Chip key={id}>{tagName.get(id) ?? id}</Chip>
                          ))}
                        </span>
                      </span>
                      {asset.inScope ? (
                        !asset.inPool ? (
                          <Chip tone="danger">已取消</Chip>
                        ) : null
                      ) : (
                        <Chip tone="brand">补充进来</Chip>
                      )}
                    </li>
                  ))}
                </ul>
              </div>
            )}

            {restOutside > 0 && (
              <p className="text-meta text-ink-mute">
                范围内之外还有 {restOutside} 条素材，可用段行上的「补 · 取」挑进来。
              </p>
            )}
          </>
        )}

        <div className="flex justify-end">
          <Button onClick={onClose}>关闭</Button>
        </div>
      </div>
    </Modal>
  );
}

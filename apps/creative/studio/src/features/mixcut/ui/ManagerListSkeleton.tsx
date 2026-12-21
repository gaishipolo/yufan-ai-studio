import { Skeleton } from '@/shared/ui';

/**
 * 管理弹窗（产品 / 目录 / 类别与标签）列表的读取占位。
 *
 * 三处共用一份：数据没到就先铺三行，而不是先小声说一句「还没有内容」再长回列表。
 * 行高按列表行的实际高度取，弹窗高度从骨架到数据不会明显跳一下。
 * `aria-busy` 区分「正在读」和「读完了是空的」——读屏和视觉都需要这条界线。
 */
export function ManagerListSkeleton({ label }: { label: string }) {
  return (
    <div aria-busy aria-label={label} className="flex min-h-[88px] flex-col gap-2 py-1.5">
      {[0, 1, 2].map((row) => (
        <Skeleton key={row} className="h-5 rounded" />
      ))}
    </div>
  );
}
import { useEffect, useMemo, useRef, useState } from 'react';
import type { MixcutAssetOut } from '@/shared/api/schema';

/**
 * 选材弹窗的选择状态：卡片按**引用 id** 选中，确认时仍交回**素材库原片 id**。
 *
 * 为什么分两层：剪辑素材的主键已经是引用 id（同一原片可以有多条引用），
 * 但第一阶段的框架 / 工单范围还按原片 id 圈料（`assetIds` / `scopeAssetIds`）。
 * 引用池化在后续工单里做，这一层就是那条兼容路径，到时候可以整体删掉。
 *
 * `pending` 存的是「已保存、但当前这一页还没加载到」的原片 id：用户翻页回来后
 * 它仍然算选中，不会因为没渲染过就被静默丢掉。
 *
 * 初始化只在**打开时**做一次：调用方常写 `value ?? []`，每次渲染都是新数组，
 * 把它放进 deps 会让用户刚点的卡片被立刻清空。
 */
export function useReferenceSelection(open: boolean, initialLibraryIds: string[]) {
  const [picked, setPicked] = useState<Map<string, string>>(new Map());
  const [pending, setPending] = useState<string[]>([]);
  const initialRef = useRef(initialLibraryIds);
  initialRef.current = initialLibraryIds;

  useEffect(() => {
    if (!open) return;
    setPicked(new Map());
    setPending([...new Set(initialRef.current.filter(Boolean))]);
  }, [open]);

  const pickedLibraries = useMemo(() => new Set(picked.values()), [picked]);

  // 选中状态按**原片**呈现：同一原片的另一条引用也显示选中，
  // 否则「已选 N 条」（按原片去重）和卡片勾选状态会对不上。
  const isPicked = (asset: MixcutAssetOut) =>
    pickedLibraries.has(asset.libraryAssetId) || pending.includes(asset.libraryAssetId);

  const toggle = (asset: MixcutAssetOut) => {
    const selected = isPicked(asset);
    setPicked((current) => {
      const next = new Map(current);
      if (selected) {
        for (const [referenceId, libraryAssetId] of next) {
          if (libraryAssetId === asset.libraryAssetId) next.delete(referenceId);
        }
        return next;
      }
      next.set(asset.id, asset.libraryAssetId);
      return next;
    });
    setPending((current) =>
      selected ? current.filter((id) => id !== asset.libraryAssetId) : current,
    );
  };

  const libraryAssetIds = useMemo(
    () => [...new Set([...pending, ...picked.values()])],
    [pending, picked],
  );

  return { isPicked, toggle, libraryAssetIds, count: libraryAssetIds.length };
}
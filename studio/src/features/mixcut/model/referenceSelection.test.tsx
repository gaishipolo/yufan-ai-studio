import { act, renderHook } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import type { MixcutAssetOut } from '@/shared/api/schema';
import { useReferenceSelection } from './referenceSelection';

/**
 * 选材弹窗的选择状态：卡片按**引用 id** 选中，确认时交回**素材库原片 id**。
 * 同一原片可能有多条引用，按原片去重是这里的核心语义。
 */
function asset(id: string, libraryAssetId: string): MixcutAssetOut {
  return {
    id,
    libraryAssetId,
    productId: '',
    folderId: '',
    name: id,
    kind: 'image',
    categoryId: 'cat_front',
    tagIds: [],
    valid: true,
    createdAt: '2026-12-01T00:00:00Z',
  };
}

describe('useReferenceSelection · 引用 id 选中、原片 id 交回', () => {
  it('打开时载入已保存的原片，当前页没渲染到也算选中', () => {
    const { result } = renderHook(() => useReferenceSelection(true, ['lib_saved', 'lib_saved']));

    expect(result.current.isPicked(asset('ref_x', 'lib_saved'))).toBe(true);
    expect(result.current.count).toBe(1);
    expect(result.current.libraryAssetIds).toEqual(['lib_saved']);
  });

  it('勾选一条引用后交回的是原片 id，不是引用 id', () => {
    const { result } = renderHook(() => useReferenceSelection(true, []));

    act(() => result.current.toggle(asset('ref_1', 'lib_1')));

    expect(result.current.isPicked(asset('ref_1', 'lib_1'))).toBe(true);
    expect(result.current.libraryAssetIds).toEqual(['lib_1']);
  });

  it('同一原片的另一条引用同步显示选中；取消任一条都按原片整体取消', () => {
    const { result } = renderHook(() => useReferenceSelection(true, []));

    act(() => result.current.toggle(asset('ref_1', 'lib_1')));
    expect(result.current.isPicked(asset('ref_2', 'lib_1'))).toBe(true);

    act(() => result.current.toggle(asset('ref_2', 'lib_1')));
    expect(result.current.isPicked(asset('ref_1', 'lib_1'))).toBe(false);
    expect(result.current.isPicked(asset('ref_2', 'lib_1'))).toBe(false);
    expect(result.current.count).toBe(0);
  });

  it('父组件每次渲染都传新数组字面量时，已勾选的选择不被打回', () => {
    // 回归守卫：依赖数组直接把 `initialLibraryIds` 放进 deps 会让每次渲染重跑 effect，
    // 用户点一张卡片就被静默清空。这里模拟调用方写 `value ?? []` 的写法。
    const { result, rerender } = renderHook(
      ({ saved }) => useReferenceSelection(true, saved ?? []),
      { initialProps: { saved: undefined as string[] | undefined } },
    );

    act(() => result.current.toggle(asset('ref_1', 'lib_1')));
    expect(result.current.count).toBe(1);

    rerender({ saved: undefined });

    expect(result.current.isPicked(asset('ref_1', 'lib_1'))).toBe(true);
    expect(result.current.libraryAssetIds).toEqual(['lib_1']);
  });
});
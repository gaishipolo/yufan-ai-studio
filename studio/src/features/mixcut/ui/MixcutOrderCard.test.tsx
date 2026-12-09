import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import type { MixcutOrderOut } from '@/shared/api/schema';
import { MixcutOrderCard } from './MixcutOrderCard';

/**
 * 卡片上的「生成中」统计必须与工单状态一致：草稿里的 cut 可能已经是 queued
 * （详情显示「排队中」），但工单还没提交，不能算「生成中」——否则卡片文案会和
 * 状态徽标、「生成中」筛选（按工单状态计数）互相矛盾。
 */
function orderOf(
  status: string,
  cutStatuses: string[],
): MixcutOrderOut {
  return {
    id: 'o1',
    title: '测试工单',
    ownerId: 'u1',
    reviewerId: '',
    frameworkId: '',
    productId: 'prod_1',
    status,
    cutCount: cutStatuses.length,
    config: { schemaVersion: 2, segments: [] },
    createdAt: '2026-12-09T00:00:00Z',
    cuts: cutStatuses.map((cutStatus, index) => ({
      id: `cut_${index + 1}`,
      index: index + 1,
      status: cutStatus,
    })),
  };
}

function renderCard(order: MixcutOrderOut) {
  return render(
    <MixcutOrderCard
      order={order}
      ownerLabel="我"
      reviewerLabel="—"
      onOpen={() => {}}
    />,
  );
}

describe('混剪工单卡片 · 统计口径', () => {
  it('草稿的 queued cut 不算「生成中」，与状态徽标/筛选一致', () => {
    renderCard(orderOf('draft', ['queued']));

    const stats = screen.getByText(/已通过 0 条/);
    expect(stats.textContent).not.toContain('生成中');
  });

  it('生成中的工单仍显示排队/渲染条数', () => {
    renderCard(orderOf('rendering', ['rendering', 'queued']));

    const stats = screen.getByText(/已通过 0 条/);
    expect(stats.textContent).toContain('生成中 2');
  });
});
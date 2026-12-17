import { render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import type { MixcutOrderSummaryOut } from '@/shared/api/schema';
import { MixcutOrderCard } from './MixcutOrderCard';
import { MixcutOrderCardSkeleton } from './MixcutOrderCardSkeleton';

// 单测里直接把受保护地址当普通 src，验证卡片确实拿到了封面图。
vi.mock('@/shared/lib/useProtectedCoverUrl', () => ({
  useProtectedCoverUrl: (src?: string | null) => src ?? undefined,
}));

/**
 * 卡片只渲染后端 summary 的 phase/计数：不在前端重新数 cuts。
 * 队列/渲染的数量与徽标必须同源（phase 由后端派生）。
 */
function summaryOf(
  overrides: Partial<MixcutOrderSummaryOut> = {},
): MixcutOrderSummaryOut {
  return {
    id: 'o1',
    title: '测试工单',
    ownerId: 'u1',
    ownerName: '甲',
    reviewerId: 'u2',
    reviewerName: '乙',
    status: 'rendering',
    phase: 'rendering',
    cutCount: 2,
    renderingCount: 1,
    queuedCount: 1,
    createdAt: '2026-12-09T00:00:00Z',
    ...overrides,
  };
}

function renderCard(order: MixcutOrderSummaryOut) {
  return render(
    <MixcutOrderCard
      order={order}
      ownerLabel="我"
      reviewerLabel="未指派"
      onOpen={() => {}}
    />,
  );
}

describe('混剪工单卡片 · 封面', () => {
  it('带 coverUrls 时显示真实缩略图，缺省格保留渐变占位', () => {
    const { container } = renderCard(
      summaryOf({
        coverUrls: [
          '/api/v1/mixcut/assets/ref1/thumbnail',
          '/api/v1/mixcut/assets/ref2/thumbnail',
        ],
      }),
    );
    const imgs = Array.from(container.querySelectorAll('img'));
    expect(imgs.map((img) => img.getAttribute('src'))).toEqual([
      '/api/v1/mixcut/assets/ref1/thumbnail',
      '/api/v1/mixcut/assets/ref2/thumbnail',
    ]);
    // 三格封面条始终保留占位；没图的第三格不渲染 img。
    expect(container.querySelectorAll('.grid-cols-3 > div').length).toBe(3);
  });

  it('没有 coverUrls 时三格都是渐变占位（不渲染 img）', () => {
    const { container } = renderCard(summaryOf());
    expect(container.querySelectorAll('img')).toHaveLength(0);
    expect(container.querySelectorAll('.grid-cols-3 > div').length).toBe(3);
  });
});

describe('混剪工单卡片 · phase 与计数', () => {
  it('徽标使用 phase 文案（排队/渲染/驳回等），不再用底层 status', () => {
    const { rerender } = renderCard(summaryOf({ phase: 'queued', status: 'rendering' }));
    expect(screen.getByText('排队')).toBeInTheDocument();

    rerender(
      <MixcutOrderCard
        order={summaryOf({ phase: 'rejected', status: 'discarded', rejectedCount: 1 })}
        ownerLabel="我"
        reviewerLabel="未指派"
        onOpen={() => {}}
      />,
    );
    expect(screen.getByText('驳回')).toBeInTheDocument();
  });

  it('生成中 = queued + rendering 计数之和；已通过/待审/淘汰取后端计数', () => {
    renderCard(
      summaryOf({
        approvedCount: 2,
        pendingCount: 1,
        rejectedCount: 3,
        renderingCount: 2,
        queuedCount: 1,
      }),
    );

    const stats = screen.getByText(/已通过 2 条/);
    expect(stats.textContent).toContain('生成中 3');
    expect(stats.textContent).toContain('待审 1');
    expect(stats.textContent).toContain('淘汰 3');
  });

  it('失败 phase 使用 danger 徽标并保留错误文案', () => {
    renderCard(
      summaryOf({ phase: 'failed', status: 'failed', error: 'ffmpeg 退出码 1' }),
    );

    expect(screen.getByText('失败')).toBeInTheDocument();
    expect(screen.getByText('ffmpeg 退出码 1')).toBeInTheDocument();
  });
});


describe('混剪工单卡片 · 骨架与真实卡片同高', () => {
  it('真实卡片最小高度 224px，审片骨架 224px（无操作条）', () => {
    const { container } = renderCard(summaryOf());
    expect(container.firstElementChild).toHaveClass('min-h-[224px]');

    render(<MixcutOrderCardSkeleton />);
    const skeleton = screen.getByTestId('mixcut-order-card-skeleton');
    expect(skeleton).toHaveClass('min-h-[224px]');
    expect(
      screen.queryByTestId('mixcut-order-card-skeleton-actions'),
    ).not.toBeInTheDocument();
  });

  it('任务中心骨架带 35px 操作条 footer（224+35=259，对齐真实操作条卡片）', () => {
    const view = render(<MixcutOrderCardSkeleton withActions />);

    expect(screen.getByTestId('mixcut-order-card-skeleton')).toHaveClass(
      'min-h-[259px]',
    );
    expect(
      screen.getByTestId('mixcut-order-card-skeleton-actions'),
    ).toHaveClass('h-[35px]');

    view.rerender(<MixcutOrderCardSkeleton />);
    expect(
      screen.queryByTestId('mixcut-order-card-skeleton-actions'),
    ).not.toBeInTheDocument();
  });
});


describe('混剪工单卡片 · 任务中心统一 259 的 footer', () => {
  it('无操作卡用真实元数据 footer 补足 259（不是空白占位）', () => {
    const { container } = render(
      <MixcutOrderCard
        order={summaryOf({ phase: 'draft', status: 'draft', createdAt: '2026-12-09T00:00:00Z' })}
        ownerLabel="我"
        reviewerLabel="未指派"
        meta="创建于 2026-12-09 08:00"
        onOpen={() => {}}
      />,
    );

    expect(container.firstElementChild).toHaveClass('h-[259px]');
    expect(screen.getByText('创建于 2026-12-09 08:00')).toBeInTheDocument();
  });

  it('有操作时操作条优先，元数据不重复显示', () => {
    render(
      <MixcutOrderCard
        order={summaryOf()}
        ownerLabel="我"
        reviewerLabel="未指派"
        meta="创建于 2026-12-09 08:00"
        actions={<button type="button">去审片</button>}
        onOpen={() => {}}
      />,
    );

    expect(screen.getByRole('button', { name: '去审片' })).toBeInTheDocument();
    expect(screen.queryByText(/创建于/)).not.toBeInTheDocument();
  });
});

describe('混剪工单卡片 · 长内容限行（任务中心固定 259）', () => {
  it('长标题/长错误保持 259，单行省略并用 title 提示全文', () => {
    const title = '这是一个非常长的工单标题'.repeat(8);
    const error = 'ffmpeg 渲染失败：输入流参数不合法'.repeat(12);
    const { container } = render(
      <MixcutOrderCard
        order={summaryOf({ title, error, phase: 'failed', status: 'failed' })}
        ownerLabel="我"
        reviewerLabel="未指派"
        meta="提交于 2026-12-09 08:00"
        onOpen={() => {}}
      />,
    );

    // 固定高度：长文案不许把卡片撑过 259
    expect(container.firstElementChild).toHaveClass('h-[259px]');

    const heading = screen.getByRole('heading', { name: title });
    expect(heading).toHaveClass('truncate');
    expect(heading).toHaveAttribute('title', title);

    const errorLine = screen.getByText(error);
    expect(errorLine).toHaveClass('truncate');
    expect(errorLine).toHaveAttribute('title', error);
  });
});

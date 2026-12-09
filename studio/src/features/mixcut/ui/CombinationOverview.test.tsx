import { fireEvent, render, screen, within } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import type { MixcutCutOut } from '@/shared/api/schema';
import { CombinationOverview } from './CombinationOverview';

const CATEGORY = new Map([
  ['cat_front', '前段'],
  ['cat_back', '后段'],
]);

function cutOf(
  index: number,
  overrides: Partial<MixcutCutOut> = {},
): MixcutCutOut {
  return {
    id: `cut_${index}`,
    index,
    status: 'approved',
    picks: [
      {
        segmentKey: 's_1',
        categoryId: 'cat_front',
        assetId: 'lib_1',
        name: `素材A${index}`,
        durationSec: 3,
      },
      {
        segmentKey: 's_2',
        categoryId: 'cat_back',
        assetId: 'lib_2',
        name: `素材B${index}`,
        durationSec: 2.5,
        startSec: 4.2,
        clipDurationSec: 2.5,
      },
    ],
    render: null,
    ...overrides,
  };
}

function renderOverview(cuts: MixcutCutOut[]) {
  return render(<CombinationOverview cuts={cuts} categoryName={CATEGORY} />);
}

describe('组合总览 · 内容', () => {
  it('每条显示段顺序/类别/素材名/时长/状态与总时长', () => {
    renderOverview([cutOf(0)]);

    const overview = screen.getByRole('region', { name: '组合总览' });
    expect(within(overview).getByText('第 1 条')).toBeInTheDocument();
    expect(within(overview).getByText('已通过')).toBeInTheDocument();
    expect(within(overview).getByText('前段')).toBeInTheDocument();
    expect(within(overview).getByText(/素材A0/)).toBeInTheDocument();
    expect(within(overview).getByText(/3s/)).toBeInTheDocument();
    expect(within(overview).getByText(/入点 4.2s/)).toBeInTheDocument();
    expect(within(overview).getByText(/片段 2.5s/)).toBeInTheDocument();
    // 总时长 = 3 + 2.5
    expect(within(overview).getByText(/总时长 5.5s/)).toBeInTheDocument();
  });

  it('有渲染时长时优先显示渲染时长', () => {
    renderOverview([
      cutOf(0, {
        render: {
          id: 'r1',
          attempt: 1,
          status: 'succeeded',
          progress: 100,
          durationSec: 12.5,
          error: '',
        },
      }),
    ]);

    expect(screen.getByText(/总时长 12.5s/)).toBeInTheDocument();
  });

  it('没有选材记录时给空态', () => {
    renderOverview([cutOf(0, { picks: [] })]);

    expect(screen.getByText('还没有选材记录')).toBeInTheDocument();
  });
});

describe('组合总览 · 折叠与展开', () => {
  const many = Array.from({ length: 8 }, (_, index) => cutOf(index));

  it('默认只显示前 6 条，展开后全部可见并可收起', () => {
    renderOverview(many);

    expect(screen.getByText('第 6 条')).toBeInTheDocument();
    expect(screen.queryByText('第 7 条')).not.toBeInTheDocument();

    const toggle = screen.getByRole('button', { name: /展开全部（8 条）/ });
    expect(toggle).toHaveAttribute('aria-expanded', 'false');
    fireEvent.click(toggle);

    expect(toggle).toHaveAttribute('aria-expanded', 'true');
    expect(screen.getByText('第 8 条')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: '收起' }));
    expect(screen.queryByText('第 7 条')).not.toBeInTheDocument();
  });

  it('展开后的列表可滚动且可键盘聚焦', () => {
    renderOverview(many);
    fireEvent.click(screen.getByRole('button', { name: /展开全部/ }));

    const list = screen.getByRole('list', { name: '成片组合列表' });
    expect(list.className).toContain('max-h-[60vh]');
    expect(list.className).toContain('overflow-auto');
    expect(list).toHaveAttribute('tabindex', '0');
  });

  it('50 条展开不崩溃，全部条目可见', () => {
    renderOverview(Array.from({ length: 50 }, (_, index) => cutOf(index)));
    fireEvent.click(screen.getByRole('button', { name: /展开全部/ }));

    expect(screen.getByText('第 50 条')).toBeInTheDocument();
    expect(screen.getAllByText(/^第 \d+ 条$/)).toHaveLength(50);
  });
});

describe('组合总览 · 只读', () => {
  it('不渲染任何审核/播放/重试操作，只有展开/收起', () => {
    renderOverview(Array.from({ length: 8 }, (_, index) => cutOf(index)));

    expect(screen.getAllByRole('button')).toHaveLength(1);
    expect(screen.queryByRole('button', { name: /通过|驳回|重试|查看成片/ })).toBeNull();
  });
});
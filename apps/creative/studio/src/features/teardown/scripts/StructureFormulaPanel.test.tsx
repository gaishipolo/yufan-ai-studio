import { fireEvent, render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { ScriptFormulaListOut } from '@/shared/api/schema';
import StructureFormulaPanel from './StructureFormulaPanel';

const spies = vi.hoisted(() => ({
  sort: '',
  data: null as ScriptFormulaListOut | null,
  onApply: vi.fn(),
}));

vi.mock('@app/entities/teardown/api/teardown.queries', () => ({
  useScriptReferenceFormulas: (sort: string) => {
    spies.sort = sort;
    return { data: spies.data, isLoading: false };
  },
}));

beforeEach(() => {
  spies.sort = '';
  spies.onApply.mockReset();
  spies.data = {
    items: [
      {
        formula: '痛点共情 → 卖点强化',
        segments: [
          { label: '痛点共情', stage: 'opening', avgDurationSec: 4, avgShotCount: 1 },
          { label: '卖点强化', stage: 'middle', avgDurationSec: 6, avgShotCount: 2 },
        ],
        videoCount: 3,
        matchedCount: 3,
        cost: 1500,
        rate3s: 40,
        passed: 1,
        passBase: 2,
        verified: true,
      },
    ],
    total: 1,
    sort: 'cost',
    startDate: '2026-12-01',
    endDate: '2026-12-30',
  };
});

describe('结构公式面板', () => {
  it('展示公式与效果，切排序会重新请求，套用骨架回调整条公式', () => {
    render(<StructureFormulaPanel onApply={spies.onApply} />);
    expect(screen.getByText('痛点共情 → 卖点强化')).toBeInTheDocument();
    expect(screen.getByText('池内 3 条')).toBeInTheDocument();
    expect(screen.getByText('消耗 ¥1,500')).toBeInTheDocument();
    expect(screen.getByText('3s 40.0%')).toBeInTheDocument();
    expect(screen.getByText('达标 1/2')).toBeInTheDocument();
    expect(screen.getByText('已验证')).toBeInTheDocument();
    expect(spies.sort).toBe('cost');
    fireEvent.change(screen.getByLabelText('公式排序'), { target: { value: 'rate3s' } });
    expect(spies.sort).toBe('rate3s');
    fireEvent.click(screen.getByRole('button', { name: '套用骨架' }));
    expect(spies.onApply).toHaveBeenCalledWith(
      expect.objectContaining({ formula: '痛点共情 → 卖点强化' }),
    );
  });

  it('没有公式时给出空态', () => {
    spies.data = { items: [], total: 0, sort: 'cost', startDate: '', endDate: '' };
    render(<StructureFormulaPanel onApply={spies.onApply} />);
    expect(screen.getByText('还没有结构公式')).toBeInTheDocument();
  });
});

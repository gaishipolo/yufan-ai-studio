import { fireEvent, render, screen } from '@testing-library/react';
import type { ReactNode } from 'react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { OpeningLabOut } from '@/shared/api/schema';
import OpeningLabPage from './OpeningLabPage';

const spies = vi.hoisted(() => ({
  params: null as Record<string, unknown> | null,
  data: null as OpeningLabOut | null,
  navigate: vi.fn(),
}));

vi.mock('react-router-dom', () => ({ useNavigate: () => spies.navigate }));
vi.mock('@app/features/teardown/ui/TeardownShell', () => ({
  TeardownShell: ({ children }: { children?: ReactNode }) => <>{children}</>,
}));
vi.mock('@app/entities/teardown/api/teardown.queries', () => ({
  useOpeningLab: (params: Record<string, unknown>) => {
    spies.params = params;
    return {
      data: spies.data,
      isLoading: false,
      isError: false,
      error: null,
      refetch: vi.fn(),
    };
  },
}));

function sample(): OpeningLabOut {
  return {
    startDate: '2026-12-01',
    endDate: '2026-12-30',
    minCost: 500,
    poolN: 19,
    poolCost: 18800,
    conclusions: [
      {
        term: '悬念',
        metric: 'rate_3s',
        metricName: '前 3 秒播放率',
        n: 8,
        cost: 9000,
        value: 0.6,
        base: 0.531579,
        lift: 1.21,
        ciLow: 1.05,
        ciHigh: 1.42,
        formula:
          '前 3 秒播放率：组内加权 60.0% ÷ 池内加权 53.2% = lift 1.21；95% 置信区间 1.05–1.42（成片级 bootstrap 1000 次，seed 20261230）；样本 8 条、合计消耗 9000 元；池内门槛 消耗 ≥ 500 元',
        samples: [
          {
            itemId: 'i-1',
            reportId: 'r-1',
            title: '悬念样本视频',
            firstSentence: '喂完奶胸型回不去？',
            firstSegment: '痛点共情',
            shotImageUrl: 'http://img/1.jpg',
            cost: 2000,
          },
        ],
      },
    ],
  };
}

beforeEach(() => {
  spies.params = null;
  spies.navigate.mockReset();
  spies.data = sample();
});

describe('开头实验室', () => {
  it('展示显著结论、计算式与首句/首镜样本，点样本跳原报告', () => {
    render(<OpeningLabPage />);
    expect(screen.getByText('悬念')).toBeInTheDocument();
    expect(screen.getByText(/前 3 秒播放率，比样本平均高 21\.0%/)).toBeInTheDocument();
    expect(screen.getByText('lift 1.21')).toBeInTheDocument();
    expect(screen.getByText('95% 置信区间 1.05–1.42')).toBeInTheDocument();
    expect(screen.getByText('计算口径')).toBeInTheDocument();
    expect(screen.getByText('样本 8 条 · 消耗 ¥9,000')).toBeInTheDocument();
    expect(screen.getByText(/组内加权 60.0%/)).toBeInTheDocument();
    expect(screen.getByText('喂完奶胸型回不去？')).toBeInTheDocument();
    expect(screen.getByText('痛点共情 · 消耗 ¥2,000')).toBeInTheDocument();
    expect(screen.getByText(/池内 19 条/)).toBeInTheDocument();
    expect(document.querySelector('img')?.getAttribute('src')).toBe('http://img/1.jpg');
    fireEvent.click(screen.getByRole('button', { name: '悬念样本视频' }));
    expect(spies.navigate).toHaveBeenCalledWith('/teardown/items/i-1?report=r-1');
    expect(spies.params).toMatchObject({
      startDate: expect.any(String),
      endDate: expect.any(String),
    });
  });

  it('改日期会重新请求，返回按钮跳回脚本库', () => {
    render(<OpeningLabPage />);
    fireEvent.change(screen.getByLabelText('开始日期'), { target: { value: '2026-12-05' } });
    expect(spies.params?.startDate).toBe('2026-12-05');
    fireEvent.click(screen.getByRole('button', { name: '返回脚本库' }));
    expect(spies.navigate).toHaveBeenCalledWith('/teardown/scripts');
  });

  it('没有显著结论时明确说明', () => {
    spies.data = { ...sample(), conclusions: [] };
    render(<OpeningLabPage />);
    expect(screen.getByText('当前区间没有显著的开头手法')).toBeInTheDocument();
  });
});

import { fireEvent, render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { ScriptComparisonOut } from '@/shared/api/schema';
import OpeningComparisonPanel from './OpeningComparisonPanel';

const spies = vi.hoisted(() => ({
  data: null as ScriptComparisonOut | null,
  navigate: vi.fn(),
}));

vi.mock('react-router-dom', () => ({ useNavigate: () => spies.navigate }));
vi.mock('@app/entities/teardown/api/teardown.queries', () => ({
  useScriptComparison: () => ({ data: spies.data, isLoading: false }),
}));

function sample(): ScriptComparisonOut {
  return {
    status: 'ok',
    mineText: '我的开头句？',
    mineSegment: '痛点共情',
    mineRate3s: 42,
    mineMatched: true,
    winner: {
      reportId: 'r-w',
      itemId: 'i-w',
      itemTitle: '赢家视频',
      text: '你是不是也有这个烦恼？',
      segmentLabel: '痛点共情',
      cost: 2000,
      rate3s: 60,
    },
    diff3s: -18,
    startDate: '2026-12-01',
    endDate: '2026-12-30',
  };
}

function renderPanel() {
  return render(
    <OpeningComparisonPanel
      scriptId="s-1"
      startDate="2026-12-01"
      endDate="2026-12-30"
    />,
  );
}

beforeEach(() => {
  spies.navigate.mockReset();
  spies.data = sample();
});

describe('同结构对照', () => {
  it('并排显示开头、播放率与差值，点赢家标题跳原报告', () => {
    renderPanel();
    expect(screen.getByText('我的开头句？')).toBeInTheDocument();
    expect(screen.getByText('你是不是也有这个烦恼？')).toBeInTheDocument();
    expect(screen.getByText('3s 播放率 42.0%')).toBeInTheDocument();
    expect(screen.getByText('3s 播放率 60.0%')).toBeInTheDocument();
    expect(screen.getByText('消耗 ¥2,000')).toBeInTheDocument();
    expect(screen.getByText(/前 3 秒播放率 -18.0 个百分点/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: '赢家视频' }));
    expect(spies.navigate).toHaveBeenCalledWith('/teardown/items/i-w?report=r-w');
  });

  it('未关联成片时只并排开头，不给差值', () => {
    spies.data = { ...sample(), mineRate3s: null, mineMatched: false, diff3s: null };
    renderPanel();
    expect(screen.getByText('我的开头句？')).toBeInTheDocument();
    expect(screen.getByText('3s 播放率 —')).toBeInTheDocument();
    expect(screen.getByText('未关联成片，暂无比对数据')).toBeInTheDocument();
    expect(screen.queryByText(/个百分点/)).not.toBeInTheDocument();
  });

  it('没有同结构样本时明确说明', () => {
    spies.data = { status: 'no_sample', mineText: '我的开头句？', startDate: 'a', endDate: 'b' };
    renderPanel();
    expect(screen.getByText('没有同结构对照样本')).toBeInTheDocument();
    expect(screen.queryByText('同结构赢家')).not.toBeInTheDocument();
  });

  it('脚本没选段落时提示先选段落', () => {
    spies.data = { status: 'no_structure', startDate: 'a', endDate: 'b' };
    renderPanel();
    expect(screen.getByText('先给分镜选段落，才有同结构对照')).toBeInTheDocument();
  });
});

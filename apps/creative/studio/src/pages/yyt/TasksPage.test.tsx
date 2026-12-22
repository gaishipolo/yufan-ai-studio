import { fireEvent, render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { YytTaskReport, YytTaskState } from '@app/entities/yyt/model/types';
import TasksPage from './TasksPage';

const spies = vi.hoisted(() => ({
  report: { current: null as YytTaskReport | null },
  states: { current: [] as YytTaskState[] },
  reportParams: { current: null as { reqType: number; type: number; dateType: number } | null },
  statesParams: { current: '' },
  statesEnabled: { current: false },
}));

vi.mock('@app/entities/yyt/api/yyt.queries', () => ({
  useYytTaskReport: (params: { reqType: number; type: number; dateType: number }) => {
    spies.reportParams.current = params;
    return {
      data: spies.report.current,
      isPending: false,
      isError: false,
      error: null,
      refetch: vi.fn(),
    };
  },
  useYytTaskStates: (params: { dimensionId: string }, enabled: boolean) => {
    spies.statesParams.current = params.dimensionId;
    spies.statesEnabled.current = enabled;
    return {
      data: { items: spies.states.current },
      isPending: false,
      isError: false,
      error: null,
      refetch: vi.fn(),
    };
  },
}));

const REPORT: YytTaskReport = {
  reqType: 1,
  type: 1,
  dateType: 1,
  startDate: '2026-01-01',
  endDate: '2026-03-31',
  totals: {
    taskNum: 1,
    orderNum: 9,
    outNum: 0,
    pendingNum: 1,
    finishNum: 0,
    dimensionCount: 2,
  },
  rows: [
    { id: '67', name: '管理组', taskNum: 1, orderNum: 9, outNum: 0, pendingNum: 1, finishNum: 0 },
    { id: '58', name: '雨范团队', taskNum: 0, orderNum: 0, outNum: 0, pendingNum: 0, finishNum: 0 },
  ],
  trend: [{ date: '2026-03-26', taskNum: 1, orderNum: 9, outNum: 0, pendingNum: 1, finishNum: 0 }],
  hasData: true,
};

describe('TasksPage', () => {
  beforeEach(() => {
    spies.report.current = REPORT;
    spies.states.current = [
      { stateTitle: '待审核', videoNum: 4, percentage: 40, backgroundColor: null, fontColor: null },
      { stateTitle: '已通过', videoNum: 6, percentage: 60, backgroundColor: null, fontColor: null },
    ];
    spies.reportParams.current = null;
    spies.statesParams.current = '';
    spies.statesEnabled.current = false;
  });

  it('展示汇总卡片、趋势与维度明细，默认选中首个有任务的维度', () => {
    render(<TasksPage />);
    expect(screen.getByRole('heading', { name: '任务与审核' })).toBeInTheDocument();
    expect(screen.getAllByText('任务数').length).toBeGreaterThanOrEqual(2);
    expect(screen.getAllByText('已达标').length).toBeGreaterThanOrEqual(2);
    expect(screen.getAllByText('9').length).toBeGreaterThan(0);
    expect(screen.getByText('每日任务数')).toBeInTheDocument();
    expect(screen.getByText('每日出片数')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '管理组' })).toHaveAttribute('aria-pressed', 'true');
    expect(spies.statesParams.current).toBe('67');
    expect(spies.statesEnabled.current).toBe(true);
    expect(screen.getByText('审核状态分布')).toBeInTheDocument();
    expect(screen.getByText('待审核')).toBeInTheDocument();
    expect(screen.getByText('4 条 · 40%')).toBeInTheDocument();
  });

  it('点击其他维度行后切换审核状态的查询对象', () => {
    render(<TasksPage />);
    fireEvent.click(screen.getByRole('button', { name: '雨范团队' }));
    expect(spies.statesParams.current).toBe('58');
    expect(screen.getByRole('button', { name: '雨范团队' })).toHaveAttribute('aria-pressed', 'true');
  });

  it('切换日期区间后选中项重置为首个有任务的维度', () => {
    render(<TasksPage />);
    fireEvent.click(screen.getByRole('button', { name: '雨范团队' }));
    expect(spies.statesParams.current).toBe('58');
    fireEvent.change(screen.getByLabelText('开始日期'), { target: { value: '2026-01-02' } });
    expect(spies.statesParams.current).toBe('67');
    expect(screen.getByRole('button', { name: '管理组' })).toHaveAttribute('aria-pressed', 'true');
  });

  it('切换视角后查询参数随之变化', () => {
    render(<TasksPage />);
    fireEvent.click(screen.getByRole('radio', { name: '被指派的任务' }));
    expect(spies.reportParams.current?.reqType).toBe(2);
  });

  it('无任务数据时给出明确提示', () => {
    spies.report.current = {
      ...REPORT,
      totals: { taskNum: 0, orderNum: 0, outNum: 0, pendingNum: 0, finishNum: 0, dimensionCount: 1 },
      rows: [{ id: '58', name: '雨范团队', taskNum: 0, orderNum: 0, outNum: 0, pendingNum: 0, finishNum: 0 }],
      trend: [{ date: '2026-12-20', taskNum: 0, orderNum: 0, outNum: 0, pendingNum: 0, finishNum: 0 }],
      hasData: false,
    };
    spies.states.current = [];
    render(<TasksPage />);
    expect(screen.getByText(/暂无任务数据/)).toBeInTheDocument();
    expect(screen.getByText('该维度下暂无视频审核状态数据。')).toBeInTheDocument();
  });
});

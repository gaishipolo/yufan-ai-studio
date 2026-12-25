import type { ReactNode } from 'react';
import { fireEvent, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { resetMockStore } from '@app/entities/teardown/model/mockStore';
import type { TeardownJobList } from '@app/entities/teardown/model/types';
import JobsPage from './JobsPage';

const spies = vi.hoisted(() => ({
  data: { current: null as TeardownJobList | null },
}));

vi.mock('@app/entities/teardown/api/teardown.queries', async () => {
  const m = await import('@app/entities/teardown/model/mockStore');
  return {
    useJobs: () => ({
      data: spies.data.current,
      isLoading: false,
      isError: false,
      error: null,
      refetch: vi.fn(),
    }),
    useTaskBatches: (q = '') => ({
      data: m.listTaskBatches(q),
      isLoading: false,
      isError: false,
      error: null,
      refetch: vi.fn(),
    }),
    useTaskBatch: (id?: string, state = '', q = '') => {
      let data: unknown;
      try {
        data = id ? m.getTaskBatch(id, state, q) : undefined;
      } catch {
        data = undefined;
      }
      return { data, isLoading: false, isError: false, error: null, refetch: vi.fn() };
    },
    useProducts: () => ({ data: m.listProducts() }),
    useTemplates: () => ({ data: m.listTemplates() }),
  };
});

vi.mock('@app/features/teardown/ui/TeardownShell', () => ({
  TeardownShell: ({ children }: { children: ReactNode }) => <>{children}</>,
}));

const JOBS: TeardownJobList = {
  items: [
    {
      id: 'dl-1',
      itemId: 'it-1',
      kind: 'download',
      batchId: 'b1',
      videoId: '700555',
      title: '下载中的视频',
      status: 'running',
      stage: 'download',
      progressPct: 50,
      shotsDone: 0,
      shotsTotal: 0,
      errorMessage: '',
      createdAt: '2026-12-24T10:00:00Z',
      updatedAt: '2026-12-24T10:01:00Z',
      finishedAt: null,
    },
    {
      id: 'rep-1',
      itemId: 'it-2',
      kind: 'analyze',
      title: '拆解中的视频',
      status: 'running',
      stage: 'visual',
      progressPct: 40,
      shotsDone: 2,
      shotsTotal: 5,
      errorMessage: '',
      createdAt: '2026-12-24T10:00:00Z',
      updatedAt: '2026-12-24T10:02:00Z',
      finishedAt: null,
    },
    {
      id: 'rep-2',
      itemId: 'it-3',
      kind: 'analyze',
      title: '拆解失败的视频',
      status: 'failed',
      stage: 'visual',
      progressPct: 20,
      shotsDone: 1,
      shotsTotal: 5,
      errorMessage: '模型超时',
      createdAt: '2026-12-24T10:00:00Z',
      updatedAt: '2026-12-24T10:03:00Z',
      finishedAt: null,
    },
    {
      id: 'dl-2',
      itemId: '',
      kind: 'download',
      batchId: 'b2',
      videoId: '700556',
      title: '排队下载的视频',
      status: 'queued',
      stage: 'download',
      progressPct: 0,
      shotsDone: 0,
      shotsTotal: 0,
      errorMessage: '',
      createdAt: '2026-12-24T10:00:00Z',
      updatedAt: '2026-12-24T10:04:00Z',
      finishedAt: null,
    },
  ],
  counts: { queued: 1, running: 2, failed: 1 },
};

function renderPage() {
  return render(
    <MemoryRouter>
      <JobsPage />
    </MemoryRouter>,
  );
}

function openJobsTab() {
  fireEvent.click(screen.getByRole('button', { name: '报告任务' }));
}

describe('任务进度页', () => {
  beforeEach(() => {
    spies.data.current = JOBS;
    resetMockStore();
  });

  it('默认进入拆解批次：左侧批次列表，右侧概要 / 分态计数 / 逐条进度', () => {
    renderPage();
    expect(screen.getByRole('heading', { name: '任务进度' })).toBeInTheDocument();
    const tab = screen.getByRole('button', { name: '拆解批次' });
    expect(tab).toHaveAttribute('aria-pressed', 'true');
    // 左侧两个批次，默认选中第一个
    expect(screen.getAllByText('12月投放素材.xlsx').length).toBeGreaterThan(0);
    expect(screen.getAllByText('11月投放复盘.xlsx').length).toBeGreaterThan(0);
    // 概要与分态
    expect(screen.getByText('户外照明·天火')).toBeInTheDocument();
    expect(screen.getByText('2026-12-01 ~ 2026-12-07')).toBeInTheDocument();
    expect(screen.getByText('按商品/公司默认')).toBeInTheDocument();
    expect(screen.getByText('2/6 · 33%')).toBeInTheDocument();
    expect(screen.getByText(/有 1 条失败 \/ 异常/)).toBeInTheDocument();
    // 逐条进度
    expect(screen.getByText('等待插件领取的投放视频')).toBeInTheDocument();
    expect(screen.getByText('下载校验中的投放视频')).toBeInTheDocument();
    expect(screen.getByText(/取址失败：素材链接无效/)).toBeInTheDocument();
    expect(screen.getByText('投放数据 第 2 行')).toBeInTheDocument();
    expect(screen.getAllByRole('button', { name: '查看报告' }).length).toBeGreaterThan(0);
  });

  it('条目状态筛选与关键字搜索只显示匹配条目，汇总总数不变', () => {
    renderPage();
    fireEvent.change(screen.getByLabelText('按批次条目状态筛选'), { target: { value: 'failed' } });
    expect(screen.getByText('取址失败的投放视频')).toBeInTheDocument();
    expect(screen.queryByText('等待插件领取的投放视频')).toBeNull();
    expect(screen.getByText('当前显示 1 条 / 共 6 条')).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText('按批次条目状态筛选'), { target: { value: '' } });
    fireEvent.change(screen.getByLabelText('搜索批次条目'), { target: { value: '下载' } });
    expect(screen.getByText('下载校验中的投放视频')).toBeInTheDocument();
    expect(screen.queryByText('等待插件领取的投放视频')).toBeNull();
    expect(screen.getByText('当前显示 1 条 / 共 6 条')).toBeInTheDocument();
  });

  it('搜索批次后自动切到匹配批次并显示对应规则与完成率', () => {
    renderPage();
    fireEvent.change(screen.getByLabelText('搜索批次'), { target: { value: '复盘' } });
    expect(screen.getAllByText('11月投放复盘.xlsx').length).toBeGreaterThan(0);
    expect(screen.queryByText('12月投放素材.xlsx')).toBeNull();
    expect(screen.getByText('精简口播模板')).toBeInTheDocument();
    expect(screen.getByText('2/3 · 67%')).toBeInTheDocument();
  });

  it('报告任务页签：展示排队 / 拆解中 / 下载校验中 / 失败与进度、失败原因', () => {
    renderPage();
    openJobsTab();
    expect(screen.getAllByText('下载校验中').length).toBeGreaterThan(0);
    expect(screen.getAllByText('拆解中').length).toBeGreaterThan(0);
    expect(screen.getAllByText('排队中').length).toBeGreaterThan(0);
    expect(screen.getByText('下载中的视频')).toBeInTheDocument();
    expect(screen.getByText('拆解中的视频')).toBeInTheDocument();
    expect(screen.getByText('2/5 镜 · 40%')).toBeInTheDocument();
    expect(screen.getByText('拆解失败的视频')).toBeInTheDocument();
    expect(screen.getByText('模型超时')).toBeInTheDocument();
    expect(screen.getByText('排队下载的视频')).toBeInTheDocument();
  });

  it('报告任务页签：按状态筛选只显示对应任务', () => {
    renderPage();
    openJobsTab();
    fireEvent.change(screen.getByLabelText('按状态筛选'), { target: { value: 'failed' } });
    expect(screen.getByText('拆解失败的视频')).toBeInTheDocument();
    expect(screen.queryByText('下载中的视频')).toBeNull();
    expect(screen.queryByText('排队下载的视频')).toBeNull();
  });
});

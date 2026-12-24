import type { ReactNode } from 'react';
import { fireEvent, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { TeardownJobList } from '@app/entities/teardown/model/types';
import JobsPage from './JobsPage';

const spies = vi.hoisted(() => ({
  data: { current: null as TeardownJobList | null },
}));

vi.mock('@app/entities/teardown/api/teardown.queries', () => ({
  useJobs: () => ({
    data: spies.data.current,
    isLoading: false,
    isError: false,
    error: null,
    refetch: vi.fn(),
  }),
}));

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

describe('任务进度页', () => {
  beforeEach(() => {
    spies.data.current = JOBS;
  });

  it('展示排队 / 拆解中 / 下载校验中 / 失败与进度、失败原因', () => {
    renderPage();
    expect(screen.getByRole('heading', { name: '任务进度' })).toBeInTheDocument();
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

  it('按状态筛选只显示对应任务', () => {
    renderPage();
    fireEvent.change(screen.getByLabelText('按状态筛选'), { target: { value: 'failed' } });
    expect(screen.getByText('拆解失败的视频')).toBeInTheDocument();
    expect(screen.queryByText('下载中的视频')).toBeNull();
    expect(screen.queryByText('排队下载的视频')).toBeNull();
  });
});

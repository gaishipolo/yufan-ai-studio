import { fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { ReactNode } from 'react';
import { ApiError } from '@/shared/api/types';
import { GUEST_SUBJECT } from '@/shared/access/types';
import { useSessionStore } from '@/shared/access/session';
import { TaskPreviewModal } from './TaskPreviewModal';
import type { VideoTask } from '@/entities/task/model/types';

const mocks = vi.hoisted(() => ({
  task: {} as VideoTask, retry: vi.fn(), create: vi.fn(), download: vi.fn(), cancel: vi.fn(),
}));
vi.mock('@/entities/task/api/task.queries', () => ({
  useTaskDetail: () => ({ data: mocks.task, isLoading: false }),
  useRetryTask: () => ({ mutate: mocks.retry, isPending: false }),
  useDesubtitle: () => ({ mutate: mocks.create, isPending: false }),
  useToggleFavorite: () => ({ mutate: vi.fn(), isPending: false }),
  useCancelTask: () => ({ mutate: mocks.cancel, isPending: false }),
}));
vi.mock('@/shared/access/use-access', () => ({ useCan: () => true }));
vi.mock('@app/entities/libtv/api/libtv.queries', () => ({ useLibtvQueue: () => ({}) }));
vi.mock('@/shared/lib/download', () => ({ downloadUrl: (...args: unknown[]) => mocks.download(...args) }));
vi.mock('./PromptField', () => ({ PromptField: () => null }));
vi.mock('@/shared/ui', async (load) => {
  const actual = await load<Record<string, unknown>>();
  return { ...actual, Modal: ({ children }: { children: ReactNode }) => <div>{children}</div> };
});

afterEach(() => useSessionStore.setState({ subject: GUEST_SUBJECT }));

beforeEach(() => {
  localStorage.clear();
  mocks.task = {
    id: 'parent-a', title: '测试成片', status: 'completed', progress: 100,
    model: '测试', modelId: 'test', durationSec: 4, aspectRatio: '9:16',
    prompt: '', authorId: 'owner', authorName: '测试', favorited: false,
    downloadable: true, coverUrl: '', createdAt: '2026-11-20T00:00:00Z',
    updatedAt: '2026-11-20T00:00:00Z',
    subtitleErase: { id: 'child-a', status: 'completed', progress: 100, outputUrl: '/erased.mp4' },
  };
});

describe('归属人', () => {
  it('他人任务在任务 ID 下方显示归属用户，自己的不显示', () => {
    mocks.task = { ...mocks.task, authorId: 'u_002', authorName: '林设计' };
    const props = { taskId: 'parent-a', outputUrl: '/original.mp4', onClose: vi.fn() };
    const view = render(<TaskPreviewModal {...props} />);
    expect(screen.getByText('归属用户')).toBeInTheDocument();
    expect(screen.getByText('林设计')).toBeInTheDocument();

    view.unmount();
    useSessionStore.setState({
      subject: { id: 'u_002', name: '林设计', roles: [], permissions: [] },
    });
    render(<TaskPreviewModal {...props} />);
    expect(screen.queryByText('归属用户')).not.toBeInTheDocument();
  });
});

describe('花费', () => {
  it('任务中心详情隐藏折算标记，只保留金额', () => {
    mocks.task = {
      ...mocks.task,
      cost: {
        amountFen: 1234, state: 'settled', kind: 'money',
        converted: true, refundedFen: 0, occurredAt: null,
      },
    };
    render(
      <TaskPreviewModal
        taskId="parent-a"
        outputUrl="/original.mp4"
        onClose={vi.fn()}
        showConversionNote={false}
      />,
    );

    expect(screen.getByText('花费')).toBeInTheDocument();
    expect(screen.getByText('¥12.34')).toBeInTheDocument();
    expect(screen.queryByText(/折算/)).not.toBeInTheDocument();
  });

  it('默认详情仍为其他消费方保留折算标记', () => {
    mocks.task = {
      ...mocks.task,
      cost: {
        amountFen: 1234, state: 'settled', kind: 'money',
        converted: true, refundedFen: 0, occurredAt: null,
      },
    };
    render(<TaskPreviewModal taskId="parent-a" outputUrl="/original.mp4" onClose={vi.fn()} />);

    expect(screen.getByText('折算 ¥12.34')).toBeInTheDocument();
  });

  it('详情给出花费全称，退款额追加在同一行', () => {
    mocks.task = {
      ...mocks.task,
      cost: {
        amountFen: 1234, state: 'settled', kind: 'money',
        converted: false, refundedFen: 500, occurredAt: null,
      },
    };
    render(<TaskPreviewModal taskId="parent-a" outputUrl="/original.mp4" onClose={vi.fn()} />);

    expect(screen.getByText('花费')).toBeInTheDocument();
    expect(screen.getByText('实付 ¥12.34 · 已退款 ¥5.00')).toBeInTheDocument();
  });

  it('预估未结算与未知各有自己的写法', () => {
    const props = { taskId: 'parent-a', outputUrl: null, onClose: vi.fn() };
    mocks.task = { ...mocks.task, cost: { amountFen: 990, state: 'estimate' } };
    const view = render(<TaskPreviewModal {...props} />);
    expect(screen.getByText('预估（未结算） ¥9.90')).toBeInTheDocument();
    view.unmount();

    mocks.task = { ...mocks.task, cost: { amountFen: null, state: 'unknown' } };
    render(<TaskPreviewModal {...props} />);
    expect(screen.getByText('未知（—）')).toBeInTheDocument();
  });

  it('免费队列不摆金额', () => {
    mocks.task = { ...mocks.task, cost: { amountFen: 0, state: 'free', kind: null } };
    render(<TaskPreviewModal taskId="parent-a" outputUrl="/original.mp4" onClose={vi.fn()} />);

    expect(screen.getByText('免费')).toBeInTheDocument();
    expect(screen.queryByText(/¥/)).not.toBeInTheDocument();
  });

  it('免费队列即使全额退款，详情也只说免费', () => {
    mocks.task = {
      ...mocks.task,
      cost: {
        amountFen: 0, state: 'free', kind: null,
        converted: false, refundedFen: 500, occurredAt: null,
      },
    };
    render(<TaskPreviewModal taskId="parent-a" outputUrl="/original.mp4" onClose={vi.fn()} />);

    expect(screen.getByText('免费')).toBeInTheDocument();
    expect(screen.queryByText(/¥/)).not.toBeInTheDocument();
    expect(screen.queryByText(/已退款/)).not.toBeInTheDocument();
  });

  it('没有花费数据时详情说「未知」，与 unknown 状态同一套说法', () => {
    render(<TaskPreviewModal taskId="parent-a" outputUrl="/original.mp4" onClose={vi.fn()} />);

    expect(screen.getByText('未知（—）')).toBeInTheDocument();
    expect(screen.queryByText(/¥/)).not.toBeInTheDocument();
  });
});

describe('去字幕播放器', () => {
  it('去字幕是下载、重新生成、收藏后的第四个操作', () => {
    render(<TaskPreviewModal taskId="parent-a" outputUrl="/original.mp4" onClose={vi.fn()} />);
    const names = screen.getAllByRole('button').map(button => button.textContent)
      .filter(name => ['下载成片', '重新生成', '收藏', '已去字幕'].includes(name ?? ''));
    expect(names).toEqual(['下载成片', '重新生成', '收藏', '已去字幕']);
  });
  it('默认播放去字幕版，切换原片后下载跟随，重新打开保留选择', () => {
    const props = { taskId: 'parent-a', outputUrl: '/original.mp4', onClose: vi.fn() };
    const view = render(<TaskPreviewModal {...props} />);
    expect(screen.getByLabelText('成片：测试成片')).toHaveAttribute('src', '/erased.mp4');
    fireEvent.click(screen.getByRole('button', { name: '下载成片' }));
    expect(mocks.download).toHaveBeenLastCalledWith('/erased.mp4', expect.stringContaining('-去字幕.mp4'));
    fireEvent.click(screen.getByRole('button', { name: '原片' }));
    expect(screen.getByLabelText('成片：测试成片')).toHaveAttribute('src', '/original.mp4');
    fireEvent.click(screen.getByRole('button', { name: '下载成片' }));
    expect(mocks.download).toHaveBeenLastCalledWith('/original.mp4', expect.not.stringContaining('-去字幕'));
    view.unmount();
    render(<TaskPreviewModal {...props} />);
    expect(screen.getByLabelText('成片：测试成片')).toHaveAttribute('src', '/original.mp4');
  });

  it('切到另一张卡时默认去字幕版，不继承上一张卡的原片选择', () => {
    const view = render(<TaskPreviewModal taskId="parent-a" outputUrl="/original.mp4" onClose={vi.fn()} />);
    fireEvent.click(screen.getByRole('button', { name: '原片' }));
    mocks.task = { ...mocks.task, id: 'parent-b' };
    view.rerender(<TaskPreviewModal taskId="parent-b" outputUrl="/other.mp4" onClose={vi.fn()} />);
    expect(screen.getByLabelText('成片：测试成片')).toHaveAttribute('src', '/erased.mp4');
  });

  it('失败时显示原因，重试派生任务而不是再次创建', () => {
    mocks.task.subtitleErase = { id: 'child-a', status: 'failed', progress: 0, errorMessage: '视频审核失败' };
    render(<TaskPreviewModal taskId="parent-a" outputUrl="/original.mp4" onClose={vi.fn()} />);
    expect(screen.getByText(/视频审核失败/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: '重试去字幕' }));
    expect(mocks.retry).toHaveBeenCalledWith({ id: 'child-a', confirmCharged: false }, expect.any(Object));
    expect(mocks.create).not.toHaveBeenCalled();
  });

  it('主任务失败且可能已扣费时，按结构化 details 提示核对再带 confirmCharged=true 重试', () => {
    mocks.retry.mockReset();
    mocks.retry.mockImplementationOnce((_input: unknown, opts?: { onError?: (err: Error) => void }) => {
      opts?.onError?.(
        new ApiError('请核对供应商任务状态', 40900, {
          reason: 'confirm_charged_required',
          confirmChargedRequired: true,
        }),
      );
    });
    mocks.task = { ...mocks.task, status: 'failed', subtitleErase: null };
    render(<TaskPreviewModal taskId="parent-a" outputUrl={null} onClose={vi.fn()} />);
    fireEvent.click(screen.getByRole('button', { name: '重新生成' }));
    expect(mocks.retry).toHaveBeenNthCalledWith(
      1,
      { id: 'parent-a', confirmCharged: false },
      expect.any(Object),
    );
    fireEvent.click(screen.getByRole('button', { name: '已核对，仍要重新生成' }));
    expect(mocks.retry).toHaveBeenNthCalledWith(
      2,
      { id: 'parent-a', confirmCharged: true },
      expect.any(Object),
    );
  });
});

describe('取消任务', () => {
  it('可取消时二次点击才提交，成功后由 mutation 负责刷新', () => {
    mocks.task = {
      ...mocks.task,
      status: 'queued',
      progress: 0,
      downloadable: false,
      subtitleErase: null,
      canCancel: true,
    };
    render(<TaskPreviewModal taskId="parent-a" outputUrl={null} onClose={vi.fn()} />);

    fireEvent.click(screen.getByRole('button', { name: '取消任务' }));
    expect(mocks.cancel).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole('button', { name: '确认取消任务' }));
    expect(mocks.cancel).toHaveBeenCalledWith('parent-a', expect.any(Object));
  });

  it('canCancel 为 false 时不显示取消入口', () => {
    mocks.task = { ...mocks.task, canCancel: false };
    render(<TaskPreviewModal taskId="parent-a" outputUrl={null} onClose={vi.fn()} />);
    expect(screen.queryByRole('button', { name: /取消任务/ })).not.toBeInTheDocument();
  });
});

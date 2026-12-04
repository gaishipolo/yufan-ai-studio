import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { MixcutClassifyTaskSummaryOut } from '@/shared/api/schema';
import { ApiError } from '@/shared/api/types';
import { ClassifyHistoryDialog } from './ClassifyHistoryDialog';

const { historyMock } = vi.hoisted(() => ({ historyMock: vi.fn() }));

vi.mock('@/entities/mixcut/api/mixcut.queries', () => ({
  useMixcutClassifyHistory: historyMock,
}));

function summary(
  patch: Partial<MixcutClassifyTaskSummaryOut> &
    Pick<MixcutClassifyTaskSummaryOut, 'id' | 'status'>,
): MixcutClassifyTaskSummaryOut {
  return {
    createdBy: 'u_1',
    createdByName: '管理员',
    model: 'video-model-x',
    promptVersion: 'v1',
    totalCount: 3,
    succeededCount: 1,
    failedCount: 0,
    skippedCount: 0,
    error: '',
    createdAt: '2026-12-04T00:00:00Z',
    ...patch,
  };
}

function pageOf(items: MixcutClassifyTaskSummaryOut[], total = items.length) {
  return {
    data: { items, total, page: 1, pageSize: 10 },
    isLoading: false,
    isFetching: false,
    isError: false,
    error: null,
  };
}

describe('AI 分类任务历史弹窗', () => {
  beforeEach(() => {
    historyMock.mockReset();
  });

  it('每行摊开状态、模型、发起人、计数与起止，运行中可继续看进度', async () => {
    historyMock.mockReturnValue(
      pageOf([
        summary({ id: 'task_running', status: 'running', totalCount: 3 }),
        summary({
          id: 'task_done',
          status: 'completed',
          totalCount: 2,
          succeededCount: 2,
          skippedCount: 1,
          finishedAt: '2026-12-04T00:10:00Z',
        }),
      ]),
    );
    const onOpenTask = vi.fn();
    const user = userEvent.setup();

    render(<ClassifyHistoryDialog onClose={vi.fn()} onOpenTask={onOpenTask} />);

    const dialog = screen.getByRole('dialog');
    expect(within(dialog).getByText('AI 分类任务历史')).toBeInTheDocument();
    expect(within(dialog).getByText('运行中')).toBeInTheDocument();
    expect(within(dialog).getByText('已完成')).toBeInTheDocument();
    expect(within(dialog).getAllByText('模型 video-model-x')).toHaveLength(2);
    expect(within(dialog).getAllByText('管理员')).toHaveLength(2);
    expect(within(dialog).getByText('共 3 条 · 成功 1 · 失败 0')).toBeInTheDocument();
    expect(
      within(dialog).getByText('共 2 条 · 成功 2 · 失败 0 · 跳过 1'),
    ).toBeInTheDocument();
    expect(within(dialog).getByText('还在处理，点开可看逐条进度')).toBeInTheDocument();
    expect(within(dialog).getAllByText(/发起于/)).toHaveLength(2);
    expect(within(dialog).getByText(/开始 .* 结束 /)).toBeInTheDocument();

    await user.click(within(dialog).getByRole('button', { name: /查看进度/ }));
    expect(onOpenTask).toHaveBeenCalledWith('task_running');

    await user.click(within(dialog).getByRole('button', { name: /查看结果/ }));
    expect(onOpenTask).toHaveBeenCalledWith('task_done');
  });

  it('空历史给出邀请式空态，没有任务时不显示分页', () => {
    historyMock.mockReturnValue(pageOf([]));
    render(<ClassifyHistoryDialog onClose={vi.fn()} onOpenTask={vi.fn()} />);

    expect(screen.getByText('还没有 AI 分类任务')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: '下一页' })).not.toBeInTheDocument();
    expect(screen.getByText(/共 0 条/)).toBeInTheDocument();
  });

  it('超过一页时翻页并重新按页码取数', async () => {
    const first = Array.from({ length: 10 }, (_, index) =>
      summary({ id: `task_${index}`, status: 'completed' }),
    );
    historyMock.mockReturnValue(pageOf(first, 25));
    const user = userEvent.setup();

    render(<ClassifyHistoryDialog onClose={vi.fn()} onOpenTask={vi.fn()} />);

    expect(historyMock).toHaveBeenLastCalledWith({ page: 1, pageSize: 10 });
    await user.click(screen.getByRole('button', { name: '下一页' }));

    expect(historyMock).toHaveBeenLastCalledWith({ page: 2, pageSize: 10 });
  });

  it('读取失败时说明原因，不把空列表伪装成「还没有任务」', () => {
    historyMock.mockReturnValue({
      data: undefined,
      isLoading: false,
      isFetching: false,
      isError: true,
      error: new ApiError('缺少权限: mixcut:asset:classify', 403),
    });
    render(<ClassifyHistoryDialog onClose={vi.fn()} onOpenTask={vi.fn()} />);

    expect(screen.getByText('历史读取失败')).toBeInTheDocument();
    expect(screen.getByText(/mixcut:asset:classify/)).toBeInTheDocument();
    expect(screen.queryByText('还没有 AI 分类任务')).not.toBeInTheDocument();
  });
});
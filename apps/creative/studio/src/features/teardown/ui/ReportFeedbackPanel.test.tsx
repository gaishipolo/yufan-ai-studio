import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { AccessProvider, GUEST_SUBJECT } from '@/shared/access';
import { ReportFeedbackPanel } from './ReportFeedbackPanel';

const { feedbackMock, setMock, clearMock } = vi.hoisted(() => ({
  feedbackMock: vi.fn(),
  setMock: vi.fn(),
  clearMock: vi.fn(),
}));

vi.mock('@app/entities/teardown/api/teardown.api', () => ({
  teardownApi: {
    reports: {
      feedback: feedbackMock,
      setFeedback: setMock,
      clearFeedback: clearMock,
    },
  },
}));

const ME = { ...GUEST_SUBJECT, id: 'u-me', name: '小明', permissions: ['teardown:read'] };

const OTHER = {
  id: 'fb-1',
  reportId: 'rep-1',
  itemId: 'it-1',
  userId: 'u-other',
  userName: '张三',
  comment: '镜头分段错了',
  createdAt: '2026-12-22T02:00:00Z',
  updatedAt: '2026-12-22T02:00:00Z',
};

function mine(comment: string) {
  return {
    id: 'fb-mine',
    reportId: 'rep-1',
    itemId: 'it-1',
    userId: 'u-me',
    userName: '小明',
    comment,
    createdAt: '2026-12-22T03:00:00Z',
    updatedAt: '2026-12-22T03:00:00Z',
  };
}

function renderPanel(reportId = 'rep-1') {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return render(
    <QueryClientProvider client={client}>
      <AccessProvider subject={ME}>
        <ReportFeedbackPanel reportId={reportId} />
      </AccessProvider>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  feedbackMock.mockResolvedValue({ items: [OTHER], total: 1 });
});

describe('拆解结果反馈面板', () => {
  it('展示已有评价；点踩可带评价提交，之后可修改评价与取消点踩', async () => {
    const user = userEvent.setup();
    renderPanel();

    expect(await screen.findByText('张三')).toBeInTheDocument();
    expect(screen.getByText('镜头分段错了')).toBeInTheDocument();
    expect(screen.getByText('1 人点踩')).toBeInTheDocument();
    expect(screen.queryByText('你已点踩这份拆解结果')).not.toBeInTheDocument();

    const box = screen.getByLabelText('评价（选填）');
    await user.click(box);
    await user.paste('AI 把口播分错镜头了');
    setMock.mockResolvedValueOnce({
      items: [OTHER, mine('AI 把口播分错镜头了')],
      total: 2,
    });
    await user.click(screen.getByRole('button', { name: /点踩$/ }));

    await waitFor(() =>
      expect(setMock).toHaveBeenCalledWith('rep-1', 'AI 把口播分错镜头了'),
    );
    expect(await screen.findByText('你已点踩这份拆解结果')).toBeInTheDocument();
    expect(screen.getByText('2 人点踩')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '保存评价' })).toBeInTheDocument();
    expect(screen.getAllByText('AI 把口播分错镜头了').length).toBeGreaterThan(0);

    await user.clear(screen.getByLabelText('评价（选填）'));
    await user.click(screen.getByLabelText('评价（选填）'));
    await user.paste('新评价：结构不对');
    setMock.mockResolvedValueOnce({ items: [OTHER, mine('新评价：结构不对')], total: 2 });
    await user.click(screen.getByRole('button', { name: '保存评价' }));
    await waitFor(() => expect(setMock).toHaveBeenCalledWith('rep-1', '新评价：结构不对'));
    expect((await screen.findAllByText('新评价：结构不对')).length).toBeGreaterThan(0);

    clearMock.mockResolvedValueOnce({ items: [OTHER], total: 1 });
    await user.click(screen.getByRole('button', { name: '取消点踩' }));
    await waitFor(() => expect(clearMock).toHaveBeenCalledWith('rep-1'));
    await waitFor(() =>
      expect(screen.queryByText('你已点踩这份拆解结果')).not.toBeInTheDocument(),
    );
    expect(screen.getByRole('button', { name: /点踩$/ })).toBeInTheDocument();
    expect(screen.getByText('1 人点踩')).toBeInTheDocument();
  });

  it('只点踩不写评价也能提交，列表标注「只点踩，没写评价」', async () => {
    feedbackMock.mockResolvedValueOnce({ items: [], total: 0 });
    const user = userEvent.setup();
    renderPanel();
    await screen.findByLabelText('评价（选填）');
    setMock.mockResolvedValueOnce({ items: [mine('')], total: 1 });

    await user.click(screen.getByRole('button', { name: /点踩$/ }));

    await waitFor(() => expect(setMock).toHaveBeenCalledWith('rep-1', ''));
    expect(await screen.findByText('（只点踩，没写评价）')).toBeInTheDocument();
    expect(screen.getByText('1 人点踩')).toBeInTheDocument();
  });

  it('提交失败时显示错误提示，不误报成功', async () => {
    feedbackMock.mockResolvedValueOnce({ items: [], total: 0 });
    const user = userEvent.setup();
    renderPanel();
    await screen.findByLabelText('评价（选填）');
    setMock.mockRejectedValueOnce(new Error('网络异常'));

    await user.click(screen.getByRole('button', { name: /点踩$/ }));

    expect(await screen.findByText('网络异常')).toBeInTheDocument();
    expect(screen.queryByText('你已点踩这份拆解结果')).not.toBeInTheDocument();
  });
});

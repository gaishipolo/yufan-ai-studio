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

function fb(overrides: Record<string, unknown>) {
  return {
    id: 'fb-1',
    reportId: 'rep-1',
    itemId: 'it-1',
    userId: 'u-other',
    userName: '张三',
    kind: 'dislike',
    comment: '',
    handled: false,
    handledNote: '',
    handledBy: '',
    handledAt: null,
    createdAt: '2026-12-22T02:00:00Z',
    updatedAt: '2026-12-22T02:00:00Z',
    ...overrides,
  };
}

const OTHER = fb({ id: 'fb-1', userId: 'u-other', userName: '张三', comment: '镜头分段错了' });
const OTHER_LIKE = fb({
  id: 'fb-2',
  userId: 'u-like',
  userName: '李四',
  kind: 'like',
  comment: '',
});

function mine(kind: 'like' | 'dislike', comment: string) {
  return fb({
    id: 'fb-mine',
    userId: 'u-me',
    userName: '小明',
    kind,
    comment,
    createdAt: '2026-12-22T03:00:00Z',
    updatedAt: '2026-12-22T03:00:00Z',
  });
}

function payload(items: ReturnType<typeof fb>[], likeTotal = 0) {
  return {
    items,
    likeTotal,
    total: items.filter((item) => (item.kind ?? 'dislike') === 'dislike').length,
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
  feedbackMock.mockResolvedValue(payload([OTHER]));
});

describe('拆解结果反馈面板', () => {
  it('点赞与点踩互斥：点踩可带评价提交并修改，切到点赞后评价框消失且提交空评价，再点一次取消', async () => {
    const user = userEvent.setup();
    renderPanel();

    expect(await screen.findByText('张三')).toBeInTheDocument();
    expect(screen.getByText('镜头分段错了')).toBeInTheDocument();
    expect(screen.getByText('0 人点赞 · 1 人点踩')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '点赞' })).toHaveAttribute('aria-pressed', 'false');
    expect(screen.getByRole('button', { name: '点踩' })).toHaveAttribute('aria-pressed', 'false');
    expect(screen.getByText('这份拆解结果对你有帮助吗？点踩可顺带说说哪里不对')).toBeInTheDocument();

    const box = screen.getByLabelText('评价（选填）');
    await user.click(box);
    await user.paste('AI 把口播分错镜头了');
    expect(screen.getByText('11/1000')).toBeInTheDocument();
    setMock.mockResolvedValueOnce(payload([OTHER, mine('dislike', 'AI 把口播分错镜头了')]));
    await user.click(screen.getByRole('button', { name: '点踩' }));

    await waitFor(() =>
      expect(setMock).toHaveBeenCalledWith('rep-1', {
        kind: 'dislike',
        comment: 'AI 把口播分错镜头了',
      }),
    );
    const disliked = await screen.findByRole('button', { name: '已点踩' });
    expect(disliked).toHaveAttribute('aria-pressed', 'true');
    expect(screen.getByText('你已点踩这份拆解结果，再点一次可取消')).toBeInTheDocument();
    expect(screen.getByText('0 人点赞 · 2 人点踩')).toBeInTheDocument();
    expect(screen.getAllByText('AI 把口播分错镜头了').length).toBeGreaterThan(0);

    await user.clear(screen.getByLabelText('评价（选填）'));
    await user.click(screen.getByLabelText('评价（选填）'));
    await user.paste('新评价：结构不对');
    setMock.mockResolvedValueOnce(payload([OTHER, mine('dislike', '新评价：结构不对')]));
    await user.click(screen.getByRole('button', { name: '保存评价' }));
    await waitFor(() =>
      expect(setMock).toHaveBeenCalledWith('rep-1', {
        kind: 'dislike',
        comment: '新评价：结构不对',
      }),
    );
    expect((await screen.findAllByText('新评价：结构不对')).length).toBeGreaterThan(0);

    // 切到点赞：提交空评价，评价输入框隐藏，点踩那条被同一条记录替换
    setMock.mockResolvedValueOnce(payload([OTHER, mine('like', '')], 1));
    await user.click(screen.getByRole('button', { name: '点赞' }));
    await waitFor(() =>
      expect(setMock).toHaveBeenCalledWith('rep-1', { kind: 'like', comment: '' }),
    );
    const liked = await screen.findByRole('button', { name: '已点赞' });
    expect(liked).toHaveAttribute('aria-pressed', 'true');
    expect(screen.getByText('你已点赞这份拆解结果，再点一次可取消')).toBeInTheDocument();
    expect(screen.getByText('1 人点赞 · 1 人点踩')).toBeInTheDocument();
    expect(screen.queryByLabelText('评价（选填）')).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: '保存评价' })).not.toBeInTheDocument();

    // 再点一次当前选项 = 取消（点赞也删掉自己的那条）
    clearMock.mockResolvedValueOnce(payload([OTHER]));
    await user.click(screen.getByRole('button', { name: '已点赞' }));
    await waitFor(() => expect(clearMock).toHaveBeenCalledWith('rep-1'));
    await waitFor(() =>
      expect(screen.getByRole('button', { name: '点赞' })).toHaveAttribute('aria-pressed', 'false'),
    );
    expect(screen.getByText('0 人点赞 · 1 人点踩')).toBeInTheDocument();
    expect(screen.getByLabelText('评价（选填）')).toBeInTheDocument();
  });

  it('只点踩不写评价也能提交，列表标注「只点踩，没写评价」', async () => {
    feedbackMock.mockResolvedValueOnce(payload([]));
    const user = userEvent.setup();
    renderPanel();
    await screen.findByLabelText('评价（选填）');
    expect(screen.getByText('点赞或点踩这份拆解结果')).toBeInTheDocument();
    setMock.mockResolvedValueOnce(payload([mine('dislike', '')]));

    await user.click(screen.getByRole('button', { name: '点踩' }));

    await waitFor(() =>
      expect(setMock).toHaveBeenCalledWith('rep-1', { kind: 'dislike', comment: '' }),
    );
    expect(await screen.findByText('（只点踩，没写评价）')).toBeInTheDocument();
    expect(screen.getByText('0 人点赞 · 1 人点踩')).toBeInTheDocument();
  });

  it('只点赞的记录只计点赞数，不展示评价与会话框', async () => {
    feedbackMock.mockResolvedValueOnce(payload([OTHER_LIKE], 1));
    const user = userEvent.setup();
    renderPanel();

    expect(await screen.findByText('李四')).toBeInTheDocument();
    expect(screen.getByText('1 人点赞 · 0 人点踩')).toBeInTheDocument();
    expect(screen.queryByText('（只点踩，没写评价）')).not.toBeInTheDocument();
    const box = screen.getByLabelText('评价（选填）');
    await user.click(box);
    await user.paste('这条评价不会提交');
    // 未投票时先写草稿，点「点赞」也只提交空评价
    setMock.mockResolvedValueOnce(payload([OTHER_LIKE, mine('like', '')], 2));
    await user.click(screen.getByRole('button', { name: '点赞' }));
    await waitFor(() =>
      expect(setMock).toHaveBeenCalledWith('rep-1', { kind: 'like', comment: '' }),
    );
    expect(await screen.findByText('2 人点赞 · 0 人点踩')).toBeInTheDocument();
  });

  it('提交失败时显示错误提示，不误报成功', async () => {
    feedbackMock.mockResolvedValueOnce(payload([]));
    const user = userEvent.setup();
    renderPanel();
    await screen.findByLabelText('评价（选填）');
    setMock.mockRejectedValueOnce(new Error('网络异常'));

    await user.click(screen.getByRole('button', { name: '点踩' }));

    expect(await screen.findByText('网络异常')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: '已点踩' })).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: '点踩' })).toBeInTheDocument();
  });
});

import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import ReportFeedbackOpsSection from './ReportFeedbackOpsSection';

const { listMock, mutateMock } = vi.hoisted(() => ({
  listMock: vi.fn(),
  mutateMock: vi.fn(),
}));

vi.mock('@app/entities/teardown/api/teardown.queries', () => ({
  useFeedbackAdminList: listMock,
  useHandleFeedback: () => ({ mutate: mutateMock, isPending: false }),
}));

function row(overrides: Record<string, unknown> = {}) {
  return {
    id: 'fb-1',
    reportId: 'rep-1',
    itemId: 'it-1',
    userId: 'u-2',
    userName: '张三',
    kind: 'dislike',
    comment: '镜头分段错了',
    handled: false,
    handledNote: '',
    handledBy: '',
    handledByName: '',
    handledAt: null,
    itemTitle: '防晒霜测评视频',
    createdAt: '2026-12-22T02:00:00Z',
    updatedAt: '2026-12-22T02:00:00Z',
    ...overrides,
  };
}

const OPEN = {
  items: [row()],
  openTotal: 1,
  handledTotal: 2,
};

const HANDLED = {
  items: [
    row({
      handled: true,
      handledNote: '已调整提示词',
      handledBy: 'u-ops',
      handledByName: '运维小王',
      handledAt: '2026-12-22T03:00:00Z',
    }),
  ],
  openTotal: 1,
  handledTotal: 2,
};

const BY_STATUS: Record<string, unknown> = {
  open: OPEN,
  handled: HANDLED,
  all: { items: [...OPEN.items, ...HANDLED.items], openTotal: 1, handledTotal: 2 },
};

function ok(status: string) {
  return { data: BY_STATUS[status], isLoading: false, isError: false };
}

function renderSection() {
  return render(
    <MemoryRouter>
      <ReportFeedbackOpsSection />
    </MemoryRouter>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  listMock.mockImplementation((status: string) => ok(status));
  // 模拟 mutation 成功回调（组件在 onSuccess 里收起备注输入框）
  mutateMock.mockImplementation(
    (_vars: unknown, opts?: { onSuccess?: () => void }) => opts?.onSuccess?.(),
  );
});

describe('运维面板 · 拆解结果反馈区块', () => {
  it('默认显示待处理队列：带视频链接、点踩人、评价与总数', async () => {
    const { container } = renderSection();

    expect(await screen.findByText('防晒霜测评视频')).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: '拆解结果反馈' })).toBeInTheDocument();
    expect(listMock).toHaveBeenCalledWith('open');
    const link = screen.getByRole('link', { name: '防晒霜测评视频' });
    expect(link).toHaveAttribute('href', '/teardown/items/it-1?report=rep-1');
    expect(screen.getByText('· 点踩人 张三')).toBeInTheDocument();
    expect(screen.getByText('镜头分段错了')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '标记已处理' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '待处理' })).toHaveAttribute('aria-pressed', 'true');
    expect(container.textContent).toMatch(/待处理\s*1\s*·\s*已处理\s*2/);
  });

  it('标记已处理：展开备注输入框，确认后带备注提交；取消不提交', async () => {
    const user = userEvent.setup();
    renderSection();
    await screen.findByText('防晒霜测评视频');

    await user.click(screen.getByRole('button', { name: '标记已处理' }));
    const note = screen.getByLabelText('处理备注（选填）');
    await user.click(note);
    await user.paste('已调整拆解提示词');
    await user.click(screen.getByRole('button', { name: '确认已处理' }));

    await waitFor(() =>
      expect(mutateMock).toHaveBeenCalledWith(
        { id: 'fb-1', handled: true, note: '已调整拆解提示词' },
        expect.objectContaining({ onSuccess: expect.any(Function) }),
      ),
    );

    await user.click(screen.getByRole('button', { name: '标记已处理' }));
    expect(screen.getByLabelText('处理备注（选填）')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: '取消' }));
    expect(screen.queryByLabelText('处理备注（选填）')).not.toBeInTheDocument();
    expect(mutateMock).toHaveBeenCalledTimes(1);
  });

  it('切到已处理队列：展示处理人、时间与备注，可重新打开', async () => {
    const user = userEvent.setup();
    const { container } = renderSection();
    await screen.findByText('防晒霜测评视频');

    await user.click(screen.getByRole('button', { name: '已处理' }));
    await waitFor(() => expect(listMock).toHaveBeenCalledWith('handled'));
    expect(await screen.findByText(/运维小王 于 .+ 处理/)).toBeInTheDocument();
    expect(container.textContent).toContain('备注：已调整提示词');
    expect(screen.getByText('已处理', { selector: 'span' })).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: '重新打开' }));
    await waitFor(() =>
      expect(mutateMock).toHaveBeenCalledWith({ id: 'fb-1', handled: false }),
    );
  });

  it('空队列与读取失败都有明确文案', async () => {
    listMock.mockImplementationOnce(() => ({
      data: { items: [], openTotal: 0, handledTotal: 0 },
      isLoading: false,
      isError: false,
    }));
    const { unmount } = renderSection();
    expect(await screen.findByText('没有待处理的点踩反馈。')).toBeInTheDocument();
    unmount();

    listMock.mockImplementationOnce(() => ({
      data: undefined,
      isLoading: false,
      isError: true,
    }));
    renderSection();
    expect(await screen.findByText('反馈列表读取失败')).toBeInTheDocument();
  });
});

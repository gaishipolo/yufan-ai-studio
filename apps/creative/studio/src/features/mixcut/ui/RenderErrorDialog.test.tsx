import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { RenderErrorDialog } from './RenderErrorDialog';

const h = vi.hoisted(() => ({
  error: { current: {} as Record<string, unknown> },
  refetch: vi.fn(),
}));

vi.mock('@app/entities/mixcut/api/task', () => ({
  useRenderError: () => ({ ...h.error.current, refetch: h.refetch }),
}));

const DETAIL = {
  renderId: 'render_1',
  cutId: 'cut_1',
  orderId: 'order_1',
  attempt: 2,
  code: 'RENDER_FAILED',
  message: '渲染失败，请重试',
  stage: 'render',
  exitCode: 1,
  stderrTail: 'ffmpeg version 9\nError: Invalid data found',
  createdAt: '2026-12-14T01:00:00Z',
};

beforeEach(() => {
  h.error.current = { data: DETAIL, isPending: false, isError: false, error: null, isFetching: false };
  h.refetch.mockReset();
});

function renderDialog(props: Partial<Parameters<typeof RenderErrorDialog>[0]> = {}) {
  return render(
    <RenderErrorDialog
      open
      renderId="render_1"
      canRetry
      onRetry={vi.fn()}
      onClose={vi.fn()}
      {...props}
    />,
  );
}

describe('渲染错误日志弹窗 · 内容', () => {
  it('展示 code/message/stage/exitCode/attempt/工单与片段/stderr（只读 pre）', () => {
    renderDialog();

    expect(screen.getByText('RENDER_FAILED')).toBeInTheDocument();
    expect(screen.getByText('渲染失败，请重试')).toBeInTheDocument();
    expect(screen.getByText('render')).toBeInTheDocument();
    expect(screen.getByText('1')).toBeInTheDocument();
    expect(screen.getByText(/第 2 次生成/)).toBeInTheDocument();
    expect(screen.getByText(/order_1/)).toBeInTheDocument();
    expect(screen.getByText(/cut_1/)).toBeInTheDocument();

    const log = screen.getByText(/ffmpeg version 9/);
    expect(log.tagName).toBe('PRE');
    expect(log).toHaveClass('overflow-auto');
    expect(screen.queryByText(/ffmpeg .*-i /)).not.toBeInTheDocument();
  });

  it('无 stderr 时给出真实文案（不是空白）', () => {
    h.error.current = {
      data: { ...DETAIL, stderrTail: null },
      isPending: false,
      isError: false,
      error: null,
      isFetching: false,
    };
    renderDialog();

    expect(screen.getByText('本次错误没有可用的 ffmpeg 日志')).toBeInTheDocument();
  });

  it('loading 显示读取中；失败显示错误态与重试', async () => {
    h.error.current = { data: undefined, isPending: true, isError: false, error: null, isFetching: true };
    const view = renderDialog();
    expect(screen.getByText('正在读取错误日志…')).toBeInTheDocument();
    view.unmount();

    h.error.current = {
      data: undefined,
      isPending: false,
      isError: true,
      error: new Error('没有查看权限'),
      isFetching: false,
    };
    renderDialog();
    expect(screen.getByText('错误日志加载失败')).toBeInTheDocument();
    await userEvent.setup().click(screen.getByRole('button', { name: '重试' }));
    expect(h.refetch).toHaveBeenCalledTimes(1);
  });
});

describe('渲染错误日志弹窗 · 重试权限', () => {
  it('owner 可重试（按钮触发回调）；非 owner 只读并说明原因', async () => {
    const onRetry = vi.fn();
    const view = renderDialog({ onRetry });
    await userEvent.setup().click(screen.getByRole('button', { name: '重试这条' }));
    expect(onRetry).toHaveBeenCalledTimes(1);
    view.unmount();

    renderDialog({ canRetry: false, onRetry: vi.fn() });
    expect(screen.queryByRole('button', { name: '重试这条' })).not.toBeInTheDocument();
    expect(screen.getByText('仅创建人可重试')).toBeInTheDocument();
  });

  it('关闭按钮触发 onClose', async () => {
    const onClose = vi.fn();
    renderDialog({ onClose });
    await userEvent.setup().click(screen.getByRole('button', { name: '关闭' }));
    expect(onClose).toHaveBeenCalledTimes(1);
  });
});

import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { ReviewerSelect } from './ReviewerSelect';

/**
 * 审片人查询失败不能伪装成「没有其他审片人」：默认选项要保留，错误要可见、可重试。
 */
const h = vi.hoisted(() => ({
  state: { current: {} as Record<string, unknown> },
  refetch: vi.fn(),
  onChange: vi.fn(),
}));

vi.mock('@app/entities/mixcut/api/mixcut.queries', () => ({
  useMixcutReviewers: () => h.state.current,
}));

function renderSelect() {
  return render(<ReviewerSelect value="" onChange={h.onChange} />);
}

beforeEach(() => {
  h.refetch.mockReset();
  h.onChange.mockReset();
  h.state.current = {
    data: [],
    isLoading: false,
    isError: false,
    error: null,
    refetch: h.refetch,
  };
});

describe('审片人选择 · 查询状态', () => {
  it('加载中显示提示，默认选项仍在，不改写已选值', () => {
    h.state.current = {
      data: undefined,
      isLoading: true,
      isError: false,
      error: null,
      refetch: h.refetch,
    };
    renderSelect();

    expect(screen.getByText('审片人加载中…')).toBeInTheDocument();
    const select = screen.getByRole('combobox', { name: '审片人' });
    expect(select).toHaveValue('');
    expect(screen.getByRole('option', { name: '自己（默认）' })).toBeInTheDocument();
    expect(h.onChange).not.toHaveBeenCalled();
  });

  it('加载失败显示错误与重试，默认选项仍可用', async () => {
    const user = userEvent.setup();
    h.state.current = {
      data: undefined,
      isLoading: false,
      isError: true,
      error: new Error('审片人 503'),
      refetch: h.refetch,
    };
    renderSelect();

    expect(screen.getByText(/审片人加载失败/)).toBeInTheDocument();
    expect(screen.getByText(/审片人 503/)).toBeInTheDocument();
    expect(screen.getByRole('option', { name: '自己（默认）' })).toBeInTheDocument();
    expect(screen.getByRole('combobox', { name: '审片人' })).toHaveValue('');

    await user.click(screen.getByRole('button', { name: '重试' }));
    expect(h.refetch).toHaveBeenCalledTimes(1);
    expect(h.onChange).not.toHaveBeenCalled();
  });

  it('有缓存 + 失败：缓存选项仍在、错误条在、不改写已选值', async () => {
    const user = userEvent.setup();
    h.state.current = {
      data: [{ id: 'r1', name: '小王' }],
      isLoading: false,
      isError: true,
      error: new Error('审片人 503'),
      refetch: h.refetch,
    };
    renderSelect();

    expect(screen.getByText(/审片人加载失败/)).toBeInTheDocument();
    expect(screen.getByRole('option', { name: '自己（默认）' })).toBeInTheDocument();
    expect(screen.getByRole('option', { name: '小王' })).toBeInTheDocument();
    expect(screen.getByRole('combobox', { name: '审片人' })).toHaveValue('');
    expect(h.onChange).not.toHaveBeenCalled();

    await user.click(screen.getByRole('button', { name: '重试' }));
    expect(h.refetch).toHaveBeenCalledTimes(1);
  });

  it('成功且没有其他审片人时只保留默认选项，不显示错误/加载', () => {
    renderSelect();

    expect(screen.getByRole('option', { name: '自己（默认）' })).toBeInTheDocument();
    expect(screen.getAllByRole('option')).toHaveLength(1);
    expect(screen.queryByText('审片人加载失败')).not.toBeInTheDocument();
    expect(screen.queryByText('审片人加载中…')).not.toBeInTheDocument();
  });
});
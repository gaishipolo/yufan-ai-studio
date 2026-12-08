import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import type { TaskFilterBarProps } from './TaskFilterBar';
import { TaskFilterBar } from './TaskFilterBar';

const DIMENSIONS = [
  {
    id: 'dim_product',
    name: '产品',
    values: [{ id: 'v6030', name: '6030' }],
  },
];

function props(overrides: Partial<TaskFilterBarProps> = {}): TaskFilterBarProps {
  return {
    keyword: '',
    onKeywordChange: vi.fn(),
    source: 'all',
    onSourceChange: vi.fn(),
    canReadImages: true,
    tagId: null,
    tagDimensions: DIMENSIONS,
    onTagChange: vi.fn(),
    scope: 'mine',
    onScopeChange: vi.fn(),
    canReadAll: true,
    sort: 'createdAt_desc',
    onSortChange: vi.fn(),
    onlyAuthorized: false,
    onAuthorizedChange: vi.fn(),
    onRefresh: vi.fn(),
    isFetching: false,
    total: 12,
    filtered: false,
    onReset: vi.fn(),
    ...overrides,
  };
}

describe('任务筛选条 · 标签入口', () => {
  it('标签筛选放在来源与任务范围之间，不再多占一行', () => {
    render(<TaskFilterBar {...props()} />);

    const source = screen.getByRole('combobox', { name: '任务来源' });
    const tag = screen.getByRole('button', { name: '按标签筛选' });
    const scope = screen.getByRole('combobox', { name: '任务范围' });
    expect(source.compareDocumentPosition(tag) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(tag.compareDocumentPosition(scope) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it('选中标签后回传 id，清除时回传 null', async () => {
    const user = userEvent.setup();
    const onTagChange = vi.fn();
    const { rerender } = render(<TaskFilterBar {...props({ onTagChange })} />);

    await user.click(screen.getByRole('button', { name: '按标签筛选' }));
    await user.click(screen.getByRole('button', { name: /产品/ }));
    await user.click(screen.getByRole('button', { name: '6030' }));
    expect(onTagChange).toHaveBeenLastCalledWith('v6030');

    rerender(<TaskFilterBar {...props({ tagId: 'v6030', onTagChange })} />);
    await user.click(screen.getByRole('button', { name: '清除标签筛选' }));
    expect(onTagChange).toHaveBeenLastCalledWith(null);
  });

  it('标签选项加载失败不影响其他筛选控件，错误与重试都在', async () => {
    const onTagRetry = vi.fn();
    const user = userEvent.setup();
    render(<TaskFilterBar {...props({ tagError: new Error('404'), onTagRetry })} />);

    expect(screen.getByText('标签选项加载失败')).toBeInTheDocument();
    expect(screen.getByRole('combobox', { name: '任务来源' })).toBeEnabled();
    await user.click(screen.getByRole('button', { name: '重试' }));
    expect(onTagRetry).toHaveBeenCalledTimes(1);
  });

  it('有筛选才出现「重置筛选」', () => {
    const { rerender } = render(<TaskFilterBar {...props()} />);
    expect(screen.queryByRole('button', { name: '重置筛选' })).not.toBeInTheDocument();

    rerender(<TaskFilterBar {...props({ filtered: true, tagId: 'v6030' })} />);
    expect(screen.getByRole('button', { name: '重置筛选' })).toBeInTheDocument();
  });
});
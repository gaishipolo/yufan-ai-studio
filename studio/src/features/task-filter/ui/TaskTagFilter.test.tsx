import { useState } from 'react';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import type { TaskTagDimensionOut } from '@/shared/api/schema';
import { TaskTagFilter, type TaskTagFilterProps } from './TaskTagFilter';

const DIMENSIONS: TaskTagDimensionOut[] = [
  {
    id: 'dim_product',
    name: '产品',
    values: [
      { id: 'v6030', name: '6030' },
      { id: 'vt35', name: 'T35' },
    ],
  },
  { id: 'tag_urgent', name: '紧急' },
];

function Harness({
  initial = null,
  onChange,
  ...props
}: Partial<TaskTagFilterProps> & { initial?: string | null }) {
  const [value, setValue] = useState<string | null>(initial);
  return (
    <TaskTagFilter
      value={value}
      dimensions={DIMENSIONS}
      {...props}
      onChange={(next) => {
        setValue(next);
        onChange?.(next);
      }}
    />
  );
}

describe('任务中心 · 按标签筛选', () => {
  it('一级维度只作分组，展开后才列二级；选中后在触发按钮上回显', async () => {
    const user = userEvent.setup();
    const onChange = vi.fn();
    render(<Harness onChange={onChange} />);

    await user.click(screen.getByRole('button', { name: '按标签筛选' }));
    expect(screen.getByRole('dialog', { name: '标签筛选选项' })).toBeInTheDocument();
    // 分组行不是筛选项：二级值要展开才出现
    expect(screen.queryByRole('button', { name: '6030' })).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: /产品/ })).toBeInTheDocument();
    // 孤立一级本身就是可筛值，直接列出
    expect(screen.getByRole('button', { name: '紧急' })).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: /产品/ }));
    await user.click(screen.getByRole('button', { name: '6030' }));

    expect(onChange).toHaveBeenCalledWith('v6030');
    expect(screen.getByRole('button', { name: '按标签筛选' })).toHaveTextContent('6030');
  });

  it('再选同一个值就取消筛选（单选，点已选项即清除）', async () => {
    const user = userEvent.setup();
    const onChange = vi.fn();
    render(<Harness onChange={onChange} />);

    await user.click(screen.getByRole('button', { name: '按标签筛选' }));
    await user.click(screen.getByRole('button', { name: /产品/ }));
    await user.click(screen.getByRole('button', { name: '6030' }));
    expect(onChange).toHaveBeenLastCalledWith('v6030');

    await user.click(screen.getByRole('button', { name: '按标签筛选' }));
    await user.click(screen.getByRole('button', { name: '6030' }));
    expect(onChange).toHaveBeenLastCalledWith(null);
    expect(screen.getByRole('button', { name: '按标签筛选' })).toHaveTextContent('按标签筛选');
  });

  it('选中后旁边出现清除按钮，点它回到未筛选', async () => {
    const user = userEvent.setup();
    const onChange = vi.fn();
    render(<Harness initial="tag_urgent" onChange={onChange} />);

    expect(screen.getByRole('button', { name: '按标签筛选' })).toHaveTextContent('紧急');
    await user.click(screen.getByRole('button', { name: '清除标签筛选' }));
    expect(onChange).toHaveBeenCalledWith(null);
  });

  it('只能选一个：换选另一个值不会同时保留两个', async () => {
    const user = userEvent.setup();
    render(<Harness initial="v6030" />);

    await user.click(screen.getByRole('button', { name: '按标签筛选' }));
    await user.click(screen.getByRole('button', { name: '紧急' }));

    expect(screen.getByRole('button', { name: '按标签筛选' })).toHaveTextContent('紧急');
    expect(screen.getByRole('button', { name: '按标签筛选' })).not.toHaveTextContent('6030');
  });

  it('选项为空时给出空态，不显示「生图不参与」之外的错误语气', async () => {
    const user = userEvent.setup();
    render(<Harness dimensions={[]} />);

    await user.click(screen.getByRole('button', { name: '按标签筛选' }));
    expect(screen.getByText('当前可见任务还没有可筛选的标签')).toBeInTheDocument();
    expect(screen.getByText('标签筛选只适用于视频；生图不参与')).toBeInTheDocument();
  });

  it('加载中禁用触发器；失败时说明并可重试', async () => {
    const user = userEvent.setup();
    const onRetry = vi.fn();
    const { rerender } = render(<Harness loading dimensions={[]} />);

    expect(screen.getByRole('button', { name: '标签筛选加载中…' })).toBeDisabled();

    rerender(<Harness error={new Error('boom')} onRetry={onRetry} />);
    expect(screen.getByText('标签选项加载失败')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: '重试' }));
    expect(onRetry).toHaveBeenCalledTimes(1);
  });
});
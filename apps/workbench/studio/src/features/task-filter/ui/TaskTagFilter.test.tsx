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
    const control = screen.getByTestId('tag-filter-control');
    expect(control).toHaveClass('h-7', 'w-44');
    await user.click(screen.getByRole('button', { name: '清除标签筛选' }));
    expect(onChange).toHaveBeenCalledWith(null);
    // 清除后仍是同一外框（按钮消失，槽位保留）
    expect(screen.getByTestId('tag-filter-control')).toHaveClass('h-7', 'w-44');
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
describe('任务中心 · 标签筛选 · 视觉与浮层', () => {
  it('浮层通过 Portal 挂到 body：不在触发器子树里，390px 下被夹回视口内', async () => {
    const user = userEvent.setup();
    const originalWidth = window.innerWidth;
    Object.defineProperty(window, 'innerWidth', { configurable: true, value: 390 });
    const rectSpy = vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockReturnValue({
      x: 300, y: 100, top: 100, bottom: 128, left: 300, right: 400, width: 100, height: 28,
      toJSON: () => ({}),
    } as DOMRect);
    try {
      const { container } = render(<Harness />);

      await user.click(screen.getByRole('button', { name: '按标签筛选' }));
      const dialog = screen.getByRole('dialog', { name: '标签筛选选项' });

      expect(container.contains(dialog)).toBe(false);
      expect(document.body.contains(dialog)).toBe(true);
      expect(dialog).toHaveClass('shadow-pop', 'rounded-lg');
      expect(dialog.getAttribute('style')).toContain('position: fixed');
      expect(dialog.getAttribute('style')).toContain('z-index: 300');
      // 390 - 256 - 8 = 126：锚点再靠右也不会让右侧溢出
      expect(dialog.getAttribute('style')).toContain('left: 126px');
    } finally {
      rectSpy.mockRestore();
      Object.defineProperty(window, 'innerWidth', { configurable: true, value: originalWidth });
    }
  });

  it('触发器高度/圆角/focus ring 与同排 Select 一致，选项 12px', async () => {
    const user = userEvent.setup();
    render(<Harness />);
    const trigger = screen.getByRole('button', { name: '按标签筛选' });
    expect(trigger).toHaveClass('h-7', 'rounded-lg', 'text-xs', 'focus-visible:ring-2');

    await user.click(trigger);
    const option = screen.getByRole('button', { name: '紧急' });
    expect(option).toHaveClass('text-xs', 'rounded-lg');
    expect(option).not.toHaveClass('bg-primary-soft');
  });

  it('选中项有底色，不只是文字变色', async () => {
    const user = userEvent.setup();
    render(<Harness initial="tag_urgent" />);

    await user.click(screen.getByRole('button', { name: '按标签筛选' }));
    const selected = screen.getByRole('button', { name: '紧急' });
    expect(selected).toHaveClass('bg-primary-soft');
    expect(selected).toHaveAttribute('aria-pressed', 'true');
  });

  it('未选中/选中/清除/加载/失败五种状态共用同一外框尺寸', () => {
    const cases = [
      { node: <Harness />, expectedClear: false },
      { node: <Harness initial="tag_urgent" />, expectedClear: true },
      { node: <Harness loading dimensions={[]} />, expectedClear: false },
      { node: <Harness error={new Error('boom')} />, expectedClear: false },
    ];

    for (const item of cases) {
      const view = render(item.node);
      const control = view.getByTestId('tag-filter-control');
      expect(control).toHaveClass('h-7', 'w-44');
      expect(control.className.split(' ')).toContain('h-7');
      const clear = control.querySelector('button[aria-label="清除标签筛选"]');
      expect(clear !== null).toBe(item.expectedClear);
      view.unmount();
    }
  });

  it('长标签名截断并用 title 给出全名；清除按钮命中区至少 20×20', async () => {
    const user = userEvent.setup();
    const longName = '这是一个非常长的产品标签名字用于验证截断';
    render(
      <Harness
        initial="v_long"
        dimensions={[
          {
            id: 'dim_product',
            name: '产品',
            values: [{ id: 'v_long', name: longName }],
          },
        ]}
      />,
    );

    const trigger = screen.getByRole('button', { name: '按标签筛选' });
    expect(trigger).toHaveAttribute('title', longName);
    expect(trigger.querySelector('.truncate')).toHaveTextContent(longName);
    const clear = screen.getByRole('button', { name: '清除标签筛选' });
    expect(clear).toHaveClass('h-5', 'w-5');
    await user.click(clear);
  });

  it('刷新中只换图标：外框不换元素，aria-busy 标出状态', () => {
    render(<Harness initial="tag_urgent" refreshing />);

    const trigger = screen.getByRole('button', { name: '按标签筛选' });
    expect(trigger).toHaveAttribute('aria-busy', 'true');
    expect(trigger).toHaveTextContent('紧急');
    expect(trigger.querySelector('.animate-spin')).toBeInTheDocument();
    expect(screen.getByTestId('tag-filter-control')).toHaveClass('h-7', 'w-44');
  });
});

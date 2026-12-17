import { useState } from 'react';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { MultiSelect, type MultiSelectOption } from './MultiSelect';

const OPTIONS: MultiSelectOption[] = [
  { value: 't1', label: '音乐' },
  { value: 't2', label: '音效' },
];

/** 受控组件的真实用法：选中结果要由父级保存下来，否则下一次渲染就丢了。 */
function Harness({ options = OPTIONS }: { options?: MultiSelectOption[] }) {
  const [value, setValue] = useState<string[]>([]);
  return (
    <>
      <MultiSelect
        options={options}
        value={value}
        onChange={setValue}
        ariaLabel="标签"
        emptyText="还没有标签"
      />
      <output data-testid="picked">{value.join(',')}</output>
    </>
  );
}

describe('MultiSelect', () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });
  it('打开后焦点进入浮层，Esc 关闭回到触发按钮', async () => {
    const user = userEvent.setup();
    render(<Harness />);

    const trigger = screen.getByRole('button', { name: '标签' });
    await user.click(trigger);
    await waitFor(() =>
      expect(screen.getByRole('checkbox', { name: '音乐' })).toHaveFocus(),
    );

    await user.keyboard('{Escape}');
    expect(trigger).toHaveFocus();
  });

  it('**没有就地新建入口**：标签词表统一在「标签管理」里建', async () => {
    /* 守卫：就地新建只能建一级（挂不上维度），建出来还得再挪一次层级。
       取消这个能力后，任何调用点都不该再把新建入口摆出来。 */
    const user = userEvent.setup();
    render(<Harness />);

    await user.click(screen.getByRole('button', { name: '标签' }));

    expect(screen.getByRole('checkbox', { name: '音乐' })).toBeInTheDocument();
    expect(screen.queryByPlaceholderText('新建并选中')).not.toBeInTheDocument();
    expect(screen.queryByRole('textbox')).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: '新建' })).not.toBeInTheDocument();
  });

  it('一个选项都没有时只出现空态（没有新建行陪着）', async () => {
    const user = userEvent.setup();
    render(<Harness options={[]} />);

    await user.click(screen.getByRole('button', { name: '标签' }));

    expect(screen.getByText('还没有标签')).toBeInTheDocument();
    expect(screen.queryByRole('textbox')).not.toBeInTheDocument();
  });

  /* 空态里的入口：点了要真的触发动作，而且浮层要收起。
     浮层开着会抢走 Escape（用户以为关的是刚开的弹窗，结果只是收起了下拉），
     也会盖在新建弹窗下面看着像没反应。 */
  describe('空态动作', () => {
    it('点了会触发动作，并且收起浮层', async () => {
      const user = userEvent.setup();
      const onAction = vi.fn();
      render(
        <MultiSelect
          options={[]}
          value={[]}
          onChange={vi.fn()}
          ariaLabel="角色"
          emptyText="还没有可用角色"
          emptyAction={<button type="button" onClick={onAction}>新建角色</button>}
        />,
      );

      await user.click(screen.getByRole('button', { name: '角色' }));
      expect(screen.getByText('还没有可用角色')).toBeInTheDocument();

      await user.click(screen.getByRole('button', { name: '新建角色' }));

      expect(onAction).toHaveBeenCalledTimes(1);
      // 浮层已收起：空态文案不再出现在版面上
      expect(screen.queryByText('还没有可用角色')).not.toBeInTheDocument();
    });

    it('调用方自己的 onClick 不会被收起逻辑顶掉', async () => {
      const user = userEvent.setup();
      const onAction = vi.fn();
      render(
        <MultiSelect
          options={[]}
          value={[]}
          onChange={vi.fn()}
          ariaLabel="角色"
          emptyText="还没有可用角色"
          emptyAction={<button type="button" onClick={onAction}>新建角色</button>}
        />,
      );

      await user.click(screen.getByRole('button', { name: '角色' }));
      await user.click(screen.getByRole('button', { name: '新建角色' }));

      expect(onAction).toHaveBeenCalledTimes(1);
    });
  });

  /** 把触发器的位置钉在视口里：`bottom` 之后剩多少空间由 innerHeight 决定。 */
  function placeTriggerAt(bottom: number, innerHeight: number) {
    Object.defineProperty(window, 'innerHeight', { value: innerHeight, configurable: true });
    vi.spyOn(Element.prototype, 'getBoundingClientRect').mockReturnValue({
      bottom,
      top: bottom - 32,
      height: 32,
      left: 0,
      right: 200,
      width: 200,
      x: 0,
      y: bottom - 32,
      toJSON: () => ({}),
    } as DOMRect);
  }

  const popoverOf = () => {
    const trigger = screen.getByRole('button', { name: '标签' });
    const id = trigger.getAttribute('aria-controls') ?? '';
    return document.getElementById(id);
  };

  /* 浮层方向：批量栏贴在视口底部，朝下展开会整块落到屏幕外（用户只看到一条边）。 */
  describe('浮层方向', () => {
    it('下方够高就朝下展开', async () => {
      const user = userEvent.setup();
      placeTriggerAt(120, 800);
      render(<Harness />);

      await user.click(screen.getByRole('button', { name: '标签' }));

      expect(popoverOf()).toHaveAttribute('data-placement', 'bottom');
    });

    it('贴视口底部时朝上展开（批量栏的场景）', async () => {
      const user = userEvent.setup();
      placeTriggerAt(760, 800);
      render(<Harness />);

      await user.click(screen.getByRole('button', { name: '标签' }));

      expect(popoverOf()).toHaveAttribute('data-placement', 'top');
      // 朝上时不能还留着向下展开的定位类
      expect(popoverOf()?.className).not.toContain('top-[calc(100%+4px)]');
    });
  });

  /* 资产库上传弹窗的下拉框只露出半截：Modal 内容区是 overflow-auto，
     absolute 浮层被祖先裁掉。修复是 Portal + fixed，这里钉住两个必要条件。 */
  describe('弹窗内不被裁剪', () => {
    it('浮层 Portal 到 body 且用 fixed 定位', async () => {
      const user = userEvent.setup();
      placeTriggerAt(400, 800);
      render(<Harness />);

      await user.click(screen.getByRole('button', { name: '标签' }));

      const popover = popoverOf();
      expect(popover).not.toBeNull();
      expect(popover?.parentElement).toBe(document.body);
      expect(popover?.style.position).toBe('fixed');
      expect(popover?.className).not.toContain('absolute');
    });

    it('点浮层内的选项不会当成外部点击而把浮层收起', async () => {
      const user = userEvent.setup();
      placeTriggerAt(400, 800);
      render(<Harness />);

      await user.click(screen.getByRole('button', { name: '标签' }));
      await user.click(screen.getByRole('checkbox', { name: '音乐' }));

      // 浮层还在，且选中结果已传给父级
      expect(screen.getByRole('checkbox', { name: '音乐' })).toBeInTheDocument();
      expect(screen.getByTestId('picked')).toHaveTextContent('t1');
    });
  });

  describe('搜索（searchable）', () => {
    function SearchHarness() {
      const [value, setValue] = useState<string[]>([]);
      return (
        <>
          <MultiSelect
            options={OPTIONS}
            value={value}
            onChange={setValue}
            ariaLabel="标签"
            searchable
          />
          <output data-testid="picked">{value.join(',')}</output>
        </>
      );
    }

    it('搜索框在列表上方，按关键字过滤候选', async () => {
      const user = userEvent.setup();
      render(<SearchHarness />);
      await user.click(screen.getByRole('button', { name: '标签' }));

      const search = screen.getByRole('searchbox', { name: '搜索标签' });
      expect(search).toBeInTheDocument();
      await user.type(search, '乐');

      expect(screen.getByRole('checkbox', { name: '音乐' })).toBeInTheDocument();
      expect(screen.queryByRole('checkbox', { name: '音效' })).not.toBeInTheDocument();
    });

    it('搜索不改动已选中的项', async () => {
      const user = userEvent.setup();
      render(<SearchHarness />);
      await user.click(screen.getByRole('button', { name: '标签' }));
      await user.click(screen.getByRole('checkbox', { name: '音乐' }));
      await user.type(screen.getByRole('searchbox', { name: '搜索标签' }), '乐');

      expect(screen.getByRole('checkbox', { name: '音乐' })).toBeChecked();
      expect(screen.getByTestId('picked')).toHaveTextContent('t1');
    });

    it('搜不到时说清没匹配，而不是当成「还没有标签」', async () => {
      const user = userEvent.setup();
      render(<SearchHarness />);
      await user.click(screen.getByRole('button', { name: '标签' }));
      await user.type(screen.getByRole('searchbox', { name: '搜索标签' }), '不存在');

      expect(screen.getByText(/没有匹配/)).toBeInTheDocument();
      expect(screen.queryByText('还没有标签')).not.toBeInTheDocument();
    });

    it('关闭再展开时清空上次搜索，不会只显示那一两条', async () => {
      const user = userEvent.setup();
      render(<SearchHarness />);
      await user.click(screen.getByRole('button', { name: '标签' }));
      await user.type(screen.getByRole('searchbox', { name: '搜索标签' }), '音乐');
      await user.click(screen.getByRole('button', { name: '标签' })); // 收起
      await user.click(screen.getByRole('button', { name: '标签' })); // 再展开

      expect(screen.getByRole('searchbox', { name: '搜索标签' })).toHaveValue('');
      expect(screen.getByRole('checkbox', { name: '音效' })).toBeInTheDocument();
    });
  });

  describe('分组折叠（children）', () => {
    const TREE: MultiSelectOption[] = [
      {
        value: 'role',
        label: '角色',
        children: [
          { value: 'role-a', label: '角色 / 菜菜' },
          { value: 'role-b', label: '角色 / 妈妈' },
        ],
      },
      { value: 'music', label: '音乐' },
    ];

    it('一级分组默认收起，点展开才出子项；一级自身仍可勾选', async () => {
      const user = userEvent.setup();
      render(<Harness options={TREE} />);
      await user.click(screen.getByRole('button', { name: '标签' }));

      expect(screen.getByRole('checkbox', { name: '角色' })).toBeInTheDocument();
      expect(screen.getByRole('checkbox', { name: '音乐' })).toBeInTheDocument();
      expect(screen.queryByRole('checkbox', { name: '角色 / 菜菜' })).not.toBeInTheDocument();

      await user.click(screen.getByRole('button', { name: '展开「角色」' }));
      expect(screen.getByRole('checkbox', { name: '角色 / 菜菜' })).toBeInTheDocument();
      expect(screen.getByRole('checkbox', { name: '角色 / 妈妈' })).toBeInTheDocument();

      await user.click(screen.getByRole('checkbox', { name: '角色' }));
      expect(screen.getByTestId('picked')).toHaveTextContent('role');
      await user.click(screen.getByRole('button', { name: '收起「角色」' }));
      expect(screen.queryByRole('checkbox', { name: '角色 / 菜菜' })).not.toBeInTheDocument();
    });

    it('搜索时按子项命中自动展开分组，并过滤掉不匹配的项', async () => {
      const user = userEvent.setup();
      function TreeSearch() {
        const [value, setValue] = useState<string[]>([]);
        return (
          <MultiSelect
            options={TREE}
            value={value}
            onChange={setValue}
            ariaLabel="标签"
            searchable
          />
        );
      }
      render(<TreeSearch />);
      await user.click(screen.getByRole('button', { name: '标签' }));
      await user.type(screen.getByRole('searchbox', { name: '搜索标签' }), '菜菜');
      expect(screen.getByRole('checkbox', { name: '角色 / 菜菜' })).toBeInTheDocument();
      expect(screen.queryByRole('checkbox', { name: '角色 / 妈妈' })).not.toBeInTheDocument();
      expect(screen.queryByRole('checkbox', { name: '音乐' })).not.toBeInTheDocument();
    });
  });
});
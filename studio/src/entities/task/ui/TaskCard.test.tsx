import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { GUEST_SUBJECT, type Subject } from '@/shared/access/types';
import { useSessionStore } from '@/shared/access/session';
import { TaskCard } from './TaskCard';
import type { TaskCost, VideoTask } from '../model/types';

afterEach(() => useSessionStore.setState({ subject: GUEST_SUBJECT }));

const task: VideoTask = {
  id: 'T20261105001',
  title: '超市抢购场景 补拍',
  status: 'completed',
  model: 'Seedance 2.5',
  modelId: 'seedance-2.5',
  durationSec: 5,
  aspectRatio: '9:16',
  progress: 100,
  coverUrl: 'https://example.com/cover.jpg',
  prompt: '超市抢购场景',
  authorId: 'u_001',
  authorName: '老大',
  favorited: false,
  downloadable: true,
  createdAt: '2026-11-05T03:32:13.301Z',
  updatedAt: '2026-11-05T03:32:21.375Z',
};

function setup(
  overrides: Partial<VideoTask> = {},
  selected = false,
  queueHint?: string | null,
) {
  const onToggleSelect = vi.fn();
  const onOpen = vi.fn();
  const view = render(
    <TaskCard
      task={{ ...task, ...overrides }}
      selected={selected}
      onToggleSelect={onToggleSelect}
      onOpen={onOpen}
      queueHint={queueHint}
    />,
  );
  return { ...view, onToggleSelect, onOpen };
}

describe('TaskCard', () => {
  it('整卡是一个可访问的按钮，点击打开详情', async () => {
    const user = userEvent.setup();
    const { onOpen } = setup();

    await user.click(screen.getByRole('button', { name: '查看任务：超市抢购场景 补拍' }));
    expect(onOpen).toHaveBeenCalledWith('T20261105001');
  });

  it('键盘 Enter 也能打开（不再依赖鼠标）', async () => {
    const user = userEvent.setup();
    const { onOpen } = setup();

    const card = screen.getByRole('button', { name: '查看任务：超市抢购场景 补拍' });
    card.focus();
    await user.keyboard('{Enter}');

    expect(onOpen).toHaveBeenCalled();
  });

  it('勾选按钮是独立动作，不会顺带打开详情', async () => {
    const user = userEvent.setup();
    const { onOpen, onToggleSelect } = setup();

    await user.click(screen.getByRole('button', { name: '选择任务：超市抢购场景 补拍' }));

    expect(onToggleSelect).toHaveBeenCalledWith('T20261105001');
    expect(onOpen).not.toHaveBeenCalled();
  });

  it('已选中时 aria-pressed 与文案同步，读屏能分辨状态', () => {
    setup({}, true);

    const button = screen.getByRole('button', { name: '取消选择：超市抢购场景 补拍' });
    expect(button).toHaveAttribute('aria-pressed', 'true');
  });

  it('生成中的卡片展示进度而不是创建时间', () => {
    setup({ status: 'running', progress: 42 });

    expect(screen.getByText('生成中')).toBeInTheDocument();
    expect(screen.getByText('42%')).toBeInTheDocument();
    expect(screen.queryByText('11-05 03:32')).not.toBeInTheDocument();
  });
});

describe('TaskCard · 归属人', () => {
  const asUser = (id: string): Subject => ({ id, name: id, roles: [], permissions: [] });

  it('他人的任务在标题下方显示归属人', () => {
    useSessionStore.setState({ subject: asUser('u_002') });

    setup();

    expect(screen.getByText('归属 老大')).toBeInTheDocument();
  });

  it('自己的任务不重复显示归属人', () => {
    useSessionStore.setState({ subject: asUser('u_001') });

    setup();

    expect(screen.queryByText(/^归属 /)).not.toBeInTheDocument();
  });
});

describe('TaskCard · 上游排队', () => {
  it('排队时在进度条下面多一行说明', () => {
    // 「48% 卡了半小时」和「排队第 3 位」看起来一模一样，差别只有这一行
    setup({ status: 'running', progress: 12 }, false, '0 积分队列 3/10');

    expect(screen.getByText('0 积分队列 3/10')).toBeInTheDocument();
  });

  it('没有排队信息时不占位（真在生成时百分比已经够说明了）', () => {
    setup({ status: 'running', progress: 48 });

    expect(screen.queryByText(/积分队列/)).not.toBeInTheDocument();
    expect(screen.getByText('48%')).toBeInTheDocument();
  });
});

describe('TaskCard · 花费', () => {
  const cost = (overrides: Partial<TaskCost> = {}): TaskCost => ({
    amountFen: 1234,
    state: 'settled',
    kind: 'money',
    converted: false,
    refundedFen: 0,
    occurredAt: '2026-11-05T03:33:00Z',
    ...overrides,
  });

  /** 花费行的职责是「占住这一行」：空文案时高度也得在。 */
  const costLine = (container: HTMLElement) => container.querySelector('p.min-h-5');

  it('已结算显示花费金额', () => {
    setup({ cost: cost() });

    expect(screen.getByText('花费')).toBeInTheDocument();
    expect(screen.getByText('¥12.34')).toBeInTheDocument();
  });

  it('花费行提亮加大：整行 13px 正文墨色，金额用等宽体', () => {
    const { container } = setup({ cost: cost() });

    const line = costLine(container);
    expect(line?.className).toContain('text-body');
    expect(line?.className).toContain('text-ink');
    /* 口径词是字，比正文暗一档；金额是数据，用等宽体 */
    expect(screen.getByText('花费').className).toContain('text-ink-soft');
    expect(screen.getByText('¥12.34').className).toContain('font-mono');
  });

  it('积分折算：任务中心只显示花费金额，不再显示后缀', () => {
    const { container } = setup({ cost: cost({ converted: true }) });

    const line = costLine(container);
    expect(line?.textContent).toBe('花费 ¥12.34');
    expect(screen.queryByText(/积分折算/)).not.toBeInTheDocument();
  });

  it('免费队列只说免费，即使金额为 0 也不摆金额', () => {
    setup({ cost: cost({ state: 'free', amountFen: 0, kind: null }) });

    expect(screen.getByText('免费')).toBeInTheDocument();
    expect(screen.queryByText(/¥/)).not.toBeInTheDocument();
  });

  it('免费队列即使全额退款，卡片和 title 也一个金额都不摆', () => {
    // 免费队列被扣过又全额退回：净额 0 → free，但 refundedFen > 0。
    // 「免费不摆金额」是对这张卡的整体约束，退款额也不能从 title 漏出来。
    const { container } = setup({
      cost: cost({ state: 'free', amountFen: 0, kind: null, refundedFen: 1234 }),
    });

    const line = costLine(container);
    expect(line?.textContent).toBe('免费');
    expect(line?.getAttribute('title') ?? '').not.toContain('¥');
    expect(line?.getAttribute('title') ?? '').not.toContain('已退款');
  });

  it('未知显示占位符，不写成 ¥0.00', () => {
    setup({ cost: cost({ state: 'unknown', amountFen: null, kind: null }) });

    expect(screen.getByText('—')).toBeInTheDocument();
    expect(screen.queryByText(/¥/)).not.toBeInTheDocument();
  });

  it('预估只在详情里说，卡片留空但仍占位', () => {
    const { container } = setup({ cost: cost({ state: 'estimate' }) });

    const line = costLine(container);
    expect(line).not.toBeNull();
    expect(line?.textContent).toBe('');
    expect(screen.queryByText(/¥/)).not.toBeInTheDocument();
  });

  it('没有花费数据时也占住一行，不抖动布局', () => {
    const { container } = setup();

    expect(costLine(container)).not.toBeNull();
  });

  it('有退款时把退款额放进 title，不额外占一行字', () => {
    const { container } = setup({ cost: cost({ amountFen: 2000, refundedFen: 500 }) });

    const line = costLine(container);
    expect(line?.textContent).toBe('花费 ¥20.00');
    expect(line?.getAttribute('title')).toBe('已退款 ¥5.00');
  });
});

describe('TaskCard · 素材标签', () => {
  it('素材标签压在封面上，正文区只留标题与数据行', () => {
    setup({ materialTags: ['产品', '白底'] });

    const tag = screen.getByText('产品');
    expect(screen.getByText('白底')).toBeInTheDocument();
    /* 标签挪到封面是有理由的：正文区一旦被标签撑高，同排里「没有标签」的
       那些卡就会在标题与数据行之间留出一大片空洞。 */
    expect(tag.closest('.pointer-events-none')).not.toBeNull();
    const body = document.querySelector('.flex-1.flex-col');
    expect(body?.contains(tag)).toBe(false);
  });

  it('没有标签时不占位', () => {
    setup({});

    expect(screen.queryByText('产品')).not.toBeInTheDocument();
  });

  it('标签全部摊开、允许换行，不藏成「+N」', () => {
    setup({ materialTags: ['产品', '白底', '木纹', '侧面', '细节'] });

    expect(screen.getByText('产品')).toBeInTheDocument();
    expect(screen.getByText('细节')).toBeInTheDocument();
    expect(screen.queryByText(/^\+/)).not.toBeInTheDocument();
  });
});

describe('TaskCard · 勾选框', () => {
  /* 勾选框原来未选中是 `opacity-0 group-hover:opacity-100`：触屏没有 hover，
     这个按钮永远不出现 —— 「批量选择」这条能力等于没有。 */
  it('未选中时也看得见，不靠 hover 现身', () => {
    const { container } = setup();
    const box = container.querySelector('button[aria-pressed="false"]') as HTMLElement;

    expect(box).not.toBeNull();
    expect(box.className).not.toContain('opacity-0');
    expect(box.className).not.toContain('group-hover:opacity-100');
  });

  it('命中区不小于 24×24（DESIGN.md 的触控目标下限）', () => {
    const { container } = setup();
    const box = container.querySelector('button[aria-pressed="false"]') as HTMLElement;

    expect(box.className).toContain('h-6');
    expect(box.className).toContain('w-6');
  });
});

it('已完成父卡仍显示去字幕进度和失败原因', () => {
  const task = {
    id: 'parent', title: '成片', status: 'completed', model: '测试',
    coverUrl: '', aspectRatio: '9:16', durationSec: 4, createdAt: '2026-11-20T00:00:00Z',
    subtitleErase: { id: 'child', status: 'running', progress: 42 },
  } as VideoTask;
  const props = { selected: false, onToggleSelect: vi.fn(), onOpen: vi.fn() };
  const view = render(<TaskCard task={task} {...props} />);
  expect(screen.getByText('去字幕 42%')).toBeInTheDocument();
  view.rerender(<TaskCard task={{ ...task, subtitleErase: {
    id: 'child', status: 'failed', progress: 42, errorMessage: '审核失败',
  } }} {...props} />);
  expect(screen.getByText(/去字幕失败/)).toHaveAttribute('title', '审核失败');
});

describe('TaskCard · 状态语言', () => {
  it('生成中的卡在封面下缘压一道朱红斜纹进度带', () => {
    const { container } = setup({ status: 'running', progress: 42 });

    const band = container.querySelector('.tex-stripe-brand');
    expect(band).not.toBeNull();
    expect((band as HTMLElement).getAttribute('style')).toContain('42%');
  });

  it('失败的卡：纸卡描边转朱红', () => {
    const { container } = setup({ status: 'failed' });

    expect((container.querySelector('article') as HTMLElement).className).toContain('border-brand');
  });

  it('已完成的卡摆墨块角标，不再藏起来', () => {
    setup();

    const badge = screen.getByText('已完成');
    expect(badge.className).toContain('bg-primary');
  });
});

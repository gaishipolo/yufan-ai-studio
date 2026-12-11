import { render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { ImageFeedItem } from '@/shared/api/schema';
import { GUEST_SUBJECT, type Subject } from '@/shared/access/types';
import { useSessionStore } from '@/shared/access/session';
import { ImageTaskCard } from './ImageTaskCard';
import type { TaskCost } from '../model/types';

const item: ImageFeedItem = {
  id: 'IMG1',
  title: '一只猫',
  ownerId: 'u_002',
  ownerName: '林设计',
  status: 'succeeded',
  group: 'completed',
  createdAt: '2026-11-06T02:00:00Z',
  progress: 100,
  model: '生图模型',
  size: '1024x1024',
  count: 1,
  prompt: '一只猫',
  coverUrl: '/cat.png',
  outputUrl: '/cat.png',
};

const props = { selected: false, onToggleSelect: vi.fn(), onOpen: vi.fn() };
const asUser = (id: string): Subject => ({ id, name: id, roles: [], permissions: [] });

afterEach(() => useSessionStore.setState({ subject: GUEST_SUBJECT }));

describe('ImageTaskCard · 归属人', () => {
  it('他人的生图在标题下方显示归属人', () => {
    useSessionStore.setState({ subject: asUser('u_001') });

    render(<ImageTaskCard item={item} {...props} />);

    expect(screen.getByText('归属 林设计')).toBeInTheDocument();
  });

  it('自己的生图不显示归属人', () => {
    useSessionStore.setState({ subject: asUser('u_002') });

    render(<ImageTaskCard item={item} {...props} />);

    expect(screen.queryByText(/^归属 /)).not.toBeInTheDocument();
  });
});

describe('ImageTaskCard · 花费', () => {
  const cost = (overrides: Partial<TaskCost> = {}): TaskCost => ({
    amountFen: 300,
    state: 'settled',
    kind: 'money',
    converted: false,
    refundedFen: 0,
    occurredAt: null,
    ...overrides,
  });

  it('已结算显示花费金额', () => {
    render(<ImageTaskCard item={item} cost={cost()} {...props} />);

    expect(screen.getByText('花费')).toBeInTheDocument();
    expect(screen.getByText('¥3.00')).toBeInTheDocument();
  });

  it('积分折算：只显示花费金额，不再显示后缀', () => {
    render(<ImageTaskCard item={item} cost={cost({ converted: true })} {...props} />);

    expect(screen.getByText('花费')).toBeInTheDocument();
    expect(screen.getByText('¥3.00')).toBeInTheDocument();
    expect(screen.queryByText(/积分折算/)).not.toBeInTheDocument();
  });

  it('免费队列只说免费，不摆金额', () => {
    render(<ImageTaskCard item={item} cost={cost({ state: 'free', amountFen: 0, kind: null })} {...props} />);

    expect(screen.getByText('免费')).toBeInTheDocument();
    expect(screen.queryByText(/¥/)).not.toBeInTheDocument();
  });

  it('没有花费数据时也占住一行', () => {
    const { container } = render(<ImageTaskCard item={item} {...props} />);

    expect(container.querySelector('p.min-h-5')).not.toBeNull();
  });
});

describe('ImageTaskCard · 素材标签', () => {
  it('素材标签压在封面上，正文区只留标题与数据行', () => {
    render(<ImageTaskCard item={{ ...item, materialTags: ['产品', '白底'] }} {...props} />);

    const tag = screen.getByText('产品');
    expect(screen.getByText('白底')).toBeInTheDocument();
    /* 与视频卡同一处：标签在正文区会把卡片下半张撑高，
       同排里没有标签的那些卡就留出空洞。 */
    expect(tag.closest('.pointer-events-none')).not.toBeNull();
    const body = document.querySelector('.flex-1.flex-col');
    expect(body?.contains(tag)).toBe(false);
  });

  it('没有标签时不占位', () => {
    render(<ImageTaskCard item={item} {...props} />);

    expect(screen.queryByText('产品')).not.toBeInTheDocument();
  });
});

describe('ImageTaskCard · 状态语言', () => {
  it('已完成的生图摆墨块角标', () => {
    render(<ImageTaskCard item={item} {...props} />);

    expect(screen.getByText('已完成').className).toContain('bg-primary');
  });

  it('生成中的生图在封面下缘压斜纹进度带', () => {
    const { container } = render(
      <ImageTaskCard item={{ ...item, status: 'running', group: 'running', progress: 40 }} {...props} />,
    );

    expect(container.querySelector('.tex-stripe-brand')).not.toBeNull();
  });

  it('失败的生图：纸卡描边转朱红', () => {
    const { container } = render(
      <ImageTaskCard item={{ ...item, status: 'failed', group: 'failed' }} {...props} />,
    );

    expect((container.querySelector('article') as HTMLElement).className).toContain('border-brand');
  });
});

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

  it('已结算显示实付金额', () => {
    render(<ImageTaskCard item={item} cost={cost()} {...props} />);

    expect(screen.getByText('实付 ¥3.00')).toBeInTheDocument();
  });

  it('免费队列只说免费，不摆金额', () => {
    render(<ImageTaskCard item={item} cost={cost({ state: 'free', amountFen: 0, kind: null })} {...props} />);

    expect(screen.getByText('免费')).toBeInTheDocument();
    expect(screen.queryByText(/¥/)).not.toBeInTheDocument();
  });

  it('没有花费数据时也占住一行', () => {
    const { container } = render(<ImageTaskCard item={item} {...props} />);

    expect(container.querySelector('p.min-h-4')).not.toBeNull();
  });
});
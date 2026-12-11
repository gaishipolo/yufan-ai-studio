import { render, screen } from '@testing-library/react';
import { QueryClientProvider } from '@tanstack/react-query';
import { createTestQueryClient } from '@/test/query-client';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { ReactNode } from 'react';
import { GUEST_SUBJECT, type Subject } from '@/shared/access/types';
import { useSessionStore } from '@/shared/access/session';
import type { TaskFeedItem } from '@/entities/task/model/feed.types';
import { ImagePreviewModal } from './ImagePreviewModal';

vi.mock('./PromptField', () => ({ PromptField: () => null }));
vi.mock('@/shared/ui', async (load) => {
  const actual = await load<Record<string, unknown>>();
  return { ...actual, Modal: ({ children }: { children: ReactNode }) => <div>{children}</div> };
});

const item: TaskFeedItem = {
  key: 'image:IMG1',
  id: 'IMG1',
  source: 'image',
  title: '一只猫',
  status: 'succeeded',
  group: 'completed',
  createdAt: '2026-11-06T02:00:00Z',
  progress: 100,
  sourceName: '',
  outputUrl: '/cat.png',
  image: {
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
  },
};

const asUser = (id: string): Subject => ({ id, name: id, roles: [], permissions: [] });

function renderModal(
  overrides: Partial<TaskFeedItem> = {},
  props: { showConversionNote?: boolean } = {},
) {
  const client = createTestQueryClient();
  return render(
    <QueryClientProvider client={client}>
      <ImagePreviewModal item={{ ...item, ...overrides }} onClose={vi.fn()} {...props} />
    </QueryClientProvider>,
  );
}

afterEach(() => useSessionStore.setState({ subject: GUEST_SUBJECT }));

describe('ImagePreviewModal · 归属人', () => {
  it('他人任务在任务 ID 下方显示归属用户', () => {
    useSessionStore.setState({ subject: asUser('u_001') });

    renderModal();

    expect(screen.getByText('归属用户')).toBeInTheDocument();
    expect(screen.getByText('林设计')).toBeInTheDocument();
  });

  it('自己的任务不显示归属用户', () => {
    useSessionStore.setState({ subject: asUser('u_002') });

    renderModal();

    expect(screen.queryByText('归属用户')).not.toBeInTheDocument();
  });
});

describe('ImagePreviewModal · 花费', () => {
  it('任务中心详情隐藏折算标记，只保留金额', () => {
    renderModal(
      {
        cost: { amountFen: 300, state: 'settled', kind: 'money', converted: true, refundedFen: 0, occurredAt: null },
      },
      { showConversionNote: false },
    );

    expect(screen.getByText('花费')).toBeInTheDocument();
    expect(screen.getByText('¥3.00')).toBeInTheDocument();
    expect(screen.queryByText(/折算/)).not.toBeInTheDocument();
  });

  it('默认详情仍为其他消费方保留折算标记', () => {
    renderModal({
      cost: { amountFen: 300, state: 'settled', kind: 'money', converted: true, refundedFen: 0, occurredAt: null },
    });

    expect(screen.getByText('折算 ¥3.00')).toBeInTheDocument();
  });

  it('非折算金额保持实付金额', () => {
    renderModal({
      cost: { amountFen: 300, state: 'settled', kind: 'money', converted: false, refundedFen: 0, occurredAt: null },
    });

    expect(screen.getByText('实付 ¥3.00')).toBeInTheDocument();
  });

  it('免费队列不摆金额', () => {
    renderModal({ cost: { amountFen: 0, state: 'free', kind: null } });

    expect(screen.getByText('免费')).toBeInTheDocument();
    expect(screen.queryByText(/¥/)).not.toBeInTheDocument();
  });
});
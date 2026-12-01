import { render, screen } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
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

function renderModal() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <ImagePreviewModal item={item} onClose={vi.fn()} />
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
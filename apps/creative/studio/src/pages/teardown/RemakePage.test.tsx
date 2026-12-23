import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { AccessProvider, GUEST_SUBJECT } from '@/shared/access';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { RemakeItemView } from '@app/entities/teardown/model/types';
import RemakePage from './RemakePage';

const spies = vi.hoisted(() => ({
  items: { current: [] as RemakeItemView[] },
  removeMutate: vi.fn(),
}));

vi.mock('@app/entities/teardown/api/teardown.queries', () => ({
  useRemakeItems: () => ({ data: spies.items.current, isLoading: false, isError: false }),
  useRemoveRemake: () => ({ mutate: spies.removeMutate, isPending: false }),
  // TeardownShell 内弹窗所依赖的 hooks
  useTemplates: () => ({ data: [] }),
  useYoumiStatus: () => ({ data: { status: 'disabled' } }),
  useSetYoumiStatus: () => ({ mutate: vi.fn(), isPending: false }),
  useYoumiSearch: () => ({ mutateAsync: vi.fn(), isPending: false }),
  useYoumiImport: () => ({ mutateAsync: vi.fn(), isPending: false }),
  useYoumiPreview: () => ({ mutateAsync: vi.fn(), isPending: false }),
  useUploadCreative: () => ({ mutateAsync: vi.fn(), isPending: false }),
  useImportLinks: () => ({ mutateAsync: vi.fn(), isPending: false }),
  useBackfillCreative: () => ({ mutate: vi.fn(), isPending: false }),
  useLanAddress: (path: string) => ({ data: { url: 'http://localhost:5173' + path, candidates: [] } }),
}));

function makeItem(over: Partial<RemakeItemView> = {}): RemakeItemView {
  return {
    creativeItemId: 'item-1',
    title: '测试视频',
    durationSec: 15,
    sourceLabel: '上传',
    productName: '未标产品',
    competitorName: '',
    addedAt: '2026-12-16T02:00:00Z',
    hasReport: true,
    reportId: 'rep-1',
    coverSeed: 'up-item-1',
    ...over,
  };
}

function renderPage() {
  return render(
    <AccessProvider subject={{ ...GUEST_SUBJECT, permissions: ['*'] }}>
      <MemoryRouter>
        <RemakePage />
      </MemoryRouter>
    </AccessProvider>,
  );
}

describe('翻拍片单页面', () => {
  beforeEach(() => {
    spies.items.current = [];
    spies.removeMutate.mockReset();
  });

  it('有封面地址时渲染真实封面，没有时回退渐变占位', () => {
    spies.items.current = [
      makeItem({ creativeItemId: 'item-1', title: '有封面的视频', coverUrl: '/static/teardown/covers/item-1.jpg?token=t1' }),
      makeItem({ creativeItemId: 'item-2', title: '无封面的视频', coverSeed: 'up-item-2' }),
    ];
    renderPage();

    const img = screen.getByAltText('视频封面：有封面的视频');
    expect(img).toHaveAttribute('src', '/static/teardown/covers/item-1.jpg?token=t1');
    expect(screen.queryByAltText('视频封面：无封面的视频')).toBeNull();
    expect(screen.getByRole('button', { name: '无封面的视频' })).toBeInTheDocument();
  });
});

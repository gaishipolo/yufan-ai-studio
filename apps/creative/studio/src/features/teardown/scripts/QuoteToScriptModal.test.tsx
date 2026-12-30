import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { QuoteToScriptModal } from './QuoteToScriptModal';

const spies = vi.hoisted(() => ({
  items: {
    current: [] as {
      id: string;
      title?: string;
      status?: string;
      references?: { reportId?: string; kind?: string; shotId?: string; segmentIndex?: number }[];
    }[],
  },
  updateMutateAsync: vi.fn(),
  createMutateAsync: vi.fn(),
  onDone: vi.fn(),
  onClose: vi.fn(),
}));

vi.mock('@/shared/lib/toast', () => ({ toast: vi.fn() }));
vi.mock('@app/entities/teardown/api/teardown.queries', () => ({
  useCreativeScripts: () => ({
    data: { items: spies.items.current, total: spies.items.current.length },
    isLoading: false,
  }),
  useCreateCreativeScript: () => ({ mutateAsync: spies.createMutateAsync }),
  useUpdateCreativeScript: () => ({ mutateAsync: spies.updateMutateAsync }),
}));

const REFS = [
  {
    reportId: 'r-1',
    itemId: 'i-1',
    kind: 'shot' as const,
    shotId: 'shot-a',
    segmentIndex: 1,
    label: '镜 1',
    excerpt: '第一句',
  },
];

function renderModal() {
  return render(
    <QuoteToScriptModal
      open
      onClose={spies.onClose}
      references={REFS}
      onDone={spies.onDone}
    />,
  );
}

beforeEach(() => {
  spies.items.current = [];
  spies.updateMutateAsync.mockReset();
  spies.createMutateAsync.mockReset();
  spies.onDone.mockReset();
  spies.onClose.mockReset();
});

describe('引用到脚本弹窗', () => {
  it('新建脚本并引用：带上引用并回调新脚本 id', async () => {
    spies.createMutateAsync.mockResolvedValue({ id: 'new-1' });
    renderModal();
    fireEvent.click(screen.getByRole('button', { name: /新建脚本并引用/ }));
    await waitFor(() =>
      expect(spies.createMutateAsync).toHaveBeenCalledWith(
        expect.objectContaining({ references: REFS }),
      ),
    );
    expect(spies.onDone).toHaveBeenCalledWith('new-1');
  });

  it('选已有脚本：追加引用并跳过重复项', async () => {
    spies.items.current = [
      { id: 's-1', title: '口播-1', status: 'draft', references: [REFS[0]] },
      { id: 's-2', title: '剧情-2', status: 'pending_review', references: [] },
    ];
    spies.updateMutateAsync.mockResolvedValue({ id: 's-2' });
    renderModal();
    fireEvent.click(screen.getByText('剧情-2'));
    fireEvent.click(screen.getByRole('button', { name: '引用到所选脚本' }));
    await waitFor(() =>
      expect(spies.updateMutateAsync).toHaveBeenCalledWith({ id: 's-2', body: { references: REFS } }),
    );
    expect(spies.onDone).toHaveBeenCalledWith('s-2');
  });
});

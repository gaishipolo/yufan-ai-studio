import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { AccessProvider, GUEST_SUBJECT } from '@/shared/access';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { ScriptDraft } from '@/entities/teardown/model/types';
import { ScriptModal } from './ScriptModal';

const spies = vi.hoisted(() => ({
  scripts: { current: [] as ScriptDraft[] },
  createMutateAsync: vi.fn(),
  updateMutateAsync: vi.fn(),
}));

vi.mock('@/entities/model/api/model.queries', () => ({ useModels: () => [] }));
vi.mock('@/entities/teardown/api/teardown.queries', () => ({
  useReportScripts: () => ({ data: spies.scripts.current, isLoading: false, isError: false }),
  useCreateScript: () => ({ mutateAsync: spies.createMutateAsync, isPending: false }),
  useUpdateScript: () => ({ mutateAsync: spies.updateMutateAsync, isPending: false }),
}));

function makeDraft(
  id: string,
  title: string,
  voice: string,
  product: string,
  updatedAt: string,
): ScriptDraft {
  return {
    id,
    reportId: 'rep-1',
    itemId: 'item-1',
    brief: {
      productName: product,
      sellingPoints: '轻便',
      audience: '露营人群',
      extra: '',
      durationSec: 15,
      insightNotes: [],
    },
    script: {
      title,
      summary: '概述',
      shots: [{ index: 1, durationSec: 15, voiceover: voice, visualPrompt: '画面' }],
    },
    model: 'fake/model',
    updatedAt,
  };
}

const NEWER = makeDraft('s-new', '新脚本', '新口播', '产品新', '2026-12-16T09:00:00Z');
const OLDER = makeDraft('s-old', '旧脚本', '旧口播', '产品旧', '2026-12-15T09:00:00Z');

function renderModal() {
  return render(
    <AccessProvider subject={{ ...GUEST_SUBJECT, permissions: ['*'] }}>
      <MemoryRouter>
        <ScriptModal open onClose={vi.fn()} reportId="rep-1" defaultDurationSec={15} />
      </MemoryRouter>
    </AccessProvider>,
  );
}

describe('同款脚本弹窗 · 历史草稿', () => {
  beforeEach(() => {
    spies.scripts.current = [];
    spies.createMutateAsync.mockReset();
    spies.updateMutateAsync.mockReset();
  });

  it('打开时自动带出最近一条草稿并列出历史选项', () => {
    spies.scripts.current = [NEWER, OLDER];
    renderModal();
    expect(screen.getByLabelText('历史脚本草稿')).toHaveValue('s-new');
    expect(screen.getByLabelText(/脚本标题/)).toHaveValue('新脚本');
    expect(screen.getByLabelText(/口播文案/)).toHaveValue('新口播');
    expect(screen.getByLabelText(/产品 \/ 品牌/)).toHaveValue('产品新');
    expect(screen.getByText('2 条')).toBeInTheDocument();
  });

  it('切换历史草稿会替换编辑器内容与简报', () => {
    spies.scripts.current = [NEWER, OLDER];
    renderModal();
    fireEvent.change(screen.getByLabelText('历史脚本草稿'), { target: { value: 's-old' } });
    expect(screen.getByLabelText(/脚本标题/)).toHaveValue('旧脚本');
    expect(screen.getByLabelText(/口播文案/)).toHaveValue('旧口播');
    expect(screen.getByLabelText(/产品 \/ 品牌/)).toHaveValue('产品旧');
  });

  it('没有历史草稿时正常空白并可生成新草稿', async () => {
    spies.createMutateAsync.mockResolvedValue(NEWER);
    renderModal();
    expect(screen.queryByLabelText('历史脚本草稿')).toBeNull();
    fireEvent.change(screen.getByLabelText(/核心卖点/), { target: { value: '轻便、耐用' } });
    fireEvent.click(screen.getByRole('button', { name: '生成脚本' }));
    await waitFor(() => expect(spies.createMutateAsync).toHaveBeenCalledTimes(1));
    expect(spies.createMutateAsync.mock.calls[0][0]).toMatchObject({
      reportId: 'rep-1',
      brief: { sellingPoints: '轻便、耐用' },
    });
    expect(await screen.findByLabelText(/脚本标题/)).toHaveValue('新脚本');
  });
});

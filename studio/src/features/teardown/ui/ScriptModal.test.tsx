import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom';
import { AccessProvider, GUEST_SUBJECT } from '@/shared/access';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { ScriptDraft } from '@/entities/teardown/model/types';
import { ScriptModal } from './ScriptModal';

const spies = vi.hoisted(() => ({
  scripts: { current: [] as ScriptDraft[] },
  createMutateAsync: vi.fn(),
  updateMutateAsync: vi.fn(),
  toast: vi.fn(),
}));

vi.mock('@/shared/lib/toast', () => ({ toast: spies.toast }));
vi.mock('@/entities/model/api/model.queries', () => ({ useModels: () => [] }));
vi.mock('@/entities/teardown/api/teardown.queries', async () => {
  const { useState } = await import('react');
  return {
    useReportScripts: () => ({
      data: spies.scripts.current,
      isLoading: false,
      isError: false,
      isFetching: false,
    }),
    useCreateScript: () => {
      const [pending, setPending] = useState(false);
      return {
        isPending: pending,
        mutateAsync: async (input: unknown) => {
          setPending(true);
          try {
            return await spies.createMutateAsync(input);
          } finally {
            setPending(false);
          }
        },
      };
    },
    useUpdateScript: () => ({ mutateAsync: spies.updateMutateAsync, isPending: false }),
  };
});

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
      videoPrompt: '【总体描述】' + title + ' 的详细提示词',
      referenceSlots: [{ index: 1, role: '产品正面图', note: '锁定款式' }],
    },
    model: 'fake/model',
    updatedAt,
  };
}

const NEWER = makeDraft('s-new', '新脚本', '新口播', '产品新', '2026-12-16T09:00:00Z');
const OLDER = makeDraft('s-old', '旧脚本', '旧口播', '产品旧', '2026-12-15T09:00:00Z');
const REWRITTEN = makeDraft('s-new2', '重写后的脚本', '重写口播', '产品新', '2026-12-16T10:00:00Z');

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
    spies.toast.mockReset();
  });

  it('打开时自动带出最近一条草稿并列出历史选项', () => {
    spies.scripts.current = [NEWER, OLDER];
    renderModal();
    expect(screen.getByLabelText('历史脚本草稿')).toHaveValue('s-new');
    expect(screen.getByLabelText(/脚本标题/)).toHaveValue('新脚本');
    expect(screen.getByLabelText(/口播文案/)).toHaveValue('新口播');
    expect(screen.getByLabelText(/产品 \/ 品牌/)).toHaveValue('产品新');
    expect(screen.getByText('2 条')).toBeInTheDocument();
    expect(screen.getByLabelText('详细提示词')).toHaveValue('【总体描述】新脚本 的详细提示词');
    expect(screen.getByText('参考图1 · 产品正面图：锁定款式')).toBeInTheDocument();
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

  it('去生成时将详细提示词与参考图清单带入生成工作台', async () => {
    spies.scripts.current = [NEWER];
    spies.updateMutateAsync.mockResolvedValue(NEWER);
    function LocationCapture() {
      const loc = useLocation();
      const state = loc.state as {
        teardownPrefill?: { prompt: string; title: string; referenceSlots?: unknown };
      } | null;
      return (
        <div data-testid="studio-state">
          {loc.pathname + '|' + JSON.stringify(state?.teardownPrefill ?? null)}
        </div>
      );
    }
    render(
      <AccessProvider subject={{ ...GUEST_SUBJECT, permissions: ['*'] }}>
        <MemoryRouter initialEntries={['/']}>
          <Routes>
            <Route
              path="/"
              element={
                <ScriptModal open onClose={vi.fn()} reportId="rep-1" defaultDurationSec={15} />
              }
            />
            <Route path="/studio" element={<LocationCapture />} />
          </Routes>
        </MemoryRouter>
      </AccessProvider>,
    );
    fireEvent.click(screen.getByRole('button', { name: '去生成' }));
    await waitFor(() => expect(screen.getByTestId('studio-state')).toBeInTheDocument());
    const raw = screen.getByTestId('studio-state').textContent ?? '';
    expect(raw.startsWith('/studio|')).toBe(true);
    const prefill = JSON.parse(raw.slice(raw.indexOf('|') + 1)) as {
      prompt: string;
      title: string;
      referenceSlots: unknown;
    };
    expect(prefill.prompt).toBe('【总体描述】新脚本 的详细提示词');
    expect(prefill.title).toBe('新脚本');
    expect(prefill.referenceSlots).toEqual([{ index: 1, role: '产品正面图', note: '锁定款式' }]);
  });

  it('确认重写后确认框立即关闭，生成期间弹窗可继续操作', async () => {
    spies.scripts.current = [NEWER];
    let resolveCreate!: (value: ScriptDraft) => void;
    spies.createMutateAsync.mockImplementation(
      () => new Promise<ScriptDraft>((resolve) => (resolveCreate = resolve)),
    );
    renderModal();

    fireEvent.click(screen.getByRole('button', { name: '按当前简报重写' }));
    const confirmDialog = await screen.findByRole('dialog', { name: '按当前简报重写脚本？' });
    expect(confirmDialog).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: '重写' }));

    await waitFor(() =>
      expect(screen.queryByRole('dialog', { name: '按当前简报重写脚本？' })).toBeNull(),
    );
    expect(await screen.findByRole('button', { name: /正在生成/ })).toBeDisabled();
    expect(screen.getByText(/可以关闭弹窗继续其他操作/)).toBeInTheDocument();
    const closeButtons = screen.getAllByRole('button', { name: '关闭' });
    expect(closeButtons.length).toBeGreaterThan(0);
    for (const btn of closeButtons) expect(btn).toBeEnabled();
    expect(screen.getByLabelText(/核心卖点/)).not.toBeDisabled();

    await act(async () => {
      resolveCreate(REWRITTEN);
    });
    await waitFor(() =>
      expect(screen.getByRole('button', { name: '按当前简报重写' })).toBeEnabled(),
    );
    expect(screen.getByLabelText(/脚本标题/)).toHaveValue('重写后的脚本');
    expect(spies.toast).toHaveBeenCalledWith('同款脚本已生成，可继续修改', 'success');
  });

  it('生成失败时确认框关闭并提示错误', async () => {
    spies.scripts.current = [NEWER];
    spies.createMutateAsync.mockRejectedValue(new Error('模型调用失败'));
    renderModal();

    fireEvent.click(screen.getByRole('button', { name: '按当前简报重写' }));
    await screen.findByRole('dialog', { name: '按当前简报重写脚本？' });
    fireEvent.click(screen.getByRole('button', { name: '重写' }));

    await waitFor(() =>
      expect(screen.queryByRole('dialog', { name: '按当前简报重写脚本？' })).toBeNull(),
    );
    expect(await screen.findByText('模型调用失败')).toBeInTheDocument();
    expect(spies.toast).toHaveBeenCalledWith('模型调用失败', 'error');
    expect(screen.getByRole('button', { name: '按当前简报重写' })).toBeEnabled();
  });
});

import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom';
import { AccessProvider, GUEST_SUBJECT } from '@/shared/access';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { ScriptDraft } from '@app/entities/teardown/model/types';
import { ScriptModal } from './ScriptModal';

const spies = vi.hoisted(() => ({
  scripts: { current: [] as ScriptDraft[] },
  createMutateAsync: vi.fn(),
  updateMutateAsync: vi.fn(),
  toast: vi.fn(),
}));

vi.mock('@/shared/lib/toast', () => ({ toast: spies.toast }));
vi.mock('@app/entities/teardown/api/teardown.queries', async () => {
  const { useState } = await import('react');
  const shots = [
    { index: 1, startSec: 0, endSec: 5, segmentIndex: 0, transcriptOriginal: '', transcriptZh: '开头钩子', onScreenText: [], provenSellingPoints: '', functionTags: [], fields: {}, keyframeSeed: 's1' },
    { index: 2, startSec: 5, endSec: 12, segmentIndex: 0, transcriptOriginal: '', transcriptZh: '产品展示', onScreenText: [], provenSellingPoints: '', functionTags: [], fields: {}, keyframeSeed: 's2' },
    { index: 3, startSec: 12, endSec: 18, segmentIndex: 0, transcriptOriginal: '', transcriptZh: '结尾引导', onScreenText: [], provenSellingPoints: '', functionTags: [], fields: {}, keyframeSeed: 's3' },
  ];
  return {
    useReport: () => ({
      data: { id: 'rep-1', result: { shots } },
      isLoading: false,
      isError: false,
    }),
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
  over: Partial<ScriptDraft> = {},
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
    status: 'succeeded',
    errorMessage: '',
    updatedAt,
    ...over,
  };
}

const NEWER = makeDraft('s-new', '新脚本', '新口播', '产品新', '2026-12-16T09:00:00Z');
const OLDER = makeDraft('s-old', '旧脚本', '旧口播', '产品旧', '2026-12-15T09:00:00Z');
const REWRITTEN = makeDraft('s-new2', '重写后的脚本', '重写口播', '产品新', '2026-12-16T10:00:00Z');
const EMPTY_SCRIPT = { title: '', summary: '', shots: [], videoPrompt: '', referenceSlots: [] };
const QUEUED_REWRITE: ScriptDraft = makeDraft(
  's-new2',
  '',
  '',
  '产品新',
  '2026-12-16T10:00:00Z',
  { status: 'queued', script: EMPTY_SCRIPT },
);
const QUEUED_NEW: ScriptDraft = makeDraft('s-new', '', '', '产品新', '2026-12-16T09:00:00Z', {
  status: 'queued',
  script: EMPTY_SCRIPT,
});
const FAILED_REWRITE: ScriptDraft = makeDraft(
  's-new2',
  '',
  '',
  '产品新',
  '2026-12-16T10:00:00Z',
  { status: 'failed', errorMessage: '模型调用超时', script: EMPTY_SCRIPT },
);

function modalTree() {
  return (
    <AccessProvider subject={{ ...GUEST_SUBJECT, permissions: ['*'] }}>
      <MemoryRouter>
        <ScriptModal open onClose={vi.fn()} reportId="rep-1" />
      </MemoryRouter>
    </AccessProvider>
  );
}

function renderModal() {
  return render(modalTree());
}

describe('同款脚本弹窗 · 历史草稿与异步生成', () => {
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

  it('没有历史草稿时正常空白，提交后在轮询成功时带出新草稿', async () => {
    spies.createMutateAsync.mockResolvedValue(QUEUED_NEW);
    const view = renderModal();
    expect(screen.queryByLabelText('历史脚本草稿')).toBeNull();
    fireEvent.change(screen.getByLabelText(/核心卖点/), { target: { value: '轻便、耐用' } });
    fireEvent.click(screen.getByRole('button', { name: '生成脚本' }));
    await waitFor(() => expect(spies.createMutateAsync).toHaveBeenCalledTimes(1));
    expect(spies.createMutateAsync.mock.calls[0][0]).toMatchObject({
      reportId: 'rep-1',
      brief: { sellingPoints: '轻便、耐用' },
    });
    // 提交后立刻显示生成中，等待轮询
    expect(await screen.findByRole('button', { name: /正在生成/ })).toBeDisabled();
    expect(screen.getByText(/任务在后台继续/)).toBeInTheDocument();

    spies.scripts.current = [NEWER];
    await act(async () => {
      view.rerender(modalTree());
    });
    expect(await screen.findByLabelText(/脚本标题/)).toHaveValue('新脚本');
    expect(screen.getByRole('button', { name: '按当前简报重写' })).toBeEnabled();
  });

  it('复制提示词：保存草稿、复制到剪贴板并展示提示词，不跳转工作台', async () => {
    spies.scripts.current = [NEWER];
    spies.updateMutateAsync.mockResolvedValue(NEWER);
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, 'clipboard', {
      value: { writeText },
      configurable: true,
    });
    function LocationCapture() {
      const loc = useLocation();
      return <div data-testid="studio-route">{loc.pathname}</div>;
    }
    render(
      <AccessProvider subject={{ ...GUEST_SUBJECT, permissions: ['*'] }}>
        <MemoryRouter initialEntries={['/']}>
          <Routes>
            <Route
              path="/"
              element={
                <ScriptModal open onClose={vi.fn()} reportId="rep-1" />
              }
            />
            <Route path="/studio" element={<LocationCapture />} />
          </Routes>
        </MemoryRouter>
      </AccessProvider>,
    );
    fireEvent.click(screen.getByRole('button', { name: '复制提示词' }));
    await waitFor(() => expect(writeText).toHaveBeenCalledTimes(1));
    expect(writeText).toHaveBeenCalledWith('【总体描述】新脚本 的详细提示词');
    expect(await screen.findByLabelText('待粘贴提示词')).toHaveValue(
      '【总体描述】新脚本 的详细提示词',
    );
    expect(screen.getByText(/当前页面不自动跳转/)).toBeInTheDocument();
    expect(screen.getByText('已复制到剪贴板')).toBeInTheDocument();
    expect(screen.queryByTestId('studio-route')).toBeNull();
  });

  it('剪贴板不可用时仍展示待粘贴提示词并提示手动复制', async () => {
    spies.scripts.current = [NEWER];
    spies.updateMutateAsync.mockResolvedValue(NEWER);
    Object.defineProperty(navigator, 'clipboard', { value: undefined, configurable: true });
    renderModal();
    fireEvent.click(screen.getByRole('button', { name: '复制提示词' }));
    expect(await screen.findByLabelText('待粘贴提示词')).toHaveValue(
      '【总体描述】新脚本 的详细提示词',
    );
    expect(spies.toast).toHaveBeenCalledWith(
      '草稿已保存，请手动复制下方提示词到生成工作台',
      'info',
    );
    expect(screen.queryByText('已复制到剪贴板')).toBeNull();
  });

  it('默认选择不超过 15 秒的连续镜头，生成时提交镜头序号与合计时长', async () => {
    spies.createMutateAsync.mockResolvedValue(QUEUED_NEW);
    renderModal();
    expect(screen.getByLabelText('起始镜头')).toHaveValue('1');
    expect(screen.getByLabelText('结束镜头')).toHaveValue('2');
    expect(screen.getByText(/已选 2 镜 · 12 \/ 15 秒/)).toBeInTheDocument();
    const endSelect = screen.getByLabelText('结束镜头') as HTMLSelectElement;
    expect([...endSelect.options].map((option) => option.value)).toEqual(['1', '2']);

    fireEvent.change(screen.getByLabelText(/核心卖点/), { target: { value: '轻便' } });
    fireEvent.click(screen.getByRole('button', { name: '生成脚本' }));
    await waitFor(() => expect(spies.createMutateAsync).toHaveBeenCalledTimes(1));
    expect(spies.createMutateAsync.mock.calls[0][0]).toMatchObject({
      brief: { shotIndices: [1, 2], durationSec: 12 },
    });
  });

  it('改变起始镜头后结束镜头随之为合法范围，目标时长跟随所选镜头合计', () => {
    renderModal();
    fireEvent.change(screen.getByLabelText('起始镜头'), { target: { value: '2' } });
    expect(screen.getByLabelText('结束镜头')).toHaveValue('2');
    expect(screen.getByLabelText('目标时长（秒）')).toHaveValue(7);
    fireEvent.change(screen.getByLabelText('结束镜头'), { target: { value: '3' } });
    expect(screen.getByLabelText('目标时长（秒）')).toHaveValue(13);
    expect(screen.getByText(/已选 2 镜 · 13 \/ 15 秒/)).toBeInTheDocument();
  });

  it('目标时长超过 15 秒时不发起生成', async () => {
    renderModal();
    fireEvent.change(screen.getByLabelText(/核心卖点/), { target: { value: '轻便' } });
    fireEvent.change(screen.getByLabelText('目标时长（秒）'), { target: { value: '16' } });
    fireEvent.click(screen.getByRole('button', { name: '生成脚本' }));
    expect(await screen.findByText(/目标时长需在 1～15 秒之间/)).toBeInTheDocument();
    expect(spies.createMutateAsync).not.toHaveBeenCalled();
  });

  it('确认重写后确认框立即关闭；列表未重拉也显示生成中，完成后应用新草稿', async () => {
    spies.scripts.current = [NEWER];
    let resolveCreate!: (value: ScriptDraft) => void;
    spies.createMutateAsync.mockImplementation(
      () => new Promise<ScriptDraft>((resolve) => (resolveCreate = resolve)),
    );
    const view = renderModal();

    fireEvent.click(screen.getByRole('button', { name: '按当前简报重写' }));
    expect(
      await screen.findByRole('dialog', { name: '按当前简报重写脚本？' }),
    ).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: '重写' }));

    await waitFor(() =>
      expect(screen.queryByRole('dialog', { name: '按当前简报重写脚本？' })).toBeNull(),
    );
    // POST 还没返回：弹窗可继续操作
    expect(screen.getByLabelText(/核心卖点/)).not.toBeDisabled();

    await act(async () => {
      resolveCreate(QUEUED_REWRITE);
    });
    // 列表尚未重拉：靠 POST 返回的 queued 草稿立刻进入生成中
    expect(await screen.findByRole('button', { name: /正在生成/ })).toBeDisabled();
    expect(screen.getByText(/任务在后台继续/)).toBeInTheDocument();
    const closeButtons = screen.getAllByRole('button', { name: '关闭' });
    expect(closeButtons.length).toBeGreaterThan(0);
    for (const btn of closeButtons) expect(btn).toBeEnabled();
    expect(screen.getByLabelText(/核心卖点/)).not.toBeDisabled();

    // 模拟轮询到成功结果
    spies.scripts.current = [REWRITTEN, NEWER];
    await act(async () => {
      view.rerender(modalTree());
    });
    await waitFor(() =>
      expect(screen.getByRole('button', { name: '按当前简报重写' })).toBeEnabled(),
    );
    expect(screen.getByLabelText(/脚本标题/)).toHaveValue('重写后的脚本');
    expect(spies.toast).toHaveBeenCalledWith('同款脚本已生成，可继续修改', 'success');
  });

  it('生成提交失败时确认框关闭并提示错误', async () => {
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

  it('后台生成失败时轮询结果转为错误提示并恢复按钮', async () => {
    spies.scripts.current = [QUEUED_REWRITE, NEWER];
    const view = renderModal();
    // 初始打开：生成中，编辑区仍显示最近一条成功草稿
    expect(await screen.findByRole('button', { name: /正在生成/ })).toBeDisabled();
    expect(screen.getByLabelText(/脚本标题/)).toHaveValue('新脚本');

    spies.scripts.current = [FAILED_REWRITE, NEWER];
    await act(async () => {
      view.rerender(modalTree());
    });
    expect((await screen.findAllByText(/模型调用超时/)).length).toBeGreaterThan(0);
    expect(spies.toast).toHaveBeenCalledWith('模型调用超时', 'error');
    expect(screen.getByRole('button', { name: '按当前简报重写' })).toBeEnabled();
  });

  it('生成完成时若用户已改旧草稿正文，不覆盖编辑区内容', async () => {
    spies.scripts.current = [QUEUED_REWRITE, NEWER];
    const view = renderModal();
    expect(await screen.findByRole('button', { name: /正在生成/ })).toBeDisabled();
    fireEvent.change(screen.getByLabelText(/脚本标题/), {
      target: { value: '我改过的标题' },
    });

    spies.scripts.current = [REWRITTEN, NEWER];
    await act(async () => {
      view.rerender(modalTree());
    });
    expect(screen.getByLabelText(/脚本标题/)).toHaveValue('我改过的标题');
    expect(spies.toast).toHaveBeenCalledWith('同款脚本已生成，可在历史草稿中切换查看', 'success');
    expect(screen.getByText('2 条')).toBeInTheDocument();
  });
});

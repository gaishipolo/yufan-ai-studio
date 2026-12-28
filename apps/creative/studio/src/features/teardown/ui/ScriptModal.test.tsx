import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { AccessProvider, GUEST_SUBJECT } from '@/shared/access';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { ScriptModal } from './ScriptModal';

const spies = vi.hoisted(() => ({
  createMutateAsync: vi.fn(),
  toast: vi.fn(),
  onClose: vi.fn(),
}));

vi.mock('@/shared/lib/toast', () => ({ toast: spies.toast }));
vi.mock('@app/entities/teardown/api/teardown.queries', () => {
  const shots = [
    { index: 1, shotId: 's1', startSec: 0, endSec: 5, segmentIndex: 0, transcriptOriginal: '', transcriptZh: '开头钩子', onScreenText: [], provenSellingPoints: '', functionTags: [], fields: {}, keyframeSeed: 's1' },
    { index: 2, shotId: 's2', startSec: 5, endSec: 12, segmentIndex: 0, transcriptOriginal: '', transcriptZh: '产品展示', onScreenText: [], provenSellingPoints: '', functionTags: [], fields: {}, keyframeSeed: 's2' },
    { index: 3, shotId: 's3', startSec: 12, endSec: 18, segmentIndex: 0, transcriptOriginal: '', transcriptZh: '结尾引导', onScreenText: [], provenSellingPoints: '', functionTags: [], fields: {}, keyframeSeed: 's3' },
  ];
  return {
    useReport: () => ({
      data: { id: 'rep-1', result: { shots } },
      isLoading: false,
      isError: false,
    }),
    useCreateScript: () => ({ mutateAsync: spies.createMutateAsync, isPending: false }),
  };
});

function renderModal(shotIndices = [1, 2], shotIds?: string[]) {
  return render(
    <AccessProvider subject={{ ...GUEST_SUBJECT, permissions: ['*'] }}>
      <MemoryRouter>
        <ScriptModal
          open
          onClose={spies.onClose}
          reportId="rep-1"
          shotIndices={shotIndices}
          shotIds={shotIds}
        />
      </MemoryRouter>
    </AccessProvider>,
  );
}

describe('同款脚本弹窗 · 按已选镜头提交', () => {
  beforeEach(() => {
    spies.createMutateAsync.mockReset();
    spies.toast.mockReset();
    spies.onClose.mockReset();
  });

  it('显示已选镜头与合计时长，生成时提交镜头序号、目标时长与 brief', async () => {
    spies.createMutateAsync.mockResolvedValue({ id: 'scr-1', status: 'queued' });
    renderModal([1, 2]);
    expect(screen.getByText('镜 1–2')).toBeInTheDocument();
    expect(screen.getByText('2 个镜头')).toBeInTheDocument();
    expect(screen.getByText('合计 12 / 15 秒')).toBeInTheDocument();
    expect(screen.getByLabelText('目标时长（秒）')).toHaveValue(12);

    fireEvent.change(screen.getByLabelText('产品 / 品牌'), { target: { value: '夜灯' } });
    fireEvent.change(screen.getByLabelText(/核心卖点/), { target: { value: '轻便、耐用' } });
    fireEvent.click(screen.getByRole('button', { name: '开始生成' }));

    await waitFor(() => expect(spies.createMutateAsync).toHaveBeenCalledTimes(1));
    expect(spies.createMutateAsync.mock.calls[0][0]).toMatchObject({
      reportId: 'rep-1',
      brief: {
        productName: '夜灯',
        sellingPoints: '轻便、耐用',
        durationSec: 12,
        shotIndices: [1, 2],
        shotIds: ['s1', 's2'],
      },
    });
    expect(spies.onClose).toHaveBeenCalled();
    expect(spies.toast).toHaveBeenCalledWith('已开始复刻，可在翻拍片单查看进度', 'success');
  });

  it('同时传镜头编号时按编号选镜并提交编号与当前序号', async () => {
    spies.createMutateAsync.mockResolvedValue({ id: 'scr-1', status: 'queued' });
    // 旧序号可能已顺延：编号 s2/s3 实际落在当前 2/3 镜
    renderModal([1, 2], ['s2', 's3']);
    expect(screen.getByText('镜 2–3')).toBeInTheDocument();
    expect(screen.getByText('2 个镜头')).toBeInTheDocument();
    expect(screen.getByText('合计 13 / 15 秒')).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText(/核心卖点/), { target: { value: '轻便' } });
    fireEvent.click(screen.getByRole('button', { name: '开始生成' }));
    await waitFor(() => expect(spies.createMutateAsync).toHaveBeenCalledTimes(1));
    expect(spies.createMutateAsync.mock.calls[0][0]).toMatchObject({
      reportId: 'rep-1',
      brief: {
        durationSec: 13,
        shotIndices: [2, 3],
        shotIds: ['s2', 's3'],
      },
    });
  });

  it('核心卖点未填时不提交', async () => {
    renderModal();
    fireEvent.click(screen.getByRole('button', { name: '开始生成' }));
    expect(await screen.findByText('请填写核心卖点')).toBeInTheDocument();
    expect(spies.createMutateAsync).not.toHaveBeenCalled();
  });

  it('目标时长超出 1–15 秒时不提交', async () => {
    renderModal();
    fireEvent.change(screen.getByLabelText(/核心卖点/), { target: { value: '轻便' } });
    fireEvent.change(screen.getByLabelText('目标时长（秒）'), { target: { value: '16' } });
    fireEvent.click(screen.getByRole('button', { name: '开始生成' }));
    expect(await screen.findByText('目标时长需在 1～15 秒之间')).toBeInTheDocument();
    expect(spies.createMutateAsync).not.toHaveBeenCalled();
  });

  it('所选镜头不连续时不提交', async () => {
    renderModal([1, 3]);
    fireEvent.change(screen.getByLabelText(/核心卖点/), { target: { value: '轻便' } });
    fireEvent.click(screen.getByRole('button', { name: '开始生成' }));
    expect(await screen.findByText('请选择连续且不超过 15 秒的镜头')).toBeInTheDocument();
    expect(spies.createMutateAsync).not.toHaveBeenCalled();
  });

  it('提交返回失败时留在弹窗并提示错误', async () => {
    spies.createMutateAsync.mockResolvedValue({ id: 'scr-1', status: 'failed', errorMessage: '入队失败' });
    renderModal();
    fireEvent.change(screen.getByLabelText(/核心卖点/), { target: { value: '轻便' } });
    fireEvent.click(screen.getByRole('button', { name: '开始生成' }));
    expect(await screen.findByText('入队失败')).toBeInTheDocument();
    expect(spies.onClose).not.toHaveBeenCalled();
  });
});

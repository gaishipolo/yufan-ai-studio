import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { ScriptSegmentModuleOut } from '@/shared/api/schema';
import AssembleModal from './AssembleModal';

const spies = vi.hoisted(() => ({
  mutateAsync: vi.fn(),
  toast: vi.fn(),
  onClose: vi.fn(),
  onDone: vi.fn(),
}));

vi.mock('@/shared/lib/toast', () => ({ toast: spies.toast }));
vi.mock('@app/entities/teardown/api/teardown.queries', () => ({
  useAssembleCreativeScript: () => ({ mutateAsync: spies.mutateAsync, isPending: false }),
}));

const modules: ScriptSegmentModuleOut[] = [
  { id: 'm-1', reportId: 'r-1', itemId: 'i-1', label: '痛点共情', unlabeled: false },
  { id: 'm-2', reportId: 'r-2', itemId: 'i-2', label: '卖点强化', unlabeled: false },
];

beforeEach(() => {
  spies.mutateAsync.mockReset();
  spies.toast.mockReset();
  spies.onClose.mockReset();
  spies.onDone.mockReset();
});

describe('拼装生成弹窗', () => {
  it('填 brief 提交后回调新草稿 id 并提示成功', async () => {
    spies.mutateAsync.mockResolvedValue({ id: 's-9' });
    render(<AssembleModal modules={modules} onClose={spies.onClose} onDone={spies.onDone} />);
    expect(screen.getByText('痛点共情')).toBeInTheDocument();
    const submit = screen.getByRole('button', { name: '生成草稿' }) as HTMLButtonElement;
    expect(submit.disabled).toBe(true);
    fireEvent.change(screen.getByLabelText('产品名'), { target: { value: '暖暖杯' } });
    expect(submit.disabled).toBe(false);
    fireEvent.change(screen.getByLabelText('卖点'), { target: { value: '轻巧\n保温' } });
    fireEvent.click(submit);
    await waitFor(() =>
      expect(spies.mutateAsync).toHaveBeenCalledWith({
        moduleIds: ['m-1', 'm-2'],
        brief: {
          productName: '暖暖杯',
          sellingPoints: '轻巧\n保温',
          audience: '',
          extra: '',
          durationSec: 0,
        },
      }),
    );
    await waitFor(() => expect(spies.onDone).toHaveBeenCalledWith('s-9'));
    expect(spies.toast).toHaveBeenCalledWith('已生成草稿', 'success');
  });

  it('合规拦截时把命中信息显示在弹窗里，不跳转', async () => {
    spies.mutateAsync.mockRejectedValue(
      new Error('生成结果命中合规/卡审风险，未保存草稿：第1镜「某某品牌」'),
    );
    render(<AssembleModal modules={modules} onClose={spies.onClose} onDone={spies.onDone} />);
    fireEvent.change(screen.getByLabelText('产品名'), { target: { value: '暖暖杯' } });
    fireEvent.click(screen.getByRole('button', { name: '生成草稿' }));
    await waitFor(() =>
      expect(screen.getByText(/生成结果命中合规\/卡审风险/)).toBeInTheDocument(),
    );
    expect(spies.onDone).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', { name: '关闭' }));
    expect(spies.onClose).toHaveBeenCalled();
  });

  it('语速校验失败时给出可直接重试的提示', async () => {
    spies.mutateAsync.mockRejectedValue(
      new Error('生成结果未通过语速校验（每个分镜口播需 ≤ 时长×5 字）：第1镜 27字/5秒（上限25字）。可调整模块或 brief 后重试。'),
    );
    render(<AssembleModal modules={modules} onClose={spies.onClose} onDone={spies.onDone} />);
    fireEvent.change(screen.getByLabelText('产品名'), { target: { value: '暖暖杯' } });
    fireEvent.click(screen.getByRole('button', { name: '生成草稿' }));
    await waitFor(() => expect(screen.getByText(/未通过语速校验/)).toBeInTheDocument());
    expect(screen.getByText(/再点一次「生成草稿」就能通过/)).toBeInTheDocument();
  });
});

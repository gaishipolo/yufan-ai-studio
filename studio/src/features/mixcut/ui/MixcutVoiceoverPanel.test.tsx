import { act, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type {
  MixcutOrderConfig,
  MixcutVoiceoverPrepareIn,
  MixcutVoiceoverStatusOut,
} from '@/shared/api/schema';
import { ApiError } from '@/shared/api/types';
import { MixcutVoiceoverPanel } from './MixcutVoiceoverPanel';

const h = vi.hoisted(() => ({
  mutate: vi.fn(),
  pending: { current: false },
}));

vi.mock('@/entities/mixcut/api/mixcut.queries', () => ({
  usePrepareMixcutVoiceover: () => ({
    mutate: h.mutate,
    isPending: h.pending.current,
  }),
}));

type PrepareOptions = {
  onSuccess: (data: MixcutVoiceoverStatusOut) => void;
  onError: (error: unknown) => void;
};

const CONFIG: MixcutOrderConfig = {
  schemaVersion: 2,
  segments: [{ key: 's1', categoryId: 'cat_front', tagIds: [], folderIds: [] }],
  limits: { assetMaxUsesPerOrder: 1 },
  dedupe: { overlap: 'none', visual: false, voiceover: true },
};

function status(
  patch: Partial<MixcutVoiceoverStatusOut> = {},
): MixcutVoiceoverStatusOut {
  return {
    enabled: true,
    model: 'demo-asr',
    modelVersion: 'demo-v1',
    language: 'zh',
    total: 10,
    succeeded: 5,
    pending: 0,
    running: 0,
    failed: 0,
    noAudio: 1,
    ready: false,
    enqueued: 0,
    failedAssetIds: [],
    failedTruncated: false,
    ...patch,
  };
}

const READY = status({ succeeded: 9, ready: true });
const PENDING = status({ succeeded: 5, pending: 4 });
const FAILED = status({
  succeeded: 4,
  failed: 3,
  failedAssetIds: ['a1', 'a2', 'a3'],
});

function renderPanel(
  overrides: Partial<React.ComponentProps<typeof MixcutVoiceoverPanel>> = {},
) {
  return render(
    <MixcutVoiceoverPanel
      productId="prod_1"
      config={CONFIG}
      onPrepared={vi.fn()}
      {...overrides}
    />,
  );
}

beforeEach(() => {
  h.mutate.mockReset();
  h.pending.current = false;
  vi.useFakeTimers();
});

afterEach(() => {
  vi.useRealTimers();
});

describe('口播准备面板', () => {
  it('voiceover 关闭时不渲染', () => {
    const { container } = renderPanel({
      config: { ...CONFIG, dedupe: { ...CONFIG.dedupe, voiceover: false } },
    });
    expect(container).toBeEmptyDOMElement();
  });

  it('无产品时按钮禁用', () => {
    renderPanel({ productId: undefined });
    expect(screen.getByRole('button', { name: '准备口播转写' })).toBeDisabled();
    expect(screen.getByText(/先选择产品/)).toBeInTheDocument();
  });

  it('点击准备发送 product/config/retryFailed=false，并展示固定高度状态区', () => {
    h.mutate.mockImplementation((_: MixcutVoiceoverPrepareIn, options: PrepareOptions) => {
      options.onSuccess(PENDING);
    });
    renderPanel();

    fireEvent.click(screen.getByRole('button', { name: '准备口播转写' }));

    expect(h.mutate).toHaveBeenCalledTimes(1);
    expect(h.mutate.mock.calls[0][0]).toMatchObject({
      productId: 'prod_1',
      config: CONFIG,
      retryFailed: false,
    });
    expect(screen.getByTestId('voiceover-status').className).toContain('h-32');
    expect(screen.getByText(/每 2 秒自动刷新/)).toBeInTheDocument();
    expect(screen.getByText('10')).toBeInTheDocument();
  });

  it('pending/running 每 2 秒重发同一个 body；ready 后停止，卸载清理', () => {
    let calls = 0;
    h.mutate.mockImplementation((_: MixcutVoiceoverPrepareIn, options: PrepareOptions) => {
      calls += 1;
      options.onSuccess(calls === 1 ? PENDING : READY);
    });
    const onPrepared = vi.fn();
    const view = renderPanel({ onPrepared });

    fireEvent.click(screen.getByRole('button', { name: '准备口播转写' }));
    expect(h.mutate).toHaveBeenCalledTimes(1);
    const body = h.mutate.mock.calls[0][0];

    act(() => {
      vi.advanceTimersByTime(1999);
    });
    expect(h.mutate).toHaveBeenCalledTimes(1);
    act(() => {
      vi.advanceTimersByTime(1);
    });
    expect(h.mutate).toHaveBeenCalledTimes(2);
    expect(h.mutate.mock.calls[1][0]).toBe(body);
    expect(onPrepared).toHaveBeenCalledTimes(1);
    expect(screen.getByText('已就绪，可以提交')).toBeInTheDocument();

    act(() => {
      vi.advanceTimersByTime(6000);
    });
    expect(h.mutate).toHaveBeenCalledTimes(2);
    view.unmount();
    act(() => {
      vi.advanceTimersByTime(6000);
    });
    expect(h.mutate).toHaveBeenCalledTimes(2);
  });

  it.each([400, 503])('prepare %s 错误可见', (code) => {
    h.mutate.mockImplementation((_: unknown, options: PrepareOptions) => {
      options.onError(
        new ApiError('准备失败', code * 100, { reason: `后端原因 ${code}` }),
      );
    });
    renderPanel();

    fireEvent.click(screen.getByRole('button', { name: '准备口播转写' }));

    expect(screen.getByText('准备口播转写失败')).toBeInTheDocument();
    expect(screen.getByText(new RegExp(`后端原因 ${code}`))).toBeInTheDocument();
  });

  it('失败后可重试，body retryFailed=true', () => {
    h.mutate.mockImplementationOnce((_: unknown, options: PrepareOptions) => {
      options.onSuccess(FAILED);
    });
    renderPanel();

    fireEvent.click(screen.getByRole('button', { name: '准备口播转写' }));
    fireEvent.click(screen.getByRole('button', { name: '重试失败' }));

    expect(h.mutate).toHaveBeenCalledTimes(2);
    expect(h.mutate.mock.calls[1][0]).toMatchObject({ retryFailed: true });
  });

  it('failedAssetIds 最多展示 5 条并带「等 N 条」，noAudio 中性说明', () => {
    h.mutate.mockImplementation((_: unknown, options: PrepareOptions) => {
      options.onSuccess(
        status({
          failed: 7,
          failedAssetIds: ['a1', 'a2', 'a3', 'a4', 'a5', 'a6', 'a7'],
          noAudio: 3,
        }),
      );
    });
    renderPanel();

    fireEvent.click(screen.getByRole('button', { name: '准备口播转写' }));

    expect(screen.getByText(/a1、a2、a3、a4、a5/)).toBeInTheDocument();
    expect(screen.getByText(/等 2 条/)).toBeInTheDocument();
    expect(screen.getByText(/无音轨素材 3 条不参与口播判重/)).toBeInTheDocument();
  });
});
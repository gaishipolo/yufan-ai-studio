import { act, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type {
  MixcutOrderConfig,
  MixcutVoiceoverPrepareIn,
  MixcutVoiceoverStatusOut,
} from '@/shared/api/schema';
import { ApiError } from '@/shared/api/types';
import { MixcutVoiceoverPanel } from './MixcutVoiceoverPanel';
import { useVoiceoverPreparation } from './useVoiceoverPreparation';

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
  dedupe: { overlap: 'none', visual: false, voiceover: 'standard' },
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

function preparationOf(
  overrides: Partial<React.ComponentProps<typeof MixcutVoiceoverPanel>['preparation']> = {},
): React.ComponentProps<typeof MixcutVoiceoverPanel>['preparation'] {
  return {
    status: null,
    error: '',
    polling: false,
    pending: false,
    run: vi.fn(),
    cancel: vi.fn(),
    ...overrides,
  };
}

function renderPanel(
  overrides: Partial<React.ComponentProps<typeof MixcutVoiceoverPanel>> = {},
) {
  return render(
    <MixcutVoiceoverPanel
      productId="prod_1"
      asrEnabled
      preparation={preparationOf()}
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

describe('语音转写面板（受控）', () => {
  it('asrEnabled=false 时不渲染', () => {
    const { container } = renderPanel({ asrEnabled: false });
    expect(container).toBeEmptyDOMElement();
  });

  it('无产品时按钮禁用', () => {
    renderPanel({ productId: undefined });
    expect(screen.getByRole('button', { name: '准备语音转写' })).toBeDisabled();
    expect(screen.getByText('先选择产品，才能准备语音转写。')).toBeInTheDocument();
  });

  it('点击准备调用 run(false)，展示固定高度状态区与轮询文案', () => {
    const preparation = preparationOf({ status: PENDING, polling: true });
    renderPanel({ preparation });

    expect(screen.getByText('语音转写')).toBeInTheDocument();
    expect(
      screen.getByText('口播去重与自动字幕只使用已转写素材；未准备会少条'),
    ).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: '准备语音转写' }));

    expect(preparation.run).toHaveBeenCalledTimes(1);
    expect(preparation.run).toHaveBeenCalledWith(false);
    expect(screen.getByTestId('voiceover-status').className).toContain('h-32');
    expect(screen.getByText(/每 2 秒自动刷新/)).toBeInTheDocument();
    expect(screen.getByText('10')).toBeInTheDocument();
  });

  it('ready 显示可提交；失败时「重试失败」调用 run(true)', () => {
    const preparation = preparationOf({ status: FAILED });
    renderPanel({ preparation });

    expect(screen.getByText('有转写失败，重试后继续')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: '重试失败' }));
    expect(preparation.run).toHaveBeenCalledWith(true);
  });

  it('准备中按钮 loading/禁用由 hook pending 驱动', () => {
    renderPanel({ preparation: preparationOf({ pending: true }) });
    expect(screen.getByRole('button', { name: '准备语音转写' })).toBeDisabled();
  });

  it.each([400, 503])('prepare %s 错误由 hook 的 error 驱动', (code) => {
    renderPanel({
      preparation: preparationOf({ error: `后端原因 ${code}` }),
    });

    expect(screen.getByText('准备语音转写失败')).toBeInTheDocument();
    expect(screen.getByText(new RegExp(`后端原因 ${code}`))).toBeInTheDocument();
  });

  it('failedAssetIds 最多展示 5 条并带「等 N 条」，noAudio 中性说明', () => {
    renderPanel({
      preparation: preparationOf({
        status: status({
          failed: 7,
          failedAssetIds: ['a1', 'a2', 'a3', 'a4', 'a5', 'a6', 'a7'],
          noAudio: 3,
        }),
      }),
    });

    expect(screen.getByText(/a1、a2、a3、a4、a5/)).toBeInTheDocument();
    expect(screen.getByText(/等 2 条/)).toBeInTheDocument();
    expect(screen.getByText(/无音轨素材 3 条不参与口播判重/)).toBeInTheDocument();
  });
});

function HookHarness({
  config = CONFIG,
  productId = 'prod_1',
  frameworkId,
  onReady = vi.fn(),
}: {
  config?: MixcutOrderConfig;
  productId?: string;
  frameworkId?: string | null;
  onReady?: () => void;
}) {
  const preparation = useVoiceoverPreparation({
    productId,
    frameworkId,
    config,
    onReady,
  });
  return (
    <div>
      <button type="button" onClick={() => preparation.run(false)}>
        run
      </button>
      <button type="button" onClick={() => preparation.run(true)}>
        retry
      </button>
      <button type="button" onClick={() => preparation.cancel()}>
        cancel
      </button>
      <span data-testid="polling">{String(preparation.polling)}</span>
      <span data-testid="ready">{String(preparation.status?.ready ?? false)}</span>
      <span data-testid="total">{preparation.status?.total ?? -1}</span>
      <span data-testid="error">{preparation.error}</span>
    </div>
  );
}

describe('useVoiceoverPreparation', () => {
  it('手动 run 发送当前 body；pending 每 2s 重发同一个 body，ready 只回调一次', () => {
    let calls = 0;
    h.mutate.mockImplementation((_: MixcutVoiceoverPrepareIn, options: PrepareOptions) => {
      calls += 1;
      options.onSuccess(calls === 1 ? PENDING : READY);
    });
    const onReady = vi.fn();
    render(<HookHarness onReady={onReady} />);

    fireEvent.click(screen.getByRole('button', { name: 'run' }));
    expect(h.mutate).toHaveBeenCalledTimes(1);
    const body = h.mutate.mock.calls[0][0];
    expect(body).toMatchObject({
      productId: 'prod_1',
      config: CONFIG,
      retryFailed: false,
    });
    expect(screen.getByTestId('polling').textContent).toBe('true');

    act(() => {
      vi.advanceTimersByTime(1999);
    });
    expect(h.mutate).toHaveBeenCalledTimes(1);
    act(() => {
      vi.advanceTimersByTime(1);
    });
    expect(h.mutate).toHaveBeenCalledTimes(2);
    expect(h.mutate.mock.calls[1][0]).toBe(body);
    expect(onReady).toHaveBeenCalledTimes(1);
    expect(screen.getByTestId('ready').textContent).toBe('true');
    expect(screen.getByTestId('polling').textContent).toBe('false');

    act(() => {
      vi.advanceTimersByTime(6000);
    });
    expect(h.mutate).toHaveBeenCalledTimes(2);
    expect(onReady).toHaveBeenCalledTimes(1);
  });

  it('retry 发送 retryFailed=true', () => {
    render(<HookHarness />);
    fireEvent.click(screen.getByRole('button', { name: 'retry' }));
    expect(h.mutate.mock.calls[0][0]).toMatchObject({ retryFailed: true });
  });

  it('cancel 停止轮询，并让在途响应失效（不再回调 onReady）', () => {
    h.mutate.mockImplementation((_: unknown, options: PrepareOptions) => {
      // 先不回包：由用例在 cancel 之后手动触发
      void options;
    });
    const onReady = vi.fn();
    render(<HookHarness onReady={onReady} />);

    fireEvent.click(screen.getByRole('button', { name: 'run' }));
    const options = h.mutate.mock.calls[0][1] as PrepareOptions;

    fireEvent.click(screen.getByRole('button', { name: 'cancel' }));
    act(() => {
      vi.advanceTimersByTime(6000);
    });
    expect(h.mutate).toHaveBeenCalledTimes(1);

    act(() => options.onSuccess(READY));
    expect(onReady).not.toHaveBeenCalled();
    expect(screen.getByTestId('ready').textContent).toBe('false');
  });

  it('产品/框架/段池字段变化会清空状态并停止轮询；cutCount 之外的 limits 变化不清空', () => {
    h.mutate.mockImplementation((_: unknown, options: PrepareOptions) => {
      options.onSuccess(PENDING);
    });
    const view = render(<HookHarness />);

    fireEvent.click(screen.getByRole('button', { name: 'run' }));
    expect(screen.getByTestId('total').textContent).toBe('10');
    expect(screen.getByTestId('polling').textContent).toBe('true');

    // limits 不在候选池签名里：状态保留
    view.rerender(
      <HookHarness config={{ ...CONFIG, limits: { assetMaxUsesPerOrder: 2 } }} />,
    );
    expect(screen.getByTestId('total').textContent).toBe('10');

    // 类别变化 = 段池变化：清空状态、停止轮询
    view.rerender(
      <HookHarness
        config={{
          ...CONFIG,
          segments: [{ key: 's1', categoryId: 'cat_back', tagIds: [], folderIds: [] }],
        }}
      />,
    );
    expect(screen.getByTestId('total').textContent).toBe('-1');
    expect(screen.getByTestId('polling').textContent).toBe('false');

    // 产品变化同样清空
    h.mutate.mockImplementation((_: unknown, options: PrepareOptions) => {
      options.onSuccess(PENDING);
    });
    fireEvent.click(screen.getByRole('button', { name: 'run' }));
    expect(screen.getByTestId('total').textContent).toBe('10');
    view.rerender(<HookHarness productId="prod_2" />);
    expect(screen.getByTestId('total').textContent).toBe('-1');
    expect(screen.getByTestId('polling').textContent).toBe('false');
  });

  it('段池变化后的旧的响应不再生效', () => {
    h.mutate.mockImplementation((_: unknown, options: PrepareOptions) => {
      void options;
    });
    const onReady = vi.fn();
    const view = render(<HookHarness onReady={onReady} />);

    fireEvent.click(screen.getByRole('button', { name: 'run' }));
    const options = h.mutate.mock.calls[0][1] as PrepareOptions;

    view.rerender(
      <HookHarness
        onReady={onReady}
        config={{
          ...CONFIG,
          segments: [{ key: 's1', categoryId: 'cat_back', tagIds: [], folderIds: [] }],
        }}
      />,
    );

    act(() => options.onSuccess(READY));
    expect(onReady).not.toHaveBeenCalled();
    expect(screen.getByTestId('ready').textContent).toBe('false');
  });

  it('错误走 describeMixcutError 并停止轮询', () => {
    h.mutate.mockImplementation((_: unknown, options: PrepareOptions) => {
      options.onError(new ApiError('准备失败', 50300, { reason: '未安装 faster-whisper' }));
    });
    render(<HookHarness />);

    fireEvent.click(screen.getByRole('button', { name: 'run' }));

    expect(screen.getByTestId('error').textContent).toContain('未安装 faster-whisper');
    expect(screen.getByTestId('polling').textContent).toBe('false');
  });

  it('卸载后定时器不再重发', () => {
    h.mutate.mockImplementation((_: unknown, options: PrepareOptions) => {
      options.onSuccess(PENDING);
    });
    const view = render(<HookHarness />);
    fireEvent.click(screen.getByRole('button', { name: 'run' }));
    expect(h.mutate).toHaveBeenCalledTimes(1);

    view.unmount();
    act(() => {
      vi.advanceTimersByTime(6000);
    });
    expect(h.mutate).toHaveBeenCalledTimes(1);
  });
});
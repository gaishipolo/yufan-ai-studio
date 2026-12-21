import { useState } from 'react';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type {
  FrameBatchOut,
  FrameCandidateOut,
  SpecSlotOut,
  SpecVersionOut,
} from '@/shared/api/schema';
import { HOVER_PREVIEW_DELAY_MS } from '@/shared/ui/HoverPreview';
import { FrameSlotPanel, type FrameSlotPanelProps } from './FrameSlotPanel';
import {
  frameBatchStorageKey,
  frameSignature,
  readStoredBatchId,
} from './frameBatches';

const hoisted = vi.hoisted(() => {
  const state = {
    batch: null as FrameBatchOut | null,
    batches: [] as FrameBatchOut[],
    calls: {
      create: [] as unknown[],
      select: [] as unknown[],
      retry: [] as unknown[],
      discard: [] as string[],
    },
    impl: {
      create: null as null | ((payload: unknown) => Promise<FrameBatchOut>),
      select: null as null | ((payload: unknown) => Promise<FrameBatchOut>),
      retry: null as null | ((payload: unknown) => Promise<FrameBatchOut>),
      discard: null as null | ((batchId: string) => Promise<null>),
    },
    key: '',
    batchId: '',
  };
  return {state};
});

vi.mock('@app/entities/template-spec/api/spec.queries', () => ({
  useFrameBatch: (_key: string | null, batchId: string | null, enabled = true) => ({
    data: enabled && batchId ? hoisted.state.batch : undefined,
    isError: false,
  }),
  useFrameBatches: (_key: string | null, _version: number | null, enabled = true) => ({
    data: enabled ? hoisted.state.batches : undefined,
    isLoading: false,
  }),
  useCreateFrameBatch: (key: string) => ({
    mutateAsync: async (payload: unknown) => {
      hoisted.state.key = key;
      hoisted.state.calls.create.push(payload);
      if (!hoisted.state.impl.create) throw new Error('no create impl');
      return hoisted.state.impl.create(payload);
    },
    isPending: false,
  }),
  useSelectFrameBatch: (key: string) => ({
    mutateAsync: async (payload: unknown) => {
      hoisted.state.key = key;
      hoisted.state.calls.select.push(payload);
      if (!hoisted.state.impl.select) return hoisted.state.batch as FrameBatchOut;
      return hoisted.state.impl.select(payload);
    },
    isPending: false,
  }),
  useRetryFrameBatch: (key: string) => ({
    mutateAsync: async (payload: unknown) => {
      hoisted.state.key = key;
      hoisted.state.calls.retry.push(payload);
      if (!hoisted.state.impl.retry) return hoisted.state.batch as FrameBatchOut;
      return hoisted.state.impl.retry(payload);
    },
    isPending: false,
  }),
  useDiscardFrameBatch: (key: string) => ({
    mutateAsync: async (batchId: string) => {
      hoisted.state.key = key;
      hoisted.state.calls.discard.push(batchId);
      if (!hoisted.state.impl.discard) return null;
      return hoisted.state.impl.discard(batchId);
    },
    isPending: false,
  }),
  useFramePreview: () => ({url: 'blob:source-preview'}),
  useFrameCandidateImage: () => ({url: 'blob:candidate-image'}),
}));

const VERSION: SpecVersionOut = {
  version: 3,
  model: 'libtv-wan3-replacement',
  params: {},
  prompt: '原片 {{Mixed 1}} 主图 {{Mixed 2}} 帧 {{Mixed 3}}',
  frameCandidateCount: 3,
  frameImageModel: 'agnes-image-2.5-flash',
  slots: [
    {
      key: 'source',
      type: 'video',
      binding: 'fixed',
      assetId: 'v1',
      label: '原片',
      position: 0,
    },
    {
      key: 'hero',
      type: 'image',
      binding: 'user',
      minCount: 1,
      maxCount: 1,
      label: '主图',
      position: 1,
    },
    {
      key: 'frame_1',
      type: 'image',
      binding: 'user',
      refMode: 'mixed',
      minCount: 1,
      maxCount: 1,
      label: '帧替换',
      tagIds: [],
      position: 2,
      frame: {
        videoSlotKey: 'source',
        timeSec: 1.5,
        targetSlotKeys: ['hero'],
        prompt: '把背景换成海边',
      },
    },
  ],
};

const FRAME_SLOTS: SpecSlotOut[] = [VERSION.slots[2]];
const HERO_SLOT: SpecSlotOut = VERSION.slots[1];

function candidate(
  id: string,
  overrides: Partial<FrameCandidateOut> = {},
): FrameCandidateOut {
  return {
    id,
    frameSlotKey: 'frame_1',
    frameIndex: 0,
    candidateIndex: 0,
    status: 'succeeded',
    imageJobId: `job-${id}`,
    mimeType: 'image/png',
    sizeBytes: 100,
    width: 32,
    height: 32,
    error: '',
    attempts: 0,
    createdAt: '2026-12-16T00:00:00Z',
    updatedAt: '2026-12-16T00:00:00Z',
    ...overrides,
  };
}

function makeBatch(overrides: Partial<FrameBatchOut> = {}): FrameBatchOut {
  return {
    id: 'b1',
    specKey: 'frame-spec',
    specVersion: 3,
    status: 'succeeded',
    imageModel: 'agnes-image-2.5-flash',
    candidateCount: 3,
    ownerId: 'u1',
    error: '',
    selections: {},
    frames: [
      {
        frameSlotKey: 'frame_1',
        frameIndex: 0,
        timeSec: 1.5,
        targetSlotKeys: ['hero'],
        prompt: '把背景换成海边',
        candidates: [candidate('c1'), candidate('c2', {candidateIndex: 1})],
      },
    ],
    createdAt: '2026-12-16T00:00:00Z',
    expiresAt: '2099-01-01T00:00:00Z',
    ...overrides,
  };
}

const storageKey = frameBatchStorageKey('frame-spec', 3, frameSignature(VERSION));

function Harness({
  initialSelections = {},
  ...props
}: Partial<FrameSlotPanelProps> & {initialSelections?: Record<string, string>}) {
  const [selections, setSelections] = useState<Record<string, string>>(initialSelections);
  const [batch, setBatch] = useState<FrameBatchOut | null>(null);
  return (
    <>
      <FrameSlotPanel
        specKey="frame-spec"
        version={VERSION}
        frameSlots={FRAME_SLOTS}
        values={{hero: ['a1']}}
        missing={[]}
        frameSelections={selections}
        onFrameSelectionsChange={next => {
          selectionChanges.push(next);
          setSelections(next);
        }}
        onBatchChange={next => {
          batchChanges.push(next);
          setBatch(next);
        }}
        imageModelLabel="Agnes · Image 2.5 Flash"
        {...props}
      />
      <pre data-testid="selection">{JSON.stringify(selections)}</pre>
      <pre data-testid="batch">{batch?.id ?? ''}</pre>
    </>
  );
}

let selectionChanges: Record<string, string>[];
let batchChanges: (FrameBatchOut | null)[];

beforeEach(() => {
  sessionStorage.clear();
  selectionChanges = [];
  batchChanges = [];
  hoisted.state.batch = null;
  hoisted.state.batches = [];
  hoisted.state.calls = {create: [], select: [], retry: [], discard: []};
  hoisted.state.impl = {create: null, select: null, retry: null, discard: null};
});

describe('FrameSlotPanel：展示与生成前置', () => {
  it('展示源帧预览、目标参考图槽、帧提示词，没有批次时给生成按钮', () => {
    render(<Harness />);
    expect(screen.getByText('时间点 1.5 秒')).toBeInTheDocument();
    expect(screen.getByText(/目标参考图槽「主图」/)).toBeInTheDocument();
    expect(screen.getByText('把背景换成海边')).toBeInTheDocument();
    expect(screen.getByAltText('第 1 帧源帧预览')).toHaveAttribute(
      'src',
      'blob:source-preview',
    );
    expect(screen.getByRole('button', {name: '生成候选帧'})).toBeEnabled();
  });

  it('目标参考图槽未填或必填槽位缺失时禁用生成并说明', () => {
    const first = render(<Harness values={{}} missing={[]} />);
    expect(screen.getByText(/请先为参考图槽位「主图」选择素材/)).toBeInTheDocument();
    expect(screen.getByRole('button', {name: '生成候选帧'})).toBeDisabled();
    first.unmount();

    const second = render(<Harness values={{hero: ['a1']}} missing={[HERO_SLOT]} />);
    expect(screen.getByText(/请先填完必填槽位/)).toBeInTheDocument();
    expect(screen.getByRole('button', {name: '生成候选帧'})).toBeDisabled();
    second.unmount();
  });
});

describe('FrameSlotPanel：生成 / 轮询 / 恢复 / 选择', () => {
  it('确认框展示 N 帧 × M 张 = 总生图次数与模型，确认后 create 并写 sessionStorage', async () => {
    const user = userEvent.setup();
    const created = makeBatch({
      id: 'b-new',
      status: 'queued',
      frames: [
        {
          ...makeBatch().frames![0],
          candidates: [candidate('c1', {status: 'pending'})],
        },
      ],
    });
    hoisted.state.impl.create = async () => {
      hoisted.state.batch = created;
      return created;
    };
    render(<Harness />);

    await user.click(screen.getByRole('button', {name: '生成候选帧'}));
    const dialog = await screen.findByRole('dialog', {name: '生成候选帧？'});
    expect(dialog).toHaveTextContent('共 3 次生图');
    expect(dialog).toHaveTextContent('Agnes · Image 2.5 Flash');
    expect(dialog).toHaveTextContent('不影响个人素材库');

    await user.click(within(dialog).getByRole('button', {name: '生成候选帧'}));
    await waitFor(() =>
      expect(hoisted.state.calls.create).toEqual([
        {version: 3, slotValues: {hero: ['a1']}},
      ]),
    );
    await waitFor(() => expect(readStoredBatchId(storageKey)).toBe('b-new'));
    expect(await screen.findByText(/排队中/)).toBeInTheDocument();
    expect(hoisted.state.key).toBe('frame-spec');
    expect(batchChanges.at(-1)?.id).toBe('b-new');
  });

  it('候选单选：本地记录并调 select；服务端失败不阻断本地选择', async () => {
    const user = userEvent.setup();
    hoisted.state.batch = makeBatch();
    sessionStorage.setItem(storageKey, 'b1');
    hoisted.state.impl.select = async () => {
      throw new Error('网络抖动');
    };
    render(<Harness />);

    const target = await screen.findByRole('button', {name: '第 1 帧候选 1'});
    expect(target).toHaveAttribute('aria-pressed', 'false');
    await user.click(target);

    await waitFor(() =>
      expect(hoisted.state.calls.select).toEqual([
        {batchId: 'b1', selections: {frame_1: 'c1'}},
      ]),
    );
    expect(await screen.findByTestId('selection')).toHaveTextContent(
      '{"frame_1":"c1"}',
    );
    expect(await screen.findByRole('alert')).toHaveTextContent('同步到服务端失败');
    expect(screen.getByRole('button', {name: '第 1 帧候选 1'})).toHaveAttribute(
      'aria-pressed',
      'true',
    );
  });

  it('从 sessionStorage 的批次恢复 selections；无记录时从列表取最新未过期批次', async () => {
    const restored = makeBatch({id: 'b-stored', selections: {frame_1: 'c2'}});
    hoisted.state.batch = restored;
    sessionStorage.setItem(storageKey, 'b-stored');
    const first = render(<Harness />);
    await waitFor(() =>
      expect(screen.getByTestId('selection')).toHaveTextContent('{"frame_1":"c2"}'),
    );
    expect(selectionChanges.at(-1)).toEqual({frame_1: 'c2'});
    first.unmount();

    selectionChanges = [];
    sessionStorage.clear();
    hoisted.state.batch = null;
    const listed = makeBatch({id: 'b-list', selections: {frame_1: 'c1'}});
    hoisted.state.batches = [listed];
    hoisted.state.batch = listed;
    render(<Harness />);
    await waitFor(() => expect(readStoredBatchId(storageKey)).toBe('b-list'));
    await waitFor(() =>
      expect(screen.getByTestId('selection')).toHaveTextContent('{"frame_1":"c1"}'),
    );
  });

  it('部分失败：可重试失败候选，确认后按失败项 retry；重新生成先丢弃旧批次再 create', async () => {
    const user = userEvent.setup();
    const partial = makeBatch({
      status: 'partial',
      frames: [
        {
          ...makeBatch().frames![0],
          candidates: [
            candidate('c1'),
            candidate('c2', {candidateIndex: 1, status: 'failed', attempts: 0}),
          ],
        },
      ],
    });
    hoisted.state.batch = partial;
    sessionStorage.setItem(storageKey, 'b1');
    hoisted.state.impl.retry = async () => {
      const updated = makeBatch({status: 'running'});
      hoisted.state.batch = updated;
      return updated;
    };
    render(<Harness />);
    expect(await screen.findByText(/部分候选生成失败/)).toBeInTheDocument();

    await user.click(screen.getByRole('button', {name: /重试失败项（1）/}));
    const retryDialog = await screen.findByRole('dialog', {name: '重试失败候选？'});
    await user.click(within(retryDialog).getByRole('button', {name: '重试失败项'}));
    await waitFor(() =>
      expect(hoisted.state.calls.retry).toEqual([
        {batchId: 'b1', candidateIds: ['c2']},
      ]),
    );

    const regenerated = makeBatch({id: 'b2', status: 'succeeded'});
    hoisted.state.impl.discard = async () => null;
    hoisted.state.impl.create = async () => {
      hoisted.state.batch = regenerated;
      return regenerated;
    };
    await user.click(screen.getByRole('button', {name: '重新生成'}));
    const regenDialog = await screen.findByRole('dialog', {name: '重新生成候选帧？'});
    await user.click(within(regenDialog).getByRole('button', {name: '重新生成'}));
    await waitFor(() => expect(hoisted.state.calls.discard).toEqual(['b1']));
    await waitFor(() => expect(readStoredBatchId(storageKey)).toBe('b2'));
  });

  it('丢弃：确认后 DELETE、清 sessionStorage 与选择并提示', async () => {
    const user = userEvent.setup();
    hoisted.state.batch = makeBatch();
    sessionStorage.setItem(storageKey, 'b1');
    hoisted.state.impl.discard = async () => null;
    render(<Harness initialSelections={{frame_1: 'c1'}} />);
    await screen.findByRole('button', {name: '第 1 帧候选 1'});

    await user.click(screen.getByRole('button', {name: '丢弃'}));
    const dialog = await screen.findByRole('dialog', {name: '丢弃候选批次？'});
    await user.click(within(dialog).getByRole('button', {name: '丢弃'}));

    await waitFor(() => expect(hoisted.state.calls.discard).toEqual(['b1']));
    await waitFor(() => expect(readStoredBatchId(storageKey)).toBeNull());
    expect(await screen.findByTestId('selection')).toHaveTextContent('{}');
    expect(await screen.findByText('已丢弃当前候选批次')).toBeInTheDocument();
  });

  it('过期批次：禁用候选选择并提示已过期', async () => {
    hoisted.state.batch = makeBatch({
      id: 'b-expired',
      expiresAt: '2020-01-01T00:00:00Z',
    });
    sessionStorage.setItem(storageKey, 'b-expired');
    render(<Harness initialSelections={{frame_1: 'c1'}} />);

    expect(await screen.findByText(/已过期/)).toBeInTheDocument();
    expect(screen.getByRole('button', {name: '第 1 帧候选 1'})).toBeDisabled();
    expect(screen.getByRole('button', {name: '第 1 帧候选 2'})).toBeDisabled();
    await waitFor(() =>
      expect(screen.getByTestId('selection')).toHaveTextContent('{}'),
    );
    expect(batchChanges.at(-1)).toBeNull();
  });
});

describe('FrameSlotPanel · 候选帧悬浮大图', () => {
  function renderWithBatch(batch = makeBatch(), initialSelections: Record<string, string> = {}) {
    hoisted.state.batch = batch;
    sessionStorage.setItem(storageKey, batch.id);
    render(<Harness initialSelections={initialSelections} />);
    return screen.getByRole('button', {name: '第 1 帧候选 1'});
  }

  it('悬停候选缩略图延迟后浮出大图，移开就撤掉', async () => {
    vi.useFakeTimers();
    try {
      const thumb = renderWithBatch();
      expect(screen.queryByAltText('第 1 帧候选 1')).not.toBeInTheDocument();

      fireEvent.mouseEnter(thumb, {clientX: 200, clientY: 200});
      /* 延迟没到之前不出图（快速划过不闪烁） */
      await vi.advanceTimersByTimeAsync(HOVER_PREVIEW_DELAY_MS - 1);
      expect(screen.queryByAltText('第 1 帧候选 1')).not.toBeInTheDocument();
      await vi.advanceTimersByTimeAsync(1);
      const preview = screen.getByAltText('第 1 帧候选 1');
      expect(preview).toHaveAttribute('src', 'blob:candidate-image');
      expect(document.querySelector('.pointer-events-none')).not.toBeNull();

      fireEvent.mouseLeave(thumb);
      expect(screen.queryByAltText('第 1 帧候选 1')).not.toBeInTheDocument();
    } finally {
      vi.useRealTimers();
    }
  });

  it('浮层出现后点缩略图仍然触发选择', async () => {
    vi.useFakeTimers();
    try {
      const thumb = renderWithBatch();
      fireEvent.mouseEnter(thumb, {clientX: 200, clientY: 200});
      await vi.advanceTimersByTimeAsync(HOVER_PREVIEW_DELAY_MS);
      expect(screen.getByAltText('第 1 帧候选 1')).toBeInTheDocument();
      fireEvent.click(thumb);
      expect(hoisted.state.calls.select).toEqual([
        {batchId: 'b1', selections: {frame_1: 'c1'}},
      ]);
    } finally {
      vi.useRealTimers();
    }
  });

  it('鼠标快速划过不出图', async () => {
    vi.useFakeTimers();
    try {
      const thumb = renderWithBatch();
      fireEvent.mouseEnter(thumb, {clientX: 200, clientY: 200});
      await vi.advanceTimersByTimeAsync(HOVER_PREVIEW_DELAY_MS - 50);
      fireEvent.mouseLeave(thumb);
      await vi.advanceTimersByTimeAsync(HOVER_PREVIEW_DELAY_MS);
      expect(screen.queryByAltText('第 1 帧候选 1')).not.toBeInTheDocument();
    } finally {
      vi.useRealTimers();
    }
  });

  it('过期批次的候选不出悬浮大图', async () => {
    vi.useFakeTimers();
    try {
      const thumb = renderWithBatch(
        makeBatch({id: 'b-expired', expiresAt: '2020-01-01T00:00:00Z'}),
        {frame_1: 'c1'},
      );
      fireEvent.mouseEnter(thumb, {clientX: 200, clientY: 200});
      await vi.advanceTimersByTimeAsync(HOVER_PREVIEW_DELAY_MS);
      expect(screen.queryByAltText('第 1 帧候选 1')).not.toBeInTheDocument();
    } finally {
      vi.useRealTimers();
    }
  });

  it('悬停源帧预览图也浮出大图，移开就撤掉', async () => {
    vi.useFakeTimers();
    try {
      render(<Harness />);
      const thumb = screen.getByAltText('第 1 帧源帧预览');
      const wrapper = thumb.parentElement?.parentElement;
      expect(wrapper).not.toBeNull();
      expect(screen.queryByAltText('第 1 帧源帧')).not.toBeInTheDocument();

      fireEvent.mouseEnter(wrapper as Element, {clientX: 200, clientY: 200});
      await vi.advanceTimersByTimeAsync(HOVER_PREVIEW_DELAY_MS);
      const preview = screen.getByAltText('第 1 帧源帧');
      expect(preview).toHaveAttribute('src', 'blob:source-preview');

      fireEvent.mouseLeave(wrapper as Element);
      expect(screen.queryByAltText('第 1 帧源帧')).not.toBeInTheDocument();
    } finally {
      vi.useRealTimers();
    }
  });
});



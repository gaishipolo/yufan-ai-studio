import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { SpecSlotIn } from '@/shared/api/schema';
import type { ModelSpec } from '@/entities/model/model/types';
import { FrameSwapModal, type FrameSwapModalProps } from './FrameSwapModal';
import type { FrameDraft } from './frameSwap';

const hoisted = vi.hoisted(() => ({
  frame: vi.fn(),
  mediaUrl: 'blob:video-stream',
  detail: {data: {durationSec: 5} as {durationSec?: number} | null},
}));

vi.mock('@/entities/library/api/library.api', () => ({
  libraryApi: {
    frame: hoisted.frame,
  },
}));

vi.mock('@/entities/library/api/library.queries', () => ({
  useLibraryMedia: () => ({url: hoisted.mediaUrl, isLoading: false}),
  useLibraryDetail: () => ({data: hoisted.detail.data, isLoading: false}),
}));

const MODELS: ModelSpec[] = [
  {
    id: 'agnes-image-2.5-flash',
    label: 'Agnes · Image 2.5 Flash',
    capability: 'image',
    provider: 'agnes',
    paramSchema: {},
    isDefault: true,
  },
  {
    id: 'gpt-image-2',
    label: 'GPT Image 2',
    capability: 'image',
    provider: 'grsai',
    paramSchema: {},
    isDefault: false,
  },
];

const VIDEO_SLOT: SpecSlotIn = {
  key: 'source',
  type: 'video',
  binding: 'fixed',
  assetId: 'v-1',
  label: '原片',
  position: 0,
};

const IMAGE_SLOTS: SpecSlotIn[] = [
  {key: 'hero', type: 'image', binding: 'user', minCount: 1, maxCount: 1, label: '主图', position: 1},
  {key: 'note', type: 'image', binding: 'user', minCount: 1, maxCount: 1, label: '细节', position: 2},
  {key: 'pinned', type: 'image', binding: 'fixed', assetId: 'a-1', label: '固定图', position: 3},
  {key: 'clip', type: 'video', binding: 'user', label: '视频槽', position: 4},
  {
    key: 'frame_1',
    type: 'image',
    binding: 'user',
    refMode: 'mixed',
    minCount: 1,
    maxCount: 1,
    label: '帧替换',
    position: 5,
    frame: {videoSlotKey: 'source', timeSec: 1, targetSlotKeys: ['hero'], prompt: '旧帧'},
  },
];

const EXISTING_FRAME: FrameDraft = {
  key: 'frame_1',
  videoSlotKey: 'source',
  timeSec: 1,
  targetSlotKeys: ['hero'],
  prompt: '旧帧',
  previewUrl: 'blob:existing',
};

let objectUrlSeq = 0;

beforeEach(() => {
  objectUrlSeq = 0;
  hoisted.frame.mockReset();
  hoisted.frame.mockImplementation(() => Promise.resolve(new Blob(['jpeg'])));
  hoisted.detail.data = {durationSec: 5};
  Object.defineProperty(URL, 'createObjectURL', {
    configurable: true,
    writable: true,
    value: vi.fn(() => `blob:frame-${++objectUrlSeq}`),
  });
  Object.defineProperty(URL, 'revokeObjectURL', {
    configurable: true,
    writable: true,
    value: vi.fn(),
  });
});

function renderModal(overrides: Partial<FrameSwapModalProps> = {}) {
  const onSave = vi.fn();
  const onClose = vi.fn();
  const props: FrameSwapModalProps = {
    open: true,
    onClose,
    videoSlots: [VIDEO_SLOT],
    imageSlots: IMAGE_SLOTS,
    frames: [],
    candidateCount: 3,
    imageModel: '',
    models: MODELS,
    onSave,
    ...overrides,
  };
  const view = render(<FrameSwapModal {...props} />);
  return {onSave, onClose, view};
}

describe('截帧换元素弹窗', () => {
  it('截帧按当前时间点取图、追加预览行，填好后保存回调含候选数与模型', async () => {
    const user = userEvent.setup();
    const {onSave} = renderModal();

    const video = screen.getByLabelText('参考视频') as HTMLVideoElement;
    expect(video).toHaveAttribute('src', 'blob:video-stream');
    Object.defineProperty(video, 'currentTime', {configurable: true, value: 1.234});
    fireEvent.timeUpdate(video);

    await user.click(screen.getByRole('button', {name: '截帧'}));
    await waitFor(() => expect(hoisted.frame).toHaveBeenCalledWith('v-1', 1.23));
    const row = await screen.findByText('1 / 3 帧');
    expect(row).toBeInTheDocument();
    const preview = screen.getByAltText('第 1 帧预览');
    expect(preview).toHaveAttribute('src', 'blob:frame-1');

    await user.click(screen.getByRole('button', {name: '第 1 帧目标参考图槽'}));
    await user.click(screen.getByRole('checkbox', {name: '主图'}));
    await user.click(screen.getByRole('button', {name: '第 1 帧目标参考图槽'}));
    await user.type(screen.getByLabelText('第 1 帧提示词'), '把背景换成海边');
    const countInput = screen.getByLabelText('候选数');
    await user.clear(countInput);
    await user.type(countInput, '4');
    await user.selectOptions(screen.getByLabelText('帧生图模型'), 'gpt-image-2');
    await user.click(screen.getByRole('button', {name: '保存'}));

    expect(onSave).toHaveBeenCalledTimes(1);
    expect(onSave).toHaveBeenCalledWith({
      videoSlotKey: 'source',
      candidateCount: 4,
      imageModel: 'gpt-image-2',
      frames: [
        {
          videoSlotKey: 'source',
          timeSec: 1.23,
          targetSlotKeys: ['hero'],
          prompt: '把背景换成海边',
        },
      ],
    });
  });

  it('首帧取 0 秒，尾帧取 duration - 0.1 秒', async () => {
    const user = userEvent.setup();
    renderModal();

    await user.click(screen.getByRole('button', {name: '首帧'}));
    await waitFor(() => expect(hoisted.frame).toHaveBeenNthCalledWith(1, 'v-1', 0));

    await user.click(screen.getByRole('button', {name: '尾帧'}));
    await waitFor(() => expect(hoisted.frame).toHaveBeenNthCalledWith(2, 'v-1', 4.9));
    expect(await screen.findByText('2 / 3 帧')).toBeInTheDocument();
  });

  it('目标参考图槽多选只列 image + user + 非帧槽，并按选择顺序回传', async () => {
    const user = userEvent.setup();
    const {onSave} = renderModal({frames: [EXISTING_FRAME]});

    await user.click(screen.getByRole('button', {name: '第 1 帧目标参考图槽'}));
    expect(screen.getByRole('checkbox', {name: '主图'})).toBeInTheDocument();
    expect(screen.getByRole('checkbox', {name: '细节'})).toBeInTheDocument();
    expect(screen.queryByRole('checkbox', {name: '固定图'})).toBeNull();
    expect(screen.queryByRole('checkbox', {name: '视频槽'})).toBeNull();
    expect(screen.queryByRole('checkbox', {name: '帧替换'})).toBeNull();

    /* 先取消原来的主图，再按「细节 → 主图」顺序勾选 */
    await user.click(screen.getByRole('checkbox', {name: '主图'}));
    await user.click(screen.getByRole('checkbox', {name: '细节'}));
    await user.click(screen.getByRole('checkbox', {name: '主图'}));
    await user.click(screen.getByRole('button', {name: '第 1 帧目标参考图槽'}));

    expect(screen.getByText(/图2 = 细节；图3 = 主图/)).toBeInTheDocument();
    await user.click(screen.getByRole('button', {name: '保存'}));
    expect(onSave).toHaveBeenCalledWith(
      expect.objectContaining({
        frames: [
          expect.objectContaining({
            key: 'frame_1',
            targetSlotKeys: ['note', 'hero'],
          }),
        ],
      }),
    );
  });

  it('达到 3 帧上限后截帧按钮禁用并给出说明', async () => {
    const user = userEvent.setup();
    const threeFrames: FrameDraft[] = [1, 2, 3].map((timeSec, index) => ({
      key: `frame_${index + 1}`,
      videoSlotKey: 'source',
      timeSec,
      targetSlotKeys: ['hero'],
      prompt: `帧 ${index + 1}`,
      previewUrl: `blob:existing-${index}`,
    }));
    renderModal({frames: threeFrames});

    expect(screen.getByText(/最多 3 帧/)).toBeInTheDocument();
    for (const name of ['截帧', '首帧', '尾帧']) {
      expect(screen.getByRole('button', {name})).toBeDisabled();
    }
    await user.click(screen.getByRole('button', {name: '首帧'}));
    expect(hoisted.frame).not.toHaveBeenCalled();
  });

  it('校验错误：未选目标槽 / 未填提示词时不回调', async () => {
    const user = userEvent.setup();
    const {onSave} = renderModal();
    await user.click(screen.getByRole('button', {name: '首帧'}));
    await screen.findByText('1 / 3 帧');

    await user.click(screen.getByRole('button', {name: '保存'}));
    expect(onSave).not.toHaveBeenCalled();
    expect(await screen.findByRole('alert')).toHaveTextContent('目标参考图槽');

    await user.click(screen.getByRole('button', {name: '第 1 帧目标参考图槽'}));
    await user.click(screen.getByRole('checkbox', {name: '主图'}));
    await user.click(screen.getByRole('button', {name: '第 1 帧目标参考图槽'}));
    await user.click(screen.getByRole('button', {name: '保存'}));
    expect(onSave).not.toHaveBeenCalled();
    expect(await screen.findByRole('alert')).toHaveTextContent('提示词');
  });

  it('没有可用的生图模型时提示并禁用保存', () => {
    renderModal({models: []});
    expect(screen.getByRole('alert')).toHaveTextContent('暂无可用生图模型');
    expect(screen.getByRole('button', {name: '保存'})).toBeDisabled();
    expect(screen.getByLabelText('帧生图模型')).toBeDisabled();
  });

  it('没有固定视频槽 / 图片参考槽时给出提示并禁用保存', () => {
    const first = renderModal({videoSlots: []});
    expect(screen.getByRole('alert')).toHaveTextContent('固定参考视频槽');
    expect(screen.getByRole('button', {name: '保存'})).toBeDisabled();
    first.view.unmount();

    renderModal({imageSlots: [IMAGE_SLOTS[4]]});
    expect(screen.getByRole('alert')).toHaveTextContent('图片参考槽');
    expect(screen.getByRole('button', {name: '保存'})).toBeDisabled();
  });

  it('0 帧保存 = 清空配置，需二次确认后才回调', async () => {
    const user = userEvent.setup();
    const {onSave} = renderModal();
    await user.click(screen.getByRole('button', {name: '保存'}));
    expect(onSave).not.toHaveBeenCalled();
    expect(screen.getByRole('dialog', {name: '清空帧替换配置？'})).toBeInTheDocument();

    await user.click(screen.getByRole('button', {name: '清空并保存'}));
    expect(onSave).toHaveBeenCalledWith({
      videoSlotKey: 'source',
      candidateCount: 3,
      imageModel: 'agnes-image-2.5-flash',
      frames: [],
    });
  });

  it('编辑已有帧时保留 key 并回传更新后的字段，共用目标槽有提示', async () => {
    const user = userEvent.setup();
    const second: FrameDraft = {
      key: 'frame_2',
      videoSlotKey: 'source',
      timeSec: 2,
      targetSlotKeys: ['hero'],
      prompt: '第二帧',
      previewUrl: 'blob:existing-2',
    };
    const {onSave} = renderModal({frames: [EXISTING_FRAME, second]});

    expect(screen.getByText(/与第 2 帧共用/)).toBeInTheDocument();
    const prompt = screen.getByLabelText('第 1 帧提示词');
    await user.clear(prompt);
    await user.type(prompt, '新背景');
    await user.click(screen.getByRole('button', {name: '保存'}));

    expect(onSave).toHaveBeenCalledWith(
      expect.objectContaining({
        frames: [
          expect.objectContaining({key: 'frame_1', prompt: '新背景', targetSlotKeys: ['hero']}),
          expect.objectContaining({key: 'frame_2', prompt: '第二帧'}),
        ],
      }),
    );
  });

  it('多视频槽时出现视频槽选择，换槽只显示该视频的帧', async () => {
    const user = userEvent.setup();
    const otherVideo: SpecSlotIn = {
      key: 'source2',
      type: 'video',
      binding: 'fixed',
      assetId: 'v-2',
      label: '副原片',
      position: 6,
    };
    const otherFrame: FrameDraft = {
      key: 'frame_2',
      videoSlotKey: 'source2',
      timeSec: 3,
      targetSlotKeys: ['hero'],
      prompt: '副视频帧',
      previewUrl: 'blob:existing-other',
    };
    const {onSave} = renderModal({
      videoSlots: [VIDEO_SLOT, otherVideo],
      frames: [EXISTING_FRAME, otherFrame],
    });
    expect(screen.getByLabelText('参考视频槽')).toHaveValue('source');
    await user.selectOptions(screen.getByLabelText('参考视频槽'), 'source2');
    expect(screen.getByLabelText('第 1 帧提示词')).toHaveValue('副视频帧');

    await user.click(screen.getByRole('button', {name: '保存'}));
    expect(onSave).toHaveBeenCalledWith(
      expect.objectContaining({
        videoSlotKey: 'source2',
        frames: [expect.objectContaining({key: 'frame_2', prompt: '副视频帧'})],
      }),
    );
  });

  it('已有帧没有 previewUrl 时打开弹窗自动取预览图，改时间点重新取图', async () => {
    const user = userEvent.setup();
    const legacy: FrameDraft = {
      key: 'frame_1',
      videoSlotKey: 'source',
      timeSec: 2,
      targetSlotKeys: ['hero'],
      prompt: '旧帧',
    };
    renderModal({frames: [legacy]});

    await waitFor(() => expect(hoisted.frame).toHaveBeenCalledWith('v-1', 2));
    const preview = screen.getByAltText('第 1 帧预览');
    await waitFor(() => expect(preview).toHaveAttribute('src', 'blob:frame-1'));

    hoisted.frame.mockClear();
    const timeInput = screen.getByLabelText('第 1 帧时间点（秒）');
    await user.clear(timeInput);
    await user.type(timeInput, '3.5');
    await waitFor(() => expect(hoisted.frame).toHaveBeenCalledWith('v-1', 3.5));
  });

  it('候选数自由输入 1-5：超过 5 变 5、低于 1 变 1、清空失焦回默认 1，越界初值按夹取后显示', async () => {
    const user = userEvent.setup();
    const clamped = renderModal({frames: [EXISTING_FRAME], candidateCount: 0});
    const input = screen.getByLabelText('候选数') as HTMLInputElement;
    expect(input).toHaveValue(1);
    clamped.view.unmount();

    const {onSave} = renderModal({frames: [EXISTING_FRAME]});
    const count = screen.getByLabelText('候选数') as HTMLInputElement;
    await user.clear(count);
    await user.type(count, '9');
    expect(count).toHaveValue(5);

    await user.clear(count);
    await user.type(count, '0');
    expect(count).toHaveValue(1);

    await user.clear(count);
    fireEvent.blur(count);
    expect(count).toHaveValue(1);

    await user.click(screen.getByRole('button', {name: '保存'}));
    expect(onSave).toHaveBeenCalledWith(expect.objectContaining({candidateCount: 1}));
  });
});

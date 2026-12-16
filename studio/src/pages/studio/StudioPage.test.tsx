import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import type { ReactNode } from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { LibraryAssetOut } from '@/shared/api/schema';
import { LIBRARY_ASSET_DRAG_TYPE, type LibraryAssetDrag } from '@/shared/lib/libraryDrag';
import type { ModelSpec } from '@/entities/model/model/types';
import StudioPage from './StudioPage';

/* restoreMocks: true 会把 vi.fn 的实现也清掉，所以每个 beforeEach 都要重设 */
const {
  modelsMock,
  mutateMock,
  toastMock,
  uploadMock,
  selectionMock,
  navigateMock,
  recentTasksMock,
  libtvQueueMock,
  outputUrlMock,
  locationStateMock,
} = vi.hoisted(() => ({
  modelsMock: vi.fn(),
  mutateMock: vi.fn(),
  toastMock: vi.fn(),
  uploadMock: vi.fn(),
  selectionMock: vi.fn(),
  navigateMock: vi.fn(),
  recentTasksMock: vi.fn(),
  libtvQueueMock: vi.fn(),
  outputUrlMock: vi.fn(),
  locationStateMock: vi.fn(),
}));

/* Link 也要 mock：页头右侧「全部 →」是站内跳转，
   mock 里给个真 anchor，用例还能顺手验 href。 */
vi.mock('react-router-dom', () => ({
  useNavigate: () => navigateMock,
  useLocation: () => ({ pathname: '/studio', state: locationStateMock() }),
  Link: ({ to, children, ...rest }: { to: string; children?: ReactNode }) => (
    <a href={to} {...rest}>
      {children}
    </a>
  ),
}));

vi.mock('@/entities/task/api/task.queries', () => ({
  useCreateTask: () => ({ mutate: mutateMock, isPending: false }),
  useTaskList: recentTasksMock,
  useTaskOutputUrl: outputUrlMock,
  // 预览弹窗自己取详情、发几个写操作：给同形状的空实现，别让整页崩
  useTaskDetail: () => ({ data: undefined, isLoading: false }),
  useRetryTask: () => ({ mutate: vi.fn(), isPending: false }),
  useToggleFavorite: () => ({ mutate: vi.fn(), isPending: false }),
  useDesubtitle: () => ({ mutate: vi.fn(), isPending: false }),
  useCancelTask: () => ({ mutate: vi.fn(), isPending: false }),
}));

vi.mock('@/entities/libtv/api/libtv.queries', () => ({
  useLibtvQueue: libtvQueueMock,
}));

// 目录里的时长/比例选项用真实派生函数：要验的正是「选项来自模型 schema」
vi.mock('@/entities/model/api/model.queries', async (importOriginal) => ({
  ...((await importOriginal()) as Record<string, unknown>),
  useModels: modelsMock,
}));

vi.mock('@/entities/shot/api/shot.api', () => ({
  useShots: () => ({ data: { items: [] } }),
}));

// 参考图先传素材库再提交 id；悬浮栏的候选列表也走这条 mock
vi.mock('@/entities/library/api/library.queries', () => ({
  useUploadAsset: () => ({ mutateAsync: uploadMock, isPending: false }),
  useLibrarySelectionInfinite: selectionMock,
  useLibraryTags: () => ({ data: [] }),
  // TextRefPicker 里的 LibraryPicker 只有打开才挂载，这里备一个空结果即可
  useLibrarySelection: () => ({ data: { items: [], total: 0 }, isPending: false }),
}));

vi.mock('@/shared/access/use-access', () => ({ useCan: () => true }));

vi.mock('@/shared/lib/toast', async (importOriginal) => ({
  ...((await importOriginal()) as Record<string, unknown>),
  toast: toastMock,
}));

/**
 * 纯文生视频模型：paramSchema 只有时长与画幅两个键，且**不声明参考素材**
 * （`maxReferences=0`）—— 前端据此整块不画参考区。
 *
 * **没有 `stylePreset`** —— 这是这一轮改动的要害：以前工作台写死了
 * 「时长 / 画幅 / 风格预设」三件套，而风格预设所有模型都没声明，
 * 于是提交必定 400（`模型 ... 没有声明风格预设（stylePreset）`）。
 */
function videoModel(overrides: Partial<ModelSpec> = {}): ModelSpec {
  return {
    id: 'seedance-2.5',
    label: 'Seedance 2.5',
    capability: 'video',
    provider: 'echo',
    description: '720P 文生视频，4-12 秒',
    isDefault: true,
    maxReferences: 0,
    paramSchema: {
      durationSec: { type: 'int', min: 4, max: 12, step: 1, default: 5 },
      aspectRatio: { type: 'enum', options: ['9:16', '16:9', '1:1'], default: '16:9' },
    },
    ...overrides,
  };
}

const KLING = videoModel({
  id: 'kling-2.1',
  label: '可灵 2.1',
  isDefault: false,
  description: '',
  paramSchema: {
    durationSec: { type: 'int', min: 5, max: 10, step: 1, default: 5 },
    aspectRatio: { type: 'enum', options: ['9:16'], default: '9:16' },
  },
});

/**
 * Agnes 视频的真实声明（2026-11-22 起）：收参考图与参考音频，
 * 上限是 5 张图 + 3 段音频（合计 8 份）。
 */
const AGNES_VIDEO = videoModel({
  id: 'agnes-video-2.5-flash',
  label: 'Agnes Video 2.5 Flash',
  provider: 'agnes_video',
  isDefault: false,
  description: '720P 文生视频，支持参考图与参考音频',
  maxReferences: 8,
  referenceKinds: ['image', 'audio'],
  // 与真实后端一致：总数 8 = 图 5 + 音频 3
  referenceLimits: { image: { maxCount: 5 }, audio: { maxCount: 3 } },
});

/** LibTV 那样声明了计费模式的模型（`drivers/libtv.py` 的真实形状）。 */
const LIBTV = videoModel({
  id: 'libtv-wan3-replacement',
  label: 'LibTV · 720P 视频替换',
  provider: 'libtv',
  isDefault: false,
  description: '',
  maxReferences: 5,
  referenceKinds: ['image', 'video', 'audio'],
  paramSchema: {
    durationSec: { type: 'int', min: 2, max: 30, step: 1, default: 5 },
    aspectRatio: { type: 'enum', options: ['9:16', '16:9', '1:1'], default: '9:16' },
    billingMode: {
      type: 'enum',
      options: ['free', 'credits'],
      default: 'free',
      label: '计费模式',
      userSelectable: true,
      description: '免费队列（较慢，不扣积分）/ 积分加速（更快，消耗账号积分）。',
    },
  },
});

function libraryAsset(id: string, name: string): LibraryAssetOut {
  return {
    id,
    name,
    kind: 'image',
    origin: 'upload',
    ownerId: 'u-1',
    visibility: 'personal',
    state: 'active',
    createdAt: '2026-11-01T00:00:00Z',
    coverUrl: `/cover/${id}.png`,
  };
}

const LIBRARY_ITEMS = [libraryAsset('lib-1', '角色参考图'), libraryAsset('lib-2', '场景参考图')];

function setSelection(items: LibraryAssetOut[] = LIBRARY_ITEMS) {
  selectionMock.mockReturnValue({
    data: { pages: [{ items, total: items.length, page: 1, pageSize: 24 }] },
    isPending: false,
    isError: false,
    hasNextPage: false,
    isFetchingNextPage: false,
    refetch: vi.fn(),
  } as never);
}

function dragData(asset: LibraryAssetDrag) {
  return {
    types: [LIBRARY_ASSET_DRAG_TYPE],
    effectAllowed: 'all',
    dropEffect: 'none',
    setData: vi.fn(),
    getData: () => JSON.stringify(asset),
  };
}

function dropOn(element: HTMLElement, asset: LibraryAssetDrag) {
  const dataTransfer = dragData(asset);
  fireEvent.dragOver(element, { dataTransfer });
  fireEvent.drop(element, { dataTransfer });
}

const prompt = () => screen.getByPlaceholderText(/超市抢购场景/);
// 单类模型叫「参考图投放区」，多类模型叫「参考素材投放区」——两种都认，
// 免得到处再写一遍「这个用例用的是哪类模型」
const dropZone = () => screen.getByRole('group', { name: /参考(图|素材)投放区/ });
const openLibrary = () => fireEvent.click(screen.getByRole('button', { name: '素材库' }));

/** 隐藏的 file input 直接塞文件：`userEvent.upload` 会因 `display:none` 拒绝交互 */
const pick = (files: File[]) => {
  fireEvent.change(screen.getByLabelText(/上传参考(图|素材)/), { target: { files } });
};

/**
 * 图片素材的按钮名：单类模型是「移除参考图 n」，多类模型是「移除图 n」。
 *
 * 用正则而不是写死一种：改文案时不该连带改十几处断言，那样每次都是
 * 「测试跟着实现走」——它就不再是守卫了。
 */
const imageItem = (n: number) => new RegExp(`移除(参考)?图 ${n}`);
const removeImage = (n: number) => screen.getByRole('button', { name: imageItem(n) });
const findRemoveImage = (n: number) =>
  screen.findByRole('button', { name: imageItem(n) });
const queryRemoveImage = (n: number) => screen.queryByRole('button', { name: imageItem(n) });
const png = (name: string) => new File([new Uint8Array([1, 2, 3])], name, { type: 'image/png' });

beforeEach(() => {
  modelsMock.mockReset();
  mutateMock.mockReset();
  toastMock.mockReset();
  uploadMock.mockReset();
  selectionMock.mockReset();
  navigateMock.mockReset();
  recentTasksMock.mockReset();
  libtvQueueMock.mockReset();
  outputUrlMock.mockReset();
  outputUrlMock.mockReturnValue({ data: null });
  locationStateMock.mockReset();
  locationStateMock.mockReturnValue(null);
  modelsMock.mockReturnValue([videoModel()]);
  recentTasksMock.mockReturnValue({ data: { items: [], total: 0 } });
  libtvQueueMock.mockReturnValue({ data: { items: [] } });
  setSelection();
});

describe('StudioPage · 参考图（与生图页同一条通道）', () => {
  it('本地上传后按顺序把素材 id 下发给任务', async () => {
    uploadMock.mockResolvedValueOnce({ id: 'a-1', name: 'a.png', previewUrl: '/p/1' });
    uploadMock.mockResolvedValueOnce({ id: 'a-2', name: 'b.png', url: '/u/2' });
    modelsMock.mockReturnValue([videoModel({ maxReferences: 2 })]);
    render(<StudioPage />);

    pick([png('a.png'), png('b.png')]);
    await findRemoveImage(2);

    fireEvent.change(prompt(), { target: { value: '角色走进场景' } });
    fireEvent.click(screen.getByRole('button', { name: '生成视频任务' }));

    // 顺序即语义：多图合成时提示词里的「第一张」指的就是这个顺序
    expect(mutateMock.mock.calls[0][0].referenceLibraryIds).toEqual(['a-1', 'a-2']);
  });

  it('从素材库点「＋」加入，不重复上传一份', () => {
    modelsMock.mockReturnValue([videoModel({ maxReferences: 2 })]);
    render(<StudioPage />);
    openLibrary();

    fireEvent.click(screen.getByRole('button', { name: '加入参考图：角色参考图' }));
    fireEvent.change(prompt(), { target: { value: '照着这张拍' } });
    fireEvent.click(screen.getByRole('button', { name: '生成视频任务' }));

    expect(mutateMock.mock.calls[0][0].referenceLibraryIds).toEqual(['lib-1']);
    expect(uploadMock).not.toHaveBeenCalled();
  });

  it('拖进参考图区即加入，落下顺序就是提交顺序', () => {
    modelsMock.mockReturnValue([videoModel({ maxReferences: 2 })]);
    render(<StudioPage />);

    dropOn(dropZone(), { id: 'lib-2', name: '场景参考图', url: '/cover/lib-2.png' });
    dropOn(dropZone(), { id: 'lib-1', name: '角色参考图', url: '/cover/lib-1.png' });

    fireEvent.change(prompt(), { target: { value: '把角色放进场景' } });
    fireEvent.click(screen.getByRole('button', { name: '生成视频任务' }));

    expect(mutateMock.mock.calls[0][0].referenceLibraryIds).toEqual(['lib-2', 'lib-1']);
  });

  it('同一张拖两次只算一张，不白占名额', () => {
    modelsMock.mockReturnValue([videoModel({ maxReferences: 2 })]);
    render(<StudioPage />);
    const asset = { id: 'lib-1', name: '角色参考图', url: '' };

    dropOn(dropZone(), asset);
    dropOn(dropZone(), asset);

    expect(removeImage(1)).toBeInTheDocument();
    expect(queryRemoveImage(2)).toBeNull();
  });

  it('上限由模型声明决定：声明 2 张就只给 2 格', async () => {
    uploadMock.mockResolvedValueOnce({ id: 'a-1', name: 'a.png', url: '/u/1' });
    uploadMock.mockResolvedValueOnce({ id: 'a-2', name: 'b.png', url: '/u/2' });
    modelsMock.mockReturnValue([videoModel({ maxReferences: 2 })]);
    render(<StudioPage />);

    expect(screen.getByText(/最多 2 张，已选 0/)).toBeInTheDocument();
    pick([png('a.png'), png('b.png')]);
    await findRemoveImage(2);

    // 满员后不再给添加入口，拖动也接不住
    expect(screen.getByText(/最多 2 张，已选 2/)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: '添加' })).toBeNull();
    dropOn(dropZone(), { id: 'lib-2', name: '场景参考图', url: '' });
    expect(queryRemoveImage(3)).toBeNull();
  });

  it('模型没声明参考素材时整块不画 —— 画了也只会让用户填完再吃一个 400', () => {
    // 后端受理期会拒：`模型 X 不支持参考素材，请换用支持参考素材的模型`。
    // 画一个上传框让用户选半天再报错，比不画更糟。
    render(<StudioPage />);
    expect(screen.queryByLabelText('上传参考素材')).toBeNull();
  });

  it('换模型清空已选参考图（新模型未必支持）', async () => {
    uploadMock.mockResolvedValueOnce({ id: 'a-1', name: 'a.png', url: '/u/1' });
    modelsMock.mockReturnValue([videoModel({ maxReferences: 2 }), KLING]);
    render(<StudioPage />);

    pick([png('a.png')]);
    await findRemoveImage(1);

    await userEvent.setup().selectOptions(screen.getAllByRole('combobox')[0], 'kling-2.1');
    // 有参考图时先问一声：静默清空等于替用户做决定
    expect(screen.getByRole('dialog', { name: '更换模型' })).toBeInTheDocument();
    await userEvent.setup().click(screen.getByRole('button', { name: '清空并更换' }));
    expect(queryRemoveImage(1)).toBeNull();
  });

  /* 换模型会丢参考图 —— 丢东西该问一声，而不是静默清空。
     静默清空时用户看到的是「下拉框换了值，图没了」，
     界面完全没说发生了什么。 */
  describe('换模型前的确认', () => {
    it('有参考图时换模型会先弹确认，不静默清空', async () => {
      uploadMock.mockResolvedValueOnce({ id: 'a-1', name: 'a.png', url: '/u/1' });
      modelsMock.mockReturnValue([videoModel({ maxReferences: 2 }), KLING]);
      render(<StudioPage />);

      pick([png('a.png')]);
      await findRemoveImage(1);

      await userEvent.setup().selectOptions(screen.getAllByRole('combobox')[0], 'kling-2.1');

      expect(screen.getByRole('dialog', { name: '更换模型' })).toBeInTheDocument();
      // 确认之前图还在，模型也还没换
      expect(removeImage(1)).toBeInTheDocument();
    });

    it('取消就什么都不发生：图还在，模型没换', async () => {
      uploadMock.mockResolvedValueOnce({ id: 'a-1', name: 'a.png', url: '/u/1' });
      modelsMock.mockReturnValue([videoModel({ maxReferences: 2 }), KLING]);
      render(<StudioPage />);

      pick([png('a.png')]);
      await findRemoveImage(1);

      const user = userEvent.setup();
      await user.selectOptions(screen.getAllByRole('combobox')[0], 'kling-2.1');
      await user.click(screen.getByRole('button', { name: '取消' }));

      expect(screen.queryByRole('dialog', { name: '更换模型' })).not.toBeInTheDocument();
      expect(removeImage(1)).toBeInTheDocument();
      // 模型还是原来那个
      expect((screen.getAllByRole('combobox')[0] as HTMLSelectElement).value).toBe(
        'seedance-2.5',
      );
    });

    it('确认后才换模型并清空参考图', async () => {
      uploadMock.mockResolvedValueOnce({ id: 'a-1', name: 'a.png', url: '/u/1' });
      modelsMock.mockReturnValue([videoModel({ maxReferences: 2 }), KLING]);
      render(<StudioPage />);

      pick([png('a.png')]);
      await findRemoveImage(1);

      const user = userEvent.setup();
      await user.selectOptions(screen.getAllByRole('combobox')[0], 'kling-2.1');
      await user.click(screen.getByRole('button', { name: '清空并更换' }));

      expect(screen.queryByRole('dialog', { name: '更换模型' })).not.toBeInTheDocument();
      expect(queryRemoveImage(1)).toBeNull();
      expect((screen.getAllByRole('combobox')[0] as HTMLSelectElement).value).toBe('kling-2.1');
    });

    it('没有参考图时不问，直接换', async () => {
      modelsMock.mockReturnValue([videoModel({ maxReferences: 2 }), KLING]);
      render(<StudioPage />);

      await userEvent.setup().selectOptions(screen.getAllByRole('combobox')[0], 'kling-2.1');

      expect(screen.queryByRole('dialog', { name: '更换模型' })).not.toBeInTheDocument();
      expect((screen.getAllByRole('combobox')[0] as HTMLSelectElement).value).toBe('kling-2.1');
    });
  });

  it('提交成功后清空参考图，不让下一个任务莫名沿用旧图', async () => {
    uploadMock.mockResolvedValueOnce({ id: 'a-1', name: 'a.png', url: '/u/1' });
    modelsMock.mockReturnValue([videoModel({ maxReferences: 2 })]);
    mutateMock.mockImplementation((_payload, options?: { onSuccess?: () => void }) => {
      options?.onSuccess?.();
    });
    render(<StudioPage />);

    pick([png('a.png')]);
    await findRemoveImage(1);

    fireEvent.change(prompt(), { target: { value: '角色走进场景' } });
    fireEvent.click(screen.getByRole('button', { name: '生成视频任务' }));

    await waitFor(() => {
      expect(queryRemoveImage(1)).toBeNull();
    });
    expect(navigateMock).toHaveBeenCalledWith('/tasks');
  });

  it('图片名额用完就当场拒第 6 张：不等提交才吃 400', async () => {
    /* 两个上限要一起守：总数 8 里只有 5 个是图片名额。只守总数的话这里会
       把第 6 张传上去（白花一次存储），到受理期才被后端拒。 */
    modelsMock.mockReturnValue([AGNES_VIDEO]);
    render(<StudioPage />);

    for (let index = 0; index < 5; index += 1) {
      uploadMock.mockResolvedValueOnce({
        id: `a-${index}`,
        name: `${index}.png`,
        url: `/u/${index}`,
      });
      pick([png(`${index}.png`)]);
      await findRemoveImage(index + 1);
    }
    uploadMock.mockClear();
    toastMock.mockClear();

    pick([png('6.png')]);

    await waitFor(() =>
      expect(toastMock).toHaveBeenCalledWith(expect.stringContaining('最多 5 张图'), 'error'),
    );
    // 连上传都不该发生：传上去再拒 = 白存一份字节
    expect(uploadMock).not.toHaveBeenCalled();
  });

  it('模型声明了参考素材上限，参考区按声明渲染', () => {
    modelsMock.mockReturnValue([AGNES_VIDEO]);
    render(<StudioPage />);

    // 上限要按类分开：只说「最多 8 张」的话，用户加到第 6 张图时界面还说「还能再加」
    expect(screen.getByText(/图 0\/5/)).toBeInTheDocument();
    expect(screen.getByText(/音频 0\/3/)).toBeInTheDocument();
  });

  it('模型收音频时，音轨按 audio 入库', async () => {
    uploadMock.mockResolvedValueOnce({ id: 'a-1', name: 'a.wav', url: '/u/1' });
    modelsMock.mockReturnValue([AGNES_VIDEO]);
    render(<StudioPage />);

    const wav = new File([new Uint8Array([1, 2, 3])], 'a.wav', { type: 'audio/wav' });
    pick([wav]);
    // 音轨的编号按类型自己数（`音频 1`），与提示词里的 `<Audio 1>` 对得上
    await screen.findByRole('button', { name: /移除音频 1/ });

    // 按 image 入库会被后端按图片校验拒掉（探测出来的宽高也对不上）
    expect(uploadMock.mock.calls[0][0]).toMatchObject({ kind: 'audio' });
  });

  it('模型不收音频时，音轨不上传：白传一次等于白花一次存储', async () => {
    modelsMock.mockReturnValue([videoModel({ maxReferences: 2 })]);
    render(<StudioPage />);

    const wav = new File([new Uint8Array([1, 2, 3])], 'a.wav', { type: 'audio/wav' });
    pick([wav]);

    await waitFor(() =>
      expect(toastMock).toHaveBeenCalledWith('这个模型不收音频参考素材', 'error'),
    );
    expect(uploadMock).not.toHaveBeenCalled();
  });

  it('点缩略图能看大图：64px 上分不清角色细节', async () => {
    uploadMock.mockResolvedValueOnce({ id: 'a-1', name: 'a.png', url: '/u/1' });
    modelsMock.mockReturnValue([videoModel({ maxReferences: 2 })]);
    render(<StudioPage />);

    pick([png('a.png')]);
    const thumb = await screen.findByRole('button', { name: /预览(参考)?图 1：a\.png/ });
    fireEvent.click(thumb);

    const dialog = await screen.findByRole('dialog');
    expect(dialog).toBeInTheDocument();
    expect(dialog.querySelector('img[src="/u/1"]')).not.toBeNull();
  });
});

describe('StudioPage · 表单由模型声明驱动', () => {
  it('时长档位与画幅白名单跟着模型走', async () => {
    modelsMock.mockReturnValue([videoModel(), KLING]);
    render(<StudioPage />);

    const duration = screen.getAllByRole('combobox')[1] as HTMLSelectElement;
    expect(Array.from(duration.options).map((one) => one.value)).toEqual([
      '4',
      '5',
      '6',
      '7',
      '8',
      '9',
      '10',
      '11',
      '12',
    ]);

    await userEvent.setup().selectOptions(screen.getAllByRole('combobox')[0], 'kling-2.1');
    expect(Array.from(duration.options).map((one) => one.value)).toEqual([
      '5',
      '6',
      '7',
      '8',
      '9',
      '10',
    ]);
    // 可灵只认竖屏：横屏选项不该留在界面上
    expect(
      (screen.getAllByRole('combobox')[2] as HTMLSelectElement).options,
    ).toHaveLength(1);
  });

  it('模型没声明的参数一个控件都不出现', () => {
    // 以前这里写死「时长 / 画幅 / 风格预设」三件套，其中风格预设所有模型
    // 都没声明 → 提交必定 400（`没有声明风格预设（stylePreset）`）。
    render(<StudioPage />);

    expect(screen.queryByLabelText('风格')).toBeNull();
    expect(screen.queryByRole('button', { name: '广告质感' })).toBeNull();
  });

  it('模型声明了计费模式就有控件，没声明就没有', async () => {
    modelsMock.mockReturnValue([LIBTV]);
    render(<StudioPage />);

    const billing = screen.getByLabelText('计费模式') as HTMLSelectElement;
    expect(Array.from(billing.options).map((one) => one.value)).toEqual(['free', 'credits']);
  });

  it('提交时带上用户选的参数，并按模型声明摊平', async () => {
    modelsMock.mockReturnValue([LIBTV]);
    render(<StudioPage />);

    fireEvent.change(prompt(), { target: { value: '雨夜街头' } });
    await userEvent.setup().selectOptions(screen.getByLabelText('计费模式'), 'credits');
    fireEvent.click(screen.getByRole('button', { name: '生成视频任务' }));

    expect(mutateMock.mock.calls[0][0]).toMatchObject({
      prompt: '雨夜街头',
      model: 'libtv-wan3-replacement',
      durationSec: 5,
      aspectRatio: '9:16',
      billingMode: 'credits',
    });
  });

  it('没写画面描述就不提交', () => {
    render(<StudioPage />);
    fireEvent.click(screen.getByRole('button', { name: '生成视频任务' }));

    expect(mutateMock).not.toHaveBeenCalled();
    expect(screen.getByText('请先填写画面描述')).toBeInTheDocument();
  });

  it('最近生成里同步显示 LibTV 排队位次、实时百分比与真实失败原因', () => {
    recentTasksMock.mockReturnValue({
      data: {
        items: [
          {
            id: 't-run',
            title: '免费队列测试',
            model: 'LibTV · 720P 视频替换',
            modelId: 'libtv-wan3-replacement',
            aspectRatio: '9:16',
            durationSec: 10,
            status: 'running',
            progress: 10,
            coverUrl: '',
            prompt: 'p',
            authorId: 'u_001',
            authorName: 'test',
            favorited: false,
            downloadable: false,
            createdAt: '2026-11-18T03:30:00Z',
            updatedAt: '2026-11-18T03:31:00Z',
            externalId: 'run1:20261118113003683067197',
          },
          {
            id: 't-fail',
            title: '失败原因透出',
            model: 'LibTV · 720P 视频替换',
            modelId: 'libtv-wan3-replacement',
            aspectRatio: '9:16',
            durationSec: 10,
            status: 'failed',
            progress: 70,
            coverUrl: '',
            prompt: 'p',
            authorId: 'u_001',
            authorName: 'test',
            favorited: false,
            downloadable: false,
            errorMessage: 'LibTV 生成失败：视频生成失败，积分将会在2小时内返还，请稍后重试',
            createdAt: '2026-11-18T03:30:00Z',
            updatedAt: '2026-11-18T03:44:00Z',
          },
          {
            id: 't-cancelled',
            title: '已取消的任务',
            model: 'Seedance 2.5',
            modelId: 'seedance-2.5',
            aspectRatio: '9:16',
            durationSec: 10,
            status: 'cancelled',
            progress: 0,
            coverUrl: '',
            prompt: 'p',
            authorId: 'u_001',
            authorName: 'test',
            favorited: false,
            downloadable: false,
            createdAt: '2026-11-18T03:30:00Z',
            updatedAt: '2026-11-18T03:31:00Z',
          },
        ],
        total: 3,
      },
    });
    libtvQueueMock.mockReturnValue({
      data: {
        items: [
          {
            taskId: '20261118113003683067197',
            status: 0,
            percent: 42,
            queueReason: 'UNLIMITED_SERIAL',
            queuePosition: 3,
            queueTotal: 5,
            queueLimit: 10,
            power: 0,
            benefitTag: '',
            remainSeconds: 0,
            describe: '0 积分队列排队中：本机 5/10（这台排第 3）· 42%',
          },
        ],
      },
    });

    render(<StudioPage />);

    expect(screen.getByText('生成中 · 42%')).toBeInTheDocument();
    expect(screen.getByText('0 积分队列 3/10')).toBeInTheDocument();
    expect(screen.getByText('已取消')).toBeInTheDocument();
    expect(
      screen.getByText('LibTV 生成失败：视频生成失败，积分将会在2小时内返还，请稍后重试'),
    ).toBeInTheDocument();
  });
});

describe('StudioPage · 视频参数也按模型 schema 走（2026-11-26）', () => {
  it('模型声明了新参数 → 页面出现对应控件，提交时带上它', async () => {
    /* 视频页以前只认时长/画幅两个键：模型声明了新参数，界面里没有入口，
       提交也不会带 —— 新供应商接进来的第一个坎。这里钉住「声明了就有」。 */
    modelsMock.mockReturnValue([
      videoModel({
        paramSchema: {
          durationSec: { type: 'int', min: 4, max: 12, step: 1, default: 5 },
          aspectRatio: { type: 'enum', options: ['9:16', '16:9'], default: '16:9' },
          quality: { type: 'enum', options: ['sd', 'hd'], default: 'sd' },
        },
      }),
    ]);
    render(<StudioPage />);

    const quality = await screen.findByLabelText('质量');
    expect(quality).toBeInTheDocument();

    fireEvent.change(prompt(), { target: { value: '照着参数跑' } });
    fireEvent.change(quality, { target: { value: 'hd' } });
    fireEvent.click(screen.getByRole('button', { name: '生成视频任务' }));

    const payload = mutateMock.mock.calls[0][0];
    // 其余声明的参数走自由 params 通道（不是顶层字段）
    expect(payload.params).toMatchObject({ quality: 'hd' });
    // 顶层那两个仍然各归各位（接口形状，不是「参数」）
    expect(payload.durationSec).toBe(5);
    expect(payload.aspectRatio).toBe('16:9');
  });
});

describe('StudioPage · 窄屏底部操作条（2026-12-05 UX 评审 B3）', () => {
  /* jsdom 里没有 matchMedia，useMediaQuery 会走 fallback（宽屏）。
     这里显式装一个：窄屏行为不能只靠「宽屏时看不见」来证明。 */
  const originalMatchMedia = window.matchMedia;

  function stubViewport(matches: boolean) {
    Object.defineProperty(window, 'matchMedia', {
      writable: true,
      configurable: true,
      value: (query: string) => ({
        matches,
        media: query,
        onchange: null,
        addEventListener: () => {},
        removeEventListener: () => {},
        addListener: () => {},
        removeListener: () => {},
        dispatchEvent: () => false,
      }),
    });
  }

  afterEach(() => {
    Object.defineProperty(window, 'matchMedia', {
      writable: true,
      configurable: true,
      value: originalMatchMedia,
    });
  });

  it('窄屏：主按钮钉在屏幕底部，页面上只出现一次', () => {
    stubViewport(false);
    render(<StudioPage />);

    const buttons = screen.getAllByRole('button', { name: '生成视频任务' });
    // 两个同名按钮会让人不知道该点哪个，也会让读屏读到两遍
    expect(buttons).toHaveLength(1);
    expect(buttons[0].closest('.fixed.inset-x-0')).not.toBeNull();
  });

  it('宽屏：底部不出操作条，按钮仍留在创作输入面板里', () => {
    stubViewport(true);
    render(<StudioPage />);

    expect(document.querySelector('.fixed.inset-x-0.bottom-0')).toBeNull();
    const buttons = screen.getAllByRole('button', { name: '生成视频任务' });
    expect(buttons).toHaveLength(1);
    expect(buttons[0].closest('.fixed')).toBeNull();
  });
});

describe('StudioPage · 最近生成点开就是那条片子（2026-12-05 UX 评审 A3）', () => {
  const recent = {
    id: 't-done',
    title: '超市抢购场景 补拍',
    model: 'Seedance 2.5',
    modelId: 'seedance-2.5',
    aspectRatio: '9:16',
    durationSec: 5,
    status: 'completed',
    progress: 100,
    coverUrl: '/cover/t-done.png',
    prompt: 'p',
    authorId: 'u-001',
    authorName: 'test',
    favorited: false,
    downloadable: true,
    createdAt: '2026-11-18T03:30:00Z',
    updatedAt: '2026-11-18T03:31:00Z',
  };

  it('点某条直接打开它的预览，而不是只把人撵到任务中心', async () => {
    recentTasksMock.mockReturnValue({ data: { items: [recent], total: 1 } });
    render(<StudioPage />);

    fireEvent.click(screen.getByRole('button', { name: /超市抢购场景 补拍/ }));

    expect(await screen.findByRole('dialog')).toBeInTheDocument();
    expect(navigateMock).not.toHaveBeenCalledWith('/tasks');
  });

  it('成片地址按这条任务去取，关闭后不再查', async () => {
    recentTasksMock.mockReturnValue({ data: { items: [recent], total: 1 } });
    render(<StudioPage />);

    fireEvent.click(screen.getByRole('button', { name: /超市抢购场景 补拍/ }));
    expect(await screen.findByRole('dialog')).toBeInTheDocument();
    expect(outputUrlMock).toHaveBeenCalledWith('t-done');

    fireEvent.click(screen.getByRole('button', { name: '关闭' }));
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
    expect(outputUrlMock).toHaveBeenLastCalledWith(null);
  });
});

describe('StudioPage · 拆解脚本带入预填（mock）', () => {
  const prefill = {
    prompt: '【生成目标】按以下分镜脚本生成一条竖屏短视频',
    title: '天火便携灯 · 分镜脚本',
    durationSec: 20,
    aspectRatio: '9:16',
    sourceReportId: 'r-1',
    scriptDraftId: 'scr-1',
  };

  it('带入提示词与标题：显示提示条，提交时使用带入标题', () => {
    locationStateMock.mockReturnValueOnce({ teardownPrefill: prefill });
    render(<StudioPage />);
    expect(prompt()).toHaveValue(prefill.prompt);
    expect(screen.getByText('已带入拆解脚本：天火便携灯 · 分镜脚本')).toBeInTheDocument();
    expect(navigateMock).toHaveBeenCalledWith('/studio', { replace: true, state: null });

    fireEvent.click(screen.getByRole('button', { name: '生成视频任务' }));
    expect(mutateMock.mock.calls[0][0].title).toBe('天火便携灯 · 分镜脚本');
    expect(mutateMock.mock.calls[0][0].prompt).toBe(prefill.prompt);
  });

  it('点击清除：恢复空白提示词并隐藏带入提示条', () => {
    locationStateMock.mockReturnValueOnce({ teardownPrefill: prefill });
    render(<StudioPage />);
    expect(prompt()).toHaveValue(prefill.prompt);

    fireEvent.click(screen.getByRole('button', { name: '清除' }));
    expect(prompt()).toHaveValue('');
    expect(screen.queryByText(/已带入拆解脚本/)).toBeNull();
  });

  it('带入参考图清单：显示按序号添加提示，清除后隐藏', () => {
    locationStateMock.mockReturnValueOnce({
      teardownPrefill: {
        ...prefill,
        referenceSlots: [
          { index: 1, role: '产品正面图', note: '锁定款式' },
          { index: 2, role: '人物服装参考图', note: '' },
        ],
      },
    });
    render(<StudioPage />);
    expect(screen.getByText(/本提示词引用了 2 张参考图/)).toBeInTheDocument();
    expect(screen.getByText(/参考图1（产品正面图）：锁定款式/)).toBeInTheDocument();
    expect(screen.getByText(/参考图2（人物服装参考图）/)).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: '清除' }));
    expect(screen.queryByText(/本提示词引用了/)).toBeNull();
  });
});

import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { useToastStore } from '@/shared/lib/toast';
import { NewBreakdownModal } from './NewBreakdownModal';

const spies = vi.hoisted(() => ({
  uploadMutateAsync: vi.fn(),
  previewMutateAsync: vi.fn(),
  importLinksMutateAsync: vi.fn(),
  youmiStatus: { data: { status: 'disabled' } } as Record<string, unknown>,
}));

vi.mock('@app/entities/teardown/api/teardown.queries', () => ({
  useYoumiStatus: () => spies.youmiStatus,
  useSetYoumiStatus: () => ({ mutate: vi.fn(), isPending: false }),
  useYoumiSearch: () => ({ mutateAsync: vi.fn(), isPending: false }),
  useYoumiImport: () => ({ mutateAsync: vi.fn(), isPending: false }),
  useYoumiPreview: () => ({ mutateAsync: spies.previewMutateAsync, isPending: false }),
  useUploadCreative: () => ({ mutateAsync: spies.uploadMutateAsync, isPending: false }),
  useImportLinks: () => ({ mutateAsync: spies.importLinksMutateAsync, isPending: false }),
  useBackfillCreative: () => ({ mutate: vi.fn(), isPending: false }),
  useProducts: () => ({ data: [{ id: 'p-01', name: '天火头灯' }] }),
}));

function renderModal() {
  return render(
    <MemoryRouter>
      <NewBreakdownModal open onClose={vi.fn()} />
    </MemoryRouter>,
  );
}

function pickFiles(files: File[]) {
  const input = document.querySelector('#teardown-upload-input') as HTMLInputElement;
  Object.defineProperty(input, 'files', { value: files, configurable: true });
  fireEvent.change(input);
  return input;
}

function startUpload() {
  fireEvent.click(screen.getByRole('button', { name: /^开始上传/ }));
}

describe('新建拆解 · 多文件上传', () => {
  beforeEach(() => {
    spies.uploadMutateAsync.mockReset();
    spies.importLinksMutateAsync.mockReset();
    spies.previewMutateAsync.mockReset();
    spies.youmiStatus = { data: { status: 'disabled' } };
    useToastStore.setState({ items: [] });
  });

  it('一次选择多个视频：先列出可改标题，开始上传后逐个提交并显示各自结果', async () => {
    spies.uploadMutateAsync.mockImplementation(({ file }: { file: File }) =>
      file.name === 'bad.mp4'
        ? Promise.reject(new Error('视频时长过短'))
        : Promise.resolve({}),
    );
    renderModal();
    const input = document.querySelector('#teardown-upload-input') as HTMLInputElement;
    expect(input).toHaveAttribute('multiple');

    pickFiles([
      new File(['a'], 'a.mp4', { type: 'video/mp4' }),
      new File(['bad'], 'bad.mp4', { type: 'video/mp4' }),
      new File(['c'], 'c.mp4', { type: 'video/mp4' }),
    ]);

    expect(spies.uploadMutateAsync).not.toHaveBeenCalled();
    expect(screen.getAllByText('待上传')).toHaveLength(3);
    expect(input.value).toBe('');
    fireEvent.change(screen.getByLabelText('上传标题：a.mp4'), { target: { value: ' 标题A ' } });
    fireEvent.change(screen.getByLabelText('上传标题：c.mp4'), { target: { value: '标题C' } });

    startUpload();

    await waitFor(() => expect(spies.uploadMutateAsync).toHaveBeenCalledTimes(3));
    expect(spies.uploadMutateAsync.mock.calls.map((c) => (c[0] as { title: string }).title)).toEqual([
      '标题A',
      'bad.mp4',
      '标题C',
    ]);
    await waitFor(() => expect(screen.getAllByText('已上传')).toHaveLength(2));
    expect(screen.getByText('失败：视频时长过短')).toBeInTheDocument();
    expect(useToastStore.getState().items.map((i) => i.message)).toContain('已上传 2 条，1 条失败');
  });

  it('选择商品与统计区间后随每个文件提交', async () => {
    spies.uploadMutateAsync.mockResolvedValue({});
    renderModal();
    fireEvent.change(screen.getByLabelText('商品'), { target: { value: 'p-01' } });
    fireEvent.change(screen.getByLabelText('统计区间'), { target: { value: '11.1–11.30' } });
    pickFiles([new File(['a'], 'a.mp4', { type: 'video/mp4' })]);
    startUpload();

    await waitFor(() => expect(spies.uploadMutateAsync).toHaveBeenCalledTimes(1));
    expect(spies.uploadMutateAsync).toHaveBeenCalledWith({
      title: 'a.mp4',
      file: expect.any(File),
      productId: 'p-01',
      period: '11.1–11.30',
    });
  });

  it('上传过程中逐文件显示各自状态', async () => {
    let resolveFirst: (() => void) | undefined;
    spies.uploadMutateAsync
      .mockImplementationOnce(
        () =>
          new Promise((resolve) => {
            resolveFirst = () => resolve({});
          }),
      )
      .mockResolvedValueOnce({});
    renderModal();
    pickFiles([
      new File(['1'], 'slow.mp4', { type: 'video/mp4' }),
      new File(['2'], 'next.mp4', { type: 'video/mp4' }),
    ]);
    startUpload();

    expect(await screen.findByText('上传中…')).toBeInTheDocument();
    expect(screen.getByText('待上传')).toBeInTheDocument();
    await act(async () => {
      resolveFirst?.();
    });
    await waitFor(() => expect(screen.getAllByText('已上传')).toHaveLength(2));
    expect(screen.queryByText('上传中…')).toBeNull();
    expect(useToastStore.getState().items.map((i) => i.message)).toContain('已上传 2 条，进入创意库「待拆解」');
  });

  it('全部失败时逐行显示失败原因，不弹成功提示', async () => {
    spies.uploadMutateAsync.mockRejectedValue(new Error('视频无法解析'));
    renderModal();
    pickFiles([
      new File(['x'], 'x.mp4', { type: 'video/mp4' }),
      new File(['y'], 'y.mp4', { type: 'video/mp4' }),
    ]);
    startUpload();

    await waitFor(() => expect(screen.getAllByText('失败：视频无法解析')).toHaveLength(2));
    expect(useToastStore.getState().items).toHaveLength(0);
  });

  it('上传前可移除已选文件', () => {
    renderModal();
    pickFiles([new File(['x'], 'x.mp4', { type: 'video/mp4' })]);
    fireEvent.click(screen.getByRole('button', { name: '移除' }));
    expect(screen.queryByLabelText('上传标题：x.mp4')).toBeNull();
    expect(screen.getByRole('button', { name: '选择本地视频' })).toBeEnabled();
  });
});

describe('新建拆解 · 有米云状态', () => {
  it('状态还没返回时显示检测中，不默认显示已连接', () => {
    spies.youmiStatus = { data: undefined, isError: false, isFetching: true };
    renderModal();
    expect(screen.getByText('检测中…')).toBeInTheDocument();
    expect(screen.queryByText('已连接')).toBeNull();
  });

  it('后台正在拉起浏览器或自动登录（starting）时显示检测中，不显示未启用', () => {
    spies.youmiStatus = { data: { status: 'starting' }, isError: false, isFetching: false };
    renderModal();
    expect(screen.getByText('检测中…')).toBeInTheDocument();
    expect(screen.queryByText('未启用')).toBeNull();
    expect(screen.queryByRole('button', { name: /重新检测/ })).toBeNull();
  });

  it('状态查询失败时显示检测失败与重新检测入口', () => {
    spies.youmiStatus = { data: undefined, isError: true, isFetching: false };
    renderModal();
    expect(screen.getByText('检测失败')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /重新检测/ })).toBeInTheDocument();
  });
  it('粘贴分享文本登记链接：展示已登记/已存在/未登记原因并清空输入', async () => {
    spies.importLinksMutateAsync.mockResolvedValue({
      created: [{ itemId: 'it-link', title: 'https://v.douyin.com/abc/', sourceUrl: 'https://v.douyin.com/abc/' }],
      already: [{ itemId: 'it-old', title: 'https://v.douyin.com/old/', sourceUrl: 'https://v.douyin.com/old/' }],
      rejected: [{ input: 'https://x.example/v', url: 'https://x.example/v', reason: '不是抖音链接' }],
    });
    renderModal();
    const input = screen.getByLabelText('粘贴抖音分享文本或链接');
    fireEvent.change(input, { target: { value: '整段分享文本' } });
    fireEvent.click(screen.getByRole('button', { name: '登记并下载' }));
    await waitFor(() => expect(spies.importLinksMutateAsync).toHaveBeenCalledWith('整段分享文本'));
    expect(await screen.findByText(/已登记 1 条，正在后台自动下载视频/)).toBeInTheDocument();
    expect(screen.getByText(/已存在 1 条，未重复登记；其中待补片的条目会重新尝试下载/)).toBeInTheDocument();
    expect(screen.getByText(/未登记 1 条/)).toBeInTheDocument();
    expect(screen.getByText(/不是抖音链接/)).toBeInTheDocument();
    expect(input).toHaveValue('');
  });

  it('登记链接失败时显示错误', async () => {
    spies.importLinksMutateAsync.mockRejectedValue(new Error('文本太长'));
    renderModal();
    fireEvent.change(screen.getByLabelText('粘贴抖音分享文本或链接'), { target: { value: 'x' } });
    fireEvent.click(screen.getByRole('button', { name: '登记并下载' }));
    expect(await screen.findByText('文本太长')).toBeInTheDocument();
  });
});

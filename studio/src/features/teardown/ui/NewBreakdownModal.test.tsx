import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { NewBreakdownModal } from './NewBreakdownModal';

const spies = vi.hoisted(() => ({ uploadMutateAsync: vi.fn(), previewMutateAsync: vi.fn() }));

vi.mock('@/entities/teardown/api/teardown.queries', () => ({
  useYoumiStatus: () => ({ data: { status: 'disabled' } }),
  useSetYoumiStatus: () => ({ mutate: vi.fn(), isPending: false }),
  useYoumiSearch: () => ({ mutateAsync: vi.fn(), isPending: false }),
  useYoumiImport: () => ({ mutateAsync: vi.fn(), isPending: false }),
  useYoumiPreview: () => ({ mutateAsync: spies.previewMutateAsync, isPending: false }),
  useUploadCreative: () => ({ mutateAsync: spies.uploadMutateAsync, isPending: false }),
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

describe('新建拆解 · 多文件上传', () => {
  beforeEach(() => {
    spies.uploadMutateAsync.mockReset();
  });

  it('一次选择多个视频：逐个上传并列出失败项', async () => {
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

    await waitFor(() => expect(spies.uploadMutateAsync).toHaveBeenCalledTimes(3));
    expect(
      spies.uploadMutateAsync.mock.calls.map((c) => (c[0] as { title: string }).title),
    ).toEqual(['a.mp4', 'bad.mp4', 'c.mp4']);
    expect(await screen.findByText('已上传 2 条，进入创意库「待拆解」')).toBeInTheDocument();
    expect(screen.getByText('上传失败 1 条：')).toBeInTheDocument();
    expect(screen.getByText('bad.mp4')).toBeInTheDocument();
    expect(screen.getByText(/视频时长过短/)).toBeInTheDocument();
    expect(input.value).toBe('');
  });

  it('上传过程中显示当前进度', async () => {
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

    expect(await screen.findByText('正在上传 1 / 2：slow.mp4')).toBeInTheDocument();
    await act(async () => {
      resolveFirst?.();
    });
    expect(await screen.findByText('已上传 2 条，进入创意库「待拆解」')).toBeInTheDocument();
  });

  it('全部失败时只列出失败项', async () => {
    spies.uploadMutateAsync.mockRejectedValue(new Error('视频无法解析'));
    renderModal();
    pickFiles([
      new File(['x'], 'x.mp4', { type: 'video/mp4' }),
      new File(['y'], 'y.mp4', { type: 'video/mp4' }),
    ]);

    expect(await screen.findByText('上传失败 2 条：')).toBeInTheDocument();
    expect(screen.getAllByText(/视频无法解析/)).toHaveLength(2);
    expect(screen.queryByText(/已上传 /)).toBeNull();
  });
});

import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { AccessProvider, GUEST_SUBJECT } from '@/shared/access';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { ScriptTask } from '@app/entities/teardown/model/types';
import RemakePage from './RemakePage';

const spies = vi.hoisted(() => ({
  tasks: { current: [] as ScriptTask[] },
  retryMutate: vi.fn(),
  updateMutateAsync: vi.fn(),
  updateReset: vi.fn(),
  packageMutateAsync: vi.fn(),
  toast: vi.fn(),
}));

vi.mock('@/shared/lib/toast', () => ({ toast: spies.toast }));
vi.mock('@app/entities/teardown/api/teardown.queries', () => ({
  useScriptTasks: () => ({ data: spies.tasks.current, isLoading: false, isError: false }),
  useRetryScript: () => ({ mutate: spies.retryMutate, isPending: false, variables: undefined }),
  useUpdateScript: () => ({
    mutateAsync: spies.updateMutateAsync,
    isPending: false,
    reset: spies.updateReset,
  }),
  usePackageScript: () => ({
    mutateAsync: spies.packageMutateAsync,
    isPending: false,
  }),
  // TeardownShell 内弹窗所依赖的 hooks
  useTemplates: () => ({ data: [] }),
  useYoumiStatus: () => ({ data: { status: 'disabled' } }),
  useSetYoumiStatus: () => ({ mutate: vi.fn(), isPending: false }),
  useYoumiSearch: () => ({ mutateAsync: vi.fn(), isPending: false }),
  useYoumiImport: () => ({ mutateAsync: vi.fn(), isPending: false }),
  useYoumiPreview: () => ({ mutateAsync: vi.fn(), isPending: false }),
  useUploadCreative: () => ({ mutateAsync: vi.fn(), isPending: false }),
  useImportLinks: () => ({ mutateAsync: vi.fn(), isPending: false }),
  useBackfillCreative: () => ({ mutate: vi.fn(), isPending: false }),
  useLanAddress: (path: string) => ({ data: { url: 'http://localhost:5173' + path, candidates: [] } }),
}));

/* 封装修复弹窗会读模型目录与资产库标签：给一份固定的假数据，不打真实网络。 */
vi.mock('@/entities/model/api/model.queries', () => ({
  useModels: () => [],
}));
vi.mock('@/entities/library/api/library.queries', () => ({
  useLibraryTags: () => ({
    data: [
      { id: 'tag-product', name: '产品', parentId: null, createdAt: '' },
      { id: 'tag-outfit', name: '服装', parentId: null, createdAt: '' },
    ],
    isError: false,
    error: null,
  }),
}));

function makeTask(over: Partial<ScriptTask> = {}): ScriptTask {
  return {
    id: 'scr-1',
    reportId: 'rep-1',
    itemId: 'item-1',
    itemTitle: '参考视频 A',
    videoUrl: 'https://example.test/ref.mp4',
    brief: {
      productName: '夜灯',
      sellingPoints: '轻便',
      audience: '露营人群',
      extra: '',
      durationSec: 13,
      shotIndices: [2, 3],
    },
    script: {
      title: '复刻脚本',
      summary: '概述',
      shots: [{ index: 1, durationSec: 13, voiceover: '口播', visualPrompt: '画面' }],
      videoPrompt: '【总体描述】已生成的详细提示词',
      referenceSlots: [],
    },
    model: 'fake/model',
    status: 'succeeded',
    errorMessage: '',
    updatedAt: '2026-12-24T10:00:00Z',
    shots: [
      {
        index: 2,
        startSec: 5,
        endSec: 12,
        durationSec: 7,
        transcript: '产品展示',
        keyframeUrl: 'https://example.test/k2.jpg',
      },
      {
        index: 3,
        startSec: 12,
        endSec: 18,
        durationSec: 6,
        transcript: '结尾引导',
        keyframeUrl: 'https://example.test/k3.jpg',
      },
    ],
    ...over,
  };
}

function renderPage() {
  return render(
    <AccessProvider subject={{ ...GUEST_SUBJECT, permissions: ['*'] }}>
      <MemoryRouter>
        <RemakePage />
      </MemoryRouter>
    </AccessProvider>,
  );
}

describe('翻拍片单 · 复刻任务列表', () => {
  beforeEach(() => {
    spies.tasks.current = [];
    spies.retryMutate.mockReset();
    spies.updateMutateAsync.mockReset();
    spies.updateReset.mockReset();
    spies.packageMutateAsync.mockReset();
    spies.toast.mockReset();
  });

  it('空列表提示从拆解报告勾选镜头发起复刻', () => {
    renderPage();
    expect(screen.getByText('还没有复刻任务')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /生成同款脚本/ })).toBeNull();
  });

  it('已完成任务左侧展示镜头、右侧展示基本信息，提示词默认收起并可展开', () => {
    spies.tasks.current = [makeTask()];
    renderPage();
    expect(screen.getByText('参考视频 A')).toBeInTheDocument();
    expect(screen.getByText('已完成')).toBeInTheDocument();
    expect(screen.getByLabelText('复刻镜头 镜 2–3')).toBeInTheDocument();
    expect(screen.getByText('产品展示')).toBeInTheDocument();
    // 提示词默认收起，点击后展开
    expect(screen.queryByText('【总体描述】已生成的详细提示词')).toBeNull();
    const toggle = screen.getByRole('button', { name: '生成的提示词' });
    expect(toggle).toHaveAttribute('aria-expanded', 'false');
    fireEvent.click(toggle);
    expect(toggle).toHaveAttribute('aria-expanded', 'true');
    expect(screen.getByText('【总体描述】已生成的详细提示词')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '编辑' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '重试' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /删除|移出片单|生成同款脚本/ })).toBeNull();
  });

  it('悬停复刻镜头缩略图时复用悬停预览播放该镜头片段', async () => {
    spies.tasks.current = [makeTask()];
    renderPage();
    const thumb = screen.getByAltText('复刻镜头 2');
    fireEvent.mouseEnter(thumb, { clientX: 120, clientY: 160 });
    await waitFor(() => expect(document.querySelector('video')).not.toBeNull());
    const video = document.querySelector('video') as HTMLVideoElement;
    expect(video.getAttribute('src')).toBe('https://example.test/ref.mp4');
    expect(video.getAttribute('poster')).toBe('https://example.test/k2.jpg');
    expect(screen.getByText('镜头 2 · 5–12s')).toBeInTheDocument();
    fireEvent.mouseLeave(thumb);
    await waitFor(() => expect(document.querySelector('video')).toBeNull());
  });

  it('旧脚本镜头已重拆时提示重新选择镜头，不再提供重试', async () => {
    spies.tasks.current = [
      makeTask({
        selectionStale: true,
        selectionError: '该镜头已重新拆解，请重新选择镜头',
        shots: [],
      }),
    ];
    renderPage();
    expect(screen.getByText('该镜头已重新拆解，请重新选择镜头')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: '重试' })).toBeNull();
    const reselect = screen.getByRole('button', { name: '去重新选择镜头' });
    fireEvent.click(reselect);
    // 编辑打开后仍能看到同一提示
    fireEvent.click(screen.getByRole('button', { name: '编辑' }));
    const dialog = await screen.findByRole('dialog', { name: '编辑复刻任务' });
    expect(within(dialog).getByText('该镜头已重新拆解，请重新选择镜头')).toBeInTheDocument();
  });

  it('失败任务展示错误并允许重试', () => {
    spies.tasks.current = [
      makeTask({ status: 'failed', errorMessage: '模型调用超时', script: { title: '', summary: '', shots: [] } }),
    ];
    renderPage();
    expect(screen.getByText('模型调用超时')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: '重试' }));
    expect(spies.retryMutate).toHaveBeenCalledWith('scr-1', expect.any(Object));
  });

  it('编辑任务后可以重新保存', async () => {
    const task = makeTask();
    spies.tasks.current = [task];
    spies.updateMutateAsync.mockResolvedValue(task);
    renderPage();
    fireEvent.click(screen.getByRole('button', { name: '编辑' }));
    const dialog = await screen.findByRole('dialog', { name: '编辑复刻任务' });
    expect(dialog).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText('脚本标题'), { target: { value: '改后的脚本' } });
    fireEvent.click(screen.getByRole('button', { name: '保存' }));
    await waitFor(() =>
      expect(spies.updateMutateAsync).toHaveBeenCalledWith(
        expect.objectContaining({
          id: 'scr-1',
          script: expect.objectContaining({ title: '改后的脚本' }),
        }),
      ),
    );
    expect(spies.toast).toHaveBeenCalledWith('复刻任务已保存', 'success');
  });
});

describe('翻拍片单 · 封装为模板', () => {
  const slottedTask = () =>
    makeTask({
      script: {
        title: '复刻脚本',
        summary: '概述',
        shots: [{ index: 1, durationSec: 13, voiceover: '口播', visualPrompt: '画面' }],
        videoPrompt: '【产品】参考图1（产品正面图）为产品正面主参考。',
        referenceSlots: [{ index: 1, role: '产品正面图', note: '锁定款式' }],
      },
    });

  it('已封装的任务显示「已封装，去工作台修改」链接', () => {
    spies.tasks.current = [
      makeTask({
        templateKey: 'td-scr1',
        templateName: '复刻脚本',
        templateEditUrl: 'http://wb.local:8080/templates/specs?key=td-scr1',
      }),
    ];
    renderPage();

    const link = screen.getByRole('link', { name: /已封装，去工作台修改/ });
    expect(link).toHaveAttribute(
      'href',
      'http://wb.local:8080/templates/specs?key=td-scr1',
    );
  });

  it('编辑弹窗点「封装为模板」→ 确认封装：先保存脚本，再调封装接口并带上默认参数与槽位标签', async () => {
    const task = slottedTask();
    spies.tasks.current = [task];
    spies.updateMutateAsync.mockResolvedValue(task);
    spies.packageMutateAsync.mockResolvedValue({
      ...task,
      templateKey: 'td-scr1',
      templateName: '复刻脚本',
    });
    renderPage();

    fireEvent.click(screen.getByRole('button', { name: '编辑' }));
    await screen.findByRole('dialog', { name: '编辑复刻任务' });
    fireEvent.click(screen.getByRole('button', { name: '封装为模板' }));

    const dialog = await screen.findByRole('dialog', { name: '封装为模板' });
    expect(dialog).toBeInTheDocument();
    expect(within(dialog).getByDisplayValue('td-scr1')).toBeInTheDocument();
    expect(within(dialog).getByDisplayValue('13')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: '确认封装' }));

    await waitFor(() => expect(spies.packageMutateAsync).toHaveBeenCalledTimes(1));
    expect(spies.updateMutateAsync).toHaveBeenCalledWith(
      expect.objectContaining({ id: 'scr-1' }),
    );
    expect(spies.packageMutateAsync).toHaveBeenCalledWith({
      id: 'scr-1',
      payload: expect.objectContaining({
        name: '复刻脚本',
        key: 'td-scr1',
        model: 'libtv-wan3.0',
        durationSec: 13,
        aspectRatio: '9:16',
        resolution: '720P',
        slotTagIds: { '1': ['tag-product'] },
      }),
    });
    expect(spies.toast).toHaveBeenCalledWith('已保存为模板草稿', 'success');
  });
});

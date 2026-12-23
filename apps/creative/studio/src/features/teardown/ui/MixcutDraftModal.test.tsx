import { fireEvent, render, screen } from '@testing-library/react';
import { AccessProvider, GUEST_SUBJECT } from '@/shared/access';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { MixcutDraft } from '@app/entities/teardown/model/types';
import { MixcutDraftModal } from './MixcutDraftModal';

const spies = vi.hoisted(() => ({
  draft: { current: null as MixcutDraft | null },
  taxonomy: {
    current: null as {
      categories: { id: string; name: string; sortOrder: number; assetCount: number }[];
      tags: { id: string; categoryId: string; name: string; sortOrder: number; assetCount: number }[];
      unclassified: number;
    } | null,
  },
  createMutate: vi.fn(),
  toast: vi.fn(),
}));

vi.mock('@/shared/lib/toast', () => ({ toast: spies.toast }));

vi.mock('@app/entities/teardown/api/teardown.queries', () => ({
  useMixcutDraft: () => ({
    data: spies.draft.current,
    isLoading: false,
    isError: false,
    error: null,
    refetch: vi.fn(),
  }),
}));

vi.mock('@app/entities/mixcut/api/mixcut.queries', () => ({
  useMixcutTaxonomy: () => ({ data: spies.taxonomy.current }),
  useSaveMixcutFramework: () => ({
    create: { mutate: spies.createMutate, isPending: false },
  }),
}));

const DRAFT: MixcutDraft = {
  name: '测试视频 · 混剪框架草稿',
  sourceReportId: 'rep-1',
  sourceItemId: 'item-1',
  sourceTitle: '测试视频',
  sourceDurationSec: 12,
  limits: { assetMaxUsesPerOrder: 0, cutMaxDurationSec: null },
  segments: [
    {
      key: 's_1',
      categoryId: '',
      tagIds: [],
      clipDurationSec: 4,
      visualRequirement: '画面：近景；景别：特写',
      sourceLabel: '开头钩子',
      sourceStage: 'opening',
      sourceFunctionTags: ['产品展示'],
      startSec: 0,
      endSec: 4,
      shotFrom: 1,
      shotTo: 2,
    },
    {
      key: 's_2',
      categoryId: '',
      tagIds: [],
      clipDurationSec: 8,
      visualRequirement: '',
      sourceLabel: '卖点举证',
      sourceStage: 'middle',
      sourceFunctionTags: [],
      startSec: 4,
      endSec: 12,
      shotFrom: 3,
      shotTo: 4,
    },
  ],
};

const TAXONOMY = {
  categories: [
    { id: 'cat_1', name: '开头', sortOrder: 0, assetCount: 2 },
    { id: 'cat_2', name: '中段', sortOrder: 1, assetCount: 3 },
  ],
  tags: [{ id: 'tag_1', categoryId: 'cat_1', name: '强钩子', sortOrder: 0, assetCount: 1 }],
  unclassified: 0,
};

function renderModal(permissions: string[] = ['*'], onClose = vi.fn()) {
  render(
    <AccessProvider subject={{ ...GUEST_SUBJECT, permissions }}>
      <MixcutDraftModal open onClose={onClose} reportId="rep-1" />
    </AccessProvider>,
  );
  return onClose;
}

describe('混剪框架草稿弹窗', () => {
  beforeEach(() => {
    spies.draft.current = DRAFT;
    spies.taxonomy.current = TAXONOMY;
    spies.createMutate.mockReset();
    spies.toast.mockReset();
  });

  it('展示段来源与建议时长，保存前必须选类别，保存时提交画面要求/来源/复用上限', () => {
    const onClose = vi.fn();
    spies.createMutate.mockImplementation(
      (_body: unknown, opts?: { onSuccess?: () => void }) => opts?.onSuccess?.(),
    );
    renderModal(['*'], onClose);
    expect(screen.getByLabelText('框架名称')).toHaveValue('测试视频 · 混剪框架草稿');
    expect(screen.getByText('开头钩子')).toBeInTheDocument();
    expect(screen.getByText('卖点举证')).toBeInTheDocument();
    expect(screen.getByText('0–4s')).toBeInTheDocument();
    expect(screen.getByText('参考功能标签：产品展示')).toBeInTheDocument();
    const visualInputs = screen.getAllByLabelText('画面要求');
    expect(visualInputs[0]).toHaveValue('画面：近景；景别：特写');

    fireEvent.click(screen.getByRole('button', { name: '保存为框架' }));
    expect(spies.createMutate).not.toHaveBeenCalled();
    expect(spies.toast).toHaveBeenCalledWith('请为每一段选择混剪类别');

    fireEvent.change(screen.getByLabelText('框架名称'), { target: { value: '新框架' } });
    fireEvent.change(screen.getByLabelText('同一素材最多用几次（0=不限）'), {
      target: { value: '3' },
    });
    fireEvent.change(screen.getByLabelText('第 1 段混剪类别'), { target: { value: 'cat_1' } });
    fireEvent.click(screen.getByRole('button', { name: '强钩子' }));
    fireEvent.change(visualInputs[0], { target: { value: '  新画面要求  ' } });
    fireEvent.change(screen.getByLabelText('第 2 段混剪类别'), { target: { value: 'cat_2' } });
    fireEvent.change(screen.getAllByLabelText('片段时长（秒）')[1], {
      target: { value: '6.55' },
    });
    fireEvent.click(screen.getByRole('button', { name: '保存为框架' }));

    expect(spies.createMutate).toHaveBeenCalledTimes(1);
    const body = spies.createMutate.mock.calls[0][0] as {
      name: string;
      config: {
        sourceReportId: string;
        sourceTitle: string;
        limits: { assetMaxUsesPerOrder: number };
        segments: Record<string, unknown>[];
      };
    };
    expect(body.name).toBe('新框架');
    expect(body.config.sourceReportId).toBe('rep-1');
    expect(body.config.sourceTitle).toBe('测试视频');
    expect(body.config.limits.assetMaxUsesPerOrder).toBe(3);
    expect(body.config.segments[0]).toEqual({
      key: 's_1',
      categoryId: 'cat_1',
      tagIds: ['tag_1'],
      clipDurationSec: 4,
      visualRequirement: '新画面要求',
    });
    expect(body.config.segments[1]).toEqual({
      key: 's_2',
      categoryId: 'cat_2',
      tagIds: [],
      clipDurationSec: 6.6,
    });
    expect(spies.toast).toHaveBeenCalledWith('已保存为混剪框架', 'success');
    expect(onClose).toHaveBeenCalled();
  });

  it('没有混剪框架写权限时提示并禁用保存', () => {
    renderModal(['teardown:read']);
    expect(screen.getByText(/没有保存混剪框架的权限/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '保存为框架' })).toBeDisabled();
    fireEvent.click(screen.getByRole('button', { name: '保存为框架' }));
    expect(spies.createMutate).not.toHaveBeenCalled();
  });
});

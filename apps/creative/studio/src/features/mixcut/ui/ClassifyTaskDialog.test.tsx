import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type {
  MixcutAssetOut,
  MixcutCategoryOut,
  MixcutClassifyApplyOut,
  MixcutClassifySuggestionOut,
  MixcutClassifyTaskOut,
  MixcutTagOut,
} from '@/shared/api/schema';
import { ClassifyTaskDialog } from './ClassifyTaskDialog';

const { taskMock, applyMock, retryMock, detailMock, toastMock } = vi.hoisted(() => ({
  taskMock: vi.fn(),
  applyMock: vi.fn(),
  retryMock: vi.fn(),
  detailMock: vi.fn(),
  toastMock: vi.fn(),
}));

vi.mock('@app/entities/mixcut/api/mixcut.queries', () => ({
  useMixcutClassifyTask: taskMock,
  useCreateMixcutClassifyTask: () => ({ mutate: vi.fn(), isPending: false }),
  useCancelMixcutClassifyTask: () => ({ mutate: vi.fn(), isPending: false }),
  useApplyMixcutClassifyTask: () => ({ mutate: applyMock, isPending: false }),
  useRetryMixcutClassifySuggestion: () => ({ mutate: retryMock, isPending: false }),
  useMixcutAssetDetail: detailMock,
}));

vi.mock('@app/entities/mixcut/api/classification.queries', () => ({
  useClassificationModel: () => ({ data: { model: 'video-model-x' }, isSuccess: true }),
}));

vi.mock('@/shared/lib/toast', () => ({ toast: toastMock }));

const CATEGORIES: MixcutCategoryOut[] = [
  { id: 'cat_front', name: '前段', sortOrder: 1, assetCount: 0 },
  { id: 'cat_back', name: '后段', sortOrder: 2, assetCount: 0 },
];

const TAGS: MixcutTagOut[] = [
  { id: 'tag_front', name: '口播', categoryId: 'cat_front', sortOrder: 1, assetCount: 0 },
  { id: 'tag_front_2', name: '演示', categoryId: 'cat_front', sortOrder: 2, assetCount: 0 },
  { id: 'tag_back', name: '街拍', categoryId: 'cat_back', sortOrder: 3, assetCount: 0 },
];

const ASSETS: Record<string, MixcutAssetOut> = {
  ref_a: {
    id: 'ref_a',
    libraryAssetId: 'lib_a',
    name: 'A.mp4',
    kind: 'video',
    durationSec: 12,
    categoryId: null,
    valid: true,
    createdAt: '2026-12-01T00:00:00Z',
    coverUrl: '/a.jpg',
  },
  ref_b: {
    id: 'ref_b',
    libraryAssetId: 'lib_b',
    name: 'B.mp4',
    kind: 'video',
    durationSec: 8,
    categoryId: null,
    valid: true,
    createdAt: '2026-12-01T00:00:00Z',
  },
  ref_c: {
    id: 'ref_c',
    libraryAssetId: 'lib_c',
    name: 'C.mp4',
    kind: 'video',
    categoryId: null,
    valid: true,
    createdAt: '2026-12-01T00:00:00Z',
  },
  ref_d: {
    id: 'ref_d',
    libraryAssetId: 'lib_d',
    name: 'D.mp4',
    kind: 'video',
    categoryId: 'cat_back',
    valid: true,
    createdAt: '2026-12-01T00:00:00Z',
  },
  ref_e: {
    id: 'ref_e',
    libraryAssetId: 'lib_e',
    name: 'E.mp4',
    kind: 'video',
    categoryId: null,
    valid: true,
    createdAt: '2026-12-01T00:00:00Z',
  },
};

const TASK: MixcutClassifyTaskOut = {
  id: 'task_1',
  status: 'completed',
  createdBy: 'user_1',
  createdByName: '发起人甲',
  model: 'video-model-x',
  promptVersion: 'v1',
  settings: {
    model: 'video-model-x',
    temperature: 0.2,
    maxTokens: 1024,
    timeoutSec: 120,
    budgetSec: 180,
  },
  totalCount: 5,
  createdAt: '2026-12-04T00:00:00Z',
  suggestions: [
    {
      id: 'sug_1',
      assetId: 'ref_a',
      position: 0,
      status: 'succeeded',
      categoryId: 'cat_front',
      tagIds: ['tag_front'],
      confidence: 0.91,
      reason: '前段口播',
    },
    {
      id: 'sug_2',
      assetId: 'ref_b',
      position: 1,
      status: 'succeeded',
      categoryId: 'cat_front',
      tagIds: ['tag_front_2'],
      confidence: 0.72,
    },
    { id: 'sug_3', assetId: 'ref_c', position: 2, status: 'failed', error: '模型超时' },
    {
      id: 'sug_4',
      assetId: 'ref_d',
      position: 3,
      status: 'applied',
      categoryId: 'cat_back',
      appliedCategoryId: 'cat_back',
      appliedTagIds: ['tag_back'],
      appliedBy: 'u_reviewer',
      appliedByName: '审片员',
      appliedAt: '2026-12-04T01:00:00Z',
    },
    { id: 'sug_5', assetId: 'ref_e', position: 4, status: 'skipped', error: '素材已经有类别' },
  ],
};

function applyOut(patch: Partial<MixcutClassifyApplyOut>): MixcutClassifyApplyOut {
  return { applied: 0, skipped: 0, results: [], task: TASK, ...patch };
}

/** 50 条批量建议：`failedFrom` 之后的状态为 failed（默认全部成功）。 */
function batchSuggestions(
  count: number,
  failedFrom = count,
): MixcutClassifySuggestionOut[] {
  return Array.from({ length: count }, (_, index) => ({
    id: `sug_batch_${index}`,
    assetId: `ref_batch_${index}`,
    position: index,
    status: index < failedFrom ? 'succeeded' : 'failed',
    categoryId: index < failedFrom ? 'cat_front' : undefined,
    tagIds: [],
    error: index < failedFrom ? '' : '模型超时',
  }));
}

function mockBulkAssetDetails(): void {
  detailMock.mockImplementation((id: string) => ({
    data: {
      ...ASSETS.ref_a,
      id,
      libraryAssetId: `lib_${id}`,
      name: `${id}.mp4`,
    },
    isError: false,
  }));
}

function dialogElement(canClassify = true) {
  return (
    <ClassifyTaskDialog
      assetIds={[]}
      taskId="task_1"
      canClassify={canClassify}
      categories={CATEGORIES}
      tags={TAGS}
      onClose={vi.fn()}
      onCreated={vi.fn()}
    />
  );
}

function renderDialog(canClassify = true) {
  return render(dialogElement(canClassify));
}

function rowOf(name: string): HTMLElement {
  const checkbox = screen.getByRole('checkbox', { name: `应用建议：${name}` });
  return checkbox.closest('li') as HTMLElement;
}

describe('AI 分类 · 审核建议', () => {
  beforeEach(() => {
    taskMock.mockReset().mockReturnValue({
      data: TASK,
      isError: false,
      error: null,
      isPending: false,
    });
    applyMock.mockReset();
    retryMock.mockReset();
    detailMock.mockReset().mockImplementation((id: string) => ({
      data: ASSETS[id],
      isError: false,
    }));
    toastMock.mockReset();
  });

  it('终态任务默认进入审核：显示素材名/缩略图、建议类别标签、置信度与状态', async () => {
    renderDialog();

    expect(await screen.findByText('A.mp4')).toBeInTheDocument();
    expect(screen.getByText('B.mp4')).toBeInTheDocument();
    expect(screen.getByText('AI 建议：前段 · 口播')).toBeInTheDocument();
    expect(screen.getByText('置信度 91%')).toBeInTheDocument();
    // 进度视图仍在 DOM 里（隐藏），只在审核列表内数状态
    const review = within(screen.getByRole('list', { name: '审核分类建议' }));
    expect(review.getAllByText('已出建议')).toHaveLength(2);
    expect(review.getByText('模型超时')).toHaveClass('text-danger');
    expect(screen.getByText('已写入：后段 · 街拍')).toBeInTheDocument();
    // 追溯：应用人与应用时间可回看（时间只断言前缀，不绑相对时间的具体数值）
    expect(screen.getByText(/应用人 审片员/)).toBeInTheDocument();
    // 追溯：谁发起的这一批（名字按当前昵称现取）
    expect(screen.getByText('发起人 发起人甲')).toBeInTheDocument();
    // 跳过不是失败：用中性色，别让人误以为出错了
    expect(review.getByText('素材已经有类别')).toHaveClass('text-ink-mute');
    expect(review.getByText('素材已经有类别')).not.toHaveClass('text-danger');
    // 没勾选时不能应用
    expect(screen.getByRole('button', { name: '应用所选' })).toBeDisabled();
    // 进度仍可切回去
    expect(screen.getByRole('radio', { name: '进度' })).toBeInTheDocument();
  });

  it('发起人账号已删（名字为空）时退回 id，不显示空白', async () => {
    taskMock.mockReturnValue({
      data: { ...TASK, createdByName: '' },
      isError: false,
      error: null,
      isPending: false,
    });
    renderDialog();

    expect(await screen.findByText('发起人 user_1')).toBeInTheDocument();
  });

  it('勾选可应用条目后按任务顺序提交原建议', async () => {
    applyMock.mockImplementation(
      (_vars: unknown, options: { onSuccess: (out: MixcutClassifyApplyOut) => void }) =>
        options.onSuccess(
          applyOut({
            applied: 2,
            results: [
              {
                suggestionId: 'sug_1',
                assetId: 'ref_a',
                status: 'applied',
                categoryId: 'cat_front',
                tagIds: ['tag_front'],
              },
              {
                suggestionId: 'sug_2',
                assetId: 'ref_b',
                status: 'applied',
                categoryId: 'cat_front',
                tagIds: ['tag_front_2'],
              },
            ],
          }),
        ),
    );
    const user = userEvent.setup();
    renderDialog();

    await user.click(screen.getByRole('checkbox', { name: '全选可应用建议' }));
    const applyButton = screen.getByRole('button', { name: '应用所选' });
    expect(applyButton).toBeEnabled();
    await user.click(applyButton);

    expect(applyMock).toHaveBeenCalledWith(
      {
        taskId: 'task_1',
        body: {
          items: [
            { suggestionId: 'sug_1', categoryId: 'cat_front', tagIds: ['tag_front'] },
            { suggestionId: 'sug_2', categoryId: 'cat_front', tagIds: ['tag_front_2'] },
          ],
        },
      },
      expect.anything(),
    );
    expect(toastMock).toHaveBeenCalledWith('已应用 2 条');
  });

  it('50 条建议可渲染，全选应用一次提交 50 条', async () => {
    taskMock.mockReturnValue({
      data: {
        ...TASK,
        totalCount: 50,
        suggestions: batchSuggestions(50),
      },
      isError: false,
      error: null,
      isPending: false,
    });
    mockBulkAssetDetails();
    applyMock.mockImplementation(
      (_vars: unknown, options: { onSuccess: (out: MixcutClassifyApplyOut) => void }) =>
        options.onSuccess(applyOut({ applied: 50 })),
    );
    const user = userEvent.setup();
    renderDialog();

    const review = await screen.findByRole('list', { name: '审核分类建议' });
    expect(within(review).getAllByRole('listitem')).toHaveLength(50);
    expect(screen.getByText('全选可应用（50）')).toBeInTheDocument();

    await user.click(screen.getByRole('checkbox', { name: '全选可应用建议' }));
    await user.click(screen.getByRole('button', { name: '应用所选' }));

    expect(applyMock).toHaveBeenCalledTimes(1);
    const [variables] = applyMock.mock.calls[0] as [
      { taskId: string; body: { items: { suggestionId: string }[] } },
    ];
    expect(variables.taskId).toBe('task_1');
    expect(variables.body.items).toHaveLength(50);
    expect(variables.body.items[0].suggestionId).toBe('sug_batch_0');
    expect(variables.body.items[49].suggestionId).toBe('sug_batch_49');
  });

  it('50 条部分失败：进度计数与审核列表按真实状态渲染', async () => {
    taskMock.mockReturnValue({
      data: {
        ...TASK,
        totalCount: 50,
        suggestions: batchSuggestions(50, 45),
      },
      isError: false,
      error: null,
      isPending: false,
    });
    mockBulkAssetDetails();
    renderDialog();

    // 有结论（成功 + 失败）就算完成：45 + 5 = 50 条全部收口。
    expect(await screen.findByText('已完成 50 / 50')).toBeInTheDocument();
    expect(screen.getByText('成功（未应用） 45')).toBeInTheDocument();
    expect(screen.getByText('失败 5')).toBeInTheDocument();
    const review = screen.getByRole('list', { name: '审核分类建议' });
    expect(within(review).getAllByRole('listitem')).toHaveLength(50);
    expect(within(review).getAllByText('模型超时')).toHaveLength(5);
  });

  it('应用后已定案条目立刻失去勾选，不会用旧集合再提交一次', async () => {
    const appliedTask: MixcutClassifyTaskOut = {
      ...TASK,
      suggestions: [
        {
          ...TASK.suggestions![0],
          status: 'applied',
          appliedCategoryId: 'cat_front',
          appliedTagIds: ['tag_front'],
        },
        TASK.suggestions![1],
        TASK.suggestions![2],
        TASK.suggestions![3],
        TASK.suggestions![4],
      ],
    };
    // 任务数据随应用结果变化（真实 hook 会把响应的 task 写回缓存）
    let currentTask = TASK;
    taskMock.mockImplementation(() => ({
      data: currentTask,
      isError: false,
      error: null,
      isPending: false,
    }));
    applyMock
      .mockImplementationOnce(
        (_vars: unknown, options: { onSuccess: (out: MixcutClassifyApplyOut) => void }) => {
          currentTask = appliedTask;
          options.onSuccess(
            applyOut({
              applied: 1,
              results: [
                {
                  suggestionId: 'sug_1',
                  assetId: 'ref_a',
                  status: 'applied',
                  categoryId: 'cat_front',
                  tagIds: ['tag_front'],
                },
              ],
              task: appliedTask,
            }),
          );
        },
      )
      .mockImplementationOnce(
        (_vars: unknown, options: { onSuccess: (out: MixcutClassifyApplyOut) => void }) =>
          options.onSuccess(applyOut({ applied: 1 })),
      );
    const user = userEvent.setup();
    const view = renderDialog();

    await user.click(screen.getByRole('checkbox', { name: '应用建议：A.mp4' }));
    await user.click(screen.getByRole('button', { name: '应用所选' }));

    expect(await screen.findByText('本次已应用：前段 · 口播')).toBeInTheDocument();
    // 真实链路里应用会写回任务缓存并触发父组件重渲染，这里手动重渲染模拟那一次刷新。
    view.rerender(dialogElement());

    // 已定案的条目从派生勾选集合里消失：计数归零、按钮禁用、复选框不可再点
    expect(screen.getByText('已选 0 条')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '应用所选' })).toBeDisabled();
    const writtenCheckbox = screen.getByRole('checkbox', { name: '应用建议：A.mp4' });
    expect(writtenCheckbox).not.toBeChecked();
    expect(writtenCheckbox).toBeDisabled();
    // 同一件事只留一处：本次结果已经说明写入内容，不再重复「已写入」
    expect(screen.queryByText('已写入：前段 · 口播')).toBeNull();

    // 再全选时只勾剩下的可应用条目，旧 id 不会被重新提交
    await user.click(screen.getByRole('checkbox', { name: '全选可应用建议' }));
    await user.click(screen.getByRole('button', { name: '应用所选' }));
    expect(applyMock).toHaveBeenCalledTimes(2);
    expect(applyMock.mock.calls[1][0]).toEqual({
      taskId: 'task_1',
      body: { items: [{ suggestionId: 'sug_2', categoryId: 'cat_front', tagIds: ['tag_front_2'] }] },
    });
  });

  it('应用后的完成摘要与计数行同时给出已应用/成功（未应用）/失败/跳过，不再只剩成功 0、失败 0', async () => {
    // 应用后的任务：两条建议状态从 succeeded 变 applied（hook 会把响应的 task 写回缓存）
    const appliedTask: MixcutClassifyTaskOut = {
      ...TASK,
      suggestions: [
        {
          ...TASK.suggestions![0],
          status: 'applied',
          appliedCategoryId: 'cat_front',
          appliedTagIds: ['tag_front'],
        },
        {
          ...TASK.suggestions![1],
          status: 'applied',
          appliedCategoryId: 'cat_front',
          appliedTagIds: ['tag_front_2'],
        },
        TASK.suggestions![2],
        TASK.suggestions![3],
        TASK.suggestions![4],
      ],
    };
    taskMock.mockReturnValue({
      data: appliedTask,
      isError: false,
      error: null,
      isPending: false,
    });
    renderDialog();

    const notice = screen.getByText('分类完成').closest('[role="status"]') as HTMLElement;
    // 成功只算「还没应用」的：应用后成功归零，但同一句里给出已应用、失败与跳过
    expect(
      within(notice).getByText(
        /已应用 3 条、成功（未应用） 0 条、失败 1 条、跳过 1 条/,
      ),
    ).toBeInTheDocument();
    // 旧口径「成功 0 条、失败 0 条」不再单独出现（会让人误以为这一批什么都没做）
    expect(within(notice).queryByText(/成功 0 条、失败 0 条/)).toBeNull();

    // 进度计数行（隐藏视图仍在 DOM 里）同步补上已应用/跳过，避免 0/0 误读
    expect(screen.getByText('已应用 3')).toBeInTheDocument();
    expect(screen.getByText('成功（未应用） 0')).toBeInTheDocument();
    expect(screen.getByText('失败 1')).toBeInTheDocument();
    expect(screen.getByText('跳过 1')).toBeInTheDocument();
  });

  it('类别切到别的类别时标签选项跟着换，原类别标签不能提交', async () => {
    applyMock.mockImplementation(
      (_vars: unknown, options: { onSuccess: (out: MixcutClassifyApplyOut) => void }) =>
        options.onSuccess(applyOut({ applied: 1 })),
    );
    const user = userEvent.setup();
    renderDialog();

    await user.click(screen.getByRole('checkbox', { name: '应用建议：A.mp4' }));
    // 原类别只有「口播 / 演示」
    expect(within(rowOf('A.mp4')).getByRole('button', { name: '口播' })).toBeInTheDocument();
    expect(within(rowOf('A.mp4')).queryByRole('button', { name: '街拍' })).toBeNull();

    await user.selectOptions(screen.getByLabelText('第 1 条类别'), 'cat_back');
    // 切换到后段：旧标签消失，只剩后段词表
    expect(within(rowOf('A.mp4')).queryByRole('button', { name: '口播' })).toBeNull();
    expect(within(rowOf('A.mp4')).getByRole('button', { name: '街拍' })).toBeInTheDocument();

    await user.click(within(rowOf('A.mp4')).getByRole('button', { name: '街拍' }));
    await user.click(screen.getByRole('button', { name: '应用所选' }));

    expect(applyMock).toHaveBeenCalledWith(
      {
        taskId: 'task_1',
        body: { items: [{ suggestionId: 'sug_1', categoryId: 'cat_back', tagIds: ['tag_back'] }] },
      },
      expect.anything(),
    );
  });

  it('未选类别表示明确跳过：提示将跳过并以 null 类别提交', async () => {
    applyMock.mockImplementation(
      (_vars: unknown, options: { onSuccess: (out: MixcutClassifyApplyOut) => void }) =>
        options.onSuccess(applyOut({ skipped: 1 })),
    );
    const user = userEvent.setup();
    renderDialog();

    await user.click(screen.getByRole('checkbox', { name: '应用建议：B.mp4' }));
    await user.selectOptions(screen.getByLabelText('第 2 条类别'), '');

    expect(screen.getByText(/其中 1 条将按「跳过」处理（未选类别或原类别已删除）/)).toBeInTheDocument();
    expect(
      within(rowOf('B.mp4')).getByText('未选类别：应用时按「跳过」处理，素材保持未分类'),
    ).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: '应用所选' }));
    expect(applyMock).toHaveBeenCalledWith(
      {
        taskId: 'task_1',
        body: { items: [{ suggestionId: 'sug_2', categoryId: null, tagIds: [] }] },
      },
      expect.anything(),
    );
  });

  it('校验失败保持 succeeded：显示上次拒绝原因，修正后可再次应用', async () => {
    applyMock.mockImplementation(
      (_vars: unknown, options: { onSuccess: (out: MixcutClassifyApplyOut) => void }) =>
        options.onSuccess(
          applyOut({
            skipped: 1,
            results: [
              {
                suggestionId: 'sug_1',
                assetId: 'ref_a',
                status: 'skipped',
                reason: '标签不属于所选类别，未应用',
              },
            ],
            task: TASK,
          }),
        ),
    );
    const user = userEvent.setup();
    renderDialog();

    await user.click(screen.getByRole('checkbox', { name: '应用建议：A.mp4' }));
    await user.click(screen.getByRole('button', { name: '应用所选' }));

    expect(
      await screen.findByText(/上次未应用：标签不属于所选类别，未应用；改对后可再次应用/),
    ).toBeInTheDocument();
    // 建议仍是「已出建议」，保留勾选与编辑区，改对后能重试
    expect(
      within(screen.getByRole('list', { name: '审核分类建议' })).getAllByText('已出建议'),
    ).toHaveLength(2);
    expect(screen.getByLabelText('第 1 条类别')).toBeInTheDocument();
    expect(screen.getByRole('checkbox', { name: '应用建议：A.mp4' })).toBeChecked();

    await user.selectOptions(screen.getByLabelText('第 1 条类别'), 'cat_back');
    await user.click(screen.getByRole('button', { name: '应用所选' }));
    expect(applyMock).toHaveBeenCalledTimes(2);
    expect(applyMock.mock.calls[1][0]).toEqual({
      taskId: 'task_1',
      body: { items: [{ suggestionId: 'sug_1', categoryId: 'cat_back', tagIds: [] }] },
    });
  });

  it('部分成功不清空其它条目的结果', async () => {
    applyMock
      .mockImplementationOnce(
        (_vars: unknown, options: { onSuccess: (out: MixcutClassifyApplyOut) => void }) =>
          options.onSuccess(
            applyOut({
              applied: 1,
              results: [
                {
                  suggestionId: 'sug_1',
                  assetId: 'ref_a',
                  status: 'applied',
                  categoryId: 'cat_front',
                  tagIds: ['tag_front'],
                },
              ],
              task: {
                ...TASK,
                suggestions: [
                  { ...TASK.suggestions![0], status: 'applied' },
                  TASK.suggestions![1],
                  TASK.suggestions![2],
                  TASK.suggestions![3],
                  TASK.suggestions![4],
                ],
              },
            }),
          ),
      )
      .mockImplementationOnce(
        (_vars: unknown, options: { onSuccess: (out: MixcutClassifyApplyOut) => void }) =>
          options.onSuccess(
            applyOut({
              skipped: 1,
              results: [
                {
                  suggestionId: 'sug_2',
                  assetId: 'ref_b',
                  status: 'skipped',
                  reason: '素材已经有类别，可能已被人工处理，未覆盖人工结果',
                },
              ],
              task: {
                ...TASK,
                suggestions: [
                  { ...TASK.suggestions![0], status: 'applied' },
                  { ...TASK.suggestions![1], status: 'skipped', error: '素材已经有类别' },
                  TASK.suggestions![2],
                  TASK.suggestions![3],
                  TASK.suggestions![4],
                ],
              },
            }),
          ),
      );
    const user = userEvent.setup();
    renderDialog();

    await user.click(screen.getByRole('checkbox', { name: '应用建议：A.mp4' }));
    await user.click(screen.getByRole('button', { name: '应用所选' }));
    expect(await screen.findByText('本次已应用：前段 · 口播')).toBeInTheDocument();

    await user.click(screen.getByRole('checkbox', { name: '应用建议：B.mp4' }));
    await user.click(screen.getByRole('button', { name: '应用所选' }));

    expect(await screen.findByText(/上次未应用：素材已经有类别/)).toBeInTheDocument();
    // 第一条的结果没有被第二次请求清掉
    expect(screen.getByText('本次已应用：前段 · 口播')).toBeInTheDocument();
  });

  it('没有分类权限时应用按钮禁用并说明', async () => {
    renderDialog(false);

    expect(screen.getByText('没有应用权限')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '应用所选' })).toBeDisabled();
    expect(screen.getByRole('checkbox', { name: '全选可应用建议' })).toBeDisabled();
    expect(screen.getByRole('checkbox', { name: '应用建议：A.mp4' })).toBeDisabled();
  });

  it('失败建议可单条重试', async () => {
    retryMock.mockImplementation(
      (_vars: unknown, options: { onSuccess: () => void }) => options.onSuccess(),
    );
    const user = userEvent.setup();
    renderDialog();

    await user.click(screen.getByRole('button', { name: '重试这条' }));
    expect(retryMock).toHaveBeenCalledWith(
      { taskId: 'task_1', suggestionId: 'sug_3' },
      expect.anything(),
    );
  });
});

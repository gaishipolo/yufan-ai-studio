import { useState } from 'react';
import { fireEvent, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type {
  MixcutCategoryOut,
  MixcutFolderOut,
  MixcutTagOut,
} from '@/shared/api/schema';
import { SegmentEditor, type SegmentRangeRow } from './SegmentEditor';

/**
 * 候选池明细由后端解析：编辑器与「补充/取消」选择器、只读预览同源，
 * 这里喂一份固定结果，避免用例去猜后端口径。
 */
const { previewMock, PREVIEW } = vi.hoisted(() => ({
  previewMock: vi.fn(),
  PREVIEW: {
    segmentKey: 's1',
    categoryId: 'cat_front',
    candidateCount: 1,
    eligibleCount: 1,
    scopeCount: 1,
    scopeTruncated: false,
    scopeAssets: [
      {
        libraryAssetId: 'lib_in',
        referenceId: 'ref_in',
        name: '范围内.mp4',
        durationSec: 12,
        folderId: 'f_root',
        folderName: '根目录',
        tagIds: ['tag_a'],
        inScope: true,
        inPool: true,
      },
    ],
    outsideCount: 0,
    outsideTruncated: false,
    outsideAssets: [],
  },
}));

vi.mock('@app/entities/mixcut/api/mixcut.queries', () => ({
  useMixcutPoolPreview: previewMock,
}));

const CATEGORIES: MixcutCategoryOut[] = [
  { id: 'cat_front', name: '前段', sortOrder: 1, assetCount: 5, frameworkCount: 0 },
  { id: 'cat_back', name: '后段', sortOrder: 2, assetCount: 2, frameworkCount: 0 },
];

const TAGS: MixcutTagOut[] = [
  { id: 'tag_a', categoryId: 'cat_front', name: '口播', sortOrder: 1, assetCount: 0, frameworkCount: 0 },
  { id: 'tag_b', categoryId: 'cat_front', name: '夜景', sortOrder: 2, assetCount: 0, frameworkCount: 0 },
  { id: 'tag_back', categoryId: 'cat_back', name: '后段专属', sortOrder: 3, assetCount: 0, frameworkCount: 0 },
];

const FOLDERS: MixcutFolderOut[] = [
  { id: 'f_root', productId: 'prod_1', parentId: '', name: '根', sortOrder: 1, assetCount: 2 },
  {
    id: 'f_child',
    productId: 'prod_1',
    parentId: 'f_root',
    name: '子',
    sortOrder: 1,
    assetCount: 1,
  },
];

function row(overrides: Partial<SegmentRangeRow> = {}): SegmentRangeRow {
  return { key: 's1', categoryId: 'cat_front', tagIds: [], folderIds: [], ...overrides };
}

/**
 * 受控复现：编辑结果写回 state 再回灌给编辑器（与真实调用方的用法一致），
 * 同时把当前行序列化出来，断言「写回了什么」而不是依赖样式。
 */
function Harness({
  initial,
  folders,
  poolCounts,
  poolDurations,
  productId,
}: {
  initial: SegmentRangeRow[];
  folders?: MixcutFolderOut[];
  poolCounts?: Record<string, number>;
  poolDurations?: Record<string, { min: number | null; max: number | null }>;
  productId?: string;
}) {
  const [rows, setRows] = useState(initial);
  return (
    <div>
      <output data-testid="rows">{JSON.stringify(rows)}</output>
      <SegmentEditor
        segments={rows}
        categories={CATEGORIES}
        tags={TAGS}
        folders={folders}
        productId={productId}
        poolCounts={poolCounts}
        poolDurations={poolDurations}
        onChange={setRows}
      />
    </div>
  );
}

function writtenRows(): SegmentRangeRow[] {
  return JSON.parse(screen.getByTestId('rows').textContent ?? '[]') as SegmentRangeRow[];
}

describe('段范围编辑 · 候选数', () => {
  beforeEach(() => {
    previewMock.mockReset().mockReturnValue({
      data: PREVIEW,
      isLoading: false,
      isPending: false,
      isError: false,
    });
  });

  it('有估算结果时显示「N 条可选」，没有再退回类别规模', () => {
    const { rerender } = render(<Harness initial={[row()]} poolCounts={{ s1: 3 }} />);
    expect(screen.getByText('3 条可选')).toBeInTheDocument();

    rerender(<Harness initial={[row()]} />);
    expect(screen.getByText('5 条类别')).toBeInTheDocument();
  });

  it('候选数按段 key 取值：两段各显示自己的数量', () => {
    render(
      <Harness
        initial={[row(), row({ key: 's2', categoryId: 'cat_back' })]}
        poolCounts={{ s1: 3, s2: 1 }}
      />,
    );
    expect(screen.getByText('3 条可选')).toBeInTheDocument();
    expect(screen.getByText('1 条可选')).toBeInTheDocument();
  });

  it('0 条也如实显示，不因为缺口藏起来', () => {
    render(<Harness initial={[row()]} poolCounts={{ s1: 0 }} />);
    expect(screen.getByText('0 条可选')).toBeInTheDocument();
  });
});

describe('段范围编辑 · 时长区间', () => {
  it('候选素材下面显示这一段的时长区间', () => {
    render(
      <Harness
        initial={[row()]}
        poolCounts={{ s1: 3 }}
        poolDurations={{ s1: { min: 4, max: 6 } }}
      />,
    );
    expect(screen.getByText(/^约 4s/)).toBeInTheDocument();
  });

  it('时长说不准时不显示，也不留空壳', () => {
    render(
      <Harness
        initial={[row()]}
        poolCounts={{ s1: 3 }}
        poolDurations={{ s1: { min: null, max: null } }}
      />,
    );
    expect(screen.queryByText(/^约/)).not.toBeInTheDocument();
  });

  it('没有估算结果时不显示时长区间', () => {
    render(<Harness initial={[row()]} poolCounts={{ s1: 3 }} />);
    expect(screen.queryByText(/^约/)).not.toBeInTheDocument();
  });
});

describe('段范围编辑 · 素材预览', () => {
  beforeEach(() => {
    previewMock.mockReset().mockReturnValue({
      data: PREVIEW,
      isLoading: false,
      isPending: false,
      isError: false,
    });
  });

  it('工单模式下点候选素材能看到这一段会用到的素材', async () => {
    const user = userEvent.setup();
    render(
      <Harness
        initial={[row()]}
        folders={FOLDERS}
        productId="prod_1"
        poolCounts={{ s1: 1 }}
      />,
    );

    await user.click(screen.getByRole('button', { name: '第 1 段候选素材' }));
    expect(screen.getByText('范围内.mp4')).toBeInTheDocument();
    expect(screen.getByText(/这一段会进池 1 条/)).toBeInTheDocument();
  });

  it('框架模式没有预览入口：框架不绑产品，查不了这一段的候选池', () => {
    render(<Harness initial={[row()]} poolCounts={{ s1: 1 }} />);
    expect(
      screen.queryByRole('button', { name: '第 1 段候选素材' }),
    ).not.toBeInTheDocument();
  });
});

describe('段范围编辑 · 目录与标签', () => {
  it('框架模式（不传 folders）没有目录列，避免把目录写进配方', () => {
    render(<Harness initial={[row()]} />);
    expect(screen.queryByLabelText('第 1 段目录')).not.toBeInTheDocument();
  });

  it('目录可多选；选「全部目录」清空', async () => {
    const user = userEvent.setup();
    render(<Harness initial={[row()]} folders={FOLDERS} />);

    expect(screen.getByLabelText('第 1 段全部目录')).toBeChecked();

    await user.click(screen.getByLabelText('第 1 段目录 子'));
    expect(writtenRows()[0].folderIds).toEqual(['f_child']);
    expect(screen.getByText('已选 1 个目录')).toBeInTheDocument();

    await user.click(screen.getByLabelText('第 1 段目录 根'));
    expect(writtenRows()[0].folderIds).toEqual(['f_child', 'f_root']);
    expect(screen.getByText('已选 2 个目录')).toBeInTheDocument();

    await user.click(screen.getByLabelText('第 1 段全部目录'));
    expect(writtenRows()[0].folderIds).toEqual([]);
  });

  it('标签组内多选：点一个加进去，再点取消', async () => {
    const user = userEvent.setup();
    render(<Harness initial={[row()]} />);

    await user.click(screen.getByRole('button', { name: '口播' }));
    await user.click(screen.getByRole('button', { name: '夜景' }));
    expect(writtenRows()[0].tagIds).toEqual(['tag_a', 'tag_b']);

    await user.click(screen.getByRole('button', { name: '口播' }));
    expect(writtenRows()[0].tagIds).toEqual(['tag_b']);
  });

  it('改类别写回 categoryId', async () => {
    const user = userEvent.setup();
    render(<Harness initial={[row()]} poolCounts={{ s1: 3 }} />);

    await user.selectOptions(screen.getByLabelText('第 1 段类别'), 'cat_back');
    expect(writtenRows()[0].categoryId).toBe('cat_back');
    expect(screen.getByText('3 条可选')).toBeInTheDocument();
  });
});

describe('段范围编辑 · 手选例外', () => {
  it('工单模式显示每段的补充数与取消数，并提供入口', () => {
    render(
      <Harness
        initial={[row({ includeAssetIds: ['lib_a', 'lib_b'], excludeAssetIds: ['lib_c'] })]}
        folders={FOLDERS}
        productId="prod_1"
        poolCounts={{ s1: 2 }}
      />,
    );

    expect(screen.getByText('补充 / 取消')).toBeInTheDocument();
    const entry = screen.getByRole('button', { name: '第 1 段补充或取消素材' });
    expect(entry).toHaveTextContent('补 2 · 取 1');
    // 候选数与手选数分列显示，别把「补了几条」当成「能出几条」
    expect(screen.getByText('2 条可选')).toBeInTheDocument();
  });

  it('框架模式不出现手选例外列（框架不存工单级例外）', () => {
    render(
      <Harness
        initial={[row({ includeAssetIds: ['lib_a'], excludeAssetIds: [] })]}
        folders={FOLDERS}
      />,
    );

    expect(screen.queryByText('补充 / 取消')).not.toBeInTheDocument();
    expect(
      screen.queryByRole('button', { name: '第 1 段补充或取消素材' }),
    ).not.toBeInTheDocument();
  });

  it('改类别清空旧类别的手选与标签（类别是硬边界）', async () => {
    const user = userEvent.setup();
    render(
      <Harness
        initial={[
          row({
            includeAssetIds: ['lib_out'],
            excludeAssetIds: ['lib_in'],
            tagIds: ['tag_a'],
          }),
        ]}
        folders={FOLDERS}
        productId="prod_1"
      />,
    );

    await user.selectOptions(screen.getByLabelText('第 1 段类别'), 'cat_back');
    expect(writtenRows()[0].categoryId).toBe('cat_back');
    expect(writtenRows()[0].includeAssetIds).toEqual([]);
    expect(writtenRows()[0].excludeAssetIds).toEqual([]);
    expect(writtenRows()[0].tagIds).toEqual([]);
  });

  it('标签只显示当前类别的词表', async () => {
    const user = userEvent.setup();
    render(<Harness initial={[row()]} />);

    expect(screen.getByText('口播')).toBeInTheDocument();
    expect(screen.queryByText('后段专属')).not.toBeInTheDocument();

    await user.selectOptions(screen.getByLabelText('第 1 段类别'), 'cat_back');
    expect(screen.queryByText('口播')).not.toBeInTheDocument();
    expect(screen.getByText('后段专属')).toBeInTheDocument();
  });
});

describe('段范围编辑 · 至少保留一段', () => {
  it('只剩一段时删除按钮禁用，点击也不会写出 0 段', async () => {
    const user = userEvent.setup();
    render(<Harness initial={[row()]} />);

    const remove = screen.getByRole('button', { name: '删除第 1 段' });
    expect(remove).toBeDisabled();
    expect(remove).toHaveAttribute('title', '至少保留一段');
    await user.click(remove);
    expect(writtenRows()).toHaveLength(1);
  });

  it('两段时可以删到一段；删到只剩一段后按钮随即禁用', async () => {
    const user = userEvent.setup();
    render(<Harness initial={[row(), row({ key: 's2' })]} />);

    await user.click(screen.getByRole('button', { name: '删除第 2 段' }));
    expect(writtenRows()).toHaveLength(1);

    expect(screen.getByRole('button', { name: '删除第 1 段' })).toBeDisabled();
  });
});

describe('段范围编辑 · 片段时长', () => {
  it('填 3.5 写回 clipDurationSec；清空后字段消失', () => {
    render(<Harness initial={[row()]} />);
    const input = screen.getByLabelText('第 1 段片段时长（秒）');

    fireEvent.change(input, { target: { value: '3.5' } });
    expect(writtenRows()[0].clipDurationSec).toBe(3.5);

    fireEvent.change(input, { target: { value: '' } });
    expect(writtenRows()[0].clipDurationSec).toBeUndefined();
  });

  it('夹到 0.1–600 并保留一位小数', () => {
    render(<Harness initial={[row()]} />);
    const input = screen.getByLabelText('第 1 段片段时长（秒）');

    fireEvent.change(input, { target: { value: '3.46' } });
    expect(writtenRows()[0].clipDurationSec).toBe(3.5);

    fireEvent.change(input, { target: { value: '0.01' } });
    expect(writtenRows()[0].clipDurationSec).toBe(0.1);

    fireEvent.change(input, { target: { value: '999' } });
    expect(writtenRows()[0].clipDurationSec).toBe(600);
  });

  it('提示文案说明留空/镜头边界/短素材', () => {
    render(<Harness initial={[row()]} />);

    expect(screen.getByTitle(/留空=整条原片/)).toBeInTheDocument();
    expect(screen.getByTitle(/镜头边界/)).toBeInTheDocument();
    expect(screen.getByTitle(/按实际长度/)).toBeInTheDocument();
  });
});

describe('段范围编辑 · 倍速/音量/转场', () => {
  it('2x / 50% / 叠化写回；默认值回到 undefined；首段转场禁用', () => {
    render(
      <Harness
        initial={[
          row(),
          row({ key: 's2', categoryId: 'cat_back' }),
        ]}
      />,
    );

    expect(screen.getByLabelText('第 1 段转场')).toBeDisabled();

    fireEvent.change(screen.getByLabelText('第 2 段倍速'), { target: { value: '2' } });
    fireEvent.change(screen.getByLabelText('第 2 段音量（%）'), { target: { value: '50' } });
    fireEvent.change(screen.getByLabelText('第 2 段转场'), { target: { value: 'dissolve' } });

    const rows = writtenRows();
    expect(rows[1].speed).toBe(2);
    expect(rows[1].volume).toBe(0.5);
    expect(rows[1].transition).toBe('dissolve');

    fireEvent.change(screen.getByLabelText('第 2 段倍速'), { target: { value: '1' } });
    fireEvent.change(screen.getByLabelText('第 2 段音量（%）'), { target: { value: '100' } });
    fireEvent.change(screen.getByLabelText('第 2 段转场'), { target: { value: 'none' } });

    const reset = writtenRows();
    expect(reset[1].speed).toBeUndefined();
    expect(reset[1].volume).toBeUndefined();
    expect(reset[1].transition).toBeUndefined();
  });
});

import { useState } from 'react';
import { fireEvent, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { MixcutOrderSegment, MixcutTagOut } from '@/shared/api/schema';
import { ManualExceptionPicker } from './ManualExceptionPicker';

/**
 * 池子明细由后端解析，这里只喂一份典型结果：后端把范围内、范围外分成两组
 * 各自截断返回，前端按当前模式选对应那一组。
 */
const { previewMock, PREVIEW } = vi.hoisted(() => ({
  previewMock: vi.fn(),
  PREVIEW: {
    segmentKey: 's1',
    categoryId: 'cat_front',
    candidateCount: 2,
    eligibleCount: 3,
    scopeCount: 2,
    scopeTruncated: false,
    scopeAssets: [
      {
        libraryAssetId: 'lib_in',
        referenceId: 'ref_in',
        name: '范围内.mp4',
        folderId: 'f_root',
        folderName: '根目录',
        tagIds: ['tag_a'],
        inScope: true,
        inPool: true,
      },
      {
        libraryAssetId: 'lib_cut',
        referenceId: 'ref_cut',
        name: '已取消.mp4',
        folderId: 'f_root',
        folderName: '根目录',
        tagIds: [],
        inScope: true,
        inPool: false,
      },
    ],
    outsideCount: 1,
    outsideTruncated: false,
    maxManual: 500,
    outsideAssets: [
      {
        libraryAssetId: 'lib_out',
        referenceId: 'ref_out',
        name: '范围外.mp4',
        folderId: '',
        folderName: '',
        tagIds: [],
        inScope: false,
        inPool: false,
      },
    ],
  },
}));

vi.mock('@app/entities/mixcut/api/mixcut.queries', () => ({
  useMixcutPoolPreview: previewMock,
}));

const TAGS: MixcutTagOut[] = [
  { id: 'tag_a', categoryId: 'cat_front', name: '口播', sortOrder: 1, assetCount: 1, frameworkCount: 0 },
];

function segment(overrides: Partial<MixcutOrderSegment> = {}): MixcutOrderSegment {
  return {
    key: 's1',
    categoryId: 'cat_front',
    tagIds: [],
    folderIds: [],
    includeAssetIds: [],
    excludeAssetIds: [],
    ...overrides,
  };
}

function Harness({ initial }: { initial: MixcutOrderSegment }) {
  const [current, setCurrent] = useState(initial);
  return (
    <div>
      <output data-testid="segment">{JSON.stringify(current)}</output>
      <ManualExceptionPicker
        open
        index={1}
        productId="prod_1"
        segment={current}
        tags={TAGS}
        onChange={(patch) => setCurrent((row) => ({ ...row, ...patch }))}
        onClose={() => {}}
      />
    </div>
  );
}

function written(): MixcutOrderSegment {
  return JSON.parse(screen.getByTestId('segment').textContent ?? '{}') as MixcutOrderSegment;
}

describe('段手选例外 · 补充与取消', () => {
  beforeEach(() => {
    previewMock.mockReset().mockReturnValue({
      data: PREVIEW,
      isLoading: false,
      isPending: false,
      isError: false,
    });
  });

  it('补充只列范围外的原片，勾选后写进 includeAssetIds', async () => {
    const user = userEvent.setup();
    render(<Harness initial={segment()} />);

    // 页脚与顶部：总数、候选数都对得上后端的解析结果
    expect(screen.getByText(/当前产品 \+ 类别共 3 条素材，候选 2 条/)).toBeInTheDocument();
    expect(screen.queryByText('范围内.mp4')).not.toBeInTheDocument();
    expect(screen.getByText('范围外.mp4')).toBeInTheDocument();
    expect(previewMock).toHaveBeenCalledWith(
      'prod_1',
      expect.objectContaining({ key: 's1', categoryId: 'cat_front' }),
      { enabled: true },
    );

    await user.click(screen.getByLabelText('补充 范围外.mp4'));
    expect(written().includeAssetIds).toEqual(['lib_out']);

    await user.click(screen.getByLabelText('补充 范围外.mp4'));
    expect(written().includeAssetIds).toEqual([]);
  });

  it('取消列的是当前候选池，显示目录与标签上下文', async () => {
    const user = userEvent.setup();
    render(<Harness initial={segment()} />);

    await user.click(screen.getByRole('radio', { name: '取消 0' }));
    expect(screen.getByText('范围内.mp4')).toBeInTheDocument();
    expect(screen.getAllByText('目录：根目录').length).toBeGreaterThan(0);
    expect(screen.getByText('口播')).toBeInTheDocument();
    expect(screen.queryByText('范围外.mp4')).not.toBeInTheDocument();

    await user.click(screen.getByLabelText('取消 范围内.mp4'));
    expect(written().excludeAssetIds).toEqual(['lib_in']);
  });

  it('同一原片只站一侧：补充时把它从取消里摘掉', async () => {
    const user = userEvent.setup();
    render(<Harness initial={segment({ includeAssetIds: [], excludeAssetIds: ['lib_out'] })} />);

    // 已取消的范围外原片仍出现在补充列表里（可反选），勾选补充会摘掉取消
    await user.click(screen.getByLabelText('补充 范围外.mp4'));
    expect(written().includeAssetIds).toEqual(['lib_out']);
    expect(written().excludeAssetIds).toEqual([]);
  });

  it('补充侧截断只说范围外那一组的前 N 条', () => {
    previewMock.mockReturnValue({
      data: { ...PREVIEW, outsideCount: 900, outsideTruncated: true },
      isLoading: false,
      isPending: false,
      isError: false,
    });
    render(<Harness initial={segment()} />);
    expect(screen.getByText(/范围外素材共 900 条，这里只列前 1 条/)).toBeInTheDocument();
  });

  it('取消侧截断只说范围内那一组，并提示收窄会换一批条目', async () => {
    const user = userEvent.setup();
    previewMock.mockReturnValue({
      data: { ...PREVIEW, scopeCount: 900, scopeTruncated: true },
      isLoading: false,
      isPending: false,
      isError: false,
    });
    render(<Harness initial={segment()} />);

    await user.click(screen.getByRole('radio', { name: '取消 0' }));
    expect(screen.getByText(/所选范围内共 900 条，这里只列前 2 条/)).toBeInTheDocument();
    expect(screen.getByText(/收窄目录或标签会换一批条目/)).toBeInTheDocument();
  });

  it('取消侧只列范围内那一组：范围外再多也不掺进来', async () => {
    const user = userEvent.setup();
    previewMock.mockReturnValue({
      data: {
        ...PREVIEW,
        outsideCount: 250,
        outsideTruncated: true,
        outsideAssets: [
          ...PREVIEW.outsideAssets,
          {
            libraryAssetId: 'lib_out_2',
            referenceId: 'ref_out_2',
            name: '范围外二.mp4',
            folderId: '',
            folderName: '',
            tagIds: [],
            inScope: false,
            inPool: false,
          },
        ],
      },
      isLoading: false,
      isPending: false,
      isError: false,
    });
    render(<Harness initial={segment()} />);

    await user.click(screen.getByRole('radio', { name: '取消 0' }));
    // 取回范围外素材再多，取消侧也只看范围内那一组（目标素材不会被挤掉）
    expect(screen.getByText('范围内.mp4')).toBeInTheDocument();
    expect(screen.queryByText('范围外.mp4')).not.toBeInTheDocument();
    expect(screen.queryByText('范围外二.mp4')).not.toBeInTheDocument();
  });

  it('范围内为空时不说「候选池还是空的」，直接说清这一侧没有素材', async () => {
    const user = userEvent.setup();
    previewMock.mockReturnValue({
      data: {
        ...PREVIEW,
        scopeCount: 0,
        scopeAssets: [],
        candidateCount: 0,
        outsideCount: 250,
        outsideTruncated: true,
      },
      isLoading: false,
      isPending: false,
      isError: false,
    });
    render(<Harness initial={segment()} />);

    await user.click(screen.getByRole('radio', { name: '取消 0' }));
    expect(screen.queryByText(/候选池还是空的/)).not.toBeInTheDocument();
    expect(screen.getByText(/所选目录与标签范围内没有素材/)).toBeInTheDocument();
    expect(screen.queryByText('范围外.mp4')).not.toBeInTheDocument();
  });

  it('范围变化后失效的取消仍能反选：已取消的原片一直在列表里', async () => {
    const user = userEvent.setup();
    // lib_out 现在不在范围内，但配置里还留着「取消」：不列出来就永远删不掉
    render(<Harness initial={segment({ excludeAssetIds: ['lib_out'] })} />);

    await user.click(screen.getByRole('radio', { name: '取消 1' }));
    expect(screen.getByText('范围外.mp4')).toBeInTheDocument();
    expect(screen.getByText('范围外')).toBeInTheDocument();

    await user.click(screen.getByLabelText('取消 范围外.mp4'));
    expect(written().excludeAssetIds).toEqual([]);
  });

  it('池子解析失败时给一条不依赖后端的出口：清空补充/取消', async () => {
    const user = userEvent.setup();
    previewMock.mockReturnValue({
      data: undefined,
      isLoading: false,
      isPending: false,
      isError: true,
      error: new Error('补充的素材在当前产品与类别下没有可用的素材'),
    });
    render(
      <Harness
        initial={segment({ includeAssetIds: ['lib_gone'], excludeAssetIds: ['lib_in'] })}
      />,
    );

    expect(screen.getByText(/可以先清空补充\/取消，或调整目录与标签后再试/)).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: '清空补充/取消' }));
    expect(written().includeAssetIds).toEqual([]);
    expect(written().excludeAssetIds).toEqual([]);
  });
});
describe('段手选例外 · 每侧上限', () => {
  const OUT_2 = {
    libraryAssetId: 'lib_out_2',
    referenceId: 'ref_out_2',
    name: '范围外二.mp4',
    folderId: '',
    folderName: '',
    tagIds: [],
    inScope: false,
    inPool: false,
  };

  function previewWith(data: Record<string, unknown>) {
    previewMock.mockReset().mockReturnValue({
      data,
      isLoading: false,
      isPending: false,
      isError: false,
    });
  }

  beforeEach(() => {
    previewWith({
      ...PREVIEW,
      maxManual: 1,
      outsideCount: 2,
      outsideAssets: [...PREVIEW.outsideAssets, OUT_2],
    });
  });

  it('补充达到上限后新增被禁用，点击不生效；反选后名额释放', async () => {
    const user = userEvent.setup();
    render(<Harness initial={segment()} />);

    await user.click(screen.getByLabelText('补充 范围外.mp4'));
    expect(written().includeAssetIds).toEqual(['lib_out']);

    const second = screen.getByLabelText('补充 范围外二.mp4');
    expect(second).toBeDisabled();
    fireEvent.click(second);
    expect(written().includeAssetIds).toEqual(['lib_out']);

    expect(screen.getByText(/补充 1\/1/)).toBeInTheDocument();
    expect(screen.getByText(/补充最多 1 条/)).toBeInTheDocument();

    // 已选条目仍可反选，反选后另一条恢复可选
    await user.click(screen.getByLabelText('补充 范围外.mp4'));
    expect(written().includeAssetIds).toEqual([]);
    expect(screen.getByLabelText('补充 范围外二.mp4')).not.toBeDisabled();

    await user.click(screen.getByLabelText('补充 范围外二.mp4'));
    expect(written().includeAssetIds).toEqual(['lib_out_2']);
  });

  it('补充达上限不影响取消侧新增（两侧独立计数）', async () => {
    const user = userEvent.setup();
    render(<Harness initial={segment()} />);

    await user.click(screen.getByLabelText('补充 范围外.mp4'));
    expect(written().includeAssetIds).toEqual(['lib_out']);

    await user.click(screen.getByRole('radio', { name: '取消 0' }));
    await user.click(screen.getByLabelText('取消 范围内.mp4'));
    expect(written().excludeAssetIds).toEqual(['lib_in']);
    expect(screen.getByText(/取消 1\/1/)).toBeInTheDocument();
  });

  it('取消达上限不影响补充侧新增', async () => {
    const user = userEvent.setup();
    render(<Harness initial={segment({ excludeAssetIds: ['lib_in'] })} />);

    await user.click(screen.getByRole('radio', { name: '取消 1' }));
    expect(screen.getByLabelText('取消 已取消.mp4')).toBeDisabled();

    await user.click(screen.getByRole('radio', { name: '补充 0' }));
    const outside = screen.getByLabelText('补充 范围外.mp4');
    expect(outside).not.toBeDisabled();
    await user.click(outside);
    expect(written().includeAssetIds).toEqual(['lib_out']);
  });

  it('maxManual 缺失时不封顶，并提示上限未知', async () => {
    const user = userEvent.setup();
    previewWith({
      ...PREVIEW,
      maxManual: null,
      outsideCount: 2,
      outsideAssets: [...PREVIEW.outsideAssets, OUT_2],
    });
    render(<Harness initial={segment()} />);

    expect(screen.getByText(/上限未知/)).toBeInTheDocument();
    await user.click(screen.getByLabelText('补充 范围外.mp4'));
    const second = screen.getByLabelText('补充 范围外二.mp4');
    expect(second).not.toBeDisabled();
    await user.click(second);
    expect(written().includeAssetIds).toEqual(['lib_out', 'lib_out_2']);
  });
});

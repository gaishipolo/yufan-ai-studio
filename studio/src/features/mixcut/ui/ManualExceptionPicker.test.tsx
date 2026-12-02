import { useState } from 'react';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { MixcutOrderSegment, MixcutTagOut } from '@/shared/api/schema';
import { ManualExceptionPicker } from './ManualExceptionPicker';

/**
 * 池子明细由后端解析，这里只喂一份典型结果：
 * 范围内一条（有目录/标签）、范围外一条（可补充）、取消一条仍在列表里（可反选）。
 */
const { previewMock, PREVIEW } = vi.hoisted(() => ({
  previewMock: vi.fn(),
  PREVIEW: {
    segmentKey: 's1',
    categoryId: 'cat_front',
    candidateCount: 2,
    eligibleCount: 3,
    truncated: false,
    assets: [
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

vi.mock('@/entities/mixcut/api/mixcut.queries', () => ({
  useMixcutPoolPreview: previewMock,
}));

const TAGS: MixcutTagOut[] = [
  { id: 'tag_a', name: '口播', sortOrder: 1, assetCount: 1, frameworkCount: 0 },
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
    expect(screen.getByText('目录：根目录')).toBeInTheDocument();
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

  it('候选更大时说明只列了前 N 条', () => {
    previewMock.mockReturnValue({
      data: { ...PREVIEW, truncated: true, eligibleCount: 900 },
      isLoading: false,
      isPending: false,
      isError: false,
    });
    render(<Harness initial={segment()} />);
    expect(screen.getByText(/只列出前 2 条/)).toBeInTheDocument();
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
      error: new Error('补充的素材在当前产品与类别下没有任何引用'),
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
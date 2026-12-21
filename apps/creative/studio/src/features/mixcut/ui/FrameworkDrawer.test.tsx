import { act, fireEvent, render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { MixcutCategoryOut, MixcutFrameworkOut } from '@/shared/api/schema';
import { ApiError } from '@/shared/api/types';
import { FrameworkDrawer } from './FrameworkDrawer';

/**
 * 框架保存/新建/删除的错误必须走统一翻译：后端把具体秒数放在 `details.reason`，
 * 只显示 `error.message` 时用户看不到「全局 90 秒、自己填了 120 秒」。
 */
const h = vi.hoisted(() => ({
  list: { current: {} as Record<string, unknown> },
  listRefetch: vi.fn(),
  limits: { current: {} as Record<string, unknown> },
  // 模拟「关闭→打开」只发一次请求：React Query 在 enabled=true 时才取数
  limitsEnabled: { current: false },
  limitsRequestCount: { current: 0 },
  createMutate: vi.fn(),
  updateMutate: vi.fn(),
  removeMutate: vi.fn(),
  toastMock: vi.fn(),
  segmentProps: { current: null as Record<string, unknown> | null },
}));

vi.mock('@app/entities/mixcut/api/mixcut.queries', () => ({
  useMixcutLimits: (options: { enabled?: boolean } = {}) => {
    const enabled = options.enabled ?? true;
    if (enabled && !h.limitsEnabled.current) h.limitsRequestCount.current += 1;
    h.limitsEnabled.current = enabled;
    return h.limits.current;
  },
  useMixcutFrameworks: () => h.list.current,
  useSaveMixcutFramework: () => ({
    create: { mutate: h.createMutate, isPending: false },
    update: { mutate: h.updateMutate, isPending: false },
    remove: { mutate: h.removeMutate, isPending: false },
  }),
}));
vi.mock('@/shared/access/use-access', () => ({ useCan: () => true }));
vi.mock('@/shared/lib/toast', () => ({ toast: h.toastMock }));
// 框架弹窗本任务只验错误翻译：段编辑器另有测试，替换掉省掉一层查询
vi.mock('./SegmentEditor', () => ({
  SegmentEditor: (props: Record<string, unknown>) => {
    h.segmentProps.current = props;
    return null;
  },
}));

const CATEGORIES: MixcutCategoryOut[] = [
  { id: 'cat_front', name: '前段', sortOrder: 1, assetCount: 2, frameworkCount: 0 },
];

const FRAMEWORK: MixcutFrameworkOut = {
  id: 'fw_1',
  name: '日常配方',
  ownerId: 'u1',
  config: {
    schemaVersion: 2,
    segments: [{ key: 's1', categoryId: 'cat_front', tagIds: [] }],
    limits: { assetMaxUsesPerOrder: 1 },
  },
  createdAt: '2026-12-01T00:00:00Z',
  updatedAt: '2026-12-01T00:00:00Z',
  lastUsedAt: null,
};

/** 旧框架：没有 limits，后端新默认 0=不限；UI 不能回退成 1。 */
const LEGACY_NO_LIMITS: MixcutFrameworkOut = {
  ...FRAMEWORK,
  id: 'fw_legacy',
  name: '旧配方',
  config: {
    schemaVersion: 2,
    segments: [{ key: 's1', categoryId: 'cat_front', tagIds: [] }],
  },
};

const LIMIT_ERROR = new ApiError('成片时长上限不能超过运维全局上限', 40006, {
  reason: '这一单要 120 秒，运维全局上限是 90 秒',
  cutMaxDurationSec: 120,
  globalCutMaxDurationSec: 90,
});

function renderDrawer(open = true) {
  return render(
    <FrameworkDrawer
      open={open}
      categories={CATEGORIES}
      tags={[]}
      onClose={vi.fn()}
    />,
  );
}

beforeEach(() => {
  h.createMutate.mockReset();
  h.updateMutate.mockReset();
  h.removeMutate.mockReset();
  h.toastMock.mockReset();
  h.list.current = { data: [], isLoading: false, isError: false, error: null };
  h.limits.current = {
    data: { cutMaxDurationSec: 90 },
    isLoading: false,
    isError: false,
    error: null,
  };
  h.limitsEnabled.current = false;
  h.limitsRequestCount.current = 0;
});

describe('框架管理 · 错误翻译', () => {
  it('新建失败时显示具体秒数', async () => {
    const user = userEvent.setup();
    renderDrawer();

    await user.type(screen.getByPlaceholderText('例如：头灯号-日常迭代'), '新配方');
    await user.click(screen.getByRole('button', { name: '保存框架' }));

    const options = h.createMutate.mock.calls[0][1] as {
      onError: (error: unknown) => void;
    };
    options.onError(LIMIT_ERROR);

    expect(h.toastMock).toHaveBeenCalledWith(
      expect.stringContaining('这一单要 120 秒，运维全局上限是 90 秒'),
    );
  });

  it('更新失败时显示具体秒数', async () => {
    const user = userEvent.setup();
    h.list.current = { data: [FRAMEWORK], isLoading: false, isError: false, error: null };
    renderDrawer();

    await user.click(screen.getByRole('button', { name: /日常配方/ }));
    await user.click(screen.getByRole('button', { name: '保存框架' }));

    const options = h.updateMutate.mock.calls[0][1] as {
      onError: (error: unknown) => void;
    };
    options.onError(LIMIT_ERROR);

    expect(h.toastMock).toHaveBeenCalledWith(
      expect.stringContaining('这一单要 120 秒，运维全局上限是 90 秒'),
    );
  });

  it('删除失败时显示具体秒数', async () => {
    const user = userEvent.setup();
    h.list.current = { data: [FRAMEWORK], isLoading: false, isError: false, error: null };
    renderDrawer();

    await user.click(screen.getByRole('button', { name: /日常配方/ }));
    await user.click(screen.getByRole('button', { name: '删除' }));
    const deletes = screen.getAllByRole('button', { name: '删除' });
    fireEvent.click(deletes[deletes.length - 1]);

    const options = h.removeMutate.mock.calls[0][1] as {
      onError: (error: unknown) => void;
    };
    options.onError(LIMIT_ERROR);

    expect(h.toastMock).toHaveBeenCalledWith(
      expect.stringContaining('这一单要 120 秒，运维全局上限是 90 秒'),
    );
  });
});
describe('框架管理 · 数值输入夹紧', () => {
  beforeEach(() => {
    h.createMutate.mockReset();
    h.updateMutate.mockReset();
    h.removeMutate.mockReset();
    h.toastMock.mockReset();
    h.list.current = { data: [], isLoading: false, isError: false, error: null };
  });

  it('同一素材最多用夹到 [0,50] 并取整，保存 body 与输入一致', async () => {
    const user = userEvent.setup();
    renderDrawer();

    const input = screen.getByLabelText('同一素材全单最多使用次数');
    expect(input).toHaveValue(0);

    fireEvent.change(input, { target: { value: '51' } });
    expect(input).toHaveValue(50);

    fireEvent.change(input, { target: { value: '1.9' } });
    expect(input).toHaveValue(1);

    fireEvent.change(input, { target: { value: '0' } });
    expect(input).toHaveValue(0);

    fireEvent.change(input, { target: { value: '' } });
    expect(input).toHaveValue(0);

    fireEvent.change(input, { target: { value: '51' } });
    expect(input).toHaveValue(50);

    await user.type(screen.getByPlaceholderText('例如：头灯号-日常迭代'), '夹紧配方');
    await user.click(screen.getByRole('button', { name: '保存框架' }));

    expect(h.createMutate).toHaveBeenCalledTimes(1);
    expect(h.createMutate.mock.calls[0][0]).toMatchObject({
      config: { limits: { assetMaxUsesPerOrder: 50 } },
    });
  });
});

describe('框架管理 · 视觉扰动档位', () => {
  it('新建框架默认 dedupe 为无、旧字段清零；cap=0 提示不限', async () => {
    const user = userEvent.setup();
    renderDrawer();

    expect(screen.getByRole('radio', { name: '无' })).toHaveAttribute(
      'aria-checked',
      'true',
    );
    expect(screen.getByText(/同一素材使用次数：不限/)).toBeInTheDocument();
    await user.type(screen.getByPlaceholderText('例如：头灯号-日常迭代'), '去重配方');
    await user.click(screen.getByRole('button', { name: '保存框架' }));

    expect(h.createMutate.mock.calls[0][0]).toMatchObject({
      config: {
        limits: { assetMaxUsesPerOrder: 0 },
        dedupe: {
          overlap: 'none',
          visual: false,
          visualLevel: 'none',
          voiceover: 'off',
        },
      },
    });
  });

  it('旧框架无 dedupe 显示「无」；选强后保存/回读都写 visualLevel，提示用「这份配方」', async () => {
    const user = userEvent.setup();
    h.list.current = {
      data: [FRAMEWORK],
      isLoading: false,
      isError: false,
      error: null,
    };
    renderDrawer();

    await user.click(screen.getByRole('button', { name: /日常配方/ }));
    expect(screen.getByRole('radio', { name: '无' })).toHaveAttribute(
      'aria-checked',
      'true',
    );
    expect(screen.queryByRole('checkbox')).not.toBeInTheDocument();

    await user.click(screen.getByRole('radio', { name: '强' }));
    expect(screen.getByText(/这份配方：强：按最强档的 80%/)).toBeInTheDocument();
    expect(
      screen.getByText(/这份配方：同一工单内两条成片的素材集合不能相同/),
    ).toBeInTheDocument();
    expect(screen.getByText(/同一素材最多用 1 次/)).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: '保存框架' }));
    expect(h.updateMutate.mock.calls[0][0]).toMatchObject({
      body: {
        config: {
          dedupe: {
            visualLevel: 'strong',
            visual: false,
            overlap: 'none',
          },
        },
      },
    });

    const options = h.updateMutate.mock.calls[0][1] as {
      onSuccess: (framework: MixcutFrameworkOut) => void;
    };
    const saved: MixcutFrameworkOut = {
      ...FRAMEWORK,
      config: {
        ...FRAMEWORK.config,
        dedupe: {
          overlap: 'none',
          visual: false,
          visualLevel: 'strong',
          voiceover: 'off',
        },
      },
    };
    act(() => options.onSuccess(saved));

    expect(screen.getByRole('radio', { name: '强' })).toHaveAttribute(
      'aria-checked',
      'true',
    );
    expect(screen.queryByRole('checkbox')).not.toBeInTheDocument();
  });

  it('口播档位默认关；保存/回读保留 enum，且框架抽屉没有准备面板', async () => {
    const user = userEvent.setup();
    h.list.current = {
      data: [FRAMEWORK],
      isLoading: false,
      isError: false,
      error: null,
    };
    renderDrawer();

    await user.click(screen.getByRole('button', { name: /日常配方/ }));
    const group = screen.getByRole('radiogroup', { name: '口播去重档位' });
    expect(
      within(group).getByRole('radio', { name: '关闭' }),
    ).toHaveAttribute('aria-checked', 'true');
    expect(
      screen.queryByRole('button', { name: /准备.*语音转写/ }),
    ).not.toBeInTheDocument();

    await user.click(within(group).getByRole('radio', { name: '标准' }));
    await user.click(screen.getByRole('button', { name: '保存框架' }));
    expect(h.updateMutate.mock.calls[0][0]).toMatchObject({
      body: { config: { dedupe: { voiceover: 'standard' } } },
    });

    const options = h.updateMutate.mock.calls[0][1] as {
      onSuccess: (framework: MixcutFrameworkOut) => void;
    };
    const saved: MixcutFrameworkOut = {
      ...FRAMEWORK,
      config: { ...FRAMEWORK.config, dedupe: { overlap: 'none', voiceover: 'strict' } },
    };
    act(() => options.onSuccess(saved));
    expect(
      within(screen.getByRole('radiogroup', { name: '口播去重档位' })).getByRole(
        'radio',
        { name: '严格' },
      ),
    ).toHaveAttribute('aria-checked', 'true');
  });

  it('旧框架无 dedupe 直接保存也不报错', async () => {
    const user = userEvent.setup();
    h.list.current = {
      data: [FRAMEWORK],
      isLoading: false,
      isError: false,
      error: null,
    };
    renderDrawer();

    await user.click(screen.getByRole('button', { name: /日常配方/ }));
    await user.click(screen.getByRole('button', { name: '保存框架' }));

    expect(h.updateMutate).toHaveBeenCalledTimes(1);
    expect(h.toastMock).not.toHaveBeenCalled();
  });
});

describe('框架管理 · 同一素材次数显示与回传', () => {
  it('侧栏 cap>0 显示数字、cap=0 显示不限', () => {
    h.list.current = {
      data: [
        FRAMEWORK,
        {
          ...FRAMEWORK,
          id: 'fw_zero',
          name: '不限配方',
          config: {
            ...FRAMEWORK.config,
            limits: { assetMaxUsesPerOrder: 0 },
          },
        },
      ],
      isLoading: false,
      isError: false,
      error: null,
    };
    renderDrawer();

    expect(
      within(screen.getByRole('button', { name: /日常配方/ })).getByText(/上限 1/),
    ).toBeInTheDocument();
    expect(
      within(screen.getByRole('button', { name: /不限配方/ })).getByText(
        /上限 不限/,
      ),
    ).toBeInTheDocument();
  });

  it('旧框架缺 limits：输入/提示/侧栏都按 0=不限，保存不回 1', async () => {
    const user = userEvent.setup();
    h.list.current = {
      data: [LEGACY_NO_LIMITS],
      isLoading: false,
      isError: false,
      error: null,
    };
    renderDrawer();

    const card = screen.getByRole('button', { name: /旧配方/ });
    expect(within(card).getByText(/上限 不限/)).toBeInTheDocument();

    await user.click(card);
    const input = screen.getByLabelText('同一素材全单最多使用次数');
    expect(input).toHaveValue(0);
    expect(screen.getByText(/同一素材使用次数：不限/)).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: '保存框架' }));
    const body = h.updateMutate.mock.calls[0][0] as {
      body: { config: { limits?: { assetMaxUsesPerOrder?: number } } };
    };
    // 旧 config 原样保存时不注入 1；按后端默认 0=不限 解释。
    expect(body.body.config.limits?.assetMaxUsesPerOrder ?? 0).toBe(0);

    const options = h.updateMutate.mock.calls[0][1] as {
      onSuccess: (framework: MixcutFrameworkOut) => void;
    };
    act(() =>
      options.onSuccess({
        ...LEGACY_NO_LIMITS,
        config: {
          ...LEGACY_NO_LIMITS.config,
          limits: { assetMaxUsesPerOrder: 0 },
        },
      }),
    );
    expect(screen.getByLabelText('同一素材全单最多使用次数')).toHaveValue(0);
    expect(screen.getByText(/同一素材使用次数：不限/)).toBeInTheDocument();
  });
});

describe('框架管理 · 列表加载状态', () => {
  beforeEach(() => {
    h.createMutate.mockReset();
    h.updateMutate.mockReset();
    h.removeMutate.mockReset();
    h.toastMock.mockReset();
    h.listRefetch.mockReset();
    h.list.current = {
      data: [],
      isLoading: false,
      isError: false,
      error: null,
      refetch: h.listRefetch,
    };
  });

  it('加载中显示「正在读取框架…」，不显示空态', () => {
    h.list.current = {
      data: [],
      isLoading: true,
      isError: false,
      error: null,
      refetch: h.listRefetch,
    };
    renderDrawer();

    expect(screen.getByText('正在读取框架…')).toBeInTheDocument();
    expect(screen.queryByText('还没有框架')).not.toBeInTheDocument();
  });

  it('加载失败显示错误与重试，不显示空态', async () => {
    const user = userEvent.setup();
    h.list.current = {
      data: [],
      isLoading: false,
      isError: true,
      error: new Error('框架 503'),
      refetch: h.listRefetch,
    };
    renderDrawer();

    expect(screen.getByText('框架加载失败')).toBeInTheDocument();
    expect(screen.getByText(/框架 503/)).toBeInTheDocument();
    expect(screen.queryByText('还没有框架')).not.toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: '重试' }));
    expect(h.listRefetch).toHaveBeenCalledTimes(1);
  });

  it('有缓存 + 失败：错误条在、缓存框架仍在、重试可用', async () => {
    const user = userEvent.setup();
    h.list.current = {
      data: [FRAMEWORK],
      isLoading: false,
      isError: true,
      error: new Error('框架 503'),
      refetch: h.listRefetch,
    };
    renderDrawer();

    expect(screen.getByText('框架加载失败')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /日常配方/ })).toBeInTheDocument();
    expect(screen.queryByText('还没有框架')).not.toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: '重试' }));
    expect(h.listRefetch).toHaveBeenCalledTimes(1);
  });

  it('成功且为空时显示「还没有框架」', () => {
    renderDrawer();
    expect(screen.getByText('还没有框架')).toBeInTheDocument();
  });
});

describe('框架管理 · 成片时长上限（取自 /mixcut/limits）', () => {
  const FRAMEWORK_CUT60: MixcutFrameworkOut = {
    ...FRAMEWORK,
    config: {
      ...FRAMEWORK.config,
      limits: { assetMaxUsesPerOrder: 1, cutMaxDurationSec: 60 },
    },
  };

  it('全局 90：输入 120 夹到 90，并写进保存 body', async () => {
    const user = userEvent.setup();
    renderDrawer();

    const input = screen.getByLabelText('单条成片时长上限（秒）');
    fireEvent.change(input, { target: { value: '120' } });
    expect(input).toHaveValue(90);

    await user.type(screen.getByPlaceholderText('例如：头灯号-日常迭代'), '上限配方');
    await user.click(screen.getByRole('button', { name: '保存框架' }));

    expect(h.createMutate.mock.calls[0][0]).toMatchObject({
      config: { limits: { cutMaxDurationSec: 90 } },
    });
  });

  it('全局 120、已存 60：再输 80 保持 80（防棘轮），提示用「这份配方」', async () => {
    const user = userEvent.setup();
    h.list.current = {
      data: [FRAMEWORK_CUT60],
      isLoading: false,
      isError: false,
      error: null,
    };
    h.limits.current = {
      data: { cutMaxDurationSec: 120 },
      isLoading: false,
      isError: false,
      error: null,
    };
    renderDrawer();

    await user.click(screen.getByRole('button', { name: /日常配方/ }));
    const input = screen.getByLabelText('单条成片时长上限（秒）');
    expect(input).toHaveValue(60);

    fireEvent.change(input, { target: { value: '80' } });
    expect(input).toHaveValue(80);
    expect(
      screen.getByText(/这份配方的上限；当前全局上限 120 秒/),
    ).toBeInTheDocument();
  });

  it('全局值缺失或接口失败：不夹上界、给中性提示、不抛错', () => {
    h.limits.current = {
      data: { cutMaxDurationSec: null },
      isLoading: false,
      isError: false,
      error: null,
    };
    const view = renderDrawer();

    const input = screen.getByLabelText('单条成片时长上限（秒）');
    fireEvent.change(input, { target: { value: '500' } });
    expect(input).toHaveValue(500);
    expect(screen.getByText(/暂时拿不到全局上限/)).toBeInTheDocument();

    // 接口失败时也不能拿旧数字当上界
    h.limits.current = {
      data: { cutMaxDurationSec: 90 },
      isLoading: false,
      isError: true,
      error: new Error('limits 503'),
    };
    view.rerender(
      <FrameworkDrawer open categories={CATEGORIES} tags={[]} onClose={vi.fn()} />,
    );
    fireEvent.change(input, { target: { value: '500' } });
    expect(input).toHaveValue(500);
    expect(screen.getByText(/暂时拿不到全局上限/)).toBeInTheDocument();
  });

  it('留空写 undefined（继承运维全局）', async () => {
    const user = userEvent.setup();
    renderDrawer();

    const input = screen.getByLabelText('单条成片时长上限（秒）');
    fireEvent.change(input, { target: { value: '30' } });
    expect(input).toHaveValue(30);
    fireEvent.change(input, { target: { value: '' } });

    await user.type(screen.getByPlaceholderText('例如：头灯号-日常迭代'), '继承全局');
    await user.click(screen.getByRole('button', { name: '保存框架' }));

    const body = h.createMutate.mock.calls[0][0] as {
      config: { limits?: { cutMaxDurationSec?: number } };
    };
    expect(body.config.limits?.cutMaxDurationSec).toBeUndefined();
  });

  it('保存返回超全局上限时，toast 含具体秒数（沿用统一翻译）', async () => {
    const user = userEvent.setup();
    renderDrawer();

    await user.type(screen.getByPlaceholderText('例如：头灯号-日常迭代'), '超限配方');
    await user.click(screen.getByRole('button', { name: '保存框架' }));
    const options = h.createMutate.mock.calls[0][1] as {
      onError: (error: unknown) => void;
    };
    options.onError(LIMIT_ERROR);

    expect(h.toastMock).toHaveBeenCalledWith(
      expect.stringContaining('这一单要 120 秒，运维全局上限是 90 秒'),
    );
  });

  it('抽屉只有一个「同一素材最多用」输入（共享组件替换旧实现）', () => {
    renderDrawer();

    expect(screen.getAllByLabelText('同一素材全单最多使用次数')).toHaveLength(1);
    expect(
      screen.queryByLabelText('框架同一素材全单最多使用次数'),
    ).not.toBeInTheDocument();
  });

  it('enabled：抽屉关闭不请求，打开时请求一次', () => {
    const view = renderDrawer(false);
    expect(h.limitsRequestCount.current).toBe(0);

    view.rerender(
      <FrameworkDrawer open categories={CATEGORIES} tags={[]} onClose={vi.fn()} />,
    );
    expect(h.limitsRequestCount.current).toBe(1);
  });

  it('两个上限输入带可见键盘焦点指示（focus-ring 工具类）', () => {
    renderDrawer();

    expect(
      screen.getByLabelText('单条成片时长上限（秒）').className,
    ).toContain('focus-ring');
    expect(
      screen.getByLabelText('同一素材全单最多使用次数').className,
    ).toContain('focus-ring');
  });
});

describe('框架管理 · 保存后保持表单', () => {
  it('保存成功且列表重取后，仍回填刚保存的框架名称与上限', async () => {
    const user = userEvent.setup();
    h.list.current = {
      data: [FRAMEWORK],
      isLoading: false,
      isError: false,
      error: null,
    };
    const view = renderDrawer();

    await user.click(screen.getByRole('button', { name: /日常配方/ }));
    fireEvent.change(screen.getByDisplayValue('日常配方'), {
      target: { value: '改名配方' },
    });
    await user.click(screen.getByRole('button', { name: '保存框架' }));

    const options = h.updateMutate.mock.calls[0][1] as {
      onSuccess: (framework: MixcutFrameworkOut) => void;
    };
    const saved: MixcutFrameworkOut = { ...FRAMEWORK, name: '改名配方' };
    act(() => options.onSuccess(saved));

    // 保存后 React Query 会重取列表；这个 refetch 不能把已保存的表单清空
    h.list.current = {
      data: [saved],
      isLoading: false,
      isError: false,
      error: null,
    };
    view.rerender(
      <FrameworkDrawer open categories={CATEGORIES} tags={[]} onClose={vi.fn()} />,
    );

    expect(screen.getByDisplayValue('改名配方')).toBeInTheDocument();
  });
});

describe('框架管理 · 片段时长映射', () => {
  it('段编辑器改过之后保存，clipDurationSec 不丢', async () => {
    const user = userEvent.setup();
    h.list.current = {
      data: [FRAMEWORK],
      isLoading: false,
      isError: false,
      error: null,
    };
    renderDrawer();

    await user.click(screen.getByRole('button', { name: /日常配方/ }));
    const onChange = h.segmentProps.current?.onChange as (
      rows: Array<Record<string, unknown>>,
    ) => void;
    onChange([
      { key: 's1', categoryId: 'cat_front', tagIds: [], clipDurationSec: 5 },
    ]);

    await user.click(screen.getByRole('button', { name: '保存框架' }));
    expect(h.updateMutate.mock.calls[0][0]).toMatchObject({
      body: { config: { segments: [{ clipDurationSec: 5 }] } },
    });
  });
});

describe('框架管理 · 倍速/音量/转场映射', () => {
  it('段编辑器改过之后保存，三个字段不丢', async () => {
    const user = userEvent.setup();
    h.list.current = {
      data: [FRAMEWORK],
      isLoading: false,
      isError: false,
      error: null,
    };
    renderDrawer();

    await user.click(screen.getByRole('button', { name: /日常配方/ }));
    const onChange = h.segmentProps.current?.onChange as (
      rows: Array<Record<string, unknown>>,
    ) => void;
    onChange([
      {
        key: 's1',
        categoryId: 'cat_front',
        tagIds: [],
        speed: 2,
        volume: 0.5,
        transition: 'dissolve',
      },
    ]);

    await user.click(screen.getByRole('button', { name: '保存框架' }));
    expect(h.updateMutate.mock.calls[0][0]).toMatchObject({
      body: {
        config: {
          segments: [{ speed: 2, volume: 0.5, transition: 'dissolve' }],
        },
      },
    });
  });
});

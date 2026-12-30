import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { ScriptSegmentModuleOut } from '@/shared/api/schema';
import ModuleLibrary from './ModuleLibrary';

const spies = vi.hoisted(() => ({
  params: null as Record<string, unknown> | null,
  items: [] as ScriptSegmentModuleOut[],
  navigate: vi.fn(),
  assembleMutateAsync: vi.fn(),
}));

vi.mock('react-router-dom', () => ({ useNavigate: () => spies.navigate }));
vi.mock('@/shared/access', () => ({ useCan: () => true }));
vi.mock('@app/entities/teardown/api/teardown.queries', () => ({
  useScriptModuleFacets: () => ({
    data: { segments: ['痛点共情', '卖点强化'], stages: ['opening'], techniques: ['悬念'] },
  }),
  useAssembleCreativeScript: () => ({
    mutateAsync: spies.assembleMutateAsync,
    isPending: false,
  }),
  useScriptModules: (params: Record<string, unknown>) => {
    spies.params = params;
    return {
      data: {
        items: spies.items,
        total: spies.items.length,
        page: params.page ?? 1,
        pageSize: 20,
        sort: params.sort ?? 'cost',
        startDate: '2026-12-01',
        endDate: '2026-12-30',
      },
      isLoading: false,
    };
  },
}));

function mod(over: Partial<ScriptSegmentModuleOut> = {}): ScriptSegmentModuleOut {
  return {
    id: 'm-1',
    reportId: 'r-a',
    itemId: 'i-a',
    itemTitle: '模块A',
    segmentIndex: 0,
    label: '痛点共情',
    unlabeled: false,
    stage: 'opening',
    durationSec: 4,
    shotCount: 1,
    matched: true,
    cost: 1000,
    rate3s: 50,
    techniques: ['悬念'],
    fields: [{ key: 'hook_5s', label: '前 5 秒钩子', value: '钩子文本' }],
    sentences: [
      { sentenceIndex: 0, text: '喂完奶胸型回不去？', function: 'pain' },
      { sentenceIndex: 1, text: '第二句', function: 'selling' },
    ],
    ...over,
  };
}

beforeEach(() => {
  spies.params = null;
  spies.navigate.mockReset();
  spies.assembleMutateAsync.mockReset();
  spies.items = [mod()];
});

describe('段落模块库', () => {
  it('展示模块内容与效果，点来源视频跳原报告', () => {
    render(<ModuleLibrary />);
    expect(screen.getByText('喂完奶胸型回不去？')).toBeInTheDocument();
    expect(screen.getByText('痛点')).toBeInTheDocument();
    expect(screen.getByText('消耗 ¥1,000 · 3s 50.0%')).toBeInTheDocument();
    expect(screen.getByText('4 秒 · 1 镜头')).toBeInTheDocument();
    expect(screen.getByText('前 5 秒钩子：钩子文本')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: '模块A' }));
    expect(spies.navigate).toHaveBeenCalledWith('/teardown/items/i-a?report=r-a');
  });

  it('未标段落模块标「未标段落」，无投放数据明确说明', () => {
    spies.items = [
      mod({ id: 'm-2', label: '', unlabeled: true, matched: false, cost: 0, rate3s: null }),
    ];
    render(<ModuleLibrary />);
    expect(screen.getByText('未标段落')).toBeInTheDocument();
    expect(screen.getByText('无投放数据')).toBeInTheDocument();
  });

  it('筛选与排序走接口参数，未标段落开关传布尔', () => {
    spies.items = Array.from({ length: 21 }, (_, i) => mod({ id: 'm-' + i }));
    render(<ModuleLibrary />);
    fireEvent.change(screen.getByLabelText('模块段落'), { target: { value: '卖点强化' } });
    expect(spies.params?.segment).toBe('卖点强化');
    fireEvent.change(screen.getByLabelText('模块阶段'), { target: { value: 'opening' } });
    expect(spies.params?.stage).toBe('opening');
    fireEvent.change(screen.getByLabelText('模块手法'), { target: { value: '悬念' } });
    expect(spies.params?.technique).toBe('悬念');
    fireEvent.change(screen.getByLabelText('未标段落'), { target: { value: 'only' } });
    expect(spies.params?.unlabeled).toBe(true);
    fireEvent.change(screen.getByLabelText('未标段落'), { target: { value: 'exclude' } });
    expect(spies.params?.unlabeled).toBe(false);
    fireEvent.change(screen.getByLabelText('模块排序'), { target: { value: 'rate3s' } });
    expect(spies.params?.sort).toBe('rate3s');
    expect(spies.params?.page).toBe(1);
    fireEvent.click(screen.getByRole('button', { name: '下一页' }));
    expect(spies.params?.page).toBe(2);
  });

  it('勾选模块后打开拼装生成弹窗并提交 brief，成功后跳写作台', async () => {
    spies.items = [
      mod({ id: 'm-1', label: '痛点共情' }),
      mod({ id: 'm-2', label: '卖点强化' }),
    ];
    spies.assembleMutateAsync.mockResolvedValue({ id: 's-new' });
    render(<ModuleLibrary />);
    fireEvent.click(screen.getByLabelText('选择模块 痛点共情 模块A'));
    fireEvent.click(screen.getByLabelText('选择模块 卖点强化 模块A'));
    expect(screen.getByText('已选 2 个模块')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: '拼装生成' }));
    expect(screen.getByRole('dialog', { name: '拼装生成' })).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText('产品名'), { target: { value: '暖暖杯' } });
    fireEvent.change(screen.getByLabelText('卖点'), { target: { value: '轻巧\n保温' } });
    fireEvent.change(screen.getByLabelText('人群'), { target: { value: '上班族' } });
    fireEvent.change(screen.getByLabelText('目标时长'), { target: { value: '30' } });
    fireEvent.change(screen.getByLabelText('补充要求'), { target: { value: '口语化' } });
    fireEvent.click(screen.getByRole('button', { name: '生成草稿' }));
    await waitFor(() =>
      expect(spies.assembleMutateAsync).toHaveBeenCalledWith({
        moduleIds: ['m-1', 'm-2'],
        brief: {
          productName: '暖暖杯',
          sellingPoints: '轻巧\n保温',
          audience: '上班族',
          extra: '口语化',
          durationSec: 30,
        },
      }),
    );
    await waitFor(() =>
      expect(spies.navigate).toHaveBeenCalledWith('/teardown/scripts/s-new'),
    );
  });

  it('一次最多选 20 个模块：选满后其余勾选框禁用、可取消已选', () => {
    spies.items = Array.from({ length: 21 }, (_, i) =>
      mod({ id: 'm-' + i, label: '段落' + i, itemTitle: '片' + i }),
    );
    render(<ModuleLibrary />);
    for (let i = 0; i < 20; i += 1) {
      fireEvent.click(screen.getByLabelText('选择模块 段落' + i + ' 片' + i));
    }
    expect(screen.getByText('已选 20 个模块')).toBeInTheDocument();
    const last = screen.getByLabelText('选择模块 段落20 片20') as HTMLInputElement;
    expect(last.disabled).toBe(true);
    fireEvent.click(screen.getByLabelText('选择模块 段落0 片0'));
    expect(screen.getByText('已选 19 个模块')).toBeInTheDocument();
    expect(
      (screen.getByLabelText('选择模块 段落20 片20') as HTMLInputElement).disabled,
    ).toBe(false);
  });

  it('没有模块时给出空态', () => {
    spies.items = [];
    render(<ModuleLibrary />);
    expect(screen.getByText('没有匹配的段落模块')).toBeInTheDocument();
  });

  it('勾选后可一键清空已选模块', () => {
    spies.items = [mod({ id: 'm-1' }), mod({ id: 'm-2', label: '卖点强化' })];
    render(<ModuleLibrary />);
    fireEvent.click(screen.getByLabelText('选择模块 痛点共情 模块A'));
    fireEvent.click(screen.getByLabelText('选择模块 卖点强化 模块A'));
    expect(screen.getByText('已选 2 个模块')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: '清空' }));
    expect(screen.queryByText('已选 2 个模块')).toBeNull();
    expect((screen.getByLabelText('选择模块 痛点共情 模块A') as HTMLInputElement).checked).toBe(false);
  });
});

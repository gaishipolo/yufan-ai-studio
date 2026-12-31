import { fireEvent, render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type {
  ScriptReferenceFacetsOut,
  ScriptReferenceSentenceListOut,
} from '@/shared/api/schema';
import ReferenceSearchPanel from './ReferenceSearchPanel';
import { REFERENCE_DRAG_MIME } from './shotReference';

const spies = vi.hoisted(() => ({
  params: null as Record<string, unknown> | null,
  data: null as ScriptReferenceSentenceListOut | null,
  facets: null as ScriptReferenceFacetsOut | null,
  navigate: vi.fn(),
}));

vi.mock('react-router-dom', () => ({ useNavigate: () => spies.navigate }));
vi.mock('@app/entities/teardown/api/teardown.queries', () => ({
  useScriptReferenceFacets: () => ({ data: spies.facets }),
  useScriptReferenceSentences: (params: Record<string, unknown>) => {
    spies.params = params;
    return { data: spies.data, isLoading: false };
  },
}));

function list(
  overrides: Partial<ScriptReferenceSentenceListOut> = {},
): ScriptReferenceSentenceListOut {
  return {
    items: [],
    total: 0,
    page: 1,
    pageSize: 20,
    sort: 'cost',
    startDate: '2026-12-01',
    endDate: '2026-12-30',
    ...overrides,
  };
}

beforeEach(() => {
  spies.params = null;
  spies.navigate.mockReset();
  spies.facets = {
    segments: ['痛点共情'],
    stages: ['opening'],
    techniques: ['悬念'],
    functionTags: ['痛点'],
    sentenceTypes: ['question'],
    emotions: ['真的'],
  };
  spies.data = list({
    total: 1,
    items: [
      {
        reportId: 'r-1',
        itemId: 'i-1',
        itemTitle: '痛点口播',
        segmentLabel: '痛点共情',
        stage: 'opening',
        sentenceType: 'question',
        isQuestion: true,
        hasPrice: false,
        emotionWords: ['真的'],
        techniques: ['悬念'],
        functionTags: ['痛点'],
        text: '喂完奶胸型回不去？',
        matched: true,
        cost: 2000,
        rate3s: 60,
      },
    ],
  });
});

describe('找参考面板', () => {
  it('展示句子、特征与成片效果，并能跳回原报告', () => {
    render(<ReferenceSearchPanel />);
    expect(screen.getByText('喂完奶胸型回不去？')).toBeInTheDocument();
    expect(screen.getByText('痛点口播 · 消耗 ¥2,000 · 3s 60.0%')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: '原报告' }));
    expect(spies.navigate).toHaveBeenCalledWith('/teardown/items/i-1?report=r-1');
    expect(spies.params).toEqual({ sort: 'cost', page: 1, pageSize: 20 });
  });

  it('筛选与关键词会带上对应参数，并能翻页', () => {
    spies.data = list({ total: 45 });
    render(<ReferenceSearchPanel />);
    fireEvent.change(screen.getByLabelText('段落'), { target: { value: '痛点共情' } });
    expect(spies.params?.segment).toBe('痛点共情');
    fireEvent.change(screen.getByLabelText('阶段'), { target: { value: 'opening' } });
    fireEvent.change(screen.getByLabelText('手法'), { target: { value: '悬念' } });
    fireEvent.change(screen.getByLabelText('镜头功能'), { target: { value: '痛点' } });
    fireEvent.change(screen.getByLabelText('句式'), { target: { value: 'question' } });
    fireEvent.change(screen.getByLabelText('是否提问'), { target: { value: 'true' } });
    fireEvent.change(screen.getByLabelText('是否含价格'), { target: { value: 'false' } });
    fireEvent.change(screen.getByLabelText('情绪词'), { target: { value: '真的' } });
    fireEvent.change(screen.getByLabelText('排序'), { target: { value: 'rate3s' } });
    fireEvent.change(screen.getByLabelText('句子关键词'), { target: { value: '胸型' } });
    const form = screen.getByRole('button', { name: '搜' }).closest('form') as HTMLFormElement;
    fireEvent.submit(form);
    expect(spies.params).toEqual({
      sort: 'rate3s',
      page: 1,
      pageSize: 20,
      q: '胸型',
      segment: '痛点共情',
      stage: 'opening',
      technique: '悬念',
      functionTag: '痛点',
      sentenceType: 'question',
      isQuestion: true,
      hasPrice: false,
      emotion: '真的',
    });
    fireEvent.click(screen.getByRole('button', { name: '下一页' }));
    expect(spies.params?.page).toBe(2);
  });

  it('两个「是/否」筛选默认就写清问的是什么，不会出现两个光秃秃的「不限」', () => {
    render(<ReferenceSearchPanel />);
    expect(
      (screen.getByLabelText('是否提问') as HTMLSelectElement).selectedOptions[0].textContent,
    ).toBe('是否提问：不限');
    expect(
      (screen.getByLabelText('是否含价格') as HTMLSelectElement).selectedOptions[0].textContent,
    ).toBe('含价格：不限');
  });

  it('没有结果时显示空态', () => {
    spies.data = list();
    render(<ReferenceSearchPanel />);
    expect(screen.getByText('没有匹配的句子')).toBeInTheDocument();
  });

  it('宿主传入 onInsert 时句子可点「插入」；不传则不显示插入按钮', () => {
    const onInsert = vi.fn();
    const { rerender } = render(<ReferenceSearchPanel />);
    expect(screen.queryByRole('button', { name: '插入' })).toBeNull();
    rerender(<ReferenceSearchPanel onInsert={onInsert} />);
    fireEvent.click(screen.getByRole('button', { name: '插入' }));
    expect(onInsert).toHaveBeenCalledWith(
      expect.objectContaining({ text: '喂完奶胸型回不去？' }),
    );
  });

  it('句子卡片可拖拽：dragStart 写入带出处的参考数据', () => {
    render(<ReferenceSearchPanel />);
    const card = screen.getByText('喂完奶胸型回不去？').closest('article') as HTMLElement;
    expect(card.getAttribute('draggable')).toBe('true');
    const store = new Map<string, string>();
    const dataTransfer = {
      setData: (type: string, value: string) => store.set(type, value),
      effectAllowed: '',
    };
    fireEvent.dragStart(card, { dataTransfer });
    const raw = store.get(REFERENCE_DRAG_MIME);
    expect(raw).toBeTruthy();
    expect(JSON.parse(raw as string)).toMatchObject({
      reportId: 'r-1',
      itemId: 'i-1',
      kind: 'shot',
      excerpt: '喂完奶胸型回不去？',
    });
    expect(dataTransfer.effectAllowed).toBe('copy');
  });
});

import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import type * as RouterDom from 'react-router-dom';
import { AccessProvider, GUEST_SUBJECT } from '@/shared/access';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type {
  CreativeScriptDetailOut,
  CreativeScriptShotReferenceIn,
  DuplicateCheckOut,
  ScriptFormulaListOut,
  ScriptFormulaOut,
  ScriptReferencePatternsOut,
} from '@/shared/api/schema';
import type {
  CreativeItemView,
  ReportShot,
  StructureSegment,
  TeardownReportView,
} from '@app/entities/teardown/model/types';
import ScriptDeskPage from './ScriptDeskPage';
import { REFERENCE_DRAG_MIME } from './shotReference';

const spies = vi.hoisted(() => ({
  script: { current: null as CreativeScriptDetailOut | null },
  updateMutate: vi.fn(),
  linkMutateAsync: vi.fn(),
  unlinkMutateAsync: vi.fn(),
  submitMutateAsync: vi.fn(),
  reviewMutateAsync: vi.fn(),
  createTaskMutateAsync: vi.fn(),
  updateTaskMutateAsync: vi.fn(),
  patterns: { current: null as ScriptReferencePatternsOut | null },
  formulas: { current: null as ScriptFormulaListOut | null },
  dup: { current: null as DuplicateCheckOut | null },
  dupBody: { current: null as Record<string, unknown> | null },
  navigate: vi.fn(),
  toast: vi.fn(),
  blocker: {
    current: { state: 'unblocked' } as {
      state: string;
      proceed?: () => void;
      reset?: () => void;
    },
  },
  shouldBlock: { current: null as ((arg: unknown) => boolean) | null },
  report: { current: null as TeardownReportView | null },
  item: { current: null as CreativeItemView | null },
}));

vi.mock('react-router-dom', async (importOriginal) => {
  const actual = await importOriginal<typeof RouterDom>();
  return {
    ...actual,
    useNavigate: () => spies.navigate,
    useParams: () => ({ scriptId: 's-1' }),
    useBlocker: (shouldBlock: (arg: unknown) => boolean) => {
      spies.shouldBlock.current = shouldBlock;
      return spies.blocker.current;
    },
  };
});
vi.mock('@/shared/lib/toast', () => ({ toast: spies.toast }));
vi.mock('@app/entities/teardown/api/teardown.queries', () => ({
  useCreativeScript: () => ({ data: spies.script.current, isLoading: false, isError: false }),
  useUpdateCreativeScript: () => ({ mutate: spies.updateMutate, isPending: false }),
  useLinkScriptVideos: () => ({ mutateAsync: spies.linkMutateAsync, isPending: false }),
  useUnlinkScriptVideo: () => ({ mutateAsync: spies.unlinkMutateAsync, isPending: false }),
  useSubmitCreativeScript: () => ({ mutateAsync: spies.submitMutateAsync, isPending: false }),
  useReviewCreativeScript: () => ({ mutateAsync: spies.reviewMutateAsync, isPending: false }),
  useCreateScriptTask: () => ({ mutateAsync: spies.createTaskMutateAsync, isPending: false }),
  useUpdateScriptTask: () => ({ mutateAsync: spies.updateTaskMutateAsync, isPending: false }),
  useScriptReferenceFacets: () => ({ data: { segments: [], stages: [], techniques: [], functionTags: [], emotions: [] } }),
  useScriptReferencePatterns: () => ({ data: spies.patterns.current, isLoading: false }),
  useScriptReferenceFormulas: () => ({ data: spies.formulas.current, isLoading: false }),
  useScriptComparison: () => ({ data: null, isLoading: false }),
  useReport: () => ({ data: spies.report.current, isLoading: false, isError: false }),
  useCreativeItem: () => ({ data: spies.item.current, isLoading: false, isError: false }),
  useScriptDuplicateCheck: (body: Record<string, unknown> | null) => {
    spies.dupBody.current = body;
    return { data: spies.dup.current };
  },
  useScriptReferenceSentences: () => ({
    data: { items: [], total: 0, page: 1, pageSize: 20, startDate: '2026-12-01', endDate: '2026-12-30' },
    isLoading: false,
  }),
  useTagGroups: () => ({
    data: [
      {
        id: 'g-structure',
        name: '结构段落名',
        tags: [
          { id: 't-1', name: '痛点共情', active: true, sortOrder: 1 },
          { id: 't-3', name: '卖点强化', active: true, sortOrder: 2 },
        ],
      },
      {
        id: 'g-form',
        name: '创意形式',
        tags: [{ id: 't-2', name: '口播', active: true, sortOrder: 1 }],
      },
    ],
  }),
}));

function script(): CreativeScriptDetailOut {
  return {
    id: 's-1',
    ownerId: 'u-1',
    ownerName: '凌静',
    title: '口播-1 · 哺乳期胸型',
    category: '口播',
    body: {
      shots: [
        {
          index: 1,
          segment: '痛点共情',
          durationSec: 6,
          speaker: '模特',
          voiceover: '喂完奶胸型回不去',
          visualPrompt: '近景',
        },
      ],
    },
    status: 'draft',
    references: [],
    videoCount: 0,
    createdAt: '2026-12-30T00:00:00Z',
    updatedAt: '2026-12-30T08:00:00Z',
  };
}

function renderPage() {
  return render(
    <AccessProvider subject={{ ...GUEST_SUBJECT, id: 'u-1', permissions: ['*'] }}>
      <ScriptDeskPage />
    </AccessProvider>,
  );
}

beforeEach(() => {
  spies.script.current = script();
  spies.updateMutate.mockReset();
  spies.linkMutateAsync.mockReset();
  spies.unlinkMutateAsync.mockReset();
  spies.submitMutateAsync.mockReset();
  spies.reviewMutateAsync.mockReset();
  spies.createTaskMutateAsync.mockReset();
  spies.updateTaskMutateAsync.mockReset();
  spies.navigate.mockReset();
  spies.toast.mockReset();
  spies.blocker.current = { state: 'unblocked' };
  spies.shouldBlock.current = null;
  spies.patterns.current = { groups: [] };
  spies.formulas.current = { items: [], total: 0, sort: 'cost', startDate: '', endDate: '' };
  spies.dup.current = null;
  spies.dupBody.current = null;
  spies.report.current = null;
  spies.item.current = null;
});

function formulaSample(): ScriptFormulaOut {
  return {
    formula: '痛点共情 → 卖点强化',
    segments: [
      { label: '痛点共情', stage: 'opening', avgDurationSec: 4, avgShotCount: 1 },
      { label: '卖点强化', stage: 'middle', avgDurationSec: 6, avgShotCount: 2 },
    ],
    videoCount: 3,
    matchedCount: 3,
    cost: 1500,
    rate3s: 40,
    passed: 1,
    passBase: 2,
    verified: true,
  };
}

function refItem(over: { title?: string; videoUrl?: string } = {}): CreativeItemView {
  return {
    id: 'i-1',
    title: over.title ?? '参考片A',
    videoUrl: over.videoUrl ?? 'https://v.test/ref.mp4',
  } as CreativeItemView;
}

function refReport(
  over: { shots?: Partial<ReportShot>[]; segments?: Partial<StructureSegment>[] } = {},
): TeardownReportView {
  return {
    id: 'r-1',
    itemId: 'i-1',
    status: 'succeeded',
    templateSnapshot: {
      shotFields: [{ key: 'visual', label: '画面' }],
    },
    result: {
      shots: (over.shots ?? []).map((s, i) => ({
        index: i + 1,
        startSec: 0,
        endSec: 5,
        segmentIndex: 0,
        transcriptOriginal: '',
        transcriptZh: '',
        onScreenText: [],
        provenSellingPoints: '',
        functionTags: [],
        fields: {},
        keyframeSeed: '',
        ...s,
      })),
      structureSegments: (over.segments ?? []).map((s, i) => ({
        index: i,
        startSec: 0,
        endSec: 5,
        tagId: null,
        label: '',
        stage: null,
        ...s,
      })),
    },
  } as unknown as TeardownReportView;
}

function shotWithSource(source: CreativeScriptShotReferenceIn): CreativeScriptDetailOut {
  return {
    ...script(),
    body: {
      shots: [
        {
          index: 1,
          segment: '痛点共情',
          durationSec: 5,
          speaker: '模特',
          voiceover: '',
          visualPrompt: '',
          referenceSource: source,
        },
      ],
    },
  };
}

describe('写作台', () => {
  it('非作者只读：即使有管理权限，编辑控件与保存也禁用', () => {
    render(
      <AccessProvider subject={{ ...GUEST_SUBJECT, id: 'u-2', permissions: ['*'] }}>
        <ScriptDeskPage />
      </AccessProvider>,
    );
    expect((screen.getByLabelText('标题') as HTMLInputElement).disabled).toBe(true);
    expect((screen.getByLabelText('第 1 镜台词') as HTMLTextAreaElement).disabled).toBe(true);
    expect((screen.getByRole('button', { name: /保存/ }) as HTMLButtonElement).disabled).toBe(
      true,
    );
    expect(screen.getByText(/只能编辑自己的脚本/)).toBeInTheDocument();
  });

  it('载入脚本内容，改台词后保存会带上新正文', () => {
    renderPage();
    const line = screen.getByLabelText('第 1 镜台词') as HTMLTextAreaElement;
    expect(line.value).toBe('喂完奶胸型回不去');
    const save = screen.getByRole('button', { name: /保存/ }) as HTMLButtonElement;
    expect(save.disabled).toBe(true);
    fireEvent.change(line, { target: { value: '哺乳期胸型变了，你是不是也这样？' } });
    expect(save.disabled).toBe(false);
    fireEvent.click(save);
    expect(spies.updateMutate).toHaveBeenCalledTimes(1);
    const [payload] = spies.updateMutate.mock.calls[0] as [
      { id: string; body: { title: string; body: { shots: { voiceover: string }[] } } },
    ];
    expect(payload.id).toBe('s-1');
    expect(payload.body.body.shots[0].voiceover).toBe('哺乳期胸型变了，你是不是也这样？');
  });

  it('引用失效时提示并给出原报告入口', () => {
    spies.script.current = {
      ...script(),
      references: [
        {
          reportId: 'r-1',
          itemId: 'i-1',
          kind: 'shot',
          shotId: 'shot-a',
          segmentIndex: 1,
          label: '镜 1',
          excerpt: '第一句',
          itemTitle: '菜菜开箱原视频静',
          stale: true,
        },
      ],
    };
    renderPage();
    expect(screen.getByText('已失效')).toBeInTheDocument();
    expect(screen.getByText(/报告已重拆，引用失效，请重新选择/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: '查看原报告' }));
    expect(spies.navigate).toHaveBeenCalledWith('/teardown/items/i-1?report=r-1');
  });

  it('草稿时作者能看到提交审核并调用接口', async () => {
    spies.submitMutateAsync.mockResolvedValue(script());
    renderPage();
    fireEvent.click(screen.getByRole('button', { name: /提交审核/ }));
    await waitFor(() => expect(spies.submitMutateAsync).toHaveBeenCalledWith('s-1'));
  });

  it('待审时显示审核区，填批注选分镜后点退回修改带上批注', async () => {
    spies.script.current = { ...script(), status: 'pending_review' };
    spies.reviewMutateAsync.mockResolvedValue(script());
    renderPage();
    fireEvent.change(screen.getByLabelText('批注对象'), { target: { value: '1' } });
    fireEvent.change(screen.getByLabelText('审核批注'), { target: { value: '这句改口语' } });
    fireEvent.click(screen.getByRole('button', { name: /退回修改/ }));
    await waitFor(() =>
      expect(spies.reviewMutateAsync).toHaveBeenCalledWith({
        id: 's-1',
        body: {
          action: 'request_changes',
          comments: [{ shotIndex: 1, text: '这句改口语' }],
          note: '',
        },
      }),
    );
  });

  it('填成片 ID 关联会调用关联接口', async () => {
    spies.linkMutateAsync.mockResolvedValue(script());
    renderPage();
    fireEvent.change(screen.getByLabelText('要关联的成片 ID'), { target: { value: 'v-1' } });
    fireEvent.click(screen.getByRole('button', { name: /关联成片/ }));
    await waitFor(() =>
      expect(spies.linkMutateAsync).toHaveBeenCalledWith({ id: 's-1', videoIds: ['v-1'] }),
    );
  });

  it('通过后显示派发区，选执行方填截止与备注后派发', async () => {
    spies.script.current = { ...script(), status: 'approved' };
    spies.createTaskMutateAsync.mockResolvedValue(script());
    renderPage();
    fireEvent.change(screen.getByLabelText('执行方'), { target: { value: 'edit' } });
    fireEvent.change(screen.getByLabelText('截止日期'), { target: { value: '2027-01-10' } });
    fireEvent.change(screen.getByLabelText('派发备注'), { target: { value: '先剪一版' } });
    fireEvent.click(screen.getByRole('button', { name: /^派发$/ }));
    await waitFor(() =>
      expect(spies.createTaskMutateAsync).toHaveBeenCalledWith({
        id: 's-1',
        body: { kind: 'edit', dueDate: '2027-01-10', note: '先剪一版' },
      }),
    );
    await waitFor(() => expect(spies.toast).toHaveBeenCalledWith('已派发', 'success'));
  });

  it('列出派发任务，改状态会调接口并展示派发流水', async () => {
    spies.script.current = {
      ...script(),
      status: 'approved',
      tasks: [
        {
          id: 't-1',
          scriptId: 's-1',
          kind: 'shoot',
          status: 'queued',
          dueDate: '2027-01-10',
          note: '先拍口播',
          createdAt: '2026-12-30T09:00:00Z',
          updatedAt: '2026-12-30T09:00:00Z',
          logs: [
            {
              id: 'lg-1',
              fromStatus: '',
              toStatus: 'queued',
              actorName: '凌静',
              note: '派发任务',
              createdAt: '2026-12-30T09:00:00Z',
            },
          ],
        },
      ],
    };
    spies.updateTaskMutateAsync.mockResolvedValue(script());
    renderPage();
    expect(screen.getAllByText('拍摄 · AI 生成').length).toBeGreaterThan(0);
    expect(screen.getByText('截止 2027-01-10')).toBeInTheDocument();
    expect(screen.getByText(/派发为待拍/)).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText('任务 1 状态'), { target: { value: 'in_progress' } });
    await waitFor(() =>
      expect(spies.updateTaskMutateAsync).toHaveBeenCalledWith({
        id: 's-1',
        taskId: 't-1',
        body: { status: 'in_progress' },
      }),
    );
  });

  it('未通过的脚本不显示派发区', () => {
    renderPage();
    expect(screen.queryByText('派发任务')).not.toBeInTheDocument();
  });

  it('插入句式样本到末尾一行并标参考，保存带上 reference', () => {
    spies.patterns.current = {
      groups: [
        {
          function: 'pain',
          label: '痛点',
          total: 1,
          samples: [
            {
              reportId: 'r-1',
              itemId: 'i-1',
              itemTitle: '痛点口播',
              sentenceIndex: 0,
              text: '喂完奶胸型回不去？',
              segmentLabel: '痛点共情',
            },
          ],
        },
      ],
    };
    renderPage();
    fireEvent.click(screen.getByRole('tab', { name: '句式样本' }));
    fireEvent.click(screen.getByRole('button', { name: '插入' }));
    const line = screen.getByLabelText('第 2 镜台词') as HTMLTextAreaElement;
    expect(line.value).toBe('喂完奶胸型回不去？');
    expect((screen.getByLabelText('第 2 镜段落') as HTMLSelectElement).value).toBe('痛点共情');
    expect(screen.getByText('参考')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /保存/ }));
    const [payload] = spies.updateMutate.mock.calls[0] as [
      {
        body: {
          body: {
            shots: {
              reference: boolean;
              segment: string;
              voiceover: string;
              referenceSource?: Record<string, unknown> | null;
            }[];
          };
        };
      },
    ];
    const saved = payload.body.body.shots;
    expect(saved[1]).toMatchObject({
      reference: true,
      segment: '痛点共情',
      voiceover: '喂完奶胸型回不去？',
      referenceSource: {
        reportId: 'r-1',
        itemId: 'i-1',
        kind: 'shot',
        excerpt: '喂完奶胸型回不去？',
      },
    });
    expect(saved[0].reference).toBe(false);
    expect(saved[0].referenceSource).toBeNull();
  });

  it('提交审核前列出仍标参考的行，确认后才提交', async () => {
    spies.script.current = {
      ...script(),
      body: {
        shots: [
          {
            index: 1,
            segment: '痛点共情',
            durationSec: 6,
            speaker: '模特',
            voiceover: '参考句',
            visualPrompt: '',
            reference: true,
          },
        ],
      },
    };
    spies.submitMutateAsync.mockResolvedValue(script());
    renderPage();
    fireEvent.click(screen.getByRole('button', { name: /提交审核/ }));
    expect(spies.submitMutateAsync).not.toHaveBeenCalled();
    expect(screen.getByText('仍有 1 行标为「参考」')).toBeInTheDocument();
    expect(screen.getByText(/镜 1 建议改写成自己的话再提交/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: '仍然提交' }));
    await waitFor(() => expect(spies.submitMutateAsync).toHaveBeenCalledWith('s-1'));
  });

  it('点已改写清除参考标记并随保存落库', () => {
    spies.script.current = {
      ...script(),
      body: {
        shots: [
          {
            index: 1,
            segment: '痛点共情',
            durationSec: 6,
            speaker: '模特',
            voiceover: '参考句',
            visualPrompt: '',
            reference: true,
          },
        ],
      },
    };
    renderPage();
    fireEvent.click(screen.getByLabelText('第 1 镜已改写'));
    fireEvent.click(screen.getByRole('button', { name: /保存/ }));
    const [payload] = spies.updateMutate.mock.calls[0] as [
      { body: { body: { shots: { reference: boolean }[] } } },
    ];
    expect(payload.body.body.shots[0].reference).toBe(false);
  });

  it('没有台词时套用骨架直接重排：台词清空、拍摄要求按段落保留', () => {
    spies.script.current = {
      ...script(),
      body: {
        shots: [
          {
            index: 1,
            segment: '痛点共情',
            durationSec: 5,
            speaker: '模特',
            voiceover: '',
            visualPrompt: '近景拍脸',
          },
        ],
      },
    };
    spies.formulas.current = {
      items: [formulaSample()],
      total: 1,
      sort: 'cost',
      startDate: '2026-12-01',
      endDate: '2026-12-30',
    };
    renderPage();
    fireEvent.click(screen.getByRole('tab', { name: '结构公式' }));
    fireEvent.click(screen.getByRole('button', { name: '套用骨架' }));
    expect(screen.queryByText('套用骨架会清空现有台词')).not.toBeInTheDocument();
    expect(screen.getByText('镜 3')).toBeInTheDocument();
    expect((screen.getByLabelText('第 1 镜台词') as HTMLTextAreaElement).value).toBe('');
    expect((screen.getByLabelText('第 1 镜拍摄要求') as HTMLInputElement).value).toBe('近景拍脸');
    expect((screen.getByLabelText('第 1 镜时长（秒）') as HTMLInputElement).value).toBe('4');
    expect((screen.getByLabelText('第 2 镜段落') as HTMLSelectElement).value).toBe('卖点强化');
    expect((screen.getByLabelText('第 2 镜时长（秒）') as HTMLInputElement).value).toBe('3');
    expect((screen.getByLabelText('第 3 镜拍摄要求') as HTMLInputElement).value).toBe('');
    fireEvent.click(screen.getByRole('button', { name: /保存/ }));
    const [payload] = spies.updateMutate.mock.calls[0] as [
      {
        body: {
          body: {
            shots: {
              segment: string;
              voiceover: string;
              visualPrompt: string;
              durationSec: number;
            }[];
          };
        };
      },
    ];
    const saved = payload.body.body.shots;
    expect(saved).toHaveLength(3);
    expect(saved[0]).toMatchObject({
      segment: '痛点共情',
      voiceover: '',
      visualPrompt: '近景拍脸',
      durationSec: 4,
    });
    expect(saved[1]).toMatchObject({ segment: '卖点强化', voiceover: '', durationSec: 3 });
  });

  it('已有台词时套用骨架先确认，点仍然套用后才清空', () => {
    spies.formulas.current = {
      items: [formulaSample()],
      total: 1,
      sort: 'cost',
      startDate: '2026-12-01',
      endDate: '2026-12-30',
    };
    renderPage();
    fireEvent.click(screen.getByRole('tab', { name: '结构公式' }));
    fireEvent.click(screen.getByRole('button', { name: '套用骨架' }));
    expect(screen.getByText('套用骨架会清空现有台词')).toBeInTheDocument();
    expect(screen.queryByText('镜 2')).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: '仍然套用' }));
    expect(screen.getByText('镜 2')).toBeInTheDocument();
    expect((screen.getByLabelText('第 1 镜台词') as HTMLTextAreaElement).value).toBe('');
  });

  it('台词防抖后查重，在分镜行下提示相似脚本与拆解报告', () => {
    spies.dup.current = {
      items: [
        {
          shotIndex: 1,
          matches: [
            { kind: 'script', similarity: 0.8, scriptTitle: '撞车脚本', shotIndex: 2 },
            {
              kind: 'sentence',
              similarity: 0.55,
              itemTitle: '参考视频',
              segmentLabel: '痛点共情',
            },
          ],
        },
      ],
    };
    vi.useFakeTimers();
    try {
      renderPage();
      act(() => {
        vi.advanceTimersByTime(500);
      });
      expect(spies.dupBody.current).toMatchObject({
        scriptId: 's-1',
        lines: [{ shotIndex: 1, voiceover: '喂完奶胸型回不去' }],
      });
      expect(screen.getByText(/库内脚本《撞车脚本》第 2 镜/)).toBeInTheDocument();
      expect(screen.getByText(/· 80%/)).toBeInTheDocument();
      expect(screen.getByText(/拆解报告《参考视频》痛点共情/)).toBeInTheDocument();
      expect(screen.getByText(/· 55%/)).toBeInTheDocument();
    } finally {
      vi.useRealTimers();
    }
  });

  it('加一个分镜并删除分镜', () => {
    renderPage();
    fireEvent.click(screen.getByRole('button', { name: /加一个分镜/ }));
    expect(screen.getByText('镜 2')).toBeInTheDocument();
    fireEvent.click(screen.getAllByRole('button', { name: /删除/ })[1]);
    expect(screen.queryByText('镜 2')).not.toBeInTheDocument();
  });

  it('未保存时：shouldBlock 只在 dirty 且路径变化时拦，返回列表仍发起路由跳转', () => {
    renderPage();
    const shouldBlock = () => spies.shouldBlock.current as (arg: unknown) => boolean;
    const toList = {
      currentLocation: { pathname: '/teardown/scripts/s-1' },
      nextLocation: { pathname: '/teardown/scripts' },
    };
    const samePath = {
      currentLocation: { pathname: '/teardown/scripts/s-1' },
      nextLocation: { pathname: '/teardown/scripts/s-1' },
    };
    expect(shouldBlock()(toList)).toBe(false);
    fireEvent.change(screen.getByLabelText('标题'), { target: { value: '改过的标题' } });
    expect(shouldBlock()(toList)).toBe(true);
    expect(shouldBlock()(samePath)).toBe(false);
    fireEvent.click(screen.getByRole('button', { name: /返回列表/ }));
    expect(spies.navigate).toHaveBeenCalledWith('/teardown/scripts');
  });

  it('未保存时点引用里的「查看原报告」同样走路由跳转并被拦', () => {
    spies.script.current = {
      ...script(),
      references: [
        {
          kind: 'segment',
          label: '痛点共情',
          excerpt: '喂完奶胸型回不去',
          itemTitle: '参考片A',
          itemId: 'i-1',
          reportId: 'r-1',
        },
      ],
    };
    renderPage();
    fireEvent.change(screen.getByLabelText('标题'), { target: { value: '改过' } });
    fireEvent.click(screen.getByRole('button', { name: '查看原报告' }));
    expect(spies.navigate).toHaveBeenCalledWith('/teardown/items/i-1?report=r-1');
    const shouldBlock = spies.shouldBlock.current as (arg: unknown) => boolean;
    expect(
      shouldBlock({
        currentLocation: { pathname: '/teardown/scripts/s-1' },
        nextLocation: { pathname: '/teardown/items/i-1' },
      }),
    ).toBe(true);
  });

  it('路由处于 blocked 时显示确认框：继续编辑 reset，放弃修改并离开 proceed', () => {
    const reset = vi.fn();
    const proceed = vi.fn();
    spies.blocker.current = { state: 'blocked', reset, proceed };
    renderPage();
    expect(screen.getByRole('dialog', { name: '还有未保存的修改' })).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: '继续编辑' }));
    expect(reset).toHaveBeenCalledTimes(1);
    expect(proceed).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', { name: '放弃修改并离开' }));
    expect(proceed).toHaveBeenCalledTimes(1);
  });

  it('没有未保存修改时路由不拦截，也不显示确认框', () => {
    renderPage();
    fireEvent.click(screen.getByRole('button', { name: /返回列表/ }));
    expect(screen.queryByRole('dialog', { name: '还有未保存的修改' })).toBeNull();
    expect(spies.navigate).toHaveBeenCalledWith('/teardown/scripts');
  });

  it('参考区是三个标签页：默认只显示找参考，切换标签不丢找参考的输入', () => {
    renderPage();
    const kw = screen.getByLabelText('句子关键词') as HTMLInputElement;
    fireEvent.change(kw, { target: { value: '聚拢' } });
    expect(screen.queryByRole('button', { name: '套用骨架' })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('tab', { name: '结构公式' }));
    expect(screen.getByLabelText('句子关键词').closest('[hidden]')).not.toBeNull();
    expect((screen.getByLabelText('句子关键词') as HTMLInputElement).value).toBe('聚拢');
    fireEvent.click(screen.getByRole('tab', { name: '找参考' }));
    expect(screen.getByLabelText('句子关键词').closest('[hidden]')).toBeNull();
    expect((screen.getByLabelText('句子关键词') as HTMLInputElement).value).toBe('聚拢');
  });

  it('窄屏顺序：DOM 里编辑区排在参考区前面，键盘 Tab 不会先跳进参考面板', () => {
    renderPage();
    const titleInput = screen.getByLabelText('标题');
    const refTab = screen.getByRole('tab', { name: '找参考' });
    expect(titleInput.compareDocumentPosition(refTab) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it('分镜左侧显示段落参考：段内每个镜头的口播原文、画面与镜头播放器', () => {
    spies.script.current = shotWithSource({
      reportId: 'r-1',
      itemId: 'i-1',
      kind: 'segment',
      segmentIndex: 0,
      label: '痛点共情',
    });
    spies.report.current = refReport({
      segments: [{ index: 0, startSec: 0, endSec: 9, label: '痛点共情' }],
      shots: [
        {
          index: 1,
          shotId: 'sh-1',
          startSec: 0,
          endSec: 4,
          segmentIndex: 0,
          transcriptZh: '喂完奶胸型回不去',
          fields: { visual: '近景拍模特侧脸' },
          keyframeUrl: 'https://img.test/k1.jpg',
        },
        {
          index: 2,
          shotId: 'sh-2',
          startSec: 4,
          endSec: 9,
          segmentIndex: 0,
          transcriptZh: '我也是穿的米兰之夜',
          fields: { visual: '转身展示' },
        },
      ],
    });
    spies.item.current = refItem();
    renderPage();
    const panel = within(screen.getByLabelText('第 1 镜参考'));
    expect(panel.getByText('参考来源')).toBeInTheDocument();
    expect(panel.getByText('参考片A')).toBeInTheDocument();
    expect(panel.getByText('喂完奶胸型回不去')).toBeInTheDocument();
    expect(panel.getByText('近景拍模特侧脸')).toBeInTheDocument();
    expect(panel.getByText('我也是穿的米兰之夜')).toBeInTheDocument();
    expect(panel.getByText('转身展示')).toBeInTheDocument();
    expect(panel.getByText('0–9 秒')).toBeInTheDocument();
    const video = panel.getByLabelText('参考镜头播放器') as HTMLVideoElement;
    expect(video.getAttribute('src')).toBe('https://v.test/ref.mp4');
    expect(video.getAttribute('poster')).toBe('https://img.test/k1.jpg');
    fireEvent.click(panel.getByRole('button', { name: '原报告' }));
    expect(spies.navigate).toHaveBeenCalledWith('/teardown/items/i-1?report=r-1');
  });

  it('句式样本插入的一行：左侧显示整镜口播原文并高亮插入句、画面与播放器', () => {
    spies.patterns.current = {
      groups: [
        {
          function: 'pain',
          label: '痛点',
          total: 1,
          samples: [
            {
              reportId: 'r-1',
              itemId: 'i-1',
              itemTitle: '痛点口播',
              shotId: 'sh-2',
              shotIndex: 2,
              sentenceIndex: 0,
              text: '我也是穿的米兰之夜',
              segmentLabel: '痛点共情',
            },
          ],
        },
      ],
    };
    spies.report.current = refReport({
      segments: [{ index: 0, startSec: 0, endSec: 9, label: '痛点共情' }],
      shots: [
        {
          index: 1,
          shotId: 'sh-1',
          startSec: 0,
          endSec: 4,
          segmentIndex: 0,
          transcriptZh: '第一镜',
        },
        {
          index: 2,
          shotId: 'sh-2',
          startSec: 4,
          endSec: 9,
          segmentIndex: 0,
          transcriptZh: '我穿的是米兰之夜 我也是穿的米兰之夜 我也是穿的米兰之夜',
          fields: { visual: '转身展示' },
        },
      ],
    });
    spies.item.current = refItem();
    renderPage();
    fireEvent.click(screen.getByRole('tab', { name: '句式样本' }));
    fireEvent.click(screen.getByRole('button', { name: '插入' }));
    const panel = within(screen.getByLabelText('第 2 镜参考'));
    expect(panel.getByText('转身展示')).toBeInTheDocument();
    expect(panel.getByText('我也是穿的米兰之夜', { selector: 'mark' })).toBeInTheDocument();
    const video = panel.getByLabelText('参考镜头播放器') as HTMLVideoElement;
    expect(video.getAttribute('src')).toBe('https://v.test/ref.mp4');
  });

  it('没有参考的分镜显示「暂无参考」占位；拖一条参考进来后左侧填充、右侧输入不变，保存带上来源', () => {
    spies.report.current = refReport({
      segments: [{ index: 0, startSec: 0, endSec: 5, label: '痛点共情' }],
      shots: [
        {
          index: 1,
          shotId: 'sh-1',
          startSec: 0,
          endSec: 5,
          segmentIndex: 0,
          transcriptZh: '第一镜口播原文',
          fields: { visual: '近景拍侧脸' },
        },
      ],
    });
    spies.item.current = refItem();
    renderPage();
    const zone = screen.getByLabelText('第 1 镜参考');
    expect(within(zone).getByText('暂无参考')).toBeInTheDocument();

    // 不是参考句子（没带自定义 MIME）的拖放不生效
    fireEvent.drop(zone, { dataTransfer: { getData: () => '随便拖的字' } });
    expect(within(zone).getByText('暂无参考')).toBeInTheDocument();

    const payload = JSON.stringify({
      reportId: 'r-1',
      itemId: 'i-1',
      kind: 'shot',
      shotId: 'sh-1',
      shotIndex: 1,
      segmentIndex: 0,
      label: '镜 1',
      excerpt: '第一镜口播',
    });
    const dataTransfer = {
      getData: (type: string) => (type === REFERENCE_DRAG_MIME ? payload : ''),
      dropEffect: '',
      effectAllowed: '',
    };
    fireEvent.dragOver(zone, { dataTransfer });
    expect(within(zone).getByText('松开鼠标，设为这一镜的参考')).toBeInTheDocument();
    fireEvent.drop(zone, { dataTransfer });

    const panel = within(screen.getByLabelText('第 1 镜参考'));
    expect(panel.queryByText('暂无参考')).toBeNull();
    expect(screen.getByLabelText('第 1 镜参考').textContent).toContain('第一镜口播原文');
    expect(panel.getByText('第一镜口播', { selector: 'mark' })).toBeInTheDocument();
    expect(panel.getByText('近景拍侧脸')).toBeInTheDocument();
    expect((screen.getByLabelText('第 1 镜台词') as HTMLTextAreaElement).value).toBe(
      '喂完奶胸型回不去',
    );
    expect(spies.toast).toHaveBeenCalledWith('已设为这一镜的参考', 'success');

    fireEvent.click(screen.getByRole('button', { name: /保存/ }));
    const [saved] = spies.updateMutate.mock.calls[0] as [
      { body: { body: { shots: { referenceSource?: Record<string, unknown> | null }[] } } },
    ];
    expect(saved.body.body.shots[0].referenceSource).toMatchObject({
      reportId: 'r-1',
      itemId: 'i-1',
      kind: 'shot',
      shotId: 'sh-1',
      shotIndex: 1,
      excerpt: '第一镜口播',
    });
  });

  it('旧骨架脚本只有脚本级段落引用时：按顺序回填到各行左侧显示参考', () => {
    spies.script.current = {
      ...script(),
      body: {
        shots: [
          { index: 1, segment: '痛点共情', durationSec: 4, speaker: '', voiceover: '', visualPrompt: '' },
          { index: 2, segment: '卖点强化', durationSec: 6, speaker: '', voiceover: '', visualPrompt: '' },
        ],
      },
      references: [
        { reportId: 'r-1', itemId: 'i-1', kind: 'segment', segmentIndex: 0, label: '痛点共情' },
        { reportId: 'r-1', itemId: 'i-1', kind: 'segment', segmentIndex: 1, label: '卖点强化' },
      ],
    };
    spies.report.current = refReport({
      segments: [
        { index: 0, startSec: 0, endSec: 4, label: '痛点共情' },
        { index: 1, startSec: 4, endSec: 10, label: '卖点强化' },
      ],
      shots: [
        {
          index: 1,
          shotId: 'sh-1',
          startSec: 0,
          endSec: 4,
          segmentIndex: 0,
          transcriptZh: '旧骨架第一段口播',
        },
        {
          index: 2,
          shotId: 'sh-2',
          startSec: 4,
          endSec: 10,
          segmentIndex: 1,
          transcriptZh: '旧骨架第二段口播',
        },
      ],
    });
    spies.item.current = refItem();
    renderPage();
    expect(
      within(screen.getByLabelText('第 1 镜参考')).getByText('旧骨架第一段口播'),
    ).toBeInTheDocument();
    expect(
      within(screen.getByLabelText('第 2 镜参考')).getByText('旧骨架第二段口播'),
    ).toBeInTheDocument();
  });

  it('脚本级效果提示成片 ID 的来源', () => {
    renderPage();
    expect(screen.getByText(/成片 ID 去哪找/)).toBeInTheDocument();
  });
});

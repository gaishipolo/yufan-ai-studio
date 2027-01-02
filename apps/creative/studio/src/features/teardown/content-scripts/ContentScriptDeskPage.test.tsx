import type { ReactNode } from 'react';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import type * as RouterDom from 'react-router-dom';
import { AccessProvider, GUEST_SUBJECT } from '@/shared/access';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type {
  ContentScriptDetailOut,
  ContentScriptVersionOut,
} from '@/shared/api/schema';
import ContentScriptDeskPage from './ContentScriptDeskPage';

const spies = vi.hoisted(() => ({
  detail: { current: null as ContentScriptDetailOut | null },
  versions: { current: {} as Record<string, ContentScriptVersionOut | undefined> },
  saveMutateAsync: vi.fn(),
  navigate: vi.fn(),
  toast: vi.fn(),
  libraryItems: { current: [] as unknown[] },
  report: { current: undefined as unknown },
}));

vi.mock('react-router-dom', async (importOriginal) => {
  const actual = await importOriginal<typeof RouterDom>();
  return {
    ...actual,
    useNavigate: () => spies.navigate,
    useParams: () => ({ scriptId: 's-1' }),
  };
});
vi.mock('@/shared/lib/toast', () => ({ toast: spies.toast }));
vi.mock('@app/features/teardown/ui/TeardownShell', () => ({
  TeardownShell: ({ children }: { children: ReactNode }) => <>{children}</>,
}));
vi.mock('@app/entities/teardown/api/teardown.queries', () => ({
  useContentScript: () => ({
    data: spies.detail.current,
    isLoading: false,
    isError: false,
    error: null,
    refetch: vi.fn(),
  }),
  useContentScriptVersion: (_scriptId: string, versionId: string) => ({
    data: versionId ? spies.versions.current[versionId] : undefined,
    isLoading: false,
    isError: false,
    error: null,
    refetch: vi.fn(),
  }),
  useSaveContentScriptVersion: () => ({
    mutateAsync: spies.saveMutateAsync,
    isPending: false,
  }),
  useCreativeLibrary: () => ({
    data: { items: spies.libraryItems.current },
    isLoading: false,
    isError: false,
    error: null,
    refetch: vi.fn(),
  }),
  useReport: () => ({
    data: spies.report.current,
    isLoading: false,
    isError: false,
    error: null,
    refetch: vi.fn(),
  }),
}));

const V1: ContentScriptVersionOut = {
  id: 'v-1',
  scriptId: 's-1',
  versionNo: 1,
  segments: [
    {
      key: 'A',
      benchmark: [
        {
          reportId: 'rep-1',
          itemId: 'it-1',
          segmentIndex: 0,
          label: '场景钩子',
          itemTitle: '通勤外套',
          startSec: 0,
          endSec: 4,
          excerpt: '一坐下就皱',
        },
      ],
      content: '旧开头',
      visual: '起皱特写',
      subtitle: '一坐就皱？',
      assign: { mode: 'live', assigneeId: null },
    },
  ],
  createdAt: '2027-01-01T00:00:00Z',
};

const V2: ContentScriptVersionOut = {
  ...V1,
  id: 'v-2',
  versionNo: 2,
  segments: [
    {
      ...V1.segments![0],
      content: '新开头',
    },
  ],
};

function detail(): ContentScriptDetailOut {
  return {
    id: 's-1',
    title: '通勤外套 · 按段脚本',
    ownerId: 'u-1',
    ownerName: '崔晓丹',
    frameworkCode: 'A',
    currentVersionId: 'v-2',
    currentVersionNo: 2,
    status: 'draft',
    createdAt: '2027-01-01T00:00:00Z',
    updatedAt: '2027-01-02T08:00:00Z',
    versions: [
      { id: 'v-2', versionNo: 2, createdAt: '2027-01-02T08:00:00Z' },
      { id: 'v-1', versionNo: 1, createdAt: '2027-01-01T00:00:00Z' },
    ],
    currentVersion: V2,
  };
}

function renderPage(permissions: string[] = ['*'], subjectId = 'u-1') {
  return render(
    <AccessProvider subject={{ ...GUEST_SUBJECT, id: subjectId, permissions }}>
      <ContentScriptDeskPage />
    </AccessProvider>,
  );
}

beforeEach(() => {
  spies.detail.current = detail();
  spies.versions.current = { 'v-1': V1, 'v-2': V2 };
  spies.saveMutateAsync.mockReset();
  spies.navigate.mockReset();
  spies.toast.mockReset();
  spies.libraryItems.current = [];
  spies.report.current = undefined;
});

describe('创意脚本写作台', () => {
  it('展示按段内容与对标；修改后保存新版本', async () => {
    spies.saveMutateAsync.mockResolvedValue({ ...detail(), currentVersionNo: 3, currentVersion: { ...V2, id: 'v-3', versionNo: 3 } });
    renderPage();
    expect(screen.getByRole('heading', { name: '通勤外套 · 按段脚本' })).toBeInTheDocument();
    expect(screen.getByText('场景钩子')).toBeInTheDocument();
    expect(screen.getByText('一坐下就皱')).toBeInTheDocument();
    const content = screen.getByLabelText('第 1 段口播');
    fireEvent.change(content, { target: { value: '再改一版' } });
    expect(screen.getByText('有未保存修改')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: '保存新版本' }));
    await waitFor(() => expect(spies.saveMutateAsync).toHaveBeenCalledTimes(1));
    const vars = spies.saveMutateAsync.mock.calls[0][0] as {
      id: string;
      body: { segments: { key: string; content: string; visual: string }[] };
    };
    expect(vars.id).toBe('s-1');
    expect(vars.body.segments[0]).toMatchObject({
      key: 'A',
      content: '再改一版',
      visual: '起皱特写',
    });
    await waitFor(() => expect(spies.toast).toHaveBeenCalledWith('已保存为 v3', 'success'));
  });

  it('切换版本查看历史（只读）并可对比两个版本', async () => {
    renderPage();
    fireEvent.change(screen.getByLabelText('查看版本'), { target: { value: 'v-1' } });
    expect(screen.getByText(/正在查看历史版本 v1/)).toBeInTheDocument();
    expect(screen.getByText('旧开头')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: '保存新版本' })).toBeNull();

    fireEvent.change(screen.getByLabelText('查看版本'), { target: { value: 'v-2' } });
    fireEvent.click(screen.getByRole('button', { name: '版本对比' }));
    await waitFor(() => expect(screen.getByText('口播/脚本')).toBeInTheDocument());
    expect(screen.getByText(/改前：旧开头/)).toBeInTheDocument();
    expect(screen.getByText(/改后：新开头/)).toBeInTheDocument();
  });

  it('从拆解报告选对标并加入当前段', () => {
    spies.detail.current = {
      ...detail(),
      currentVersion: { ...V2, segments: [{ ...V2.segments![0], benchmark: [] }] },
    };
    spies.libraryItems.current = [
      {
        id: 'it-1',
        title: '通勤外套',
        status: 'completed',
        latestReportId: 'rep-1',
        authorName: '',
        ownerName: '',
        durationSec: 32,
      },
    ];
    spies.report.current = {
      id: 'rep-1',
      result: {
        structureSegments: [
          { index: 0, label: '场景钩子', startSec: 0, endSec: 4, stage: 'opening', tagId: null },
        ],
        shots: [{ segmentIndex: 0, transcriptZh: '一坐下就皱', transcriptOriginal: '' }],
      },
    };
    renderPage();
    fireEvent.click(screen.getByRole('button', { name: '选对标' }));
    expect(screen.getByText('选择对标段落')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /通勤外套/ }));
    fireEvent.click(screen.getByRole('button', { name: '引用为对标' }));
    expect(screen.getByText('场景钩子')).toBeInTheDocument();
    expect(screen.getByText('一坐下就皱')).toBeInTheDocument();
  });

  it('没有写权限或不是作者时只读', () => {
    renderPage(['teardown:read', 'page:teardown-scripts']);
    expect(screen.getByText('只读：当前账号没有创意脚本编辑权限')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: '保存新版本' })).toBeNull();
  });

  it('不是作者时只读', () => {
    renderPage(['*'], 'u-other');
    expect(screen.getByText('只读：只能编辑自己的脚本')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: '保存新版本' })).toBeNull();
  });
});

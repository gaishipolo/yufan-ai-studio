import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import type * as RouterDom from 'react-router-dom';
import { AccessProvider, GUEST_SUBJECT } from '@/shared/access';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { CreativeScriptOut } from '@/shared/api/schema';
import ScriptLibraryPage from './ScriptLibraryPage';

const spies = vi.hoisted(() => ({
  items: { current: [] as CreativeScriptOut[] },
  params: { current: {} as Record<string, unknown> },
  copyMutateAsync: vi.fn(),
  createMutateAsync: vi.fn(),
  navigate: vi.fn(),
  toast: vi.fn(),
}));

vi.mock('react-router-dom', async (importOriginal) => {
  const actual = await importOriginal<typeof RouterDom>();
  return { ...actual, useNavigate: () => spies.navigate };
});
vi.mock('@/shared/lib/toast', () => ({ toast: spies.toast }));
vi.mock('@app/entities/teardown/api/teardown.queries', () => ({
  useCreativeScripts: (params: Record<string, unknown>) => {
    spies.params.current = params;
    return {
      data: { items: spies.items.current, total: spies.items.current.length },
      isLoading: false,
      isError: false,
      refetch: vi.fn(),
    };
  },
  useCreateCreativeScript: () => ({ mutateAsync: spies.createMutateAsync, isPending: false }),
  useCopyCreativeScript: () => ({ mutateAsync: spies.copyMutateAsync, isPending: false }),
  // TeardownShell 的弹窗依赖
  useTemplates: () => ({ data: [] }),
  useYoumiStatus: () => ({ data: { status: 'disabled' } }),
  useSetYoumiStatus: () => ({ mutate: vi.fn(), isPending: false }),
  useYoumiSearch: () => ({ mutateAsync: vi.fn(), isPending: false }),
  useYoumiImport: () => ({ mutateAsync: vi.fn(), isPending: false }),
  useYoumiPreview: () => ({ mutateAsync: vi.fn(), isPending: false }),
  useUploadCreative: () => ({ mutateAsync: vi.fn(), isPending: false }),
  useImportLinks: () => ({ mutateAsync: vi.fn(), isPending: false }),
  useBackfillCreative: () => ({ mutate: vi.fn(), isPending: false }),
  useLanAddress: (path: string) => ({
    data: { url: 'http://localhost:5173' + path, candidates: [] },
  }),
}));

function script(over: Partial<CreativeScriptOut> = {}): CreativeScriptOut {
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
    ...over,
  };
}

function renderPage() {
  return render(
    <AccessProvider subject={{ ...GUEST_SUBJECT, permissions: ['*'] }}>
      <MemoryRouter>
        <ScriptLibraryPage />
      </MemoryRouter>
    </AccessProvider>,
  );
}

beforeEach(() => {
  spies.items.current = [];
  spies.params.current = {};
  spies.copyMutateAsync.mockReset();
  spies.createMutateAsync.mockReset();
  spies.navigate.mockReset();
  spies.toast.mockReset();
});

describe('脚本库列表', () => {
  it('渲染每行的标题、状态、首句与关联成片；点标题进入写作台', () => {
    spies.items.current = [
      script({ id: 's-1' }),
      script({
        id: 's-2',
        title: '剧情-10',
        status: 'changes_requested',
        videoCount: 2,
        effect: {
          videoCount: 2,
          matchedCount: 2,
          cost: 24000,
          pay: 0,
          roi: 1.9,
          plays: 0,
          rate3s: 36.4,
          rate5s: null,
          rate10s: null,
          passed: 1,
          passBase: 2,
          startDate: '2026-12-01',
          endDate: '2026-12-30',
        },
        body: { shots: [{ index: 1, segment: '场景钩子', voiceover: '她盯着我看了三秒' }] },
      }),
    ];
    renderPage();
    expect(screen.getByText('口播-1 · 哺乳期胸型')).toBeInTheDocument();
    // 状态页签里也有「需改」：行里的状态徽章 + 页签至少 2 处
    expect(screen.getAllByText('需改').length).toBeGreaterThanOrEqual(2);
    expect(screen.getByText('喂完奶胸型回不去')).toBeInTheDocument();
    expect(screen.getByText('¥24,000 · 3s 36.4% · 达标 1/2')).toBeInTheDocument();
    expect(screen.getByText('关联 2 条 · 2026-12-01 ~ 2026-12-30')).toBeInTheDocument();
    fireEvent.click(screen.getByText('剧情-10'));
    expect(spies.navigate).toHaveBeenCalledWith('/teardown/scripts/s-2');
  });

  it('复制改写调用接口并把新草稿打开', async () => {
    spies.items.current = [script({ id: 's-1' })];
    spies.copyMutateAsync.mockResolvedValue(script({ id: 's-9', title: '副本' }));
    renderPage();
    fireEvent.click(screen.getByRole('button', { name: /复制改写/ }));
    await waitFor(() => expect(spies.copyMutateAsync).toHaveBeenCalledWith('s-1'));
    expect(spies.navigate).toHaveBeenCalledWith('/teardown/scripts/s-9');
  });

  it('点状态筛选项把 status 传给列表接口', () => {
    spies.items.current = [script({ id: 's-1' })];
    renderPage();
    fireEvent.click(screen.getByRole('button', { name: '需改' }));
    expect(spies.params.current.status).toBe('changes_requested');
  });
});

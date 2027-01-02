import type { ReactNode } from 'react';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import type * as RouterDom from 'react-router-dom';
import { AccessProvider, GUEST_SUBJECT } from '@/shared/access';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { DeliverableDetailOut } from '@/shared/api/schema';
import DeliverableDetailPage from './DeliverableDetail';

const spies = vi.hoisted(() => ({
  detail: { current: null as DeliverableDetailOut | null },
  loading: { current: false },
  navigate: vi.fn(),
  toast: vi.fn(),
  update: vi.fn(),
  upload: vi.fn(),
  download: vi.fn(),
}));

vi.mock('react-router-dom', async (importOriginal) => {
  const actual = await importOriginal<typeof RouterDom>();
  return { ...actual, useNavigate: () => spies.navigate };
});
vi.mock('@/shared/lib/toast', () => ({ toast: spies.toast }));
vi.mock('@app/features/teardown/ui/TeardownShell', () => ({
  TeardownShell: ({ children }: { children: ReactNode }) => <>{children}</>,
}));
vi.mock('@app/entities/teardown/api/teardown.queries', () => ({
  useDeliverable: () => ({
    data: spies.detail.current,
    isLoading: spies.loading.current,
    isError: false,
    error: null,
    refetch: vi.fn(),
  }),
  useUpdateDeliverable: () => ({ mutateAsync: spies.update, isPending: false }),
  useUploadDeliverableFile: () => ({ mutateAsync: spies.upload, isPending: false }),
  useDownloadDeliverableFile: () => ({ mutateAsync: spies.download, isPending: false }),
}));

function deliverable(over: Partial<DeliverableDetailOut> = {}): DeliverableDetailOut {
  return {
    id: 'f-1',
    code: 'F0001',
    workOrderId: 'w-1',
    workOrderCode: 'W0001',
    scriptId: 's-1',
    scriptTitle: '通勤外套 · 按段脚本',
    versionId: 'v-2',
    versionNo: 2,
    frameworkCode: 'A+C+D',
    linkUrl: 'https://example.com/f1',
    storageKey: 'teardown/deliverables/f1.mp4',
    fileName: 'final.mp4',
    actualMethod: 'mixcut',
    durationSec: 31.5,
    deliveredBy: 'u-1',
    deliveredByName: '老大',
    deliveredAt: '2027-01-02T10:00:00Z',
    note: '第一版',
    createdAt: '2027-01-02T10:00:00Z',
    updatedAt: '2027-01-02T10:00:00Z',
    lineage: {
      workOrder: {
        id: 'w-1',
        code: 'W0001',
        status: 'delivered',
        ownerId: 'u-1',
        ownerName: '崔晓丹',
        dueAt: '2027-01-10',
        note: '按段备料',
        segments: [
          {
            segmentKey: 'A',
            seq: 1,
            title: '开头钩子',
            method: 'live',
            assigneeId: '阿强',
            status: 'accepted',
          },
        ],
      },
      reviewOrder: {
        id: 'p-1',
        code: 'P0001',
        roundNo: 1,
        status: 'approved',
        assigneeName: '林可',
        finishedAt: '2027-01-01T10:00:00Z',
        summaryNote: '通过，可下单',
        comments: [
          {
            id: 'c-1',
            reviewId: 'p-1',
            segmentKey: 'A',
            field: 'voiceover',
            issue: '口播略长',
            suggestion: '压缩一句',
            createdAt: '2027-01-01T09:00:00Z',
          },
        ],
      },
      submission: {
        id: 'q-1',
        code: 'Q0001',
        status: 'approved',
        platform: '抖音',
        account: '雨范主号',
      },
      script: {
        id: 's-1',
        title: '通勤外套 · 按段脚本',
        category: '服装',
        ownerName: '崔晓丹',
      },
      version: {
        id: 'v-2',
        versionNo: 2,
        frameworkCode: 'A+C+D',
        segments: [
          {
            key: 'A',
            content: '早上出门最怕外套一坐就皱。',
            visual: '起身起皱特写',
            subtitle: '一坐就皱？',
          },
        ],
      },
      references: [
        {
          reportId: 'r-1',
          itemId: 'i-1',
          segmentIndex: 0,
          shotId: 's1',
          label: '开头钩子',
          itemTitle: '羽绒服拆解',
          startSec: 0,
          endSec: 3.2,
          excerpt: '一坐就皱？',
        },
      ],
    },
    ...over,
  };
}

function renderPage(permissions: string[] = ['*']) {
  return render(
    <AccessProvider subject={{ ...GUEST_SUBJECT, id: 'u-1', permissions }}>
      <DeliverableDetailPage deliverableId="f-1" />
    </AccessProvider>,
  );
}

function sectionByHeading(name: string): HTMLElement {
  const heading = screen.getByRole('heading', { name });
  const section = heading.closest('section');
  if (!section) throw new Error('找不到分区：' + name);
  return section;
}

beforeEach(() => {
  spies.detail.current = deliverable();
  spies.loading.current = false;
  spies.navigate.mockReset();
  spies.toast.mockReset();
  spies.update.mockReset();
  spies.upload.mockReset();
  spies.download.mockReset();
  Object.defineProperty(URL, 'createObjectURL', {
    configurable: true,
    writable: true,
    value: vi.fn(() => 'blob:mock'),
  });
  Object.defineProperty(URL, 'revokeObjectURL', {
    configurable: true,
    writable: true,
    value: vi.fn(),
  });
});

describe('成片详情', () => {
  it('展示成片信息与 F→W→P→Q→S·v→对标 谱系', () => {
    renderPage();
    expect(
      screen.getByRole('heading', { name: 'F0001 · 通勤外套 · 按段脚本 · v2' }),
    ).toBeInTheDocument();
    expect(screen.getAllByText('剪辑混剪').length).toBeGreaterThanOrEqual(2);
    expect(screen.getByText('31.5 秒')).toBeInTheDocument();
    expect(screen.getByText('老大 回填')).toBeInTheDocument();
    const link = screen.getByRole('link', { name: /打开成片链接/ });
    expect(link).toHaveAttribute('href', 'https://example.com/f1');
    expect(screen.getByLabelText('成片链接')).toHaveValue('https://example.com/f1');
    expect(screen.getByLabelText('实际做法')).toHaveValue('mixcut');
    expect(screen.getByLabelText('成片时长（秒）')).toHaveValue(31.5);
    expect(screen.getByLabelText('成片备注')).toHaveValue('第一版');
    expect(screen.getByText('当前文件：final.mp4')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '下载成片文件' })).toBeInTheDocument();

    const wSec = sectionByHeading('制作单 W');
    expect(wSec).toHaveTextContent('W0001');
    expect(wSec).toHaveTextContent('已交片');
    expect(wSec).toHaveTextContent('下单：崔晓丹');
    expect(wSec).toHaveTextContent('交期 2027-01-10');
    expect(wSec).toHaveTextContent('按段备料');
    expect(wSec).toHaveTextContent('开头钩子');
    expect(wSec).toHaveTextContent('实拍');
    expect(wSec).toHaveTextContent('阿强');
    expect(wSec).toHaveTextContent('已验收');

    const pSec = sectionByHeading('审稿单 P');
    expect(pSec).toHaveTextContent('P0001');
    expect(pSec).toHaveTextContent('已通过');
    expect(pSec).toHaveTextContent('第 1 轮');
    expect(pSec).toHaveTextContent('审稿人：林可');
    expect(pSec).toHaveTextContent('通过，可下单');
    expect(pSec).toHaveTextContent('A 段 · 口播');
    expect(pSec).toHaveTextContent('问题：口播略长');
    expect(pSec).toHaveTextContent('建议：压缩一句');

    const qSec = sectionByHeading('送审单 Q');
    expect(qSec).toHaveTextContent('Q0001');
    expect(qSec).toHaveTextContent('通过');
    expect(qSec).toHaveTextContent('抖音 / 雨范主号');

    const sSec = sectionByHeading('脚本版本 S·v');
    expect(sSec).toHaveTextContent('通勤外套 · 按段脚本 · v2');
    expect(sSec).toHaveTextContent('A+C+D');
    expect(sSec).toHaveTextContent('崔晓丹');
    expect(sSec).toHaveTextContent('服装');
    expect(sSec).toHaveTextContent('A 开头钩子');
    expect(sSec).toHaveTextContent('早上出门最怕外套一坐就皱。');
    expect(sSec).toHaveTextContent('画面：起身起皱特写');
    expect(sSec).toHaveTextContent('字幕：一坐就皱？');

    const refSec = sectionByHeading('对标拆解引用');
    expect(refSec).toHaveTextContent('开头钩子');
    expect(refSec).toHaveTextContent('00:00–00:03');
    expect(refSec).toHaveTextContent('羽绒服拆解');
    expect(refSec).toHaveTextContent('镜头 s1');
    expect(refSec).toHaveTextContent('一坐就皱？');
  });

  it('保存修改：更换文件时先上传，再更新成片字段', async () => {
    spies.upload.mockResolvedValue({
      storageKey: 'teardown/deliverables/f1-new.mp4',
      fileName: 'final-v2.mp4',
      sizeBytes: 3,
    });
    spies.update.mockResolvedValue(deliverable());
    renderPage();
    fireEvent.change(screen.getByLabelText('成片链接'), {
      target: { value: 'https://example.com/f2' },
    });
    fireEvent.change(screen.getByLabelText('实际做法'), { target: { value: 'live' } });
    fireEvent.change(screen.getByLabelText('成片时长（秒）'), { target: { value: '42' } });
    fireEvent.change(screen.getByLabelText('成片备注'), { target: { value: '第二版' } });
    const file = new File(['v2'], 'final-v2.mp4', { type: 'video/mp4' });
    fireEvent.change(screen.getByLabelText('更换成片文件'), {
      target: { files: [file] },
    });
    expect(screen.getByText('待上传：final-v2.mp4')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: '保存修改' }));
    await waitFor(() => expect(spies.upload).toHaveBeenCalledWith(file));
    await waitFor(() =>
      expect(spies.update).toHaveBeenCalledWith({
        id: 'f-1',
        body: {
          linkUrl: 'https://example.com/f2',
          storageKey: 'teardown/deliverables/f1-new.mp4',
          fileName: 'final-v2.mp4',
          actualMethod: 'live',
          durationSec: 42,
          note: '第二版',
        },
      }),
    );
    await waitFor(() => expect(spies.toast).toHaveBeenCalledWith('已保存成片', 'success'));
  });

  it('链接与文件都为空时拒绝保存', () => {
    spies.detail.current = deliverable({
      linkUrl: '',
      storageKey: '',
      fileName: '',
      lineage: undefined,
    });
    renderPage();
    expect(screen.getByText('还没有对标引用。')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: '保存修改' }));
    expect(screen.getByRole('alert')).toHaveTextContent('成片链接和上传文件至少填一个');
    expect(spies.update).not.toHaveBeenCalled();
  });

  it('保存失败时提示错误且不提示成功', async () => {
    spies.update.mockRejectedValue(new Error('成片链接不合法'));
    renderPage();
    fireEvent.click(screen.getByRole('button', { name: '保存修改' }));
    await waitFor(() =>
      expect(screen.getByRole('alert')).toHaveTextContent('成片链接不合法'),
    );
    expect(spies.toast).toHaveBeenCalledWith('成片链接不合法', 'error');
    expect(spies.toast).not.toHaveBeenCalledWith('已保存成片', 'success');
  });

  it('只读账号看不到保存按钮，输入全部禁用', () => {
    const clickSpy = spyOnAnchorClick();
    spies.detail.current = deliverable({ lineage: undefined });
    renderPage(['teardown:read', 'page:teardown-deliverables']);
    expect(
      screen.getByText('只读：当前账号没有成片回填权限（teardown:produce）。'),
    ).toBeInTheDocument();
    expect(screen.getByLabelText('成片链接')).toBeDisabled();
    expect(screen.getByLabelText('实际做法')).toBeDisabled();
    expect(screen.getByLabelText('成片时长（秒）')).toBeDisabled();
    expect(screen.getByLabelText('成片备注')).toBeDisabled();
    expect(screen.getByLabelText('更换成片文件')).toBeDisabled();
    expect(screen.queryByRole('button', { name: '保存修改' })).toBeNull();
    expect(screen.getByText('还没有对标引用。')).toBeInTheDocument();
    clickSpy.mockRestore();
  });

  it('返回列表、查看制作单并下载成片文件', async () => {
    const clickSpy = spyOnAnchorClick();
    spies.download.mockResolvedValue(new Blob(['x'], { type: 'video/mp4' }));
    renderPage();
    fireEvent.click(screen.getByRole('button', { name: '返回列表' }));
    expect(spies.navigate).toHaveBeenCalledWith('/teardown/deliverables');
    fireEvent.click(screen.getByRole('button', { name: '查看制作单' }));
    expect(spies.navigate).toHaveBeenCalledWith('/teardown/work-orders/w-1');
    fireEvent.click(screen.getByRole('button', { name: '下载成片文件' }));
    await waitFor(() => expect(spies.download).toHaveBeenCalledWith('f-1'));
    await waitFor(() => expect(clickSpy).toHaveBeenCalled());
    clickSpy.mockRestore();
  });
});

function spyOnAnchorClick() {
  return vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {});
}

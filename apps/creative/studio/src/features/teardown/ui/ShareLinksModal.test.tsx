import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { CreativeItemView, ShareLinkView } from '@app/entities/teardown/model/types';
import { ShareLinksModal } from './ShareLinksModal';

const spies = vi.hoisted(() => ({
  links: { current: [] as ShareLinkView[] },
  createMutate: vi.fn(),
  revokeMutate: vi.fn(),
}));

vi.mock('@app/entities/teardown/api/teardown.queries', () => ({
  useShareLinks: () => ({ data: spies.links.current, isLoading: false }),
  useCreateShareLink: () => ({ mutate: spies.createMutate, isPending: false }),
  useRevokeShareLink: () => ({ mutate: spies.revokeMutate, isPending: false }),
}));

function item(id: string, title: string): CreativeItemView {
  return { id, title } as CreativeItemView;
}

describe('分享与邀请弹窗', () => {
  beforeEach(() => {
    spies.links.current = [];
    spies.createMutate.mockReset();
    spies.revokeMutate.mockReset();
  });

  it('按已选素材创建分享链接并展示链接', () => {
    render(
      <ShareLinksModal
        open
        onClose={() => undefined}
        selectedItems={[item('i1', '视频一'), item('i2', '视频二')]}
        canManage
      />,
    );
    fireEvent.click(screen.getByText('允许可写（修改范围内素材归类；默认只读）').querySelector('input')!);
    fireEvent.change(screen.getByLabelText('分享有效期'), { target: { value: '1' } });
    fireEvent.change(screen.getByLabelText('分享备注'), { target: { value: '给运营' } });
    fireEvent.click(screen.getByRole('button', { name: '创建分享链接' }));
    expect(spies.createMutate).toHaveBeenCalledTimes(1);
    const payload = spies.createMutate.mock.calls[0][0];
    expect(payload).toMatchObject({
      scopeType: 'items',
      itemIds: ['i1', 'i2'],
      writable: true,
      expiresInHours: 1,
      label: '给运营',
    });
    const options = spies.createMutate.mock.calls[0][1] as { onSuccess: (data: ShareLinkView) => void };
    options.onSuccess({
      id: 'l1',
      label: '给运营',
      scopeType: 'items',
      itemIds: ['i1', 'i2'],
      writable: true,
      expiresAt: null,
      revokedAt: null,
      expired: false,
      lastUsedAt: null,
      useCount: 0,
      createdAt: '2026-12-24T00:00:00Z',
      token: 'tok',
      accessUrl: '/api/v1/teardown/shared?token=tok',
    });
    return waitFor(() => {
      const input = screen.getByLabelText('分享链接') as HTMLInputElement;
      expect(input.value).toContain('/api/v1/teardown/shared?token=tok');
    });
  });

  it('展示已有链接并可撤销', () => {
    spies.links.current = [
      {
        id: 'l1',
        label: '旧分享',
        scopeType: 'all',
        itemIds: [],
        writable: false,
        expiresAt: null,
        revokedAt: null,
        expired: false,
        lastUsedAt: null,
        useCount: 2,
        createdAt: '2026-12-24T00:00:00Z',
      },
    ];
    render(
      <ShareLinksModal open onClose={() => undefined} selectedItems={[]} canManage />,
    );
    expect(screen.getByText('旧分享')).toBeInTheDocument();
    expect(screen.getByText('全部已拆解')).toBeInTheDocument();
    expect(screen.getByText('用过 2 次')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: '撤销' }));
    expect(spies.revokeMutate).toHaveBeenCalledTimes(1);
    expect(spies.revokeMutate.mock.calls[0][0]).toBe('l1');
  });

  it('只读账号看不到创建区', () => {
    render(
      <ShareLinksModal open onClose={() => undefined} selectedItems={[]} canManage={false} />,
    );
    expect(screen.queryByRole('button', { name: '创建分享链接' })).toBeNull();
    expect(screen.getByText(/需要拆解管理权限/)).toBeInTheDocument();
  });
});

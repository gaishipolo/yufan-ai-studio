import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { AccessProvider } from '@/shared/access/AccessProvider';
import { ProfileModal } from './ProfileModal';

const mocks = vi.hoisted(() => ({
  mutate: vi.fn(),
  toast: vi.fn(),
  me: {
    id: 'u1',
    username: 'admin',
    displayName: '老大',
    email: 'boss@example.com',
    avatarUrl: null,
    workbenchUsername: 'wb_user',
    workbenchPasswordSet: true,
  },
}));

vi.mock('@/entities/session/api/session.queries', () => ({
  useMe: () => ({ data: mocks.me }),
  useUpdateProfile: () => ({ mutate: mocks.mutate, isPending: false }),
}));

vi.mock('@/shared/lib/toast', () => ({ toast: mocks.toast }));

function renderModal(permissions: string[] = ['teardown:read']) {
  return render(
    <AccessProvider subject={{ id: 'u1', name: '老大', roles: ['editor'], permissions }}>
      <ProfileModal open onClose={vi.fn()} />
    </AccessProvider>,
  );
}

describe('ProfileModal · AI 工作台账号（个人资料）', () => {
  beforeEach(() => {
    mocks.mutate.mockReset();
    mocks.toast.mockReset();
    mocks.me.workbenchUsername = 'wb_user';
    mocks.me.workbenchPasswordSet = true;
  });

  it('有拆解权限时只显示工作台账号/密码（不显示地址），保存时带上新密码', async () => {
    const user = userEvent.setup();
    renderModal();

    expect(screen.queryByLabelText('工作台地址')).not.toBeInTheDocument();
    expect(screen.getByLabelText('工作台账号')).toHaveValue('wb_user');
    const password = screen.getByLabelText('工作台密码');
    expect(password).toHaveAttribute('placeholder', '已设置，留空表示不改');

    await user.type(password, 'new-secret');
    await user.click(screen.getByRole('button', { name: '保存' }));

    await waitFor(() => expect(mocks.mutate).toHaveBeenCalledTimes(1));
    const payload = mocks.mutate.mock.calls[0][0];
    expect(payload).toMatchObject({
      workbenchUsername: 'wb_user',
      workbenchPassword: 'new-secret',
    });
    expect(payload).not.toHaveProperty('workbenchBaseUrl');
  });

  it('密码留空时不发送 workbenchPassword（不覆盖已存密码）', async () => {
    const user = userEvent.setup();
    renderModal();

    await user.click(screen.getByRole('button', { name: '保存' }));

    await waitFor(() => expect(mocks.mutate).toHaveBeenCalledTimes(1));
    expect(mocks.mutate.mock.calls[0][0]).not.toHaveProperty('workbenchPassword');
  });

  it('账号清空时同时清空已存密码', async () => {
    const user = userEvent.setup();
    renderModal();

    await user.clear(screen.getByLabelText('工作台账号'));
    await user.click(screen.getByRole('button', { name: '保存' }));

    await waitFor(() => expect(mocks.mutate).toHaveBeenCalledTimes(1));
    expect(mocks.mutate.mock.calls[0][0]).toMatchObject({
      workbenchUsername: '',
      workbenchPassword: '',
    });
  });

  it('填写账号但未填密码且尚未保存过密码时提示并不提交', async () => {
    mocks.me.workbenchUsername = '';
    mocks.me.workbenchPasswordSet = false;
    const user = userEvent.setup();
    renderModal();

    await user.type(screen.getByLabelText('工作台账号'), 'new_user');
    await user.click(screen.getByRole('button', { name: '保存' }));

    expect(await screen.findByText('填写 AI 工作台账号时，需要同时填写密码')).toBeInTheDocument();
    expect(mocks.mutate).not.toHaveBeenCalled();
  });

  it('没有拆解权限（如云端工作台用户）不显示 AI 工作台配置', () => {
    renderModal(['task:read']);
    expect(screen.queryByLabelText('工作台地址')).not.toBeInTheDocument();
    expect(screen.queryByLabelText('工作台账号')).not.toBeInTheDocument();
    expect(screen.queryByLabelText('工作台密码')).not.toBeInTheDocument();
  });
});

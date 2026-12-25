import { useEffect, useRef, useState, type FormEvent } from 'react';
import { useMe, useUpdateProfile } from '@/entities/session/api/session.queries';
import type { ProfilePatch } from '@/entities/session/model/types';
import { UserAvatar } from '@/entities/user/ui/UserAvatar';
import { checkAvatarUrl, checkEmail } from '@/entities/user/model/validation';
import { useCan } from '@/shared/access';
import { toast } from '@/shared/lib/toast';
import { Button, FormField, Modal, Notice, TextInput } from '@/shared/ui';

/**
 * 个人资料：改展示信息（昵称 / 邮箱 / 头像），拆解用户还可配 AI 工作台账号密码（封装模板用）。
 * 停用、角色这类管理动作刻意不放这里——那属于管理员在「用户与权限」里做的事，
 * 自助路径放开会变成「误点一下把自己锁在门外」。
 */
export function ProfileModal({ open, onClose }: { open: boolean; onClose: () => void }) {
  const { data: me } = useMe(open);
  const updateProfile = useUpdateProfile();
  /* AI 工作台配置只对创意拆解用户露出（云端工作台用户没有 teardown 权限就不显示） */
  const canConfigureWorkbench = useCan('teardown:read');

  const [displayName, setDisplayName] = useState('');
  const [email, setEmail] = useState('');
  const [avatarUrl, setAvatarUrl] = useState('');
  const [currentPassword, setCurrentPassword] = useState('');
  const [workbenchUsername, setWorkbenchUsername] = useState('');
  const [workbenchPassword, setWorkbenchPassword] = useState('');
  const [formError, setFormError] = useState<string | null>(null);

  /* 只在拿到 me 的那一次回填，避免后台刷新把用户正在输入的内容冲掉 */
  const filledRef = useRef(false);
  useEffect(() => {
    if (!open) {
      filledRef.current = false;
      setCurrentPassword('');
      setWorkbenchPassword('');
      return;
    }
    if (filledRef.current || !me) return;
    setDisplayName(me.displayName ?? '');
    setEmail(me.email ?? '');
    setAvatarUrl(me.avatarUrl ?? '');
    setWorkbenchUsername(me.workbenchUsername ?? '');
    setWorkbenchPassword('');
    setFormError(null);
    filledRef.current = true;
  }, [open, me]);

  const handleSubmit = (event: FormEvent) => {
    event.preventDefault();
    setFormError(null);

    const emailError = checkEmail(email);
    if (emailError) {
      setFormError(emailError);
      return;
    }
    const avatarError = checkAvatarUrl(avatarUrl);
    if (avatarError) {
      setFormError(avatarError);
      return;
    }
    const emailChanged = (me?.email ?? '') !== (email.trim() || '');
    if (emailChanged && !currentPassword) {
      setFormError('修改邮箱需要输入当前密码');
      return;
    }

    const nextUser = workbenchUsername.trim();
    if (canConfigureWorkbench && nextUser && !workbenchPassword && !me?.workbenchPasswordSet) {
      setFormError('填写 AI 工作台账号时，需要同时填写密码');
      return;
    }

    const payload: ProfilePatch = {
      displayName: displayName.trim(),
      email: email.trim() || null,
      avatarUrl: avatarUrl.trim() || null,
      ...(emailChanged ? { currentPassword } : {}),
    };
    if (canConfigureWorkbench) {
      payload.workbenchUsername = nextUser;
      /* 密码框留空 = 不改；账号清空时把已存密码一起清掉 */
      if (workbenchPassword) payload.workbenchPassword = workbenchPassword;
      else if (!nextUser) payload.workbenchPassword = '';
    }
    updateProfile.mutate(payload, {
      onSuccess: () => {
        setCurrentPassword('');
        setWorkbenchPassword('');
        toast('资料已更新', 'success');
        onClose();
      },
      onError: (error) => setFormError(error.message),
    });
  };

  return (
    <Modal open={open} onClose={onClose} title="个人资料" width={440}>
      <form className="space-y-3 px-4.5 py-4" onSubmit={handleSubmit}>
        {/* 「登录名不可修改」挪进 `title`：输入框已经是禁用态，
            看得见；「不可修改」是原因，悬浮才需要看。 */}
        <FormField label="用户名" htmlFor="profile-username">
          <TextInput
            id="profile-username"
            value={me?.username ?? ''}
            disabled
            readOnly
            title="登录名不可修改"
          />
        </FormField>

        <FormField label="昵称" htmlFor="profile-display-name">
          {/* 「留空则显示用户名」由 placeholder 表达 —— 输入框里能直接看见
              留空之后会显示成什么，比一行小字更准。 */}
          <TextInput
            id="profile-display-name"
            value={displayName}
            maxLength={64}
            onChange={(event) => setDisplayName(event.target.value)}
            placeholder={me?.username ?? ''}
          />
        </FormField>

        <FormField label="邮箱" htmlFor="profile-email" >
          <TextInput
            id="profile-email"
            type="email"
            autoComplete="email"
            value={email}
            maxLength={128}
            onChange={(event) => setEmail(event.target.value)}
            placeholder="name@example.com"
          />
        </FormField>

        {(me?.email ?? '') !== (email.trim() || '') && (
          <FormField label="当前密码" htmlFor="profile-current-password">
            <TextInput
              id="profile-current-password"
              type="password"
              autoComplete="current-password"
              value={currentPassword}
              maxLength={128}
              onChange={(event) => setCurrentPassword(event.target.value)}
              placeholder="改邮箱前请确认是你本人"
            />
          </FormField>
        )}

        {/* 头像旁边就有一张实时预览图：留空时预览画的就是昵称首字，
            不用文字再说一遍。 */}
        <FormField label="头像地址" htmlFor="profile-avatar">
          <div className="flex items-center gap-2">
            <UserAvatar user={{ displayName, username: me?.username, avatarUrl }} size={32} shape="square" />
            <TextInput
              id="profile-avatar"
              className="flex-1"
              value={avatarUrl}
              maxLength={512}
              placeholder="https://…"
              onChange={(event) => setAvatarUrl(event.target.value)}
            />
          </div>
        </FormField>

        {canConfigureWorkbench && (
          <div className="space-y-3 border-t border-line-soft pt-3">
            <p className="text-meta font-medium text-ink-soft">AI 工作台（封装模板用）</p>
            <FormField label="工作台账号" htmlFor="profile-workbench-username">
              <TextInput
                id="profile-workbench-username"
                value={workbenchUsername}
                maxLength={128}
                autoComplete="off"
                onChange={(event) => setWorkbenchUsername(event.target.value)}
              />
            </FormField>
            <FormField label="工作台密码" htmlFor="profile-workbench-password">
              <TextInput
                id="profile-workbench-password"
                type="password"
                autoComplete="new-password"
                value={workbenchPassword}
                maxLength={128}
                placeholder={
                  me?.workbenchPasswordSet ? '已设置，留空表示不改' : '封装模板时用它登录 AI 工作台'
                }
                onChange={(event) => setWorkbenchPassword(event.target.value)}
              />
            </FormField>
          </div>
        )}

        {formError && <Notice tone="error">{formError}</Notice>}

        <div className="flex items-center justify-end gap-1.5 pt-1">
          <Button onClick={onClose} disabled={updateProfile.isPending}>
            取消
          </Button>
          <Button variant="primary" type="submit" loading={updateProfile.isPending}>
            保存
          </Button>
        </div>
      </form>
    </Modal>
  );
}

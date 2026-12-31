import { useState, type FormEvent } from 'react';
import { Send, X } from 'lucide-react';
import {
  useInboxRecipientRoles,
  useInboxRecipients,
  useSendInboxMessage,
} from '@/entities/inbox/api/inbox.queries';
import type { InboxRecipient } from '@/entities/inbox/model/types';
import { useDebouncedValue } from '@/shared/hooks/useDebouncedValue';
import { cn } from '@/shared/lib/cn';
import { toast } from '@/shared/lib/toast';
import {
  Button,
  FormField,
  Modal,
  Notice,
  Pager,
  SearchInput,
  Select,
  Skeleton,
  Switch,
  TextInput,
} from '@/shared/ui';

const PAGE_SIZE = 20;

/**
 * 发布消息弹窗（需 `inbox:send`，入口在消息与待办页右上角）。
 *
 * 接收人从系统内启用用户里搜索/按角色筛选并多选（选择跨搜索、翻页与筛选保留）；
 * 发布后落站内信（kind=direct，带发件人），可选同时发飞书应用内加急。
 */
export function SendMessageModal({ onClose }: { onClose: () => void }) {
  const [keyword, setKeyword] = useState('');
  const debouncedKeyword = useDebouncedValue(keyword, 250);
  const [roleId, setRoleId] = useState('');
  const [page, setPage] = useState(1);
  const [selected, setSelected] = useState<Map<string, InboxRecipient>>(() => new Map());
  const [title, setTitle] = useState('');
  const [body, setBody] = useState('');
  const [feishuUrgent, setFeishuUrgent] = useState(false);
  const [formError, setFormError] = useState('');

  const rolesQuery = useInboxRecipientRoles(true);
  const recipientsQuery = useInboxRecipients(
    {
      keyword: debouncedKeyword.trim() || undefined,
      roleId: roleId || undefined,
      page,
      pageSize: PAGE_SIZE,
    },
    true,
  );
  const sendMessage = useSendInboxMessage();

  const recipients = recipientsQuery.data?.items ?? [];
  const roles = rolesQuery.data ?? [];
  const roleOptions = [
    { value: '', label: '全部角色' },
    ...roles.map((role) => ({ value: role.id, label: role.name })),
  ];
  const sending = sendMessage.isPending;
  const trimmedTitle = title.trim();
  const canSubmit = selected.size > 0 && trimmedTitle.length > 0;

  const toggleRecipient = (user: InboxRecipient) => {
    setSelected((prev) => {
      const next = new Map(prev);
      if (next.has(user.id)) next.delete(user.id);
      else next.set(user.id, user);
      return next;
    });
    setFormError('');
  };

  const changeKeyword = (value: string) => {
    setKeyword(value);
    setPage(1);
  };

  const changeRole = (value: string) => {
    setRoleId(value);
    setPage(1);
  };

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (selected.size === 0) {
      setFormError('请至少选择一名接收人');
      return;
    }
    if (!trimmedTitle) {
      setFormError('请填写消息标题');
      return;
    }
    setFormError('');
    try {
      const result = await sendMessage.mutateAsync({
        recipientIds: Array.from(selected.keys()),
        title: trimmedTitle,
        body: body.trim(),
        feishuUrgent,
      });
      const urgent = result.feishuUrgent;
      const parts = [`已发送给 ${result.delivered ?? selected.size} 人`];
      if (urgent) {
        parts.push(`飞书加急成功 ${urgent.delivered ?? 0} 人`);
        if (urgent.skipped) parts.push(`未绑定飞书跳过 ${urgent.skipped} 人`);
        if (urgent.failed) parts.push(`飞书加急失败 ${urgent.failed} 人`);
      }
      toast(parts.join('，'), urgent?.failed ? 'warning' : 'success');
      onClose();
    } catch (error) {
      setFormError(error instanceof Error ? error.message : '发布失败，请稍后重试');
    }
  };

  return (
    <Modal open onClose={onClose} title="发布消息" width={700}>
      <form className="space-y-3.5 px-4.5 py-4" onSubmit={handleSubmit}>
        <FormField
          label="接收人"
          required
          hint={selected.size > 0 ? `已选 ${selected.size} 人` : undefined}
        >
          <div className="flex flex-col gap-2">
            {selected.size > 0 && (
              <div className="flex flex-wrap gap-1.5" aria-label="已选接收人">
                {Array.from(selected.values()).map((user) => (
                  <span
                    key={user.id}
                    className="inline-flex items-center gap-1 rounded-pill border border-line bg-panel-soft py-0.5 pl-2 pr-1 text-meta text-ink-soft"
                  >
                    {user.displayName}
                    <button
                      type="button"
                      aria-label={`移除 ${user.displayName}`}
                      onClick={() => toggleRecipient(user)}
                      className="grid h-4 w-4 place-items-center rounded-full text-ink-mute transition-colors hover:bg-line-soft hover:text-ink"
                    >
                      <X size={11} aria-hidden />
                    </button>
                  </span>
                ))}
              </div>
            )}

            <div className="flex flex-wrap items-center gap-2">
              <SearchInput
                aria-label="搜索人员"
                placeholder="搜索姓名或账号"
                value={keyword}
                onChange={(event) => changeKeyword(event.target.value)}
                wrapperClassName="min-w-[160px] flex-1"
              />
              <Select
                aria-label="按角色筛选"
                value={roleId}
                onChange={(event) => changeRole(event.target.value)}
                options={roleOptions}
              />
            </div>

            <div className="overflow-hidden rounded-lg border border-line-soft bg-panel">
              {recipientsQuery.isLoading ? (
                <div className="space-y-2 p-3">
                  <Skeleton className="h-4 w-2/3" />
                  <Skeleton className="h-4 w-1/2" />
                  <Skeleton className="h-4 w-3/5" />
                </div>
              ) : recipientsQuery.isError ? (
                <div className="p-3">
                  <Notice tone="error" title="人员加载失败">
                    {recipientsQuery.error instanceof Error
                      ? recipientsQuery.error.message
                      : '请稍后重试'}
                  </Notice>
                </div>
              ) : recipients.length === 0 ? (
                <p className="px-3 py-6 text-center text-meta text-ink-mute">没有匹配的人员</p>
              ) : (
                <ul className="max-h-[220px] divide-y divide-line-soft overflow-y-auto">
                  {recipients.map((user) => {
                    const checked = selected.has(user.id);
                    return (
                      <li key={user.id}>
                        <label
                          className={cn(
                            'flex cursor-pointer items-center gap-2 px-3 py-2 text-xs transition-colors hover:bg-panel-soft',
                            checked && 'bg-primary-soft/40',
                          )}
                        >
                          <input
                            type="checkbox"
                            checked={checked}
                            onChange={() => toggleRecipient(user)}
                          />
                          <span className="min-w-0 flex-1 truncate text-ink">
                            {user.displayName}
                            <span className="ml-1.5 text-micro text-ink-mute">
                              @{user.username}
                            </span>
                          </span>
                          {(user.roleNames?.length ?? 0) > 0 && (
                            <span className="shrink-0 text-micro text-ink-mute">
                              {(user.roleNames ?? []).join(' / ')}
                            </span>
                          )}
                        </label>
                      </li>
                    );
                  })}
                </ul>
              )}
            </div>
            <Pager
              page={recipientsQuery.data?.page ?? 1}
              totalPages={Math.ceil((recipientsQuery.data?.total ?? 0) / PAGE_SIZE)}
              busy={recipientsQuery.isFetching}
              onChange={setPage}
            />
          </div>
        </FormField>

        <FormField label="标题" htmlFor="inbox-send-title" required>
          <TextInput
            id="inbox-send-title"
            value={title}
            onChange={(event) => setTitle(event.target.value)}
            maxLength={200}
            placeholder="例如：明天下午 3 点开会"
          />
        </FormField>

        <FormField label="正文" htmlFor="inbox-send-body">
          <textarea
            id="inbox-send-body"
            value={body}
            onChange={(event) => setBody(event.target.value)}
            rows={4}
            maxLength={4000}
            placeholder="可选"
            className="w-full resize-y rounded-lg border border-line bg-panel-soft px-3 py-2 text-body leading-relaxed text-ink outline-none transition-colors placeholder:text-ink-mute focus:border-primary-line focus:bg-panel focus:shadow-ring"
          />
        </FormField>

        <Switch checked={feishuUrgent} onChange={setFeishuUrgent}>
          同时发飞书应用内加急（未绑定飞书的人自动跳过）
        </Switch>

        {formError && <Notice tone="error">{formError}</Notice>}

        <div className="flex items-center justify-end gap-1.5 border-t border-line-soft pt-3">
          <Button size="md" onClick={onClose} disabled={sending}>
            取消
          </Button>
          <Button
            size="md"
            variant="primary"
            type="submit"
            icon={<Send size={13} aria-hidden />}
            loading={sending}
            disabled={!canSubmit}
          >
            发布
          </Button>
        </div>
      </form>
    </Modal>
  );
}

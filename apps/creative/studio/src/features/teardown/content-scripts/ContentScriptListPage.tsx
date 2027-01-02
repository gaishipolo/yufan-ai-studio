import { useMemo, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { NotebookPen, Plus } from 'lucide-react';
import {
  Button,
  Chip,
  EmptyState,
  ErrorState,
  FormField,
  Modal,
  PageHeader,
  Panel,
  Pager,
  SearchInput,
  Skeleton,
  Tabs,
  TextInput,
} from '@/shared/ui';
import { useCan } from '@/shared/access';
import { toast } from '@/shared/lib/toast';
import {
  useContentScripts,
  useCreateContentScript,
} from '@app/entities/teardown/api/teardown.queries';
import { formatDateTime } from '@app/entities/teardown/model/format';
import { TeardownShell } from '@app/features/teardown/ui/TeardownShell';
import { blankScriptSegments, segmentsPayload } from './meta';

const PAGE_SIZE = 20;
const SCOPE_TABS = [
  { value: 'all', label: '全部' },
  { value: 'mine', label: '我的' },
];

export default function ContentScriptListPage() {
  const navigate = useNavigate();
  const canWrite = useCan('teardown:script_write');
  const [scope, setScope] = useState<'all' | 'mine'>('all');
  const [keyword, setKeyword] = useState('');
  const [page, setPage] = useState(1);
  const [newOpen, setNewOpen] = useState(false);
  const [title, setTitle] = useState('');
  const [titleError, setTitleError] = useState('');
  const q = useContentScripts({ scope, q: keyword.trim(), page, pageSize: PAGE_SIZE });
  const create = useCreateContentScript();
  const items = useMemo(() => q.data?.items ?? [], [q.data]);
  const total = q.data?.total ?? 0;
  const totalPages = Math.max(1, Math.ceil(total / PAGE_SIZE));

  const openCreate = () => {
    if (!canWrite) return;
    setTitle('');
    setTitleError('');
    setNewOpen(true);
  };

  const submitCreate = async () => {
    const value = title.trim();
    if (!value) {
      setTitleError('请填写脚本标题');
      return;
    }
    try {
      const created = await create.mutateAsync({
        title: value,
        segments: segmentsPayload(blankScriptSegments()),
      });
      toast('已新建脚本', 'success');
      setNewOpen(false);
      navigate(`/teardown/scripts/${encodeURIComponent(created.id)}`);
    } catch (e) {
      toast(e instanceof Error ? e.message : '新建失败', 'error');
    }
  };

  return (
    <TeardownShell>
      <PageHeader
        title="创意脚本"
        actions={
          <Button
            size="sm"
            variant="primary"
            icon={<Plus size={13} />}
            disabled={!canWrite}
            title={!canWrite ? '需要创意脚本编辑权限（teardown:script_write）' : undefined}
            onClick={openCreate}
          >
            新建脚本
          </Button>
        }
      />

      <div className="mt-4 flex flex-wrap items-center gap-2">
        <Tabs
          items={SCOPE_TABS}
          value={scope}
          onChange={(value) => {
            setScope(value as 'all' | 'mine');
            setPage(1);
          }}
        />
        <SearchInput
          aria-label="搜索脚本标题"
          placeholder="搜索脚本标题"
          value={keyword}
          onChange={(e) => {
            setKeyword(e.target.value);
            setPage(1);
          }}
          wrapperClassName="ml-auto w-64"
        />
      </div>

      <div className="mt-3">
        {q.isLoading ? (
          <div className="flex flex-col gap-2">
            <Skeleton className="h-14 w-full" />
            <Skeleton className="h-14 w-full" />
            <Skeleton className="h-14 w-full" />
          </div>
        ) : q.isError ? (
          <ErrorState
            title="创意脚本加载失败"
            error={q.error}
            onRetry={() => void q.refetch()}
          />
        ) : items.length === 0 ? (
          <EmptyState
            icon={<NotebookPen size={22} />}
            title={keyword.trim() ? '没有匹配的脚本' : '还没有创意脚本'}
            description={
              keyword.trim()
                ? '换个关键词，或切换「全部 / 我的」再看。'
                : '新建一条脚本，从拆解本挑对标、按段写稿。'
            }
            action={
              canWrite && !keyword.trim() ? (
                <Button size="sm" variant="primary" icon={<Plus size={13} />} onClick={openCreate}>
                  新建脚本
                </Button>
              ) : undefined
            }
          />
        ) : (
          <Panel>
            <ul>
              {items.map((item) => (
                <li key={item.id} className="border-b border-line-soft last:border-b-0">
                  <button
                    type="button"
                    onClick={() => navigate(`/teardown/scripts/${encodeURIComponent(item.id)}`)}
                    className="flex w-full items-center gap-3 px-3.5 py-3 text-left transition-colors hover:bg-panel-soft/50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/70"
                  >
                    <span className="min-w-0 flex-1">
                      <span className="line-clamp-1 block text-xs font-medium text-ink">
                        {item.title || '未命名脚本'}
                      </span>
                      <span className="mt-1 flex flex-wrap items-center gap-x-2 gap-y-0.5 text-meta text-ink-mute">
                        <span className="font-mono tabular-nums">
                          v{item.currentVersionNo ?? 0}
                        </span>
                        {item.frameworkCode && (
                          <span className="font-mono text-ink-soft">{item.frameworkCode}</span>
                        )}
                        {item.ownerName && <span>{item.ownerName}</span>}
                        <span>更新 {formatDateTime(item.updatedAt)}</span>
                      </span>
                    </span>
                    <Chip>草稿</Chip>
                  </button>
                </li>
              ))}
            </ul>
          </Panel>
        )}
        {totalPages > 1 && (
          <div className="mt-3">
            <Pager
              page={page}
              totalPages={totalPages}
              busy={q.isFetching}
              onChange={setPage}
            />
          </div>
        )}
      </div>

      <Modal open={newOpen} onClose={() => setNewOpen(false)} title="新建脚本" width={460}>
        <div className="flex flex-col gap-3 p-4.5">
          <FormField label="脚本标题" htmlFor="new-script-title" required error={titleError || undefined}>
            <TextInput
              id="new-script-title"
              value={title}
              onChange={(e) => {
                setTitle(e.target.value);
                if (titleError) setTitleError('');
              }}
              maxLength={160}
              placeholder="例如：通勤外套 · 按段脚本"
            />
          </FormField>
          <div className="flex justify-end gap-1.5">
            <Button size="sm" variant="ghost" onClick={() => setNewOpen(false)}>
              取消
            </Button>
            <Button
              size="sm"
              variant="primary"
              loading={create.isPending}
              onClick={() => void submitCreate()}
            >
              创建并开始写
            </Button>
          </div>
        </div>
      </Modal>
    </TeardownShell>
  );
}

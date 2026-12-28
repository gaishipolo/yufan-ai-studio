import { useEffect, useState } from 'react';
import type { TemplateCaseOut } from '@/shared/api/schema';
import { useTemplateCases } from '@app/entities/template-case/api/case.queries';
import { snapshotSlotCount } from '@app/entities/template-case/model/caseMeta';
import { Button, Chip, EmptyState, Modal, Notice, SearchInput } from '@/shared/ui';

/** 复用选择器的每页条数（服务端分页，避免案例多了以后只看得到前 100 条）。 */
const PAGE_SIZE = 50;

export interface CasePickerDialogProps {
  open: boolean;
  onClose: () => void;
  /** 选中一份案例：调用方把它打开成一份新草稿。 */
  onPick: (item: TemplateCaseOut) => void;
}

/**
 * 案例选择器（新建模板流程里的「从案例库复用」入口）。
 *
 * 只列**公共案例库**里已发布的案例：下架的与回收站里的别人本来就看不到，
 * 这里也不该出现（后端的 `library` 口径已经这么过滤了）。
 *
 * 选中之后带过去的是案例的**配置快照**：槽位、提示词、模型、容器名原样带入，
 * 模板 key 与名称换成新的 —— 复用者拿到的是一份能直接改的起点。
 */
export function CasePickerDialog({ open, onClose, onPick }: CasePickerDialogProps) {
  const [keyword, setKeyword] = useState('');
  const [page, setPage] = useState(1);
  const cases = useTemplateCases({ scope: 'library', keyword, pageSize: PAGE_SIZE, page });
  const items = cases.data?.items ?? [];
  const totalPages = Math.max(1, Math.ceil((cases.data?.total ?? 0) / PAGE_SIZE));
  const currentPage = Math.min(page, totalPages);

  /* 案例数变少（被下架/删除）后当前页可能越界：回到最后一页，避免停在空页。 */
  useEffect(() => {
    if (page > totalPages) setPage(totalPages);
  }, [page, totalPages]);

  return (
    <Modal open={open} onClose={onClose} title="从案例库复用" width={640}>
      <div className="flex flex-col gap-3 px-4.5 py-4">
        <p className="text-meta leading-[1.6] text-ink-mute">
          选中一份案例后会新建一份模板：案例里的槽位、提示词与模型会原样带过来，
          模板名称与 key 换成新的，你可以接着改。
        </p>

        <SearchInput
          value={keyword}
          aria-label="搜索案例"
          placeholder="搜索案例名称、描述或模板 key"
          onChange={event => {
            setKeyword(event.target.value);
            setPage(1);
          }}
        />

        {cases.isError ? (
          <Notice tone="error">
            {cases.error instanceof Error ? cases.error.message : '案例加载失败'}
          </Notice>
        ) : cases.isLoading ? (
          <p className="py-8 text-center text-xs text-ink-mute">正在读取…</p>
        ) : items.length === 0 ? (
          <EmptyState title="没有可复用的案例" />
        ) : (
          <div className="flex max-h-[46vh] flex-col gap-2 overflow-auto pr-1">
            {items.map(item => (
              <div
                key={item.id}
                className="flex items-start gap-3 rounded-xl border border-line-soft bg-panel px-3 py-2.5"
              >
                <div className="min-w-0 flex-1">
                  <div className="flex flex-wrap items-center gap-1.5">
                    <span className="truncate text-body font-medium text-ink">{item.name}</span>
                    {item.category && <Chip>{item.category}</Chip>}
                  </div>
                  {item.description && (
                    <p className="mt-0.5 line-clamp-2 text-meta leading-normal text-ink-soft">
                      {item.description}
                    </p>
                  )}
                  <p className="mt-1 flex flex-wrap items-center gap-1.5 text-micro text-ink-mute">
                    <span className="truncate">关联模板 {item.specName || item.specKey}</span>
                    <span className="text-line-strong">·</span>
                    <span className="tabular-nums">{snapshotSlotCount(item.config)} 个槽位</span>
                    <span className="text-line-strong">·</span>
                    <span className="truncate">{item.ownerName || '未知'}</span>
                  </p>
                </div>
                <Button size="sm" variant="primary" onClick={() => onPick(item)}>
                  复用
                </Button>
              </div>
            ))}
          </div>
        )}

        <div className="flex items-center gap-1.5 border-t border-line-soft pt-3">
          {totalPages > 1 && (
            <>
              <Button
                size="sm"
                variant="ghost"
                disabled={currentPage <= 1}
                onClick={() => setPage(Math.max(1, currentPage - 1))}
              >
                上一页
              </Button>
              <span className="text-micro tabular-nums text-ink-mute">
                第 {currentPage} / {totalPages} 页
              </span>
              <Button
                size="sm"
                variant="ghost"
                disabled={currentPage >= totalPages}
                onClick={() => setPage(Math.min(totalPages, currentPage + 1))}
              >
                下一页
              </Button>
            </>
          )}
          <Button size="sm" variant="ghost" className="ml-auto" onClick={onClose}>
            取消
          </Button>
        </div>
      </div>
    </Modal>
  );
}

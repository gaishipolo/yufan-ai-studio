import { useMemo, useState } from 'react';
import { Notice, Modal, TextInput } from '@/shared/ui';
import { useFeishuDepartments, useFeishuUsers } from '@/entities/user/api/user.queries';
import type { FeishuDepartment } from '@/entities/user/model/types';

/**
 * 飞书通讯录选人弹窗：左侧部门树（含「全部」）+ 右侧成员列表。
 * 搜索框按姓名 / 手机号 / 邮箱匹配；选中后回传 openId 与姓名，由用户表单随保存提交。
 */
export function FeishuUserPicker({
  open,
  onClose,
  onSelect,
}: {
  open: boolean;
  onClose: () => void;
  onSelect: (user: { openId: string; name: string }) => void;
}) {
  const [keyword, setKeyword] = useState('');
  const [departmentId, setDepartmentId] = useState<string | null>(null);

  const departments = useFeishuDepartments(open);
  const users = useFeishuUsers({ keyword, departmentId, enabled: open });
  const tree = useMemo(() => buildTree(departments.data?.items ?? []), [departments.data]);

  const error = departments.error ?? users.error;
  const errorMessage = error instanceof Error ? error.message : '飞书通讯录暂不可用';

  return (
    <Modal open={open} onClose={onClose} title="选择飞书账号" width={640}>
      <div className="space-y-3 px-4.5 py-4">
        <TextInput
          aria-label="搜索飞书通讯录"
          value={keyword}
          placeholder="搜索姓名 / 手机号 / 邮箱"
          onChange={(event) => setKeyword(event.target.value)}
        />
        {error ? (
          <Notice tone="error">{errorMessage}</Notice>
        ) : (
          <div className="flex gap-3">
            <aside
              className="w-40 shrink-0 overflow-y-auto rounded border border-line p-1"
              style={{ maxHeight: 300 }}
            >
              <DeptButton
                active={departmentId === null}
                depth={0}
                label="全部"
                onClick={() => setDepartmentId(null)}
              />
              {tree.map(({ dept, depth }) => (
                <DeptButton
                  key={dept.departmentId}
                  active={departmentId === dept.departmentId}
                  depth={depth}
                  label={dept.name || dept.departmentId}
                  onClick={() => setDepartmentId(dept.departmentId)}
                />
              ))}
            </aside>
            <div
              className="min-h-[120px] min-w-0 flex-1 overflow-y-auto"
              style={{ maxHeight: 300 }}
            >
              {users.isLoading ? (
                <p className="px-2 py-3 text-meta text-ink-soft">加载中…</p>
              ) : (users.data?.items ?? []).length === 0 ? (
                <p className="px-2 py-3 text-meta text-ink-soft">没有匹配的成员</p>
              ) : (
                <ul>
                  {(users.data?.items ?? []).map((item) => (
                    <li key={item.openId}>
                      <button
                        type="button"
                        className="flex w-full items-center justify-between gap-2 rounded px-2 py-1.5 text-left hover:bg-panel-soft"
                        onClick={() =>
                          onSelect({ openId: item.openId, name: item.name || item.openId })
                        }
                      >
                        <span className="truncate text-body">{item.name || item.openId}</span>
                        <span className="truncate text-meta text-ink-soft">
                          {item.email || item.mobile || ''}
                        </span>
                      </button>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          </div>
        )}
      </div>
    </Modal>
  );
}

function DeptButton({
  active,
  depth,
  label,
  onClick,
}: {
  active: boolean;
  depth: number;
  label: string;
  onClick: () => void;
}) {
  return (
    <button
      type="button"
      className={`block w-full truncate rounded px-2 py-1 text-left text-body ${
        active ? 'bg-primary-soft text-primary' : 'hover:bg-panel-soft'
      }`}
      style={{ paddingLeft: 8 + depth * 12 }}
      onClick={onClick}
    >
      {label}
    </button>
  );
}

/** 平铺部门 → 树（根部门 "0" 不渲染，它的子部门当顶层） */
function buildTree(items: FeishuDepartment[]): Array<{ dept: FeishuDepartment; depth: number }> {
  const children = new Map<string | null, FeishuDepartment[]>();
  for (const item of items) {
    if (item.departmentId === '0') continue;
    const parent = item.parentId && item.parentId !== '0' ? item.parentId : null;
    const list = children.get(parent) ?? [];
    list.push(item);
    children.set(parent, list);
  }
  const out: Array<{ dept: FeishuDepartment; depth: number }> = [];
  const walk = (parent: string | null, depth: number) => {
    for (const dept of children.get(parent) ?? []) {
      out.push({ dept, depth });
      walk(dept.departmentId, depth + 1);
    }
  };
  walk(null, 0);
  return out;
}

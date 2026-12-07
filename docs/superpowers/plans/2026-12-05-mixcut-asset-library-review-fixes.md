# 剪辑素材库评审修复 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 修掉 2026-12-05 评审中会改错数据、让流程走死或明显伤体验的问题，并把修复拆成可并行的四条工作线。

**Architecture:** 后端状态机与素材服务一条线；`AssetsPage` 的状态/交互一条线；混剪独立 UI 组件一条线；查询失效与死代码清理一条线。四条线文件不重叠，可在独立 worktree 并行，最后按 A → C → D → B 合并并跑联合验证。

**Tech Stack:** FastAPI + Pydantic v2 + SQLAlchemy async + pytest；React 18 + TypeScript + TanStack Query + Vitest + Testing Library + Playwright。

**Spec:** 本文件 §0「评审结论与范围」就是本轮 spec；评审截图在 `.scratch/browser-e2e/run/review-*.png`。

## Global Constraints

- 不推送远端；所有提交留在本地。
- 不做生产迁移、不改权限/元数据口径、不改多实例部署策略；这三类见 §4「需产品决策」。
- 后端只跑受影响测试文件，不跑全量；前端只跑受影响测试文件 + typecheck/lint。
- 新建引用类测试必须清理自己造的数据，避免污染绝对值计数用例。
- 本轮不改 API 形状，不需要重新生成 `API.md` / `openapi.json` / `schema.ts`。
- 四个并行 lane 各自建 worktree，互不提交对方文件；集成阶段由主代理合并并跑联合门禁。
- 每个任务先写失败测试，再写最小实现，测试通过后提交。

---

## 0. 评审结论与范围

### 本轮修（P0/P1）

| # | 问题 | 级别 | 任务 |
|---|---|---|---|
| 1 | 目录“移动到…”默认根目录且复用旧目标 | 高 | C1 |
| 2 | 分页越界到只剩 1 页时 Pager 被卸载，页面成死路 | 高 | B1 |
| 3 | 翻页占位数据仍可全选/批量，可能删不可见素材 | 高 | B1 |
| 4 | AI 分类重复投递时提前收口 completed | 高 | A1 |
| 5 | 无变化保存也 +classification_version，作废付费建议 | 高 | A2 |
| 6 | 标签筛选 0 计数不降级、空标签铺满多行 | 中 | C4 |
| 7 | 页头“2 条素材”与产品总数 14 冲突；未归档高亮根目录 | 中 | B4、C2 |
| 8 | 420px 页头操作溢出 83px；窄屏密度失控 | 中 | B4 |
| 9 | 批量栏过载，禁用原因用危险色条 | 中 | B4 |
| 10 | 卡片选中态只靠小复选框；Esc 不清选择 | 中 | B5 |
| 11 | 目录管理数字排序逐键 PATCH | 中 | C3 |
| 12 | 复制目录可进自己子树 | 中 | B3、A3 |
| 13 | 移出失败静默；单删后选择残留 | 中 | B2 |
| 14 | bulk 对缺失 id 静默 200，错误码不一致 | 中 | A3 |
| 15 | 写操作全量 invalidate 打断分类轮询 | 低 | D1 |

### 需产品决策（本轮不写代码）

1. **复制目录权限**：当前要求 `taxonomy:manage`，能管素材的人反而 403。归 `asset:manage`、`taxonomy:manage`，还是二者之一？
2. **引用元数据可见性**：列表/详情未按原片可读性过滤。引用元数据是否全站共享？
3. **分类多实例运维**：启动恢复是否限 leader；queued 15 分钟宽限是否符合真实排队时长。

### 明确延后

- `FolderMoveModal` 全键盘/读屏优化、卡片 roving tabindex（本轮只做选中态 + Esc）。
- 入库失败提示（页面测试把入库弹窗整体替换，需补真实桥接后单独做）。
- 管理弹窗 loading/error 分支、产品墙 5 张特殊卡排布、详情补充位置字段。
- 分类队列宽限与多实例恢复。

---

## 1. 并行执行图

| Lane | 分支 | 独占文件 | 任务 | 可并行 |
|---|---|---|---|---|
| A 后端 | `fix/mixcut-backend-review` | `api/src/modules/mixcut/{classification_worker,service}.py`、`api/tests/test_mixcut_*.py` | A1–A3 | 是 |
| B 资产页 | `fix/mixcut-assets-page` | `studio/src/pages/mixcut/AssetsPage.tsx`、`AssetsPage*.test.tsx` | B1–B5 | 是 |
| C 组件 | `fix/mixcut-asset-components` | `studio/src/features/mixcut/ui/{FolderMoveModal,FolderTreePanel,FolderManagerModal,MixcutTagBar}.tsx` 及测试 | C1–C4 | 是 |
| D 查询/清理 | `fix/mixcut-data-cleanup` | `studio/src/entities/mixcut/api/mixcut.queries.ts` 及测试、两个未用组件 | D1–D2 | 是 |

**文件冲突检查：** 四条 lane 没有共同文件。B 依赖 C 的组件行为时只依赖现有 props，不改 C 的文件；C 不改 `AssetsPage`。

**合并顺序：** A → C → D → B，最后跑 §3 联合门禁。若 B 的测试依赖 D 的查询行为，以 D 合并后的结果为准重跑 B。

---

## 2. 任务

### Lane A：后端

#### Task A1: 分类任务收尾前确认没有在途建议

**Files:**
- Modify: `api/src/modules/mixcut/classification_worker.py:325`
- Test: `api/tests/test_mixcut_classification_worker.py`

**Interfaces:**
- Consumes: `_has_active_suggestion(session, task_id) -> bool`、`refresh_task_counts(session, task_id)`
- Produces: `classify_task` 在仍有 `pending/running` 时不写 `COMPLETED`

- [ ] **Step 1: 写失败测试**

在 `test_a_fresh_running_item_from_another_executor_is_left_alone` 后新增：

```python
def test_running_item_from_another_executor_keeps_task_running(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """另一个执行者还在跑一条时，本执行者跑完 pending 也不能把任务收口。"""
    headers, owner_id = _admin(client)
    _install_provider(monkeypatch)
    _save_settings(client, headers)
    first = _video_reference(client, headers, owner_id)
    second = _video_reference(client, headers, owner_id)
    task_id = _create(client, headers, [first, second])["id"]
    _set_task_status(task_id, "running")
    _set_suggestion(task_id, 0, "running")
    model = _install_model(monkeypatch, FakeModel([_answer("", [])]))

    _run_task(task_id)

    task = _task(client, headers, task_id)
    assert task["status"] == "running"
    assert task["suggestions"][0]["status"] == "running"
    assert task["suggestions"][1]["status"] == "succeeded"
    assert len(model.calls) == 1
```

- [ ] **Step 2: 跑测试确认失败**

Run: `cd api && PYTHONPATH=src python -m pytest tests/test_mixcut_classification_worker.py::test_running_item_from_another_executor_keeps_task_running -q`
Expected: FAIL，`task["status"]` 为 `completed`。

- [ ] **Step 3: 最小实现**

在 `_run_task` 最后的 `_finalize(COMPLETED)` 前加：

```python
    if await _has_active_suggestion(session, task_id):
        # 另一个执行者还在跑：计数照刷，但终态留给最后一个收尾的人。
        await refresh_task_counts(session, task_id)
        await session.commit()
        return
    await _finalize(session, task_id, desired_status=str(ClassifyTaskStatus.COMPLETED))
```

- [ ] **Step 4: 跑测试确认通过**

Run: `cd api && PYTHONPATH=src python -m pytest tests/test_mixcut_classification_worker.py -q`
Expected: 全绿。

- [ ] **Step 5: 提交**

```bash
git add api/src/modules/mixcut/classification_worker.py api/tests/test_mixcut_classification_worker.py
git commit -m "fix(mixcut): 分类任务收尾前确认没有在途建议"
```

---

#### Task A2: 无变化的分类保存不递增版本

**Files:**
- Modify: `api/src/modules/mixcut/service.py:557-585`、`api/src/modules/mixcut/service.py:958-1010`
- Test: `api/tests/test_mixcut_classification_tasks.py`

**Interfaces:**
- `classification_version` 只在类别或标签集合真实变化时 +1。

- [ ] **Step 1: 写失败测试**

在 `test_classification_version_bumps_on_classification_writes` 后新增：

```python
def test_same_category_and_tags_do_not_bump_classification_version(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    import uuid

    headers, owner_id = _admin(client)
    _install_provider(monkeypatch)
    _save_settings(client, headers)
    reference_id = _video_reference(client, headers, owner_id)

    changed = client.patch(
        f"{API}/mixcut/assets/{reference_id}",
        json={"categoryId": "cat_front"},
        headers=headers,
    )
    assert changed.status_code == 200, changed.text
    assert _asset_row(reference_id)["classification_version"] == 1

    same = client.patch(
        f"{API}/mixcut/assets/{reference_id}",
        json={"categoryId": "cat_front"},
        headers=headers,
    )
    assert same.status_code == 200, same.text
    assert _asset_row(reference_id)["classification_version"] == 1

    bulk = client.post(
        f"{API}/mixcut/assets/bulk",
        json={"assetIds": [reference_id], "action": "setCategory", "categoryId": "cat_front"},
        headers=headers,
    )
    assert bulk.status_code == 200, bulk.text
    assert _asset_row(reference_id)["classification_version"] == 1
```

- [ ] **Step 2: 跑测试确认失败**

Run: `cd api && PYTHONPATH=src python -m pytest tests/test_mixcut_classification_tasks.py::test_same_category_and_tags_do_not_bump_classification_version -q`
Expected: FAIL，版本变成 2/3。

- [ ] **Step 3: 最小实现**

`update_asset` 改为只在真实变化时置 `touched`：

```python
        if category_id is not None:
            await self._require_category(category_id)
            if category_id != row.category_id:
                # 只有换类别才清旧标签。
                await self.session.execute(
                    delete(MixcutAssetTag).where(MixcutAssetTag.mixcut_asset_id == row.id)
                )
                row.category_id = category_id
                touched = True
        if tag_ids is not None:
            await self._require_tags(row.category_id, tag_ids)
            current = set(
                await self.session.scalars(
                    select(MixcutAssetTag.tag_id).where(
                        MixcutAssetTag.mixcut_asset_id == row.id
                    )
                )
            )
            desired = set(tag_ids)
            if current != desired:
                await self.session.execute(
                    delete(MixcutAssetTag).where(MixcutAssetTag.mixcut_asset_id == row.id)
                )
                for tag_id in dict.fromkeys(tag_ids):
                    self.session.add(MixcutAssetTag(mixcut_asset_id=row.id, tag_id=tag_id))
                touched = True
```

`bulk setCategory` 只在 `category_id != category_of[id]` 时把该 id 放进需要 +1 的集合；`addTags` / `removeTags` 只对实际新增/删除的关联计数。保留现有计数刷新。

- [ ] **Step 4: 跑测试确认通过**

Run: `cd api && PYTHONPATH=src python -m pytest tests/test_mixcut_classification_tasks.py tests/test_mixcut_classification_apply.py -q`
Expected: 全绿；应用过期判断仍工作。

- [ ] **Step 5: 提交**

```bash
git add api/src/modules/mixcut/service.py api/tests/test_mixcut_classification_tasks.py
git commit -m "fix(mixcut): 分类无变化不递增版本"
```

---

#### Task A3: bulk 缺失引用报错 + 复制目录禁止成环

**Files:**
- Modify: `api/src/modules/mixcut/service.py:930-1030`、`api/src/modules/mixcut/service.py:674-705`、`api/src/modules/mixcut/errors.py`
- Test: `api/tests/test_mixcut_assets.py`

**Interfaces:**
- bulk 传不存在的引用 → 404，`details.assetIds` 带缺失 id；
- bulk `setCategory` 空类别 → 422；
- 复制目录到自身/子树 → 422，消息 `不能把目录移到自己的子目录`。

- [ ] **Step 1: 写失败测试**

```python
def test_mixcut_bulk_rejects_missing_reference(client: TestClient) -> None:
    headers = admin_headers(client)
    response = client.post(
        f"{API}/mixcut/assets/bulk",
        json={"assetIds": ["missing-ref"], "action": "remove"},
        headers=headers,
    )
    assert response.status_code == 404, response.text
    assert "missing-ref" in response.text


def test_mixcut_bulk_set_category_without_category_is_422(client: TestClient) -> None:
    import uuid

    headers = admin_headers(client)
    original = upload_image(
        client, API, headers, name=f"bulk-empty-{uuid.uuid4().hex[:8]}.png", color="orange"
    )
    reference_id = _add_reference(client, headers, original["id"], category_id="cat_front")["id"]
    response = client.post(
        f"{API}/mixcut/assets/bulk",
        json={"assetIds": [reference_id], "action": "setCategory", "categoryId": ""},
        headers=headers,
    )
    assert response.status_code == 422, response.text


def test_copy_folder_into_own_subtree_is_rejected(client: TestClient) -> None:
    import uuid

    headers = admin_headers(client)
    product_id = _create_product(client, headers, f"复制成环-{uuid.uuid4().hex[:8]}")
    root = _create_folder(client, headers, product_id, "根")
    child_response = client.post(
        f"{API}/mixcut/folders",
        json={"productId": product_id, "parentId": root, "name": "子"},
        headers=headers,
    )
    assert child_response.status_code == 201, child_response.text
    child = child_response.json()["data"]["id"]

    response = client.post(
        f"{API}/mixcut/folders/{root}/copy",
        json={"productId": product_id, "parentId": child},
        headers=headers,
    )
    assert response.status_code == 422, response.text
```

- [ ] **Step 2: 跑测试确认失败**

Run: `cd api && PYTHONPATH=src python -m pytest tests/test_mixcut_assets.py -k "bulk_rejects_missing or without_category or own_subtree" -q`
Expected: 404/422 断言失败。

- [ ] **Step 3: 最小实现**

- bulk 入口用 `await self._require_references(ids)` 取行，再基于返回行计算 targets。
- `errors.py` 新增：

```python
class MixcutCategoryRequired(AppError):
    code = errors.code(422, 6)
    message = "请选择素材类别"
    http_status = 422
```

- `setCategory` 的 `if not category_id: raise MixcutCategoryRequired()`。
- `copy_folder` 在算完 `depths` 后复用 `_move_folder` 的祖先链检查：

```python
        cursor: str | None = parent_id
        while cursor:
            if cursor == source.id:
                raise MixcutFolderMoveInvalid(details={"reason": "不能复制到自己的子目录"})
            cursor = await self.session.scalar(
                select(MixcutFolder.parent_id).where(MixcutFolder.id == cursor)
            )
```

- [ ] **Step 4: 跑测试确认通过**

Run: `cd api && PYTHONPATH=src python -m pytest tests/test_mixcut_assets.py -q`
Expected: 全绿。

- [ ] **Step 5: 提交**

```bash
git add api/src/modules/mixcut/service.py api/src/modules/mixcut/errors.py api/tests/test_mixcut_assets.py
git commit -m "fix(mixcut): 批量缺失引用报错，复制目录禁止成环"
```

---

### Lane B：AssetsPage

#### Task B1: 分页越界回收 + 占位数据禁选

**Files:**
- Modify: `studio/src/pages/mixcut/AssetsPage.tsx:184-250, 515-527, 1455-1462`
- Test: `studio/src/pages/mixcut/AssetsPage.layout.test.tsx`

**Interfaces:**
- `list.isPlaceholderData === true` 时：全选按钮、卡片复选框、批量入口禁用。
- 总页数缩到当前页以下时，URL `page` 自动回到最后一页。

- [ ] **Step 1: 写失败测试**

```tsx
it('页码超过总页数时自动回到最后一页，不留空列表', async () => {
  listMock.mockReturnValue({
    data: { items: [], total: 24, page: 2, pageSize: 24 },
    isLoading: false,
    isFetching: false,
    error: null,
  });
  renderPage('/mixcut/assets?view=all&page=2');
  await waitFor(() => expect(lastListParams()).toMatchObject({ page: 1 }));
});

it('翻页占位数据期间不能全选或勾选旧页素材', async () => {
  listMock.mockReturnValue({
    data: { items: [REFERENCE], total: 30, page: 1, pageSize: 24 },
    isLoading: false,
    isFetching: true,
    isPlaceholderData: true,
    error: null,
  });
  renderPage('/mixcut/assets?view=all&page=2');
  expect(screen.getByRole('button', { name: '全选本页' })).toBeDisabled();
  expect(screen.getByRole('checkbox', { name: '选择 前段素材.png' })).toBeDisabled();
});
```

- [ ] **Step 2: 跑测试确认失败**

Run: `cd studio && npx vitest run src/pages/mixcut/AssetsPage.layout.test.tsx -t "页码超过|占位数据"`
Expected: 两条均失败。

- [ ] **Step 3: 最小实现**

```ts
const listPlaceholder = list.isPlaceholderData === true;
useEffect(() => {
  if (!showsGrid || total <= 0 || page <= totalPages) return;
  const next = new URLSearchParams(params);
  next.set('page', String(totalPages));
  resetSelection();
  setParams(next, { replace: true });
}, [page, totalPages, total, showsGrid, params, setParams]);
```

全选按钮加 `disabled={listPlaceholder}`；卡片复选框加 `disabled={listPlaceholder}`；批量栏渲染条件加 `&& !listPlaceholder`。

- [ ] **Step 4: 跑测试确认通过**

Run: `cd studio && npx vitest run src/pages/mixcut/AssetsPage.layout.test.tsx src/pages/mixcut/AssetsPage.test.tsx`
Expected: 全绿。

- [ ] **Step 5: 提交**

```bash
git add studio/src/pages/mixcut/AssetsPage.tsx studio/src/pages/mixcut/AssetsPage.layout.test.tsx
git commit -m "fix(mixcut): 分页越界回收与占位数据禁选"
```

---

#### Task B2: 单条移出失败提示与选择清理

**Files:**
- Modify: `studio/src/pages/mixcut/AssetsPage.tsx:1815-1820`
- Test: `studio/src/pages/mixcut/AssetsPage.layout.test.tsx`

> 入库失败提示本轮不做：现有入库弹窗在页面测试里被整体替换，新增真实弹窗桥接成本高于收益；先修更容易误操作的“移出失败静默 + 选择残留”。

- [ ] **Step 1: 写失败测试**

在 setup 中把 `useRemoveMixcutAsset` 暴露成 `removeMock`，然后：

```tsx
it('单条移出成功后从选择集移除，避免已选条数虚高', async () => {
  removeMock.mockImplementation((_id, options) => options.onSuccess());
  renderPage('/mixcut/assets?view=product&product=prod_1&folder=f_root');
  await user.click(screen.getByRole('checkbox', { name: '选择 前段素材.png' }));
  fireEvent.click(screen.getByRole('button', { name: '移出 前段素材.png' }));
  fireEvent.click(screen.getByRole('button', { name: '移出' }));
  expect(screen.queryByText(/已选 1 条/)).not.toBeInTheDocument();
});

it('单条移出失败时给出接口错误，不静默关弹窗', async () => {
  removeMock.mockImplementation((_id, options) => options.onError(new Error('素材已失效')));
  renderPage('/mixcut/assets?view=product&product=prod_1&folder=f_root');
  fireEvent.click(screen.getByRole('button', { name: '移出 前段素材.png' }));
  fireEvent.click(screen.getByRole('button', { name: '移出' }));
  expect(toastMock).toHaveBeenCalledWith('素材已失效');
});
```

- [ ] **Step 2: 跑测试确认失败**

Run: `cd studio && npx vitest run src/pages/mixcut/AssetsPage.layout.test.tsx -t "单条移出"`
Expected: 失败。

- [ ] **Step 3: 最小实现**

```ts
remove.mutate(confirmRemove, {
  onSuccess: () => {
    setSelected((current) => {
      const next = new Set(current);
      next.delete(confirmRemove);
      return next;
    });
    toast('已移出剪辑素材库');
  },
  onError: (error) => toast(error instanceof Error ? error.message : '移出失败'),
  onSettled: () => setConfirmRemove(null),
});
```

- [ ] **Step 4: 跑测试确认通过**

Run: `cd studio && npx vitest run src/pages/mixcut/AssetsPage.layout.test.tsx src/pages/mixcut/AssetsPage.test.tsx`
Expected: 全绿。

- [ ] **Step 5: 提交**

```bash
git add studio/src/pages/mixcut/AssetsPage.tsx studio/src/pages/mixcut/AssetsPage.layout.test.tsx
git commit -m "fix(mixcut): 移出失败提示与单删清理选择"
```

---

#### Task B3: 复制目录复用落点校验

**Files:**
- Modify: `studio/src/pages/mixcut/AssetsPage.tsx:610-650`
- Test: `studio/src/pages/mixcut/AssetsPage.explorer.test.tsx`

- [ ] **Step 1: 写失败测试**

```tsx
it('复制目录到自己的子目录被拒绝，不发复制请求', async () => {
  const user = userEvent.setup();
  renderExplorer();

  fireEvent.contextMenu(treeItem('根目录'));
  let menu = await screen.findByRole('menu');
  await user.click(within(menu).getByRole('menuitem', { name: /复制此目录/ }));

  fireEvent.contextMenu(treeItem('子目录'));
  menu = await screen.findByRole('menu');
  await user.click(within(menu).getByRole('menuitem', { name: /粘贴到「子目录」/ }));

  expect(copyFolderMock).not.toHaveBeenCalled();
  expect(toastMock).toHaveBeenCalledWith('不能把目录移到自己的子目录');
});
```

- [ ] **Step 2: 跑测试确认失败**

Run: `cd studio && npx vitest run src/pages/mixcut/AssetsPage.explorer.test.tsx -t "复制目录到自己的子目录"`
Expected: 失败，`copyFolderMock` 被调用。

- [ ] **Step 3: 最小实现**

把现有 `canDropFolderInto` 判定移到 move/copy 分支之前（剪切分支已有，复制分支复用同一 `decision`）：

```ts
const decision = canDropFolderInto(
  folderRows.map((row) => row.folder),
  folder.id,
  targetFolderId,
);
if (!decision.ok) {
  toast(decision.reason ?? '不能放到该位置');
  return;
}
```

- [ ] **Step 4: 跑测试确认通过**

Run: `cd studio && npx vitest run src/pages/mixcut/AssetsPage.explorer.test.tsx`
Expected: 全绿。

- [ ] **Step 5: 提交**

```bash
git add studio/src/pages/mixcut/AssetsPage.tsx studio/src/pages/mixcut/AssetsPage.explorer.test.tsx
git commit -m "fix(mixcut): 复制目录复用落点校验"
```

---

#### Task B4: 页头范围计数、窄屏操作换行、批量栏降噪

**Files:**
- Modify: `studio/src/pages/mixcut/AssetsPage.tsx:1132-1165, 1519-1545`
- Test: `studio/src/pages/mixcut/AssetsPage.layout.test.tsx`

- [ ] **Step 1: 写失败测试**

```tsx
it('产品内页头同时说明当前层与产品总数', () => {
  renderPage('/mixcut/assets?view=product&product=prod_1');
  expect(screen.getByText('当前层 1 条 · 产品共 3 条')).toBeInTheDocument();
});

it('批量禁用原因使用中性提示，不再伪装成错误', async () => {
  const user = userEvent.setup();
  renderPage('/mixcut/assets?view=all');
  await user.click(screen.getByRole('checkbox', { name: '选择 前段素材.png' }));
  const reason = screen.getByText('只能对全部未分类的素材发起 AI 分类');
  expect(reason).toHaveClass('bg-panel-soft');
  expect(reason).not.toHaveClass('text-danger-deep');
});
```

- [ ] **Step 2: 跑测试确认失败**

Run: `cd studio && npx vitest run src/pages/mixcut/AssetsPage.layout.test.tsx -t "当前层|中性提示"`
Expected: 失败。

- [ ] **Step 3: 最小实现**

- 页头副标题：

```tsx
const productTotal = products.data?.find((item) => item.id === productId)?.assetCount;
const subtitle = inProduct && productTotal != null
  ? `当前层 ${total} 条 · 产品共 ${productTotal} 条`
  : list.isLoading ? '正在读取素材…' : `${total} 条素材`;
```

- 页头 actions 容器改 `flex flex-wrap justify-end gap-1.5`。
- 批量栏禁用原因类名改为 `border-line bg-panel-soft text-ink-soft`，保留 `absolute` / `truncate`。
- 把“整理目录：……”长说明从栏内移到“整理目录”帮助按钮的 `title`，或改 `hidden 2xl:inline`；删除栏内长文本。
- “取消选择”移到“已选 N 条”旁，危险操作“移出剪辑库”与普通操作之间加分隔。

- [ ] **Step 4: 跑测试确认通过**

Run: `cd studio && npx vitest run src/pages/mixcut/AssetsPage.layout.test.tsx`
Expected: 全绿。

- [ ] **Step 5: 提交**

```bash
git add studio/src/pages/mixcut/AssetsPage.tsx studio/src/pages/mixcut/AssetsPage.layout.test.tsx
git commit -m "fix(mixcut): 页头范围计数、窄屏操作换行与批量栏降噪"
```

---

#### Task B5: 卡片选中态 + Esc 清除选择

**Files:**
- Modify: `studio/src/pages/mixcut/AssetsPage.tsx:991-1000, 850-916`
- Test: `studio/src/pages/mixcut/AssetsPage.layout.test.tsx`

- [ ] **Step 1: 写失败测试**

```tsx
it('选中的素材卡有可见 ring，Esc 可取消选择', async () => {
  const user = userEvent.setup();
  renderPage('/mixcut/assets?view=product&product=prod_1&folder=f_root');
  const article = screen.getByRole('button', { name: '打开 前段素材.png' }).closest('article');
  await user.click(screen.getByRole('checkbox', { name: '选择 前段素材.png' }));
  expect(article).toHaveClass('ring-2');
  await user.keyboard('{Escape}');
  expect(screen.queryByText(/已选 1 条/)).not.toBeInTheDocument();
});
```

- [ ] **Step 2: 跑测试确认失败**

Run: `cd studio && npx vitest run src/pages/mixcut/AssetsPage.layout.test.tsx -t "可见 ring"`
Expected: 失败。

- [ ] **Step 3: 最小实现**

- `renderCard` 计算 `const isSelected = selected.has(asset.id);`，article 类名追加 `isSelected && 'border-primary ring-2 ring-primary/60'`。
- 全局键盘 effect 加：

```ts
if (e.key === 'Escape' && selected.size > 0) {
  resetSelection();
  return;
}
```

- [ ] **Step 4: 跑测试确认通过**

Run: `cd studio && npx vitest run src/pages/mixcut/AssetsPage.layout.test.tsx`
Expected: 全绿。

- [ ] **Step 5: 提交**

```bash
git add studio/src/pages/mixcut/AssetsPage.tsx studio/src/pages/mixcut/AssetsPage.layout.test.tsx
git commit -m "fix(mixcut): 素材卡选中态与 Esc 清除选择"
```

---

### Lane C：独立组件

#### Task C1: 目录移动默认当前父级并随打开重置

**Files:**
- Modify: `studio/src/features/mixcut/ui/FolderMoveModal.tsx:21-30`
- Test: `studio/src/features/mixcut/ui/FolderMoveModal.test.tsx`（新建）

- [ ] **Step 1: 写失败测试**

```tsx
import { render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import type { MixcutFolderOut } from '@/shared/api/schema';
import { FolderMoveModal } from './FolderMoveModal';

const FOLDERS: MixcutFolderOut[] = [
  { id: 'f_root', productId: 'p1', parentId: '', name: '根', sortOrder: 1, assetCount: 0 },
  { id: 'f_child', productId: 'p1', parentId: 'f_root', name: '子', sortOrder: 1, assetCount: 0 },
];

it('默认选中当前父级，根目录不是可误点的默认目标', () => {
  render(
    <FolderMoveModal folder={FOLDERS[1]} folders={FOLDERS} onClose={vi.fn()} onMove={vi.fn()} />,
  );
  expect(screen.getByRole('button', { name: '根' })).toHaveAttribute('aria-pressed', 'true');
  expect(screen.getByRole('button', { name: /产品根目录/ })).toHaveAttribute(
    'aria-pressed',
    'false',
  );
  expect(screen.getByRole('button', { name: '移动到此处' })).toBeDisabled();
});

it('换一个目录打开时重置目标，不沿用上一轮选择', () => {
  const { rerender } = render(
    <FolderMoveModal folder={FOLDERS[1]} folders={FOLDERS} onClose={vi.fn()} onMove={vi.fn()} />,
  );
  rerender(
    <FolderMoveModal folder={{ ...FOLDERS[1], id: 'f_other', parentId: '' }} folders={FOLDERS} onClose={vi.fn()} onMove={vi.fn()} />,
  );
  expect(screen.getByRole('button', { name: /产品根目录/ })).toHaveAttribute('aria-pressed', 'true');
});
```

- [ ] **Step 2: 跑测试确认失败**

Run: `cd studio && npx vitest run src/features/mixcut/ui/FolderMoveModal.test.tsx`
Expected: 失败。

- [ ] **Step 3: 最小实现**

```tsx
const [targetId, setTargetId] = useState(folder?.parentId ?? '');
useEffect(() => {
  setTargetId(folder?.parentId ?? '');
}, [folder?.id, folder?.parentId]);
```

- [ ] **Step 4: 跑测试确认通过**

Run: `cd studio && npx vitest run src/features/mixcut/ui/FolderMoveModal.test.tsx`
Expected: 全绿。

- [ ] **Step 5: 提交**

```bash
git add studio/src/features/mixcut/ui/FolderMoveModal.tsx studio/src/features/mixcut/ui/FolderMoveModal.test.tsx
git commit -m "fix(mixcut): 目录移动默认当前父级并随打开重置"
```

---

#### Task C2: 未归档不再高亮产品根目录

**Files:**
- Modify: `studio/src/features/mixcut/ui/FolderTreePanel.tsx:221`
- Test: `studio/src/features/mixcut/ui/FolderTreePanel.test.tsx`（新建）

- [ ] **Step 1: 写失败测试**

```tsx
it('未归档筛选不借用产品根目录的选中态', () => {
  render(
    <FolderTreePanel
      folders={[]}
      rootLabel="春装"
      value="unfiled"
      onChange={vi.fn()}
      canManage={false}
      onManage={vi.fn()}
    />,
  );
  expect(screen.getByRole('button', { name: '春装' })).toHaveAttribute('aria-pressed', 'false');
});
```

- [ ] **Step 2: 跑测试确认失败**

Run: `cd studio && npx vitest run src/features/mixcut/ui/FolderTreePanel.test.tsx`
Expected: 失败。

- [ ] **Step 3: 最小实现**

`selected={value === ''}`，删除 `|| value === UNFILED`。

- [ ] **Step 4: 跑测试确认通过**

Run: `cd studio && npx vitest run src/features/mixcut/ui/FolderTreePanel.test.tsx`
Expected: 全绿。

- [ ] **Step 5: 提交**

```bash
git add studio/src/features/mixcut/ui/FolderTreePanel.tsx studio/src/features/mixcut/ui/FolderTreePanel.test.tsx
git commit -m "fix(mixcut): 未归档不再高亮产品根目录"
```

---

#### Task C3: 目录排序改为失焦/回车提交

**Files:**
- Modify: `studio/src/features/mixcut/ui/FolderManagerModal.tsx:150-164`
- Test: `studio/src/features/mixcut/ui/FolderManagerModal.test.tsx`

- [ ] **Step 1: 写失败测试**

在 hoisted mock 中加入 `updateMutate`，新增：

```tsx
it('排序输入不在每次按键就发请求，失焦后只提交一次', async () => {
  const user = userEvent.setup();
  render(<FolderManagerModal open productId="prod_1" folders={FOLDERS} onClose={vi.fn()} />);

  const input = screen.getByRole('spinbutton', { name: '外套 排序' });
  await user.clear(input);
  await user.type(input, '12');
  expect(updateMutate).not.toHaveBeenCalled();

  await user.tab();
  expect(updateMutate).toHaveBeenCalledTimes(1);
  expect(updateMutate).toHaveBeenCalledWith(
    { id: 'f_root', body: { sortOrder: 12 } },
    expect.anything(),
  );
});
```

- [ ] **Step 2: 跑测试确认失败**

Run: `cd studio && npx vitest run src/features/mixcut/ui/FolderManagerModal.test.tsx`
Expected: 失败，每次键入都调用。

- [ ] **Step 3: 最小实现**

把受控 `value + onChange` 改成非受控行内草稿：

```tsx
<TextInput
  type="number"
  aria-label={`${folder.name} 排序`}
  defaultValue={folder.sortOrder ?? 0}
  onBlur={(event) => commitSort(folder, event.target.value)}
  onKeyDown={(event) => {
    if (event.key === 'Enter') event.currentTarget.blur();
    if (event.key === 'Escape') event.currentTarget.value = String(folder.sortOrder ?? 0);
  }}
  className="h-7 w-14 px-1 text-center text-meta"
/>
```

`commitSort` 只在实际值变化时 `mutate`。

- [ ] **Step 4: 跑测试确认通过**

Run: `cd studio && npx vitest run src/features/mixcut/ui/FolderManagerModal.test.tsx`
Expected: 全绿。

- [ ] **Step 5: 提交**

```bash
git add studio/src/features/mixcut/ui/FolderManagerModal.tsx studio/src/features/mixcut/ui/FolderManagerModal.test.tsx
git commit -m "fix(mixcut): 目录排序改为失焦提交"
```

---

#### Task C4: 标签筛选弱化零计数并折叠空标签

**Files:**
- Modify: `studio/src/features/mixcut/ui/MixcutTagBar.tsx:27-38, 80-195`
- Test: `studio/src/features/mixcut/ui/MixcutTagBar.test.tsx`（新建）

- [ ] **Step 1: 写失败测试**

```tsx
const TAGS = [
  { id: 't1', categoryId: 'c1', name: '有素材', sortOrder: 1, assetCount: 2 },
  { id: 't2', categoryId: 'c1', name: '空标签', sortOrder: 2, assetCount: 0 },
];

it('零计数标签默认收起，展开后弱化显示', async () => {
  const user = userEvent.setup();
  render(
    <MixcutTagBar
      categories={[{ id: 'c1', name: '类别', sortOrder: 1, assetCount: 2 }]}
      tags={TAGS}
      categoryId="all"
      unclassifiedId="unclassified"
      selectedTagId={null}
      unclassifiedCount={0}
      scopeCategoryTotal={2}
      onCategoryChange={vi.fn()}
      onTagChange={vi.fn()}
    />,
  );
  expect(screen.queryByRole('button', { name: /空标签/ })).not.toBeInTheDocument();
  await user.click(screen.getByRole('button', { name: /显示 1 个 0 条标签/ }));
  expect(screen.getByRole('button', { name: /空标签/ })).toHaveClass('opacity-60');
});

it('有筛选时给出清除入口', async () => {
  const user = userEvent.setup();
  const onCategoryChange = vi.fn();
  const onTagChange = vi.fn();
  render(
    <MixcutTagBar
      categories={[{ id: 'c1', name: '类别', sortOrder: 1, assetCount: 2 }]}
      tags={TAGS}
      categoryId="c1"
      unclassifiedId="unclassified"
      selectedTagId="t1"
      unclassifiedCount={0}
      scopeCategoryTotal={2}
      onCategoryChange={onCategoryChange}
      onTagChange={onTagChange}
    />,
  );
  await user.click(screen.getByRole('button', { name: '清除筛选' }));
  expect(onTagChange).toHaveBeenCalledWith(null);
  expect(onCategoryChange).toHaveBeenCalledWith('');
});
```

- [ ] **Step 2: 跑测试确认失败**

Run: `cd studio && npx vitest run src/features/mixcut/ui/MixcutTagBar.test.tsx`
Expected: 失败。

- [ ] **Step 3: 最小实现**

- `CountBadge` / 胶囊：`count === 0 && !active && 'opacity-60'`。
- `showZeroTags` state；可见标签 = `assetCount > 0 || active || showZeroTags`。
- 若隐藏了零计数标签，渲染 `显示 N 个 0 条标签` / `收起 0 条标签` 按钮。
- 类别同理只弱化，不隐藏。
- `categoryId !== 'all' || selectedTagId` 时渲染“清除筛选”，点击依次 `onTagChange(null)`、`onCategoryChange('')`。

- [ ] **Step 4: 跑测试确认通过**

Run: `cd studio && npx vitest run src/features/mixcut/ui/MixcutTagBar.test.tsx`
Expected: 全绿。

- [ ] **Step 5: 提交**

```bash
git add studio/src/features/mixcut/ui/MixcutTagBar.tsx studio/src/features/mixcut/ui/MixcutTagBar.test.tsx
git commit -m "fix(mixcut): 标签筛选弱化零计数并折叠空标签"
```

---

### Lane D：查询/清理

#### Task D1: 写操作只失效相关查询

**Files:**
- Modify: `studio/src/entities/mixcut/api/mixcut.queries.ts:110-260`
- Test: `studio/src/entities/mixcut/api/mixcut.queries.test.ts`

**Interfaces:**
- 新增内部 helper `invalidateAssetViews(client, { products?: boolean; folders?: boolean })`。
- 资产写操作不得再调用 `invalidateQueries({ queryKey: mixcutKeys.all })`。

- [ ] **Step 1: 写失败测试**

在文件 import 中加入 `usePatchMixcutAsset`，然后新增：

```ts
it('改素材只失效素材、计数、词表和目录，不动分类任务', async () => {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  const wrapper = ({ children }: { children: ReactNode }) =>
    createElement(QueryClientProvider, { client }, children);
  vi.spyOn(mixcutApi, 'patch').mockResolvedValue({ id: 'ref_1' } as never);
  const invalidateSpy = vi.spyOn(client, 'invalidateQueries');

  const { result } = renderHook(() => usePatchMixcutAsset(), { wrapper });
  await act(async () => {
    await result.current.mutateAsync({ id: 'ref_1', body: { categoryId: 'cat_front' } });
  });

  const keys = invalidateSpy.mock.calls.map(([filter]) => filter?.queryKey);
  expect(keys).not.toContainEqual(['mixcut']);
  expect(keys).not.toContainEqual(['mixcut', 'classify-task', 'task_1']);
  expect(keys).toEqual(
    expect.arrayContaining([
      ['mixcut', 'assets'],
      ['mixcut', 'asset'],
      ['mixcut', 'asset-summary'],
      ['mixcut', 'taxonomy'],
    ]),
  );
});
```

- [ ] **Step 2: 跑测试确认失败**

Run: `cd studio && npx vitest run src/entities/mixcut/api/mixcut.queries.test.ts`
Expected: 失败。

- [ ] **Step 3: 最小实现**

```ts
function invalidateAssetViews(
  client: QueryClient,
  options: { products?: boolean; folders?: boolean } = {},
) {
  void client.invalidateQueries({ queryKey: [...mixcutKeys.all, 'assets'] });
  void client.invalidateQueries({ queryKey: [...mixcutKeys.all, 'asset'] });
  void client.invalidateQueries({ queryKey: mixcutKeys.assetSummary() });
  void client.invalidateQueries({ queryKey: [...mixcutKeys.all, 'taxonomy'] });
  if (options.folders ?? true) {
    void client.invalidateQueries({ queryKey: [...mixcutKeys.all, 'folders'] });
  }
  if (options.products) {
    void client.invalidateQueries({ queryKey: [...mixcutKeys.all, 'products'] });
  }
}
```

替换 add/patch/remove/bulk/copy/move/copyFolder 的 `mixcutKeys.all`；跨产品搬移/复制传 `products: true`。产品/词表自身的管理 mutation 可继续全失效。

- [ ] **Step 4: 跑测试确认通过**

Run: `cd studio && npx vitest run src/entities/mixcut/api/mixcut.queries.test.ts`
Expected: 全绿。

- [ ] **Step 5: 提交**

```bash
git add studio/src/entities/mixcut/api/mixcut.queries.ts studio/src/entities/mixcut/api/mixcut.queries.test.ts
git commit -m "perf(mixcut): 写操作只失效相关查询"
```

---

#### Task D2: 删除未用组件与预览静音

**Files:**
- Delete: `studio/src/features/mixcut/ui/MixcutAssetGrid.tsx`
- Delete: `studio/src/features/mixcut/ui/MixcutAssetFilters.tsx`
- Modify: `studio/src/features/mixcut/ui/AssetPreviewModal.tsx:32-39`

- [ ] **Step 1: 确认无引用**

Run: `cd studio && grep -rn "MixcutAssetGrid\|MixcutAssetFilters" src --include=*.tsx --include=*.ts`
Expected: 只有两个文件自身；若有引用先停下来说明。

- [ ] **Step 2: 删除并静音**

```bash
git rm studio/src/features/mixcut/ui/MixcutAssetGrid.tsx studio/src/features/mixcut/ui/MixcutAssetFilters.tsx
```

`<video>` 增加 `muted`。

- [ ] **Step 3: 验证**

Run: `cd studio && npm run typecheck && npx eslint src/features/mixcut/ui/AssetPreviewModal.tsx --max-warnings 0`
Expected: 通过。

- [ ] **Step 4: 提交**

```bash
git add studio/src/features/mixcut/ui/AssetPreviewModal.tsx
git commit -m "chore(mixcut): 删除未用素材网格与筛选组件，预览默认静音"
```

---

## 3. 联合验证门禁

按合并顺序完成后统一跑：

```bash
cd api && PYTHONPATH=src python -m pytest \
  tests/test_mixcut_classification_worker.py \
  tests/test_mixcut_classification_tasks.py \
  tests/test_mixcut_assets.py -q

cd studio && npx vitest run \
  src/pages/mixcut src/features/mixcut src/entities/mixcut

cd studio && npm run typecheck && npx eslint \
  src/pages/mixcut src/features/mixcut src/entities/mixcut --max-warnings 0

cd studio && npm run check:visual

cd .. && node .scratch/browser-e2e/mixcut-review-capture.cjs
```

浏览器脚本必须满足：

- `overflow 1280: 0`
- `overflow 420: 0`
- `problems: []`
- 产品页页头显示“当前层 N 条 · 产品共 M 条”
- 标签墙不再出现大量 0 条标签；展开后零计数弱化
- 目录“移动到…”打开时默认当前父级
- 批量栏禁用原因不再是整条危险色

## 4. 产品决策（2026-12-05 已定）

1. **复制目录归 `mixcut:asset:manage`**：复制会创建新的素材引用；移动/改名/删除目录仍归 `mixcut:taxonomy:manage`。前后端菜单与粘贴门槛已同步。
2. **引用元数据保持全站共享**：有 `mixcut:asset:read` 即可看名称、时长与原片深链；原片字节仍由资产库 ACL 保护。已在 `service.list_assets` 注释中固化。
3. **分类按单实例部署**：启动恢复与排队宽限保持现状；多实例需另做实例归属/心跳。已在 `recover_interrupted_classifications` 注释中固化。

## 5. 交付方式

- 四个 lane 分别建 worktree，各自提交。
- 合并回 `feat/mixcut-phase1` 后由主代理跑 §3 门禁。
- 不推送远端；不执行生产迁移。
## 6. 执行状态（2026-12-05）

P0 已完成并合入 `feat/mixcut-phase1`：

- `0322c915` A1 分类任务收尾前确认没有在途建议
- `965e664f` A2 分类无变化不递增版本
- `2eb3c37a` A3 批量缺失引用报错，复制目录禁止成环
- `c9afc211` B1 分页越界回收与占位数据禁选
- `1f211b4d` C1 目录移动默认当前父级并随打开重置

验证结果：

- 后端受影响测试：117 passed
- 前端混剪测试：161 passed（25 文件）
- `npm run typecheck`、目标 ESLint、`check:visual`、ruff 全部通过
- 浏览器实测：目录移动默认当前父级且提交禁用；`page=99` 自动回 `page=1` 且列表恢复；无 console 错误

P1（B2–B5、C2–C4、D1–D2）尚未开始。

## 7. P1 执行状态（2026-12-05）

P1 已完成并合入 `feat/mixcut-phase1`：

- `6ba76f8b` D1 写操作只失效相关查询
- `effd1b67` D2 删除未用素材网格/筛选组件，预览默认静音
- `425b8e88` 入库/移出/批量写后刷新产品卡计数（D1 漏项补丁）
- `a8fc9e0d` B2 移出失败提示与单删清理选择
- `851405ba` B3 复制目录复用落点校验
- `a8251427` B4 页头范围计数、窄屏操作换行与批量栏降噪
- `27e37756` B5 素材卡选中态与 Esc 清除选择
- `4a78a944` C2 未归档不再高亮产品根目录
- `f16ebd67` C3 目录排序改为失焦提交
- `ebc3a072` C4 标签筛选弱化零计数并折叠空标签
- `77933ed1` 全零标签只给说明，不铺空标签（浏览器回归补丁）

验证结果：

- 前端混剪测试：181 passed（27 文件）
- `npm run typecheck`、混剪范围 ESLint、`check:visual`、`git diff --check` 全部通过
- 浏览器实测：产品页头“当前层 2 条 · 产品共 14 条”；标签区全零时收敛为一句说明；420px 横向溢出 0；批量栏单行、禁用原因为中性色；选中卡有 ring；Esc 清除选择；无 console 错误

仍待决策：复制目录权限、引用元数据可见性、分类多实例运维。

## 8. 两轴收口审查（2026-12-05）

基线 `5468ee35..HEAD` 的 Standards + Spec 审查结论与处理：

- `384edbcf` `docs(api): 补 MixcutCategoryRequired 错误码`：新增错误码后四份契约生成物未同步，`export-openapi --check` 红；已补 API.md 并复检通过。
- `cfa08c2e` `fix(mixcut): 收口审查修正 Esc 权限、池失效与选中态`：
  - Esc 清选择移到 `!canManage` 返回之前，classify-only 用户也能撤销；
  - 素材写操作补 `pool-preview` 失效，搬移/入库后片段候选池不再陈旧；
  - 标签展开状态随类别切换重置；
  - 选中卡改用 `cn` + `shadow-selected`，不再自造 ring；
  - 标签操作按钮 class 去重；目录排序输入按 sortOrder 重挂载。

保留的判断项（低风险，未改）：
- `_move_folder` 与 `copy_folder` 的祖先链上溯各自一份，且无深度上限；当前移动/复制已阻止成环，DB 正常时不会触发。
- `_run_single` 收尾未做 `_has_active_suggestion` 兜底；重试接口锁任务并要求终态，正常路径不存在并发活动条目。

最终验证：前端混剪 183 passed；typecheck / ESLint / check:visual / export-openapi --check 全绿；浏览器回归无溢出、无 console 错误。

## 9. P2 收尾（2026-12-05）

无需产品决策的剩余项已完成并合入：

- `2d9e9ef5` 管理弹窗区分读取中、读取失败与真实空态（产品/目录/类别标签，共用 `ManagerListSkeleton`）
- `e07f7407` AssetsPage 将 products/folders/taxonomy 的 loading/error 传入三个管理弹窗
- `debc11f9` 入库失败 toast、产品墙五张特殊卡改一排五列（`lg:grid-cols-5`）

验证：混剪前端 194 passed（28 文件）；typecheck / ESLint / check:visual 全绿；浏览器实测五张特殊卡同一行、无 console 错误。

仍延后：
- 入库/删除后的目录树移动端折叠顺序；
- 卡片 roving tabindex / Shift+F10 菜单键；
- 素材详情补充产品/目录位置（需详情接口带位置字段）。

仍需产品决策：复制目录权限、引用元数据可见性、分类多实例运维。

## 10. P3 收尾（2026-12-05）

剩余非决策项已完成并合入：

- `a54cd2c1` 素材详情展示位置行（可选 `location`）
- `e4a45932` 窄屏目录树默认折叠、Shift+F10 / ContextMenu 键盘菜单
- `41fb17d5` AssetsPage 计算并传入「产品 / 目录」位置

验证：混剪前端 202 passed（29 文件）；typecheck / ESLint / check:visual 全绿；浏览器实测桌面树常显且切换按钮隐藏、420px 默认折叠可展开、详情显示“位置：E2E产品A / 未归档”、Shift+F10 打开菜单、无横向溢出。关闭详情时一条 blob 视频请求被中止，属浏览器正常行为。

仍待产品决策：复制目录权限、引用元数据可见性、分类多实例运维。

## 11. 决策落地（2026-12-05）

- `201ab7ff` 复制目录权限归 `mixcut:asset:manage`：
  - 后端复制目录接口改用 asset 管理依赖；
  - 前端目录菜单按权限拆分：asset 管理者看到“复制此目录”，taxonomy 管理者看到剪切/移动/改名/删除；
  - 粘贴门槛按复制/剪切区分；
  - 测试覆盖只读、仅词表管理员 403、仅素材管理员可进入服务层。
- 引用元数据全站共享：已固化在 `service.list_assets` 注释。
- 分类按单实例部署：已固化在 `recover_interrupted_classifications` 注释。

最终验证：后端 `test_mixcut_assets.py` 35 passed；前端混剪 203 passed（29 文件）；ruff、typecheck、ESLint、`export-openapi --check` 全绿。

## 12. 残留低优先项（2026-12-05）

- `6ad3f932` 素材详情/预览读取失败显示具体原因，不再一直“加载中…”。
- `10c933ce` URL 参数归一：`view` 白名单、`view=product` 缺产品回落产品墙、`page` 取整、搜索词 trim 后再进请求/缓存键。

验证：前端混剪 209 passed（29 文件）；typecheck / ESLint / check:visual 全绿；浏览器打开 `?view=bogus&page=1.5&q=%20abc%20` 回落产品墙、无额外请求错误。

仍未做：卡片 roving tabindex（Shift+F10 已可用）、管理弹窗骨架对短列表的轻微高度变化、已接受的分类单条兜底与目录祖先链重复实现。

## 13. 低优先收尾（2026-12-05）

- `88b2dc8f` 素材卡 roving tabindex：整墙一个 Tab 停靠点，左右/Home/End 移动焦点，Enter 主操作，Space 选择。
- `d494ca78` 非当前卡的内部按钮与复选框也移出 Tab 序列，真正减少全墙停靠点。
- `0c10d029` 分类单条重试收尾复用 `_has_active_suggestion`，有在途条目时不写终态。
- `66d50484` 目录祖先前缀链抽 `_folder_ancestors`，移动/复制共用并加 visited 环保护。

验证：前端混剪 215 passed（29 文件），后端受影响 120 passed；typecheck / ESLint / check:visual 全绿；浏览器实测卡片 tabIndex 0/-1 正确随方向键切换、内部控件同步切换、Shift+F10 仍可用。

剩余仅：管理弹窗 3 行骨架对 1–2 行短列表的轻微高度变化（视觉打磨，不影响功能）。

## 14. 最后一项视觉打磨（2026-12-05）

- `cbd43736` 管理列表骨架、空态与 1–2 行短列表统一 `min-h-[88px]`，数据到达后弹窗不再收高。
- 产品/目录测试锁定三种状态同一最小高度。

验证：前端混剪 217 passed（29 文件）；typecheck / ESLint / check:visual 全绿。至此评审清单内无剩余项。

# 模板封装「测试中」状态 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 给模板封装增加 `testing` 中间态：模板库可筛选查看，只有作者能填表/编译/生成；其他用户只看得到脱敏卡片。

**Architecture:** 在现有 `template_specs.status` 字符串上增加 `testing`，不新增数据库列。发布服务增加“测试发布”和“撤回测试”两个目标状态；模板库列表按 `status=published|testing` 二选一，默认已发布。非作者拿到 testing 卡片时，服务端只返回卡片摘要，不返回测试提示词、槽位、参数和不可读封面；`compile` 与详情仍返回 404。

**Tech Stack:** FastAPI + SQLAlchemy async + Pydantic v2 + pytest；React + TypeScript + TanStack Query + Vitest；OpenAPI 契约由 `app export-openapi` 生成。

**Spec:** 本文件 §1「不可变口径」。设计已在 2026-12-05 对话中确认，无独立 spec 文档。

---

## 1. 不可变口径

- 模板状态只增加 `testing`，不删除、不改名现有 `draft / published / disabled`。
- 模板库状态筛选只有两项：`已发布`、`测试中`；**默认已发布**，不提供“全部”。
- `testing` 模板：
  - 作者：可在模板库看到完整版本，正常填表、编译、生成。
  - 其他用户：在“测试中”筛选下能看到卡片摘要；卡片置灰，不能选中/填表/生成。
  - 后端硬拦截：非作者 `GET /template-specs/{key}` 与 `POST /template-specs/{key}/compile` 返回 404。
- 非作者 testing 卡片摘要**只保留**：名称、描述、封装人、标签、状态、当前版本、模型、使用次数、可读封面。
- 非作者 testing 卡片**不返回**：`draft`、测试版本的 `prompt`、`slots`、`params`、不可读的私有封面。
- `testing` 发布允许作者引用自己的私有固定素材；正式 `published` 发布仍要求固定素材与展示案例全员可读。
- `published -> testing` 的撤回动作：立即失去“可使用”，不重新发版、不重新校验；版本号与 `published_at` 不变。
- 权限沿用 `template_pack:publish`，不新增权限码；所有写动作仍校验 `owner_id == actor.id`。
- **不需要 Alembic 迁移**：`status` 是 `String(16)`，没有数据库枚举或 CHECK 约束。
- 后端测试命令：`cd api && .venv/Scripts/python -m pytest -q <paths>`。
- 前端测试命令：`cd studio && npm test -- <paths>`；类型检查：`npm run typecheck`。
- 契约生成命令：`cd api && .venv/Scripts/python -m cli export-openapi`。

---

## 2. 文件结构

### 后端

- `api/src/modules/template_pack/models.py` — 状态常量增加 `testing`。
- `api/src/modules/template_pack/spec_schema.py` — 出参状态字面量增加 `testing`。
- `api/src/modules/template_pack/spec_gate.py` — `review_publish` 增加 `require_public` 参数。
- `api/src/modules/template_pack/spec_service.py` — 发布目标状态、测试发布、撤回测试、模板库筛选、卡片脱敏、编译守卫。
- `api/src/modules/template_pack/spec_router.py` — 新接口与 `status` 查询参数。
- `api/src/modules/template_pack/tags.py` — 模板库标签计数按状态筛选。
- `api/tests/test_template_spec_api.py` — 状态机、可见性、脱敏、编译守卫测试。
- `api/tests/test_template_tags.py` — 标签计数随状态筛选测试。

### 前端

- `studio/src/shared/api/schema.ts` — 契约生成，不手改。
- `studio/src/entities/template-spec/api/spec.api.ts` — `published` 状态参数、`publishTest`、`withdraw`。
- `studio/src/entities/template-spec/api/spec.queries.ts` — 查询键、标签计数、 mutations。
- `studio/src/features/template-library/SpecLibrary.tsx` — 已发布/测试中筛选、卡片置灰、摘要展示、右栏占位。
- `studio/src/features/template-specs/SpecWorkspace.tsx` — 状态标签、测试发布、转测试中、正式发布。
- `studio/src/features/template-library/SpecLibrary.test.tsx` — 筛选、禁用、作者可用测试。
- `studio/src/features/template-specs/SpecWorkspace.test.tsx` — 卡片动作、撤回确认、编辑器按钮。

### 文档/契约

- `api/docs/API.md`、`api/docs/openapi.json`、`studio/src/shared/api/schema.ts` — 生成。
- `docs/TEMPLATE_SPEC.md`、`docs/TEMPLATE_LIBRARY_V2.md` — 手写契约说明。

---

## Task 1: 后端 `testing` 状态与测试发布/撤回

**Files:**
- Modify: `api/src/modules/template_pack/models.py:57`
- Modify: `api/src/modules/template_pack/spec_schema.py:286`
- Modify: `api/src/modules/template_pack/spec_gate.py:237-245`
- Modify: `api/src/modules/template_pack/spec_service.py:399-558`（`publish`），并在 `disable` 后新增 `withdraw`
- Modify: `api/src/modules/template_pack/spec_router.py:397-430` 附近新增两个路由
- Test: `api/tests/test_template_spec_api.py`

**Interfaces:**
- Consumes: 现有 `review_publish(session, actor, payload)`、`_latest()`、`_spec_out_of()`。
- Produces:
  - `async def publish(session, actor, key, *, expected_revision=None, target: Literal["testing","published"]="published") -> SpecPublishOut`
  - `async def publish_test(session, actor, key, *, expected_revision=None) -> SpecPublishOut`
  - `async def withdraw(session, actor, key) -> TemplateSpecOut`
  - `POST /api/v1/template-specs/{key}/publish-test`
  - `POST /api/v1/template-specs/{key}/withdraw`

### Step 1: 写失败测试

在 `api/tests/test_template_spec_api.py` 末尾追加：

```python
def test_publish_test_creates_testing_version_without_public_time(client: TestClient) -> None:
    headers = _headers(client)
    video, first, second = _media(client, headers)
    draft = _draft(video, first, second)
    _save(client, headers, draft)

    response = client.post(f"{API}/{draft['key']}/publish-test", headers=headers)
    assert response.status_code == 200, response.text
    payload = response.json()["data"]
    assert payload["version"] == 1
    assert payload["spec"]["status"] == "testing"
    assert payload["spec"]["currentVersion"] == 1
    assert payload["spec"]["publishedAt"] is None

    own = client.get(f"{API}/{draft['key']}", headers=headers)
    assert own.status_code == 200, own.text
    assert own.json()["data"]["status"] == "testing"


def test_publish_test_allows_private_fixed_asset_but_public_publish_rejects(
    client: TestClient,
) -> None:
    headers = _headers(client)
    _, first, second = _media(client, headers)
    private_video = upload(
        client,
        f"private-{suffix()}.mp4",
        "source",
        video_bytes(2, audio=True),
        headers=headers,
    )
    draft = _draft(str(private_video["id"]), first, second)
    _save(client, headers, draft)

    tested = client.post(f"{API}/{draft['key']}/publish-test", headers=headers)
    assert tested.status_code == 200, tested.text

    public = client.post(f"{API}/{draft['key']}/publish", headers=headers)
    assert public.status_code == 400, public.text


def test_public_publish_from_testing_reuses_version_when_draft_unchanged(
    client: TestClient,
) -> None:
    headers = _headers(client)
    video, first, second = _media(client, headers)
    draft = _draft(video, first, second)
    _save(client, headers, draft)

    test_receipt = client.post(f"{API}/{draft['key']}/publish-test", headers=headers)
    assert test_receipt.status_code == 200, test_receipt.text
    version = test_receipt.json()["data"]["version"]

    public = client.post(f"{API}/{draft['key']}/publish", headers=headers)
    assert public.status_code == 200, public.text
    payload = public.json()["data"]
    assert payload["version"] == version
    assert payload["spec"]["status"] == "published"
    assert payload["spec"]["publishedAt"] is not None


def test_withdraw_published_template_keeps_version_and_status(client: TestClient) -> None:
    headers = _headers(client)
    video, first, second = _media(client, headers)
    draft = _draft(video, first, second)
    _save(client, headers, draft)
    published = client.post(f"{API}/{draft['key']}/publish", headers=headers)
    assert published.status_code == 200, published.text
    version = published.json()["data"]["version"]

    withdrawn = client.post(f"{API}/{draft['key']}/withdraw", headers=headers)
    assert withdrawn.status_code == 200, withdrawn.text
    payload = withdrawn.json()["data"]
    assert payload["status"] == "testing"
    assert payload["currentVersion"] == version
```

### Step 2: 运行测试确认失败

Run:

```bash
cd api && .venv/Scripts/python -m pytest -q \
  tests/test_template_spec_api.py::test_publish_test_creates_testing_version_without_public_time \
  tests/test_template_spec_api.py::test_publish_test_allows_private_fixed_asset_but_public_publish_rejects \
  tests/test_template_spec_api.py::test_public_publish_from_testing_reuses_version_when_draft_unchanged \
  tests/test_template_spec_api.py::test_withdraw_published_template_keeps_version_and_status
```

Expected: 全部 404（`publish-test` / `withdraw` 路由不存在）。

### Step 3: 增加状态常量与出参字面量

`api/src/modules/template_pack/models.py`：

```python
#: 规格生命周期。`disabled` 是"下架"，不是删除：历史版本与已生成任务照旧可查。
#: `testing` = 有冻结版本、作者可测试，但不对其他用户开放“使用”。
SPEC_STATUSES = ("draft", "published", "testing", "disabled")
```

`api/src/modules/template_pack/spec_schema.py`：

```python
    status: Literal["draft", "published", "testing", "disabled"]
```

### Step 4: 发布闸门支持“仅作者可读”的测试发布

`api/src/modules/template_pack/spec_gate.py`：

```python
async def review_publish(
    session: AsyncSession,
    actor: CurrentUser,
    payload: TemplateSpecIn,
    *,
    require_public: bool = True,
) -> GateReport:
    """发布预演。`require_public=False` 只用于测试发布：
    固定素材/展示案例按作者可读判定；正式发布仍要求全员可读。"""
    fingerprint = fingerprint_of(payload)
    spec = to_core(payload)
    checks = (
        *_base_checks(spec),
        *_asset_checks(session, actor, spec, require_public=require_public),
        (
            "fixed_text_placeholder",
            "slots",
            lambda: _check_fixed_text_has_no_placeholder(session, actor, spec),
        ),
    )
```

默认 `True` 保持不变，`case_service.py` 与现有测试不受影响。

### Step 5: 发布服务增加目标状态与撤回动作

`api/src/modules/template_pack/spec_service.py`：

顶部 `typing` 导入增加 `Literal`：

```python
from typing import Any, Literal, cast
```

`publish` 签名与闸门调用改为：

```python
async def publish(
    session: AsyncSession,
    actor: CurrentUser,
    key: str,
    *,
    expected_revision: int | None = None,
    target: Literal["testing", "published"] = "published",
) -> SpecPublishOut:
    """把当前草稿冻结成一个不可变版本。

    `target=testing` 只对作者开放测试；`target=published` 才对外公开。
    """
    ...
    report = await review_publish(
        session, actor, payload, require_public=target == "published"
    )
```

幂等分支原来的 `values(status="published", disabled_at=None)` 改为：

```python
        if head.status != target:
            values: dict[str, Any] = {"status": target, "disabled_at": None}
            # 测试冻结不写 public 时间；正式公开且从未公开过时才落时间。
            if target == "published" and head.published_at is None:
                values["published_at"] = utcnow()
            revived = await session.execute(
                update(SpecRow)
                .where(
                    SpecRow.id == head.id,
                    SpecRow.status == head.status,
                    SpecRow.deleted_at.is_(None),
                )
                .values(**values)
            )
```

新版本分支原来的 `values(status="published", published_at=utcnow(), disabled_at=None)` 改为：

```python
    values: dict[str, Any] = {"status": target, "disabled_at": None}
    if target == "published":
        values["published_at"] = utcnow()
    marked = await session.execute(
        update(SpecRow)
        .where(
            SpecRow.id == head.id,
            SpecRow.current_version == version,
            SpecRow.status == head.status,
            SpecRow.deleted_at.is_(None),
        )
        .values(**values)
    )
```

在 `publish` 后增加两个函数：

```python
async def publish_test(
    session: AsyncSession,
    actor: CurrentUser,
    key: str,
    *,
    expected_revision: int | None = None,
) -> SpecPublishOut:
    """发布测试版：冻结版本，但只有作者能编译/生成。"""
    return await publish(
        session,
        actor,
        key,
        expected_revision=expected_revision,
        target="testing",
    )


async def withdraw(
    session: AsyncSession, actor: CurrentUser, key: str
) -> TemplateSpecOut:
    """已发布 → 测试中：立即取消其他人的使用资格。

    这是**紧急撤回**，不重新发版、不重新校验：模板已经坏了时，
    不应因为素材被删/校验失败而拦住“先撤下来”。
    """
    head = await _find(session, key)
    if head is None:
        raise NotFound(f"配置不存在：{key}")
    if head.owner_id != actor.id:
        raise Conflict(f"配置 {key} 属于其他用户")
    if head.status == "testing":
        out = await _spec_out_of(session, head)
        await session.commit()
        return out
    if head.status != "published":
        raise Conflict("只有已发布模板可以转为测试中")

    updated = await session.execute(
        update(SpecRow)
        .where(
            SpecRow.id == head.id,
            SpecRow.status == "published",
            SpecRow.deleted_at.is_(None),
        )
        .values(status="testing")
    )
    if (cast(CursorResult[Any], updated).rowcount or 0) == 0:
        await session.rollback()
        raise Conflict("模板状态已被改变，请刷新后重试")
    await session.refresh(head)
    out = await _spec_out_of(session, head)
    await session.commit()
    return out
```

### Step 6: 路由增加测试发布/撤回

`api/src/modules/template_pack/spec_router.py`：

导入增加：

```python
from modules.template_pack.spec_service import (
    compile_for,
    delete,
    disable,
    get_out,
    list_out,
    publish,
    publish_test,
    restore,
    save,
    set_tags,
    validate,
    withdraw,
)
```

在 `publish_spec` 后增加：

```python
@router.post(
    "/{key}/publish-test",
    summary="发布测试版（仅作者可测试）",
    dependencies=[_WRITE_LIMIT],
)
async def publish_test_spec(
    key: str,
    session: SessionDep,
    actor: TemplatePackPublishDep,
    expected_revision: Annotated[
        int | None,
        Query(alias="expectedRevision", ge=1, description="预检/保存时看到的修订号"),
    ] = None,
) -> ApiResponse[SpecPublishOut]:
    return ApiResponse.ok(
        await publish_test(
            session, actor, key, expected_revision=expected_revision
        )
    )


@router.post(
    "/{key}/withdraw",
    summary="已发布 → 测试中（立即取消其他人的使用资格）",
    dependencies=[_WRITE_LIMIT],
)
async def withdraw_spec(
    key: str, session: SessionDep, actor: TemplatePackPublishDep
) -> ApiResponse[TemplateSpecOut]:
    return ApiResponse.ok(await withdraw(session, actor, key))
```

### Step 7: 运行测试确认通过

Run:

```bash
cd api && .venv/Scripts/python -m pytest -q tests/test_template_spec_api.py
```

Expected: 全部 PASS。

### Step 8: 提交

```bash
git add api/src/modules/template_pack/models.py \
  api/src/modules/template_pack/spec_schema.py \
  api/src/modules/template_pack/spec_gate.py \
  api/src/modules/template_pack/spec_service.py \
  api/src/modules/template_pack/spec_router.py \
  api/tests/test_template_spec_api.py
git commit -m "feat(template): 增加测试中状态与测试发布/撤回"
```

---

## Task 2: 模板库状态筛选、摘要脱敏、编译守卫、标签计数

**Files:**
- Modify: `api/src/modules/template_pack/spec_service.py:683-780`（`list_out`），`:849-860`（`compile_for`）
- Modify: `api/src/modules/template_pack/spec_router.py:140-148`（tags），`:232-256`（published）
- Modify: `api/src/modules/template_pack/tags.py:157-197`
- Test: `api/tests/test_template_spec_api.py`
- Test: `api/tests/test_template_tags.py`

**Interfaces:**
- Consumes: `get_library_lookup().readable_ids(session, actor, asset_ids)`。
- Produces:
  - `list_out(..., library_status: str = "published")`
  - `TagService.list_tags(actor, *, scope="all", status="published")`
  - `GET /template-specs/published?status=published|testing`
  - `GET /template-specs/tags?scope=published&status=published|testing`

### Step 1: 写失败测试

在 `api/tests/test_template_spec_api.py` 追加：

```python
def test_default_library_filter_excludes_testing(
    client: TestClient,
) -> None:
    admin = admin_headers(client)
    _, owner = make_user(client, admin, PERMS)
    _, reader = make_user(client, admin, PERMS)
    video, first, second = _media(client, owner)
    draft = _draft(video, first, second)
    _save(client, owner, draft)
    tested = client.post(f"{API}/{draft['key']}/publish-test", headers=owner)
    assert tested.status_code == 200, tested.text

    default = client.get(
        f"{API}/published", headers=reader, params={"pageSize": 100}
    )
    assert default.status_code == 200, default.text
    assert draft["key"] not in {item["key"] for item in default.json()["data"]["items"]}

    testing = client.get(
        f"{API}/published",
        headers=reader,
        params={"status": "testing", "pageSize": 100},
    )
    assert testing.status_code == 200, testing.text
    assert draft["key"] in {item["key"] for item in testing.json()["data"]["items"]}


def test_testing_card_is_summary_only_for_non_owner(
    client: TestClient,
) -> None:
    admin = admin_headers(client)
    _, owner = make_user(client, admin, PERMS)
    _, reader = make_user(client, admin, PERMS)
    video, first, second = _media(client, owner)
    private_cover = upload(
        client,
        f"cover-{suffix()}.png",
        "image",
        png_bytes(),
        headers=owner,
    )
    draft = _draft(
        video,
        first,
        second,
        demoAssetId=str(private_cover["id"]),
    )
    _save(client, owner, draft)
    tested = client.post(f"{API}/{draft['key']}/publish-test", headers=owner)
    assert tested.status_code == 200, tested.text

    listing = client.get(
        f"{API}/published",
        headers=reader,
        params={"status": "testing", "pageSize": 100},
    )
    item = next(
        row for row in listing.json()["data"]["items"] if row["key"] == draft["key"]
    )
    assert item["status"] == "testing"
    assert item["name"] == draft["name"]
    assert item["demoAssetId"] is None
    assert item["latest"]["prompt"] == ""
    assert item["latest"]["slots"] == []
    assert item["latest"]["params"] == {}
    assert item["latest"]["demoAssetId"] is None

    own = client.get(
        f"{API}/published",
        headers=owner,
        params={"status": "testing", "pageSize": 100},
    )
    own_item = next(
        row for row in own.json()["data"]["items"] if row["key"] == draft["key"]
    )
    assert "8 秒" in own_item["latest"]["prompt"]
    assert len(own_item["latest"]["slots"]) == 3
    assert own_item["latest"]["demoAssetId"] == str(private_cover["id"])


def test_testing_compile_and_detail_are_owner_only(
    client: TestClient,
) -> None:
    admin = admin_headers(client)
    _, owner = make_user(client, admin, PERMS)
    _, reader = make_user(client, admin, PERMS)
    video, first, second = _media(client, owner)
    draft = _draft(video, first, second)
    _save(client, owner, draft)
    tested = client.post(f"{API}/{draft['key']}/publish-test", headers=owner)
    assert tested.status_code == 200, tested.text

    compile_payload = {"slotValues": {"hero": [first], "note": [second]}}
    owner_compile = client.post(
        f"{API}/{draft['key']}/compile",
        json=compile_payload,
        headers=owner,
    )
    assert owner_compile.status_code == 200, owner_compile.text

    reader_compile = client.post(
        f"{API}/{draft['key']}/compile",
        json=compile_payload,
        headers=reader,
    )
    assert reader_compile.status_code == 404, reader_compile.text

    reader_detail = client.get(f"{API}/{draft['key']}", headers=reader)
    assert reader_detail.status_code == 404, reader_detail.text


def test_withdraw_hides_from_default_library_and_keeps_owner_testing(
    client: TestClient,
) -> None:
    admin = admin_headers(client)
    _, owner = make_user(client, admin, PERMS)
    _, reader = make_user(client, admin, PERMS)
    video, first, second = _media(client, owner)
    draft = _draft(video, first, second)
    _save(client, owner, draft)
    published = client.post(f"{API}/{draft['key']}/publish", headers=owner)
    assert published.status_code == 200, published.text
    version = published.json()["data"]["version"]

    withdrawn = client.post(f"{API}/{draft['key']}/withdraw", headers=owner)
    assert withdrawn.status_code == 200, withdrawn.text
    assert withdrawn.json()["data"]["currentVersion"] == version

    default = client.get(
        f"{API}/published", headers=reader, params={"pageSize": 100}
    )
    assert draft["key"] not in {item["key"] for item in default.json()["data"]["items"]}

    testing = client.get(
        f"{API}/published",
        headers=reader,
        params={"status": "testing", "pageSize": 100},
    )
    assert draft["key"] in {item["key"] for item in testing.json()["data"]["items"]}

    compile_payload = {"slotValues": {"hero": [first], "note": [second]}}
    assert client.post(
        f"{API}/{draft['key']}/compile",
        json=compile_payload,
        headers=owner,
    ).status_code == 200
    assert client.post(
        f"{API}/{draft['key']}/compile",
        json=compile_payload,
        headers=reader,
    ).status_code == 404
```

在 `api/tests/test_template_tags.py` 追加：

```python
def test_模板库标签计数跟随状态筛选(client: TestClient) -> None:
    owner = _headers(client)
    reader = _headers(client)
    dimension = _tag(client, owner, "测试中计数")
    value = _tag(client, owner, "计数取值", dimension)
    key = _spec(client, owner, "测试中模板")
    client.patch(
        f"{API}/{key}/tags", json={"tagIds": [value]}, headers=owner
    )
    tested = client.post(f"{API}/{key}/publish-test", headers=owner)
    assert tested.status_code == 200, tested.text

    def count(headers: dict[str, str], status: str) -> int:
        rows = client.get(
            f"{API}/tags",
            params={"scope": "published", "status": status},
            headers=headers,
        ).json()["data"]
        return next(item["specCount"] for item in rows if item["id"] == value)

    assert count(owner, "published") == 0
    assert count(owner, "testing") == 1
    assert count(reader, "published") == 0
    assert count(reader, "testing") == 1
```

### Step 2: 运行测试确认失败

Run:

```bash
cd api && .venv/Scripts/python -m pytest -q \
  tests/test_template_spec_api.py::test_default_library_filter_excludes_testing \
  tests/test_template_spec_api.py::test_testing_card_is_summary_only_for_non_owner \
  tests/test_template_spec_api.py::test_testing_compile_and_detail_are_owner_only \
  tests/test_template_spec_api.py::test_withdraw_hides_from_default_library_and_keeps_owner_testing \
  tests/test_template_tags.py::test_模板库标签计数跟随状态筛选
```

Expected: 失败在 `status` 查询参数不存在、testing 卡片仍返回完整内容、非作者 compile 仍可调用、标签计数没有状态参数。

### Step 3: `list_out` 增加模板库状态与摘要脱敏

`api/src/modules/template_pack/spec_service.py`：在 `_spec_outs_of` 后增加：

```python
async def _hide_testing_content(
    session: AsyncSession,
    actor: CurrentUser,
    items: Sequence[TemplateSpecOut],
) -> None:
    """非作者看 testing 只看卡片。

    测试版本可能含未完成提示词、私有固定素材与私有封面；列表是所有登录用户
    都能调的，不能把 `prompt` / `slots` / `params` 顺手带出去。
    """
    foreign = [
        item
        for item in items
        if item.status == "testing" and item.owner_id != actor.id
    ]
    if not foreign:
        return

    demo_ids = [
        item.latest.demo_asset_id
        for item in foreign
        if item.latest is not None and item.latest.demo_asset_id
    ]
    readable = (
        await get_library_lookup().readable_ids(session, actor, demo_ids)
        if demo_ids
        else set()
    )
    for item in foreign:
        item.draft = None
        item.demo_asset_id = None  # 草稿里的展示案例也不外露
        latest = item.latest
        if latest is None:
            continue
        demo = latest.demo_asset_id if latest.demo_asset_id in readable else None
        item.latest = SpecVersionOut(
            version=latest.version,
            model=latest.model,
            allowed_models=[],
            params={},
            prompt="",
            random_prompt="",
            demo_asset_id=demo,
            slots=[],
            groups=[],
            fingerprint="",
            published_by="",
            published_at=None,
        )
```

`list_out` 签名增加：

```python
    published_only: bool = False,
    library_status: str = "published",
```

模板库分支改为：

```python
    elif published_only:
        stmt = stmt.where(SpecRow.status == library_status)
        count_stmt = count_stmt.where(SpecRow.status == library_status)
```

在 `_spec_outs_of` 与使用次数填充之后调用：

```python
    items = await _spec_outs_of(session, rows, include_draft=not published_only)
    counts = await template_usage_counts([item.key for item in items])
    for item in items:
        item.usage_count = counts.get(item.key, 0)
    if published_only:
        await _hide_testing_content(session, actor, items)
    return TemplateSpecListOut(items=items, total=total)
```

### Step 4: `compile_for` 增加非作者守卫

`api/src/modules/template_pack/spec_service.py`：

```python
    head = await _find(session, key)
    if head is None:
        raise NotFound(f"配置不存在：{key}")
    # 与 get_out 同一口径：published 是公开的；draft/testing 只有作者能碰。
    # 非作者越权时回 404，避免确认 key 是否存在。
    if head.status != "published" and head.owner_id != actor.id:
        raise NotFound(f"配置不存在：{key}")
    if head.status == "disabled":
        raise Conflict(f"配置 {key} 已停用，不能用于新建任务")
```

### Step 5: 路由增加 `status` 参数

`api/src/modules/template_pack/spec_router.py` 的 `list_tags`：

```python
@router.get("/tags", summary="模板标签词表（两级平铺，含每个标签的模板数）")
async def list_tags(
    session: SessionDep,
    actor: TemplatePackReadDep,
    scope: Literal["all", "mine", "published"] = Query(
        default="all", description="计数口径：all / 我的全部状态 / 模板库"
    ),
    status_filter: Literal["published", "testing"] = Query(
        default="published",
        alias="status",
        description="scope=published 时的计数状态",
    ),
) -> ApiResponse[list[TagOut]]:
    return ApiResponse.ok(
        await TagService(session).list_tags(
            actor, scope=scope, status=status_filter
        )
    )
```

`list_published_specs`：

```python
@router.get("/published", summary="模板库：已发布 / 测试中卡片")
async def list_published_specs(
    session: SessionDep,
    actor: TemplatePackReadDep,
    status_filter: Annotated[
        Literal["published", "testing"],
        Query(alias="status", description="已发布 / 测试中"),
    ] = "published",
    keyword: str = Query(default="", max_length=80),
    tag_ids: Annotated[list[str] | None, Query(alias="tagIds")] = None,
    target: Annotated[
        Literal["all", "replacement", "generation"],
        Query(description="按模型声明的替换能力筛：replacement / generation / all"),
    ] = "all",
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100, alias="pageSize"),
) -> ApiResponse[TemplateSpecListOut]:
    return ApiResponse.ok(
        await list_out(
            session,
            actor,
            published_only=True,
            library_status=status_filter,
            keyword=keyword,
            tag_ids=tuple(tag_ids or ()),
            target=target,
            page=page,
            page_size=page_size,
        )
    )
```

### Step 6: 标签计数按状态收窄

`api/src/modules/template_pack/tags.py`：

```python
    async def list_tags(
        self,
        actor: CurrentUser,
        *,
        scope: str = "all",
        status: str = "published",
    ) -> list[TagOut]:
        """词表 + 每个标签的模板数。

        `scope=published` 时必须同时给 `status`：模板库默认只看已发布，
        切到测试中时计数也必须只算测试中，否则会出现“标签写 3、点进去 0 条”。
        """
        ...
        elif scope == "published":
            spec_stmt = spec_stmt.where(TemplateSpec.status == status)
```

### Step 7: 运行测试确认通过

Run:

```bash
cd api && .venv/Scripts/python -m pytest -q \
  tests/test_template_spec_api.py tests/test_template_tags.py tests/test_template_spec_gate.py
```

Expected: 全部 PASS。

### Step 8: 提交

```bash
git add api/src/modules/template_pack/spec_service.py \
  api/src/modules/template_pack/spec_router.py \
  api/src/modules/template_pack/tags.py \
  api/tests/test_template_spec_api.py \
  api/tests/test_template_tags.py
git commit -m "feat(template): 模板库测试中筛选与摘要脱敏"
```

---

## Task 3: 前端接口与查询层

**Files:**
- Modify after contract generation: `studio/src/entities/template-spec/api/spec.api.ts`
- Modify: `studio/src/entities/template-spec/api/spec.queries.ts`
- Test: `studio/src/features/template-library/SpecLibrary.test.tsx`（Task 4 使用新签名）

**Interfaces:**
- Produces:
  - `specApi.published({status?: "published" | "testing", ...})`
  - `specApi.publishTest(key, expectedRevision?)`
  - `specApi.withdraw(key)`
  - `usePublishedSpecs(tagIds, status = "published")`
  - `useTemplateTags(scope, status = "published")`
  - `useSpecMutations().publishTest`
  - `useSpecMutations().withdraw`

### Step 1: 生成契约

先执行：

```bash
cd api && .venv/Scripts/python -m cli export-openapi
```

Expected: `studio/src/shared/api/schema.ts` 中 `TemplateSpecOut.status` 变为：

```ts
status: "draft" | "published" | "testing" | "disabled";
```

### Step 2: 更新 API 客户端

`studio/src/entities/template-spec/api/spec.api.ts`：

```ts
  published: (params: {
    status?: 'published' | 'testing';
    keyword?: string;
    tagIds?: string[];
    page?: number;
    pageSize?: number;
  }) =>
    api.get<TemplateSpecListOut>('/template-specs/published', params, {
      paramsSerializer: REPEATED_ARRAY,
    }),

  publishTest: (key: string, expectedRevision?: number) =>
    api.post<SpecPublishOut>(
      `/template-specs/${key}/publish-test`,
      undefined,
      expectedRevision ? {params: {expectedRevision}} : undefined,
    ),

  withdraw: (key: string) =>
    api.post<TemplateSpecOut>(`/template-specs/${key}/withdraw`),
```

`tags` 增加状态参数：

```ts
  tags: (
    scope: 'all' | 'mine' | 'published' = 'all',
    status: 'published' | 'testing' = 'published',
  ) =>
    api.get<TagOut[]>('/template-specs/tags',
      scope === 'published' ? {scope, status} : {scope}),
```

### Step 3: 更新查询键与 mutations

`studio/src/entities/template-spec/api/spec.queries.ts`：

```ts
export type LibraryStatus = 'published' | 'testing';

export function usePublishedSpecs(
  tagIds: string[] = [],
  status: LibraryStatus = 'published',
) {
  const owner = useSessionStore(s => s.subject.id);
  return useQuery({
    queryKey: [...specKeys.all(owner), 'published', status, tagIds],
    queryFn: () =>
      specApi.published({
        status,
        tagIds: tagIds.length ? tagIds : undefined,
        pageSize: 100,
      }),
    /* 切标签只换筛选，保留上一份结果；切状态是换集合，不能用上一状态的数据顶替。 */
    placeholderData: (previous, previousQuery) =>
      previousQuery?.queryKey[3] === status ? previous : undefined,
  });
}

export function useTemplateTags(
  scope: 'all' | 'mine' | 'published' = 'all',
  status: LibraryStatus = 'published',
) {
  const countStatus = scope === 'published' ? status : null;
  return useQuery({
    queryKey: ['template-specs', 'tags', scope, countStatus],
    queryFn: () => specApi.tags(scope, status),
    staleTime: 30_000,
    /* 切模板库状态时保留标签栏；只有同一 scope 的旧数据才可顶替。 */
    placeholderData: (previous, previousQuery) =>
      previousQuery?.queryKey[2] === scope ? previous : undefined,
  });
}
```

`useSpecMutations` 返回值增加：

```ts
    publishTest: useMutation({
      mutationFn: ({
        key,
        expectedRevision,
      }: {
        key: string;
        expectedRevision?: number;
      }) => specApi.publishTest(key, expectedRevision),
      onSettled: refresh,
    }),
    withdraw: useMutation({mutationFn: specApi.withdraw, onSettled: refresh}),
```

### Step 4: 运行类型检查

Run:

```bash
cd studio && npm run typecheck
```

Expected: PASS。若 `SpecLibrary.tsx` 因为没有使用新参数报错，只需要把调用点改成
`usePublishedSpecs(effectiveTagIds, 'published')` 和
`useTemplateTags('published', 'published')`；Task 4 再接入状态。

### Step 5: 提交

```bash
git add studio/src/shared/api/schema.ts \
  studio/src/entities/template-spec/api/spec.api.ts \
  studio/src/entities/template-spec/api/spec.queries.ts
git commit -m "feat(studio): 模板库状态查询与测试发布接口"
```

---

## Task 4: 模板库「已发布/测试中」筛选与不可用卡片

**Files:**
- Modify: `studio/src/features/template-library/SpecLibrary.tsx:317-907`
- Test: `studio/src/features/template-library/SpecLibrary.test.tsx`

**Interfaces:**
- Consumes: `usePublishedSpecs(tagIds, status)`、`useTemplateTags('published', status)`、`useSessionStore()`。
- Produces: 模板库状态筛选；作者可用 testing；非作者置灰并显示摘要。

### Step 1: 写失败测试

`studio/src/features/template-library/SpecLibrary.test.tsx`：

0. 测试文件顶部导入会话 store：

```ts
import { useSessionStore } from '@/shared/access/session';
```

1. mock 改成记录状态：

```ts
usePublishedSpecs: (tagIds: string[] = [], status: 'published' | 'testing' = 'published') => {
  publishedTagCalls.push(tagIds);
  publishedStatusCalls.push(status);
  const baseItems =
    status === 'testing'
      ? testingState.current
        ? [testingState.current]
        : []
      : [specState.current];
  const items =
    publishedState.emptyWhenFiltered && tagIds.length ? [] : baseItems;
  return {
    data: publishedState.isError ? undefined : {items, total: items.length},
    isLoading: false,
    isError: publishedState.isError,
    error: publishedState.error,
    isFetching: false,
    refetch: publishedState.refetch,
  };
},
useTemplateTags: (_scope?: string, _status?: string) => ({
  data: tagState.current,
  isPending: false,
  isFetching: false,
}),
```

新增 hoisted 状态（同时加进文件顶部的 `vi.hoisted` 解构列表）：

```ts
testingState: {current: null as TemplateSpecOut | null},
publishedStatusCalls: [] as ('published' | 'testing')[],
```

`beforeEach` 里清掉新状态：

```ts
testingState.current = null;
publishedStatusCalls.length = 0;
```

新增测试数据：

```ts
const OTHER_TESTING: TemplateSpecOut = {
  ...SPEC,
  id: 's2',
  key: 'product-testing',
  name: '测试中的商品替换',
  ownerId: 'u2',
  status: 'testing',
  latest: {
    ...SPEC.latest!,
    prompt: '',
    params: {},
    slots: [],
    demoAssetId: null,
  },
  demoAssetId: null,
};
```

新增用例：

```ts
it('默认请求已发布，切到测试中后请求 testing', async () => {
  const user = userEvent.setup();
  renderLibrary();

  expect(publishedStatusCalls.at(-1)).toBe('published');

  await user.click(screen.getByRole('radio', {name: '测试中'}));

  expect(publishedStatusCalls.at(-1)).toBe('testing');
});

it('非作者看到测试中卡片但不能选中/生成', async () => {
  useSessionStore.setState({
    subject: {id: 'u1', name: 'u1', roles: [], permissions: []},
  });
  testingState.current = OTHER_TESTING;
  const user = userEvent.setup();
  renderLibrary();

  await user.click(screen.getByRole('radio', {name: '测试中'}));
  await user.click(screen.getByRole('button', {name: /测试中的商品替换/}));

  expect(screen.getByText('仅作者可测试')).toBeInTheDocument();
  expect(compileMock).not.toHaveBeenCalled();
});

it('作者自己的测试中卡片可以选中', async () => {
  useSessionStore.setState({
    subject: {id: 'u1', name: 'u1', roles: [], permissions: []},
  });
  testingState.current = {...OTHER_TESTING, ownerId: 'u1'};
  const user = userEvent.setup();
  renderLibrary();

  await user.click(screen.getByRole('radio', {name: '测试中'}));
  await user.click(screen.getByRole('button', {name: /测试中的商品替换/}));

  expect(screen.queryByText('仅作者可测试')).not.toBeInTheDocument();
});
```

### Step 2: 运行测试确认失败

Run:

```bash
cd studio && npm test -- src/features/template-library/SpecLibrary.test.tsx
```

Expected: 找不到“测试中”筛选、testing 请求没有发出、卡片没有禁用文案。

### Step 3: 增加状态筛选与选模板守卫

`studio/src/features/template-library/SpecLibrary.tsx`：

- 顶部导入：

```ts
import { useSessionStore } from '@/shared/access/session';
import type { LibraryStatus } from '@/entities/template-spec/api/spec.queries';
```

- 组件 state：

```ts
  const [libraryStatus, setLibraryStatus] = useState<LibraryStatus>('published');
  const currentUserId = useSessionStore(s => s.subject.id);
  const tagsQuery = useTemplateTags('published', libraryStatus);
  const published = usePublishedSpecs(effectiveTagIds, libraryStatus);
  const canUse = useCallback(
    (item: TemplateSpecOut) =>
      item.status !== 'testing' || item.ownerId === currentUserId,
    [currentUserId],
  );
```

- `spec` 自动选中只允许可用项：

```ts
  const spec =
    allItems.find(item => item.key === selectedKey && canUse(item)) ??
    items.find(canUse) ??
    allItems.find(
      item => item.key === lastShownKey.current && canUse(item),
    );
  
```

- 工具栏增加 Segmented（放在搜索框与数量之间），并给工具栏加 `flex-wrap`
  避免窄屏把数量挤出容器：

```tsx
<Segmented
  options={[
    {value: 'published', label: '已发布'},
    {value: 'testing', label: '测试中'},
  ]}
  value={libraryStatus}
  onChange={setLibraryStatus}
  aria-label="模板状态"
/>
```

- 空状态区分：

```tsx
if (items.length === 0 && !hasActiveFilter && !published.isLoading) {
  if (libraryStatus === 'testing') {
    return (
      <EmptyState
        title="还没有测试中的模板"
        action={
          <Button size="sm" variant="secondary" onClick={() => setLibraryStatus('published')}>
            看已发布模板
          </Button>
        }
      />
    );
  }
  return (
    <EmptyState
      title="还没有已发布的模板"
      action={
        <Button size="sm" variant="primary" onClick={() => navigate('/templates/specs')}>
          去模板封装新建
        </Button>
      }
    />
  );
}
```

- 卡片映射在 Step 4 的完整网格代码里给出；选中守卫是
  `disabled ? toast('测试中模板仅作者可测试', 'info') : setSelectedKey(item.key)`。

### Step 4: 切换状态时保留工具栏，不整页闪骨架

当前 `SpecLibrary.tsx:798-806` 的整页 `published.isLoading` early return 会在切换
「已发布/测试中」时把工具栏、筛选和标签栏一起移走。按下面改：

1. 删除 `if (published.isLoading) { return ... }` 这一段。
2. 确认 `:819` 的空状态条件已包含 `!published.isLoading`（Step 3 已写成最终形式）。
3. 网格容器 `:875` 改成“加载中骨架 / 空状态 / 卡片”三选一：

```tsx
        <div className="rounded-2xl bg-canvas/40 p-2.5 shadow-well ring-1 ring-inset ring-line">
          {published.isLoading ? (
            <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
              {Array.from({length: 6}).map((_, index) => (
                <Skeleton key={index} className="h-[360px] rounded-2xl" />
              ))}
            </div>
          ) : items.length === 0 ? (
            <EmptyState
              title="没有符合筛选条件的模板"
              action={
                <Button
                  size="sm"
                  variant="secondary"
                  onClick={() => {
                    setKeyword('');
                    setSelectedTagIds([]);
                  }}
                >
                  清除筛选
                </Button>
              }
            />
          ) : (
            <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
              {items.map(item => {
                const disabled = !canUse(item);
                return (
                  <TemplateCard
                    key={item.key}
                    item={item}
                    disabled={disabled}
                    selected={item.key === spec?.key}
                    onSelect={() => {
                      if (disabled) {
                        toast('测试中模板仅作者可测试', 'info');
                        return;
                      }
                      setSelectedKey(item.key);
                    }}
                    modelLabel={modelLabelOf(item.latest?.model ?? '')}
                    tagLabels={(item.tagIds ?? [])
                      .map(id => tagLabelById.get(id))
                      .filter((label): label is string => !!label)}
                  />
                );
              })}
            </div>
          )}
        </div>
```

4. 标签栏的忙碌态同时看 `isFetching`，并在 Task 3 的
   `useTemplateTags` 上加 `placeholderData: (previous) => previous`，
   切换状态时标签栏不消失、只显示忙碌：

```tsx
<SpecTagBar
  tags={tags}
  selected={selectedTagIds}
  busy={tagsQuery.isPending || tagsQuery.isFetching}
  onChange={setSelectedTagIds}
/>
```

### Step 5: 卡片展示测试中状态与禁用态

`TemplateCard` 增加 `disabled` prop：

```tsx
function TemplateCard({
  item,
  selected,
  onSelect,
  modelLabel,
  tagLabels,
  disabled = false,
}: {
  item: TemplateSpecOut;
  selected: boolean;
  onSelect: () => void;
  modelLabel?: string;
  tagLabels: string[];
  disabled?: boolean;
}) {
```

卡片根按钮：

```tsx
    <button
      type="button"
      onClick={onSelect}
      aria-disabled={disabled}
      onMouseEnter={() => setHovering(true)}
      onMouseLeave={() => setHovering(false)}
      className={cn(
        'group flex flex-col items-stretch rounded-2xl border bg-panel p-1.5 text-left transition-all duration-200',
        selected
          ? 'border-primary bg-primary-soft/20 shadow-pop ring-2 ring-primary/45'
          : 'border-line-soft hover:border-line-strong',
        disabled && 'cursor-not-allowed opacity-60 hover:border-line-soft',
      )}
    >
```

封面左上角增加状态徽标：

```tsx
        {item.status === 'testing' && (
          <span className="absolute left-2 top-2 rounded-pill bg-warn-soft px-1.5 py-0.5 text-micro font-medium text-warn-deep ring-1 ring-inset ring-warn-line">
            测试中
          </span>
        )}
```

卡片底部封装人行下方增加禁用说明：

```tsx
        {disabled && (
          <span className="text-micro text-ink-mute">仅作者可测试</span>
        )}
```

### Step 6: 右栏没有可用模板时给占位

`SpecLibrary.tsx:918` 的 `<aside>` 已经带 `relative`，只需要在它的子节点外层加条件。
**不要复制、不要移动原有 aside 子节点**，按下面三处插入：

1. 在 `<aside ...>` 开标签之后、第一个子节点（`<span aria-hidden ...>`）之前插入：

```tsx
        {spec ? (
          <>
```

2. 在 `</aside>` 之前、最后一个子节点之后插入：

```tsx
          </>
        ) : published.isLoading ? (
          <div className="p-6">
            <Skeleton className="h-[420px] rounded-2xl" />
          </div>
        ) : (
          <div className="p-6">
            <EmptyState
              title="这些模板正在测试中"
              description="只有作者可以填表和生成。"
            />
          </div>
        )}
```

3. 原来的所有 aside 子节点保持原样，全部落在 `spec ? (` 分支里；`spec` 为空时
   不再渲染空表单，也不会有隐藏控件被 Tab 到。

### Step 7: 运行测试与类型检查

Run:

```bash
cd studio && npm test -- src/features/template-library/SpecLibrary.test.tsx
cd studio && npm run typecheck
```

Expected: PASS。

### Step 8: 提交

```bash
git add studio/src/features/template-library/SpecLibrary.tsx \
  studio/src/features/template-library/SpecLibrary.test.tsx
git commit -m "feat(studio): 模板库测试中筛选与只读卡片"
```

---

## Task 5: 封装页状态标签、测试发布、转测试中、正式发布

**Files:**
- Modify: `studio/src/features/template-specs/SpecWorkspace.tsx:175-179`、`:217`、`:398-465`、`:575`、`:1077-1110`、`:1142-1156`、`:1887-1916`、`:2039-2113`、`:1227-1235`
- Test: `studio/src/features/template-specs/SpecWorkspace.test.tsx`

**Interfaces:**
- Consumes: `useSpecMutations().publishTest`、`useSpecMutations().withdraw`。
- Produces: 封装页“测试发布”和“转为测试中”入口；testing 卡片“发布”（正式公开）。

### Step 1: 写失败测试

`studio/src/features/template-specs/SpecWorkspace.test.tsx`：

mock 增加：

```ts
    publishTest: vi.fn(() => Promise.resolve({version: 4, spec: {}})),
    withdraw: vi.fn(() => Promise.resolve({status: 'testing'})),
```

`useSpecMutations` mock 增加：

```ts
    publishTest: {mutateAsync: mutations.publishTest, isPending: false},
    withdraw: {mutateAsync: mutations.withdraw, isPending: false},
```

用例调整/新增：

```tsx
  it('已发布：有「转测试」和「停用」，没有「发布」', () => {
    renderWorkspace([specOf({status: 'published', currentVersion: 2})]);

    const card = cardOf('商品图模板');
    expect(card.getByRole('button', {name: '转测试'})).toBeInTheDocument();
    expect(card.getByRole('button', {name: '停用'})).toBeInTheDocument();
    expect(card.queryByRole('button', {name: '发布'})).not.toBeInTheDocument();
  });

  it('测试中：有「发布」和「停用」，发布按钮提示所有人可见', () => {
    renderWorkspace([specOf({status: 'testing', currentVersion: 2})]);

    const card = cardOf('商品图模板');
    const publish = card.getByRole('button', {name: '发布'});
    expect(publish).toHaveAttribute('title', '正式发布：所有模板库用户可用');
    expect(card.getByRole('button', {name: '停用'})).toBeInTheDocument();
  });

  it('点「转测试」先确认，确认后调用 withdraw', async () => {
    const user = userEvent.setup();
    renderWorkspace([specOf({status: 'published', currentVersion: 2})]);

    await user.click(cardOf('商品图模板').getByRole('button', {name: '转测试'}));
    expect(screen.getByRole('dialog', {name: '转为测试中？'})).toBeInTheDocument();

    await user.click(screen.getByRole('button', {name: '转为测试中'}));
    expect(mutations.withdraw).toHaveBeenCalledWith('spec-1');
  });

  it('编辑页有「测试发布」按钮', async () => {
    const user = userEvent.setup();
    renderWorkspace([specOf({status: 'draft'})]);
    await user.click(cardOf('商品图模板').getByRole('button', {name: '编辑'}));

    expect(screen.getByRole('button', {name: '测试发布'})).toBeInTheDocument();
  });
```

同时把原“已发布：有「发布」和「停用」”用例替换为上面的新断言。

### Step 2: 运行测试确认失败

Run:

```bash
cd studio && npm test -- src/features/template-specs/SpecWorkspace.test.tsx
```

Expected: 找不到“转测试”“测试发布”，testing 卡片的“发布”没有 title，`withdraw` 未调用。

### Step 3: 状态标签与提交动作

`studio/src/features/template-specs/SpecWorkspace.tsx`：

```ts
const STATUS_LABELS: Record<string, string> = {
  draft: '草稿',
  published: '已发布',
  testing: '测试中',
  disabled: '已停用',
};
```

`submit` 动作类型改为：

```ts
const submit = async (
  action: 'validate' | 'save' | 'publish' | 'publishTest',
): Promise<boolean> => {
```

保存后发布分支：

```ts
      const receipt =
        action === 'publishTest'
          ? await publishTest.mutateAsync({
              key: saved.key,
              expectedRevision: saved.revision,
            })
          : await publish.mutateAsync({
              key: saved.key,
              expectedRevision: saved.revision,
            });
```

成功 toast：

```ts
      toast(
        action === 'publishTest'
          ? `已生成测试版 v${receipt.version}；切到模板库「测试中」筛选即可测试`
          : publishUnchanged
            ? `已发布 v${receipt.version}`
            : `已发布 v${receipt.version}；发布期间的新输入还未提交`,
        'success',
      );
```

组件解构增加：

```ts
  const {
    validate,
    save,
    refreshRevision,
    publish,
    publishTest,
    withdraw,
    disable,
    remove,
    restore,
  } = useSpecMutations();
```

`busy` 增加：

```ts
    publishTest.isPending ||
    withdraw.isPending ||
```

吸顶栏按钮增加“测试发布”（放在“保存并发布”前）：

```tsx
            <Button
              variant="secondary"
              disabled={busy}
              onClick={() => void submit('publishTest')}
            >
              测试发布
            </Button>
            <Button variant="primary" disabled={busy} onClick={() => void submit('publish')}>
              保存并发布
            </Button>
```

### Step 4: 卡片动作与撤回确认

`SpecCard` 参数解构增加：

```tsx
  onPublish,
  onWithdraw,
  onDisable,
```

props 类型增加：

```ts
  onPublish: () => void;
  onWithdraw: () => void;
```

父组件状态与确认：

```ts
  const [withdrawingSpec, setWithdrawingSpec] = useState<TemplateSpecOut | null>(null);

  const confirmWithdraw = () => {
    const item = withdrawingSpec;
    if (!item) return;
    withdraw
      .mutateAsync(item.key)
      .then(() => {
        toast(`已转为测试中：${item.name}`, 'success');
        setWithdrawingSpec(null);
      })
      .catch(fail);
  };
```

卡片映射传入：

```tsx
                onWithdraw={() => setWithdrawingSpec(item)}
```

`SpecCard` 底部动作按状态切换：

```tsx
        ) : (
          <>
            <Button
              size="sm"
              className="text-primary hover:border-primary-line hover:bg-primary-soft hover:text-primary-deep"
              onClick={onEdit}
            >
              编辑
            </Button>
            {item.status === 'published' ? (
              <>
                <Button size="sm" disabled={busy} onClick={onWithdraw}>
                  转测试
                </Button>
                <Button
                  size="sm"
                  className="hover:border-warn-line hover:bg-warn-soft hover:text-warn-deep"
                  disabled={busy}
                  onClick={onDisable}
                >
                  停用
                </Button>
              </>
            ) : (
              <>
                <Button
                  size="sm"
                  disabled={busy}
                  onClick={onPublish}
                  title={
                    item.status === 'testing'
                      ? '正式发布：所有模板库用户可用'
                      : undefined
                  }
                >
                  {item.status === 'disabled' ? '启用' : '发布'}
                </Button>
                {item.status === 'testing' && (
                  <Button
                    size="sm"
                    className="hover:border-warn-line hover:bg-warn-soft hover:text-warn-deep"
                    disabled={busy}
                    onClick={onDisable}
                  >
                    停用
                  </Button>
                )}
              </>
            )}
```

在原“移进回收站”确认框后增加：

```tsx
        <ConfirmDialog
          open={withdrawingSpec !== null}
          title="转为测试中？"
          description={`「${withdrawingSpec?.name ?? ''}」会立即从其他人的模板库中移除，作者仍可继续测试。`}
          details={[
            {label: '模板', value: withdrawingSpec?.name ?? '—'},
            {label: '影响', value: '其他用户无法再填表或生成'},
            {label: '作者', value: '仍可在模板库「测试中」筛选下使用'},
          ]}
          notice="不会新增版本；之后点「正式发布」即可恢复所有人可用。"
          noticeTone="warn"
          confirmTone="danger"
          confirmLabel="转为测试中"
          onCancel={() => setWithdrawingSpec(null)}
          onConfirm={confirmWithdraw}
        />
```

### Step 5: 发布成功文案按状态区分

父组件 `onPublish` 的 toast 改为：

```tsx
                      toast(
                        item.status === 'disabled'
                          ? `已启用 ${item.name}`
                          : item.status === 'testing'
                            ? `已正式发布 ${item.name} v${result.version}`
                            : `已发布 ${item.name} v${result.version}`,
                        'success',
                      ),
```

### Step 6: 运行测试与类型检查

Run:

```bash
cd studio && npm test -- src/features/template-specs/SpecWorkspace.test.tsx
cd studio && npm run typecheck
```

Expected: PASS。

### Step 7: 提交

```bash
git add studio/src/features/template-specs/SpecWorkspace.tsx \
  studio/src/features/template-specs/SpecWorkspace.test.tsx
git commit -m "feat(studio): 封装页测试发布与转测试中"
```

---

## Task 6: 契约、文档与回归验证

**Files:**
- Generated: `api/docs/openapi.json`、`api/docs/API.md`、`studio/src/shared/api/schema.ts`、`studio/src/shared/api/permissions.ts`
- Modify: `docs/TEMPLATE_SPEC.md`、`docs/TEMPLATE_LIBRARY_V2.md`
- Test: `api/tests/test_openapi_contract.py`

### Step 1: 更新手写文档

`docs/TEMPLATE_SPEC.md`：

- 状态表增加 `testing`：

```markdown
| `status` | `draft / published / testing / disabled`（`testing` = 有冻结版本，仅作者可测试；`disabled` 是下架，不清历史） |
```

- 契约表增加：

```markdown
| `POST` | `/template-specs/{key}/publish-test` | 冻结测试版本；只有作者能编译/生成 |
| `POST` | `/template-specs/{key}/withdraw` | 已发布 → 测试中；立即取消其他人的使用资格，不新增版本 |
| `GET` | `/template-specs/published?status=published\|testing` | 模板库卡片；默认 `published` |
```

- 可见范围补一句：

```markdown
非作者在 `status=testing` 下只拿到卡片摘要：不含 `draft`、`prompt`、`slots`、`params`
与不可读封面；详情与 `compile` 仍返回 404。
```

`docs/TEMPLATE_LIBRARY_V2.md`：

```markdown
模板库状态筛选只有「已发布 / 测试中」，默认已发布。测试中卡片对所有登录用户可见，
但只有作者能填表、编译、生成；其他用户点选时只看到“仅作者可测试”。
```

### Step 2: 重新生成契约

Run:

```bash
cd api && .venv/Scripts/python -m cli export-openapi
```

Expected: 生成 `api/docs/openapi.json`、`api/docs/API.md`、`studio/src/shared/api/schema.ts`；
`permissions.ts` 无变化（没有新增权限码）。

### Step 3: 契约守卫

Run:

```bash
cd api && .venv/Scripts/python -m pytest -q tests/test_openapi_contract.py
```

Expected: PASS。若失败，重新执行 Step 2，不要手改生成文件。

### Step 4: 后端回归

Run:

```bash
cd api && .venv/Scripts/python -m pytest -q \
  tests/test_template_spec_api.py \
  tests/test_template_tags.py \
  tests/test_template_spec_gate.py \
  tests/test_template_publish_visibility.py
```

Expected: 全部 PASS。

### Step 5: 前端回归

Run:

```bash
cd studio && npm test -- \
  src/features/template-library/SpecLibrary.test.tsx \
  src/features/template-specs/SpecWorkspace.test.tsx
cd studio && npm run typecheck
```

Expected: 全部 PASS。

### Step 6: 手工验收

1. 作者 A 在封装页保存并点“测试发布”：成功提示引导到模板库「测试中」。
2. 模板库默认「已发布」看不到该模板；切「测试中」能看到，A 可正常填表、生成。
3. 用户 B 切「测试中」能看到卡片，但卡片置灰、显示“仅作者可测试”；点击只弹提示，不进入填表。
4. B 用接口直接调 `compile` / 详情，得到 404。
5. A 对已发布模板点“转测试”：确认后 B 在「已发布」中消失；A 仍可在「测试中」使用。
6. A 点“正式发布”：B 重新在「已发布」看到完整模板；若模板含私有固定素材，正式发布被 400 拦住。

### Step 7: 提交

```bash
git add api/docs/openapi.json api/docs/API.md \
  studio/src/shared/api/schema.ts studio/src/shared/api/permissions.ts \
  docs/TEMPLATE_SPEC.md docs/TEMPLATE_LIBRARY_V2.md \
  docs/superpowers/plans/2026-12-05-template-testing-state.md
git commit -m "docs(template): 补充测试中状态契约与实施计划"
```

---

## 3. 计划自检

- [x] 没有新增数据库列/迁移。
- [x] 模板库只有 `已发布 / 测试中` 两个筛选项，默认已发布。
- [x] 非作者 testing 卡片只返回摘要，不返回提示词、槽位、参数、不可读封面。
- [x] 非作者 `compile` 与详情 404；作者可测试。
- [x] 已发布转测试中不新增版本、不重新校验。
- [x] 测试发布允许作者私有固定素材；正式发布仍要求全员可读。
- [x] 权限复用 `template_pack:publish`，无新增权限码。
- [x] 标签计数跟随模板库状态筛选。
- [x] 生成契约与文档已列入 Task 6。

---

## 7. 手工验收（2026-12-07）

六条手工验收已在隔离环境里逐条跑完（真实前后端 + 真实浏览器，A/B 两个账号）：
结果、证据与抓到的一处 UI 缺陷记在
[TEMPLATE_TESTING_ACCEPTANCE_2026-12-07.md](../TEMPLATE_TESTING_ACCEPTANCE_2026-12-07.md)。

一条口径更正：Task 6 Step 6 第 3 条写的是「点击只弹提示」，
**实测实现是按钮 disabled、直接点不动**，并没有提示弹窗 —— 行为比计划描述更严格，
但这句话与实现对不上。

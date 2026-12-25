# 模板封装 HTTP 接口文档

> 2026-12-25 · 面向调用方（脚本 / 第三方集成）
>
> 目标：**只靠 HTTP 接口**完成 鉴权 → 创建模板 → 添加插槽 → 填充内容 → 发布测试 → 编译 → 提交生成 → 正式发布。
>
> 字段以实际契约为准（`apps/workbench/api/src/modules/template_pack/spec_schema.py`、`spec_router.py`）；示例链路已用真实接口逐跑通（validate → 保存 → 发布测试 → compile → 创建任务 → 正式发布）。

## 0. 基本约定

| 项 | 说明 |
|---|---|
| BASE_URL | `http://<host>:8080/api/v1`（端口以部署为准） |
| 请求格式 | JSON（上传素材为二进制流，见 2.2） |
| 字段命名 | 全部 **camelCase**：`minCount`、`maxCount`、`assetId`、`slotValues`… 请求体拒绝未声明的键（`extra=forbid` → **422**），拼错键名不会静默忽略 |
| 响应信封 | 成功 `{"code":0,"message":"OK","data":...}`；失败 `{"code":<非0>,"message":"...","details":...}`，HTTP 状态码同步语义（400 / 401 / 403 / 404 / 409 / 422 / 429） |
| 时间 | 一律 UTC ISO 8601 |
| 鉴权 | 除 `POST /identity/login` 外，都要带 `Authorization: Bearer <accessToken>` |

### 0.1 鉴权

```bash
# 1) 登录换 token
curl -s -X POST "$BASE/identity/login" -H "Content-Type: application/json" \
  -d '{"username":"<你的账号>","password":"<密码>"}'
# 响应 data 关键字段：accessToken / tokenType(Bearer) / expiresIn(秒) / refreshToken / refreshExpiresIn
```

后续请求头：`Authorization: Bearer <accessToken>`。

- 过期用 `POST /identity/refresh`，body `{"refreshToken":"..."}`，响应同登录。
- 当前账号与权限：`GET /identity/me`。

### 0.2 需要哪些权限点

封装的写权限沿用 `template_pack:read / create / publish`（没有新增权限码）：

| 操作 | 权限点 |
|---|---|
| 详情 / 列表 / `compile` | `template_pack:read` |
| `POST /template-specs`（保存）、`POST /template-specs/validate`、标签管理 | `template_pack:create` |
| `publish` / `publish-test` / `withdraw` / `disable` / `DELETE` / `restore` | `template_pack:publish` |
| `GET /models`（查模型目录） | `catalog:read` |
| 上传素材（`/library/source-videos`、`/library/assets/upload`） | `library:create` |
| 标签列表 `GET /library/tags` | `library:read` |
| 把素材设为案例（正式发布前公开固定素材）`POST /library/assets/{id}/purpose` | `library:update` + `library:case:write` |
| 用模板测试生成：视频 `POST /tasks` / 图片 `POST /generations/image` | `task:create` / `image:create`（看结果：`task:read` / `image:read`） |

> 超管账号默认具备全部权限。自动化账号建议让管理员在「用户与权限」里建一个角色，授予上表权限码后分配给该账号；缺权限返回 403。

## 1. 全流程一览

| 步骤 | 接口 | 说明 |
|---|---|---|
| ① 鉴权 | `POST /identity/login` | 拿 `accessToken` |
| ② 准备素材 | `POST /library/source-videos`（视频）、`POST /library/assets/upload`（图/音/文） | 拿 `assetId`；正式发布要公开的素材再调 `POST /library/assets/{id}/purpose` |
| ③ 准备槽位标签 | `POST /library/tags` / `GET /library/tags` | 用户填写的图片/视频槽位必须带 `tagIds`（发布闸） |
| ④ 查模型 | `GET /models?capability=video`（或 `image`） | 拿 `id` 与 `paramSchema`；`params` 的键只能来自它 |
| ⑤ 创建模板 | `POST /template-specs` | 第一次保存即建草稿，返回 `revision` |
| ⑥ 添加插槽 + 填充内容 | **再次** `POST /template-specs`（整份提交，带 `revision`） | **没有单独的"加槽位 / 填提示词"接口**：草稿是整份读写，改 `slots`、`prompt`、`params` 后重新提交整份 `TemplateSpecIn` |
| ⑦ 预检（可选、推荐） | `POST /template-specs/validate` | 与正式发布同一把尺，不落库 |
| ⑧ 发布测试 | `POST /template-specs/{key}/publish-test?expectedRevision=N` | 冻结为测试版本（`status=testing`），仅作者可编译/生成 |
| ⑨ 编译 | `POST /template-specs/{key}/compile` | 用使用者的 `slotValues` 展开成提示词 / 参数 / 参考素材列表 |
| ⑩ 提交测试生成 | 视频 `POST /tasks` / 图片 `POST /generations/image` | 按 ⑨ 的结果提交；带 `templateKey` 等只做统计 |
| ⑪ 正式发布 | `POST /template-specs/{key}/publish?expectedRevision=N` | 固定素材 / 展示案例须所有登录用户可读（见 `5） |

## 2. 端到端示例（可直接照抄）

```bash
BASE="http://127.0.0.1:8080/api/v1"
TOKEN="<登录返回的 data.accessToken>"
AUTH="Authorization: Bearer $TOKEN"
```

### 2.1 登录

```bash
curl -s -X POST "$BASE/identity/login" -H "Content-Type: application/json" \
  -d '{"username":"admin","password":"<密码>"}'
```

### 2.2 上传素材（拿 assetId）

视频（模板原片）走 `/library/source-videos`；图片 / 音频 / 文本走 `/library/assets/upload?kind=...`。**body 是文件二进制流**，不是 multipart：

```bash
# 视频（origin=template_source）
curl -s -X POST "$BASE/library/source-videos?filename=clip.mp4" \
  -H "$AUTH" -H "Content-Type: application/octet-stream" --data-binary @clip.mp4
# → {"code":0,"message":"OK","data":{"id":"<VIDEO_ID>", ...}}

# 图片
curl -s -X POST "$BASE/library/assets/upload?filename=product.png&kind=image" \
  -H "$AUTH" -H "Content-Type: application/octet-stream" --data-binary @product.png
# → data.id 即 <IMAGE_ID>
```

**公开固定素材（正式发布需要）**：上传默认仅自己可见。正式发布的固定槽位素材 / 展示案例必须**所有登录用户可读**——把它们设为模板案例即可（图片/视频可用，需 `library:update` + `library:case:write`）：

```bash
curl -s -X POST "$BASE/library/assets/$VIDEO_ID/purpose" \
  -H "$AUTH" -H "Content-Type: application/json" -d '{"purpose":"case"}'
curl -s -X POST "$BASE/library/assets/$IMAGE_ID/purpose" \
  -H "$AUTH" -H "Content-Type: application/json" -d '{"purpose":"case"}'
```

（也可以走资产库共享流程设为团队可见；只做「发布测试」时不要求公开，作者自己能读即可。）

### 2.3 建一个槽位候选标签（拿 tagId）

用户填写的图片/视频槽位必须圈至少一个标签 `tagIds`，发布时才校验：

```bash
curl -s -X POST "$BASE/library/tags" -H "$AUTH" -H "Content-Type: application/json" \
  -d '{"name":"产品图"}'
# → data.id 即 <TAG_ID>；也可用 GET /library/tags?kind=image 查已有标签 id
```

### 2.4 查模型目录

```bash
curl -s "$BASE/models?capability=video" -H "$AUTH"
```

返回 `data.items[]`：`id`、`label`、`capability`（`video`/`image`）、`paramSchema`、`maxReferences`、`referenceKinds`、`allowedModels`…（后续字段以实际版本为准）。
例：视频模型 `libtv-wan3.0` 的 `paramSchema` 声明了 `durationSec`（2–30，默认 5）、`aspectRatio`（`9:16`/`16:9`/`1:1`）、`resolution`（`480P`/`720P`/`1080P`）、`billingMode`（`userSelectable`，作者不要写进 `params`）。
> 模型以 `GET /models` 的返回为准；已下线模型（如 2026-12-25 下线的 `grsai_video-wan-3.0`）不会出现在目录里，写进模板会被拒。

### 2.5 第 1 次保存：创建草稿（还没有插槽）

`POST /template-specs` 成功返回 **200**（不是 201），`data` 是 `TemplateSpecOut`（含 `revision` / `status` / `fingerprint`）。

```bash
curl -s -X POST "$BASE/template-specs" -H "$AUTH" -H "Content-Type: application/json" -d '{
  "key": "my-product-template",
  "name": "产品参考视频模板",
  "model": "libtv-wan3.0",
  "prompt": "写实短视频（草稿）",
  "slots": []
}'
# → data.revision = 1，data.status = "draft"
```

### 2.6 第 2 次保存：添加插槽 + 填充内容（带 revision）

**"添加插槽"和"填充内容"就是修改整份草稿再保存**：把 `slots` 加上两格，`prompt` 换成正式文案，`params` 填好；带上一步拿到的 `revision`（防并发覆盖，过期返回 409）。

```bash
curl -s -X POST "$BASE/template-specs" -H "$AUTH" -H "Content-Type: application/json" -d '{
  "key": "my-product-template",
  "name": "产品参考视频模板",
  "description": "固定原片 + 用户产品图",
  "model": "libtv-wan3.0",
  "params": {"durationSec": 5, "aspectRatio": "9:16", "resolution": "720P"},
  "prompt": "写实短视频，9:16 竖屏。参考 {{slot:product}} 中的产品，结合 {{slot:source}} 原片镜头生成全新画面。",
  "slots": [
    {
      "key": "source", "type": "video", "binding": "fixed",
      "assetId": "<VIDEO_ID>", "minCount": 1, "maxCount": 1,
      "position": 0, "label": "原片"
    },
    {
      "key": "product", "type": "image", "binding": "user",
      "tagIds": ["<TAG_ID>"], "minCount": 1, "maxCount": 1,
      "position": 1, "label": "产品图"
    }
  ],
  "revision": 1
}'
# → data.revision = 2
```

说明：`source` 是固定视频槽位（作者钉死原片）；`product` 是用户必填的图片槽位（带候选标签）。`prompt` 用 `{{slot:product}}` / `{{slot:source}}` 引用槽位，编译时由后端展开成实际编号。

### 2.7 预检（可选）

```bash
curl -s -X POST "$BASE/template-specs/validate" -H "$AUTH" -H "Content-Type: application/json" \
  -d '{ ...与 2.6 相同的 JSON，但去掉 "revision" 字段... }'
# → data = {"valid": true, "fingerprint": "64位摘要"}
```

预检与正式发布是同一把尺（固定素材全员可读、模型存在、槽位/提示词引用合法…），只是不落库。

### 2.8 发布测试

```bash
curl -s -X POST "$BASE/template-specs/my-product-template/publish-test?expectedRevision=2" \
  -H "$AUTH"
# → data = {"version": 1, "spec": {..., "status": "testing", "currentVersion": 1, ...}}
```

测试发布把当前草稿冻结成版本 `1`，但**只有作者能编译 / 生成**；其他账号在模板库里只看到卡片摘要。`expectedRevision` 可选，建议传保存时拿到的 `revision`。

### 2.9 编译：填入使用者的素材

```bash
curl -s -X POST "$BASE/template-specs/my-product-template/compile" \
  -H "$AUTH" -H "Content-Type: application/json" -d '{
    "model": "libtv-wan3.0",
    "slotValues": {"product": ["<PRODUCT_IMAGE_ID>"]}
  }'
```

实际返回示例：

```json
{
  "code": 0, "message": "OK",
  "data": {
    "version": 1,
    "model": "libtv-wan3.0",
    "prompt": "写实短视频，9:16 竖屏。参考 {{Mixed 2}} 中的产品，结合 {{Mixed 1}} 原片镜头生成全新画面。",
    "params": {"durationSec": 5, "aspectRatio": "9:16", "resolution": "720P"},
    "referenceLibraryIds": ["<VIDEO_ID>", "<PRODUCT_IMAGE_ID>"],
    "textLibraryIds": [],
    "frameReferenceIds": [],
    "slots": [
      {"key": "source", "tokens": ["{{Mixed 1}}"], "assetIds": ["<VIDEO_ID>"]},
      {"key": "product", "tokens": ["{{Mixed 2}}"], "assetIds": ["<PRODUCT_IMAGE_ID>"]}
    ]
  }
}
```

- `slotValues`：`{槽位 key: [assetId…]}`。固定槽位自动带入；用户必填槽位必须给；每槽 1 张（一槽一张），总数 ≤ 10。
- `model` 必须属于该模板允许的清单（固定 `model` ∪ `allowedModels`），不传用固定模型；`version` 不传用当前版本 `currentVersion`。
- 出参只是「模板层」结果，**不是**任何生成接口的请求体，要按下节摊平后提交。

### 2.10 提交测试生成

**视频模型** → `POST /tasks`（成功 **201**，返回 `data.id` / `data.status`）：

```bash
curl -s -X POST "$BASE/tasks" -H "$AUTH" -H "Content-Type: application/json" -d '{
  "title": "产品模板测试",
  "prompt": "写实短视频，9:16 竖屏。参考 {{Mixed 2}} 中的产品，结合 {{Mixed 1}} 原片镜头生成全新画面。",
  "model": "libtv-wan3.0",
  "durationSec": 5,
  "aspectRatio": "9:16",
  "referenceLibraryIds": ["<VIDEO_ID>", "<PRODUCT_IMAGE_ID>"],
  "textLibraryIds": [],
  "frameReferenceIds": [],
  "params": {"resolution": "720P"},
  "templateKey": "my-product-template",
  "templateVersion": 1,
  "templateName": "产品参考视频模板"
}'
```

摊平规则（与看板统计口径一致）：

| compile 出参 | POST /tasks（视频） | POST /generations/image（图片） |
|---|---|---|
| `prompt` | `prompt` | `prompt` |
| `model` | `model` | `model` |
| `params` 中的顶层键 | `durationSec` / `aspectRatio` / `stylePreset` / `billingMode` 提到顶层 | `size` / `count` 提到顶层 |
| `params` 其余键 | 放进 `params` | 放进 `params` |
| `referenceLibraryIds` / `textLibraryIds` / `frameReferenceIds` | 同名字段 | `referenceLibraryIds` / `textLibraryIds` |
| — | `templateKey` / `templateVersion` / `templateName`（模板身份，只做统计） | 同左 |

- 查看结果：`GET /tasks/{task_id}`（视频，看 `status` / `outputUrl` 等）或 `GET /images?job={id}`（图片）。
- 提交任务需要 `task:create`（视频）/ `image:create`（图片）；生成是真的会花钱/积分，请先确认模型与参数。

### 2.11 正式发布

```bash
curl -s -X POST "$BASE/template-specs/my-product-template/publish?expectedRevision=2" \
  -H "$AUTH"
# → data = {"version": 1, "spec": {..., "status": "published", ...}}
```

正式发布要求：固定槽位素材、展示案例（`demoAssetId`）**所有登录用户可读**（即 2.2 里设成 `purpose=case` 或团队可见）。不满足会 400，并指出是哪条素材；「发布测试」放宽为只要求作者可读。

## 3. TemplateSpecIn（草稿整份内容）

字段名必须 camelCase；多传 / 拼错键 → 422。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `key` | string | 是 | 模板身份，正则 `^[a-z][a-z0-9_-]{0,39}$`。同 key 重复保存是编辑；**被其他账号占用**返回 409；在回收站里的 key 不能直接新建（先 restore 或换 key） |
| `name` | string | 是 | 1–160 字 |
| `description` | string | 否 | ≤2000 字 |
| `model` | string | 是 | 模型 id（`GET /models` 里公开、未下线的模型） |
| `allowedModels` | string[] | 否 | 使用者可选的其它模型 id，最多 10 个，不可重复/为空；每款都必须存在且能承接本模板的参数与参考素材（预检/发布校验） |
| `params` | object | 否 | 传给模型的作者参数默认值；**键必须在该模型 `paramSchema` 内**；标了 `userSelectable` 的键（如 `billingMode`）不能由作者写入，否则预检/发布 400 |
| `prompt` | string | 是 | 提示词全文 1–20000 字（草稿上限）；**发布/预检上限**按能力：视频 7000、图片 2000（编译后展开的成品也会再查一次） |
| `slots` | SpecSlotIn[] | 否 | 0–20 个槽位（0 个 = 纯提示词模板），见 `4 |
| `groups` | {key,label}[] | 否 | 封装容器名字（`key` 对应 `slots[].group`）；可不传 |
| `attributes` | object<string,string> | 否 | 扩展属性（历史替换链遗留，普通模板不用传） |
| `demoAssetId` | string \| null | 否 | 展示案例（图片或视频资产 id）；正式发布须全员可读 |
| `frameCandidateCount` | int | 否 | 每个帧槽生成几张候选帧，3–5，默认 3（无帧模板不用传） |
| `frameImageModel` | string | 否 | 帧替换生图模型 id（有帧槽时必填且要有 `maxReferences ≥ 2`） |
| `revision` | int | 否 | 乐观锁：传了就必须等于当前 `revision`，否则 409（返回 `currentRevision`） |

- `randomPrompt` 已下线：**不要传**，非空会 400。
- 内容的指纹只由这些字段决定；同 key 同内容重复保存是幂等的（不涨 `revision`、不产生新版本）。改了任意内容才 `revision + 1`。
- 只有模板作者（`ownerId`）能保存 / 发布 / 修改；其他账号操作返回 409（"配置属于其他用户"）。

## 4. SpecSlotIn（槽位）字段与约束

### 4.1 字段

| 字段 | 类型 | 默认 | 说明 |
|---|---|---|---|
| `key` | string | — | 必填，正则 `^[a-z][a-z0-9_]{0,39}$`；版本内唯一；提示词里用 `{{slot:key}}` 引用 |
| `type` | `image \| video \| audio \| text` | — | 必填；要什么素材 |
| `binding` | `fixed \| user` | `user` | `fixed`：作者钉死（必须给 `assetId`）；`user`：使用者填（不能给 `assetId`） |
| `refMode` | `mixed \| attachment` | `mixed` | `mixed` 参与 `{{Mixed N}}` 视觉编号；`attachment` 是附加输入、不占号 |
| `minCount` | int | 1 | 只有 `0`（可选）/ `1`（必填） |
| `maxCount` | int | 1 | 恒为 `1`（一槽一张，传 >1 会 422） |
| `label` | string | "" | ≤80 字，展示名 |
| `assetId` | string\|null | null | `binding=fixed` 时必填（在库、可读的资产 id）；`binding=user` 必须为空/null |
| `position` | int | 0 | 排序 / 编号顺序；版本内唯一，按 0,1,2… 连续排 |
| `tagIds` | string[] | [] | 候选集标签（资产库标签 id，≤20 个）；**用户填的图片/视频槽位发布前必须至少给一个**（草稿阶段可先空着） |
| `filledText` | string | "" | 选中时文案（≤2000）：仅**可选槽位**可写；为空则直接插编号 |
| `emptyText` | string | "" | 未选时文案（≤2000）：仅**可选槽位**被提示词引用时必须给，见规则 |
| `emptyTextFromAnchor` | bool | false | 未选时文案来自正文框选段；API 调用方在给可选槽位写 `emptyText` 时置 `true`（否则预检/发布 400） |
| `group` | string | "" | 封装容器 key（空 = 独立槽位）；同组槽位必须相邻，且成员只能是 `user` 的 `image/video` |
| `frame` | object\|null | null | 帧插槽元数据：`{videoSlotKey,timeSec,targetSlotKeys[],prompt}`；非空即帧槽（最多 3 个） |

### 4.2 保存 / 预检 / 发布时的关键规则

- `type=audio` 与 `type=text` 必须是 `refMode=attachment`（不占视觉编号）。
- 槽位 `key` 唯一、`position` 唯一且连续；最多 20 个槽位；提示词里引用的槽位必须存在（`{{slot:gone}}` 在保存/预检就 400）。
- **必填的用户槽位**（`binding=user`、`refMode=mixed`、`minCount≥1`）必须在**提示词正文**里被引用（如 `{{slot:product}}`），否则预检/发布 400（"是必填的，但提示词里没有引用它"）。固定槽位（`binding=fixed`）不强制引用，但通常也在正文点一句。
- 必填槽位（`minCount≥1`）**不能**写 `filledText` / `emptyText`（400）。
- 可选槽位（`minCount=0`）：
  - 正文里单个 `{{slot:key}}` 至多一处（那个位置就是它的插入点）；会被引用就必须写 `emptyText`（未选时文案），并把 `emptyTextFromAnchor` 置 `true`；
  - `filledText` 可引用自己或「必定有素材」的槽位（必填/固定）；`emptyText` 不能引用自己，只能引用必定有素材的槽位，且不能引用文本/音频槽。
- `type=text` 不占视觉编号；使用者填的文本经 `compile` 产出 `textLibraryIds`（`{{Text N}}`），由执行层注入正文。
- **帧槽**（`frame` 非空）：`type=image`、`binding=user`、`refMode=mixed`、`minCount=1`、`maxCount=1`、`group=""`，且不能写两段文案；`videoSlotKey` 指向一个 `binding=fixed` 的视频槽；`targetSlotKeys` 指向 `binding=user` 的图片槽（这些目标槽必须 `minCount=1`）；`timeSec ≥ 0` 且不超视频时长；`prompt` ≤500 字。帧槽免圈标签；有帧槽的模板 `frameImageModel` 必须可用且 `maxReferences≥2`，模板模型必须都是视频模型。
- 封装容器（`group`）：成员必须相邻；只能是 `binding=user` 的 `image/video`；容器名放在 `groups`（可不传，缺省显示「封装槽位 N」）。

## 5. 发布测试 vs 正式发布

状态机：`draft → testing → published → disabled`（`delete` 是独立的软删 `deletedAt`，可在 `/trash` 里 `restore`）。

| 动作 | 接口 | 状态变化 | 关键差异 |
|---|---|---|---|
| 保存草稿 | `POST /template-specs` | 新建 `draft`；已发布的模板编辑后仍是已发布状态，**改完要重新发布** | 草稿阶段校验较宽 |
| 发布测试 | `POST /template-specs/{key}/publish-test` | → `testing`（冻结新版本） | 放宽闸门：固定素材 / 展示案例只需**作者可读**；只有作者能读全量内容、`compile`、生成；别人的模板库只看到卡片摘要 |
| 正式发布 | `POST /template-specs/{key}/publish` | → `published` | 严格闸门：固定素材 / 展示案例须**所有登录用户可读**（设 `purpose=case` 或团队可见）；首次公开时写 `firstPublishedAt`（也是用量看板「封装」页签统计的区间依据） |
| 撤回测试 | `POST /template-specs/{key}/withdraw` | `published → testing` | 立即取消其他人的使用资格；不新增版本、不重新校验（紧急撤回） |
| 下架 | `POST /template-specs/{key}/disable` | → `disabled` | 历史版本保留；`compile` 返回 409（不能用于新建任务） |
| 移入回收站 | `DELETE /template-specs/{key}` | `deletedAt` 置位 | 软删、可恢复；列表 / 模板库看不到 |
| 从回收站恢复 | `POST /template-specs/{key}/restore` | 清 `deletedAt` | 恢复后按原状态继续 |

- 同一份草稿重复发布（内容指纹没变）是幂等的：版本号不变、不新增快照；改了内容再发布才产生新版本 `currentVersion + 1`。
- **发布即冻结**：`template_spec_versions` 只插入不更新；模板身份 `key` 发布后不可改名。
- 只有作者能发布 / 撤回 / 下架 / 删除 / 恢复（还都需要 `template_pack:publish`）。
- 发布测试 / 正式发布都建议带 `?expectedRevision=<保存后的 revision>`，别人改过草稿时返回 409，避免发出去不是自己看的那版。

## 6. compile 编译契约（POST /template-specs/{key}/compile）

请求（`SpecCompileIn`，不落库、不产生任务）：

| 字段 | 类型 | 说明 |
|---|---|---|
| `version` | int\|null | 用哪个发布版本；不传 = `currentVersion` |
| `model` | string\|null | 使用者选的模型，必须在该版本允许清单（固定 `model` ∪ `allowedModels`）里；不传 = 固定模型 |
| `slotValues` | `{slotKey: string[]}` | 使用者填的素材 id：固定槽位自动带；用户必填槽位必须给；每槽 1 个；总数 ≤10 |
| `frameSelections` | `{frameSlotKey: candidateId}` | 帧槽选中的候选帧（仅帧模板） |
| `slotTextOverrides` | `{slotKey: string}` | 使用者改写可选槽位的「未选时文案」（仅对可选且被引用的槽位有效） |
| `useRandomPrompt` | bool | 随机档：模型改写可选槽位的「未选时文案」（不传 = 均衡档） |
| `paramOverrides` | object | 使用者对 `userSelectable` 参数的选择（如 `billingMode`），仅进编译结果，不改模板 |

出参（`SpecCompileOut`）：

| 字段 | 说明 |
|---|---|
| `version` / `model` | 实际使用的版本号与模型 id |
| `prompt` | 展开后的提示词（`{{slot:key}}` 已替换为实际编号 `{{Mixed N}}`；长度按所选模型能力再判一次上限） |
| `params` | 参数（模板 `params` + 模型默认值 + `paramOverrides`） |
| `referenceLibraryIds` | 按编号顺序的参考素材 id（固定槽 + 用户填的） |
| `textLibraryIds` | 文本槽的文本资产 id，按 `{{Text N}}` 顺序 |
| `frameReferenceIds` | 帧槽选中的候选帧 id |
| `slots` | 每个槽位的 `tokens`（编号）与 `assetIds`（给界面画角标用） |

可见性：`published` 模板所有有 `template_pack:read` 的账号可编译；`draft` / `testing` 只有作者可编译（非作者 404）；`disabled` 返回 409。

## 7. 完整接口清单

### 7.1 模板规格（前缀 `/template-specs`）

| 方法 | 路径 | 作用 | 权限 |
|---|---|---|---|
| POST | `/validate` | 预检（与正式发布同一口径，不落库），返回 `{valid, fingerprint}` | template_pack:create |
| POST | `""`（即 `/template-specs`） | 保存草稿（同内容幂等；`revision` 冲突 409），返回 `TemplateSpecOut`（200） | template_pack:create |
| GET | `""` | 本人可见的规格列表（`status` / `keyword` / `tagIds` / 分页） | template_pack:read |
| GET | `/{key}` | 详情（含 `draft` 与 `latest` 最近发布版本） | template_pack:read |
| POST | `/{key}/publish?expectedRevision=` | 正式发布：草稿冻结为新版本，返回 `{version, spec}` | template_pack:publish |
| POST | `/{key}/publish-test?expectedRevision=` | 发布测试版（仅作者可测试），返回 `{version, spec}` | template_pack:publish |
| POST | `/{key}/withdraw` | 已发布 → 测试中（立即取消他人使用资格） | template_pack:publish |
| POST | `/{key}/disable` | 下架（历史版本保留） | template_pack:publish |
| DELETE | `/{key}` | 移入回收站（软删，可恢复） | template_pack:publish |
| POST | `/{key}/restore` | 从回收站恢复 | template_pack:publish |
| POST | `/{key}/compile` | 填表结果 → 执行请求体（纯映射，不落库） | template_pack:read |
| GET | `/published` | 模板库卡片（`?status=published\|testing`、`target`、`sort`、`dateField`、`dateFrom`/`dateTo`） | template_pack:read |
| GET | `/trash` | 回收站列表 | template_pack:read |
| GET | `/limits` | 上限（`promptMax` / `promptExecutionLimit` / `imagePromptExecutionLimit`） | template_pack:read |
| GET | `/{key}/estimated-cost`、`/{key}/estimated-cost/models` | 模板预估花费（近 30 天均值） | template_pack:read |
| PATCH | `/{key}/tags` | 给模板打标签（完整替换，不动草稿不发版） | template_pack:create |
| GET/POST/PATCH/DELETE | `/tags`、`/tags/{tag_id}`、`/tags/{tag_id}/parent` | 模板标签词表管理 | template_pack:read / create |

### 7.2 其它相关端点（按需）

- **模板标签**：`GET /template-specs/tags?scope=all` 查模板标签（注意这是「模板分类标签」，与槽位 `tagIds` 用的「资产库标签」`/library/tags` 不是一套）。
- **帧替换（帧槽模板）**：`POST /{key}/frame-batches` 创建候选批次（body `{version?, slotValues}`，201）；`GET /{key}/frame-batches`、`GET /{key}/frame-batches/{batch_id}` 查状态；`POST .../select` `{selections:{帧槽key: 候选id}}` 选帧；`POST .../retry` 重试失败候选；`DELETE ...` 丢弃；`GET .../candidates/{candidate_id}/image` 取候选图。
- **模板案例**：`/template-cases` 系列（列表 / 发布为案例 / 详情 / 编辑 / 下架 / 上架 / 删除 / 恢复），需要 `template_pack:case:read` / `template_pack:case:write`；封装流程不依赖它。
- **素材与标签**：`/library/source-videos`、`/library/assets/upload`、`/library/assets/{id}/purpose`、`/library/tags`、`/library/tags?kind=...`。
- **模型目录**：`GET /models?capability=video|image`。
- **生成**：视频 `POST /tasks` + `GET /tasks/{id}`；图片 `POST /generations/image` + `GET /images?job={id}`。

## 8. 常见错误与排查

| 现象 | 原因 / 处理 |
|---|---|
| 422 `extra fields not permitted` 或提示未知字段 | 字段名写错（例如写成 `min`/`max`，正确是 `minCount`/`maxCount`）；或传了已下线的 `randomPrompt`、槽位 `usage`/`packId` 等旧字段 |
| 422 `min_count / max_count` 校验失败 | `maxCount` 只能是 1；`minCount` 只能是 0 或 1 |
| 400「模型不存在或未启用」/「模型已下线」 | `GET /models` 重新取模型 id；已下线模型（`grsai_video-wan-3.0`）不可用 |
| 400「这些槽位要圈候选标签」 | 用户填的图片/视频槽位缺 `tagIds`；先建/查一个有 `library:create` 权限的资产库标签 id 填上（发布前必须有） |
| 400「槽位 X 是必填的，但提示词里没有引用它」 | 必填的用户 `mixed` 槽位要在 `prompt` 正文里写 `{{slot:X}}` |
| 400「提示词共 N 字，超过执行层上限 7000/2000 字」 | 视频上限 7000、图片上限 2000；草稿可到 20000 但发布/预检/编译按能力判 |
| 400「配置 xxx 在回收站里，不能直接再用同一个 key 新建」 | 先 `POST /{key}/restore` 或换一个 `key` |
| 409「配置已被更新（当前第 N 次修订），请刷新后重试」 | 保存/发布带的 `revision`/`expectedRevision` 过期：先 `GET /{key}` 取最新 `revision` 再提交 |
| 409「配置 xxx 属于其他用户」 | 只有作者能改/发布；换拥有该模板的账号登录 |
| 400「固定素材...所有登录用户不可读」/ 发布被拒 | 正式发布前把固定槽位素材 / `demoAssetId` 设为案例（`POST /library/assets/{id}/purpose` `{"purpose":"case"}`）或团队可见；或先 `publish-test` |
| 404「配置不存在」 | 非作者访问 `draft` / `testing` 模板；或 key 写错 |
| 403 | 缺权限点（见 `0.2）；`401` 则是 token 过期，去 `/identity/refresh` |
| 429 | 触发限流（保存/发布等写接口按分钟限流），稍后重试 |

---

### 附：最小示例模板（可直接用）

```json
{
  "key": "my-product-template",
  "name": "产品参考视频模板",
  "description": "固定原片 + 用户产品图",
  "model": "libtv-wan3.0",
  "params": {"durationSec": 5, "aspectRatio": "9:16", "resolution": "720P"},
  "prompt": "写实短视频，9:16 竖屏。参考 {{slot:product}} 中的产品，结合 {{slot:source}} 原片镜头生成全新画面。",
  "slots": [
    {"key": "source", "type": "video", "binding": "fixed", "assetId": "<VIDEO_ID>", "minCount": 1, "maxCount": 1, "position": 0, "label": "原片"},
    {"key": "product", "type": "image", "binding": "user", "tagIds": ["<TAG_ID>"], "minCount": 1, "maxCount": 1, "position": 1, "label": "产品图"}
  ]
}
```

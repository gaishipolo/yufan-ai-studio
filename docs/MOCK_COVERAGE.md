<!-- 由 `npm run gen:mock-coverage` 生成，请勿手工编辑。 -->

# Mock 覆盖率（只记录，不作门禁）

后端端点 325 条（来自 `schema.ts` 的 `EndpointData`），
已注册 mock 路由 138 条（来自 `mockRouteTable()`），
按「同方法 + 正则能匹配」判定疑似覆盖 141 条。

> **这是记录，不是门禁**：CI 不检查覆盖率是否达标，也不要求新增端点必须带 mock。
> 一条 handler 可以覆盖多个端点（例如 `/tasks/([\w-]+)` 同时命中详情与删除），
> 「每个端点都有 mock」无法可靠机械判定；硬做成断言只会变成可绕过的假守卫。
> 判定本身也是启发式的：路径参数代入样例值 `demo`，只求「正则能否命中」，
> 不代表 handler 真的返回了正确数据。改了接口或 mock 后，重跑一次本脚本即可。

## 模块级覆盖率

**3 / 8** 个模块带 `mock.ts`。

| 模块 | mock.ts |
| --- | --- |
| `image` | — |
| `library` | ✓ |
| `storyboards` | — |
| `studio` | — |
| `task-center` | — |
| `templates` | — |
| `usage` | ✓ |
| `user-access` | ✓ |

## 未命中端点的清单

以下端点在当前注册表里找不到同方法的匹配路由。它们**不一定**是缺陷——
有些接口只在真实后端使用（如健康检查、静态资源、归档导入），mock 模式从来不会调到。

| 方法 | 路径 |
| --- | --- |
| PUT | `/api/v1/asr-config/chain` |
| GET | `/api/v1/asr-config/providers` |
| PUT | `/api/v1/asr-config/providers` |
| DELETE | `/api/v1/asr-config/providers/{}` |
| GET | `/api/v1/exports` |
| POST | `/api/v1/exports` |
| DELETE | `/api/v1/exports/{}` |
| GET | `/api/v1/exports/{}` |
| GET | `/api/v1/exports/{}/download` |
| GET | `/api/v1/exports/sources` |
| GET | `/api/v1/health` |
| GET | `/api/v1/health/ready` |
| GET | `/api/v1/identity/me/logins` |
| DELETE | `/api/v1/identity/me/sessions` |
| GET | `/api/v1/identity/me/sessions` |
| DELETE | `/api/v1/identity/me/sessions/{}` |
| GET | `/api/v1/identity/password-policy` |
| GET | `/api/v1/identity/permission-tree` |
| GET | `/api/v1/identity/users/{}/logins` |
| GET | `/api/v1/identity/users/{}/permission-exceptions` |
| PUT | `/api/v1/identity/users/{}/permission-exceptions` |
| POST | `/api/v1/identity/users/{}/revoke-sessions` |
| GET | `/api/v1/library/assets/{}/preview` |
| GET | `/api/v1/library/assets/{}/stream` |
| GET | `/api/v1/library/assets/{}/text` |
| PUT | `/api/v1/library/assets/{}/text` |
| GET | `/api/v1/library/assets/{}/text/raw` |
| POST | `/api/v1/library/assets/{}/text/restore` |
| GET | `/api/v1/library/assets/{}/text/versions` |
| GET | `/api/v1/library/assets/{}/text/versions/{}` |
| PATCH | `/api/v1/library/tags/{}/parent` |
| POST | `/api/v1/library/text-assets` |
| GET | `/api/v1/mixcut/assets` |
| POST | `/api/v1/mixcut/assets` |
| DELETE | `/api/v1/mixcut/assets/{}` |
| GET | `/api/v1/mixcut/assets/{}` |
| PATCH | `/api/v1/mixcut/assets/{}` |
| GET | `/api/v1/mixcut/assets/{}/stream` |
| GET | `/api/v1/mixcut/assets/{}/thumbnail` |
| POST | `/api/v1/mixcut/assets/bulk` |
| POST | `/api/v1/mixcut/assets/copy` |
| POST | `/api/v1/mixcut/assets/move` |
| GET | `/api/v1/mixcut/assets/summary` |
| POST | `/api/v1/mixcut/categories` |
| DELETE | `/api/v1/mixcut/categories/{}` |
| PATCH | `/api/v1/mixcut/categories/{}` |
| GET | `/api/v1/mixcut/classification/model` |
| GET | `/api/v1/mixcut/classification/settings` |
| PUT | `/api/v1/mixcut/classification/settings` |
| GET | `/api/v1/mixcut/classification/tasks` |
| POST | `/api/v1/mixcut/classification/tasks` |
| GET | `/api/v1/mixcut/classification/tasks/{}` |
| POST | `/api/v1/mixcut/classification/tasks/{}/apply` |
| POST | `/api/v1/mixcut/classification/tasks/{}/cancel` |
| POST | `/api/v1/mixcut/classification/tasks/{}/suggestions/{}/retry` |
| POST | `/api/v1/mixcut/classification/test` |
| POST | `/api/v1/mixcut/cuts/{}/retry` |
| POST | `/api/v1/mixcut/cuts/{}/review` |
| GET | `/api/v1/mixcut/cuts/{}/subtitle` |
| PATCH | `/api/v1/mixcut/cuts/{}/subtitle` |
| GET | `/api/v1/mixcut/cuts/{}/thumbnail` |
| GET | `/api/v1/mixcut/cuts/{}/video` |
| GET | `/api/v1/mixcut/folders` |
| POST | `/api/v1/mixcut/folders` |
| DELETE | `/api/v1/mixcut/folders/{}` |
| PATCH | `/api/v1/mixcut/folders/{}` |
| POST | `/api/v1/mixcut/folders/{}/copy` |
| GET | `/api/v1/mixcut/frameworks` |
| POST | `/api/v1/mixcut/frameworks` |
| DELETE | `/api/v1/mixcut/frameworks/{}` |
| GET | `/api/v1/mixcut/frameworks/{}` |
| PATCH | `/api/v1/mixcut/frameworks/{}` |
| GET | `/api/v1/mixcut/library/cuts` |
| GET | `/api/v1/mixcut/limits` |
| GET | `/api/v1/mixcut/orders` |
| POST | `/api/v1/mixcut/orders` |
| GET | `/api/v1/mixcut/orders/{}` |
| PATCH | `/api/v1/mixcut/orders/{}` |
| POST | `/api/v1/mixcut/orders/{}/cancel` |
| GET | `/api/v1/mixcut/orders/{}/reuse` |
| GET | `/api/v1/mixcut/orders/{}/review` |
| POST | `/api/v1/mixcut/orders/{}/review/approve-all` |
| POST | `/api/v1/mixcut/orders/{}/submit` |
| POST | `/api/v1/mixcut/orders/estimate` |
| POST | `/api/v1/mixcut/orders/pool-preview` |
| GET | `/api/v1/mixcut/orders/summary` |
| POST | `/api/v1/mixcut/orders/voiceover-prepare` |
| GET | `/api/v1/mixcut/products` |
| POST | `/api/v1/mixcut/products` |
| DELETE | `/api/v1/mixcut/products/{}` |
| PATCH | `/api/v1/mixcut/products/{}` |
| GET | `/api/v1/mixcut/referenced-library-ids` |
| GET | `/api/v1/mixcut/renders/{}/error` |
| GET | `/api/v1/mixcut/renders/{}/video` |
| GET | `/api/v1/mixcut/review/orders` |
| GET | `/api/v1/mixcut/review/orders/summary` |
| GET | `/api/v1/mixcut/reviewers` |
| POST | `/api/v1/mixcut/tags` |
| DELETE | `/api/v1/mixcut/tags/{}` |
| PATCH | `/api/v1/mixcut/tags/{}` |
| GET | `/api/v1/mixcut/taxonomy` |
| GET | `/api/v1/mixcut/voiceover-terms` |
| GET | `/api/v1/model-driver/drivers` |
| GET | `/api/v1/model-driver/libtv/account` |
| GET | `/api/v1/model-driver/libtv/consumption` |
| POST | `/api/v1/model-driver/libtv/progress` |
| GET | `/api/v1/model-driver/models` |
| GET | `/api/v1/model-driver/tag-dimensions` |
| PUT | `/api/v1/model-driver/tag-dimensions` |
| POST | `/api/v1/model-driver/tasks` |
| GET | `/api/v1/model-driver/tasks/{}` |
| POST | `/api/v1/model-driver/tasks/{}/cancel` |
| POST | `/api/v1/model-driver/tasks/{}/retry` |
| POST | `/api/v1/tasks/{}/desubtitle` |
| GET | `/api/v1/teardown/compare` |
| POST | `/api/v1/teardown/compare` |
| GET | `/api/v1/teardown/compare/{}` |
| POST | `/api/v1/teardown/compare/{}/refresh` |
| GET | `/api/v1/teardown/compare/latest` |
| GET | `/api/v1/teardown/competitors` |
| POST | `/api/v1/teardown/competitors` |
| DELETE | `/api/v1/teardown/competitors/{}` |
| PUT | `/api/v1/teardown/competitors/{}` |
| POST | `/api/v1/teardown/competitors/{}/collect` |
| GET | `/api/v1/teardown/creative/items` |
| DELETE | `/api/v1/teardown/creative/items/{}` |
| GET | `/api/v1/teardown/creative/items/{}` |
| PUT | `/api/v1/teardown/creative/items/{}/classification` |
| POST | `/api/v1/teardown/creative/upload` |
| POST | `/api/v1/teardown/creative/youmi/import` |
| POST | `/api/v1/teardown/creative/youmi/preview` |
| POST | `/api/v1/teardown/creative/youmi/search` |
| GET | `/api/v1/teardown/creative/youmi/status` |
| PUT | `/api/v1/teardown/creative/youmi/status` |
| GET | `/api/v1/teardown/feedback` |
| PUT | `/api/v1/teardown/feedback/{}/handle` |
| GET | `/api/v1/teardown/insights` |
| POST | `/api/v1/teardown/insights/summary` |
| GET | `/api/v1/teardown/items/{}/reports` |
| POST | `/api/v1/teardown/items/{}/reports` |
| GET | `/api/v1/teardown/lan-address` |
| PUT | `/api/v1/teardown/llm-debug/features/{}` |
| GET | `/api/v1/teardown/llm-debug/options` |
| POST | `/api/v1/teardown/llm-debug/run` |
| GET | `/api/v1/teardown/products` |
| POST | `/api/v1/teardown/products` |
| DELETE | `/api/v1/teardown/products/{}` |
| PUT | `/api/v1/teardown/products/{}` |
| POST | `/api/v1/teardown/products/{}/collect` |
| GET | `/api/v1/teardown/remake-items` |
| POST | `/api/v1/teardown/remake-items` |
| DELETE | `/api/v1/teardown/remake-items/{}` |
| GET | `/api/v1/teardown/reports/{}` |
| DELETE | `/api/v1/teardown/reports/{}/feedback` |
| GET | `/api/v1/teardown/reports/{}/feedback` |
| PUT | `/api/v1/teardown/reports/{}/feedback` |
| POST | `/api/v1/teardown/reports/{}/resume` |
| PUT | `/api/v1/teardown/reports/{}/revision` |
| GET | `/api/v1/teardown/reports/{}/scripts` |
| POST | `/api/v1/teardown/reports/{}/scripts` |
| PUT | `/api/v1/teardown/reports/{}/tags` |
| POST | `/api/v1/teardown/reports/batch` |
| GET | `/api/v1/teardown/scripts/{}` |
| PUT | `/api/v1/teardown/scripts/{}` |
| GET | `/api/v1/teardown/tag-groups` |
| POST | `/api/v1/teardown/tag-groups/{}/tags` |
| DELETE | `/api/v1/teardown/tags/{}` |
| PUT | `/api/v1/teardown/tags/{}` |
| GET | `/api/v1/teardown/templates` |
| POST | `/api/v1/teardown/templates` |
| DELETE | `/api/v1/teardown/templates/{}` |
| GET | `/api/v1/teardown/templates/{}` |
| PUT | `/api/v1/teardown/templates/{}` |
| POST | `/api/v1/teardown/templates/{}/duplicate` |
| GET | `/api/v1/yyt/accounts` |
| GET | `/api/v1/yyt/materials` |
| GET | `/api/v1/yyt/materials/cover` |
| GET | `/api/v1/yyt/materials/video` |
| GET | `/api/v1/yyt/org/options` |
| GET | `/api/v1/yyt/platforms` |
| GET | `/api/v1/yyt/reports/investment` |
| GET | `/api/v1/yyt/tags` |
| GET | `/api/v1/yyt/tasks/report` |
| GET | `/api/v1/yyt/tasks/states` |

（未命中 184 条；已命中 141 条不在本表重复列出。）

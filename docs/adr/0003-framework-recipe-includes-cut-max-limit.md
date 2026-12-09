# ADR-0003：框架配方包含成片上限，新增只读的限制接口

- 状态：**已接受**（2026-12-09，用户批准决策门 B0）
- 领域：混剪工作台
- 关联：ADR-0001（片段就是完整原片）、ADR-0002（成片上限工单级、只能收紧）

## 背景

ADR-0002 把 `limits.cutMaxDurationSec` 定为**工单级**参数，生效值 = min(工单, 运维全局)，
越界时保存报 400。框架配方（`MixcutFrameworkConfig`）目前只保存段、类别、标签与
「同一素材最多用」，不含成片上限 —— 保存成框架后，这份配方里的成片上限就丢了，
用户每次新建工单都要重填。

用户决定：**成片上限属于框架配方**；并且输入时就要按当前运维全局值夹住，而不是
等到保存才被 400 拒绝。问题在于：运维全局值目前只出现在 `POST /mixcut/orders/estimate`
的响应里（`globalCutMaxDurationSec`），框架编辑器并不调用预估，拿不到这个上界。

## 决策

1. 新增只读接口 **`GET /mixcut/limits`**，响应 `{cutMaxDurationSec: number}`：
   - 值来自唯一访问器 `get_scope_limits()`，**每次请求现读**，不做 `lru_cache`/模块级缓存；
   - 只回传成片时长上限，不夹带 `maxManual` / `maxPool` / `assetMaxDurationSec` 等其它配置；
   - 不读 DB、不依赖 session。
2. 框架编辑器用它做「成片上限」输入框的上界（取整后当 `max`）；缺失/加载中/旧后端
   404 时按「暂时拿不到全局上限」处理 —— 不夹上界，保存仍由服务端校验兜底。
3. 权限复用既有码、any-of：`mixcut:framework:read` **或** `mixcut:order:create`。
   **不新增权限点**；`permissions.ts` 无变化。
4. 服务端 `validate_framework_config` 仍是最后一道闸：前端夹不住或旧前端绕过时，
   保存依旧报 400 并带 `cutMaxDurationSec/globalCutMaxDurationSec`。

## 备选与不采纳理由

| 备选 | 不采纳的理由 |
|---|---|
| 不新增接口，只靠保存时的 400 | 用户明确要求「输入时就夹住」；接受必然失败的值等于把错误留给提交 |
| 扩展 `GET /frameworks` 返回全局值 | 那是数组接口；夹带一个与框架无关的全局配置要么每个元素重复，要么改响应形状，职责混淆 |
| 塞进 `GET /taxonomy` | 分类词表被多个页面缓存 30 秒（`staleTime: 30_000`），运维改值后会陈旧；且它描述的是类别/标签，不是运维护栏 |
| 新增 `mixcut:limits:read` 权限点 | 该值本就通过 estimate 暴露给建单者、通过配方编辑暴露给框架维护者；为了读一个数新增权限点只会增加授权负担 |

## 后果

- 三份生成契约变化：`api/docs/openapi.json`、`api/docs/API.md`、`studio/src/shared/api/schema.ts`
  新增路径与 `MixcutLimitsOut`；`studio/src/shared/api/permissions.ts` 无变化。
- `docs/MOCK_COVERAGE.md` 端点总数 +1（232），本阶段不补 mock → 未命中 88→89；
  补 mock 后未命中数回落（属后续阶段）。
- 运行时改值由 resolver 快照 + revision 轮询收敛（约 1–2 秒）；刚改完立刻打开抽屉
  可能拿到旧值，保存仍有服务端校验兜底，不会写坏数据。
- 滚动发布：旧前端 + 新后端无影响（旧 bundle 不调新接口）；新前端 + 旧后端
  `GET /mixcut/limits` 404 → 不夹上界 + 中性提示，不形成棘轮。
- 前端不得把「已存的配方值」或 estimate 的生效值当输入上界；唯一合法上界是
  本接口返回的运维全局值（与 ADR-0002 / 批次 A 的棘轮口径一致）。

## 回滚

- 契约与前端**必须同批回退**：只回退后端会让 `export-openapi --check` 变红、
  新前端请求抽屉 404；只回退前端则新端点闲置、无行为影响。
- 后端回滚 = 删除 `/limits` 路由、`MixcutLimitsOut`、`MixcutLimitsReadDep` 并重生成三份契约；
  无迁移、无数据、无生产配置变更。
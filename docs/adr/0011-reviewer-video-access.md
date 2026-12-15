# ADR-0011：审片人播放被指派成片的权限边界

- 状态：**已接受**（2026-12-11，用户拍板）
- 修订：reviewer 视频边界由「order.status == pending_review」改为「目标 cut.status == pending_review（且 render 属于该 cut）」；不再要求整单 pending_review（ADR-0017，多 cut 混合态：一条已通过进入烧录时审片人仍需看其它待审 cut）。owner / read:any 不变。
- 实现状态：**已实现**（2026-12-11）
- 领域：混剪工作台
- 关联：ADR-0007（取消与在飞渲染）

## 背景

审片页在成片 `pending_review` 时直接播放临时成片。`RenderVideo` 通过
`GET /api/v1/mixcut/renders/{id}/video`（以及按 cut 的
`GET /api/v1/mixcut/cuts/{id}/video`）取流。两个路由原先只接受
`mixcut:order:read`；而审片人账号可以只持有 `mixcut:review`。结果是审片人
能看到审片详情，却拿不到视频（403），无法完成审片。

## 决策

1. 两个成片视频路由改为 any-of：`mixcut:order:read` /
   `mixcut:order:read:any` / `mixcut:review` 任一即可通过路由门。
2. **服务层继续做归属校验**，不把路由门当授权结论：
   - owner：保持可看；
   - `mixcut:order:read:any`：保持可看；
   - reviewer：仅当 `order.reviewer_id == actor.id`、持有
     `mixcut:review` 且 `order.status == pending_review` 时可看
     （2026-12-15 修订：改为目标 `cut.status == pending_review`，见 ADR-0017）；
   - 其他情况（未指派、仅有 `order:read`、已结束时回看等）一律 403。
3. `renders/{id}/video` 额外校验 render→cut→order 关系一致；不一致按 404
   处理，防止拼接 id 串读其他工单。
4. 不新增权限点、不新增路由、不改流式协议。owner 与全局读权限的旧行为不变。

## 不采纳

| 备选 | 原因 |
|---|---|
| 给审片人角色补 `mixcut:order:read` | 只修当前账号，未来 review-only 账号仍坏；且无法表达“只能看被指派工单”的边界 |
| 把视频改成公开预签名 URL | 扩大暴露面，需要额外的 TTL/审计，超出本次修复 |
| 新增专用视频路由 | 重复路由/契约/流式实现，收益低 |

## 后果

- 审片人只持 `mixcut:review` 即可播放被指派的 `pending_review` 成片。
- 审片结束后（discarded/completed）reviewer 不再通过该路由回看；owner 和
  `mixcut:order:read:any` 不受影响。
- OpenAPI 只描述 bearerAuth，不描述业务权限码；本 ADR 不改变生成契约。

## 验证

- `api/tests/test_mixcut_review_fixes.py` 覆盖 allowed/denied/owner/read:any
  与 render→cut→order 不一致。
- `export-openapi --check` 与 `gen:mock-coverage -- --check` 预期无 diff。
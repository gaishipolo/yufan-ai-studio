# 混剪第一阶段 · 推荐角色组合

第一阶段权限点已全部走现有 RBAC；下面是建议的角色拆分，管理员可在「用户与权限」里按需勾选。

| 角色 | 页面 | 关键权限 |
|---|---|---|
| 剪辑师 | 剪辑素材库、创建工单、任务中心 | `mixcut:asset:read`、`mixcut:asset:manage`、`mixcut:asset:classify`、`mixcut:framework:read/write`、`mixcut:order:create/read/update` |
| 素材管理员 | 剪辑素材库 | `mixcut:asset:read`、`mixcut:asset:manage`、`mixcut:asset:classify`、`mixcut:taxonomy:manage` |
| 审片人 | 审片 | `mixcut:review`、`mixcut:order:read`（只看被指派的待审工单） |
| 混剪管理员 | 全部四页 | 以上全部 + `mixcut:framework:manage:any`、`mixcut:order:read:any` |

说明：

- 「审片人」候选由 `mixcut:review` 决定；没有该权限的人不会出现在下单时的审片人下拉里。
- `mixcut:asset:classify` 是**逐条付费调用视频模型**的权限，与 `mixcut:asset:manage` 分开：能改素材标签不等于能发起分类、取消任务、重试或应用建议（与 `studio/src/shared/api/permissions.ts` 的名称/说明一致）。只给 `mixcut:asset:read` 的人仍可查看分类任务历史与逐条结果，但不能发起分类。
- 页面权限决定顶栏「混剪」是否出现；只给部分页面时，左侧只显示有权限的入口。
- 管理员（`*`）不受页面门控；这是现有超管旁路，不是混剪特例。

# 创意拆解工作台 · 前端 mock 原型（Phase A）

## 启动

    cd studio
    npm install
    npm run dev

- 本 worktree 的 `.env.development` 与 `.env.production` 已把 `VITE_USE_MOCK` 设为 `true`：开发与构建预览默认走内置 mock，不依赖后端。
- 演示账号：`admin / admin@12345`（mock 管理员，拥有全部权限）。
- 要切回真实后端：把对应 env 文件的 `VITE_USE_MOCK` 改为 `false`，重启 dev / 重新 build；接口层在 `src/entities/teardown/api/teardown.api.ts`，路径在 `teardown.paths.ts`。

## 页面

- `/teardown/library` 创意库（默认入口）：左侧产品/竞品多选筛选，来源、归属、创意形式、手法、自定义筛选；表格含结构公式与状态；勾选恰好 2 条可拆片对比、任意多条可加入翻拍片单。
- `/teardown/products` 产品、`/teardown/competitors` 竞品：手工维护、收录创意、查看创意。
- `/teardown/compare` 拆片对比：选两条已完成报告，按开头/中段/结尾并排展示 + mock AI 对照结论，可交换左右、刷新对照。
- `/teardown/items/:itemId` 视频详情与拆解报告：待拆解/拆解中/失败/已拆解；左侧模拟播放器 + 口播原文/中文对照；右侧整条 6 块、按镜头切块的时间轴（颜色按结构段落标签阶段属性）、标签 + 改标签、逐镜头表；点时间轴/逐镜头行/口播句子会让模拟播放器跳到对应时间；手机宽度自动切换为只读手机端完整拆解页。
- `/teardown/templates` 拆解模板：内置模板只读、复制后编辑；字段增删/排序/类型/依据/AI 标注、启用标签组；入口在「新建拆解」面板底部「管理拆解模板」。
- `/teardown/remake` 翻拍片单：待翻拍收藏夹；「生成同款脚本」→ 可编辑脚本 → 去生成 → 跳 `/studio` 预填提示词/标题/时长/画幅（带「清除」，不会自动提交生成任务）。
- `/teardown/ai-insight` AI 洞察：首版占位页。
- 右上角：翻拍片单 / 手机地址（局域网地址 + 二维码）/ 新建拆解（有米云三入口 + 上传）/ 使用说明。

## Mock 说明

- 种子数据在 `src/entities/teardown/model/mockStore.ts`：3 个产品、4 个竞品、13 条创意视频、多份拆解报告（含同视频历史版本）、标签词表与阶段、模板、翻拍片单等；刷新页面恢复种子。
- 写操作（上传、有米云导入、拆解状态流转、改标签、模板编辑、产品/竞品收录、拆片对比、翻拍片单、同款脚本）全部在内存 store 中生效。
- 「新建拆解」面板里的「演示有米云状态」下拉可切换 已连接 / 登录失效 / 未启用；导入后进创意库「待拆解」，不会自动拆解。
- 有米云真实采集、真实模型调用、真实视频文件播放与后端导出均不在 Phase A 范围内。

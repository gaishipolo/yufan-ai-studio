# 创意拆解工作台 · 前端 mock 原型（Phase A）

## 启动

    cd studio
    npm install
    npm run dev

- 本 worktree 的 `.env.development` 与 `.env.production` 已把 `VITE_USE_MOCK` 设为 `true`：开发与构建预览默认走内置 mock，不依赖后端。
- 演示账号：`admin / admin@12345`（mock 管理员，拥有全部权限）。
- 要切回真实后端：把对应 env 文件的 `VITE_USE_MOCK` 改为 `false`，重启 dev / 重新 build；接口层在 `src/entities/teardown/api/teardown.api.ts`，路径在 `teardown.paths.ts`。

## 页面

- 顶栏产品切换：`AI 工作台 / 混剪 / 创意拆解`；切到「创意拆解」后侧栏为 `创意库 / 产品 / 竞品 / 拆片对比 / AI 洞察（占位）`。
- `/teardown/library` 创意库（默认入口）：左侧产品/竞品多选筛选，来源、归属、创意形式、手法、自定义筛选；表格含结构公式与状态；勾选恰好 2 条可拆片对比、任意多条可加入翻拍片单。
- `/teardown/products` 产品、`/teardown/competitors` 竞品：手工维护、收录创意、查看创意。
- `/teardown/compare` 拆片对比：选两条已完成报告，按开头/中段/结尾并排展示 + mock AI 对照结论，可交换左右、刷新对照。
- `/teardown/items/:itemId` 视频详情与拆解报告：待拆解/拆解中/失败/已拆解；左侧模拟播放器 + 口播原文/中文对照；右侧整条 6 块、按镜头切块的时间轴（颜色按结构段落标签阶段属性）、标签 + 改标签、逐镜头表；点时间轴/逐镜头行/口播句子会让模拟播放器跳到对应时间；手机宽度自动切换为只读手机端完整拆解页。
- `/teardown/templates` 拆解模板：内置模板只读、复制后编辑；字段增删/排序/类型/依据/AI 标注、启用标签组；入口在「新建拆解」面板底部「管理拆解模板」。
- `/teardown/remake` 翻拍片单：待翻拍收藏夹；「生成同款脚本」→ 可编辑脚本 → 去生成 → 跳 `/studio` 预填提示词/标题/时长/画幅（带「清除」，不会自动提交生成任务）。
- `/teardown/ai-insight` AI 洞察：首版占位页。
- 页面右上操作条：翻拍片单 / 手机地址（局域网地址 + 二维码）/ 新建拆解（有米云三入口 + 上传）/ 使用说明（页面切换已由顶栏产品切换 + 侧栏导航承担，不再有页内顶部页签）。

## Mock 说明

- 种子数据在 `src/entities/teardown/model/mockStore.ts`：3 个产品、4 个竞品、13 条创意视频、多份拆解报告（含同视频历史版本）、标签词表与阶段、模板、翻拍片单等；刷新页面恢复种子。
- 写操作（上传、有米云导入、拆解状态流转、改标签、模板编辑、产品/竞品收录、拆片对比、翻拍片单、同款脚本）全部在内存 store 中生效。
- 「新建拆解」面板里的「演示有米云状态」下拉可切换 已连接 / 登录失效 / 未启用；导入后进创意库「待拆解」，不会自动拆解。
- 有米云真实采集、真实模型调用、真实视频文件播放与后端导出均不在 Phase A 范围内。

## Phase B：真实后端拆解（混剪模式联调）

后端已新增 `api/src/modules/teardown`（内置词表/模板、创意视频上传、报告与 `teardown.analyze` 后台任务：ffmpeg 镜头切分 → 本地 faster-whisper ASR → 外文翻译 → 声明 image 能力的模型逐镜头视觉分析 → 整条综合）。

- 开发环境默认 `VITE_USE_MOCK=true`、`VITE_TEARDOWN_REAL=false`（纯前端 mock 演示不受影响）。
- 打开真实拆解联调：在 `studio/.env.development.local`（已在 .gitignore 忽略）里写：
  ```
  VITE_TEARDOWN_REAL=true
  VITE_API_PROXY_TARGET=http://127.0.0.1:8080
  ```
  并启动带 `teardown` 模块的后端（需已执行迁移 `alembic upgrade head`、LLM 配置里有声明 image 能力的模型、本机有 ASR 模型与 ffmpeg）。重启 `npm run dev`。
- 该开关只把真实后端已实现的创意拆解接口（创意库列表/详情/上传/删除/分类、标签词表、模板、报告创建/查询/改标签）转发到真实后端，并去掉 mock 假令牌走开发环境匿名演示账号；产品、竞品、有米云、翻拍片单、同款脚本等仍走 mock。
- 真实上传走原始字节流（`POST /teardown/creative/upload`，`X-File-Name` 为 encodeURIComponent 后的文件名），后端不依赖 python-multipart。

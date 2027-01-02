# ADR-0036：内容中心 V9.2 按页批次落地，创意脚本改为按段脚本与只增版本快照

- 状态：**已接受**（2027-01-02，用户确认按「单个页面、一个批次」重做脚本链路，第 1 批创意脚本页已确认）
- 实现状态：**已实现（第 1 批：创意脚本页）**（2027-01-02；卡审台 / 审稿台 / 制作单 / 成片待后续批次）
- 领域：creative · teardown
- 关联：ADR-0030（被本文取代）、ADR-0029（效果归因只到成片级）、ADR-0035（创意权限目录上云）

## 背景

- 用户提供了 V9.2 内容中心设计稿（04 创意脚本、10 卡审台、11 审稿台、05 制作单、06 成片等），希望把现有创意拆解里的「脚本 → 审核 → 制作 → 成片」主链路按 V9.2 重做。
- 已确认前提：**保留现有「创意拆解」产品与导航**，不新建「内容中心」产品或一级入口，V9.2 只作逐页设计参考；**推翻旧脚本库链路**（ADR-0030 提议的成稿库/审核/派发/效果回流，代码已有表和接口但未形成闭环），旧脚本数据直接清理；投放效果仍只关联到成片级（ADR-0029）。
- 旧脚本链路的问题：对象是「分镜表 + 审核状态机 + 派发任务 + 脚本关联视频」，与 V9.2「按段脚本（A 开头 / B 开头补充 / C 卖点口播 / D 活动）、每个借鉴点带拆解本时间码、版本快照、后续送审单/审稿/制作单引用具体版本」的结构不一致；旧链路还带参考检索索引、拼装生成、查重、开头实验室等与 V9.2 无关的面，维护面大且没有真实使用闭环。
- 用户要求按「单个页面、一个批次」推进：每批先用大白话复述目标/问题/做法，确认后再动手；信息量过大的一次性改造被明确否定。

## 决策

1. **按页分批**：第 1 批只做「创意脚本」页（V9.2 04）的后端对象、接口、权限与前端列表/写作台；卡审台、审稿台、制作单、成片各自作为后续批次单独确认和实施。本批不实现卡审/审稿/制作单/成片，也不扩展实验单、岗位角色与效果归因。
2. **新主对象 = 脚本主表 + 只增版本快照**（不复用旧表）：
   - `teardown_content_scripts`：`id`、`owner_id`、`title`、`category`、`framework_code`（段组合如 `A+C+D`）、`current_version_id` / `current_version_no`、`status`（本批固定 `draft`）、时间戳。
   - `teardown_content_script_versions`：`script_id` + `version_no`（同脚本唯一，v1 起）、`segments` JSON、`references` / `source_refs` JSON（预留）、`created_by`、时间戳。**旧版本不可变**：每次保存新增一个版本并推进当前版本指针；版本号只在脚本内递增。
   - `segments` 元素：`{key: "A"|"B"|"C"|"D", benchmark: [{reportId,itemId,segmentIndex,shotId,label,itemTitle,startSec,endSec,excerpt}], content, visual, subtitle, assign: {mode: ""|"aigc"|"live"|"edit"|"existing", assigneeId}}`，camelCase JSON 与前端契约同形。
   - 本批未做业务编号 `S####`、拆解条目/报告编号 `R####`/`N####`、`Q/P/W/F` 单据对象；后续批次接入时再补，且不改变「版本快照只增不改」的不变量。
3. **接口与权限**：
   - 接口前缀 `/api/v1/teardown/content-scripts`（避开翻拍片单已有的 `/teardown/scripts` 与旧 `/creative-scripts` 缓存）：列表（`scope=all|mine`、标题搜索、分页）、新建（生成 v1）、详情（当前版本 + 版本历史）、保存新版本、读取指定版本。
   - 读沿用 `teardown:read`；写新增权限码 `teardown:script_write`（登记在 `core/creative_catalog.py`，并加入 `CREATIVE_EDITOR_DEFAULTS`，viewer 不带）。只有脚本 `owner_id` 本人可保存新版本，非本人可读；无写权限者前端禁用新建/保存。
   - 页面码沿用 `page:teardown-scripts`，名称由「脚本库」改为「创意脚本」，旧授权不失效。
4. **前端**：沿用路由 `/teardown/scripts`（列表）与 `/teardown/scripts/:scriptId`（写作台），侧栏「脚本库」改名「创意脚本」并移除 `/teardown/scripts/openings` 入口。列表支持全部/我的、标题搜索、分页、新建；写作台按 A/B/C/D 段卡片编辑，可从已完成拆解报告选段/镜头作为对标，保存生成新版本，旧版本只读查看，版本对比由前端计算差异（未新增后端 diff 接口）。拆解报告页「引用到脚本」改为直接新建脚本并在 A 段预填所选镜头对标；「按报告生成骨架」按结构段落 stage 映射为 A/B/C/D 段并带对标。
5. **清理旧链路**：迁移 `c7f4e2a9b1d3` 新建两张表并删除旧 9 张脚本表（`teardown_creative_scripts`、`teardown_script_videos`、`teardown_script_comments`、`teardown_script_status_logs`、`teardown_script_tasks`、`teardown_script_task_logs`、`teardown_script_segments`、`teardown_script_sentences`、`teardown_segment_modules`）；downgrade 重建旧表空表以保证迁移链可回退。删除旧后端模块/路由/测试与旧前端页面/组件/测试，以及模型引用里的旧拼装能力；旧数据不做迁移。**生产执行迁移前必须先备份旧表并再次向用户确认清理窗口**。
6. **明确不做（本批）**：不改拆解模板与报告人群画像（数据源未定，暂缓）；不新建内容中心一级入口；不实现卡审规则库/送审单、审稿台、制作单、成片谱系、实验单扩展、岗位角色扩展；不提供脚本查重、拼装生成、开头实验室、脚本级效果聚合。

## 否决的替代方案

- **保留旧脚本库表/接口做兼容或原地改字段**：否决。旧链路与 V9.2 的按段结构、版本快照、后续单据谱系不兼容，代码未形成真实闭环；用户明确选择推翻重做并清理旧数据，避免双轨维护。
- **新建「内容中心」一级产品与导航**：否决。用户确认保留现有创意拆解产品与导航，V9.2 只作页面设计参考，不铺 01–13 页签。
- **一次性实施 V9.2 全部页面**：否决。信息量过大，用户要求按单个页面一个批次推进、每批先复述确认，确保闭环与可验收。
- **复用 `/teardown/scripts` 作为脚本 API 路径**：否决。该路径已被翻拍片单使用，且旧 `/creative-scripts` 可能残留在客户端缓存，新资源改用 `/content-scripts`。
- **每次保存覆盖 `segments`，不做版本表**：否决。后续送审单、审稿批注、制作单需要绑定不可变版本形成追溯谱系，覆盖写会丢失历史与审计依据。

## 后果

- 正面：脚本对象精简、版本只增不改，后续卡审/审稿/制作单/成片可直接绑定 `version_id`；旧脚本链路代码、表与页面一次性清掉，减少死代码与权限/接口歧义；页面与接口命名（创意脚本 / content-scripts）不再和翻拍片单混淆。
- 代价与运营前提：
  - 迁移会不可逆删除旧脚本 9 张表，生产部署前必须备份旧表并再次确认；旧数据不保留。
  - 新增 `teardown:script_write`：内置 editor 角色由启动时权限同步自动获得；自定义角色需管理员在云端「用户与权限」页授予后才能编辑。
  - 旧脚本功能（查重、拼装、开头实验室、脚本关联成片/效果、审核派发）按设计下线，相关旧页面书签/入口失效；开头实验室如需再看放回数据复盘另行排期。
- 后续：第 2 批卡审台、第 3 批审稿台、第 4 批制作单、第 5 批成片逐批确认后实施；届时再补充 `S/Q/P/W/F` 编号、状态机、实验单与岗位角色扩展。
- 验证：后端 `api/tests/test_teardown_content_scripts.py`、`api/tests/test_migrations.py`、权限/页面/架构/装配测试；前端 `apps/creative/studio/src/features/teardown/content-scripts/*.test.ts(x)`、`ItemDetailPage.test.tsx`、`registry.test.ts`；契约与路由生成（openapi / gen:routes / gen:mock-coverage）及 `scripts/check_agents.py`。具体本轮执行结果见交付说明。

# 架构决策记录（ADR）

关键设计写在这里：当初为什么这么做、否决了哪些替代方案、带来什么后果。目的不是流程，而是防止后来者（尤其是 AI）把有意为之的状态机、去重口径、选号轮换规则「优化」成等价但语义不同的 if-else。

## 怎么写

1. 复制 `TEMPLATE.md` 为 `NNNN-kebab-case.md`，编号顺延（当前最大 0042）。
2. 状态写 **提议 / 已接受 / 已被取代**（被取代时写清取代者）；实现后补实现状态与验证测试。
3. 必须写「否决的替代方案」：哪怕只是「不做」也要写原因。
4. 在本页索引表登记一行；`scripts/check_agents.py` 校验编号连续、索引齐全与模板章节。
5. 与现有 ADR 冲突时显式标注（见 `docs/agents/domain.md`），不要静默覆盖旧 ADR；改变决定就新增一篇并把旧 ADR 标为已被取代。

## 索引

| 编号 | 标题 | 状态 |
|---|---|---|
| [0001-segment-is-the-whole-asset.md](0001-segment-is-the-whole-asset.md) | 片段就是完整原片，不做切分 | 已接受 |
| [0002-cut-duration-limit-is-order-level-but-only-tightens.md](0002-cut-duration-limit-is-order-level-but-only-tightens.md) | 成片时长上限做成工单级参数，但只能收紧 | 已接受 |
| [0003-framework-recipe-includes-cut-max-limit.md](0003-framework-recipe-includes-cut-max-limit.md) | 框架配方包含成片上限，新增只读的限制接口 | 已接受 |
| [0004-segment-start-and-clip-duration.md](0004-segment-start-and-clip-duration.md) | 段级片段时长与镜头边界随机入点 | 已接受 |
| [0005-segment-speed-volume-transition.md](0005-segment-speed-volume-transition.md) | 段级倍速、音量与段间转场 | 已接受 |
| [0006-subtitles-and-music.md](0006-subtitles-and-music.md) | 字幕烧录与配乐混音 | 已接受 |
| [0007-cancel-vs-inflight-render.md](0007-cancel-vs-inflight-render.md) | 取消与在飞渲染的终态栅栏 | 已接受 |
| [0008-mixcut-dedupe-and-visual-perturbation.md](0008-mixcut-dedupe-and-visual-perturbation.md) | 混剪素材去重（同单重合率）与画面扰动 | 已被取代（A/B 由 ADR-0014 取代；C 由 ADR-0009/0010 管理） |
| [0009-voiceover-dedupe-and-asr.md](0009-voiceover-dedupe-and-asr.md) | 口播去重与本地 ASR 转写 | 已接受 |
| [0010-voiceover-modes-and-auto-prepare.md](0010-voiceover-modes-and-auto-prepare.md) | 口播去重三档、开始生成时自动准备与只读词表 | 已接受 |
| [0011-reviewer-video-access.md](0011-reviewer-video-access.md) | 审片人播放被指派成片的权限边界 | 已接受 |
| [0012-mixcut-concurrency-guards.md](0012-mixcut-concurrency-guards.md) | 混剪并发守卫（提交容量 / 重复审片 / 批量通过） | 已接受 |
| [0013-classification-batch-selection.md](0013-classification-batch-selection.md) | AI 分类单任务多 job 自动分批（单次选择 50 / 每批 10） | 已接受 |
| [0014-mixcut-combo-dedupe-and-visual-levels.md](0014-mixcut-combo-dedupe-and-visual-levels.md) | 混剪组合唯一去重与视觉扰动六档 | 已接受 |
| [0015-mixcut-asset-consumption-visibility.md](0015-mixcut-asset-consumption-visibility.md) | 混剪素材消费按操作者可读性收窄（候选池与手动补充） | 已被 ADR-0019 取代（历史记录） |
| [0016-mixcut-auto-subtitles.md](0016-mixcut-auto-subtitles.md) | 混剪字幕改为开关与素材语音自动字幕（ASR） | 已接受 |
| [0017-mixcut-review-subtitle-and-auto-asr.md](0017-mixcut-review-subtitle-and-auto-asr.md) | 无字幕审片、通过后烧录字幕与识别文本审片可编辑（含自动转写免手动准备） | 已接受 |
| [0018-template-frame-swap.md](0018-template-frame-swap.md) | 模板封装「截帧换元素」与帧候选批次 | 已实现（待独立验收） |
| [0019-mixcut-asset-visibility-all-readers.md](0019-mixcut-asset-visibility-all-readers.md) | 混剪素材库素材对所有混剪读者可见（取代 ADR-0015 的可读性收窄） | 已接受并实现 |
| [0020-mixcut-segment-asset-rotation.md](0020-mixcut-segment-asset-rotation.md) | 混剪同段素材轮换优先（默认规则） | 已接受 |
| [0021-libtv-failed-run-retry-rewind.md](0021-libtv-failed-run-retry-rewind.md) | LibTV 上游失败任务重试时复位档案并新建上游任务 | 已接受并实现 |
| [0022-libtv-single-account-selection.md](0022-libtv-single-account-selection.md) | LibTV 双账号轮换每次提交只选号一次 | 已接受并实现 |
| [0023-yyt-batch-teardown-and-snapshot.md](0023-yyt-batch-teardown-and-snapshot.md) | 柚柚兔素材明细批量拆解并同步投放快照 | 已接受并实现 |
| [0024-teardown-recovery-queue-aware.md](0024-teardown-recovery-queue-aware.md) | 拆解中断恢复按队列在途记录与宽限期判断 | 已接受并实现 |
| [0025-library-purge-deferred-object-gc.md](0025-library-purge-deferred-object-gc.md) | 彻底删除只删记录，物理对象交给周期孤儿清理 | 已接受并实现 |
| [0026-teardown-remake-prompt-single-source.md](0026-teardown-remake-prompt-single-source.md) | 复刻成片提示词改为单一来源规则集，取消总字数下限 | 已接受并实现 |
| [0027-teardown-template-lighting-wardrobe-and-quality-issues.md](0027-teardown-template-lighting-wardrobe-and-quality-issues.md) | 拆解模板补光线与服装字段，复刻结果回显未通过校验项 | 已接受并实现 |
| [0028-yyt-daily-metrics-and-pivot.md](0028-yyt-daily-metrics-and-pivot.md) | 柚柚兔成片日明细每日落库与复盘分析 | 已接受并实现 |
| [0029-effect-attribution-is-video-level.md](0029-effect-attribution-is-video-level.md) | 效果归因只到成片级，镜头与段落不落效果 | 已接受（补录） |
| [0030-script-library-creative-scripts.md](0030-script-library-creative-scripts.md) | 脚本库以编导成稿为主对象，含审核、派发与效果回流 | 已被 ADR-0036 取代（未实现，旧链路已清理） |
| [0031-inbox-cloud-master-and-identity-remote.md](0031-inbox-cloud-master-and-identity-remote.md) | 站内信以云端为主库，创意服经远端通道接入账号与消息 | 已接受（创意权限合并由 ADR-0035 取代） |
| [0032-feishu-account-bind-and-urgent-notify.md](0032-feishu-account-bind-and-urgent-notify.md) | 用户绑定飞书账号（通讯录选人）与站内信应用内加急通道 | 提议 |
| [0033-inbox-todos-and-task-orders.md](0033-inbox-todos-and-task-orders.md) | 消息中心合并未读消息与待办，通用任务单（可自定义步骤） | 已接受并实现 |
| [0034-inbox-send-message.md](0034-inbox-send-message.md) | 消息发布入口（inbox:send）与用户目录注入口 | 已接受并实现 |
| [0035-creative-permissions-in-cloud-catalog.md](0035-creative-permissions-in-cloud-catalog.md) | 创意权限目录上云统一配置，创意服只信任云端 /identity/me | 已接受并实现 |
| [0036-content-scripts-v92-per-segment-versions.md](0036-content-scripts-v92-per-segment-versions.md) | 内容中心 V9.2 按页批次落地，创意脚本改为按段脚本与只增版本快照 | 已接受并实现（第 1 批：创意脚本页） |
| [0037-compliance-console-p0-rules-checks-card-submissions.md](0037-compliance-console-p0-rules-checks-card-submissions.md) | 卡审台按 V9.2 10 落地 P0：规则库 K、文案预检与送审单 Q | 已接受并实现（第 2 批：卡审台文案版） |
| [0038-review-console-p0-orders-gates-comments.md](0038-review-console-p0-orders-gates-comments.md) | 审稿台按 V9.2 11 落地 P0：Q 通过自动建审稿单、三关/检查单与段字段批注 | 已接受并实现（第 3 批：审稿台 P0） |
| [0039-work-order-p0-locked-version-segment-dispatch.md](0039-work-order-p0-locked-version-segment-dispatch.md) | 制作单按 V9.2 05 落地 P0：锁版本、段位派发与已有素材引用 | 已接受并实现（第 4 批：制作单 P0） |
| [0040-deliverable-p0-backfill-lineage.md](0040-deliverable-p0-backfill-lineage.md) | 成片按 V9.2 06 落地 P0：多成片回填、文件上传与 F→W→P→Q→S·v→对标谱系 | 已接受并实现（第 5 批：成片 P0） |
| [0041-inbox-service-todos-and-creative-events.md](0041-inbox-service-todos-and-creative-events.md) | 跨端消息/待办接入：云端待办服务接口、创意服事件与云端取人 | 已接受并实现（第 6 批：P0 收尾） |
| [0042-p0-review-fixes-sequence-lock-and-concurrency.md](0042-p0-review-fixes-sequence-lock-and-concurrency.md) | P0 审查修复：K 序列回填、锁版本字段派生、并发不变量与输入边界 | 已接受并实现（第 1–6 批收尾修复） |

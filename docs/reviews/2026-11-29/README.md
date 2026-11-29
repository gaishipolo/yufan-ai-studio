# 2026-11-29 架构与健壮性审查

- 修复计划：[FIX_PLAN.md](FIX_PLAN.md)
- 架构扫描报告：本地临时 HTML（不随仓库提交）
- 本轮只做审查与文档，未改代码。

## 汇总

9 个审查单元，共 **132** 条发现：**16 High / 60 Medium / 56 Low**（Batch 1 89 + Batch 2 43）。

| 文档 | 审查单元 | 发现 | 状态 |
|---|---|---|---|
| [01-generation.md](01-generation.md) | `api/src/generation` | 3 H / 6 M / 5 L | done |
| [02-template-pack.md](02-template-pack.md) | `api/src/modules/template_pack` | 1 H / 9 M / 5 L | done |
| [03-template-spec-core.md](03-template-spec-core.md) | `api/src/core/template_spec` | 1 H / 7 M / 5 L | done |
| [04-llm-config.md](04-llm-config.md) | `api/src/modules/llm_config` + `api/src/infra/llm` | 2 H / 7 M / 7 L | done |
| [05-template-specs-fe.md](05-template-specs-fe.md) | `studio/src/features/template-specs` | 2 H / 7 M / 6 L | done |
| [06-template-library-fe.md](06-template-library-fe.md) | `studio/src/features/template-library` | 1 H / 7 M / 8 L | done |
| [07-shared-runtime.md](07-shared-runtime.md) | `studio/src/shared/api` + `shared/access` | 2 H / 3 M / 6 L | done |
| [08-identity.md](08-identity.md) | `api/src/modules/identity` | 1 H / 7 M / 6 L | done |
| [09-task.md](09-task.md) | `api/src/modules/task` | 3 H / 7 M / 8 L | done |

## High 优先级（建议修复顺序）

### Wave 1 · 资金与可见性

1. [生成编排 H1](01-generation.md)：终态事件在事务外发布，一次崩溃永久丢事件；恢复路径却用 outbox。
2. [生成编排 H2](01-generation.md)：在途提交被恢复器/巡检判死；libtv 提交预算 1650s > 巡检 900s，重试会二次计费。
3. [生成编排 H3](01-generation.md)：成功后的归档/封面没有耐久工作项；任务显示完成但草稿箱永久缺失。
4. [模板包 H1](02-template-pack.md)：已发布模板的私有草稿通过 `/published` 对全部读者可见。
5. [LLM H1](04-llm-config.md)：供应商改名按 env 键前缀匹配，会把同前缀兄弟供应商整组搬走（含密钥）。
6. [LLM H2](04-llm-config.md)：删除供应商只删 3 个键；残留 MODEL/TIMEOUT 会被同名重建继承。

### Wave 2 · 数据损坏与不可用

7. [模板规格基座 H1](03-template-spec-core.md)：提示词引用音频槽位能发布，之后每次生成都 400。
8. [模板规格前端 H1](05-template-specs-fe.md)：`@` 提及混用 DOM/值坐标，会切坏锚点并静默清空默认描述。
9. [模板规格前端 H2](05-template-specs-fe.md)：保存/发布响应覆盖草稿，请求在途时输入的内容消失。
10. [模板库前端 H1](06-template-library-fe.md)：`显示全部` 翻页失败后反复重发，且把失败画成“库里就这么多”。

## Batch 2 High（2026-11-29）

1. [共享运行时 H1](07-shared-runtime.md)：续期遇到 502/超时/断网即清空本地会话，一次网络抖动登出 7 天会话。
2. [共享运行时 H2](07-shared-runtime.md)：跨标签页续期竞态；失败侧删共享 refresh，成功侧随后一起登出。
3. [身份权限 H1](08-identity.md)：权限目录为空时 `prune_stale_permissions` 会删空角色/小组/个人/团队授权。
4. [任务 H1](09-task.md)：`VideoTaskStore.load` 在分支外引用未定义的 `found`，特定任务反复抛 `UnboundLocalError`。
5. [任务 H2](09-task.md)：`retry_task` 只认 `external_id`，`submit_unknown` 可绕过确认重提并抹掉台账凭证，可能二次计费。
6. [任务 H3](09-task.md)：删除是唯一「取消」；删 running 任务不调 upstream cancel，记录与对账凭证一起消失。

## Wave 1 状态（2026-11-29）

- W1-1 至 W1-6（生成 H1/H2/H3、模板包 H1、LLM H1/H2）均已修复并提交。

## Wave 2 状态（2026-11-29）

- W2-1 模板规格基座 H1：已修复，`validate_spec` 在发布前拒绝引用附加输入槽位。
- W2-2 模板规格前端 H1：**未复现**，`serialize` 与 `caretOffset` 同口径；转为 PromptBox 回归守卫。
- W2-3 模板规格前端 H2：已修复，保存/发布响应不再覆盖在途输入。
- W2-4 模板库前端 H1：已修复，翻页失败停止自动重发并给出重试入口。

## Wave 3 进度

- B2 随机改写生效配置：**已修复**。新增 `random_config` 统一默认预算、`total >= call`、回执字段与 `max_tokens` 解析。

## 后续批次

Batch 3 候选：后端 `library`、`image`、`shot`、`storyboard`、`usage`、`catalog`、`export`、`model_driver`、`health`、`api` 装配层、`core`、`db`、`infra`；前端 `shared/registry`、`entities` 及其余 features。

排序原则：资金/权限/任务状态 → 交互密集链路 → 只读与展示层。
# 生成花费统计（任务中心 / 模板库 / 用量看板）设计

- 日期：2026-12-04
- 状态：设计已确认，待实现计划
- 范围：video / image 生成任务的花费采集、存储与三处展示；不含历史回填

## 1. 背景与目标

三处界面目前完全没有花费信息：

- **任务中心**：卡片与详情只有状态、模型、比例、时长、数量、时间、归属人；唯一与钱相关的是 LibTV 账号条（可用积分）。
- **模板库**：卡片只有封面、标签、封装人、使用次数、模型、版本。
- **用量看板**：只有数量、时长、成功率与按 model/kind/owner/status/template 的分解，明细表没有金额也没有模板列。

后端现状同样空白：

- `video_tasks`、`image_jobs`、`driver_jobs` 都没有金额或积分列；`library_asset_generation.credits` 存在但生产链路从不赋值，恒为 0。
- 只有 LibTV 解析计费，且只有积分（预估 / 实际 / 消费明细）；Agnes、Bailian、GRSAI 等驱动不解析任何计费字段。
- 没有价格目录、积分单价、币种或汇率配置；`ModelOut` 与 `runtime_settings` 里都没有价格信息。
- 供应商原始响应不落库，LibTV 只在每个 run 的归档目录写 `estimate.json` / `status.json`，不可查询。
- 用量模块是只读聚合，没有自己的表，来源只有 video / image；`driver_jobs` 不在统计内。
- 任务行上已有 `template_key` / `template_version` / `template_name`，但 `GenerationRecord` 不带模板字段，任务列表与详情契约也不返回模板。

目标：

1. 每次生成都能得到一个**可解释的花费**（实付 / 折算 / 预估 / 未知 / 免费），并在任务中心可见；
2. 模板库能对选中模板给出**近期真实消费**的预估；
3. 用量看板能按**用户、日期、模板**三个维度看消费金额，并标出覆盖情况；
4. 采集方式可扩展：新增供应商只需在自己驱动文件里声明消耗来源。

## 2. 已确认的决策

| 决策 | 选择 |
|---|---|
| 计费来源 | 每个供应商驱动在**自己的文件**里解析响应，把结果挂到 `GenerationProgress.billing`（框架在 runner 里统一落事件）；驱动可选实现 `fetch_settled_billing(task_id, external_ref)`，任务终态时框架调用一次 |
| 结算补拉 | LibTV 以消费明细为准（`libtv_account.consumption`） |
| 积分换算 | 按**供应商**配置比例（键 = 驱动名大写，来源 `ModelRouter.provider_names()`），放运维页运行时配置，权限 `model_driver:config:write`，热生效；**扣费时快照比例**，历史不重算 |
| 未配置比例 | 不换算，费用记“未知”，运维页标“未配置换算比例”，绝不默认 0 |
| 币种 | 全部人民币；金额单位由驱动声明（元 / 分）；不做汇率层 |
| 存储 | 框架层 `infra/billing` + `core/ports/billing` 端口作为唯一数据所有者；**只追加**事件表 + 读时聚合净额；不存完整原始响应；v1 不删除、不归档。不新增业务模块（计费不对外提供独立路由，读接口由 task / image / usage / template_pack 各自暴露） |
| 净额 | 净额 = 结算值合计 − 退款合计；退款与事后修正以追加事件表达，不改历史 |
| 幂等 | 幂等键 = 供应商 + 外部任务/流水号 + kind + stage；重复响应不重复计费；同键但值不同则追加 `correction` 事件（带差额）；`refund` / `correction` 的键再拼供应商流水号或事件序号 |
| 对账 | 每 30 分钟；候选来自事件（**有 estimate 但无 settled**）以及声明 `billing_mutable` 的驱动在 24 小时内的已结算值；回溯 24 小时；不一致追加修正事件；超过 24 小时仍缺标记“未结算”，不再重试 |
| 统计范围 | v1 只统计 video / image 任务；`driver_jobs` 记流水但不进看板与任务中心 |
| 归日 | 按实际扣费时间（`occurred_at`）归日，时区 Asia/Shanghai；失败 / 取消只要有扣费也计入 |
| 任务中心 | 详情显示完整金额与来源标记；卡片一行紧凑金额并预留高度；免费队列显示“免费”，未知显示“—”，仅预估只在详情标“预估（未结算）” |
| 模板预估 | 只在右侧栏，选中模板时动态计算；口径 = 近 30 天、成功、settled（含折算）、均值、样本 ≥ 3；优先 `key + version`，样本不足回退 `key`，仍不足显示“样本不足” |
| 用量看板 | 新增“花费”页签（复用 7/30/90、日/周、我的/全部），日趋势 + 用户 / 模板分解，页头标实付 / 折算 / 未覆盖占比；现有明细表加“金额”“模板”两列 |
| 权限 | 沿用现有两层：他人任务花费需 `task:read:all`，全站花费需 `usage:read:all`；模板预估对能看模板的人公开（仅聚合值） |
| 历史 | 不回填；上线前的任务显示“—” |
| 默认假设 | 生图任务按“该次任务总额”显示，不按张拆分；不复用 `library_asset_generation.credits`；任务卡与明细都显示净额，有退款时附加标注 |

## 3. 非目标

- 不做历史回填，不解析 LibTV 的 per-run 归档文件；
- 不做多币种与汇率；
- 不引入按模型的价格目录（积分换算只用供应商级比例）；
- 不把 `driver_jobs` 纳入用户可见的统计；
- 不改供应商计费本身，不做财务对账之外的功能；
- 不清理 `library_asset_generation.credits`；
- 不做事件表的归档、分区与删除；
- 不新增业务模块、不新增权限码。

## 4. 总体架构

```
供应商响应（提交 / 轮询 / 完成）
   │ 驱动解析后挂 GenerationProgress.billing
   │ 终态时可选 fetch_settled_billing(task_id, external_ref)
   ▼
generation/runner.py ──► core.ports.billing（端口）
                            ▼
                     infra/billing（唯一数据所有者）
                       ├─ db/billing_events.py     只追加事件（估 / 结 / 退 / 修）
                       ├─ rates.py                 读 runtime_settings 的供应商比例
                       ├─ normalize.py             原始值 → 人民币分（比例快照）
                       ├─ store.py                 幂等追加 + 差额修正
                       └─ read.py                  净额 / 模板预估 / 看板聚合 / 待结算候选
                            ▼
        task · image · usage · template_pack（各自暴露读接口，经端口取数）

modules/model_driver/maintenance.py ──► @periodic("model_driver.billing.reconcile")
```

新增依赖：无（金额用整数分与 `Decimal`，不引入新库）。

## 5. 数据模型

### 5.1 `generation_charge_events`

| 列 | 类型 | 说明 |
|---|---|---|
| `id` | `uuid` PK | |
| `source` | `varchar(16)` | `video` / `image` / `driver` |
| `task_id` | `varchar(64)` | 业务任务 id（= `GenerationRecord.id`） |
| `owner_id` | `varchar(64)` | 任务归属用户 |
| `provider` | `varchar(32)` | 驱动名（如 `libtv`） |
| `model` | `varchar(64)` nullable | 模型 id |
| `template_key` / `template_version` / `template_name` | `varchar` nullable | 任务行上的模板快照 |
| `billing_mode` | `varchar(16)` nullable | `free` / `credits` 等（取自 `record.params["billingMode"]`） |
| `kind` | `varchar(8)` | `credits` / `money` |
| `stage` | `varchar(16)` | `estimate` / `settled` / `refund` / `correction` |
| `raw_value` | `numeric(20,6)` | 供应商原始值 |
| `raw_unit` | `varchar(16)` | `credit` / `cny_yuan` / `cny_fen` |
| `rate_snapshot` | `numeric(20,8)` nullable | 积分 → 人民币比例快照（`money` 为空） |
| `amount_fen` | `bigint` nullable | 归一化人民币**分**；`estimate` 不计入净额；`refund` 为负；`correction` 为差额（可正可负）；积分未配置比例时为 `NULL` |
| `currency` | `varchar(8)` | 固定 `CNY` |
| `external_ref` | `varchar(128)` nullable | 供应商外部任务号 / 流水号 |
| `occurred_at` | `timestamptz` | 事件发生（扣费）时间，归日依据 |
| `idempotency_key` | `varchar(200)` unique | `provider + external_ref + kind + stage`；无外部号时用 `task_id` 顶替；`refund` / `correction` 再拼供应商流水号或事件序号 |
| `created_at` | `timestamptz` | 落库时间 |

索引：`(task_id, source)`、`(owner_id, occurred_at)`、`(template_key, template_version, occurred_at)`、`idempotency_key` 唯一。

**净额定义**：`net = Σ amount_fen WHERE stage IN (settled, refund, correction)`；`estimate` 只留审计。
**有效 kind**：一个任务同时存在 `money` 与 `credits` 的结算事件时，净额只算 `money`，`credits` 事件只留审计（避免重复计费）。
**折算**：`amount_fen = round_half_up(value × rate_snapshot × 100)`（`cny_yuan` 直接 ×100，`cny_fen` 原值）。

### 5.2 读模型（`core/ports/billing` 协议）

```
task_costs(source, task_ids) -> dict[task_id, TaskCost]
TaskCost = {
    amount_fen: int | None,      # None = 未知
    state: 'settled' | 'estimate' | 'unknown',
    kind: 'money' | 'credits' | None,
    converted: bool,             # 是否经过积分折算
    refunded_fen: int,           # 退款合计（正数展示）
    occurred_at: datetime | None # 结算时间
}
# `free` 状态由展示方按业务行的 billing_mode 覆盖（video 有该列，image 没有）

template_estimate(key, version | None, window_days=30, min_samples=3) -> {
    amount_fen: int | None,
    samples: int,
    scope: 'version' | 'key' | 'insufficient',
    converted_share: float
}

usage_cost(query: CostQuery) -> {
    total_fen, actual_fen, converted_fen,
    covered_tasks, uncovered_tasks,
    trend: [{bucket, amount_fen, actual_fen, converted_fen}],
    by_user: [{owner_id, amount_fen, actual_fen, converted_fen, tasks}],
    by_template: [{template_key, template_name, amount_fen, actual_fen, converted_fen, tasks}]
}

pending_settlements(lookback_hours=24, limit=200) -> [{source, task_id, provider, model, external_ref, kind}]
```

未注册实现时端口返回中性值（空字典 / 空聚合），不报错。

### 5.3 配置

- 运行时配置键：`BILLING_CREDIT_CNY_RATE_<PROVIDER_UPPER>`（如 `BILLING_CREDIT_CNY_RATE_LIBTV`），非密钥，十进制字符串（如 `0.05`），运维页分组 `计费`，可改、热生效、扣费时快照进事件。
- 键集合由 `ModelRouter.provider_names()` 派生（公共代码不写供应商名）。
- 未配置该键的积分供应商：`amount_fen = NULL`，费用状态为“未知”。
- 权限：`model_driver:config:write`。

## 6. 采集与归一化

### 6.1 驱动契约

```python
@dataclass(frozen=True, slots=True)
class BillingSample:
    kind: Literal["credits", "money"]
    value: Decimal
    unit: Literal["credit", "cny_yuan", "cny_fen"]
    stage: Literal["estimate", "settled"]
    external_ref: str | None = None
```

- `GenerationProgress` 新增可选字段 `billing: BillingSample | None = None`；驱动解析响应时填。
- 可选能力协议（`isinstance` 探测，不进 `validate_driver` 的必填方法）：
  - `SettledBillingCapable.fetch_settled_billing(*, task_id: str, external_ref: str) -> BillingSample | None`
  - `billing_mutable: bool`（声明账务会被供应商事后修正）
- 未填 `billing` 的驱动视为不支持计费，任务费用为“未知”。

### 6.2 框架侧规则（`generation/runner.py`）

- 提交后：若返回 `GenerationProgress` 且带 `billing` → 落一条事件。
- 每次轮询后：若 `result.billing` 非空 → 落一条事件（同一任务取最后一次非空值）。
- 终态（成功 / 失败）时：若驱动实现 `SettledBillingCapable` → 调一次 `fetch_settled_billing`，非空则落事件。
- 事件写入用**独立事务**（端口实现自开会话），与任务状态更新解耦；失败只记日志，不回滚任务。
- 幂等键命中且值相同 → 忽略；命中但值不同 → 追加 `correction` 事件（差额 = 新值 − 已落库值）。
- 同一任务同时出现 `money` 与 `credits` 时，以 `money` 为准（净额不算 credits）。
- 事件携带 `owner_id` / `model` / 模板快照 / `billing_mode`，全部取自 `GenerationRecord`（模板字段需新增到记录与三个 Store）。

### 6.3 状态判定

| 条件 | `state` | 展示 |
|---|---|---|
| 业务行 `billing_mode = free` 且净额为空或 0（由展示方覆盖） | `free` | “免费” |
| 业务行 `billing_mode = free` 但存在正数净额（异常扣费） | `settled` | 真实金额（异常要露出来，不能被“免费”盖住） |
| 存在 settled/refund/correction 且 `amount_fen` 非空 | `settled` | 实付或折算金额（净额） |
| 只有 estimate | `estimate` | 详情显示“预估（未结算）”，卡片与看板不显示金额 |
| 没有任何金额事件，或积分未配置比例 | `unknown` | “—” |

## 7. 读接口与展示

### 7.1 任务中心

- `TaskOut`（视频详情与 feed）与 `ImageFeedItem`（core 端口模型）增加 `cost` 对象（形状见 §5.2）。
- 详情：完整金额 + 来源标记（实付 / 折算 / 预估 / 未知 / 免费）+ 退款标注。
- 卡片：一行紧凑金额，固定高度，避免加载与缺数造成布局跳动；`estimate` / `unknown` 不显示金额。
- 权限：他人任务的花费需要 `task:read:all`（与现有任务可见范围一致）。

### 7.2 模板库

- 新增只读接口 `GET /template-specs/{key}/estimated-cost`（必须声明在 `/{key}` 之前），按 `template_key` + 可选 `version` 返回预估；窗口 30 天、成功、settled（含折算）、均值、样本门槛 3。
- 只在右侧栏展示，选中模板时动态请求；`scope = version` 优先，样本 < 3 回退 `key`，仍不足显示“样本不足”。
- 权限：`template_pack:read`。

### 7.3 用量看板

- 新增 `GET /usage/cost`（权限同现有 `usage:read` / `usage:read:all`，超范围降级为 `mine`）：日趋势 + 用户分解 + 模板分解 + 覆盖情况。
- 现有明细表增加“金额”与“模板”两列；金额为净额，有退款时标注；无模板任务沿用现有“生成工作台 / 生图”标签。
- 权限：`usage:read` 看自己，`usage:read:all` 看全站与用户维度。

## 8. 对账

- 周期任务：`model_driver.billing.reconcile`，每 30 分钟，`leader_only=True`。
- 候选来自事件：`pending_settlements()` 返回“有 estimate 但无 settled”的任务；另对 `billing_mutable` 驱动复查 24 小时内的已结算值。
- 动作：调用驱动 `fetch_settled_billing`；拿到值则按 §6.2 落 settled 或 correction 事件。
- 兜底：超过 24 小时仍无结算值，标记“未结算”，不再重试（避免对供应商持续施压）。

## 9. 迁移与发布

- 一个 Alembic 版本创建 `generation_charge_events` 与索引，不写任何数据。
- 不回填历史；发布前创建的任务没有事件，显示“—”。
- 改接口后跑 `cd api && .venv/Scripts/python -m cli export-openapi`，四份生成物同一次提交；前端 `npm run gen:mock-coverage` 刷新 `docs/MOCK_COVERAGE.md`。
- 发布顺序：先上后端（表 + 采集 + 端口 + 读接口），再上前端三处展示；积分比例可在运维页先行配置。

## 10. 测试与验证

- 归一化：元 / 分 / 积分 × 比例快照的换算与四舍五入；未配置比例 → `amount_fen` 为 `NULL`。
- 事件：幂等（同键同值忽略）、同键异值追加 correction、退款负值、净额聚合。
- 读模型：任务净额、模板预估（窗口 / 成功 / settled / 样本门槛 / version→key 回退）、看板聚合与覆盖占比、待结算候选。
- runner 接线：提交 / 轮询 / 终态三处落事件；`fetch_settled_billing` 被调用一次。
- 驱动：LibTV 提取器（预估积分、结算积分、消费明细）与 `fetch_settled_billing`。
- 对账：候选筛选、24 小时回溯、修正事件、超期标记未结算。
- 前端：三处展示与五种状态、卡片高度不跳动、权限门控、明细新增两列。
- 后端验证：`pytest`、`ruff check src tests migrations`、`mypy --platform win32 src`；前端 `npm run verify`。

## 11. 风险

- **供应商响应里没有消耗键或结构变化**：驱动不填 `billing`，费用为未知；需要监控“未知率”并告警。
- **积分比例配错**：折算金额失真；用扣费时快照 + 运维页可见 + 未配置不换算来限制影响面。
- **事件表持续增长**：v1 不归档，需要监控表体积并预留后续分区。
- **对账增加供应商调用**：限定回溯窗口与重试次数，超期即停。
- **预估与结算混淆**：`stage` 明确区分，estimate 不进净额、不进卡片与看板。
- **驱动改动面**：`GenerationProgress` 与 `GenerationRecord` 各加可选字段，历史驱动不受影响（`validate_driver` 的必填方法不变）。

## 12. 验收标准

1. 新任务在任务中心能显示实付 / 折算 / 预估 / 未知 / 免费之一，且与事件表一致。
2. 模板右侧栏对选中模板给出预估或“样本不足”，口径符合 §7.2。
3. 看板“花费”页签按用户 / 日期 / 模板给出一致金额，覆盖占比可见。
4. 未配置积分比例的供应商不产生金额，运维页可见该配置项。
5. 重复响应不重复计费；退款与修正以事件表达且净额正确。
6. 上线前的任务显示“—”，没有任何回填。

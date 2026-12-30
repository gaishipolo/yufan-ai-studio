# 内容复盘技术方案（v1）

- 状态：**提案，未实施**（2026-12-29）
- 上游：`docs/CONTENT_REVIEW_PLAN_V2_2026-12-29.md`（内容侧结论）、`docs/CONTENT_REVIEW_DEMO.html`（形态演示）
- 证据基线：创意服 `192.168.77.47` 生产只读实测（2026-12-29），脚本 `.scratch/td_tech_research{,2}.py`、`.scratch/td_rate_denominator.py`

---

## 0. 技术调研结论：三条决定方案形状的事实

### 0.1 ROI 层面检不出差异，前链路才有信号

194 条成片（消耗 ≥ ¥500，占池内消耗 91.1%）30 天区间，bootstrap 600 次：

| 维度 | 指标 | lift | 95% 区间 | 显著 |
|---|---|---|---|---|
| 手法·开头 · 新鲜猎奇 | 前 3 秒播放率 | **1.161** | 1.053 – 1.265 | ✅ |
| 创意形式 · 剧情 | 前 3 秒播放率 | **1.117** | 1.008 – 1.242 | ✅ |
| 创意形式 · 场景种草 | 前 3 秒播放率 | **0.879** | 0.793 – 0.966 | ✅ |
| 段落 · 对比悬念 | ROI | **0.907** | 0.819 – 0.977 | ✅ |
| 手法·开头 · 痛点提问 | 前 3 秒播放率 | 1.006 | 0.900 – 1.133 | ❌ |
| 创意形式 · 口播 | ROI | 1.003 | 0.947 – 1.065 | ❌ |
| 手法·中段 · 对比演示 | ROI | 1.017 | 0.951 – 1.085 | ❌ |
| 段落 · 价格福利 | ROI | 1.002 | 0.936 – 1.070 | ❌ |

**除「对比悬念」外，所有 ROI lift 的区间都包含 1.0。** 也就是说「按标签比 ROI」在当前样本下只能产出噪声。

**技术含义**：主指标必须是前链路（3s/5s/10s 播放率），ROI 退为结果校验。任何「按标签 lift 排序出结论」的设计必须带置信区间，且只有区间不含 1.0 才允许出结论。

### 0.2 时间窗对齐必须加逻辑约束，否则直接产出伪相关

实测反例：结尾手法「无标签」的**前 3 秒**播放率 lift 0.778、「引导关注」0.870。结尾手法不可能影响前 3 秒——这就是不加约束的伪相关。

**技术含义**：对齐关系必须写进代码常量，不允许自由组合（见 §2.1）。

### 0.3 数据基础比预期好，瓶颈不在数据质量

| 检查项 | 实测 |
|---|---|
| 镜头时间轴 | 120 份报告 / 1838 个镜头，**0 个 gap >0.35s、0 个 overlap**，120/120 干净 |
| 段落覆盖 | 段落时长合计 / 成片时长：p10 = 1.0、p50 = 1.0（**100% 覆盖**） |
| 整条标签词表 | 创意形式 **6** 值、开头 **4**、中段 **3**、结尾 **4**（受控，不是自由文本） |
| 分段播放率覆盖 | 2s/3s/5s/10s 播放率 **100%**（827/827 行），完播率 92.6% |
| 成片×区间聚合 | 353 条拆解成片，**353/353** 在日明细中命中，trend 接口 0 失败，中位 13 天有数据 |
| 播放率分母 | `play_duration_*_rate` 分母 = `total_play`（72 行判据全部支持，0 反例） |

**技术含义**：时间窗对齐、跨日聚合都可以做成**精确**计算，不需要近似。

---

## 1. 数据层

### 1.1 成片级特征表 `teardown_item_features`（新增）

把现在每次请求从 `report.result` JSON 现解析的逻辑落表，让「按标签/方向筛选」变成索引查询，并保留模板版本用于分层。

```sql
CREATE TABLE teardown_item_features (
  item_id             varchar(32) PRIMARY KEY,
  video_id            varchar(64)  NOT NULL DEFAULT '',
  report_id           varchar(32)  NOT NULL,
  template_revision   integer      NOT NULL DEFAULT 0,
  -- 整条标签（受控词表）
  form_tags           jsonb NOT NULL DEFAULT '[]',
  open_tags           jsonb NOT NULL DEFAULT '[]',
  mid_tags            jsonb NOT NULL DEFAULT '[]',
  end_tags            jsonb NOT NULL DEFAULT '[]',
  -- 整条字段
  content_direction   text  NOT NULL DEFAULT '',
  hook_5s             text  NOT NULL DEFAULT '',
  pain_points         text  NOT NULL DEFAULT '',
  core_selling_points jsonb NOT NULL DEFAULT '[]',
  mid_selling_points  jsonb NOT NULL DEFAULT '[]',
  trust_evidence      text  NOT NULL DEFAULT '',
  price_mechanism     text  NOT NULL DEFAULT '',
  ending_guide        text  NOT NULL DEFAULT '',
  audience            text  NOT NULL DEFAULT '',
  viral_attribution   text  NOT NULL DEFAULT '',
  -- 结构
  segment_seq         jsonb NOT NULL DEFAULT '[]',   -- [{label,stage,startSec,endSec}]
  segment_labels      jsonb NOT NULL DEFAULT '[]',
  shot_count          integer      NOT NULL DEFAULT 0,
  duration_sec        numeric(10,2) NOT NULL DEFAULT 0,
  first3_shot_count   integer      NOT NULL DEFAULT 0,
  avg_shot_sec        numeric(10,2) NOT NULL DEFAULT 0,
  -- 镜头级聚合（仅描述，不参与归因）
  shot_elements       jsonb NOT NULL DEFAULT '[]',
  created_at          timestamptz NOT NULL DEFAULT now(),
  updated_at          timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ix_td_features_video ON teardown_item_features (video_id);
```

**写入时机**：报告 `succeeded` 后在 pipeline 落库处同事务写入；另提供按 `report_id` 重建的命令（改词表映射后回填，不改报告正文）。

**为什么需要 `template_revision`**：抽 30 份报告里有 6 份是旧模板（只有 6 个整条字段），新旧字段不能混算。

### 1.2 投放聚合：批量查 `yyt_video_daily`，不落表

```sql
SELECT video_id,
       SUM(stat_cost)        AS cost,
       SUM(pay_order_amount) AS pay,
       SUM(show_cnt)         AS shows,
       SUM(click_cnt)        AS clicks,
       SUM(convert_cnt)      AS converts,
       SUM(total_play)       AS plays,
       SUM(play_over)        AS play_over,
       SUM(dy_like)          AS likes,
       SUM(dy_comment)       AS comments,
       SUM(play_duration_3s_rate  * total_play) / NULLIF(SUM(total_play),0) AS r3,
       SUM(play_duration_5s_rate  * total_play) / NULLIF(SUM(total_play),0) AS r5,
       SUM(play_duration_10s_rate * total_play) / NULLIF(SUM(total_play),0) AS r10,
       COUNT(*) AS days
FROM yyt_video_daily
WHERE stat_date BETWEEN :start AND :end
  AND video_id = ANY(:video_ids)
GROUP BY video_id;
```

**已验证**：`play_duration_*_rate` 的分母是 `total_play`（判据：分母 <5000 且两候选分母差异 >150 的 72 行里，`rate × total_play` 全部为整数解、`rate × show_cnt` 无一为整数解）。因此按 `total_play` 加权是**精确还原** `SUM(3s 播放数)/SUM(播放数)`，不是近似。

**不要用逐成片 trend 接口做聚合**：`/yyt/analytics/videos/{id}/trend` 353/353 可用，但生产上逐成片请求是 353 次网络往返；trend 只用于单片诊断页。

### 1.3 区间口径

- 默认区间：最近 30 天，**结束日 = T-1**。实测 12-28 全量播放类指标为 0（回填延迟），12-27 正常。
- `total_play = 0` 的行（实测 230 行，`show_cnt` 多为 1）3s 播放率记 0 而非 null——聚合时按 `total_play` 加权自然把它们排除。

---

## 2. 计算层

### 2.1 时间窗对齐与逻辑约束（常量，不可自由组合）

| 内容特征 | 允许对齐 | 禁止对齐 |
|---|---|---|
| 手法·开头 | r3、r5 | ROI、CVR、r10 |
| 创意形式 | r3、r5、r10、CTR、CVR、ROI | — |
| 手法·中段 | r10、完播率、CTR | r3、r5 |
| 手法·结尾 | CVR、ROI | r3、r5、r10 |
| 结构段落 | 按 `stage` 约束：opening↔r3/r5；middle↔r10/完播；ending↔CVR/ROI | 跨 stage |
| 镜头级元素 | **仅描述** | 全部指标 |

违反约束的组合在服务端直接 400，不在页面兜底。

### 2.2 lift 与置信区间

```
池         = 区间内消耗 ≥ minCost 的拆解成片
lift(标签, 指标) = 加权指标(含该标签的成片) / 加权指标(池)
CI         = 成片级 bootstrap 重采样 1000 次（分子分母同步重算）
显著       = CI 不含 1.0
```

预计算成本：194 条 × 1000 次 × (4 个标签组 + 13 个段落) ≈ 3.4 万次聚合。落 `AppMeta` 缓存，键含区间、`minCost`、池版本（成片数 + 最新 `updated_at`）。

### 2.3 护栏

| 护栏 | 取值 | 实测依据 |
|---|---|---|
| 最小消耗门槛 | 单条 ≥ ¥500 | 门槛后 194 条仍占池内消耗 91.1%；低消耗三档加权 ROI 6.70 vs 高消耗 5.43，不设门槛必被小样本主导 |
| 最小样本量 | n ≥ 8 | 低于此不计算 CI，只标「样本不足」 |
| 显著性 | CI 不含 1.0 | 见 §0.1 |
| 展示要求 | n、消耗、区间、池定义必须同屏 | 现有页面只给比率不给分母 |

### 2.4 时间处理：不给日期选择器，做三层控制

实测（353 条成片逐日序列，2026-11-29~12-27）：

| 事实 | 数据 | 含义 |
|---|---|---|
| 同片逐日 ROI 波动 | 变异系数中位 **0.446**（p25 0.354 / p75 0.534） | 单日噪声 45%，远大于标签效应（±5–16%） |
| **生命周期效应** | ROI 第 1 天 **7.13** → 第 10+ 天 **4.55**（−36%），3s 播放率 40.0% → 42.7% 几乎不变 | ROI 随投放天数单调衰减，前链路没有这个偏差 |
| 大盘周漂移 | 周 ROI 7.05 → 5.65 → 5.30 → **4.13**；3s 播放率稳定 40.5–42.4% | ROI 一个月跌 41%，前链路稳定 |
| 活跃天数 | p25 7 天 / p50 12 天 / p75 18 天 | 片子投放天数差异大，直接比 ROI 等于比天数 |

**结论：不做自由日期区间筛选，做三件事。**

1. **生命周期分层**——ROI 的生命周期效应（7.13 → 4.55，差 57%）远大于任何标签效应（±16%）。lift 计算必须按投放天数分层（day 1–3 / 4–7 / 8+）或把「投放天数」作为协变量控制，否则「跑得久的老片」和「刚上线的新片」不可比。
2. **分周一致性检验**——已验证可行且有区分度：

   | 标签 | W1 | W2 | W3 | W4 | 方向 |
   |---|---|---|---|---|---|
   | 手法·开头 · 新鲜猎奇 | 1.166 | 1.197 | 1.096 | 1.214 | **4/4 >1** |
   | 创意形式 · 剧情 | 1.126 | 1.074 | 1.049 | 1.049 | **4/4 >1** |
   | 创意形式 · 场景种草 | 0.893 | 0.860 | 1.013 | 0.922 | 3/4 <1 |

   4/4 同向才允许出「可放大」；3/4 标「不稳定，仅观察」。
3. **前链路优先**——3s 播放率既无生命周期偏差（40.0 → 42.7%）也无周漂移（40.5–42.4%），这正是它能检出显著差异、而 ROI 检不出的原因。

**为什么不给日期选择器**：按周分池只有 64–68 条成片、标签子组 12–21 条，样本量不足以支撑结论；且大盘 ROI 一个月跌 41%，自由选区间会诱导挑出对自己有利的窗口。真正需要时间筛选的是**单片诊断**——看逐日趋势判断衰退与否，那是相对时间（投放第几天），不是日历区间。

---

## 3. 接口层（权限沿用 `teardown:read` / `yyt:read`，不新增权限点）

| 端点 | 用途 |
|---|---|
| `GET /teardown/review/overview?startDate=&endDate=&minCost=` | 池基线 + 显著结论列表（只返回 CI 不含 1.0 的） |
| `GET /teardown/review/dimension?dim=open\|form\|mid\|end\|segment&metric=r3\|r5\|r10\|ctr\|cvr\|roi` | 该维度的 lift + CI + 样本；非法组合 400 |
| `GET /teardown/review/item/{itemId}?startDate=&endDate=` | 单片诊断：漏斗 + 段落时间轴 + 逐日 + 整条字段 |
| 复用 `GET /yyt/analytics/videos/{videoId}/trend` | 单片逐日 |

---

## 4. 前端

形态见 `docs/CONTENT_REVIEW_DEMO.html`（单文件，内嵌生产真实数据，可直接打开）。要点：

- 结论条**只放显著结果**，不显著的进图表但不进结论。
- 每个 lift 必须同时显示 n、消耗、95% 区间；不显著用灰色，不用红绿暗示方向。
- 单片诊断用**漏斗 + 段落时间轴**，不用透视表——内容人的思考单位是段落和秒。
- 段落格子重叠不可相加，页面必须写明。

---

## 5. 落地路线

**P0（1–2 周）**：`teardown_item_features` 表 + 迁移 + 回填脚本；批量聚合查询；逻辑约束常量；lift + bootstrap 预计算与缓存；三个只读接口；修现有口径硬伤（来源标签、`basis=net` 恒 null、指标别名、达标率默认阈值 2.5）。

**P1（2–4 周）**：决策页前端（照 demo 形态）；`content_direction` 归一（120 条里 105 个不同值，需 LLM 聚类 + 人工确认，或直接用「创意形式」替代）；话术特征抽取。

**P2（4–8 周）**：结构指纹检索（找同结构不同变量的片子对）；内容实验台账；播放留存曲线调研。

**契约与守卫**：改 schema 必须重导 `openapi.json` / `API.md` / `schema.ts`；新增端点跑 `npm run gen:routes` 与 `gen:mock-coverage`；新增迁移同步 `api/tests/test_migrations.py` 的 head 断言；lift 口径、逻辑约束表、播放率加权口径属关键设计，需写 ADR。

---

## 6. 未决问题与风险

1. **样本量天花板**——门槛后 194 条，分到 13 个段落 × 4 个标签组，单格中位样本量约 20–50。结论只能是方向性的，不能当因果。扩样本需要批量拆解管线，是另一个量级的工作。
2. **ROI 检不出差异**——见 §0.1。ROI 只能做结果校验；业务若坚持「按 ROI 选方向」，当前数据给不出可靠答案。
3. **完播率信息量低**——30 天加权完播率 0.36%，单日中位 0、p90 6.12%（成片中位 52 秒）。中段指标建议改用 10s 播放率。
4. **`content_direction` 不可用**——120 条里 105 个不同值（样例「活动促销/直播引流」「活动促销与产品种草结合的口播讲解视频。」）。需归一或弃用。
5. **标签覆盖不均**——手法·结尾 73%、手法·开头 80%；「无标签」本身是一个显著类别（r3 lift 0.917），不能当缺失处理。
6. **detail API 不暴露 `raw`**——若要片内秒级留存曲线（「第 7 秒流失最多」），需直连生产库读 `yyt_video_daily.raw` 或向柚柚兔申请接口。
7. **开头节奏无区分度**——182 条前 3 秒只有 0–1 个镜头、12 条 2 个、0 条 3+。开头节奏分析在当前样本下做不出差异。

# ADR-0004：段级片段时长与镜头边界随机入点

- 状态：**已接受**（2026-12-09；用户批准 D1-A / D2-A）
- 领域：混剪工作台
- 关联：ADR-0001（片段就是完整原片）、ADR-0002（成片时长上限）、ADR-0003（框架配方成片上限）

## 背景

ADR-0001 把「片段」定为**完整原片**：选到哪条就整条用，成片长度由素材决定。
Phase2 已实现后端 `clipDurationSec` 能力（从原片 0 秒起取 N 秒），但界面不暴露，
入点恒为 0 —— 用户想要「同一素材每次从不同镜头开始」，否则多条成片会是同一段画面。

本次把片段时长开放给段（工单/配方）并让入点**从镜头边界随机取**，同时保证：

- 默认（不填片段时长）行为与渲染命令**逐字不变**；
- 同一 seed + 同一缓存状态可复现；
- 预估看到的组合 = 建单组合（入点不改变选材）。

## 决策

1. **默认整条原片**：`clipDurationSec` 为空时仍是完整原片（ADR-0001 不变）。
2. **设了片段时长**：入点从**缓存的镜头边界**里随机选，满足
   `0 < start <= 原片时长 - clip`；`start + clip <= 原片时长`。
3. **短素材（D1-A）**：原片短于片段时长时按实际长度截短
   `duration = min(clip, total - start)`，不缩小候选池、不报错。
4. **无缓存/检测失败（D2-A）**：回退 `start = 0`，建单不阻塞；后台 job 补算。
5. **随机流分离**：选材仍用 `random.Random(f"{seed}:{index}")`；入点用独立的
   `random.Random(f"{seed}:{index}:{segmentKey}:start")`，**不消耗选材 rng**。
6. **缓存表** `mixcut_scene_boundaries`：`library_asset_id` 主键 +
   `duration_sec / detector_version / boundaries(JSON) / status(ok|empty|failed) /
   error / computed_at`；幂等键 = 素材 + 时长 + 检测器版本。
7. **触发**：加入剪辑库（仅视频）入队；观察者检测到时长发变化入队；
   CLI `mixcut-scene-backfill`（dry-run / `--execute` 仅入队）回填历史。
8. **检测**：ffmpeg `scdet=threshold=20` + `metadata=print:key=lavfi.scd.time`，
   忽略 0 与结尾，升序去重；单条 subprocess 超时 10 秒；失败/超时写 `failed`。
9. **渲染**：`-ss` 在 `-i` 前；`trim` 只作用于视频链；音频 `atrim` 对齐；
   默认（无 clip）命令不改。worker 的时长按 `min(duration, total - start)` 再夹一次。
10. **预估不变**：estimate 不读取 boundaries、不改变资产选择序列；start 只影响
    成片内容，不影响时长区间/条数。

## 备选与不采纳理由

| 备选 | 不采纳的理由 |
|---|---|
| 入点恒 0（现状） | 用户要「不同镜头」，多条成片画面重复 |
| 固定网格（每 N 秒） | 不贴镜头，容易从动作中间切开 |
| 手动入点输入 | 体验与校验复杂，先把随机做好 |
| 每次建单实时检测 | 全片解码、慢且不可复现；必须缓存 |
| 入点复用选材 rng | 会改变后续段选材，导致「预估组合 ≠ 建单组合」 |
| 短素材跳过（D1-B） | 小池子会被清空，用户看到的是缺口而不是可用素材 |
| 无缓存阻塞等待（D2-B） | 建单被慢解码卡住，且缓存缺失是常态（新素材） |

## 后果

- 新增表与迁移（`d5a9b3c7e104`，单 head）；`downgrade` 删表，缓存可重算。
- 新增 `mixcut.scene` job（由全局 worker 消费、无 per-handler 并发；单条检测 subprocess 超时 10 秒、job 超时 60 秒、失败不重抛）与
  CLI 回填命令；加入剪辑库与素材时长变化时自动入队。
- 工单 picks 在有 clip 时写 `startSec`（可能非 0）与 `clipDurationSec`；
  无 clip 时仍不写这两个键，旧 picks 形状不变。
- 缓存从无到有只影响**新生成**的 picks；已落库的 picks 冻结，重试/重渲不变。
- 老工单/老 picks（`startSec=0`）完全兼容；渲染默认命令逐字不变。
- 检测算法升级需递增 `DETECTOR_VERSION`，旧缓存自然失效并重算。

## 回滚

- 行为回滚：让选材不再解析 boundaries（回退 `start=0`）即可，picks 已冻结不受影响；
  渲染层无需改（`start=0, trim=False` 就是一期命令）。
- 数据回滚：删除缓存表/迁移（无业务数据，只有可重算的缓存）。
- 前后端同批：前端片段时长输入依赖本后端能力；回滚时一并隐藏输入。
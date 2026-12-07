# 混剪二期 · 第一批：片段入出点（能力层）

> 状态：**已完成**（后端能力 + 段级片段时长；不含前端 UI、不含自动入点策略）
> 领域语言依据：`CONTEXT.md` 的「片段（Segment）：时间线上的一个时间区间：引用某个资产，取它的某一段（入点/出点）。可带速度、音量。」

## 1. 这批解决什么

一期每段只能**整段用掉**原片：`orders.py` 的 `_pick()` 把原片总时长写进 pick 的
`durationSec`，`worker.py` 直接拿它当片段时长，渲染层只有 `atrim=duration=`。
同一条素材在每条成片里都被完整放一遍，「混」只发生在素材之间的组合上，没发生在素材内部。

这批把「片段 = 资产 + 入出点」落成可执行的能力：**选材时记下入出点，渲染时按入出点裁**。

## 2. 做了什么

| 层 | 改动 | 位置 |
|---|---|---|
| 契约 | 段上新增选填 `clipDurationSec`（秒，> 0） | `modules/mixcut/frameworks.py` |
| 契约 | pick 出参新增 `startSec` / `clipDurationSec`；`durationSec` 语义改为「这一段在成片里占多长」 | `modules/mixcut/schema.py` |
| 选材 | `_pick()` 按片段时长写 pick；时长上限改按**片段时长**算 | `modules/mixcut/orders.py` |
| 渲染 | `RenderSegment` 增加 `start` / `trim`；命令支持 `-ss`（输入端 seek）与 `trim=duration=`（视频链裁剪） | `modules/mixcut/render_plan.py` |
| 渲染 | 按 pick 的入出点组装片段；片段不越过原片尾部 | `modules/mixcut/worker.py` |

### 行为口径

- **不填 `clipDurationSec`（默认）**：整段原片，渲染命令与一期**逐字相同**
  （`tests/test_mixcut_render_plan.py::test_default_segment_command_is_unchanged` 钉住）。
- **填了 `clipDurationSec`**：从原片 **0 秒**起取这一段；实际片段时长会被截到原片总长以内。
- **时长上限**：单段素材上限与单条成片总时长上限都按**片段时长**算，不是原片总长。
  设了片段时长后，长原片不会再因为「原片太长」被拒。
- **`durationSec` 语义**：出参里它表示「这一段在成片里占多长」。审片页与任务卡片显示的
  「前段 · 2s」用的就是它，所以前端不用改就能显示正确的片段时长。

## 3. 这批**没有**做什么（留给后续批次）

- 随机 / 自动入点：入点本批恒为 `0`。**入点是选材策略**，不是渲染能力 ——
  自动挑入点要回答「挑在哪一帧不切坏镜头」，那是另一批的事。
- 变速、音量（`CONTEXT.md` 里片段「可带速度、音量」）。
- 前端时间线编辑 UI：段级 `clipDurationSec` 目前只能通过 API 传，前端还没有输入框。
- 成片在线编辑、字幕、BGM、转场。

## 4. 兼容性

- 契约只加**可选**字段，`CamelModel` 不禁止额外键：旧版本应用读到带
  `clipDurationSec` 的配置不会崩，只会忽略它（退化成整段原片）。
- 不需要迁移：段配置与 pick 都存在 JSON 列里。
- 已存的工单与 picks 不受影响（默认路径的 pick 内容一字未变）。

## 5. 下一批建议

1. 随机入点的**策略**（怎么挑一个不切坏镜头的入点）与它的可复现口径；
2. 前端段级「片段时长」输入框 + 时间线编辑；
3. 变速与音量。

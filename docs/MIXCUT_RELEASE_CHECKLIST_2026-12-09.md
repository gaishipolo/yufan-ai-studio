# 混剪工作台 · 生产发布清单（2026-12-09）

> **2026-12-14 更新**：素材去重升级为组合唯一 + 视觉扰动六档（ADR-0014，取代 ADR-0008
> 的旧 A/B）；迁移单 head 更新为 `a7d2e5f9c1b3`。本文仍为发布计划，不代表已部署。

> **本清单由团队准备，执行由用户/运维完成；团队未执行任何生产写操作。**
> 所有命令都在目标环境执行；清单中的默认值是代码声明值，生产实际值需执行时记录，未验证的数字不要预填。

- 适用版本：混剪 Phase1 已验收范围（含建单双入口、框架配方成片上限、`GET /mixcut/limits`、409 缺口提示；字幕/BGM 见 ADR-0006，段间转场/整段倍速/整段音量见 ADR-0005）
- 排除范围：在线编辑/看板/移动端专门适配/团队共享/导出（Phase1 §13）；手动入点/出点不做（镜头边界随机入点 + 片段时长见 ADR-0004）；**不做**抽帧/镜像/画中画/MD5 等规避平台检测的对抗性手段；素材去重已升级为**组合唯一 + 视觉扰动六档**（ADR-0014，取代 ADR-0008 的旧 A/B）
- 已实现补充：口播去重 C 已实现（ADR-0009，上线前置见 §6.2）；三档/自动准备/只读词表见 ADR-0010（C3 三档 enum 与请求内 policy、C4 前端自动准备、C5 Ops 只读词表均已实现）

## 1. 发布前代码核对

1. 发布提交以最终批准推送的 commit 为准；确认后端与前端**同批**发布（新前端依赖 `GET /mixcut/limits`）。
2. 生成契约无漂移：

   ```bash
   cd api
   .venv/Scripts/python.exe -m cli export-openapi --check   # 四份「无变化」，exit 0
   ```

3. mock 覆盖率文档与源码一致：

   ```bash
   cd studio
   npm run gen:mock-coverage -- --check                     # exit 0
   npx vitest run src/app/registry/mock-coverage.test.ts
   ```

4. 滚动发布兼容（ADR-0003）：
   - 新前端 + 旧后端：`GET /mixcut/limits` 404 → 输入不夹上界 + 中性提示「暂时拿不到全局上限」，保存仍由服务端校验兜底；
   - 旧前端 + 新后端：旧 bundle 不调新接口，行为不变。

## 2. 数据库迁移（含混剪来源回填）

当前代码的单 head 是 `a7d2e5f9c1b3`（`api/migrations/versions/a7d2e5f9c1b3_mixcut_combo_and_visual_levels.py`，混剪组合签名与视觉档位；父节点 `f4a1c8d70b29`）。此前 `f4a1c8d70b29`（提交容量锁）、`e7b3c9d41a52`（渲染错误详情）、`c1a7d4e92b60`（语音转写缓存）、`b7d2e4f19a63`（旧画面扰动 `mixcut_cuts.effects`）、`d5a9b3c7e104`（镜头边界缓存）、`c4f8a1d29b60`（来源回填）与 `e4b1c9a72d38`（AI 分类表）是历史节点。

```bash
cd api
.venv/Scripts/python.exe -m alembic heads     # 应为 a7d2e5f9c1b3 (head)
.venv/Scripts/python.exe -m alembic current   # 记录升级前的实际版本；不在本版本迁移链则停下核查
.venv/Scripts/python.exe -m alembic upgrade head
.venv/Scripts/python.exe -m alembic check
```

**来源回填执行顺序**（数据迁移，不可逆）：

1. 部署本批代码（后端与前端同批）；
2. 备份：`app backup --out <目录> --note "混剪来源回填前"`；
3. 只读预览：统计 `origin='generated'` 且 `library_asset_generation.source_module='mixcut'` 的资产数量与样本，确认后再取得批准；
4. 批准后执行 `alembic upgrade head`（收敛到当前单 head `a7d2e5f9c1b3`；来源回填迁移本身是链路节点 `c4f8a1d29b60`）。

`downgrade()` 为空实现，**回滚靠执行前的备份**；不要用 `UPDATE ... SET origin='generated' WHERE origin='mixcut'` 反推（会把回填后新建的混剪资产也改错来源）。详见 `docs/OPS.md` §10.1。

**镜头边界缓存（`d5a9b3c7e104`，ADR-0004）**：

- 迁移只建表 `mixcut_scene_boundaries`（`library_asset_id` 主键、时长、检测器版本、边界 JSON、状态、错误、计算时间），不写业务数据；`downgrade` 删表（缓存可重算）。
- 检测在 worker 的 `mixcut.scene` job 中执行（单条 subprocess 超时 10 秒）；加入剪辑库与素材时长变化会自动入队。
- 历史素材回填：先 dry-run 再 execute，**只入队、不直接跑 ffmpeg**：

  ```bash
  python -m cli mixcut-scene-backfill            # 输出待回填数量（dry-run）
  python -m cli mixcut-scene-backfill --execute  # 仅入队，由 worker 检测并缓存
  ```

- 无缓存/检测失败/静帧无边界时，建单回退 `start=0`，不阻塞建单；片段时长与入点不影响预估条数/时长区间。

**组合去重与视觉六档（`a7d2e5f9c1b3`，ADR-0014）**：

- 给 `mixcut_cuts` 加 nullable `combo_signature`（String(64)），并建部分唯一索引
  `(order_id, combo_signature)`，条件 `combo_signature IS NOT NULL AND status != 'discarded'`；
- `mixcut_cut_assets` 唯一约束由 `(cut_id, asset_id)` 改为 `(cut_id, segment_key)`
  （允许同一成片不同段复用同一素材；同段仍唯一）；
- **不做旧数据回填**：旧 cuts 的 `combo_signature` 保持 NULL，部分索引不约束；生成时从
  picks 现场计算签名参与比较；
- `downgrade()` 删索引与列，但**有意保留** `(cut_id, segment_key)` 唯一约束；要彻底回到
  旧 schema 需先人工清理同 cut 同素材多段行，见 ADR-0014 §5；
- 无新权限/端点/错误码；组合/同区间耗尽复用 40995，`details.reason` 可读。

**语音转写缓存（`c1a7d4e92b60`，ADR-0009）**：

- 迁移只建表 `mixcut_asset_transcripts`（复合主键 `library_asset_id + model + model_version + language`，另有状态、文本、句段 JSON、错误与计算时间），不写业务数据；`downgrade` 删表。
- 不做历史回填：开启口播后由 prepare 按候选池逐条建 pending 并入队转写；成功结果由 `succeeded` 行读取，失败/进行中不参与选材。
- 模型或依赖缺失时，开启口播后的 prepare 返回 503；`MIXCUT_VOICEOVER_MAX_ASSETS` 默认 200，超限返回 400。详见 §6.2。

## 3. 权限与角色

页面码（4 个）：

- `page:mixcut-assets`、`page:mixcut-create`、`page:mixcut-tasks`、`page:mixcut-review`

接口码（12 个）：

- `mixcut:asset:read`、`mixcut:asset:manage`、`mixcut:asset:classify`
- `mixcut:taxonomy:manage`
- `mixcut:framework:read`、`mixcut:framework:write`、`mixcut:framework:manage:any`
- `mixcut:order:create`、`mixcut:order:read`、`mixcut:order:read:any`、`mixcut:order:update`
- `mixcut:review`

说明：

- `GET /mixcut/limits` **不新增权限码**，用 `mixcut:framework:read` 或 `mixcut:order:create` 任一（ADR-0003）；
- `GET /mixcut/voiceover-terms`（只读词表）**不新增权限码**，用 `mixcut:framework:read` / `mixcut:order:create` / `model_driver:config:read` 任一；`page:ops` 是页面码，不作接口码（ADR-0010 决策 5）；
- 剪辑素材库内上传 `.mp4` 复用素材库的 `library:create`，不是混剪新权限；
- `mixcut:asset:classify` 是**逐条付费调用视频模型**的权限，与 `mixcut:asset:manage` 分开；角色建议见 `docs/MIXCUT_PHASE1_ROLES.md`。

验证方法（用测试账号，不用超管）：

1. 建一个只有建单权限的账号：能看到素材库/创建工单/任务中心，看不到审片页；直接调 `GET /api/v1/mixcut/limits` 返回 200；调审片接口返回 403。
2. 建一个只有 `mixcut:review` 的账号：只能进入审片页并审被指派的工单；建单接口 403。
3. 无任何混剪页面权限的账号：直达 4 个路由均显示无权限；`GET /api/v1/mixcut/orders` 返回 403。

## 4. AI 分类启用（已决定启用，先小批量）

1. 在 LLM 配置页给目标模型勾选「视频」能力；
2. 在「素材分类测试」页显式选择该模型并**「覆盖生产配置」保存**（保存时会再校验视频能力）；
3. 未保存时分类入口应**禁用并写明原因**；保存后热生效；
4. 先跑 **1–3 条小样本**，记录：模型 id、prompt 版本、温度/max tokens/单次超时/总预算、实际 tokens 与耗时；
5. 首版输入限制（代码口径）：只处理视频；原片 ≤ 50MB、时长 ≤ 30 秒；仅 `video/mp4`；整段 base64 内联发送；
6. 单次选择与应用建议均最多 **50 条**；后台按每批 **10 条**自动分批（50 条 = 5 个 job，每个 job 只处理自己的 10 条区间）；
7. 失败策略：连接未建立自动重试一次；其余失败不自动重试，由用户显式重试；巡检不自动重发（任务级阈值 = 批数 × 单批超时）。

## 5. OPS 运行时配置与渲染环境变量

以下为代码默认值（生产实际值执行时记录；未验证的数字不要写入文档）：

| 键 | 含义 | 默认值 | 范围 |
|---|---|---|---|
| `MIXCUT_SCOPE_MAX_POOL` | 单段候选池上限 | 5000 | 1–1,000,000 |
| `MIXCUT_SCOPE_MAX_MANUAL` | 每段手动补充/取消上限 | 500 | 1–1,000,000 |
| `MIXCUT_ASSET_MAX_DURATION_SEC` | 单段素材最长时长（秒） | 30 | 1–3600 |
| `MIXCUT_CUT_MAX_DURATION_SEC` | 单条成片最长时长（秒） | 90 | 1–3600 |
| `MIXCUT_FOLDER_MAX_DEPTH` | 文件夹最大深度 | 8 | 1–32 |
| `MIXCUT_FOLDER_INCLUDE_DESCENDANTS` | 勾选文件夹默认含子树 | true | true/false |

渲染/队列环境变量（`.env.example` 当前默认值）：

| 键 | 默认值 | 说明 |
|---|---|---|
| `WORKER_ENABLED` | 见环境配置 | 必须启用渲染 worker |
| `MIXCUT_MAX_RENDERING_ORDERS_PER_USER` | 2 | 同一账号在途渲染工单上限，0 = 不限 |
| `MIXCUT_TEMP_STORAGE_LIMIT_MB` | 2048 | 同一账号未审/未清理临时成片总大小上限，0 = 不限 |
| `MIXCUT_RENDER_TIMEOUT_SEC` | 900 | 单条渲染/ffmpeg 超时 |
| `MIXCUT_FFMPEG_THREADS` | 2 | ffmpeg 线程数，0 = 自动 |

核对项：OPS 运行时配置页的「混剪」分组值与上表口径一致；成片时长全局默认 90 秒（工单/框架只能收紧）。

## 6. 服务与依赖

- 渲染 worker 进程在运行（`WORKER_ENABLED` 打开），队列无积压/死信异常；
- 场景检测 worker 与渲染共用 worker 进程：`mixcut.scene` handler 已注册（启动日志/`cli modules` 可见），检测结果写入 `mixcut_scene_boundaries`；无缓存/失败回退 `start=0`；
- `imageio-ffmpeg` 可执行（渲染、场景检测与 `doctor` 的 `mixcut.ffmpeg` 检查）；
- 对象存储临时前缀 `mixcut/tmp/...` 可写，24h GC 周期任务已注册；
- DB 可达且迁移完成；
- 部署自检：

  ```bash
  cd api
  .venv/Scripts/python.exe -m cli doctor --strict   # 退出 0
  ```

  重点看：`mixcut.ffmpeg`、投影缺口、卡住渲染、临时占用四项。

## 6.1 媒体能力前置核对

以下 10 项按 `20261209-mixcut-media-env-check.md` §5 整理；**逐项在目标环境执行并记录输出**。第 2/3/4/5/8 项与 M2/M3（变速/音量/转场/字幕/配乐）相关，启用对应批次前必须全过；第 1/6/7/9/10 项本轮 M1 就需要。

| # | 核对项 | 命令 | 预期/判定 |
|---|---|---|---|
| 1 | ffmpeg 身份与版本 | `python -c "import imageio_ffmpeg as i; print(i.__version__, i.get_ffmpeg_exe(), i.get_ffmpeg_version())"` | 记录包版本/二进制/ffmpeg 版本；与发布记录不同则重跑媒体测试 |
| 2 | 滤镜矩阵 | `ffmpeg -filters` 过滤 `setpts atempo volume fade subtitles ass scdet metadata amix xfade` | 全部存在；缺任一项则对应媒体批次不得上线 |
| 3 | libass/fontconfig 编译开关 | `ffmpeg -version` 的 configuration | 含 `--enable-libass`、`--enable-fontconfig`、`--enable-libfreetype`、`--enable-libfribidi` |
| 4 | 中文字体 | `dir C:\Windows\Fonts\msyh.ttc C:\Windows\Fonts\simhei.ttf`（Linux 用 `fc-list :lang=zh`） | 至少一条存在；否则补字体或 `fontsdir` |
| 5 | 字幕烧录实测 | 1s 黑底 + 中文 `probe.srt` + `subtitles=...:fontsdir=...:force_style=...` 输出 null | 退出 0；无 Fontconfig/Glyph 错误；肉眼无方框 |
| 6 | 版本漂移 | 目标 venv 的 `imageio-ffmpeg` 版本 vs 发布记录 | 不一致时先固定/升级并重测；仓库无 lock，建议记录或 pin |
| 7 | 场景检测耗时 | `python -m cli mixcut-scene-backfill --dry-run` 后抽单条计时或看 job 日志 | 单条 ≤10s；失败/超时回退 `start=0`，不阻塞建单 |
| 8 | 0.5x 临时占用 | 造一条 0.5x 成片，记录 `temp_size_bytes` 与配额 | 未触发 `RENDER_TEMP_QUOTA`；接近 2048MB 时调高配额或限制 |
| 9 | 回填队列 | 回填前查看队列/worker；分批执行 | 不把渲染任务长期挤在回填后面；必要时错峰 |
| 10 | doctor | `python -m cli doctor --strict` | 0 失败；`mixcut.ffmpeg` PASS（它不验滤镜/字体，1–5 仍需手工） |

> 字幕/配乐（ADR-0006）另需：用一张含中文字幕的工单实跑一次烧录并抽帧确认无方框；用「2 段视频 + 1 段音频」实跑一次 `amix`，确认输出时长 = 视频总长、无音轨不炸；确认 `-stream_loop` 可用（probe 已实测，发布环境复测）。

### 6.2 口播去重（C）上线前置

> 以下为执行清单，本次文档任务**未执行**任何安装或生产操作。

1. **安装依赖**（在目标 venv，版本由 `api/pyproject.toml` 的 `asr` extra 锁定）：

   ```bash
   cd api
   .venv/Scripts/python.exe -m pip install -e ".[asr]"
   ```

   包含 `faster-whisper==1.2.1`、`av==15.1.0`、`opencc-python-reimplemented==0.1.7`。
   未安装时 voiceover 不可用，开启后 prepare 明确 503，不静默降级。

2. **离线分发模型**：模型不随仓库分发。默认 `small` 约 **464MB**；把模型放到目标机
   可读目录，配置 `ASR_MODEL_ROOT`，并设置 `HF_HUB_OFFLINE=1` 禁止联网拉取。
   `ASR_MODEL` 可写模型名或本地模型目录；`medium` 可选但更大、更慢，不是默认值。

3. **配置 ASR 键**：至少核对 `ASR_PROVIDER=local`、`ASR_MODEL=small`、
   `ASR_MODEL_ROOT=<模型目录>`、`ASR_DEVICE=cpu`、`ASR_COMPUTE_TYPE=int8`、
   `ASR_LANGUAGE=zh`、`ASR_BEAM_SIZE=5`、`ASR_CPU_THREADS=8`、
   `ASR_TIMEOUT_SEC=300`、`ASR_MAX_CONCURRENCY=1`、`ASR_VAD_FILTER=false`。
   生产模板 `api/.env.production.example` 只给空键，执行时填写并记录。

4. **候选池上限**：`MIXCUT_VOICEOVER_MAX_ASSETS` 默认 **200**；超过上限 prepare
   返回 **400** 且不入队。收窄段范围/类别/标签后再试。

5. **失败模式核对**：缺少 `api[asr]`、模型路径不存在或 `ASR_PROVIDER=off` 时，
   开启口播后 prepare 返回 **503**（fail-closed）；estimate 不转写，只读缓存并显示待转写/
   失败提示；create 只使用已转写素材，缺转会少条并给缺口原因。

6. **小样本冒烟**：用 1–3 条有音轨素材执行 prepare，确认 pending→running→
   succeeded、缓存表写入、ready 后可建单；再关闭 voiceover 确认 prepare 返回
   `enabled=false` 且不再入队。C0e 已完成阈值复验并冻结首版默认：单句 0.85 或
   相邻 2 句窗口 0.85、6 字下限（20/20 校对稿；ASR-to-ASR 6/6 已知样本对；
   0.80 误报增多、0.90 漏检）。验证仅覆盖单品类 20 条样本（内衣广告），跨题材
   待扩样；通用 CTA 误报已知，首版不做白名单。

7. **三档与旧配置兼容冒烟**（ADR-0010；C3 后端上线后先用 API/旧前端验证，
   C4 前端上线后再走界面）：旧 `voiceover=true` 配置读回为 `standard`
   （行为同 0.85/2/6），`false`/缺省读回为 `off`；estimate/create/prepare 的
   出参始终为 `off|standard|strict`；`voiceover=off` 的 prepare 返回
   `enabled=false` 且不入队；strict（0.80/5 字）只用现有样本验证跑通，不扩样。

8. **自动准备冒烟**（C4 上线后执行）：未准备时点「开始生成」→ 提示「正在准备
   中，请稍候」→ ready 后自动重新 estimate 并在条数足够时提交；fresh 估算不足/
   prepare 失败/配置变化不自动提交；存草稿不自动准备、保存条件不变；准备中改
   类别/标签需重新准备。

9. **部署顺序与回滚**：C3 后端先发 → 用旧前端回归验证 bool 入参仍可用 →
   C4 前端；C5 后端 → C5 前端。回滚反序（前端先回、后端后回）；行为回滚把
   `dedupe.voiceover` 改为 `"off"`（旧 bool `false` 仍兼容）。
10. **Ops 只读词表冒烟（C5）**：`GET /api/v1/mixcut/voiceover-terms` 用
    `model_driver:config:read`（或 `mixcut:framework:read` / `mixcut:order:create`）
    任一权限账号返回 200，无权限账号 403；返回「错误形式 → 正确形式 → 备注」，
    歧义项备注含「待确认」；Ops 页在「任务中心标签维度」后只读展示、无编辑入口；
    词表不参与判重（不改判重结果/ASR prompt）。
11. **自动字幕冒烟**（ADR-0016 上线后执行，本节仅列清单、**未执行**）：`prepare`
    就绪 → 建一张 `subtitle.mode=auto` 的工单并提交 → 渲出后抽帧确认字幕；再删/改
    缓存键验证渲染失败文案。
12. **审片字幕编辑与通过后烧录冒烟**（ADR-0017 上线后执行，本节仅列清单、**未执行**）：
    升级迁移（`alembic head`）→ 小样本 auto 字幕工单：审片视频无字幕且显示文本 →
    改一句 → 通过 → 成片含修改后字幕且入库 → 验证「重试 / 重做 / 取消」路径。

## 7. 发布后冒烟（Phase1 §14 最小用例）

1. 素材库：多选加入、重复跳过、本地上传 mp4、改类别/标签、删除守卫；
2. 产品/目录：建产品、目录树、移动/复制、归档、删除守卫；
3. 框架：新建含「同一素材上限 + 成片上限 + 段级片段时长」；全局 90 时输入 120 被夹到 90；保存后表单不被清空；再次套用（片段时长保留）；
4. 建单：用框架（选产品→选卡→条数→预估→提交）、自定义、`?reuse=` 复用；出几条 > 可出条数时按钮禁用并显示「当前范围最多可出 N 条，少于要出的 M 条」；切换 Tab 不丢输入；片段时长留空=整条原片，填 3.5 后预估/建单 body 带 `clipDurationSec`（picks 另有 `startSec`，无缓存时 0）；
5. 渲染：提交后进度/轮询；失败重试；取消释放临时文件；
5b. 组合去重与视觉六档（ADR-0014）：同一小池建单出现重复 assetId 集合时返回 409 且提示含「组合」；同一成片内同素材同区间被挡、不同入点可过；同一素材次数输入 0 时提示「不限」、填 2 后提示 2 次；视觉档位从无切到最弱/最强，预估时长随之略变，旧订单 `visual=true` 打开显示最强；
6. 审片：逐条通过/驳回（原因必填）/重做/废弃；一键通过；入库后在素材库看到「混剪成片」；
7. 任务中心：筛选/只看我的/分页；详情编辑/提交/取消/重试/同款再下单；草稿卡片不再显示「生成中」统计；
8. 权限：见第 3 节的两个受限账号用例。

**上线前应补测的边界**（E2E 未覆盖，不代表不可用）：失败 cut 重试、生成中取消、文件夹增删移、驳回「废弃这条」、非管理员审片人。

已知非阻塞残留：无（768 成片上限行、390 summary、入口区高度、同名「管理框架」按钮均已在打磨批修复；像素复核由独立验收员执行）。

**取消竞态冒烟（ADR-0007）**：提交 1 cut 的工单 → 在「生成中」点取消 → 等后台完成 → 订单仍为已废弃、没有待审、没有新的临时文件；再正常提交一单确认能到待审（未误伤正常渲染）。取消晚到（渲染已完成）应返回 409，状态与成片不变。

## 8. 回滚

- **后端与前端同批回退**：新前端遇旧后端会降级（不夹上界），但契约与代码必须成对回滚，否则 `export-openapi --check` 红；
- 来源回填不可逆：回滚数据库只能用发布前备份恢复，不要反向改 `origin`；
- 应用回滚不回滚迁移时，保留新库结构、只回应用（与 `docs/OPS.md` §10.6 口径一致）；
- 回滚前先停 worker，避免回滚窗口内继续写入渲染/入库记录。

## 9. 发布记录（执行时填写）

| 项 | 值 |
|---|---|
| 发布日期/执行人 | |
| 发布 commit | |
| `alembic current`（升级前） | |
| `alembic heads` | |
| 回填预览 count / 批准人 | |
| 分类模型 id / prompt 版本 / 预算 | |
| `doctor --strict` 结果 | |
| 冒烟结果与截图路径 | |
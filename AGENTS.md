# AGENTS.md

雨范 AI 短视频工作台：AI 短视频生产（任务编排、素材/分镜/模板/混剪、模型目录与账号权限）。后端 `api/`（公共核心）+ `apps/workbench/api`、`apps/creative/api`；前端 `studio/`（共享基座）+ `apps/workbench/studio`、`apps/creative/studio`。写代码前先查 `docs/CODE_STYLE.md` 与 `docs/modules.yaml`，优先复用，禁止手改生成物。

## 本地验证
- 后端（`cd api`）：`.\.venv\Scripts\ruff.exe check src tests migrations`；`.\.venv\Scripts\python.exe -m mypy --platform win32 src`；`.\.venv\Scripts\python.exe -m pytest -q -n auto`（按改动范围选择）
- 契约（`cd api`）：`.\.venv\Scripts\app.exe export-openapi`；根目录 `npm run gen:routes`、`npm run gen:mock-coverage`
- 前端：对应 workspace 跑 `npm run typecheck` / `lint` / `test` / `build`；全量 `npm run verify`
- 文档守卫：`cd api` → `.\.venv\Scripts\python.exe ..\scripts\check_agents.py`（AGENTS ≤21 行、模块地图、ADR 索引）

## 文档路标
- 规范与约束（代码复用、Design system、代理技能）：`docs/CODE_STYLE.md`；设计：`DESIGN.md`、`studio/DESIGN.md`
- 公共能力在哪、怎么复用：`docs/modules.yaml`；术语表：`CONTEXT.md`
- 关键设计决策：`docs/adr/README.md`（模板 `docs/adr/TEMPLATE.md`；触发清单见 `docs/CODE_STYLE.md` §7.5，关键设计必须写 ADR）
- 架构与扩展：`docs/ARCHITECTURE.md`、`api/docs/EXTENDING.md`、`docs/FRONTEND_EXTENSION.md`
- Issue / 分诊 / 领域流程：`docs/agents/issue-tracker.md`、`docs/agents/triage-labels.md`、`docs/agents/domain.md`
- 提交前自检：`docs/REVIEW_CHECKLIST.md`；mock 覆盖：`docs/MOCK_COVERAGE.md`

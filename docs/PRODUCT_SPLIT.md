# 产品拆分：AI 工作台 / 混剪 + 创意拆解

同一仓库、两个独立产品项目，公共底层只维护一份。

## 目录

| 目录 | 归属 | 说明 |
| --- | --- | --- |
| `api/src/{api,core,db,infra,generation}` | 公共底层 | 后端框架（装配、鉴权依赖、DB、对象存储、队列、生成流水线） |
| `api/src/modules/{identity,library,llm_config,model_driver,usage,health}` | 公共模块 | 两个产品共用（账号权限、素材库、LLM 配置、模型驱动、用量、健康检查） |
| `api/migrations`、`api/tests` | 公共底层 | 迁移链与共享测试（全量测试同时加载两个产品） |
| `studio/src` | 公共前端 | 壳（`app/`）、`shared/`、`widgets/`、`styles`、共享 `entities/` 与 `features/`、公共 `modules/{auth,ops}` |
| `apps/workbench/api` | AI 工作台（云端） | 产品后端包：catalog / export / image / storyboard / task / template_pack |
| `apps/workbench/studio` | AI 工作台（云端） | 产品前端：独立 index.html / vite / vitest / tsconfig / registry，pages / features / entities / modules |
| `apps/creative/api` | 混剪 + 拆解（本地） | 产品后端包：mixcut / teardown |
| `apps/creative/studio` | 混剪 + 拆解（本地） | 产品前端：独立入口与源码（混剪、创意拆解、调试面板、口播词表） |

## 模块加载与产品隔离

- 后端 `modules` 是命名空间包：公共模块在 `api/src/modules`，产品模块在 `apps/<product>/api/src/modules`；两个产品后端各自有 `pyproject.toml`，可单独 `pip install -e`。
- `APP_PRODUCTS`（`api/.env`）：`workbench` = 只加载 AI 工作台模块；`creative` = 只加载混剪+拆解模块；留空 = 全量（开发/全量测试）。
- `apps/<product>/studio` 的 `@` 指向公共 `studio/src`，`@app` 指向产品自己的 `src`；`registry.ts` 只装配本应用模块 + 公共 auth/ops。
- 运维配置（model_driver）里的混剪/拆解专属字段按已加载产品过滤；拆解的内置角色默认权限由 teardown 模块注册（`core.permissions.register_role_permissions`）。

## 常用命令（仓库根，先 `npm ci`）

```bash
npm run dev             # 工作台前端 → http://127.0.0.1:5173（/api 代理到 8080）
npm run dev:creative    # 混剪+拆解前端 → http://127.0.0.1:5174
npm run build:workbench # 工作台产物 → apps/workbench/studio/dist
npm run build:creative  # 创意产物 → apps/creative/studio/dist
npm run test:shared / test:workbench / test:creative
npm run gen:routes      # 生成 docs/ROUTES.md 与 docs/ROUTES_CREATIVE.md
npm run gen:mock-coverage
```

## 后端运行

```bash
cd api
# 公共依赖 + 产品模块（两个都装或只装对应产品）
.venv/Scripts/python.exe -m pip install --no-deps -e ../apps/workbench/api -e ../apps/creative/api

# 云上（AI 工作台）
APP_PRODUCTS=workbench WEB_DIST_DIR=apps/workbench/studio/dist .venv/Scripts/python.exe -m cli serve --host 0.0.0.0 --port 8080

# 本地（混剪 + 拆解，继续用本机 PostgreSQL / MinIO，.env 里设 APP_PRODUCTS=creative）
.venv/Scripts/python.exe -m cli serve --host 127.0.0.1 --port 8080
```

## 云端部署范围（只含工作台）

打包：`git archive HEAD api apps/workbench studio package.json package-lock.json`（不含 `apps/creative`）。

ECS 上：`/opt/yufan/app/api/.env` 设 `APP_PRODUCTS=workbench`、`WEB_DIST_DIR=apps/workbench/studio/dist`；venv 安装 `apps/workbench/api` 可编辑包；根目录 `npm ci && npm run build:workbench`；重启 `yufan-api`。

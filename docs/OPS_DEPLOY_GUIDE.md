# 运维与部署指南（拆分后）

> 适用代码版本：`44c457c4`（产品拆分 + 云端只保留 AI 工作台）。
> 一句话架构：**同一个仓库，公共底层共享；`apps/workbench` 部署到云上，`apps/creative` 跑在本地。**

## 0. 先看这张表：什么在哪里

| 东西 | 位置 | 说明 |
| --- | --- | --- |
| 云服务器（ECS） | `8.148.228.101`，代码在 `/opt/yufan/app` | 只跑 **AI 工作台** |
| 云上后端服务 | systemd：`yufan-api` | FastAPI，端口 8080，`.env`：`/opt/yufan/app/api/.env` |
| 云上 LibTV 浏览器 | systemd：`yufan-chrome-9411`、`yufan-chrome-9412` | Chrome CDP 端口 9411 / 9412，profile 在 `api/var/libtv-chrome-profile*` |
| 云上数据库 | 阿里云 RDS PostgreSQL 18（连接串在 `api/.env` 的 `DB_URL`） | 清理后 45 张表（工作台 + 公共表） |
| 云上对象存储 | OSS 两个桶：`yufan-material`（素材）、`yufan-archive`（归档） | 连接配置在 `api/.env` 的 `S3_*` |
| 云上前端产物 | `/opt/yufan/app/apps/workbench/studio/dist` | 由后端同源托管，入口是 8080 |
| 本地创意项目 | 本仓库 `apps/creative/`（混剪 + 创意拆解） | 连本机/局域网现有的 PostgreSQL 和 MinIO |
| 本地工作台源码 | `apps/workbench/`（和云端同一份） | 一般不用在本地单独跑它也能跑 |
| 公共前端底层 | `studio/src/` | 壳、shared、公共 entities/features、auth/ops |
| 公共后端底层 | `api/src/`（+ `api/migrations`、`api/tests`） | 框架 + identity/library/llm_config/model_driver/usage/health |

云端 `/opt/yufan/app/` 里**没有** `apps/creative` 目录；旧版本代码备份在服务器 `/tmp/yufan_old_code_backup_split/`（确认不用后可删）。

---

## 1. 云端运维（AI 工作台）

SSH 登录（在本地 PowerShell 里）：

```powershell
ssh -i "$env:USERPROFILE\.ssh\yufan_ecs.pem" root@8.148.228.101
```

### 1.1 日常检查（只用这三条）

```bash
# 服务是否在跑
systemctl is-active yufan-api yufan-chrome-9411 yufan-chrome-9412

# 后端健康检查（200 正常）
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8080/api/v1/health

# 看当前加载了哪些业务模块（应只有工作台的 12 个，没有 mixcut/teardown）
journalctl -u yufan-api --since '5 min ago' --no-pager | grep '扩展点就绪' | tail -1
```

正常的模块清单应该是：
`catalog, export, health, identity, image, library, llm_config, model_driver, storyboard, task, template_pack, usage`。

### 1.2 重启 / 看日志

```bash
systemctl restart yufan-api          # 重启后端（前端静态文件也由它托管）
systemctl restart yufan-chrome-9411  # 重启 LibTV 浏览器 1
systemctl restart yufan-chrome-9412  # 重启 LibTV 浏览器 2

journalctl -u yufan-api -f           # 实时日志（Ctrl+C 退出）
journalctl -u yufan-api --since '1 hour ago' --no-pager | tail -100
```

### 1.3 关键配置（`/opt/yufan/app/api/.env`，权限 600，不要外传）

只列拆分相关和容易改错的键：

```ini
APP_ENV=prod
APP_PRODUCTS=workbench                    # 关键：只加载工作台模块
WEB_DIST_DIR=apps/workbench/studio/dist  # 关键：前端产物路径
NODE_BINARY=/usr/local/lib/nodejs/node-v22.14.0-linux-x64/bin/node  # LibTV 用 Node 22（系统默认 node 仍是 20）
```

- 改完 `.env` 必须 `systemctl restart yufan-api` 才生效。
- 改配置前先备份：`cp /opt/yufan/app/api/.env /root/yufan.env.bak.$(date +%F-%H%M)`。
- 运维页（`/ops`）里能改的运行时配置存在数据库里（模型密钥、飞书/LibTV 开关、素材白名单等），改完不用重启，秒级生效。
- Token、API Key、飞书密钥、JWT_SECRET 等**只在服务器 `.env` 或运维页填**，不要写进代码、聊天或文档。

### 1.4 部署新版本（本地改代码 → 上云）

**第 1 步：本地验证 + 提交**

```powershell
# 仓库根目录
npm run verify                     # 前端 typecheck/lint/3 套测试/构建（需先 npm ci）
cd api
.venv\Scripts\python.exe -m pytest -q -n auto    # 后端全量（或按改动范围 select_tests）
.venv\Scripts\python.exe -m ruff check src tests migrations ../apps/workbench/api/src ../apps/creative/api/src
cd ..
git add -A
git commit -m "说明这次改了什么"
```

**第 2 步：只打包工作台需要的目录**（注意不含 `apps/creative`、不含 `.env`、不含 `api/var`）：

```powershell
git archive --format=tar.gz -o "$env:TEMP\yufan_wb.tar.gz" HEAD api apps/workbench studio package.json package-lock.json
scp -i "$env:USERPROFILE\.ssh\yufan_ecs.pem" "$env:TEMP\yufan_wb.tar.gz" root@8.148.228.101:/tmp/
```

**第 3 步：ECS 上解压并重启**（`.env` 和 `api/var` 不在压缩包里，不会被覆盖）：

```bash
# 首次部署/大结构变化时，先备份旧源码（不要动 api/.env 和 api/var）
mkdir -p /tmp/yufan_backup_$(date +%F)
mv /opt/yufan/app/api/src /tmp/yufan_backup_$(date +%F)/api_src
mv /opt/yufan/app/studio /tmp/yufan_backup_$(date +%F)/studio

tar -xzf /tmp/yufan_wb.tar.gz -C /opt/yufan/app

# 前端依赖与构建（仅前端有改动时需要；第一次部署新结构必须做一次）
cd /opt/yufan/app
npm ci --no-audit --no-fund
npm run build:workbench

# 重启后端
systemctl restart yufan-api
```

**第 4 步：验证**

```bash
systemctl is-active yufan-api
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8080/api/v1/health   # 应为 200
journalctl -u yufan-api --since '1 min ago' --no-pager | grep '扩展点就绪' | tail -1
ls /opt/yufan/app/apps/workbench/studio/dist/index.html
```

> 说明：产品模块变化（新增文件）后需要确保 ECS venv 里装了工作台产品包：`cd /opt/yufan/app/api && .venv/bin/pip install --no-deps -e ../apps/workbench/api`。纯改代码/页面时不需要重装（editable 安装）。

**只改了后端代码**：不需要 `npm ci / build`，`tar -xzf` 后直接 `systemctl restart yufan-api`。
**只改了前端页面**：`tar -xzf` 后 `cd /opt/yufan/app && npm run build:workbench && systemctl restart yufan-api`（或不用重启，重启最稳）。

### 1.5 回滚

- **代码回滚**：本地 `git checkout` 到上一个可用提交后重新打包部署；ECS 上旧源码在 `/tmp/yufan_backup_日期/`。
- **数据库回滚**：清理前的创意数据备份在：
  - ECS：`/opt/yufan/app/api/var/backups/creative_cleanup_20261221/`
  - 本地：`var/backups/creative_cleanup_20261221/`
  平时数据库备份用项目自带命令（在 `api` 目录）：`.venv/bin/python -m cli backup --out var/backups`（SQLite/PostgreSQL 均可）。
- **前端回滚**：`apps/workbench/studio/dist` 重新 `npm run build:workbench` 即可，静态文件带 hash。

### 1.6 数据库与存储检查

```bash
cd /opt/yufan/app/api
# 迁移状态自检（应输出 No new upgrade operations detected）
APP_PRODUCTS=workbench .venv/bin/alembic check

# 确认当前库只剩工作台/公共表（45 张）
# 用 psql 连接串在 .env 的 DB_URL 里；具体命令见第 4 节“验收记录”
```

- OSS：`yufan-material` 下 `library/`、`videos/`、`images/` 等为工作台/素材库使用；`mixcut/`、`teardown/` 前缀已删除。`yufan-archive` 未动。
- 对象存储服务端走内网 endpoint，浏览器访问走公网 `S3_PUBLIC_ENDPOINT`（见 `api/.env`）。
- **不要**随意改 `S3_CONDITIONAL_WRITE=oss-forbid-overwrite`、`S3_SIGNATURE_VERSION=s3`、`S3_ADDRESSING_STYLE=virtual`，这是阿里云 OSS 兼容实测出来的组合。

### 1.7 LibTV 浏览器 / 飞书通知

- 两个浏览器：`9411`（已登录，约 2028-01-25 到期）和 `9412`（**目前未登录**，需要时在运维页/飞书流程扫码或短信登录）。
- 提交任务需要该浏览器里**打开一个画布页**（`/canvas?...projectId=...`），否则报“读不到当前画布”。自动登录成功后会自动点开一个画布页（已登录但没画布时，开启自动登录的周期检查也会补开）；飞书通知会写“已自动打开画布”，如果失败会提示手动打开。
- 运维页 `/ops` →「浏览器登录」里控制自动登录开关（默认关闭，避免每 5 分钟发飞书）、登录方式（二维码 / 手机号+验证码，互斥选择）、手机号；「飞书通知」里填 app_id / app_secret / 接收方。
- 浏览器挂了：`systemctl restart yufan-chrome-9411`（或 9412）。不要改 `NODE_BINARY` 回 Node 20。

### 1.8 `/tmp` 里的旧东西（可清理）

- `/tmp/yufan_old_code_backup_split/`：拆分前的旧源码备份（含创意后端/前端旧路径）。
- `/tmp/yufan_workbench_split.tar.gz` 及以前部署的 `/tmp/yufan_code*.tar.gz`：旧部署归档。
确认线上稳定后可删；正式源码在 GitHub。

---

## 2. 本地运维（混剪 + 创意拆解）

本地这套**继续用现有的 PostgreSQL 和 MinIO**，本次没有改本地数据。

### 2.1 一次性准备

1. 仓库根目录安装前端依赖并构建过公共依赖：

```powershell
cd C:\Users\PC\WorkBuddy\2026-11-05-10-17-01
npm ci
```

2. 确认 `api/.venv` 装了公共包 + 创意产品包（本机已装过；换机器/重建 venv 时执行）：

```powershell
cd api
.venv\Scripts\python.exe -m pip install --no-deps -e ../apps/creative/api
```

3. 在 `api/.env` 里加一行（如果只想跑混剪+拆解）：

```ini
APP_PRODUCTS=creative
```

> 不写这行会同时加载工作台+创意两套模块（开发时也能用，但没有隔离）；云上没有创意模块，所以设 `workbench`。

### 2.2 启动（两个窗口）

**窗口 1：后端**（在 `api` 目录，读取 `api/.env` 里的本地 PostgreSQL/MinIO 配置）：

```powershell
cd C:\Users\PC\WorkBuddy\2026-11-05-10-17-01\api
.venv\Scripts\python.exe -m cli serve --host 127.0.0.1 --port 8080
```

**窗口 2：混剪+拆解前端**（仓库根目录）：

```powershell
npm run dev:creative      # http://127.0.0.1:5174 ，/api 代理到 studio/.env.development 里的 VITE_API_PROXY_TARGET（默认 http://127.0.0.1:8080）
```

想跑 AI 工作台前端（本地同源码）用 `npm run dev`（5174 被占用时 Vite 会自动换端口，注意看终端输出）。

### 2.3 本地检查

```powershell
# 只验证拆出来的创意前端（68 个测试文件 / 675 用例）
cd apps\creative\studio
..\..\..\node_modules\.bin\vitest.cmd run

# 后端（可选范围；全量也可以）
cd ..\..\..\api
.venv\Scripts\python.exe -m pytest -q tests/test_mixcut_assets.py tests/test_mixcut_review_fixes.py
```

### 2.4 本地数据备份

- 本地 PostgreSQL/MinIO 继续沿用原地址和 `api/.env` 中的配置，本仓库代码不负责迁云。
- 改数据前先备份：后端 `api` 目录运行 `.venv\Scripts\python.exe -m cli backup --out var\backups`；MinIO 侧用 rclone/控制台自行备份桶。
- 云上已删除的创意 OSS 对象（`mixcut/` 37 个、`teardown/` 188 个）在本地旧 MinIO 同前缀仍有（数量与总大小一致），别误删。

---

## 3. 开发改代码去哪里

| 要做的事 | 改哪里 |
| --- | --- |
| 改工作台后端模块 | `apps/workbench/api/src/modules/<模块>/` |
| 改混剪/拆解后端模块 | `apps/creative/api/src/modules/{mixcut,teardown}/` |
| 改公共后端（鉴权、DB、存储、队列、公共模块） | `api/src/` |
| 改工作台前端页面/组件 | `apps/workbench/studio/src/`（`@app/...` 引用自己） |
| 改创意前端页面/组件 | `apps/creative/studio/src/` |
| 改公共前端（壳、shared、公共 entities/features） | `studio/src/`（产品里用 `@/...` 引用） |
| 新增页面 | 在产品应用 `src/modules/<id>/module.ts` 声明路由；公共 auth/ops 已在各自 registry 装配 |
| 改数据库迁移 | `api/migrations/`（目前仍是两产品共用一条迁移链，新增迁移时注意别误改历史版本） |

常用脚本（仓库根）：

```powershell
npm run verify            # 前端全部质量门禁
npm run build:workbench   # 构建工作台 → apps/workbench/studio/dist
npm run build:creative    # 构建创意 → apps/creative/studio/dist
npm run test:shared / test:workbench / test:creative
npm run gen:routes        # 重新生成 docs/ROUTES.md 和 docs/ROUTES_CREATIVE.md
```

---

## 4. 验收记录（2026-12-21）

- 后端全量：`4075 passed, 19 skipped`；ruff / mypy（公共 + 两个产品）通过。
- 前端：`npm run verify` 通过（typecheck、lint、公共/工作台/创意三套测试、两个产品构建）。
- 云端：`yufan-api` active，`/api/v1/health` 200，`/` 200，加载 12 个模块（无 mixcut/teardown），`apps/` 只有 `workbench`，`favicon.svg` 存在；`yufan-chrome-9411/9412` active。
- 云端 RDS：已备份并 DROP 30 张 `mixcut_*`/`teardown_*` 表；清理创意配置键与 1 条死信任务；剩 45 张表；`APP_PRODUCTS=workbench alembic check` 输出 `No new upgrade operations detected`。
- 云端 OSS：已删除 `yufan-material/mixcut/`（37 个）和 `yufan-material/teardown/`（188 个）；存活 RDS 表所有文本/JSON 列扫描无任何 `mixcut/`、`teardown/` 前缀引用。
- 有意保留：素材库中 49 条 `origin='mixcut'` 成片（其 `storage_key`/`cover_key` 在 `library/` 前缀下，未删）及其对应 OSS 文件，是否清理待确认。
- 备份：ECS `/opt/yufan/app/api/var/backups/creative_cleanup_20261221/` 与本地 `var/backups/creative_cleanup_20261221/`（30 张表 dump + 配置 CSV）；OSS 删除对象 key 清单 `var/backups/oss_creative_keys_20261221.txt`。

## 5. 已知限制 / 注意事项

- **本地创意后端还没做真实启动联调**（目前通过单测、构建、单产品装配验证）；首次按 2.2 启动后如有问题按报错排查。
- 迁移链仍是单一的：现有云库已清理且 `alembic check` 正常，但**空库执行 `alembic upgrade head` 仍会建出那 30 张创意表**；全新部署需要后续做迁移拆分/基线。
- 公共测试（`api/tests`）和生成契约（`studio/src/shared/api/schema.ts`、`permissions.ts`）仍是两产品共用/超集；运行时不互相加载，但代码层面未完全零交集。
- 云端 `api/tests` 里仍有创意测试文件、`api/migrations` 里有创意历史迁移，它们不参与工作台启动。
- CI 已按拆分更新（产品包安装、ruff/mypy 路径、根工作区前端步骤），但尚未在 GitHub Actions 实际跑过；本地等价检查通过。
- 代码已推送到 GitHub `main`（`44c457c4`）。

# 在 Windows 新机器手动部署「混剪 + 创意拆解」

> 目标：在一台 Windows 机器上跑创意项目（后端 8080 + 前端同端口），数据和文件用本机/局域网的 PostgreSQL 和 MinIO。不需要装云上那套东西，也不需要装 AI 工作台。
> 适用仓库：`yufan-ai-studio` 的拆分后版本（`apps/creative` 已存在）。

## 0. 机器准备

- Git、Python 3.11+（推荐 3.12/3.13）、Node.js 20（构建前端用）
- PostgreSQL（已有或新装，建一个空库即可）
- MinIO（如果沿用旧生产机，直接填旧 MinIO 地址和 AK/SK 即可）
- 可选：
  - 口播去重 / 拆解口播转写：需要可选依赖 `.[asr]` 和 faster-whisper 模型目录（`ASR_MODEL_ROOT`）；不装的话相关功能不可用，其余功能正常。
  - 有米云采集：需要额外开一个带 CDP 的 Chrome（`YOUMI_CDP_URL`），只用上传/拆解/混剪可以不配。
- ffmpeg **不用单独装**：已随 Python 依赖 `imageio-ffmpeg` 安装；混剪字幕用 Windows 自带的 `Microsoft YaHei` 字体。
- 如果用 GitHub 拉代码：`git clone https://github.com/gaishipolo/yufan-ai-studio.git D:\yufan-ai-studio`，进入 `main` 分支。

## 1. 后端依赖

在仓库根目录：

```powershell
cd D:\yufan-ai-studio\api
python -m venv .venv
.venv\Scripts\python.exe -m pip install -U pip
# 公共依赖 + PostgreSQL 驱动
.venv\Scripts\python.exe -m pip install -e ".[postgres]"
# 迁移工具（生产依赖里没带，单独装；装了 dev 可跳过）
.venv\Scripts\python.exe -m pip install alembic
# 创意产品包（让 modules.mixcut / modules.teardown 可用）
.venv\Scripts\python.exe -m pip install --no-deps -e ..\apps\creative\api
# 可选：口播去重 / 口播转写
# .venv\Scripts\python.exe -m pip install -e ".[asr]"
```

> 不要只装 `apps/creative/api`：它是模块包，框架和公共依赖都在 `api/` 这个包里。

## 2. 构建前端

```powershell
cd D:\yufan-ai-studio
npm.cmd ci                 # 用 npm.cmd，避免 PowerShell 的 npm.ps1 拦截
npm.cmd run build:creative # 产物：apps\creative\studio\dist
```

前端接口前缀用默认的 `/api/v1`（同源托管）。产物不进版本库，每台机器要自己 build 一次。

## 3. 配置 `api\.env`

从 `api\.env.production.example` 复制成 `api\.env`，按下表改；**如果是从旧生产机迁移数据，建议直接拿旧的 `api\.env` 改名，改下面几行即可**（尤其 `CONFIG_SECRET_KEY` 不能换，换了库里加密的大模型密钥解不开）。

```ini
APP_ENV=prod
DEBUG=false
ALLOW_ANONYMOUS=false

# ===== 拆分关键项 =====
APP_PRODUCTS=creative
WEB_DIST_DIR=apps/creative/studio/dist

# ===== 访问地址 =====
CORS_ORIGINS=http://<这台机器的局域网IP>:8080
# 如果有 nginx 反代再填 TRUSTED_PROXIES；直接 8080 访问可留空

# ===== 数据库 =====
DB_URL=postgresql+asyncpg://用户:密码@127.0.0.1:5432/库名
# 密码里的 @ + : / 等特殊字符要做 URL 编码

# ===== 安全（必填，不能是样例值）=====
JWT_SECRET=<随机 32 字节 hex>
CONFIG_SECRET_KEY=<base64 的 32 字节主密钥；沿用旧库时必须用旧值>

# ===== 队列与后台任务（混剪渲染、拆解分析靠它）=====
QUEUE_DRIVER=db
WORKER_ENABLED=true
SCHEDULER_ENABLED=true

# ===== 存储：MinIO（推荐沿用旧机）=====
STORAGE_DRIVER=s3
ARCHIVE_DRIVER=s3
S3_ENDPOINT=http://<minio地址>:9000
S3_BUCKET=<素材桶名>
S3_ARCHIVE_BUCKET=<归档桶名>
S3_ACCESS_KEY=<key>
S3_SECRET_KEY=<secret>
S3_REGION=us-east-1
S3_USE_SSL=false
S3_ADDRESSING_STYLE=path
S3_SIGNATURE_VERSION=s3v4
S3_BUCKET_MODE=separate
# 只用本机磁盘、不想接 MinIO 时改成：
# STORAGE_DRIVER=local
# ARCHIVE_DRIVER=local

# ===== 生产必填白名单（不填启动会直接报错）=====
IMAGE_ASSET_ALLOWED_HOSTS=cos-platform-outputs.agnes-ai.cn,libtv-res.liblib.art,*.aitohumanize.com
LIBRARY_INGEST_ALLOWED_HOSTS=cos-platform-outputs.agnes-ai.cn,libtv-res.liblib.art,*.aitohumanize.com
```

生成密钥（在 `api` 目录）：

```powershell
.venv\Scripts\python.exe -c "import secrets; print(secrets.token_hex(32))"   # 填 JWT_SECRET
.venv\Scripts\python.exe -m cli config gen-key                             # 填 CONFIG_SECRET_KEY
```

## 4. 建库、迁表、建管理员

```powershell
# 在 PostgreSQL 里先建空库（库名与 DB_URL 一致），例如：
#   CREATE DATABASE yufan_creative;

cd D:\yufan-ai-studio\api
.venv\Scripts\python.exe -m alembic upgrade head

# 首次建超管（之后改密走界面）
.venv\Scripts\python.exe -m cli create-admin --username admin --password "<强口令>"

# 部署自检（失败项看清楚再启动）
.venv\Scripts\python.exe -m cli doctor --strict
```

说明：
- 如果是**恢复旧库**而不是全新空库，跳过 `alembic upgrade head`，直接还原旧 PostgreSQL 备份（用相同库名/用户，或改 DB_URL），且 `CONFIG_SECRET_KEY` 必须沿用旧值。
- 现有迁移链是工作台+创意共用的历史链：空库 `alembic upgrade head` 会顺带建出工作台的表，这是已知现状，不影响创意运行。
- 生产不要执行 `app seed --reset`（那是开发演示数据）。
- 拆解要调大模型时：创意前端没有独立的「LLM 配置」页面（该页在工作台前端）；可以在恢复旧库时一并带过来旧的 LLM 配置，或登录后调 `/api/v1/llm-config/...` 接口配置（大模型密钥保存在数据库 `runtime_settings`，由 `CONFIG_SECRET_KEY` 加密）。

## 5. 启动

```powershell
cd D:\yufan-ai-studio\api
.venv\Scripts\python.exe -m cli serve --host 0.0.0.0 --port 8080
```

- `--host 0.0.0.0` 才能被局域网访问；只想本机访问用 `127.0.0.1`。
- 放行防火墙（只对局域网）：

```powershell
New-NetFirewallRule -DisplayName "Yufan Creative 8080" -Direction Inbound -Protocol TCP -LocalPort 8080 -RemoteAddress LocalSubnet -Action Allow
```

- 长期运行：建「计划任务」开机/登录时执行上面的命令（工作目录 `D:\yufan-ai-studio\api`），或做成 Windows 服务（如 nssm）。仓库自带的 `api\start-backend.cmd` 默认端口写的是 5173，用之前要改成 8080。
- 单进程同时跑 API + worker + 调度器（`WORKER_ENABLED=true`、`SCHEDULER_ENABLED=true`）；不要同时起两个后端指同一个库和 var 目录。

## 6. 验收

1. `http://127.0.0.1:8080/api/v1/health` → 200
2. 浏览器打开 `http://<本机IP>:8080` → 登录页；用 admin 登录
3. 能进「镜头库 / 创建工单 / 任务中心 / 审片 / 创意库 / 拆片对比」等混剪+拆解页面（顶部产品切换只有混剪、创意拆解）
4. 新建一条混剪工单 → 任务中心出现渲染任务 → 能出片（验证 worker + ffmpeg + 存储）
5. 创意库上传一条短视频 → 触发拆解 → 出报告（验证 teardown worker）
6. 后台日志看模块清单：
   `catalog 等 workbench 模块不应出现`，应看到 `mixcut, teardown, health, identity, library, llm_config, model_driver, usage`。

## 7. 常见问题

| 现象 | 排查 |
| --- | --- |
| 启动报“生成环境驱动配置缺失” | 检查 `IMAGE_ASSET_ALLOWED_HOSTS` / `LIBRARY_INGEST_ALLOWED_HOSTS` 已填 |
| 启动报 “QUEUE_DRIVER=memory 不允许” | `.env` 改 `QUEUE_DRIVER=db` |
| 页面打不开/只有 JSON | `APP_PRODUCTS=creative`、`WEB_DIST_DIR=apps/creative/studio/dist` 是否设置，且已 `npm.cmd run build:creative` |
| 混剪渲染失败 | 看任务详情错误；ffmpeg 自带无需另装；检查 worker 是否启动（`WORKER_ENABLED=true` 且只起了一个后端） |
| 上传素材/成品无法预览 | 检查 `STORAGE_DRIVER`/`S3_*` 或本地存储目录；MinIO 用 path 寻址 + `S3_SIGNATURE_VERSION=s3v4` |
| 列表能看但登录 401/续期失败 | `JWT_SECRET` 是否为空/过短，重启是否带了同一份 `.env` |
| 拆解/口播去重不可用 | 是否装了 `.[asr]` 和 `ASR_MODEL_ROOT` 模型目录 |
| 要回滚配置 | 改 `.env` 前先复制一份 `api\.env.bak-日期` |

# 阿里云 ECS + OSS + RDS 迁移部署方案

> 2026-12-19 核实整理。目标环境：ECS（Ubuntu 24.04，4C16G，200G 单盘，广州）+ RDS PostgreSQL 18.0 + OSS（oss-cn-guangzhou）。
>
> **2026-12-19 晚更新**：第一阶段**临时用 IP 访问**（http://8.148.228.101:8080，不走域名/证书/备案），域名后续再解决；旧生产 PG 已恢复到 RDS；后改为 **MinIO 也一并迁移**：已用 rclone 按原 key 复制到 OSS（归档桶 yufan-archive 完成并核对一致；素材桶 yufan-dev → yufan-material 进行中）；OSS 兼容代码改动已在本地完成并通过受影响测试。

## 1. 现状与目标（已核实）

| 项 | 旧生产 | 新环境 |
|---|---|---|
| 主机 | Windows 生产机（局域网 192.168.77.64） | ECS 8.148.228.101，Ubuntu 24.04.5，4 vCPU / 16GB / 200G 系统盘（可用 185G，无独立数据盘） |
| 数据库 | PostgreSQL 16.15，库 yufan_studio，大小 52MB | RDS PostgreSQL 18.0，内网 pgm-7xv3sfn10g1d34t0.pg.cn-guangzhou.rds.aliyuncs.com:5432，库 yufan_aistudio，账号 yufan |
| 对象存储 | MinIO http://192.168.77.64:9000，桶 yufan-dev（9471 对象 / 46.9GB）、yufan-archive（1531 对象 / 0.9GB） | OSS oss-cn-guangzhou，桶 yufan-material、yufan-archive（均已创建，head_bucket 通过）；**不迁 MinIO 数据，两桶从空开始** |
| 访问地址 | — | 第一阶段 http://8.148.228.101:8080（IP 直连）；yufan.dpdns.org（Cloudflare）后续再接入 |
| 存储模式 | STORAGE_DRIVER=s3 + ARCHIVE_DRIVER=s3 + S3_BUCKET_MODE=separate | 沿用 separate，两个 OSS 桶 |

已实测可用：
- SSH 连接 root@8.148.228.101 正常（用复制到 C:\Users\PC\.ssh\yufan_ecs.pem 并收紧权限的私钥；原 E:\xx\ai\_yufan.pem 的 ACL 太宽会被 OpenSSH 拒绝）。
- ECS 内网可解析 RDS 域名（172.18.16.3）且 5432 端口通；OSS 内网 endpoint（s3.oss-cn-guangzhou-internal.aliyuncs.com）可解析。
- OSS 用 boto3 以 V2 签名 + virtual 寻址（signature_version='s3'，addressing_style='virtual'，endpoint https://s3.oss-cn-guangzhou.aliyuncs.com，region cn-guangzhou）可 head_bucket、列桶、生成预签名 GET URL；预签名 URL 用默认域名公网访问返回 404 NoSuchKey（签名被接受、域名可达，没遇到新账号默认域名限制）。
- 本机能连旧生产 PostgreSQL 5432 与 MinIO 9000；本机有 pg_dump/psql 17（可 dump 16.15 的旧库）。

- 新 S3Storage 在 OSS 实测：url_for 输出 https://yufan-material.s3.oss-cn-guangzhou.aliyuncs.com/...，带 ResponseContentDisposition 的预签名 GET 返回 404 NoSuchKey（签名被接受）。
- 域名 yufan.dpdns.org 当前公共 DNS 仍无 A 记录（阿里 / Google DNS 只返回 SOA）；第一阶段不依赖它，后续接入时再处理。

尚未就绪：
- ECS 上依赖未装（Node 20、Chrome、中文字体、PG18 客户端等）。
- 没有 TLS 证书（第一阶段 IP+HTTP 不需要，后续接域名时再签发）。

## 2. 部署前必须完成的代码改动（OSS 兼容）

工作量都在后端，涉及文件：`api/src/infra/blob.py`、`api/src/infra/storage/s3.py:213`、`api/src/infra/archive/s3.py:230`。

1. **boto3 连接参数可配置**（api/src/infra/blob.py）
   - 现在写死 signature_version="s3v4" + addressing_style="path"（给 MinIO 的）。
   - OSS 需 signature_version="s3"（V2）+ addressing_style="virtual"（OSS S3 兼容只支持虚拟主机风格，官方文档明确 boto3 的 V4 实现与 OSS 不兼容）。
   - 建议增加环境变量 S3_SIGNATURE_VERSION / S3_ADDRESSING_STYLE（或 S3_COMPAT 开关），MinIO 保持原值；写入 .env.example / .env.production.example。
2. **S3Storage.url_for()**（api/src/infra/storage/s3.py）现在拼 {endpoint}/{bucket}/{key}（path-style），OSS 下需虚拟主机风格 https://{bucket}.{host}/{key}（或按配置拼接）。
3. **条件写**（api/src/infra/archive/s3.py create() 用 IfNoneMatch="*"）
   - 官方 S3 兼容文档未列该条件头；第三方资料称 OSS 的 S3 接口对 If-None-Match: * 返回 400。上线前用测试桶跑 app doctor --strict（api/src/api/diagnostics.py:194-214 有 archive.cas 探针）。
   - 若探针判红，改为发 OSS 原生头 `x-oss-forbid-overwrite: true`（用 botocore 事件在请求发出前注入该请求头），并把 409 `FileAlreadyExists` 视为「已存在」。`If-None-Match: *` 是否可用以 `app doctor --strict` 的 `archive.cas` 探针实测为准。
4. **服务端与浏览器 endpoint 拆分**
   - ECS 同地域服务端可用内网 endpoint（s3.oss-cn-guangzhou-internal.aliyuncs.com）省流量费；但预签名 URL 必须用公网 endpoint（https://s3.oss-cn-guangzhou.aliyuncs.com），否则浏览器打不开。
   - 单 client 同一 endpoint 不够：需两个 endpoint 配置（S3_ENDPOINT 服务端用、S3_PUBLIC_ENDPOINT 预签名用），或统一用公网 endpoint（ECS↔OSS 走公网流量计费，简单但费钱）。建议先做双 endpoint 配置，字段可选，未配时回落 S3_ENDPOINT。
5. 对应的单测（fake client 断言签名/寻址、url_for 形态、条件写头与 409 处理），并更新 docs 或 .env 模板。

> 说明：现有预设的 MinIO 配置保持可用；OSS 参数只是新增/可配置，不破坏现有部署。
>
> **状态（2026-12-19）**：上述改动已在本地完成（`api/src/infra/blob.py`、`api/src/infra/storage/s3.py`、`api/src/infra/archive/s3.py`、`.env.example`、`.env.production.example` 及单测），受影响测试 194 passed / 12 skipped，ruff、mypy 通过；尚未提交、未推送。新增配置：`S3_SIGNATURE_VERSION`（s3v4|s3）、`S3_ADDRESSING_STYLE`（path|virtual）、`S3_PUBLIC_ENDPOINT`（对外 endpoint，留空回退 S3_ENDPOINT）、`S3_CONDITIONAL_WRITE`（if-none-match|oss-forbid-overwrite）。

## 3. ECS 环境准备（待执行）

安装清单（Ubuntu 24.04，apt + 官方源/国内镜像）：

- 基础：git、curl、unzip、build-essential（部分 Python 包可能需要）、python3.12-venv、python3-pip。
- Python 依赖（api/ 下 venv）：pip install -e ".[postgres]"；启用口播再装 ".[asr]"（faster-whisper、av、opencc）。
- Node 20：供 LibTV 桥接层 bridge.mjs 及前端构建使用（NODE_BINARY 指向该 node）。
- **PostgreSQL 18 客户端**：pg_dump / pg_restore 必须与 RDS 18 大版本匹配（Ubuntu 默认 apt 是 16，需要加 PGDG 源装 postgresql-client-18）；BACKUP_PG_BIN_DIR 指向 /usr/lib/postgresql/18/bin。
- nginx：TLS 终结与反代 127.0.0.1:8080。
- **Chrome/Chromium**：LibTV 两账号 + 有米云各需 CDP 浏览器（google-chrome 或 chromium）；安装系统依赖，headless 或 Xvfb 常驻（systemd）；profile 目录持久化；首次人工扫码登录。
- **中文字体**：当前机器没有任何 CJK 字体（连 fc-list 都没有）。安装 fonts-noto-cjk，并配 fontconfig 把字幕字体名 "Microsoft YaHei" 映射到 Noto Sans CJK（混剪 render_plan.py:45 写死 FontName=Microsoft YaHei）。
- Certbot/acme.sh（或直接用 Cloudflare 证书），按域名方案定。
- 目录：代码放 /opt/yufan/app，持久数据放 /opt/yufan/var（MEDIA_ARCHIVE_ROOT、TASK_RUNS_ROOT、BACKUP_DIR、S3_ARCHIVE_CACHE_DIR、ASR 模型、Chrome profile 等）；只有单块盘，给系统盘开自动快照。

## 4. api/.env 需要准备的键（值不在本文档）

引导键（保留在 .env）：
- APP_ENV=prod、DEBUG=false、WEB_DIST_DIR=studio/dist、CORS_ORIGINS=http://8.148.228.101:8080（第一阶段 IP 直连；同源访问，后端发页面）
- JWT_SECRET：生成新值（openssl rand -hex 32）；如要保留旧会话可沿用旧值（不必要）
- **CONFIG_SECRET_KEY：必须沿用旧生产值**——旧库 runtime_settings 里加密的 LLM key/运维配置靠它解密
- DB_URL=postgresql+asyncpg://yufan:<密码>@pgm-7xv3sfn10g1d34t0.pg.cn-guangzhou.rds.aliyuncs.com:5432/yufan_aistudio（**当前 RDS 未开启 SSL**，连接实测报 `server does not support SSL`，所以不带 `?ssl=require`；在 RDS 控制台开启 SSL 加密后再加回 `?ssl=require` 或更高校验级别）
- STORAGE_DRIVER=s3、ARCHIVE_DRIVER=s3、S3_BUCKET_MODE=separate、S3_BUCKET=yufan-material、S3_ARCHIVE_BUCKET=yufan-archive
- S3_ENDPOINT（服务端，建议内网 https://s3.oss-cn-guangzhou-internal.aliyuncs.com）、S3_PUBLIC_ENDPOINT（公网 https://s3.oss-cn-guangzhou.aliyuncs.com，新增配置）、S3_REGION=cn-guangzhou、S3_USE_SSL=true、S3_VERIFY=true、S3_SIGNATURE_VERSION=s3、S3_ADDRESSING_STYLE=virtual、S3_ACCESS_KEY/S3_SECRET_KEY（RAM 子账号）
- S3_CONDITIONAL_WRITE：先不配（默认 if-none-match）跑 app doctor --strict 看 archive.cas；若探针红改成 oss-forbid-overwrite
- TRUSTED_PROXIES：第一阶段留空（无 nginx，IP 直连）；第二阶段加 nginx 反代后设 127.0.0.1
- LLM_ALLOWED_HOSTS、IMAGE_ASSET_ALLOWED_HOSTS、LIBRARY_INGEST_ALLOWED_HOSTS：从旧生产 env 取对应值（prod 启动必填）
- METRICS_TOKEN：生成新值
- RATE_LIMIT_GLOBAL_PER_MIN：公网暴露建议开启（如 120）
- BACKUP_AUTO_ENABLED=true、BACKUP_DIR=/opt/yufan/var/backups、BACKUP_PG_BIN_DIR=/usr/lib/postgresql/18/bin
- QUEUE_DRIVER=db、LEADER_ELECTOR=local、WORKER_ENABLED=true
- NODE_BINARY=/usr/bin/node（或实际路径）
- ASR_*（若启用口播）、LIBTV_*（CDP 地址）、YOUMI_*（CDP 地址/浏览器路径）
- HF_HUB_OFFLINE=1（若启用 ASR）

旧 env 中已迁进 DB 的运维/LLM 配置不要再抄进新 .env（.env.example 注释有说明：已迁移键以数据库为准，留着反而误导）。

## 5. 访问方式（第一阶段：IP 直连；域名后续再解决）

**第一阶段方案（已决定）**：不配域名和证书，直接访问 `http://8.148.228.101:8080`。

- 后端直接监听 0.0.0.0:8080，页面与接口同源（WEB_DIST_DIR=studio/dist），不依赖 nginx、CORS、TRUSTED_PROXIES；安全组放行 TCP 8080。
- 不需要域名、TLS 证书、ICP 备案；客户端 IP 是真实对端，限流正常。
- 风险：HTTP 明文传输登录口令与 JWT。临时阶段尽量把安全组 8080 的来源限制到办公/常用 IP，并尽快切到域名 + HTTPS。
- 后续切域名时再改的地方：CORS_ORIGINS 改成 https://域名；上 nginx 做 443 反代并改回 127.0.0.1:8080；TRUSTED_PROXIES=127.0.0.1；其它配置无需动。

**域名接入时注意（保留）**：

1. **A 记录**：Cloudflare 里给 yufan.dpdns.org 加 A → 8.148.228.101，代理状态用 **DNS only（灰云）**：Cloudflare 免费/Pro 套餐单请求上限 100MB，本应用视频上传走后端 multipart（/library/assets/upload）会被截断；橙云也会让后端拿不到真实客户端 IP。
2. **备案**：dpdns.org 是免费域名，无法做中国大陆 ICP 备案；广州 ECS 的 80/443 对外提供网站需要备案域名。可选：换已备案域名（最合规）/ 非标端口（如 8443）绕过 80/443 / 换香港海外地域。
3. **TLS 证书**：用 acme.sh / certbot 的 DNS-01（Cloudflare API Token）签发 Let's Encrypt 证书，不依赖 80 端口；nginx 配 443/8443，自动续期。
4. **OSS**：已实测默认域名预签名公网可用；两桶保持私有、标准存储，配置 CORS（GET,HEAD，ExposeHeaders: Content-Length,Content-Range,ETag），不要配自动转归档/自动删除生命周期，只清未完成分片上传。

## 6. 数据迁移步骤（旧 → 新）

前置：约好停旧服务窗口；确认旧机写入已停（旧前端还能访问时先停任务提交）。

### 6.1 PostgreSQL（16.15 → RDS 18.0，52MB，很快）
```powershell
# 本机（有 pg_dump 17，可 dump 16）
$env:PGPASSWORD=...; & 'D:\Program Files\PostgreSQL\17\bin\pg_dump.exe' -Fc --no-owner --no-privileges -h 192.168.77.64 -p 5432 -U postgres -d yufan_studio -f yufan_studio.dump
# 上传到 ECS
scp -i C:\Users\PC\.ssh\yufan_ecs.pem yufan_studio.dump root@8.148.228.101:/tmp/
```
ECS 上：
```bash
# 用与 RDS 同版本的 pg_restore 18（无 --single-transaction 与并行冲突时可不并行）
PGPASSWORD=... /usr/lib/postgresql/18/bin/pg_restore -h pgm-7xv3sfn10g1d34t0.pg.cn-guangzhou.rds.aliyuncs.com -p 5432 -U yufan -d yufan_aistudio --no-owner --no-privileges --single-transaction /tmp/yufan_studio.dump
# 迁移后升级 schema 到当前代码 head
cd /opt/yufan/app/api && .venv/bin/python -m alembic upgrade head
```
注意：
- 确认 RDS 库 yufan_aistudio 已创建且 owner 是 yufan；RDS 白名单只放 ECS 内网 IP。
- 旧库用户是 postgres，dump 用 --no-owner --no-privileges，恢复后对象归 yufan。
- 恢复前先把旧库的 db 版本与当前代码 migrations head 对比，restore 后再 upgrade。
- 应用自带备份（BACKUP_AUTO_ENABLED=true）走 pg_dump/restore：ECS 上的客户端必须是 18（与 RDS 一致），否则恢复可能报错（backup.py 注释有说明）。

### 6.2 MinIO → OSS（已改为迁移，rclone 按原 key 复制）
- 桶映射：yufan-dev → yufan-material（9471 对象 / 46.9GiB）；yufan-archive → yufan-archive（1531 对象 / 920.7MiB）。key 保持不变。
- 工具：本机便携 rclone 1.76.1（源码库 .venv 的 Python 读两端 env 后以环境变量注入配置，不落盘明文）。OSS 端用通用 S3 provider + endpoint https://s3.oss-cn-guangzhou.aliyuncs.com + V4 签名 + virtual-hosted（force_path_style=false）；MinIO 端 path-style。
- 进度：归档桶已复制完成并核对（OSS 1531 对象 / 965474120 字节，与源一致）；素材桶后台复制中（~7 MiB/s，预计约 2 小时）。
- 完成后用 rclone size 对比对象数与字节数，并在 ECS 上跑 app verify-blobs 抽查；ETag 算法不同不要比 MD5。

### 6.3 本地目录
- 不随对象存储走、需在新机重新准备：ASR 模型（拷 api/var/asr-models/faster-whisper-small 约 464MB 到 ECS 并配 ASR_MODEL_ROOT）；Chrome 登录 profile 不能跨 Windows/Linux 复用，需在 ECS 上重新扫码登录；在途任务的 run 目录（MEDIA_ARCHIVE_ROOT/TASK_RUNS_ROOT）如需保留则整体拷过去（可选，旧任务终态的归档指针在工作区里有引用时才需要）。

### 6.4 割接顺序
1. 新环境部署完（代码、依赖、systemd）。
2. 停旧服务写入 → dump 旧 PG（6.1）→ 恢复 RDS → upgrade head。
3. 写新 api/.env → 重启服务 → app doctor --strict（重点 archive.cas、archive.presign、runtime.leader、mixcut.ffmpeg）。
4. 冒烟验收（下节）。
5. 旧机保留只读，观察数日再下线。

## 7. 代码上传方式（已决定）

- 仓库是私有的，ECS 不配 GitHub deploy key；也不自动 git push。
- 方案：本地把代码提交后，用 git archive（或 tar 排除 .venv/node_modules/var/.git/scratch）打包，scp 到 ECS 解压到 /opt/yufan/app；后续更新同样传增量包。ECS 上构建前端（node 20）+ 安装 Python 依赖。
- 这样上传内容 = 我本地验证过的代码（含 OSS 兼容改动），不依赖 GitHub 凭据。

## 8. 部署形态（systemd + nginx）

- systemd 服务 /etc/systemd/system/yufan-api.service（第一阶段直接对外，不经 nginx）：
  - WorkingDirectory=/opt/yufan/app/api
  - EnvironmentFile=/opt/yufan/app/api/.env
  - ExecStart=/opt/yufan/app/api/.venv/bin/python -m cli serve --host 0.0.0.0 --port 8080
  - Restart=always；单进程（不要多副本：LEADER_ELECTOR=local、内存限流、本地工作区）。
- 第二阶段接域名时再加 nginx：监听 443（或非标 8443）反代 127.0.0.1:8080，client_max_body_size 放宽（素材可到数百 MB，按上传上限设，如 1g），后端改回 --host 127.0.0.1 并设 TRUSTED_PROXIES=127.0.0.1；WEB_DIST_DIR=studio/dist 由后端直接发静态页面。
- 安全组：22 仅你的 IP；第一阶段放行 TCP 8080（尽量限来源 IP）；第二阶段改为 80/443（或选定的非标端口）；宝塔 8888 别对公网开放或直接卸载宝塔。
- 浏览器常驻：systemd 管理 Chrome（CDP 端口 9411/9412/有米 9421），headless 或 Xvfb；需要验证上游对 headless Chrome 的兼容性，必要时用 Xvfb 虚拟显示 + 非 headless。

## 9. 上线验收清单

- [ ] /health、/health/ready 正常；app doctor --strict 全 PASS（archive.cas 探针是关键）
- [ ] 浏览器打开 http://8.148.228.101:8080，出现登录页（不是 JSON）
- [ ] admin 登录；素材库列表、图片/视频预览（预签名 GET 直连 OSS）、上传一个新视频
- [ ] zip 下载同源转发正常
- [ ] 混剪：建模板/工单，渲染一条带字幕成片，中文字体正常（无方块）
- [ ] 口播转写（如启用）：prepare 返回 200 或明确 503
- [ ] LibTV 任务：两个账号 CDP 可达（curl 127.0.0.1:9411/json/version），提交一条任务
- [ ] 有米云拆解：CDP 可达，导入一条素材并预览
- [ ] app backup 生成备份；恢复演练（可选）
- [ ] 刷新前端路由（/tasks 等）不 404

## 10. 上线后运维建议

- **监控告警**：/metrics（Bearer METRICS_TOKEN）接 Prometheus/云监控，重点：5xx 比例、队列积压（queue_jobs pending）、worker_consumers alive vs desired、死信数；ECS 监控 CPU/内存/磁盘（/ 只剩 185G，单盘别写满）/公网带宽；RDS 监控连接数/慢SQL/磁盘。
- **备份**：RDS 自动备份 + 迁移前手动快照；OSS 两桶可开版本控制或跨区复制作备份；BACKUP_AUTO_ENABLED=true 配合 BACKUP_DIR，并定期验证能恢复（OPS.md §5）。
- **RDS**：白名单收紧到 ECS 内网 IP；连接池最大 30（DB_POOL_SIZE 10 + MAX_OVERFLOW 20）核对 max_connections；DB_STATEMENT_TIMEOUT_MS 建议设 30000；开启 SQL 洞察；维护窗口避开业务高峰。
- **OSS**：两桶私有、关闭公共访问；CORS 按需最小化；RAM 子账号最小权限（Put/Get/Delete/ListObjects/AbortMultipartUpload）；开用量与流量费用告警；不开自动转储/删除生命周期（GC 由应用管）。
- **安全**：部署完轮换 AccessKey 与数据库密码（配置曾明文存放 E:\xx\ai\aliyun_ops.env，建议不要留在仓库或共享目录）；api/.env chmod 600；.env、备份、私钥不入库；宝塔面板卸载或限制 IP 访问；fail2ban 可选。
- **旧机下线**：迁移后旧 Windows 机保留 1-2 周只读观察，确认无回滚需求再停。
- **不要做的事**：不要给服务起多副本或挂 ASG；不要改 CONFIG_SECRET_KEY（改后 DB 里加密配置全失效）；不要在 OSS 桶上开「自动转归档」；不要把 Cloudflare 代理开成橙云（100MB 上传限制）。

## 11. 本次部署进展（2026-12-19 晚，实际执行记录）

已完成：
- ECS 依赖：Python 3.12 venv + `pip install -e ".[postgres]"`、alembic 1.20.1、Node 20.18.1（/usr/local/bin/node）、PostgreSQL 18.7 客户端（/usr/lib/postgresql/18/bin）、fonts-noto-cjk（已配 fontconfig 把 Microsoft YaHei 映射到 Noto Sans CJK SC）。
- 代码：本地提交 `ceb0cf32`（OSS 兼容改动）用 `git archive` 上传解压到 `/opt/yufan/app`；前端在 ECS 上 `npm ci && npm run build` 生成 `studio/dist`。
- 配置：`/opt/yufan/app/api/.env`（chmod 600）。要点：`DB_URL` 密码含 @/+ 已 URL 编码且**不带 ?ssl=require**（RDS 未开 SSL）；`S3_ENDPOINT` 内网、`S3_PUBLIC_ENDPOINT` 公网、`S3_SIGNATURE_VERSION=s3`、`S3_ADDRESSING_STYLE=virtual`、`S3_CONDITIONAL_WRITE=oss-forbid-overwrite`；`CONFIG_SECRET_KEY` 取本地 `api/.env` 的值（旧 prod env 里的值解不开库里 runtime_settings，见下）；`TASK_ASSET_ALLOWED_HOSTS=cos-platform-outputs.agnes-ai.cn,libtv-res.liblib.art`；已从 .env 清掉已迁库的 IMAGE_ASSET_ALLOWED_HOSTS / LIBRARY_INGEST_ALLOWED_HOSTS / LIBTV_BROWSER_URLS / LIBTV_CREDITS_BROWSER_URL；新生成 JWT_SECRET / METRICS_TOKEN；`CORS_ORIGINS=http://8.148.228.101:8080`；`RATE_LIMIT_GLOBAL_PER_MIN=120`；`TRUSTED_PROXIES` 留空。
- 数据库：旧 PG 16.15 在未停写状态下 dump（快照时间约 2026-12-19 22:52），恢复进 RDS（75 张表，alembic head `f2b8d4e6a1c3`，已是最新无需 upgrade）。
- 自检：`app doctor --strict` 共 35 项：失败 0、警告 1（旧库带来的 190 条死信 job，待人工清理）；`archive.cas` 用 oss-forbid-overwrite 生效；`runtime.config` revision 23 共 27 项解密正常。
- 运行：systemd `yufan-api.service` 已 enable + active，监听 0.0.0.0:8080；ECS 本机访问 /health、/health/ready、/ 均 200；worker（并发 2）与 19 个周期任务已启动；ufw 已放行 8080。

部署中发现并已处理的问题：
1. RDS 未开启 SSL：连接报 `server does not support SSL`，已去掉 `?ssl=require`（当前内网连 RDS 不加密；在 RDS 控制台开启 SSL 后可加回）。
2. 密码含 `@`/`+`：`DB_URL` 里需 URL 编码（`%40`/`%2B`）。
3. alembic 读 URL 时报 `invalid interpolation syntax`：`migrations/env.py` 对 `sqlalchemy.url` 需把 `%` 转义成 `%%`（已在本地修复，ECS 上已同步）。
4. OSS 上 `If-None-Match: *` 实测返回 400 NotImplemented（`archive.cas` 探针失败）→ 设 `S3_CONDITIONAL_WRITE=oss-forbid-overwrite` 后通过。
5. 旧 prod env 的 CONFIG_SECRET_KEY 解不开库里的 AGNES_API_KEY 等密文；实测本地 `api/.env` 的 key 能解开，已改用该 key（后续若要轮换，需在页面重新导入各密钥）。
6. 首次启动缺 `TaskAssetSettings.allowed_hosts`：启动守卫报错，已在 .env 补 `TASK_ASSET_ALLOWED_HOSTS`。
7. 旧 env 的 `CONFIG_SECRET_KEY` 与 `JWT_SECRET` 明文放本地；生产 .env 已用新生成的 JWT_SECRET 与 METRICS_TOKEN（曾意外打印过旧临时 JWT_SECRET，已废弃）。

待完成 / 待你操作：
- **阿里云安全组放行 TCP 8080**（入方向，源 0.0.0.0/0 或你的常用 IP）：从外网访问 http://8.148.228.101:8080 目前超时；ECS 本机 loopback 已 200。
- Chrome/Chromium 及 CDP 常驻（LibTV 9411/9412、有米云 9421）还没装；首次登录需人工扫码。
- 190 条旧死信 job 可用 `app jobs` 查看后清理。
- 旧库有写入时需在停写后重新 dump + restore，22:52 之后的旧库新增数据不在 RDS。
- RDS 开启 SSL 后把 `?ssl=require` 加回 DB_URL（可选）。


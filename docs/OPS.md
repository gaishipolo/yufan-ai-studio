# 运维手册 · 后端

> 面向「服务已经在跑，现在要判断它健不健康、出事怎么办」。
> 怎么加功能看 `EXTENDING.md`，怎么理解代码结构看 `ARCHITECTURE.md`。
>
> 最后更新：2026-11-07（补齐指标 / trace / 备份恢复 / 功能开关）

---

## 1. 上线前五分钟

```bash
cd api
alembic upgrade head          # 生产建表只走迁移，不要依赖 create_all
app doctor                    # 当前 33 项（随模块增加，别记死这个数），有 FAIL 直接非零退出
app doctor --strict           # 有 WARN 也退出：首次上线建议这样跑一遍
```

`doctor` 里三条最容易被忽略、代价最大的：

| 检查 | 失败意味着 |
|---|---|
| `schema.head` | 库里没有迁移版本、或停在旧版本 → 第一条访问新列的查询 500 |
| `runtime.outbox` | 事件投不出去（周期任务没跑、订阅方抛异常）→ 通知/计费静默丢失 |
| `runtime.metrics` | 生产没配 `METRICS_TOKEN` → 抓取全是 403，面板空的 |

还要人工确认的两件（脚本测不了）：

- `METRICS_TOKEN` 已配，抓取配置里是 `Authorization: Bearer <token>`；
- 备份定时任务已开，并且**演练过恢复**（见 §5）。

### 升级到「权限自动同步」这一版的额外一步

这一版新增了 `app_meta` 表（迁移 `dbbea50e7828`）。**第一次启动**会：

1. 读不到 `permissions.catalog` 快照 → 认为是从老库升级上来；
2. 做一次**全量补齐**：把 `BUILTIN_ROLES` 里声明、但库里缺的权限点全部加回去；
3. 写入快照，此后只补「这一版新声明的」权限点。

第 2 步可能把管理员手工移除的旧权限加回来（**只此一次**）。如果现网权限形状
是精心调过的，升级后立刻在「角色与权限」界面复核 `editor` / `viewer`；
想先看会发生什么，可以：

```bash
app sync-roles --dry-run   # 只打印会补什么，不写库
```

这条命令和启动流程用的是同一份 `BUILTIN_ROLES`，所以它的输出就是升级后会被加回来的东西。

---

## 2. 探针：`/health` 与 `/health/ready` 不是一回事

| 端点 | 回答什么 | 依赖 | 建议用途 |
|---|---|---|---|
| `GET /health` | 进程还活着吗 | 不碰任何依赖 | `livenessProbe`：失败就重启容器 |
| `GET /health/ready` | 现在能正确服务请求吗 | DB、队列、outbox、缓存 | `readinessProbe`：失败就从负载均衡摘掉 |

`/health/ready` 的 `status` 有三档，**必须区别对待**：

| status | HTTP | 含义 | 编排系统该做什么 |
|---|---|---|---|
| `ok` | 200 | 依赖全可用 | 正常接流量 |
| `degraded` | 200 | 能服务，但有东西在漏（outbox 积压超阈值、死信超阈值、缓存不可用） | **继续接流量**，同时告警 |
| `down` | **503** | 数据库或队列不可用 | 摘掉这台实例 |

`down` 必须落到 **503**，这是这一节最容易被忽略的一条：编排系统读的是状态码，
不是 body。如果 down 也返回 200，包在 body 里的结论再详细也没人执行——
「数据库断连的实例继续接流量」正是这种写法造成的。

`degraded` 则必须留在 200。把 `degraded` 当 `down` 处理（例如 readinessProbe
只要非 200 就摘）会让「事件晚投递几分钟」升级成「整批实例下线」——
摘掉一个实例，剩下的就要扛它那份流量，越摘越容易雪崩。

```json
// 200（degraded）：结论在 body 里
{"code":0,"data":{"status":"degraded","database":"ok","queueSize":12,
 "checks":[{"name":"outbox.pending","ok":false,"detail":"待投递 1832（阈值 1000）","required":false}]}}
```

```json
// 503（down）：状态码说明「别给我流量」，body 说明「哪一项挂了」
{"code":0,"data":{"status":"down","database":"down","queueSize":-1,
 "checks":[{"name":"database","ok":false,"detail":"OperationalError: connection refused","required":true}]}}
```

阈值在 `HEALTH_OUTBOX_PENDING_LIMIT` / `HEALTH_DEAD_JOB_LIMIT`。

### 2.1 探针不覆盖的东西

`/health/ready` 是**浅检查**：每几秒被调一次，不能跑全表扫描或对象存储连通性测试
（慢探针被判定超时，表现和「服务挂了」完全一样）。深检查用 `app doctor`，
或者接一条定时任务跑 `app doctor --strict` 把结果推到监控。

特别地，**worker 是否还活着不在探针里**——探针被调得太频繁，不能每次去问后台协程。
它在指标里：`worker_consumers{state="alive"}` 是实际存活的消费协程数，
`{state="desired"}` 是配置值，两者不等就是有协程死了（三层容错也拦不住的那种）；
`worker_jobs_in_flight` 长期等于并发数则是另一种形态——协程活着但卡在某个 handler 上。

`jobs_processed_total` 不涨 + `queue_jobs{state="pending"}` 在涨仍然是最直观的征兆，
但它是**事后**信号（要等到积压），而且分不清上面两种故障，所以别拿它代替那两个 gauge。

---

## 3. 指标

`GET /metrics`（Prometheus 文本格式，不进 OpenAPI、不走业务鉴权）。
凭据：`Authorization: Bearer $METRICS_TOKEN`；生产未配 token 时 403；
`METRICS_ENABLED=false` 时 404。

### 3.1 暴露了什么

| 指标 | 类型 | 标签 | 说明 |
|---|---|---|---|
| `http_requests_total` | counter | method, route, status | `route` 是**路由模板**（`/api/v1/tasks/{task_id}`），未匹配记 `unmatched` |
| `http_request_duration_seconds` | histogram | method, route | 分桶 5ms~10s |
| `http_requests_in_flight` | gauge | — | 正在处理的请求数 |
| `jobs_processed_total` | counter | name, outcome | outcome ∈ success / error / timeout / cancelled / lease_lost / unknown。`lease_lost` = 执行到一半发现已被接手（见 `job_lease_lost_total`） |
| `worker_consumers` | gauge | state | alive = 实际存活的消费协程数，desired = 配置值。alive < desired = 协程死了 |
| `worker_jobs_in_flight` | gauge | — | 正在执行的任务数；长期等于并发数 = 有 handler 卡住 |
| `queue_dequeue_errors_total` | counter | — | worker **取任务**失败的次数（队列驱动异常）。持续增长 = worker 在空转，不是某个任务有问题 |
| `queue_polls_total` | counter | outcome | 取任务轮询次数：hit = 队列里有活，miss = 白查一次。`rate(...{outcome="miss"})` 就是空转查询速率——退避生效后它应该远低于 `worker_consumers{alive} / QUEUE_POLL_INTERVAL_SEC` |
| `job_lease_lost_total` | counter | name | 任务在执行中发现「这行已经不归我了」。出现即说明有 worker 卡住超过一整个租约，**那个 handler 已经在别处又跑了一遍**——去查供应商侧有没有重复提交 |
| `replacement_recovery_lock_giveups_total` | counter | — | 替换任务恢复**抢不到档案锁**而放弃等待的次数。>0 说明有进程长时间握着 `.lock`，那条 run 停在原地等人看 |
| `job_duration_seconds` | histogram | name | 100ms~900s |
| `queue_jobs` | gauge | state | db 驱动按 pending / running / dead 拆分；其它驱动只有 active |
| `outbox_events` | gauge | status | pending / delivered / failed |
| `app_build_info` | gauge=1 | env, 驱动名 | 确认抓的是哪个进程、跑的什么驱动 |
| `app_metrics_series_dropped_total` | counter | metric | 因标签组合超过基数上限被**丢掉**的新序列数。非 0 = 那个指标在面板上会缺尾巴（见 §3.1 末尾） |

计数类在事件发生时打点；积压类在**抓取时**去查真实来源，所以重启后立刻是对的。

**序列上限与丢弃**：每个指标有序列数上限（`DEFAULT_MAX_SERIES`，HTTP 计数器按
「路由数 × 状态码数」单独放宽到 2000）。超限时**新**序列会被丢掉——不报错、不打日志，
所以在 `app_metrics_series_dropped_total{metric}` 上盯一下：非 0 说明这个指标的上限
已经不够，面板上会缺尾巴。看到它涨就调 `max_series`，别当没事。

### 3.2 建议的八条告警

```promql
# 5xx 比例（按路由定位）
sum by (route) (rate(http_requests_total{status=~"5.."}[5m]))
  / sum by (route) (rate(http_requests_total[5m])) > 0.02

# P95 延迟（模板级，不看单条 URL）
histogram_quantile(0.95,
  sum by (le, route) (rate(http_request_duration_seconds_bucket[5m]))) > 3

# 队列积压（持续增长才有意义）
max_over_time(queue_jobs{state="pending"}[10m]) > 200

# 死信 / 投递失败：只要有就应该有人看一眼
queue_jobs{state="dead"} > 0 or outbox_events{status="failed"} > 0
# 说明：这一条在 2026-11-08 之前是**永远不会响**的——outbox 调的是永不抛的
# `EventBus.publish`，订阅者失败被记成 delivered，failed 恒为 0、attempts 恒为 0。
# 现在失败会走退避重试，`outbox_events.last_error` 里是
# `EventDeliveryError: 事件 <名字> 有 N 个订阅者失败：<handler>: <异常>`。
# 看到这条先查那个 handler，不要先怀疑 outbox 表。

# worker 取不到任务：worker 还活着但队列驱动在报错（数据抖动 / 连接池耗尽）。
# 这一条和「任务失败」不是一回事——它意味着后台整体在空转，堆到 backlog 都不动。
rate(queue_dequeue_errors_total[5m]) > 0

# 替换任务恢复抢不到档案锁、等满六轮后放手：那条 run 的状态不会再自己往前走。
# 恢复作业不会再自己重投（有上限），所以这条不告警就没人知道。
increase(replacement_recovery_lock_giveups_total[30m]) > 0

# 任务执行中被接手：说明有 worker 在**事件循环层面**卡住了（同步阻塞调用、CPU 打满、
# 容器被暂停）。后果是同一个任务被跑了两遍，供应商那边可能已经重复计费。
increase(job_lease_lost_total[30m]) > 0

# 消费协程死了：探针永远不会因此变红，只有这条能发现「进程活着、后台全停」。
# 用 max_over_time 而不是瞬时值：滚动重启期间短暂不等是正常的。
max_over_time(worker_consumers{state="alive"}[5m])
  < max_over_time(worker_consumers{state="desired"}[5m])
```

任务成功率建议用 `increase` 而不是 `rate`，量小时 rate 会抖：

```promql
sum(rate(jobs_processed_total{outcome="success"}[15m]))
  / sum(rate(jobs_processed_total[15m])) < 0.9
```

**不要**给 `queue_jobs` 做「等于 0 才是健康」的告警：空闲时它就是 0，
而积压时你希望看趋势，不是看瞬时值。

---

## 4. 日志与 trace：用一个 id 串完整条链路

每条日志都是 JSON，带 `request_id`（`X-Request-Id`，客户端可以传，不合法就重新生成）。

异步之后不再断链：入队（`queued_jobs.trace_id`）与写 outbox
（`outbox_events.trace_id`）时会快照当时的 `request_id`，worker 执行与事件投递时
恢复上下文。所以：

```bash
# 用户在 20:03 报「生成失败」，前端响应头里的 X-Request-Id 是 7f3a91c2
grep 7f3a91c2 api/var/log/app.log
# 命中的既有 API 入口日志，也有 worker 里的失败日志与事件订阅方日志
```

排查顺序建议：`HTTP 状态码 → 该 request_id 的全部日志 → job id → queued_jobs 行`。
`queued_jobs.last_error` 与 `outbox_events.last_error` 是最后一道线索，
它们存在就说明「框架试过了，失败原因写在这里」。

---

## 5. 备份与恢复

### 5.1 命令

```bash
app backup --out /backup/yufan --note "上线前"
# 输出：backup-20261107-200300/{database.dump, manifest.json}

app restore --from-dir /backup/yufan/backup-20261107-200300 --force
```

- sqlite 用 **backup API** 取一致快照。直接 `cp app.db` 在 WAL 模式下会拿到
  「主文件还没 checkpoint」的半份数据——这种备份恢复时才炸。
- postgres 走 `pg_dump --format=custom` / `pg_restore --clean`，要求这两个命令在 PATH。
- 恢复前会把现库另存为 `<db>.pre-restore-<时间戳>`，恢复错了还能退回去。
- `--force` 不是形式：没有它，目标库已存在就拒绝执行。

### 5.2 自动备份（别只靠手敲）

```bash
BACKUP_AUTO_ENABLED=true
BACKUP_DIR=var/backups
BACKUP_INTERVAL_HOURS=24
BACKUP_RETENTION_DAYS=7      # 0 = 永不删除
BACKUP_COMMAND_TIMEOUT_SEC=3600   # 单条 pg_dump / pg_restore 的上限
```

`@periodic("core.backup")` 每 `BACKUP_INTERVAL_HOURS` 小时跑一次，`leader_only=True`：
多副本只会有其中一个真的执行（抢不到租约就跳过这一轮，下一轮再抢）。
这一条和 `core.outbox` 的取舍相反是有理由的——outbox 重复投递只是冗余，
备份重复执行是实打实的磁盘 + 读锁成本。

清理是**保守**的，三条约束都不要绕：

- 只删形如 `backup-*` 且**带 `manifest.json`** 的目录。`BACKUP_DIR` 指错到 `var/`
  这种大目录时，通配符删除会把整个数据目录带走。
- 按清单里的 `created_at` 判断，**不看目录 mtime**。恢复演练时会把备份 `cp` 到别处，
  mtime 变成今天；按 mtime 排序正好留着最老的一份、把其余全删。
- `BACKUP_RETENTION_DAYS=0` 直接返回。删备份不可逆，不做默认删除。

`BACKUP_COMMAND_TIMEOUT_SEC` 不是可选项：`pg_dump` 在「TCP 半开」时不会返回，而这段
代码跑在 `asyncio.to_thread` 里——取消协程**不会**杀掉子进程，也不会回收那个线程。
超时生效时 `subprocess.run` 会先 kill 子进程再抛，日志里是「超过 N 秒未返回，已终止」。

**每天看一眼有没有新目录**。自动备份失败不会让服务挂（`logger.error` + 调度器记一笔），
所以它可能连续失败而没人知道。失败时清理**仍会执行**（备份失败不该把磁盘清理一起带走）。建议的告警：`BACKUP_DIR` 下最新目录的 `created_at`
超过 2×`BACKUP_INTERVAL_HOURS`。

### 5.3 演练（每季度至少一次）

```bash
# 1. 备份当前库
app backup --out /tmp/rehearsal
# 2. 恢复到一个临时库（不要覆盖生产）
DB_URL=sqlite+aiosqlite:////tmp/rehearsal/app.db \
  app restore --from-dir /tmp/rehearsal/backup-xxxx --force
# 3. 对账：manifest.json 里各表行数 vs 实际
DB_URL=sqlite+aiosqlite:////tmp/rehearsal/app.db app doctor
```

`manifest.json` 里有 `schema_head`：恢复出来的库版本与当前代码要求的 head 不一致时，
先 `alembic upgrade head` 再启动服务。

### 5.4 边界（写在最前面，免得出事才发现）

- **对象存储的字节不在这份备份里**。归档盘/素材桶靠存储侧策略（版本化、跨区复制）。
  恢复后如果对象缺失，`app verify-blobs` 会列出缺失的 key。
- **运行工作区（`TASK_RUNS_ROOT`，旧名 `REPLACEMENT_RUNS_ROOT` 仍认）也不在**。它是指向归档的指针集，
  恢复 DB 后 `app runs-status` 能看出「指针在、工作区不在本机」的档案数。
- 恢复期间**不要**同时跑回收站 GC（`LIBRARY_TRASH_GC_ENABLED`）或下载包清理：两份进程都认为自己是权威。

---

## 6. 功能开关与回滚

```bash
FEATURE_FLAGS='{"upload.multipart": false}'   # 关掉一个功能，重启生效
FEATURE_FLAGS=new.upload,new.editor           # 逗号写法等价于全部打开
```

- 开关只决定**分支**，不决定装配。`WORKER_ENABLED`、`METRICS_ENABLED`、
  `ARCHIVE_GC_ENABLED` 这类仍在 `Settings` 里。
- 值在启动时读入，**不支持热更新**。要「改完立刻生效」就得有配置中心，
  而那会把「这个请求走了哪条分支」变成只有日志能回答的问题。
- `app doctor` 的 `runtime.flags` 会列出全部已声明开关。

什么该用开关、什么该回滚：**单个功能行为**用开关；**数据结构/契约**变更必须回滚
部署（开关关不掉已经写进库的新字段）。

### 6.1 限流额度：线上改，不改代码

路由上写的 `limit` 是**基线**，两层覆盖都在环境变量里：

```bash
# 单点调整：这个接口给到 120 次/分钟（原来是 30）
RATE_LIMIT_OVERRIDES='{"task.create": 120, "asset.upload": 10}'

# 整体倍率：活动放宽、故障收紧、全关
RATE_LIMIT_SCALE=2.0     # 放宽一倍
RATE_LIMIT_SCALE=0.5     # 收紧一半
RATE_LIMIT_SCALE=0       # 全关（等同于把每个接口的额度写成 0）
```

- 顺序是**先覆盖、后缩放**，所以 `SCALE=0` 能盖住所有单独放宽过的接口。
  反过来（先缩放后覆盖）会让「全关」名不副实，那不是能救火的开关。
- 写错不静默：非法 JSON、次数写成 `true` 或字符串、scope 带冒号 → `app doctor`
  的 `runtime.rate_limit` 直接 FAIL，应用启动时也会抛。
- 写了代码里**不存在**的 scope → 同一项 FAIL。手写清单必须对账，
  否则它会变成一份「看起来被审阅过的错误信息」。
- 改完要重启（配置在启动时读入，理由同功能开关）。

**验证额度真的生效**（两分钟，不用等生产出事）：

```bash
RATE_LIMIT_OVERRIDES='{"task.create": 2}' app serve &
for i in 1 2 3 4; do
  curl -s -o /dev/null -w "%{http_code} " -X POST localhost:8080/api/v1/tasks \
    -H 'content-type: application/json' -d '{}'
done; echo
# 期望：422 422 429 429
```

看两件事：前两次即使是**业务校验失败**（422）也消耗额度——限流在业务之前；
第 4 次的 `retryAfter` 与第 3 次**相同**，说明被拒的请求没有把计数越推越高
（否则「照着倒计时重试」会永远出不来）。

### 6.2 连接池：过载要报「过载」，不能报「我写错了」

服务忙起来最先耗尽的是数据库连接。这里有三条语义，缺一条就会在生产上误导人：

| 参数 | 默认 | 它在管什么 |
|---|---|---|
| `DB_POOL_SIZE` + `DB_MAX_OVERFLOW` | 10 + 20 | 同时能借出多少连接 |
| `DB_POOL_TIMEOUT` | 5s | 借不到时**等多久**。驱动默认 30s，等于「全站安静地卡半分钟」 |
| `DB_POOL_RECYCLE` | 1800s | 连接最多复用多久，防中间件掐断后留下半开连接 |
| `DB_STATEMENT_TIMEOUT_MS` | 0（关） | 单条语句的服务端上限（仅 PG）。开它才能挡住「一条慢查询把池占满」 |

池耗尽时返回 **503**，响应体是：

```json
{"code": 50300, "message": "服务繁忙，请稍后重试",
 "data": null, "details": {"retryAfter": 5, "reason": "db_pool_exhausted"}}
```

`code` 是 `50300`（不是 `50001`），`details.reason` 固定为 `db_pool_exhausted`——
调用方和告警规则都该按这个分支处理，而不是按 500。区别不是文案：500 的潜台词是
「我们的代码有问题」，会把人叫起来查一段根本没有 bug 的代码；503 才是「现在过载，
等会再来」。**报错报错类别，等于把处理方式也报错。**

排查顺序（这个顺序很重要，反过来会白忙半天）：

1. 看 503 的 `details.reason`：是 `db_pool_exhausted` 就往下走，不是就别往这方面想。
2. 找占着连接不放的人：一条漏了索引的查询、或者某个请求借了连接没还（`async with`
   漏了）。开 `DB_ECHO=true` 或看 PG 的 `pg_stat_activity`。
3. 再谈扩容。**先把第 2 步做完**：池调大只是把「多久之后挂」往后推，
   占着连接的那条 SQL 还在。

`app doctor` 的 `runtime.db_pool` 会把上面这些数字念给你听；PG 上如果
`DB_STATEMENT_TIMEOUT_MS=0` 它会直接 WARN——因为这个配置**不配也能跑**，
永远不会有一条报错提醒你它没配。

**别把 `DB_POOL_TIMEOUT` 往 1 秒以下调**。启动期本来就有并发借连接：worker 一起来
就开始取任务，各模块的恢复钩子也在并行查库。实测 `DB_POOL_SIZE=1` +
`DB_POOL_TIMEOUT=0.05` 会让服务卡在 startup（日志停在「周期任务调度器启动」，
没有 `Application startup complete`，也没有报错）；同样的池配 2 秒就正常。
超时值是把「排队算正常还是算故障」的分界线画在时间轴上，画得太靠前，
正常启动也会被判定成故障。

---

## 7. 运行期状态：`app_meta` 与写入轨迹

`app_meta` 存的是「上一次运行时系统认定的事实」（目前是权限目录快照），既不进缓存
（会过期）也不进配置（运行期写出）。它的写入很少，但**每次都是一次决策**，所以每次
写入都带版本号、写入者和一句人话摘要。

```bash
app meta                        # 有哪些键、第几版、谁写的、值长什么样
app meta permissions.catalog    # 这个键的值 + 最近 20 次写入轨迹
```

三条语义：

1. **版本号是 CAS 凭据**。写入是一条**带版本谓词**的 `UPDATE`
   （`WHERE key = ? AND version = ?`），被别人抢先改过就命中 0 行、写不进去，
   而不是盖掉。调用方用 `expected_version` 写，失败就重读重算——**决策必须跟着
   数据一起重来**。（`expected_version=None` 是覆盖写，只给「谁写都一样」的键用；
   自动路径一律显式传版本号。冲突不会回滚会话，调用方同会话里的其它写入不受影响。）
2. **自动路径只增不减**。每次启动跑的引导不允许把集合改小：滚动发布时旧版本实例
   只认识 29 个权限点，让它写就会把快照退回 29，下一次启动把这些当成「新增」补进
   内置角色，管理员手工摘掉的权限被悄悄加回来。要收缩（这一版确实删了权限点）由人跑
   `app sync-roles --prune-snapshot`。

   `--prune-snapshot` 在**权限目录为空时拒绝执行**（只记一条 ERROR）：那种状态只有
   一种解释——模块没被发现（CLI 不走 `create_app()`，必须先 `discover_modules()`）。
   真踩过：命令把整张快照抹成 `[]`，`app meta permissions.catalog` 的轨迹里留下
   「29→0 移除 …」和随后的「0→29 新增 …」，两次写入的 `actor` 是同一个 `host:pid`。
   看到这种掉到 0 再涨回来的轨迹，先怀疑命令的环境，不是怀疑有人手滑。

3. **审计与主写入同事务**。主写入回滚，`app_meta_history` 的记录也消失——否则会留下
   「改过但没改成」的痕迹，比没有更误导。每个键只保留最近 50 条。

排查「权限快照被改小了」的顺序：`app meta permissions.catalog` 看轨迹里的 `actor`
（`host:pid`）与摘要 → 去那台机器翻启动日志 → 确认它跑的是哪个镜像版本。

---

## 8. 故障速查

| 症状 | 先看 | 大概率原因 |
|---|---|---|
| 页面全空、接口 200 但没数据 | `queue_jobs{state}` + `outbox_events` | worker 没起（`WORKER_ENABLED=false` 但没单独起 worker） |
| 「任务一直排队」 | `queue_jobs{state="pending"}`、`app jobs --state pending`、worker 日志 | 队列驱动是 `memory` 而 worker 在另一个进程；或 worker 一个都没起来 |
| 某条任务反复失败直到消失 | `app jobs --state dead`（带 `last_error`） | 重试次数用尽转死信。它是**留档**，不会自己再跑；确认无害用 `--redrive <id>` 重投 |
| 通知/计费偶发丢失 | `outbox_events{status="failed"}`、`app doctor` 的 `runtime.outbox` | 订阅方抛异常把重试用尽 |
| 同一个任务被执行了两遍 | `job_lease_lost_total`、`jobs_processed_total{outcome="lease_lost"}`、worker 日志里的「续租失败：这条 job 已被别人接手」 | 有 worker 卡住超过一整个租约（`QUEUE_LEASE_SEC`）。续租按租约的 1/4 跑，正常不该丢；丢了说明这个 worker 在**事件循环层面**停住了（同步阻塞调用、CPU 打满、被暂停的容器） |
| 第一条查询报 `no such column` | `app doctor` 的 `schema.head` | 漏跑 `alembic upgrade head` |
| `/metrics` 403 | `METRICS_TOKEN` 是否配置 | 生产环境刻意 fail-closed |
| 面板上路由只有 `/health` 这种短路径 | 指标 `route` 标签 | 旧版本；现在用完整路径 + `{param}` 模板 |
| 限流看起来没生效 | `CACHE_DRIVER` | memory 驱动下多实例各算各的 |
| 改了 `RATE_LIMIT_*` 没反应 | 是否重启；`app doctor` 的 `runtime.rate_limit` | 配置在启动时读入；解析失败或 scope 对不上会 FAIL |
| 非超管点新功能 403，超管正常 | `app meta permissions.catalog`、该角色权限 | 新权限点没并进内置角色：启动钩子被跳过或没重启；`app sync-roles` 手工补 |
| 素材点开 404 | `app verify-blobs` | 对象被 GC/迁移遗漏，或桶策略变了 |
| 管理员删掉的权限又回来了 | `app meta permissions.catalog` 的写入轨迹 | 滚动发布时旧版本实例启动过（轨迹里的 `actor` 是 `host:pid`）：它的目录更小、把快照写回去了；升级顺序上别让旧实例重启 |
| 所有接口一起变慢、最后一起 503，日志里没有堆栈 | 503 响应体里的 `details.reason == "db_pool_exhausted"`；`app doctor` 的 `runtime.db_pool` | 连接池被占满：某条慢查询、或某个请求借了连接没还。这不是 bug，是过载——先找出占着连接不放的那条 SQL，再谈扩容 |
| 「所有周期任务突然都不动了」（outbox 不投递、补偿不重投、GC 不跑），日志里没有堆栈 | 搜日志里的「周期任务超时」；`queue_jobs{state="pending"}` 只涨不落 | 某个 handler **回不来**（卡住的 `pg_dump`、没有读超时的第三方调用）。现在它会在 `max(60, every*2)` 秒后被取消并记一条 error，调度器接着跑；旧版本是永久停摆。根因修在 handler 里，别靠加重试 |
| 自动备份每小时失败一次，磁盘还在涨 | `app doctor` 的 `schema.head`、日志里的「自动备份失败」、`BACKUP_DIR` 下没有 `manifest.json` 的残留目录 | `pg_dump` 卡住或连不上库。命令会在 `BACKUP_COMMAND_TIMEOUT_SEC` 后被终止；**没有 manifest 的目录永远不会被清理**（清理只认带清单的），确认无用后手工删 |
| 并发打开同一张图 / 同一个视频偶发 500，单试一次又是好的 | 归档物化缓存目录（`S3_ARCHIVE_CACHE_DIR`）里的 `*.part` 残留 | 旧版本临时文件名只带 pid，同进程两个线程同时下载同一份字节会互相踩。现在每次下载用唯一临时名，`*.part` 残留可以直接删 |
| `server closed the connection unexpectedly` / 连接被重置 | `DB_POOL_RECYCLE` | 连接被中间件或防火墙掐掉了，池里留的是半开连接。`pool_pre_ping` 挡大部分，剩下的靠定期换新（默认 1800s） |

---

## 9. 已知边界（刻意没做，不是遗漏）

1. **指标是单进程的**：多 worker / 多副本各暴露一份，聚合靠 Prometheus。
   没有 pushgateway，也不落盘。
2. **trace 只有一个 id**，没有 span 树与采样。要按阶段拆分耗时看日志里的
   `X-Process-Time-Ms` 与 job 耗时直方图。
3. **限流默认是依赖级**：每个写路由自己声明额度，全局兜底
   `RATE_LIMIT_GLOBAL_PER_MIN` 默认 0（关闭，按客户端 IP 计）。
   「写路由漏挂限流」已经由 `tests/test_route_policy.py` 拦住（必须挂
   `rate_limit`，或在 `api/ratelimit_policy.py` 里写清豁免理由）。
   窗口是**两个桶加权的滑动窗口**（sliding window counter），额度调到多少由
   `RATE_LIMIT_OVERRIDES` / `RATE_LIMIT_SCALE` 决定（见 §6.1）。
   剩下的误差是「上一窗口末尾那一小段请求被少算」——量级是那一小段的次数，
   不再是固定窗口的「整整一个 limit」。
   仍未解决的是**多实例下的计数一致性**：`CACHE_DRIVER=memory` 时每个副本
   各算一份，全局额度 = 单实例额度 × 副本数（见 T25）。

   **复核豁免表**（每半年一次，`review_by` 到期会让 CI 红）不要只重读理由，
   那只是把上一版再抄一遍。用两条查询找出「变贵了」的接口，再去改额度或删豁免：

   ```promql
   # 写路由的调用量（豁免表里那些接口是不是已经变成热路径）
   sum by (route) (rate(http_requests_total{method=~"POST|PUT|PATCH|DELETE"}[1h]))
   # 写路由的 P95（变慢通常等于开始调外部资源）
   histogram_quantile(0.95, sum by (le, route)
     (rate(http_request_duration_seconds_bucket{method=~"POST|PUT|PATCH|DELETE"}[1h])))
   ```

   `http_requests_total` 带 `method` / `route` / `status`，`http_request_duration_seconds`
   带 `method` / `route`，所以上面两条查询里的 `method` 筛选项是现成的。
4. **备份不含对象存储**（见 §5.4）。自动备份失败只会记日志，不会让服务挂——
   所以「备份是否真的在跑」需要外部告警盯（见 §5.2 末尾）。
5. **功能开关不支持热更新与灰度**（见 §6）。
6. **任务队列是「至少一次」**，不是「恰好一次」。执行期间续租让「跑得久」不再等于
   「被重跑」，但「副作用已经发生、回执之前进程被杀」仍会让这条任务再跑一遍。
   所以 handler 的副作用必须**自己幂等**（按业务行状态或 `idempotency_key` 判断），
   不要指望队列替你去重。
7. **连接池是「每进程一份」**：数据库那边看到的连接总数 = 副本数 × (`DB_POOL_SIZE` +
   `DB_MAX_OVERFLOW`)。`app doctor` 报的也是单进程的数字。按 4 个副本、默认
   10+20 去算，就是 120 个连接——PG 的 `max_connections` 默认 100，
   于是「加到 5 个副本」的那次扩容会以全站 503 的形式被记住。
   同理 `DB_POOL_TIMEOUT` 管的是**本进程借连接**的等待，不是查询耗时。
8. **租约用应用进程自己的时钟判定**（`utcnow()`），不是数据库时间。多实例部署必须
   跑 NTP：某台机器快 5 分钟，就会把别人正在跑的任务判成「过期」并接手。
   这也是 `QUEUE_LEASE_SEC` 不建议调到分钟以下的另一个理由（抖动同样会误判）。

## 10. 混剪上线

### 10.1 迁移与备份

混剪发布分支已包含主线的 `runtime_settings`，并把 01–05 的迁移收成单 head `d1e2f3a4b5c6`。此后 `e4b1c9a72d38`（AI 分类）、`c4f8a1d29b60`（混剪来源回填）、`d5a9b3c7e104`（镜头边界缓存）、`b7d2e4f19a63`（画面扰动 `mixcut_cuts.effects`）、`c1a7d4e92b60`（语音转写缓存，ADR-0009）、`e7b3c9d41a52`（渲染错误详情）、`f4a1c8d70b29`（混剪提交容量锁，ADR-0012）与 `a7d2e5f9c1b3`（组合签名 + 视觉六档，ADR-0014）依次叠加；**当前 head 是 `a7d2e5f9c1b3`**（前几者只是历史节点，详见 §10.8～§10.10）：

```text
h3f6d4a35c97
├── i6c9d8e52f13  运行时配置 KV 表（主线）
└── b7c1d2e3f406  剪辑素材库
    c8d2e3f4a517  框架
    d9e3f4a5b628  工单
    e1f4a5b6c739  渲染记录
    f2a6b7c8d901  审核历史与工单生命周期字段
    a3b8c9d0e012  素材元数据投影
    b4c9d0e1f123  渲染临时大小
i6c9 + b4c9 -> c3d4e5f6a7b8  合并点
c3d4e5f6a7b8 -> f3a1b2c4d506  素材改为引用行 + 产品/文件夹
f3a1b2c4d506 -> a7c9e1b3d5f2  产品/文件夹名唯一
a7c9e1b3d5f2 -> c4e6f8a2b3d4  段级候选池 + 工单产品 + 快照
a7c9e1b3d5f2 -> b9d5e7f1a2c3  素材位置唯一
c4e6f8a2b3d4 + b9d5e7f1a2c3 -> d1e2f3a4b5c6  最终合并点
后接：d1e2f3a4b5c6 -> f6a1c8d2e940  素材标签改为类别下的二级词表
      f6a1c8d2e940 -> a7c3e9f12b84  素材允许「未分类」（类别可空）
      a7c3e9f12b84 -> e4b1c9a72d38  AI 分类任务与建议表（历史节点）
      e4b1c9a72d38 + c7b4e2f10a63 -> 89b21d4ac5ee  生成计费与混剪的合并点
      89b21d4ac5ee -> c4f8a1d29b60  混剪来源回填（历史节点）
      c4f8a1d29b60 -> d5a9b3c7e104  镜头边界缓存表（ADR-0004）
      d5a9b3c7e104 -> b7d2e4f19a63  混剪 cut 画面扰动参数（ADR-0008，历史节点）
      b7d2e4f19a63 -> c1a7d4e92b60  语音转写缓存表（ADR-0009，历史节点）
      c1a7d4e92b60 -> e7b3c9d41a52  混剪渲染错误详情（历史节点）
      e7b3c9d41a52 -> f4a1c8d70b29  混剪提交容量锁（ADR-0012，历史节点）
      f4a1c8d70b29 -> a7d2e5f9c1b3  组合签名部分唯一 + cut_assets 约束换段（当前 head，ADR-0014）
```

上线前：

```bash
app backup --out /backup/yufan --note "混剪上线前"
alembic current          # 以实际输出为准；必须在本次构建的迁移链上（见下方版本分叉检查）
alembic upgrade head     # 收敛到 a7d2e5f9c1b3（含组合签名部分唯一索引与 cut_assets 约束换段；f4 及更早为历史节点）
alembic check
app doctor --strict
```

**混剪来源回填（`c4f8a1d29b60`，数据迁移）**：只把「由混剪创建」的存量素材的
`origin` 从 `generated` 回填为 `mixcut`（判定条件 `library_asset_generation.source_module='mixcut'`）。
`downgrade()` 是空实现，**不可逆，回滚靠执行前的备份**。执行顺序：

1. 部署本批代码（后端与前端同批）；
2. 备份：`app backup --out <目录> --note "混剪来源回填前"`；
3. 只读预览：统计 `origin='generated'` 且 `source_module='mixcut'` 的资产数量与样本，确认后再取得批准；
4. 批准后执行 `alembic upgrade head`（收敛到当前单 head `a7d2e5f9c1b3`；来源回填迁移本身是链路节点 `c4f8a1d29b60`）。

不要用 `UPDATE ... SET origin='generated' WHERE origin='mixcut'` 做回滚：回填之后新建的混剪资产也会被改错来源；需要回滚时用第 2 步的备份。

**镜头边界缓存（`d5a9b3c7e104`，ADR-0004）**：迁移只建表
`mixcut_scene_boundaries`（`library_asset_id` 主键、时长、检测器版本、边界 JSON、
状态、错误、计算时间），不写业务数据；`downgrade` 删表（缓存可重算）。

- 检测在 worker 的 `mixcut.scene` job 里执行（单条 subprocess 超时 10 秒）；
  加入剪辑库与素材时长变化会自动入队。
- 历史素材回填先 dry-run 再执行，**只入队、不直接跑 ffmpeg**：

  ```bash
  python -m cli mixcut-scene-backfill            # 输出待回填数量（dry-run）
  python -m cli mixcut-scene-backfill --execute  # 仅入队，由 worker 检测并缓存
  ```

- 无缓存/检测失败/静帧无边界时，建单回退 `start=0`（整条原片或从 0 取的片段），
  不阻塞建单；片段时长与入点只影响成片内容，不影响预估条数/时长区间。

**语音转写缓存（`c1a7d4e92b60`，ADR-0009）**：迁移只建表
`mixcut_asset_transcripts`（复合主键 `library_asset_id + model + model_version +
language`，含状态、文本、句段 JSON、错误与计算时间），不写业务数据；`downgrade`
删表。不做历史回填：开启口播后由 prepare 按候选池逐条建 pending 并入队。缓存行
按模型版本隔离；C1 不自动清理（详见 §10.9）。

**版本分叉检查（必做）**：部署前先对目标库执行 `alembic current`。如果版本号不在本次构建的 `migrations/versions/` 里，停止升级，先确认是否还有其他分支的迁移没有合并进发布版本。

本次分叉已在 2026-12-03 收口并完成最终 head 演练：

- 生产同构副本 `i6c9`（21 条运行时配置、97 条素材）→ `d1e2...`：配置保留，混剪表创建，`alembic check` 无漂移，doctor 0 失败（2 条环境告警）；
- 开发同构副本 `b4c9`（12 条素材、6 张旧工单）→ `d1e2...`：旧数据可升级，`alembic check` 无漂移；
- 开发库已清空旧框架/工单/成片/渲染/审片，保留 12 条素材与类别/标签并升到 `d1e2...`；doctor 的混剪四项全过；
- 空库 CI 锚点往返仍通过；真实数据仍不要跑降级锚点（原因见 §10.6）。

注意：真实数据不要执行 CI 的降级锚点往返。本次在有数据的库上演练时，降级会在主分支旧迁移 `submission_receipts.run_id` 回缩列类型处因现有值超长而失败；这是“只回应用、不降级生产库”的又一理由，见 §10.6。

`doctor` 里的混剪条目：

| 检查 | 含义 |
|---|---|
| `mixcut.ffmpeg` | worker 找不到 ffmpeg → 所有渲染都会失败 |
| `mixcut.projection` | 剪辑库有素材缺投影，列表/搜索会暂时看不到；等周期刷新或手动补 |
| `mixcut.renders` | 超过 15 分钟仍在 rendering；先看 worker，再看启动恢复 |
| `mixcut.temp` | 临时成片条数与占用；INFO，不阻塞上线 |

### 10.2 配置

| 变量 | 建议初始值 | 作用 |
|---|---|---|
| `MIXCUT_MAX_RENDERING_ORDERS_PER_USER` | `2` | 单账号同时渲染工单数，`0` 不限 |
| `MIXCUT_TEMP_STORAGE_LIMIT_MB` | `2048` | 单账号临时成片总大小，`0` 不限 |
| `MIXCUT_RENDER_TIMEOUT_SEC` | `900` | 单条 ffmpeg 超时；队列租约自动多 60 秒 |
| `MIXCUT_FFMPEG_THREADS` | `2` | 限制单条渲染吃满 CPU；`0` 交给 ffmpeg |

混剪范围限制不在 `.env`，而在 OPS「运行时配置 → 混剪」分组：单段候选池上限 5000、手动补充/取消各 500、单段素材最长 30 秒、单条成片最长 90 秒、文件夹深度 8、默认含子树 true；保存后热生效。候选池超限返回 413 与 `count/maxPool/hardCount`；时长上限在选材生成时生效，超出时预估可出条数减少。

「单条成片最长 90 秒」是**护栏**，不是默认值：工单/配方可以自带一个更严的成片时长上限（`limits.cutMaxDurationSec`），但只能收紧 —— 填得比 90 秒大会直接 400（`globalCutMaxDurationSec` 会说明全局值），配方保存与下单走同一道闸（ADR-0002）。要放开长成片，改这里，不要改工单。

存储/归档必须指向生产 MinIO/S3；`/static` 只在本地驱动存在。

### 10.3 灰度验收

1. 建两个产品、产品内目录，把素材归档到产品/目录；确认产品墙和目录树计数正确。
2. 建一个产品无关框架，选产品建单，每段选类别、目录（可选）和标签；确认候选数。
3. 段内手动补充/取消：补充可越过目录/标签但不能越过产品/类别；取消优先；冲突/超限有明确提示。
4. 提交 1 条成片并等待渲染；审片通过，确认成片入库、临时视频被清理。
   - 成片视频权限（ADR-0011）：能看这张混剪任务的人就能看它的成片——owner、`mixcut:order:read:any`、被指派且持 `mixcut:review` 的审片人（含通过后的回放）都可播放；未指派审片人、只有 `mixcut:order:read` 的非归属用户仍 403。已通过成片从资产库存档读，不查资产库 ACL。
5. 同款再下单：默认沿用原产品，改成另一个产品后确认目录/补充/取消被清空，类别/标签保留；能再次出片。

**取消语义（ADR-0007）**：取消与在飞渲染用 order 行锁串行。取消先到 → 后台渲染完成后丢弃结果并立即删除本次临时文件，订单保持已废弃；渲染先完成 → 取消返回 409，不改状态、不删成片。取消后不会再有新的待审/失败终态。
6. 素材库验证拖拽、`Ctrl+C/X/V`、同目录重复粘贴跳过、跨产品粘贴、删除引用不影响原片/历史工单。
7. OPS 把单段池上限调低，确认 estimate 返回 413 和收窄计数；恢复默认后 estimate 正常。
8. 检查 `/metrics` 中 `jobs_processed_total{name="mixcut.render",outcome="ok"}` 增长。

### 10.4 监控

```promql
# 渲染失败/超时速率
sum(rate(jobs_processed_total{name="mixcut.render",outcome=~"error|timeout"}[5m]))
# 渲染 P95 耗时
histogram_quantile(0.95, sum by (le)
  (rate(job_duration_seconds_bucket{name="mixcut.render"}[5m])))
# worker 是否整体卡住（长期等于并发数）
max(worker_jobs_in_flight)
```

数据库侧可用：

```sql
-- 超过 15 分钟仍在渲染
select count(*) from mixcut_renders
where status = 'rendering' and updated_at < now() - interval '15 minutes';

-- 临时成片占用
select count(*), coalesce(sum(temp_size_bytes), 0)
from mixcut_renders where temp_key <> '';

-- 投影缺口
select count(*) from mixcut_assets ma
left join mixcut_asset_projections p on p.library_asset_id = ma.library_asset_id
where p.library_asset_id is null;
```

### 10.5 故障处理

- **渲染卡住**：worker 重启会走启动恢复，把 `rendering` 置为失败；反复出现先查 worker 进程与队列积压。
- **临时存储超限**：让用户先审片/取消；`mixcut.tmp.gc` 每小时清 24 小时以上的残留。
- **投影缺失**：等 `mixcut.projection.refresh`，或重启带 worker 的实例触发 `immediate` 刷新。
- **失败原因**：看 `mixcut_renders.error_code / error`；`RENDER_TEMP_QUOTA` 是配额，`RENDER_FAILED` 是 ffmpeg/素材。

### 10.6 回滚

优先**只回滚应用版本，不降级数据库**：合并后的库对旧应用只多出混剪表/列，旧版本不读写它们，直接切回旧版本最安全。
不要在存有真实数据的库上执行 CI 的降级锚点：主线更早的迁移会回缩列类型，现有数据可能直接让 `ALTER TABLE` 失败。本次演练就在 `submission_receipts.run_id` 上复现了 `value too long for varchar(32)`。
只有确认要删除混剪数据时才执行 `alembic downgrade`；这会删表，先备份并停 worker。合并图有两个父节点，**不要试图用一条 `downgrade i6c9` 同时收干净**；没有明确删数据需求时，保留新库、只回应用。

### 10.7 已知边界

- 暂未引入 Windows Job Object / cgroup 级内存与进程数硬限制；当前依靠 `MIXCUT_FFMPEG_THREADS`、渲染总超时、worker 并发、单账号工单与临时存储配额。出现单条异常媒体把 worker 内存/CPU 拖垮时，再补 OS 级隔离。
- 审片人目录仍按「用户 × 有效权限」遍历；用户规模上千或下拉明显变慢时再做权限投影/缓存。
- v1 旧框架/工单：开发库已在 07 清场；生产本无混剪数据。旧行在列表/详情会回退为空段配置，编辑/重做会以「配置版本过旧」失败，升级后不应保留旧数据。
- 归档产品：新建工单拒绝归档产品；同款复用通过 `reuseOrderId` 允许归档。产品硬删守卫包含素材、目录和工单引用，被引用时只能归档。
- 02 的产品/文件夹 6 个写端点仍无 mock 路由；mock/design QA 模式下这些写操作会失败，真实后端验收不受影响。
- 03/04/05 的少量反馈精度问题（413 收窄信息在部分页面未展示、归档产品草稿显示“未选择”、目录下拉在窄屏可能被裁切、部分测试断言偏弱）已知，不阻塞上线，随后续批次清理。
- 浏览器验收覆盖桌面 1600 宽：建产品/目录/归档、拖拽/剪贴板/同目录去重/跨产品粘贴、建单→渲染→审片→复用、OPS 限流；移动端和键盘焦点未做穷举。

### 10.8 AI 分类上线与回退

**本节发布时的 head**：`e4b1c9a72d38`（分类任务与逐条建议两张表，现为历史节点）。它下面一级 `a7c3e9f12b84`
只把素材类别放宽为可空（「未分类」），**升级路径不写任何业务数据**。
当前单 head 已前进到 `a7d2e5f9c1b3`（组合签名 + 视觉六档；此前为提交容量锁、渲染错误详情、语音转写缓存、镜头边界缓存与旧画面扰动，见 §10.1）；部署前的
`alembic current` 应按 §10.1 的版本分叉检查执行，`alembic upgrade head` 后为
`a7d2e5f9c1b3`；随后 `alembic check`、`app doctor --strict`。

**权限**：分类是逐条付费调用（单次选择最多 50 条，后台每批 10 条自动分批），权限与「管理剪辑素材」分开。发起 / 取消 / 重试 /
应用建议需要 `mixcut:asset:classify`；读取任务历史与建议需要 `mixcut:asset:read`
**或** `mixcut:asset:classify` 任一。没有分类权限时批量入口仍然可见但禁用并写明
所需权限；两种读权限都没有时「分类任务历史」入口不渲染。LLM 配置页的「素材分类
测试」页签受既有 LLM 配置管理权限控制，测试不写素材库。

**模型与配置**：生产分类只接受在 LLM 配置页标记了「视频」能力的模型；任务发起时
冻结模型、提示词版本与参数快照，之后改配置只影响新任务。生产配置（模型、
system prompt、温度、max tokens、单次超时、总预算、额外参数）在 LLM 配置页显式
保存后热生效，保存时会再校验一次「视频能力」。

**输入限制（全局，首版不按模型覆盖）**：

- 只处理**视频**素材；原片 ≤ **50MB**、时长 ≤ **30 秒**，超限在发出请求前拒绝；
- 整段视频以 **base64 data URL 内联**发送（不抽帧、不压缩、不用 File ID）；
- 供应商适配层当前只实现 `video/mp4`，`.mov` / `.webm` / `.mkv` 会被明确拒绝，
  不会静默转码；
- 网关对请求体或视频 token 的上限更小时，按供应商错误原样展示并计入该条失败；
- 单次选择与应用建议均最多 **50 条**；后台按每批 **10 条**自动分批，每个 job 只处理自己那 10 条区间（job 超时按 10 条计算，不再按总量计算）。

**失败与超时**：连接没建立（请求未发出、不计费）自动重试一次；其余失败（读超时、
5xx、429、解析失败）**不自动重试**，由用户显式重试单条。worker 重启会做一次启动
恢复；此外每分钟一轮的周期巡检会把「超过阈值仍在 running」的任务与建议判为失败，
未开始的建议一并失败，**绝不自动重发**（那次请求可能已经计费）。阈值分两层：
单条建议按「单条预算 + 60 秒」；任务按「批数 × 单批超时」（50 条任务 = 5 ×（预算×10+60）秒，
不能用「总条数 × 预算 + 60」——那会少算每批的收尾余量）。巡检只按
「阈值 + 最后更新时间」判死，正常在途的那一条不会被误伤。

```sql
-- 巡检每分钟收口一次：这里的计数长期 > 0 说明 worker 整体卡住或队列没在消费
select count(*) from mixcut_classification_tasks
where status in ('queued', 'running') and updated_at < now() - interval '5 minutes';

-- 建议层面的同一件事：running 会占住素材，让这条素材无法重新分类
select count(*) from mixcut_classification_suggestions
where status = 'running' and updated_at < now() - interval '5 minutes';
```

**回退是两段有损操作**：

- `a7c3e9f12b84` 的 downgrade 要把类别收回 NOT NULL，会把**未分类素材回填**到
  排序最靠前的类别（一个类别都没有时兜底建「前段」）——「未分类」这一状态在旧
  结构里不存在；
- `e4b1c9a72d38` 的 downgrade 直接**删除**分类任务/建议表，并去掉素材上的分类
  版本列——待审核的建议、token 用量与应用轨迹都会丢。

所以要降级，先停 worker，导出 `mixcut_classification_tasks` /
`mixcut_classification_suggestions` 以及素材当前的类别与分类版本，再整库备份，
最后才 `alembic downgrade`。没有明确删数据需求时，只回应用版本（旧版本不读这些
表/列）。

### 10.9 语音转写（ASR）

口播去重（C，ADR-0009/0010）默认关闭；`dedupe.voiceover` 三档：`off` 关闭、
`standard`（0.85、2 句窗口、6 字）、`strict`（0.80、2 句窗口、5 字）。旧配置的
bool `true` 自动按 `standard`、`false`/缺省按 `off` 读取（入参兼容旧 bool，出参
始终是三档字符串）；阈值随请求传递，不改全局配置。strict 只用现有样本验证跑通、
未扩样，不构成跨题材承诺。开启后由 prepare 异步转写并缓存，create 只使用
已转写素材，estimate 只读缓存并提示；`voiceover=off` 时 prepare 返回
`enabled=false`，不解析池、不入队。prepare 端点为
`POST /mixcut/orders/voiceover-prepare`，权限复用 `mixcut:order:create`，不新增
权限点。候选池默认最多 200 条唯一原片（`MIXCUT_VOICEOVER_MAX_ASSETS`），超限
返回 400；依赖/模型不可用时开启口播或自动字幕的 prepare 返回 503（fail-closed）。
自动字幕（ADR-0016）复用同一 ASR 缓存与 prepare 端点；启用条件为「口播去重 ≠ off 或 自动字幕开」；渲染只读缓存（不跑 ASR）；有音轨且未静音的 pick 缺转写时渲染失败并提示重新准备；候选池上限（200）与模型/依赖前置同口播。

审片与烧录（ADR-0017）：自动转写不再提供手动「准备语音转写」面板——`estimate` 未就绪时按候选池签名自动触发一次（失败可重试）；`review` 渲染不烧字幕并写 `mixcut_cuts.subtitle_cues`，审片页查看无字幕成片并逐句编辑文本（时间点固定，仅待审可改；权限 owner / 审片人 / read:any，审批仍仅审片人）；审片通过后 `final` 渲染二次编码烧录并入库，失败错误码为 `FINALIZE_FAILED`；重试保留编辑文本、重做重生。待审 / 待烧录的 review 临时成片 24h 内不清，最长 7 天。

**口播词表（只读）**：`GET /api/v1/mixcut/voiceover-terms` 返回「错误形式 →
正确形式 → 备注」的静态列表（`api/src/modules/mixcut/voiceover_terms.py` 的
不可变 tuple），无 DB、无编辑/CRUD/版本化、无副作用。权限复用 any-of
`mixcut:framework:read` / `mixcut:order:create` / `model_driver:config:read`
（`page:ops` 是页面码，不作接口码），不新增权限点。词表**只展示**：不参与判重、
不写入 ASR prompt；歧义项备注「待确认」，不要据此做全局自动替换。Ops 页在
「任务中心标签维度」之后以只读三列表格展示（加载/错误/空态，无编辑入口）；
停用/回滚 C5 只需移除该区块，后端只读端点可保留。

**模型分发与离线**：

- 安装可选依赖（版本由 `api/pyproject.toml` 的 `asr` extra 锁定）：
  `.venv/Scripts/python.exe -m pip install -e ".[asr]"`，即
  `faster-whisper==1.2.1`、`av==15.1.0`、`opencc-python-reimplemented==0.1.7`。
- 模型不随仓库分发。默认 `ASR_MODEL=small`（约 464MB）；`medium` 可选但更大、
  更慢。生产把模型放到本机可读目录，设置 `ASR_MODEL_ROOT` 与
  `HF_HUB_OFFLINE=1`，避免运行时联网拉取。
- `ASR_PROVIDER=local`（默认）；`ASR_PROVIDER=off` 或模型路径不存在时，开启口播或自动字幕
  的 prepare 明确 503，不静默产出空文本。

**CPU 与并发**：

- 默认 `ASR_CPU_THREADS=8`、`ASR_MAX_CONCURRENCY=1`、`ASR_DEVICE=cpu`、
  `ASR_COMPUTE_TYPE=int8`；模型在进程内懒加载并复用。
- ASR 与渲染共用 worker 进程；同一进程内 ASR 并发受 `ASR_MAX_CONCURRENCY`
  限制。机器同时跑 ffmpeg 时按 CPU 余量下调 `ASR_CPU_THREADS`，不要盲目提高
  并发，否则会拖慢渲染。

**成本粗估**：prepare 只入队，接口本身快速返回；转写按候选池逐条串行执行。
200 条 × 15 秒音频按 RTF 0.2–0.7 粗估约 **15–35 分钟**（模型加载、音频长度、
并发与机器性能另计）。这是量级估算，不是实测承诺；首次上线按小样本记录实际
RTF/耗时，再决定是否提高并发。

**失败、重试与 stale running**：

- `mixcut.transcribe` job 的 `max_attempts=1`，失败落 `failed`，不向队列重抛；
  用户在准备面板点「重试失败」时带 `retryFailed=true`，服务端把 failed 行重置
  pending 并重新入队，成功/进行中的行不变。
- `running` 超过 `ASR_TIMEOUT_SEC + 120` 视为陈旧：worker 领取同幂等键时可以把
  陈旧 running 重置后重新抢占；进程启动恢复
  （`recover_interrupted_transcripts`）会把陈旧的 running 判为 `failed`，错误为
  「worker 中断，请重试」，**不自动重发**。
- prepare 对 pending/running 行会用同幂等键补投；重复 POST 不会重复转写。

**缓存清理**：

- `mixcut_asset_transcripts` 按 `(library_asset_id, model, model_version,
  language)` 隔离；模型/精度/beam/vad/包版本变化会产生新键。
- **C1 不自动清理**：成功、失败与旧版本行都保留，便于审计和复现。需要回收时先
  备份，再按版本/时间人工清理；不要在有转写 job 或 worker 运行时直接删表/删行。
- 回滚只需 `dedupe.voiceover="off"`（旧 bool `false` 仍兼容）并隐藏前端入口；停止
  prepare/enqueue 即停止新增 ASR 成本，缓存表可保留，不需要降级迁移。

发布前置的安装、离线模型、配置与小样本冒烟见
`docs/MIXCUT_RELEASE_CHECKLIST_2026-12-09.md` §6.2；standard 档阈值已由 C0e 复验并
冻结为首版默认（0.85/2 句/6 字），strict 档（0.80/5 字）只用现有样本验证跑通、
未扩样。验证仅覆盖单品类 20 条样本（内衣广告）；通用 CTA 误报已知，首版不做
白名单。

### 10.10 组合唯一去重与视觉扰动六档（ADR-0014）

**迁移**：`a7d2e5f9c1b3`（父 `f4a1c8d70b29`）。给 `mixcut_cuts` 加 nullable
`combo_signature` 与部分唯一索引 `(order_id, combo_signature)`（条件
`combo_signature IS NOT NULL AND status != 'discarded'`），并把
`mixcut_cut_assets` 唯一约束由 `(cut_id, asset_id)` 换成 `(cut_id, segment_key)`。
**不回填**旧 cuts 的签名（历史工单可能已有重复集合）；旧行 NULL 不受索引约束，
生成时从 picks 现场计算签名参与比较。

**行为口径**：

- 同一工单内两条成片的 assetId 集合不能相同（顺序/段位不算差异）；同一成片内
  同一素材同一起始与区间不能重复（不同入点允许；时长未知保守禁止）。
- `assetMaxUsesPerOrder` 默认 **0 = 不限**，1–50 为工单内上限，按 pick 次数累计
  （同一成片内出现两次算 2 次）。旧框架/工单的显式 1 保留，不自动迁移。
- 默认按段轮换（ADR-0020）：同一段位优先选本批使用次数最少的素材（同次数随机）；
  池子够时全部用上，不够时均匀重复（如 3 条出 5 条 → 2/2/1）；重做时参考同单其它未废弃成片。
  被组合唯一/同区间/口播去重挡住时关闭轮换偏好兜底重试；cap 硬上限不变。
- `dedupe.visualLevel` 六档：无/最弱/弱/中/强/最强 = 最强幅度的 0/20/40/60/80/100%；
  `none` 不生成 effects、不加速；新生成 `effects.version=2`。旧 `visual=true` 读成
  最强、`false`/缺省读成无；旧 `overlap` 仅兼容解析、不再限制选材。
- retry 复用已落库 effects 与 picks；create/update/remake 按当前档位重新生成。
- 冲突沿用 40995，`details.reason` 说明「组合」「同区间」或「口播去重」；
  无新权限/端点/错误码。

**回滚**：

- 只回应用：旧代码忽略 `combo_signature`/`visualLevel`；旧代码每段只插一条
  cut_asset，对新 `(cut_id, segment_key)` 约束兼容。
- `alembic downgrade` 会删索引与 `combo_signature` 列，但**保留**新唯一约束；
  要彻底回到旧 schema 需先清理同 cut 同素材多段行（见 ADR-0014 §5）。
- 已生成 cuts 的 effects/speed 已落库，回代码不会撤销；要 1x/无扰动需 remake。

发布前置冒烟见 `docs/MIXCUT_RELEASE_CHECKLIST_2026-12-09.md` §2/§7（2026-12-09 清单）。

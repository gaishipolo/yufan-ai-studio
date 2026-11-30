# LLM 配置与基础设施深审（llm_config + infra/llm）

## 1. 范围与边界

- 审查单元：`api/src/modules/llm_config`（7 文件 / 1335 行）+ `api/src/infra/llm`（5 文件 / 598 行），逐行读完
  `store.py`、`router.py`、`migration.py`、`schema.py`、`cli.py`、`permissions.py`、`base.py`、`client.py`、
  `providers/source.py`、`providers/openai_compatible.py` 及两个 `__init__.py`。
- 测试：`test_llm_config_store.py`、`test_llm_config_router.py`、`test_llm_client.py`（`test_bailian_provider.py`
  属 model_driver，仅用于确认 `http_errors`/`credentials` 口径来源）。
- 口径对照（只读，不计入本单元责任）：`core/config.py`（`ENV_FILE` 可被 `SETTINGS_ENV_FILE` 覆盖）、
  `infra/env_lock.py`、`env_settings.py`、`credentials.py`、`http_errors.py`、`model_driver/runtime_config.py`、
  `.env.example`、生成的 `api/docs/openapi.json`、`studio/src/entities/llm/api/llm-config.api.ts`。
- 未做：不跑测试、不构建、不改代码、不读前端页面组件、不连真实供应商。
- 依赖方向：`infra.llm` 不 import 业务模块；`modules/llm_config`、`template_pack/randomness.py:50` 单向指向
  `infra.llm`，成立。**但模块内跨文件 import 私有名**：`router.py:40-41` 引 `store._validate_base_url/_validate_value`，
  `migration.py:33-48` 引 `store` 的 `_LINE_RE/_atomic_write/_encode_chain/_encode_models/_fingerprint/_mask/_parse_models/_replace_lines/_validate_value`。

## 2. 结论摘要

- 计数：**High 2 / Medium 7 / Low 7**。
- 最重三条：① 改名按 env 键**前缀**匹配，会把同前缀兄弟供应商整组键搬走（静默配置损坏）；
  ② 删除只删 3 个键，同名重建时空密钥复用旧密钥并对新网关发出（密钥发给未授权主体）；
  ③ 降级链里"配置缺失的那家"抛未标记 `provider_scoped` 的 400，链不跳过（与项目不变量相反）。
- B4：**成立**，但"owner 放 `source.py`"需修正为"语法层（模型表 + 链解析/编码）下沉 `source.py`，
  `openai_compatible` 只做 runtime 适配"；目前链语法有 3–5 份手写实现且上限/前缀规则互相漂移。
- 总体：写路径的锁、原子写、脱敏与 fallback 注释纪律明显高于仓库均值；缺陷集中在"前缀字符串代替名字解析"、
  "校验发生在锁外"、"同一语法多份实现"三处同源问题。

## 3. 发现

### H1 供应商改名把同前缀兄弟供应商的 env 键整组搬走（静默配置损坏）

- 证据：`migration.py:144-154`（`old_prefix = f"LLM_{old_name.upper()}_"`；`old_keys = [k for k in values if k.startswith(old_prefix)]`；
  `conflicts = [k for k in (*values, *os.environ) if k.startswith(new_prefix)]`）、`migration.py:165-171`（按
  `suffix = key[len(old_prefix):]` 生成新键）、`migration.py:177-184`（删行同样 `startswith(old_prefix)`）。
- 触发：存在 `alpha` 与 `alpha_two`（`LLM_ALPHA_TWO_*` 也以 `LLM_ALPHA_` 开头），执行
  `POST /llm-config/providers/alpha/rename {"name":"beta"}`。
- 后果：`LLM_ALPHA_TWO_*` 三个键变成 `LLM_BETA_TWO_*`，`alpha_two` 从配置页消失（`discover_provider_names` 依赖
  `_BASE_URL`），凭空出现带别人密钥的 `beta_two`；审计只记 `alpha → beta`（`router.py:207-217`），无线索。
  反向同样坏：目标名 `beta` 被既有的 `beta_two` 判成"已存在"（`migration.py:152-154`），`primary`+`primary_backup`
  从此既不能改名也不能迁移（`migration.py:238` 同一判定）。兄弟来自环境变量时还会报"这些项由进程环境变量提供"
  并列出无关键名（`migration.py:149-151`）。
- 最小修法归属：`migration.py` 增 `provider_name_of(key)`（`^LLM_([A-Z0-9_]+?)_(BASE_URL|API_KEY|MODELS|MODEL|TIMEOUT_SEC)$`
  再回比 `name.lower()`），搬键/查冲突/删行三处共用；冲突判定改为"解析出的名字相等"。
- 验证：新增 `alpha`+`alpha_two` 用例，断言改名前三键原样、`beta_two` 不存在；目标名等于既有兄弟名时拒绝。
- **状态（2026-11-29）**：已修复（此前批次）。改名/删行/冲突判定统一按 `all_keys_of(name)` 精确键，`alpha` 与 `alpha_two` 不再互相搬键。

### H2 删除供应商只删 3 个键，残留 MODEL/TIMEOUT 被同名重建继承

- 证据：`store.py:391-401`（`keys = set(keys_of(name))`，而 `keys_of` 只给 `_BASE_URL/_API_KEY/_MODELS`：
  `source.py:55-58`）、`store.py:404-408`（按这 3 键删行）。
- 触发：删掉供应商 `x`（`LLM_X_MODEL`、`LLM_X_TIMEOUT_SEC` 残留）；随后新建同名 `x`、网关改成另一家域名。
- 后果：新供应商静默继承旧 `MODEL`/`TIMEOUT_SEC`（旧 600s 超时跟过去）；删除后想再 `rename`/`migrate` 到 `x`
  会因残留键判"已存在"（`migration.py:152,238`）。
- 复现边界（2026-11-29 修复时核对）：`_API_KEY` 本就在删除名单内，"旧密钥发到新网关"未复现；
  已确认的缺陷是删除名单不完整与残留键继承。
- 最小修法归属：`store.delete_provider`，删除名单改为"按供应商名解析出的全部键"。
- 验证：删除后断言 5 个键一个不剩；同名重建 + 空密钥断言 `api_key_configured is False`，且无旧 `MODEL`/`TIMEOUT_SEC`。
- **状态（2026-11-29）**：已修复（此前批次）。`delete_provider` 删除 `all_keys_of(name)` 的全部键（含 MODEL/TIMEOUT/CHAIN 清理）。

### M1 降级链里"配置缺失/坏模型表"的供应商不降级，整条链停住

- 证据：`openai_compatible.py:147-156`（缺 `BASE_URL`、坏 `MODELS` 抛裸 `BadRequest`，无 `provider_scoped`）、
  `client.py:409`（`_complete_one` 在构造 client 前调 `load_provider`）、`client.py:369-375`（`_should_fallback` 只认
  `provider_scoped`/`Unauthorized|Forbidden|RateLimited`/`UpstreamError!=408`/`ConnectError|ConnectTimeout`）。
- 触发：链 `["minimax/flash","primary/qwen"]`，`minimax` 的 `BASE_URL` 被清空或 `MODELS` 是坏 JSON，`primary` 健康。
- 后果：`llm/default` 直接 400「未配置」，而不变量要求 provider-scoped 失败可降级；同一请求在 client 内部
  （`client.py:159-178`）却会被标 provider-scoped，路径不同结论不同。
- 最小修法归属：`client.py::_complete_one` 给 `load_provider` 的 400 打 `provider_scoped`（或 `load_provider` 自带标记）。
- 验证：`minimax` 只配 `MODELS` 不配 `BASE_URL`，断言降级到 `primary`。
- **状态（2026-11-29）**：已修复。`_complete_one` 把 `load_provider` 的 `BadRequest` 标成 provider-scoped，链会跳过该供应商；回归覆盖缺 BASE_URL 仍降级。

### M2 平台 id 前缀非法时 `ValueError` 直穿成 500（不是 400）

- 证据：`client.py:409`（`provider_of(platform_id)` 无包装）→ `source.py:155-166`（无 `/`、`llm/*`、非法前缀均
  `raise ValueError`）→ `client.py:470-474`（`_should_fallback(ValueError) is False`，原样 `raise`）。
- 触发：`POST /template-specs/debug/settings` 存 `model="gpt-4"`（`template_pack/random_settings.py:114` 只 `strip()`），
  随后随机改写调用；或 env 手写 `LLM_MODEL_CHAIN=["qwen-plus"]`。
- 后果：500「服务器内部错误」，运维看不到"必须带供应商前缀"；`base.py:39-45`、`client.py:303` 的注释都宣称 400。
- 最小修法归属：`client.py::_complete_one` 捕获 `ValueError` 转 `BadRequest`（链上下文再标 provider-scoped）。
- 验证：`complete(LlmRequest(model="gpt-4"))` 断言 `BadRequest`；链内非法项断言降级/400 而非 500。
- **状态（2026-11-29）**：已修复。`_complete_one` 把 `provider_of` 的 `ValueError` 转成 `BadRequest("模型 id 不合法：…")`；回归 `complete(model="gpt-4")` 得 400。

### M3 迁移写出运行时不接受的模型链（无 `MAX_CHAIN`），且迁移自称成功

- 证据：`migration.py:93-124`（`_rewrite_chain_for_migration` 自行 `json.loads` + 逐项校验，**无长度上限**）
  vs `openai_compatible.py:125-126`（运行时 ≤`MAX_CHAIN=20`）与 `store.py:358-359`（写路径同样 ≤20）。
- 触发：旧 `LLM_MODEL_CHAIN` 有 21–100 项，执行 `app llm-migrate-default --name primary`。
- 后果：打印"已迁移"且旧 `LLM_*` 键已删（`migration.py:309-316`），但此后 `model_chain_ids()` 每次抛
  "最多 20 个"→ 配置页 `model_chain_error` 常驻、`llm/default` 全链路 400，且难以回到迁移前。
- 最小修法归属：`migration.py` 复用统一校验（见 §6），超长链要么截断要么报错且**不落盘**。
- 验证：21 项链断言迁移抛错且 `.env` 未改；或断言迁移结果链长 ≤20。
- **状态（2026-11-29）**：已修复。`_rewrite_chain_for_migration` 复用 `MAX_CHAIN`，超长直接抛错（不落盘、不删旧键）；回归 21 项链。

### M4 usage 字段畸形时，已计费的 200 响应被吞成 500

- 证据：`client.py:242-246`（`int(raw.get("prompt_tokens") or 0)` 无类型保护）、`client.py:351`（`_parse_response` 在 `try` 外调用）。
- 触发：网关返回 `{"usage":{"prompt_tokens":"n/a"}}` 或 `{"usage":{"total_tokens":{"n":1}}}`。
- 后果：`ValueError`/`TypeError` 逃出 `complete` → 500；请求已送达且可能计费，而链因"非 AppError 非 ConnectError"不降级。
  本可以只丢 usage。
- 最小修法归属：`client.py::_parse_usage` 改 `_int_or_zero()`。
- 验证：mock 字符串/对象/负数，断言 `usage=0` 而无异常。
- **状态（2026-11-29）**：已修复。usage 三项走 `_int_or_zero`（非 int / 异常 / 负数一律 0），200 响应不再因畸形字段变 500。

### M5 改名/迁移的校验在写锁之外（TOCTOU），可被并发保存覆盖

- 证据：`migration.py:143-175`（读值、算 `changes`、判冲突全在锁外），`migration.py:176-185` 才进 `env_write_lock()`
  并重读 `lines`；对照组 `store.py:288-293`、`store.py:373-384` 把读-改-写与成员复核放进锁内。
- 触发：A 改名 `minimax → minimax2`（已校验未持锁），B 同时给 `minimax` 保存新模型表。
- 后果：A 用旧快照覆盖 `LLM_MINIMAX*`（B 的新表丢失并被搬到 `minimax2` 下），两边都返回 200；
  两个改名可同时通过冲突检查（`migration.py:152`），后者覆盖前者。
- 最小修法归属：`migration.py`，读值/冲突/模型重写全部挪进锁内并在锁内复核。
- 验证：仿 `test_llm_config_store.py:478-498` 的锁 spy，断言 `read_file_values` 在 `env_write_lock` 内被调用；
  两线程真锁用例断言最终模型表不回滚。
- **状态（2026-11-29）**：已修复（此前批次）。改名校验与写入同锁，落盘前复核并发漂移。

### M6 `/models` 拉取绕开 client 适配层：无 transport seam、固定 20s、错误分类与 `/test` 分叉

- 证据：`router.py:276-285`（直接 `httpx.AsyncClient(timeout=20, trust_env=False)` + 手拼 `GET {base_url}/models`
  与 `Authorization`），对照 `client.py:150-157`（自建 client 的唯一入口，注释明说"测试要注入 transport"）、
  `client.py:330-344`（401/403/429 走 `_STATUS_MAP`）。
- 后果：① 无 HTTP 层测试可写，目前只有 `_fetch_target` 纯函数用例（`test_llm_config_router.py:51-82`），
  鉴权头与 URL 拼接零覆盖；② `LLM_<N>_TIMEOUT_SEC=300` 时 `/models` 仍 20s 断（慢网关/大模型表失败），超时口径不同源；
  ③ 上游 401 在 `/models` 变 400，在 `/test` 是 401，同一网关两种码；④ 返回条数无上限（`router.py:289-293`）。
- 最小修法归属：`infra/llm` 增 `list_models()`（与 `complete` 同层的 adapter），router 只留参数与审计。
- 验证：`MockTransport` 断言 `/models` 的 URL、`Authorization`、401→`Unauthorized`、超时取自 `LLM_<N>_TIMEOUT_SEC`。
- **状态（2026-11-29）**：已修复（此前批次）。`/models` 拉取收进客户端适配层（可注入 transport），错误分类与 `/test` 同口径。

### M7 模型链/模型表语法有 3–5 份实现，上限与合法性判定互相漂移

- 证据（链）：`store.py:343-360`（禁 `llm/default`、禁 `llm/*`、查重、≤`MAX_CHAIN`，**不校验前缀**）、
  `openai_compatible.py:95-127`（同规则再写一遍，也不校验前缀）、`migration.py:93-124`（第三份，且**会**给无前缀
  id 补 `target/…`、**无**长度上限）、`migration.py:76-90`（`_renamed_chain` 第四处链改写）。
  证据（模型表）：`source.py:61-89`（`parse_model_entries`）vs `store.py:113-127`（`_parse_models` 加"必须 `[` 开头"）
  vs `openai_compatible.py:164-174`（`load_provider` 再逐项 `normalize_model_id` + 查重）。
- 后果：已具体化为 M1/M2/M3；"链项是否必须带供应商前缀"三处答案不同，导致同一条手写链"页面能存、迁移能过、运行时 500"。
- 最小修法归属：见 §6。
- 验证：对"无前缀 / `llm/*` / `llm/default` / 重复 / 超长 / 跨供应商前缀"六种输入写参数化用例，
  在 store、migration、runtime 三入口断言同一异常类型与同一文案。
- **状态（2026-11-30）**：**定稿接受**。链语法已收口到 `normalize_model_chain`；模型表由保存侧保证前缀，运行侧只读，不再重复校验。

### L1 密钥掩码保留首尾各 4 位、指纹只有 32 bit

- 证据：`store.py:78-84`（`len<=8` 全遮，否则 `前4***后4`）、`store.py:74-75`（sha256 截 8 hex）、`store.py:177`、`schema.py:29-31`。
- 后果：9 位密钥露出 8 位；低熵密钥（自建网关短 token）可用 32 bit 指纹离线穷举。`permissions.py:25-30` 未提示指纹可作预言机。
- 最小修法归属：`store.py`（阈值 ≥16、指纹改 HMAC(server salt) 或加长），并同步权限点描述。
- 验证：9/12/16 位密钥的掩码断言 + 指纹长度断言。
- **状态（2026-11-29）**：已修复（此前批次）。掩码收窄为前 2 + `***` + 后 2，短于 8 位全遮；指纹仍只用于「是否换过」。

### L2 返回体的 `source`/指纹可能不代表生效值

- 证据：`store.py:321-323`（只对 `changes` 里的键查 env 覆盖，`api_key` 留空时 `key_key` 不在 `changes`）、
  `store.py:330-340`（`final_key` 读 `.env`、`source` 硬编码 `"env_file"`），而运行时 `effective()` 是 env 优先（`source.py:117-124`）。
- 后果：`LLM_X_API_KEY` 由环境变量提供时，页面显示的是 `.env` 旧密钥的指纹；运维据此判断"密钥没换"，实际调用用的是另一把。
- 最小修法归属：`store.py` 用 `effective()` 算 `final_key` 与 `source`。
- 验证：env 与 `.env` 放两把不同密钥，断言指纹对应 env 那把。
- **状态（2026-11-29）**：已修复。保存回执用 `provider_source.effective()` 计算生效密钥与 `source`；回归用例 env 放 `env-key`、`.env` 放 `file-key`，断言指纹属于前者。

### L3 原子写把 `.env` 权限改成 0600，且无目录 fsync

- 证据：`store.py:435-448`（`mkstemp` 默认 0600 → `os.replace`）；`model_driver/runtime_config.py` 内是同一模式。
- 后果：POSIX 上首次页面保存后 `.env` 由 0644/root 变成 0600/服务进程属主，备份脚本或只读 sidecar 突然读不到；
  崩溃在 `fsync` 与 `replace` 之间时目录项可能未落盘（Windows 不受影响）。
- 最小修法归属：`store.py`（保留原 `st_mode` + 目录 fsync，或与 runtime_config 合并成一处工具）。
- 验证：POSIX 用例断言保存前后 `st_mode` 不变。
- **状态（2026-11-29）**：已修复。新增 `infra/atomic_file.py::atomic_write_text`：保留原文件权限、POSIX 上 fsync 目录项；LLM store 与 model-driver runtime_config 都改调它，重复实现删除。POSIX 用例断言 0644 不变（Windows 跳过）。

### L4 `/test` 契约是 `ApiResponse[dict]`，前端只能手写类型

- 证据：`router.py:306-311`、生成物 `api/docs/openapi.json` 的 `/llm-config/providers/{name}/test` →
  `ApiResponse_dict_`（`data` 为 `additionalProperties: true` 自由对象）、`llm-config.api.ts:28-30` 手写 `Record<string, unknown>`。
- 后果：`model/finishReason/text/promptTokens/completionTokens` 无 schema 约束，后端改名前端不红，字段缺失只在运行时发现。
- 最小修法归属：`schema.py` + `router.py` 增 `ProviderTestOut`，重导契约。
- 验证：`openapi.json` 该路径指向具体 schema；前端删除手写类型改引生成类型。
- **状态（2026-11-29）**：已修复。新增 `ProviderTestOut`，`/test` 返回该类型；契约四份已重导，前端 `llmConfigApi.test` 改引生成类型并通过 typecheck。

### L5 降级日志不带原因

- 证据：`client.py:475-479` 只记 `type(exc).__name__`，不记 message 与 `upstream_status`。
- 后果：线上"为什么降级"只能猜（401 与 5xx 都只显示异常类名），而 `_redact`（`client.py:189-192`）已保证正文可安全出站。
- 最小修法归属：`client.py`（日志加 `provider_scoped`、`upstream_status`、脱敏 message）。
- 验证：断言 `logger.warning` 的参数包含状态。
- **状态（2026-11-29）**：已修复。降级日志带异常类型、`upstream_status` 与脱敏后的 message（≤200 字）；429 用例用 caplog 断言原因可见。

### L6 `LLM_<N>_TIMEOUT_SEC` 无上限；`/test`、`/models` 无总预算

- 证据：`source.py:188-197`（只校验 `>0`）、`router.py:332-336`（`/test` 用 `config.timeout_sec` 单发）、`router.py:276`（`/models` 固定 20s）；
  总预算机制（`client.py:383-400`）只服务链式调用。
- 后果：`LLM_X_TIMEOUT_SEC=86400` 能存能跑，配置页一次"测试"可把一个请求挂一天（有 rate_limit 但无总时限）。
- 最小修法归属：`source.py` 加上限（如 ≤600），`router.py` 的 `/test` 传 `deadline`。
- 验证：`provider_config` 对 `0`、`-1`、`1e9` 的断言。
- **状态（2026-11-29）**：已修复。timeout 上限 600 秒；`/test` 传 `deadline = 现在 + min(timeout, 30)`，连通检查不会被一个超长配置挂住。单测覆盖 86400 被拒。

### L7 `.env` 路径常量在 store 与 source 各有一份，测试只 patch 一份

- 证据：`store.py:58` 与 `source.py:35` 各写 `_ENV_PATH = Path(ENV_FILE)`；`test_llm_client.py:507` 只 patch `source._ENV_PATH`，
  而 `test_llm_config_store.py:30-46` 直接写 `Path(ENV_FILE)`（靠 conftest 的 `SETTINGS_ENV_FILE` 才不污染真实 `api/.env`）。
- 后果：今天靠"两处同源"侥幸一致；任一处改成可注入路径，就会出现"写这个文件、读那个文件"（正是 `source.py:9-10`
  记录的事故类型），而私有名跨文件 import 会把分叉藏得更深。
- 最小修法归属：`source.py` 导出唯一 `env_path()`/`read_lines`，store 只调它。
- 验证：只 patch `source` 一处即可让 store 写入落到临时目录。
- **状态（2026-11-29）**：已修复。`source.env_path()` 成为唯一路径来源，store 写 `.env` 走它；回归用例只 patch `source._ENV_PATH`，断言写入落到该文件。

## 4. 健壮性检查表

| 维度 | 结论 | 依据 |
|---|---|---|
| 密钥脱敏（出参/审计） | 合格 | `store.py:78-84,177`；`client.py:189-192,332`；`router.py:158-163,299-300` |
| 密钥生命周期 | **不合格** | H2、L2 |
| env 写锁 | 写路径合格，改名/迁移不合格 | `store.py:288-293,373-384,394`；M5 |
| 原子写 | 基本合格 | `store.py:435-448`；缺口 L3 |
| 迁移幂等 | 部分 | 二次执行报"没有可迁移的 default 配置"（`migration.py:251-252`）即停；M3 会留下运行时不可用的链 |
| 模型链校验一致性 | **不合格** | M7 → M1/M2/M3 |
| 超时/总预算 | 链式合格，配置页不合格 | `client.py:383-400`、`test_llm_client.py:627-655`；L6、M6② |
| fallback eligibility | 一处与不变量相反 | M1；`client.py:355-375` 的 400/408/读超时纪律正确（`test_llm_client.py:723-835`） |
| 上游错误映射 | 合格 | `client.py:59-63,330-344`；`http_errors.py` 保留 `upstream_status` |
| SSRF/网关校验 | 合格（写路径） | `store.py:220-247` 复用 `validate_public_url` + `LLM_ALLOWED_HOSTS`；env 注入 URL 未经校验（仅运维可达） |
| 契约完整性 | 一处不合格 | L4 |
| 并发 | 写路径合格，改名/迁移不合格 | M5 |

## 5. 测试缺口

- **`/llm-config` 零 HTTP 层测试**：四个写端点、`/models:fetch`、`/test` 的鉴权/审计/错误码全无覆盖，
  `test_llm_config_router.py` 只测 `_select_model`/`_fetch_target` 两个纯函数。M6 的不可测性正源于此。
- **H1/H2 无守卫**：`test_llm_config_store.py:113-118` 只断言另一供应商 API_KEY 未动，未断言 `_MODEL`/`_TIMEOUT_SEC` 不残留；
  改名用例（`:158-186`）没有同前缀兄弟供应商。
- **M3 无守卫**：所有迁移用例的链都只有 1–2 项。
- **M5 无并发用例**：`test_llm_config_store.py:478-498` 只确认锁被调用，不确认读发生在锁内。
- **`sync_random_settings_after_rename` 零覆盖**（`migration.py:205-230`），包括"env 已改名、`set_json` 失败"的半成功状态
  （先写 `.env` 再提交 DB，不可回滚）。
- **M2/M4**：缺"无前缀 id 走 `complete()` 应 400 而非 500"、缺 usage 畸形用例（现有仅"缺失"，`test_llm_client.py:367-377`）。
- **测试与真实 `.env` 的耦合**：`test_llm_config_store.py:39-46` 直接写 `Path(ENV_FILE)`，绕过 conftest 运行时可能改写真实 `api/.env`。

## 6. 与架构报告的对应

**B4「模型链语法只留 `source.py` 一个 owner」→ 成立（确认），但方向要修正一半。**

1. "验证有 3 份"：**证实，实际 5 处**——`store._normalize_chain`（写）、`openai_compatible.parse_model_chain`（读）、
   `migration._rewrite_chain_for_migration`（迁移）、`migration._renamed_chain`（改名），外加 `load_provider` 对模型表的
   二次规范化。三者合法集合不同（前缀、上限、是否允许无前缀），已产出 M1/M2/M3 三个可复现故障。
2. "router 重建 `/models` wire 无 transport seam"：**证实**（`router.py:276-285`），并附带超时与错误分类分叉（M6）。
3. "store 私有名跨文件 import"：**证实**（`router.py:40-41`、`migration.py:33-48`，10 个 `_` 名字 + `_LINE_RE`）。
4. 修正意见：候选的"owner 放 `source.py`"应理解为**语法层与 runtime 适配层分离**——`source.py` 已是读层唯一入口
   且被 modules 依赖，是合适落点：把 `parse_model_chain`/`encode_chain`/`normalize_chain`/`MAX_CHAIN` 搬进 `source.py`，
   `openai_compatible` 改 re-export（`store.py:40-43` 的 import 面不变），`migration.py` 第五份逻辑删除；
   `_parse_models`/`_normalize_models`/`_validate_value`/`_mask`/`_fingerprint` 上移或转公开，router/migration 不再 import 私有名。
   **状态（2026-11-30）**：链语法与编码已下沉 `source.py`（adapter 只 re-export）；store / 迁移共用同一语法；
   `/models` 改走 `OpenAICompatibleClient.list_models()`；`test_llm_config_chain_owner.py` 守住「adapter 不许再定义链语法」。
   store 的校验/编码/脱敏助手已转公开（`validate_env_value` / `encode_models` / `mask_secret` 等），router/migration 不再 import 私有名。
5. 相邻同类：`_mask`/`_fingerprint` 在 `model_driver/runtime_config.py:305-317` 另有一份近乎逐字相同的实现
   （常量各自定义），可与 B4 合并处理。B1/B2/B3/F1–F4 不在本单元范围，未复核。

## 7. 未验证与开放问题

- 未运行测试：所有"会红/不会红"的判断为读码推断；M5 的并发后果需真跑一次定性。
- `infra/http.validate_public_url` 是否解析 DNS、是否挡 CNAME 到内网未审；`store._validate_base_url` 同口径复用，那边有洞则这里同洞。
- `LLM_<N>_MODEL`（单值上游名）**已废弃（2026-11-30 产品拍板）**：运行时不再读取，`ProviderConfig` / `LLMSettings` 字段已删；
  迁移只把它当作旧 V1 的映射派生来源，不再写入新供应商；改名/删除会清掉这个遗留键。
- 链由 pydantic-settings（`get_llm_settings()`）与自家 `LINE_RE`（`read_model_chain()`）两条路径解析，含 `#`/引号/反斜杠时
  可能结果不同（当前只放模型 id，实际不触发）。
- 部署中是否真实存在 `alpha` + `alpha_two` 这类命名未知（H1 触发面），`permissions.py` 是否已约定禁止未查文档；
  `core/audit.py` 落库与二次脱敏未读——`router.py:162,300` 把 `base_url` 写进审计，env 注入的 URL 未经校验，
  理论上可含 `user:pass@host`（运维误配，非攻击面）。
- **已定（2026-11-30）**：429 按链**换供应商**，不退避重试同一家。`_should_fallback` 把 `RateLimited` 视为可降级；
  `test_默认模型_429时按链降级` 已钉住「minimax 429 → primary」的跨供应商路径与 `calls`/`base_urls`。
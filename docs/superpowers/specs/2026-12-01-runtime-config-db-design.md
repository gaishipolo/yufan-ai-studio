# 运行时配置迁移到数据库（LLM + 运维页）设计

- 日期：2026-12-01
- 状态：设计已确认，待实现计划
- 范围：运维页「运行时配置」与「LLM 配置」两个页面管理的配置项

## 1. 背景与目标

当前运维页（白名单、供应商接入、功能开关）与 LLM 配置页（供应商 base_url / api_key / 模型映射 / 降级链）都直接读写后端进程工作目录下的 `.env`。在单机单副本下这不是问题，但带来三类成本：

1. **多副本不一致**：每个副本各有一份文件，页面改了只对处理该请求的副本生效；
2. **密钥明文**：API Key 以明文躺在 `.env` 与其备份里，没有访问控制与轮换审计；
3. **无可查询的变更面**：只有审计表里的键名，配置本身没有集中视图。

目标：把这两类配置迁到数据库中的加密键值表，保持现有接口形状、校验规则与页面体验基本不变，做到：

- 多副本约 1–2 秒内收敛；
- 密钥只存密文，页面只拿掩码与指纹；
- 进程环境变量仍然优先，可作为应急 override；
- 迁移可预演、可回滚。

## 2. 已确认的决策

| 决策 | 选择 |
|---|---|
| 部署形态 | 兼顾多副本，页面保存后所有副本约 1–2 秒内生效 |
| 密钥保护 | 应用层 AES-256-GCM，主密钥来自 `CONFIG_SECRET_KEY` |
| 配置优先级 | 进程环境变量 > 数据库 > 代码默认值 |
| 旧 `.env` | 迁移后这两个页面管理的键不再从 `.env` 读取；`.env` 只作最低优先级兜底，导入验收后必须清理（见 §8.3、§9.2） |
| 变更历史 | 仅键级审计（谁、何时、改了哪个键），不保留值历史与值回滚 |
| 落地方案 | 专用 `runtime_settings` 表 + 加密 KV + revision 缓存 |

### 2.1 `.env` 兜底关系（明确保留，本轮不移除 `env_file`）

驱动配置类仍用 pydantic-settings 的 `env_file=(ENV_FILE,)`，因为 `DB_URL`、`STORAGE_*`
/ `ARCHIVE_*`、`CONFIG_SECRET_KEY`、`LLM_ALLOWED_HOSTS`、`NODE_BINARY` 与各驱动的
`*_TIMEOUT_SEC` / `*_MODEL` / `*_MAX_BYTES` 调优参数**只**从这里读（搬进库就成了
自锁）。对已迁移的键，两层的关系是：

- **库里有行 → 数据库胜出**：resolver 把行的值作为构造参数交给配置类，init 参数
  优先级高于 dotenv；
- **库里没有行 → 回落到 `.env` 里那份**（直到清理完成）。

也就是说 `.env` 是**最低优先级的兜底**（env > DB > `.env` > 代码默认）。保留它换来
平滑上线，代价是两种误导会一直在：改 `.env` 看起来「有效」，以及库里的行被删掉时
旧值悄悄回来。因此**清理 `.env` 中已迁移的键是发布的必做步骤**（§9.2 第 5 步），
不是可选优化；清理时删掉整行，而不是把值清空。

## 3. 非目标

- 不迁移部署级配置：`DB_URL`、`STORAGE_*` / `ARCHIVE_*`、`QUEUE_DRIVER`、JWT/CORS、`CONFIG_SECRET_KEY`、`LLM_ALLOWED_HOSTS` 等继续留在环境变量或 `.env`；
- 不引入外部密钥管理（Vault / 云 KMS）；
- 不做主密钥在线轮换（信封格式预留 `v1` 前缀，双密钥过渡留到后续）；
- 不做配置值的版本历史与一键回滚；
- 不重做页面交互，只调整来源文案与数据来源。

## 4. 总体架构

```
页面（运维 / LLM）
   │  GET / PUT（接口形状不变）
   ▼
modules/model_driver/runtime_config.py     modules/llm_config/store.py
   │ 字段清单 + 校验（保留不动）              │ 供应商键发现 + 校验（保留不动）
   ▼
infra/runtime_settings/store.py  ──加密──►  infra/runtime_settings/crypto.py
   │  单事务 upsert + revision CAS
   ▼
runtime_settings 表 + app_meta("runtime.settings.revision")

运行时读取：
infra/runtime_settings/resolve.py（env > DB > 默认，1s TTL 快照）
   ├─► infra/env_settings.vendor_settings（驱动 Settings 构造参数）
   └─► infra/llm/providers/source.py（LLM 供应商配置）
```

新增依赖：`cryptography`（AES-GCM）。

## 5. 数据模型

### 5.1 `runtime_settings`

| 列 | 类型 | 说明 |
|---|---|---|
| `key` | `varchar(128)` PK | 与现有环境变量键完全同名，如 `AGNES_API_KEY`、`LLM_primary_BASE_URL` |
| `value` | `text` | 非密钥为明文；密钥为 `v1:<nonce_b64>:<ciphertext_b64>` |
| `is_secret` | `boolean` | 读取时据此决定是否解密 |
| `updated_by` | `varchar(64)` | 最后修改人（用户 ID） |
| `updated_at` | `timestamptz` | 最后修改时间 |

- 没有行 = 使用代码默认值；
- 迁移用一个 Alembic 版本创建表，不写任何数据；
- revision 复用 `app_meta` 的键 `runtime.settings.revision`，首次写入自动创建。

### 5.2 revision

- 每次成功写入配置，在同一事务里把 revision 自增；
- 写入使用现有 `app_meta.set_json(expected_version=当前值)` 的 CAS 语义；
- CAS 冲突时 `app_meta` 会回滚整个会话，因此 `store.write` 采用**整笔重试**：重新读 revision、重新 upsert，最多 3 次，仍冲突返回 409。

## 6. 密钥加密

- 算法：AES-256-GCM；
- 主密钥：`CONFIG_SECRET_KEY`。接受 32 字节 base64；否则以 HKDF-SHA256（info=`runtime_settings.v1`）派生出 32 字节密钥；
- AAD：`runtime_settings:<key>`，防止密文在行之间被调换；
- 信封格式：`v1:<nonce_b64>:<ciphertext_b64>`；
- 缺主密钥：密钥写入返回 400，密钥读取抛明确配置错误，`app doctor` 失败；**绝不降级为明文**；
- 指纹与掩码沿用现有算法（sha256 前 8 位、前 2 + `***` + 后 2），只对明文计算；
- 错误与日志只出现键名，不出现明文或密文。

## 7. 供应商如何声明键、存储层如何取值

### 7.1 声明

驱动继续用 `DriverSettings` 子类声明自己需要的配置：

```python
class AgnesSettings(DriverSettings):
    base_url: str = "https://api.agnes-ai.cn"
    api_key: str = ""
```

键名由前缀与字段名生成（pydantic-settings 语义）：`AGNES_BASE_URL`、`AGNES_API_KEY`。运维页通过 `_discover_vendor_fields()` 自动发现接入类字段；多个类共用同一前缀时按键去重。新增供应商或新增接入字段不需要改 `runtime_settings`。

是否密钥由模块清单的字段名规则决定（`api_key` / `secret` / `token` / `password`），写入时显式传给 store；通用存储不猜语义。

### 7.2 存储

- 存储层只认字符串键；页面提交后按行 upsert；
- 密钥在写入前加密，`is_secret=true`；
- 校验仍由模块侧完成（白名单 host 校验、网关公网校验、模型 JSON 校验等）。

### 7.3 运行时取回

`vendor_settings` 的 getter 改为：

```python
overrides = resolver.overrides_for_prefix("AGNES")  # {"api_key": "...", "base_url": "..."}
return AgnesSettings(**overrides)
```

- `overrides_for_prefix` 只包含数据库中存在的键，且**排除进程环境变量已提供的键**——pydantic-settings 的构造参数优先级高于环境变量，不过滤就会让数据库盖过 env；
- 数据库中不存在的键不传，默认值继续留在驱动代码；
- getter 缓存键从「`.env` mtime」改为「配置 revision + 环境变量前缀快照」。

### 7.4 LLM 与 DriverSettings 的关系

结论：**复用 DriverSettings 的类型与解析机制，不为每个 LLM 供应商生成 DriverSettings 子类。**

两者生命周期不同：

- `DriverSettings` 是代码里静态声明的：类在 import 时登记，新增供应商意味着改代码并重新部署；
- LLM 供应商是运行期动态数据：名字由用户定义，可新增、改名、删除，模型映射是可编辑 JSON。为每家建一个类等于把「加供应商」变回发版动作，也会让 `_discover_vendor_fields` 的静态发现失去意义。

现状已经部分复用了它：`infra/llm/providers/openai_compatible.py` 的 `LLMSettings` 本身就是 `DriverSettings` 子类（前缀 `LLM`），声明 `base_url / api_key / timeout_sec / models / model_chain / allowed_hosts`；其中 `LLM_MODEL_CHAIN`、`LLM_ALLOWED_HOSTS` 是真正的静态全局键，其余字段是按供应商动态取值的值对象。当前 `load_provider(name)` 是用 `LLM_<NAME>_*` 的原始值手工构造 `LLMSettings`。

迁移到数据库后统一为：

```python
def provider_settings(name: str) -> LLMSettings:
    # resolver：env > DB > 默认；按 (name, revision) 缓存
    values = resolver.provider_values(name)  # LLM_<NAME>_BASE_URL / API_KEY / MODELS / TIMEOUT_SEC
    return LLMSettings(**values)
```

- **类型统一**：每个供应商仍得到一个 `LLMSettings` 实例，享受 pydantic 的字段校验与默认值；
- **来源统一**：与驱动 Settings 一样走 resolver 与 revision 缓存，删除单独的「手工读文件」路径；
- **发现机制不统一**：驱动用 `_discover_vendor_fields()` 静态发现；LLM 继续用现有的动态供应商发现（扫描 `LLM_<NAME>_*` 键），因为名字本身就是数据；
- **全局键**：`LLM_MODEL_CHAIN`、`LLM_ALLOWED_HOSTS` 仍由 `LLMSettings` 的字段承载，保持静态键语义。

密钥明文仍只经 `credentials_of()` 在服务端内部使用，页面只拿掩码与指纹。

只有当未来固定几家 LLM 供应商、且每家需要不同的鉴权字段（如 `app_id`、`region`）时，「一家一个 `DriverSettings` 子类」才值得做；当前 OpenAI 兼容的通用形态用「一个 Settings 类型 + 动态名字」更合适。

## 8. 读写链路

### 8.1 写入

1. 模块校验：键可编辑、值格式、若由 env 提供则拒绝；
2. `store.write` 单事务：加密并 upsert 行 → revision CAS +1；
3. 冲突整笔重试（最多 3 次），仍冲突返回 409；
4. 提交后清本地 resolver 缓存（保存的副本立即生效），再写审计（只记键名与操作人，失败不影响业务）；
5. 返回 `updated / unchanged / skipped`，沿用现有出参。

空值语义：

- 必填项拒绝空值（如白名单）；
- 可选非密钥置空 = 删除行，回落默认值；
- 密钥留空 = 不改，沿用页面现有约定。

LLM 特有事务边界：保存供应商 = 网关 + 可选密钥 + 模型列表 + 降级链剪枝，同一事务；删除供应商 = 删该供应商全部键 + 剪链，同一事务。

### 8.2 读取

`resolver.snapshot()`：

- 进程内缓存 `{revision, values, expires_at}`，TTL 1 秒（`CONFIG_CACHE_TTL_SECONDS`，下限 0.2 秒）；
- 过期后只查一次 revision；未变继续用缓存，变了整表重载并解密；
- 环境变量在 `effective(key)` 时实时读取，不进缓存；
- 每项的 `source` 取值改为 `environment` / `database` / `default`。

### 8.3 并发与失败

| 场景 | 行为 |
|---|---|
| 两人改不同键 | 行级 upsert，互不影响 |
| 两人改同一键 | 最后提交者胜；revision 保证所有副本刷新 |
| DB 临时不可用 | 有快照则继续用最后已知值并告警；从未加载成功则页面 503、运行时调用明确报错 |
| 缺主密钥且有密钥行 | 密钥写入 400、读取报配置错误、doctor 失败 |
| 解密失败 | 整份快照加载失败并记录键名（不打印密文），避免一半新一半旧 |
| `.env` 与库里有同一个已迁移键 | 数据库胜出（构造参数 > dotenv）；库里没有行时回落到 `.env`，直到清理完成（§2.1） |
| `.env` 里留着已迁移的键但库里没有行 | `app doctor` 报 WARN「尚未导入，清理前先跑 `app config import-env`」；库里已有行时改报「可清理」 |

## 9. CLI 与迁移

### 9.1 命令

- `app config import-env [--dry-run] [--overwrite]`
  - 范围：运维页清单（白名单、自动发现的供应商接入项、功能开关）+ 所有 `LLM_<NAME>_BASE_URL/API_KEY/MODELS` + `LLM_MODEL_CHAIN`；
  - 由进程环境变量提供的键跳过并报告，不搬进库；
  - 使用页面同一套校验；密钥用 `CONFIG_SECRET_KEY` 加密，缺主密钥直接失败；
  - 默认不覆盖已有键，`--overwrite` 显式覆盖；`--dry-run` 只输出键名、来源与是否密钥；
  - **空值等于没写**：`KEY=` / `KEY=   ` 的行在导入前剔除——空的白名单不按必填挡住整次导入、空密钥在 `--overwrite` 下不清空已有密文、空的可选项不造空行；整份 `.env` 都是空值时按「没有可导入的键」非 0 退出；
  - 导入行的 `updated_by` 记为 `cli:config-import`，便于区分页面修改。
- `app config export-env [--out file] [--include-secrets]`：应急导出，默认脱敏；`--include-secrets` 写出明文时权限 0600。
- `app config gen-key`：生成 32 字节 base64 主密钥。

### 9.2 发布顺序

1. 生成并注入 `CONFIG_SECRET_KEY` 到所有副本；旧 `.env` 保持不动；
2. `alembic upgrade head`，执行 `app config import-env --dry-run` 复核后正式导入；
3. 滚动上线新代码；发布窗口内冻结配置修改，避免新旧副本各写一边；
4. 验收：掩码/指纹与导入前一致、供应商连通测试通过、`app doctor` 通过；
5. 验收后单独一步清理 `.env` 中已迁移的键，并同步 `.env.example`。

### 9.3 回滚

- 清理 `.env` 之前：直接回滚镜像；
- 清理之后：`app config export-env --include-secrets --out rollback.env` → 恢复 `.env` → 回滚镜像；
- 数据库表可保留，旧代码不认识它。

## 10. 前端与契约

- 运维页副标题由「`.env` · 保存即生效」改为「数据库 · 保存后约 1–2 秒全副本生效」；
- 供应商接入项的来源展示支持 `database`；`environment` 仍显示只读；
- `RuntimeConfigOut.env_file` 暂时保留（指向导入来源文件，避免破坏既有出参），页面不再依赖它；
- LLM 页错误提示中「修正 .env 里的模型列表」改为「编辑供应商重新填写」；
- 更新 `studio/src/pages/ops/RuntimeConfigSection.test.tsx`、`OpsPage.test.tsx`、`LlmConfigPage.test.tsx` 中的 `source: 'env_file'` 与文案断言；
- 重新生成四份契约（接口字段若有变化）。

## 11. 测试与验证

- 加密：往返、AAD 不匹配失败、缺主密钥拒写/拒读；
- store：单事务写入、revision CAS 冲突整笔重试、空值/删除语义、只记键名审计；
- resolver：env > DB > 默认、TTL 内不重复查库、revision 变化重载、DB 失败保留最后快照；
- 多副本：两个 resolver 实例，A 写后 B 在 TTL 内读到新值；
- 启动顺序：`resolver.refresh()` 排在 `ensure_prod_driver_settings` 之前（守卫看到
  的是已加载的快照）；加载失败的消息指明 `app config gen-key` 或 `alembic upgrade head`；
- `.env` 兜底：已迁移的键「库里有行 → 数据库胜出，删行后回落 `.env`」（清理前的过渡行为）；
- LLM：供应商保存/删除与链剪枝同事务、`credentials_of` 仍只返回明文给服务端；
- CLI：dry-run、幂等、跳过 env 提供项、缺主密钥失败；
- 迁移：sqlite 与 PostgreSQL 的 upgrade/downgrade/`alembic check`；
- 门禁：`pytest -q`、ruff、mypy、`app export-openapi --check`、前端 `npm run verify`。

## 12. 可观测性与自检

- 快照加载失败/DB 暂不可用：warning 日志（只带键名）并保留最后快照；
- `app doctor` 新增：主密钥存在性、revision 可读、密钥行是否都能解密、`.env` 是否残留已迁移键（过渡期提示，不硬失败）；
- 配置写入继续走现有审计（`runtime_config.update`、`llm_config.provider.*`），detail 只记键名。

## 13. 风险

| 风险 | 缓解 |
|---|---|
| 发布窗口内新旧副本各写一边 | 冻结配置修改，导入完成后再滚动 |
| 忘记注入主密钥 | 导入命令与 doctor 均在启动前失败并给出 `gen-key` 指引 |
| `cryptography` 依赖不可用 | 与本仓库现有 wheel 部署方式一致；导入阶段提前验证 |
| SQLite 并发写入 | 写入是短事务，现有 `env_write_lock` 的串行语义由数据库事务替代；重试覆盖 CAS 冲突 |
| 旧 `.env` 清理过早导致回滚困难 | 清理作为独立验收后步骤，动手前先导出备份 |

## 14. 验收标准

1. 运维页与 LLM 页的所有可编辑项读写 `runtime_settings`，接口形状与掩码/指纹行为不变；
2. 密钥在库中不可读为明文，缺主密钥时相关操作明确失败；
3. 两个副本下页面保存后另一副本 2 秒内生效；
4. env 注入的项仍优先且页面只读；
5. 导入命令可预演、幂等、可回滚，发布与回滚步骤按本文执行通过；
6. 全量后端测试/静态检查与前端 `npm run verify` 通过。
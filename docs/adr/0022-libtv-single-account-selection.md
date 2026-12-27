# ADR-0022：LibTV 双账号轮换每次提交只选号一次

- 状态：**已接受并实现**（2026-12-27）
- 领域：模型驱动 · LibTV 账号池
- 关联：ADR-0021

## 背景

积分池配置多个账号（`LIBTV_CREDITS_BROWSER_URLS`）时，靠 `_credit_cursor` 轮转选号。旧链路 `_submit_untracked` 先调一次 `executor.browser_for(path)`（当时只用于拼报错文案），随后 `execute_stage("upload")` 内部的 `_execute_stage` 又调一次 `browser_for(path)`；每调一次都会推进游标。成对调用让每个任务推进两次，固定出现「先选的号只出现在报错文案、实际落到另一个号」：2026-12-23 至 12-27 14:40 所有任务 `run.json` 绑定 9412，9411 闲置；9412 积分耗尽后任务集体因 `1200000136（算力不足）` 失败。

## 决策

1. `executor.execute_stage(run_id, stage, *, browser=None)` 与 `_execute_stage(..., *, browser=None)`：显式传入 `browser` 时跳过内部 `browser_for`；未传时保持旧行为（单独调 submit/upload 仍能自选号）。
2. `drivers/libtv.py` 的 `_submit_untracked` 在 upload 与 submit 两次调用都传 `browser=account`，整轮提交只有一个选号点。
3. 在途任务沿用 `run.json` 里已绑定的 `browser_url`；轮转游标与账号池仍由 executor 配置决定，代码不硬编码账号地址。

## 否决的替代方案

- **取消提交前的报错文案预选号**：报错文案需要账号定位，且多个阶段仍依赖显式账号，改动分散。
- **把游标推进挪到「真正提交成功」时**：失败重试与并发会绕过游标，轮转仍失衡。
- **在 driver 里缓存 account 供 executor 全局复用**：并发任务会串号，破坏单任务绑定语义。

## 后果

- 每次提交只推进一次游标，多账号真正交替；单任务从选号到 upload/submit 绑定同一账号。
- 验证：`api/tests/test_libtv_accounts.py::test_stage_uses_explicit_browser_without_reselecting`、`test_consecutive_new_tasks_really_alternate_credit_accounts`；`test_libtv_auto_recover.py` 等回归。
- 运营前提：积分池账号列表在部署配置的 `LIBTV_CREDITS_BROWSER_URLS`；给第二个账号充值后再把两号都写回积分池。

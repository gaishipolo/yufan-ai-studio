# ADR-0021：LibTV 上游失败任务重试时复位档案并新建上游任务

- 状态：**已接受并实现**（2026-12-27）
- 领域：模型驱动 · LibTV
- 关联：ADR-0022

## 背景

LibTV 通用链把一次提交的运行现场存在 `run.json` 与 `records/`、`inputs/` 下。旧实现只要 `previous.task_id` 存在，`_submit_untracked` 就直接复用并返回旧 task_id；轮询随即读到上一轮的 `failed` 终态，用户点重试拿回的还是同一条死任务，永远不会新建上游单。生产上曾出现一批任务在上游判失败（积分已返还）后重试仍失败的情况，必须让「重试」真正等价于「重新生成」。

## 决策

1. 仅当 **通用链（generic，无 archiveRunId）** 且 `previous.task_id` 存在、`previous.status` 属于终态失败集合 `_TERMINAL_FAILED_RUN = {"failed", "timeout"}` 时，先调用 `_rewind_failed_run(path, previous)` 复位档案，再保存并重新选号。
2. 复位内容：删除 `records/uploads.json` 与 `inputs/request.json`（上传回执与请求体绑定旧账号，requestId 必须换新）；状态复位为 `uploaded`，清空 `task_id` / `failed_reason` / `error_code` / `last_error` / `progress_percent` / `estimated_credits` / `credits` / `browser_url` / `submit_attempts`，`created_at` 置为当前时间；输入快照（素材、校验和、提示词编译结果）原样保留。
3. 复位后按**当前账号池**重新选号、重新上传并提交新的上游任务；重试接口本身仍要求 `confirmCharged=true` 确认可能产生的费用。
4. 在途任务（queued / running / generated / success 等非终态失败）继续复用原 task_id，不新建上游任务。
5. 带 `archiveRunId` 的旧模板链不走此路径（由自己的 prepare 流程负责）；`SUBMISSION_REJECTED`（无 task_id）路径保持既有 `release_rejected` 行为，不新增接口、字段或权限。

## 否决的替代方案

- **失败重试总是新建 run 目录**：会丢掉同一拆解任务的历史档案与文件定位，调用方还要改传参。
- **所有失败路径（含 SUBMISSION_REJECTED）统一复位**：拒绝路径没有 task_id，已有 `release_rejected` 语义，改动面大且没有收益。
- **只清 task_id 不清 uploads/request**：上传回执与请求体仍绑定旧账号，requestId 复用可能被判重。
- **在轮询层把 failed 当作可再次提交**：状态机出现分叉，恢复/巡检/重试多个出口不一致。

## 后果

- 上游 failed/timeout 的任务点重试会真正新建上游任务，可能再次扣费（由 `confirmCharged` 显式确认）。
- 成功或进行中的在途任务重试仍复用 task_id，不会重复提交。
- 验证：`api/tests/test_libtv_auto_recover.py::test_failed_run_retry_rewinds_archive_and_creates_new_task`、`test_inflight_task_id_is_still_reused_without_rewind`。

# ADR-0025：彻底删除资产只删记录，物理对象交给周期孤儿清理

- 状态：**已接受**（2026-12-28，审查 P1-3 修复；用户选定「延迟清理」方案）
- 实现状态：**已实现**（2026-12-28）
- 领域：素材库 · 对象生命周期
- 关联：`docs/REVIEW_2026-12-27.md` P1-3

## 背景

旧实现 `LifecycleService._purge_row` 删行前数一次引用，提交删行后同步
`storage.delete` 对象。从计数到删对象之间，另一用户上传同一份字节会重写同一个
内容寻址对象并落新 active 行，旧删除随后仍按过期快照删掉对象：新资产行在、
字节 404，且再传同一文件会被自己的行命中，不会自愈。

## 决策

1. 彻底删除只删数据库记录，不再同步删对象；审计 `library.asset.purge` 的 `bytesFreed` 记 0。
2. 新增周期任务 `library.orphan.gc`（每 3600 秒、leader_only、默认开启 `LIBRARY_BLOB_GC_ENABLED=true`），扫描 `library/blobs/` 与 `library/previews/`，只删 `last_modified` 早于保护期（`LIBRARY_BLOB_GC_MIN_AGE_HOURS=24`）的对象。
3. 引用口径覆盖 `library_assets.storage_key` / `cover_key`、`library_download_jobs.storage_key`，以及按 sha256 派生、不落库的悬浮大图（`large_preview_key`）与浏览器视频流（`clip_key`）缓存。
4. 删前做两道复核：重新查一次引用；按父目录重新取一次对象元数据，`last_modified` 晚于保护期（刚被重写）就跳过。
5. 手动 `library blob-prune` 保留为诊断入口（默认只报告）。

## 否决的替代方案

- **上传写对象前加同内容互斥锁，删除时在锁内复核后立即删**：用户拍板不选——要改 5 处写对象入口并给上传路径加锁；代价改由延迟回收承担。
- **只在彻底删除提交后二次查引用再删**：检查与删除之间仍有被并发上传重写的窗口，不能根治。
- **给写对象全部入口加锁**：改动面大、上传路径耦合事务边界（生成入库只 flush 不提交）。

## 后果

- 正面：并发上传不会丢字节；孤立对象与历史残留有统一回收出口。
- 代价：彻底删除后空间延迟最多约 24–25 小时释放，短期磁盘占用上升；周期清理默认开启，运维需知晓（env 示例已列出配置项）。
- 残余风险：删前元数据复核与真正删除之间仍是毫秒级窗口（存储协议无原子条件删），通过保护期 + 二次复核把概率压到极低。
- 验证：`tests/test_library_lifecycle.py::test_purge_keeps_blob_reuploaded_while_purging`、`tests/test_library_blob_prune.py`（双前缀、复核重写、派生缓存引用集合、注册声明）。

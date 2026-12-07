# 混剪 AI 分类：本地工单索引

- Spec: `docs/superpowers/specs/2026-12-04-mixcut-ai-classification.md`
- 工单目录：`.scratch/mixcut-ai-classification/issues/`

## 依赖图

```
01 未分类状态 ─┐
               ├─> 03 分类任务与建议 ─> 04 审核与应用 ─> 05 历史/审计/E2E
02 多模态与测试 ┘
```

- 01 与 02 可并行。
- 03 需要 01、02 完成。
- 04 需要 03 完成。
- 05 需要 04 完成。

## 状态

全部工单当前为 `ready-for-agent`，尚未开始实现。
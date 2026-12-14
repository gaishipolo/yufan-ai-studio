## 工程约束

### 代码复用

写代码前先检索项目里的现有实现（组件、hook、工具函数、校验器、服务、接口）；能复用或扩展的，不要平行重写。

模块私有的代码如果预计会被**超过两个其他模块**（即至少 3 个其他模块）复用，先停下来询问我：继续留在原模块、复制，还是提升为通用代码/组件。询问时给出复用方、建议落点和主要代价。

共享代码只在出现真实复用需求时抽取；不要为假想需求提前抽象。

## Design system

- Follow `DESIGN.md` at the repository root for all UI work: layout, color, type, spacing and components. The Studio implementation contract is `studio/DESIGN.md`.
- Use its tokens through the exported theme (Tailwind classes or CSS variables). Never hard-code hex, px or font values.
- Before finishing UI work, check the result against `DESIGN.md`.

## 代理技能

### 问题跟踪器

Issue 与 spec 存放在 GitHub Issues，使用 `gh` CLI 操作。详见 `docs/agents/issue-tracker.md`。

### 分诊标签

使用五个默认角色标签：`needs-triage` / `needs-info` / `ready-for-agent` / `ready-for-human` / `wontfix`。详见 `docs/agents/triage-labels.md`。

### 领域文档

单上下文：根目录 `CONTEXT.md` + `docs/adr/`。详见 `docs/agents/domain.md`。
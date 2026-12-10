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
# 混剪成片进现素材库

混剪渲染出的成片**进现素材库**(`library_assets`),复用现成的 `core/ports/library_ingest.py` 的 `ingest_generated()` 口子,不自己写一套入库。

混剪库只存编排态数据:工单、批次、时间线、规则、审片结论。

## Consequences

- 成片与 AI 生成结果同属一类「生成产物」,用户心智一致:做出来的片子都在素材库里。
- 混剪必须向 `library_references` 声明引用来源(见 ADR 0004),否则现素材库的删除检查会因缺来源而 fail-closed 拒绝删除。
- `origin` 需要新增一档 `mixcut`,以便区分成片来源 —— 这会在现素材库上开一个口子。
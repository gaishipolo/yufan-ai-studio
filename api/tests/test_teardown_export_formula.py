"""拆解导出 Excel 的公式注入防护（2026-12-27 审查 P2-11）。

素材标题、台词、画面文字都来自上传者 / 模型输出，属于用户可控文本。
openpyxl 对以 `=` 开头的字符串会按公式写入（data_type='f'），Excel 打开即执行。
`_add_sheet` 是所有导出表共用的落格入口，这里钉住「这些文本必须以文本类型写」。
"""

from __future__ import annotations

import io

from openpyxl import Workbook, load_workbook

from modules.teardown.exports import _add_sheet


def test_xlsx_formula_like_text_is_stored_as_plain_text() -> None:
    payloads = [
        '=HYPERLINK("http://evil.example","点我")',
        "=cmd|' /C calc'!A0",
        "+1+1",
        "-1+1",
        "@SUM(A1:A2)",
        "普通文本",
    ]
    workbook = Workbook()
    workbook.remove(workbook.active)
    _add_sheet(workbook, "台词", ["标题"], [[text] for text in payloads] + [[123]])

    buffer = io.BytesIO()
    workbook.save(buffer)
    loaded = load_workbook(io.BytesIO(buffer.getvalue()))

    sheet = loaded["台词"]
    for offset, text in enumerate(payloads, start=2):
        cell = sheet.cell(row=offset, column=1)
        assert cell.data_type == "s", f"{text!r} 被写成了 {cell.data_type!r} 类型（公式会被执行）"
        assert cell.value == text
    assert sheet.cell(row=len(payloads) + 2, column=1).value == 123

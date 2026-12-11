# -*- coding: utf-8 -*-
"""一般CUE 全省 15秒＋30秒：專案價各秒數各一格（12/11 回報：64 萬 CUE 專案價只顯示 15 秒那組 400,340）。"""
import io
from datetime import date

import pytest
from openpyxl import load_workbook

from excel_renderer import generate_excel_from_scratch

REGIONS = ["北北基", "桃竹苗", "中彰投", "雲嘉南", "高屏", "宜花東"]


def _rows():
    rows = []
    for sec, spots, daily, nat in ((15, 740, 25, 400340), (30, 480, 16, 239660)):
        for r in REGIONS:
            rows.append({"media": "全家廣播", "region": r, "program_num": 100, "daypart": "07:00-23:00",
                         "seconds": sec, "spots": spots, "schedule": [daily] * 30, "rate_display": 1000,
                         "pkg_display": nat, "is_pkg_member": True, "nat_pkg_display": nat})
    return rows


@pytest.mark.parametrize("fmt", ["東吳", "聲活", "鉑霖"])
def test_各秒數專案價分開(fmt):
    b = generate_excel_from_scratch(fmt, date(2027, 11, 1), date(2027, 11, 30), "客戶", "", "產品", _rows(),
                                    ["1.測試"], 640000, 0, "承辦人")
    ws = load_workbook(io.BytesIO(b)).worksheets[0]
    values = [c.value for row in ws.iter_rows() for c in row if c.value is not None]
    assert 400340 in values and 239660 in values
    # 專案價欄（400,340 所在欄）合併：15 秒 6 列一格、30 秒 6 列一格，不跨秒數
    col = next(c.column for row in ws.iter_rows() for c in row if c.value == 400340)
    spans = sorted(m.max_row - m.min_row + 1 for m in ws.merged_cells.ranges
                   if m.min_col == col == m.max_col and m.max_row - m.min_row + 1 >= 6)
    assert spans == [6, 6]

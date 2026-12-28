# -*- coding: utf-8 -*-
"""表格欄寬自動撐開（col_autofit.py；12-24 Cristy：全部格式字都不要被切掉）。"""
from datetime import date

import openpyxl
from openpyxl.styles import Alignment, Font

import col_autofit as ca

CENTER = Alignment(horizontal="center", vertical="center", wrap_text=True)
LEFT = Alignment(horizontal="left", vertical="center")


def _cell(ws, coord, value, size=16, bold=False, align=CENTER, fmt=None):
    c = ws[coord]
    c.value = value
    c.font = Font(name="微軟正黑體", size=size, bold=bold)
    c.alignment = align
    if fmt:
        c.number_format = fmt
    return c


def test_寬度係數對齊Excel實測():
    # Excel AutoFit 實測（微軟正黑體 16 級）：100台手推車 18.56、雲嘉南（含離島）25.69、$1,955,780 16.56
    assert 18.56 <= ca.text_width("100台手推車") <= 22
    assert 25.69 <= ca.text_width("雲嘉南（含離島）") <= 29
    assert 16.56 <= ca.text_width("$1,955,780") <= 19.6   # 東吳 rate 欄 19.6 原本就放得下


def test_放不下就加寬_放得下不動():
    wb = openpyxl.Workbook(); ws = wb.active
    ws.column_dimensions["C"].width = 14.6
    ws.column_dimensions["F"].width = 19.6
    _cell(ws, "C5", "100台手推車")
    _cell(ws, "F5", 1955780, fmt='"$"#,##0')
    _cell(ws, "A1", "客戶名稱：很長很長很長很長的客戶名稱", align=LEFT)   # 左對齊抬頭向右溢出，不動
    changed = ca.autofit(ws)
    assert set(changed) == {"C"} and ws.column_dimensions["C"].width >= ca.text_width("100台手推車")
    assert ws.column_dimensions["F"].width == 19.6
    assert ws.column_dimensions["A"].width in (None, 13.0)
    assert ca.violations(ws) == []


def test_跨多欄合併格不動欄寬():
    wb = openpyxl.Workbook(); ws = wb.active
    for col in "HIJ":
        ws.column_dimensions[col].width = 8.5
    ws.merge_cells("H5:J5")
    _cell(ws, "H5", "執行前三週提供檔案審核確認，帆布材質含製作一次")
    assert ca.autofit(ws) == {}


def test_新鮮視規格一行放完():
    """12-28 Cristy：新鮮視「10秒／影片/影像 1920x1080 (mp4)」每次下載都要手動拉寬 → 欄要夠寬一行放完。"""
    wb = openpyxl.Workbook(); ws = wb.active
    ws.column_dimensions["E"].width = 27.0
    ws.row_dimensions[5].height = 54
    c = _cell(ws, "E5", "10秒\n影片/影像 1920x1080 (mp4)")
    ca.autofit(ws)
    assert ws.column_dimensions["E"].width >= ca.need_width(c) and ca._lines_at(c, ws.column_dimensions["E"].width) == 2
    assert ca.violations(ws) == []


def test_太寬改換行並撐列高():
    wb = openpyxl.Workbook(); ws = wb.active
    ws.column_dimensions["E"].width = 27.0
    ws.row_dimensions[5].height = 40
    _cell(ws, "E5", "這是一段非常非常非常非常非常非常非常長的說明文字")
    ca.autofit(ws)
    assert ws.column_dimensions["E"].width == ca.MAX_WIDTH
    assert ws.row_dimensions[5].height >= 2 * 16 * ca._LINE - 0.5
    assert ca.violations(ws) == []


def test_日期格不檢查():
    wb = openpyxl.Workbook(); ws = wb.active
    ws.column_dimensions["H"].width = 8.5
    _cell(ws, "H3", date(2027, 3, 1), fmt="m/d")
    assert ca.autofit(ws) == {}

# -*- coding: utf-8 -*-
"""跨月拆表：平台走期不同時，沒檔次的月份不可分到金額（2026-12-17 台中院開幕 CUE：
全家廣播只排 4 月，3／5 月檔次 0 卻有預算）。見 month_split.py。"""
import io
import os
import sys
from datetime import date

import pytest
from openpyxl import load_workbook

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import month_split as ms
from excel_renderer import generate_excel_from_scratch
from html_generator import generate_html_preview
from utils import get_remarks_text

S, E = date(2027, 3, 15), date(2027, 5, 13)          # 60 天：3 月 17、4 月 30、5 月 13
APR = (date(2027, 4, 1) - S).days                    # 4/1 在第 17 天


def _rows():
    days = (E - S).days + 1
    radio = [0] * days
    for i in range(APR, APR + 30):
        radio[i] = 8
    return [
        {"media": "全家廣播", "region": "全省", "program_num": 850, "daypart": "07:00-23:00", "seconds": 20,
         "spots": 240, "schedule": radio, "rate_display": 62540, "pkg_display": 62540, "is_pkg_member": False},
        {"media": "新鮮視", "region": "全省", "program_num": 579, "daypart": "07:00-23:00", "seconds": 10,
         "spots": 35 * days, "schedule": [35] * days, "rate_display": 186900, "pkg_display": 186900,
         "is_pkg_member": False},
    ]


def test_沒檔次的月份該列金額為零():
    p = ms.plan(_rows(), [(S, date(2027, 3, 31)), (date(2027, 4, 1), date(2027, 4, 30)),
                          (date(2027, 5, 1), E)], S, 60)
    medias = [[r["media"] for r in m[2]] for m in p]
    assert medias == [["新鮮視"], ["全家廣播", "新鮮視"], ["新鮮視"]]   # 沒檔次的月份不列廣播
    assert p[1][2][0]["rate_display"] == 62540 and sum(p[1][2][0]["schedule"]) == 240
    budgets = ms.month_amounts(200000, [m[3] for m in p])
    assert sum(budgets) == 200000
    assert budgets[1] > budgets[0] + budgets[2]       # 廣播全在 4 月，4 月分得最多


def test_month_amounts_加總不變():
    assert sum(ms.month_amounts(100001, [1 / 3, 1 / 3, 1 / 3])) == 100001


def test_沒有排程的列照天數():
    r = {"media": "新鮮視", "rate_display": 600}
    assert ms.row_ratio(r, 0, 10, 0.25) == 0.25


@pytest.mark.parametrize("fmt", ["東吳", "聲活", "鉑霖"])
def test_excel_各月專案價加總等於總價且3月無廣播金額(fmt):
    data = generate_excel_from_scratch(fmt, S, E, "客戶", "12345678", "產品", _rows(),
                                       get_remarks_text(date(2027, 3, 1), "3月", date(2027, 3, 12)),
                                       200000, 0, "承辦人", 249440)
    wb = load_workbook(io.BytesIO(data))
    assert len(wb.worksheets) == 3
    found = []
    for ws in wb.worksheets:
        for row in ws.iter_rows():
            for c in row:
                if c.value == "全家廣播" or (isinstance(c.value, str) and "廣播" in c.value and c.column == 1):
                    nums = [x.value for x in row if isinstance(x.value, (int, float))]
                    found.append((ws.title, nums))
    assert {t for t, n in found} == {"4月"}          # 廣播列（含曝光說明）只出現在 4 月分頁


def test_html_各月總價加總():
    pages = generate_html_preview(_rows(), 60, S, E, "客戶", "12345678", "產品", "鉑霖", ["1.x"],
                                  249440, 210000, 200000, 0)
    assert len(pages) == 3


# 跨月放同一頁（one_sheet.py，spec：docs/specs/跨月同一頁.md）
@pytest.mark.parametrize("fmt", ["東吳", "聲活", "鉑霖"])
def test_多月份合成同一分頁(fmt):
    import one_sheet
    from utils import split_period_by_months
    x = generate_excel_from_scratch(fmt, S, E, "客戶", "12345678", "產品", _rows(),
                                    get_remarks_text(date(2027, 3, 1), "3月", date(2027, 3, 12)),
                                    200000, 0, "承辦人", 249440)
    wb = load_workbook(io.BytesIO(one_sheet.stack_months(x, S, E, split_period_by_months(S, E))))
    assert wb.sheetnames == ["3-5月"]
    ws = wb.active
    vals = {}
    for row in ws.iter_rows():
        for c in row:
            if isinstance(c.value, str):
                vals.setdefault(c.value, []).append(c)
    assert ws.cell(vals["全期總計"][0].row, vals["全期總計"][0].column + 1).value == 210000
    assert ws.cell(vals["全期專案價"][0].row, vals["全期專案價"][0].column + 1).value == 200000
    assert sum(1 for v in vals if v.startswith("Remarks")) == 1          # 備註只出現一次
    assert any("2027.05.13" in v or "2027. 05. 13" in v for v in vals)   # 執行期間改全期
    secs = sorted({r["seconds"] for r in _rows()})
    assert len(secs) > 1
    if fmt == "東吳":                                                    # 抬頭列全部月份的秒數（12-23）
        assert "、".join(f"{s}秒" for s in secs) + " 產品" in vals
        assert any("/" in v and "全家廣播" in v for v in vals)               # Medium 列全部平台
    else:
        assert "廣告規格：" + " ".join(f"{s}秒廣告" for s in secs) in vals
    # 右側欄位對齊：三個月的「檔次」表頭在同一欄
    assert len({c.column for c in vals["檔次"]}) == 1 and len(vals["檔次"]) == 3
    if fmt == "鉑霖":
        assert len(ws._images) == 1                                      # logo 保留


def test_網頁預覽合成一頁():
    import one_sheet
    pages = generate_html_preview(_rows(), 60, S, E, "客戶", "12345678", "產品", "鉑霖", ["1.x"],
                                  249440, 210000, 200000, 0)
    html = one_sheet.join_html_pages(pages)
    assert isinstance(html, str) and html.count("Remarks") == 1 and html.count("<table") == 3


def test_健康視有自己的走期_跨月照走期內天數分():
    import health_mix as hm
    import health_period as hp
    s, e = date(2027, 3, 15), date(2027, 5, 13)
    hv = hp.apply(hm.make_row(15, 60000, (e - s).days + 1), s, e, (date(2027, 4, 1), date(2027, 4, 30)))
    p = ms.plan([hv], [(s, date(2027, 3, 31)), (date(2027, 4, 1), date(2027, 4, 30)), (date(2027, 5, 1), e)], s, 60)
    assert [m[5] > 0 for m in p] == [True, True, True]
    assert [round(m[3], 6) for m in p] == [0, 1, 0]          # 金額全在 4 月
    assert hp.span(p[1][2][0], 30) == (0, 30)
    html = hm.html_cells(dict(hv, hv_mask=[0] * 5 + [1] * 3 + [0] * 2), 10)
    assert html.startswith("<td></td>" * 5 + "<td colspan='3'")

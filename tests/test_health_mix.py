# -*- coding: utf-8 -*-
"""一般CUE 加全民健康視（spec docs/specs/一般CUE加健康視.md）。"""
import io
from datetime import date

from openpyxl import load_workbook

import health_cue as hc
import health_mix as hm
from excel_renderer import generate_excel_from_scratch
from html_generator import generate_html_preview

FV = {"media": "新鮮視", "region": "北區", "program_num": 500, "daypart": "06-24", "seconds": 20, "spots": 62,
      "schedule": [2] * 31, "rate_display": 50000, "pkg_display": 40000, "is_pkg_member": False, "nat_pkg_display": 0}


def test_健康視列與價格表一致():
    r = hm.make_row(15, 300000, 31)
    c = hc.calc(15, 300000)
    assert (r["impressions"], r["rate_display"], r["pkg_display"]) == (384000, c["list"], 300000)
    assert r["spots"] == 0 and r["schedule"] == [0] * 31 and r["days_text"] == "執行週一至週五"
    assert hm.spots_text(r) == "384,000次"


def test_備註加兩條且不重複():
    rows = [FV, hm.make_row(15, 1000, 31)]
    rem = hm.add_remarks(["1.a", "2.b"], rows)
    assert rem[2].startswith("3.全民健康視：因應場域屬性") and rem[3].startswith("4.全民健康視：若實際曝光") and rem[4].startswith("5.全民健康視：若遇不可抗力")
    assert hm.add_remarks(rem, rows) == rem
    assert hm.add_remarks(["1.a"], [FV]) == ["1.a"]


def _cells(xlsx):
    wb = load_workbook(io.BytesIO(xlsx))
    return [[c.value for row in ws.iter_rows() for c in row if c.value is not None] for ws in wb.worksheets]


def test_三種格式都排在同一張():
    rows = [FV, hm.make_row(15, 60000, 31, "每日")]
    for fmt in ("東吳", "聲活", "鉑霖"):
        x = generate_excel_from_scratch(fmt, date(2027, 1, 1), date(2027, 1, 31), "客戶", "1", "產品", rows,
                                        ["1.a"], 100000, 0, "王", 0)
        (vals,) = _cells(x)
        assert "全民健康視\n全科別診所" in vals and "執行每日" in vals and "76,800次" in vals, fmt
        html = generate_html_preview(rows, 31, date(2027, 1, 1), date(2027, 1, 31), "客戶", "1", "產品", fmt,
                                     ["1.a"], 0, 105000, 100000, 0)
        html = "".join(html) if isinstance(html, list) else html
        assert "執行每日" in html and "76,800次" in html, fmt


def test_跨月拆頁曝光照天數比例():
    nd = 51
    rows = [dict(FV, schedule=[2] * nd), hm.make_row(15, 60000, nd)]
    x = generate_excel_from_scratch("聲活", date(2027, 1, 1), date(2027, 2, 20), "客戶", "1", "產品", rows,
                                    ["1.a"], 100000, 0, "王", 0)
    m1, m2 = _cells(x)
    t1 = next(v for v in m1 if isinstance(v, str) and v.endswith("次") and v[0].isdigit())
    t2 = next(v for v in m2 if isinstance(v, str) and v.endswith("次") and v[0].isdigit())
    assert int(t1[:-1].replace(",", "")) + int(t2[:-1].replace(",", "")) == 76800

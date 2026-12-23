"""每列專案價＝該列分到的實收（row_net.py；Jonathan 12-21）。"""
import io
from datetime import date

import pytest
from openpyxl import load_workbook

import row_net as rn
from excel_renderer import generate_excel_from_scratch
from html_generator import generate_html_preview
from utils import get_remarks_text


def _row(media, sec, rate, **kw):
    r = {"media": media, "region": "中區", "program_num": 100, "daypart": "07:00-23:00", "seconds": sec,
         "spots": 10, "schedule": [1] * 10, "rate_display": rate, "pkg_display": rate, "is_pkg_member": False}
    r.update(kw)
    return r


def test_各列照定價比例分且加總等於實收():
    rows = [_row("全家廣播", 20, 62540), _row("新鮮視", 10, 93094)]
    out = rn.apply(rows, 124787)
    assert [r["pkg_display"] for r in out] == [50144, 74643]
    assert sum(r["pkg_display"] for r in out) == 124787
    assert rows[0]["pkg_display"] == 62540          # 不改呼叫端資料
    assert [r["rate_display"] for r in out] == [62540, 93094]   # 定價不動


def test_回饋加贈列不分錢():
    rows = [_row("全家廣播", 20, 60000), _row("全家廣播", 20, 20000, is_rebate=True, pkg_display="回饋")]
    out = rn.apply(rows, 50000)
    assert out[0]["pkg_display"] == 50000 and out[1]["pkg_display"] == "回饋"


def test_全省打包整包分一次():
    nat = dict(is_pkg_member=True, nat_pkg_display=300000)
    rows = [_row("全家廣播", 20, 80000, **nat), _row("全家廣播", 20, 90000, **nat), _row("新鮮視", 10, 100000)]
    out = rn.apply(rows, 300000)
    assert out[0]["nat_pkg_display"] == out[1]["nat_pkg_display"] == 225000
    assert out[2]["pkg_display"] == 75000


@pytest.mark.parametrize("fmt", ["東吳", "聲活", "鉑霖"])
def test_excel每列專案價加總等於合計(fmt):
    s, e = date(2027, 4, 1), date(2027, 4, 10)
    rows = [_row("全家廣播", 20, 62540), _row("新鮮視", 10, 93094)]
    data = generate_excel_from_scratch(fmt, s, e, "客戶", "12345678", "產品", rows,
                                       get_remarks_text(date(2027, 3, 1), "4月", date(2027, 3, 12)),
                                       124787, 0, "承辦人", 155634)
    vals = [c.value for row in load_workbook(io.BytesIO(data)).active.iter_rows() for c in row]
    assert 50144 in vals and 74643 in vals and 124787 in vals
    assert vals.count(62540) == 1 and vals.count(93094) == 1   # 定價只出現在定價欄


def test_html每列專案價加總等於合計():
    s, e = date(2027, 4, 1), date(2027, 4, 10)
    rows = [_row("全家廣播", 20, 62540), _row("新鮮視", 10, 93094)]
    html = generate_html_preview(rows, 10, s, e, "客戶", "1", "產品", "鉑霖", ["備註"], 155634, 131026, 124787, 0)
    assert "$50,144" in html and "$74,643" in html and "$124,787" in html


def test_手推車收費列金額先扣掉再分():
    rows = [
        {"media": "全家廣播", "pkg_display": 300000, "rate_display": 300000},
        {"media": "萬家福手推車", "is_cart": True, "pkg_display": 50000, "rate_display": 60000},
        {"media": "萬家福手推車", "is_cart": True, "pkg_display": "贈送", "rate_display": 360000},
    ]
    out = rn.apply(rows, 300000 + 50000)
    assert out[0]["pkg_display"] == 300000 and out[1]["pkg_display"] == 50000 and out[2]["pkg_display"] == "贈送"

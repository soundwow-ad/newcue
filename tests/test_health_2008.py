# -*- coding: utf-8 -*-
"""健康視CUE 2008傳媒格式（spec docs/specs/健康視CUE_2008格式.md）：用樣張數字（統一企業 健康3D）。"""
import io
from datetime import date

from openpyxl import load_workbook

import health_2008 as h8
import health_cue as h

S, E = date(2027, 1, 7), date(2027, 2, 3)
D = dict(format="2008傳媒", client="統一企業", ad_name="統一企業 健康3D", sales="宜", rows=[
    {"seconds": 20, "start": S, "end": E, "days": "每日", "net": 250000, "impressions": 320000, "label": ""},
    {"seconds": 20, "start": S, "end": E, "days": "每日", "net": 0, "impressions": 80000, "label": "回饋"},
])


def _ws(**kw):
    return load_workbook(io.BytesIO(h8.build_excel(D, **kw))).active


def _vals(ws):
    return [c.value for row in ws.iter_rows() for c in row if c.value is not None]


def test_fees_match_sample():
    assert h8.fees(250000) == {"budget": 250000, "ac_pct": 3.0, "ac": 7500, "tax": 12875, "total": 270375}


def test_excel_matches_sample():
    ws = _ws()
    v = _vals(ws)
    assert ws["A1"].value == "Client" and ws["B1"].value == "統一企業"
    assert ws["B2"].value == "2008傳媒行銷股份有限公司" and ws["B4"].value == "統一企業 健康3D"
    assert ws["B6"].value == "2027/1/7-2027/2/3"
    assert [ws.cell(8, c).value for c in range(1, 8)] == ["媒體型態", "播出時段", "定價", "單位", "總曝光次數", "合計", "執行說明"]
    assert [ws.cell(9, c).value for c in (3, 5, 6, 7)] == [416667, 320000, 250000, "1/7-2/3"]
    assert [ws.cell(10, c).value for c in (3, 5, 6)] == [104167, 80000, "回饋"]
    assert ws.cell(10, 6).font.color.rgb.endswith("0000FF")
    assert "G9:G10" in [str(m) for m in ws.merged_cells.ranges]          # 執行說明同走期合併
    assert [ws.cell(11, c).value for c in (3, 5, 6)] == [520833, 400000, 250000]
    for x in ("Budget (net) :", "AC 3% :", "5% Tax :", "TOTAL :", 7500, 12875, 270375):
        assert x in v
    rem = [x for x in v if isinstance(x, str) and x.startswith("※")]
    assert len(rem) == 5 and rem[4] == h8.EXTRA_REMARK_DEFAULT and "不可抗力" in rem[3]


def test_extra_remarks_and_ac_editable():
    v = _vals(_ws(ac_pct=0, extra_remarks=""))
    assert len([x for x in v if isinstance(x, str) and x.startswith("※")]) == 4
    assert "AC 0% :" in v and 262500 in v           # 250,000 + 0 + 12,500


def test_different_runs_not_merged():
    d = dict(D, rows=[D["rows"][0], dict(D["rows"][1], start=date(2027, 2, 4), end=date(2027, 2, 10))])
    ws = load_workbook(io.BytesIO(h8.build_excel(d))).active
    assert ws.cell(10, 7).value == "2/4-2/10" and ws["B6"].value == "2027/1/7-2027/2/10"
    assert not [m for m in ws.merged_cells.ranges if m.min_col == 7]


def test_preview_and_format_option():
    html = h8.preview_html(D)
    assert "2008傳媒行銷股份有限公司" in html and "$270,375" in html and "rowspan='2'" in html
    assert "2008傳媒" in h.FORMATS

# -*- coding: utf-8 -*-
"""健康視CUE 凱絡格式（樣張：統一 PH9.0 1201-1229 付費＋0104-0129 專案回饋）。"""
import io
from datetime import date

from openpyxl import load_workbook

import health_carat as hk
import health_cue as h

D = dict(format="凱絡", client="統一", ad_name="PH9.0", sign_deadline=date(2026, 11, 27), rows=[
    {"seconds": 15, "start": date(2026, 12, 1), "end": date(2026, 12, 29), "days": "每日", "net": 250000,
     "impressions": 384000, "label": ""},
    {"seconds": 15, "start": date(2027, 1, 4), "end": date(2027, 1, 31), "days": "每日", "net": 0,
     "impressions": 384000, "label": "專案回饋"},
])


def _wb(d=D):
    return load_workbook(io.BytesIO(hk.build_excel(d, made=date(2026, 11, 25))))


def _vals(ws):
    return [c.value for row in ws.iter_rows() for c in row if c.value is not None]


def test_one_sheet_per_period_matches_sample():
    wb = _wb()
    assert wb.sheetnames == ["全民健康視 1201-1229", "全民健康視 0104-0131"]   # 依列的走期（樣張分頁名 0129 與內文 1/31 不一致）
    ws = wb.worksheets[0]
    assert ws["A1"].value == "凱絡媒體服務(股)公司媒體排期表"
    assert [ws["H2"].value, ws["H3"].value, ws["H4"].value] == ["統一", "PH9.0", "2026/11/25"]
    assert [ws["A4"].value, ws["A5"].value] == ["2026年12月", "2026.12.01-2026.12.29"]
    assert [ws.cell(6, c).value for c in range(1, 10)] == hk.HEADS
    assert [ws.cell(9, c).value for c in range(1, 10)] == [
        "全民健康視", "全台全科診所", "07:00-22:00", "15秒影片\n1920x1080 (MP4)", "300面", 375000, 384000, 250000, "12/1-12/29"]
    v = _vals(ws)
    for x in ("Sub-Total", "A.C　3%", "-", "VAT　5%", 12500, "Grand-Total", 262500,
              "4.請於11/27(五)中午前簽回Cue表確認，並傳真至(02)2717-3011，謝謝", "5.請款說明：12月媒體費$250,000(Net)",
              "部主管：_________", "承辦PM：_________"):
        assert x in v, x


def test_rebate_sheet():
    ws = _wb().worksheets[1]
    assert ws.cell(9, 8).value == "專案回饋" and ws.cell(9, 8).font.color.rgb.endswith("FF0000")
    assert ws.cell(9, 9).value == "1/4-1/31"
    v = _vals(ws)
    assert v.count("專案回饋") == 2 and 12500 not in v      # Sub-Total 顯示文字、無 VAT／Grand
    assert "5.請款說明：1月媒體費專案回饋" in v


def test_same_period_rows_share_sheet():
    d = dict(D, rows=[D["rows"][0], dict(D["rows"][1], start=D["rows"][0]["start"], end=D["rows"][0]["end"])])
    wb = _wb(d)
    assert len(wb.worksheets) == 1
    ws = wb.worksheets[0]
    assert ws.cell(10, 8).value == "專案回饋" and 262500 in _vals(ws)


def test_preview_and_format_option():
    html = hk.preview_html(D, made=date(2026, 11, 25))
    assert html.count(hk.TITLE) == 2 and "262,500" in html
    assert "凱絡" in h.FORMATS

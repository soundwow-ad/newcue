"""範本型專案 CUE（全家三線音波 A 專案）：公式保留、快取值正確、存檔 rows 合計對得上。"""
import io
import os
import sys

import openpyxl

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import template_projects as tp  # noqa: E402

NAME = "全家 三線音波 300萬 A專案（0930）"
P = tp.TEMPLATE_PROJECTS[NAME]


def _build(client="測試客戶"):
    x, vals = tp.build_xlsx(P, client)
    return x, vals, openpyxl.load_workbook(io.BytesIO(x)).worksheets[0], \
        openpyxl.load_workbook(io.BytesIO(x), data_only=True).worksheets[0]


def test_formulas_kept_and_cached():
    _, _, f, v = _build()
    assert f["E6"].value == "=6*3*28" and v["E6"].value == 504
    assert f["E7"].value == "=E6" and v["E7"].value == 504
    assert f["I6"].value == "=SUM(E6:H6)" and v["I6"].value == 1602
    assert f["H36"].value == "=10*9*7" and v["H36"].value == 630
    assert v["I54"].value == 76344
    assert round(v["J55"].value) == 4241333
    assert isinstance(v["A12"].value, str) and "FAMILY RADIO" in v["A12"].value


def test_client_name_filled():
    _, _, f, _ = _build("甲公司")
    assert f["A3"].value == "TO：甲公司"
    assert "甲公司" in f["I59"].value
    assert tp.CLIENT_PLACEHOLDER not in (f["A3"].value + f["I59"].value)


def test_rows_for_ragic():
    _, vals, _, _ = _build()
    rows = tp.build_rows(P, vals)
    assert len(rows) == 36   # 6 個廣播區塊 × 6 區；新鮮視列無檔次略過
    assert sum(r["spots"] for r in rows) == 76344
    assert all(len(r["schedule"]) == 96 for r in rows)
    gross, net = tp.project_price(P, vals)
    assert (gross, net) == (3000000, 2857143)


def test_pdf_renders():
    from pdf_converter import xlsx_bytes_to_pdf_bytes
    x, _, _, _ = _build()
    pdf, _, err = xlsx_bytes_to_pdf_bytes(x, "t.xlsx")
    assert pdf, err

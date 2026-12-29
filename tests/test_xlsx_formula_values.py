# -*- coding: utf-8 -*-
"""簡易模式代理商（2008／凱絡）下載給「公式版＋值版快取」（12-29 Cristy：凱絡-純喫茶下載後沒公式）。"""
import dataclasses
import io
from datetime import date

import pytest
from openpyxl import load_workbook

import simple_excel as se
import simple_model as sm
from fixtures_simple import sheetdata
from xlsx_formula_values import merge_formula_values

CASES = [
    ("ag_2008_fam", date(2026, 6, 8), date(2026, 6, 28)),
    ("ag_2008_wjf", date(2027, 1, 20), date(2027, 2, 8)),     # 分頁名含 &（萬家福&樂家康）
    ("ag_carat_fam", date(2026, 9, 7), date(2026, 9, 28)),
    ("ag_carat_wjf", date(2027, 1, 20), date(2027, 2, 8)),
]


def _formulas(x):
    wb = load_workbook(io.BytesIO(x))
    return [(ws.title, c.coordinate, c.value) for ws in wb.worksheets for r in ws.iter_rows() for c in r
            if isinstance(c.value, str) and c.value.startswith("=")]


@pytest.mark.parametrize("key,s,e", CASES)
@pytest.mark.parametrize("budget", [262500, 777777])
def test_公式保留且每格都有快取值等於值版(key, s, e, budget):
    m = sm.build_model(key, budget, s, e, client="凱絡媒體服務股份有限公司", product="純喫茶", data=sheetdata())
    for sh in m.sheets:
        sub = dataclasses.replace(m, sheets=[sh])
        val = se.render(sub, formulas=False)
        x = merge_formula_values(se.render(sub, formulas=True), val)
        forms = _formulas(x)
        assert forms, key
        cached = load_workbook(io.BytesIO(x), data_only=True)
        vwb = load_workbook(io.BytesIO(val))
        for t, co, f in forms:
            assert cached[t][co].value is not None, (key, t, co, f)
            assert cached[t][co].value == vwb[t][co].value, (key, t, co, f)


def test_總價與費用列是公式():
    m = sm.build_model("ag_carat_wjf", 262500, date(2027, 1, 20), date(2027, 2, 8), data=sheetdata())
    sub = dataclasses.replace(m, sheets=[m.sheets[0]])
    x = merge_formula_values(se.render(sub, formulas=True), se.render(sub, formulas=False))
    ws = load_workbook(io.BytesIO(x)).worksheets[0]
    assert ws["I8"].value == "=G8*H8"                       # 總價＝統一價×檔數
    assert ws["J13"].value.startswith("=ROUND(")            # VAT 四捨五入同值版
    assert ws["J14"].value == "=SUM(J11:J13)"               # Grand-Total


def test_子公司組合照舊給值版():
    import simple_cue
    m = sm.build_model("sub_qp_fv", 250000, date(2026, 6, 8), date(2026, 6, 28), data=sheetdata())
    val = se.render(m, formulas=False)
    assert simple_cue._agency_dl_xlsx(m, val) is val

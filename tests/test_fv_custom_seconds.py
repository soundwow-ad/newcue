# -*- coding: utf-8 -*-
"""新鮮視自填秒數：CUE 顯示原秒數，計價以 5 秒無條件進位（83→85、86→90）。"""
import pytest

from calculator import calculate_plan_data
from estimate_v2 import MODE_BUDGET, estimate_line
from utils import billing_seconds, get_sec_factor

REGS = ["北區", "桃竹苗", "中區", "雲嘉南", "高屏", "東區"]
FACTORS = {"新鮮視": {10: 0.5, 15: 0.75, 20: 1.0, 30: 1.5}, "全家廣播": {10: 0.5, 20: 1.0}}


def _db():
    d = {"Day_Part": "x", "_Region_Std_Spots": {"全省": 504}, "Std_Spots": 504, "全省": [500000, 360000]}
    for r in REGS:
        d[r], d["_Region_Std_Spots"][r] = [120000, 90000], 336
    return {"新鮮視": d}


@pytest.mark.parametrize("sec,bill", [(83, 85), (85, 85), (86, 90), (20, 20), (1, 5)])
def test_計價秒數(sec, bill):
    assert billing_seconds("新鮮視", sec) == bill
    assert get_sec_factor("新鮮視", sec, FACTORS) == get_sec_factor("新鮮視", bill, FACTORS)


def test_其他平台不進位():
    assert billing_seconds("全家廣播", 83) == 83
    assert get_sec_factor("全家廣播", 83, FACTORS) != get_sec_factor("全家廣播", 85, FACTORS)


def _plan(sec):
    cfg = {"新鮮視": {"share": 100, "sec_shares": {sec: 100}, "is_national": True, "regions": ["全省"]}}
    return calculate_plan_data(cfg, 500000, 30, _db(), FACTORS, {}, REGS)


def test_CUE顯示83秒但以85秒計價():
    rows83, list83, _ = _plan(83)
    rows85, list85, _ = _plan(85)
    assert {r["seconds"] for r in rows83} == {83}
    assert [r["spots"] for r in rows83] == [r["spots"] for r in rows85] and list83 == list85


def test_預估核算備註():
    r = estimate_line("新鮮視", "全省", 83, 500000, MODE_BUDGET, _db(), FACTORS)
    r85 = estimate_line("新鮮視", "全省", 85, 500000, MODE_BUDGET, _db(), FACTORS)
    assert r["檔次"] == r85["檔次"] and "以 85 秒計價" in r["note"] and r["秒數"] == 83

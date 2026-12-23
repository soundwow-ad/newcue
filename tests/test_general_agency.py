"""一般CUE 套 2008／凱絡版面（general_agency.py；12-23）：定價照代理商牌價、專案價照一般CUE。"""
from datetime import date

import agency_cue as ac
import general_agency as ga

S, E = date(2027, 3, 1), date(2027, 3, 30)
REGS = ["北區", "桃竹苗", "中區", "雲嘉南", "高屏", "東區"]


def _rows():
    rad = [{"media": "全家廣播", "region": r, "seconds": 20, "spots": 640, "schedule": [22] * 30, "daypart": "07-23",
            "rate_display": 133120, "pkg_display": 133120, "is_pkg_member": True, "nat_pkg_display": 533120} for r in REGS]
    reb = [{"media": "全家廣播", "region": r, "seconds": 20, "spots": 64, "schedule": [2] * 30, "daypart": "07-23",
            "rate_display": 13312, "pkg_display": "回饋", "is_pkg_member": False, "is_rebate": True} for r in REGS]
    cf = [{"media": "家樂福", "region": "全省量販", "seconds": 20, "spots": 526, "schedule": [18] * 30,
           "rate_display": 375564, "pkg_display": 375564, "is_pkg_member": False},
          {"media": "家樂福", "region": "全省超市", "seconds": 20, "spots": 901, "schedule": [30] * 30,
           "rate_display": "計量販", "pkg_display": "計量販", "is_pkg_member": False}]
    return rad + reb + cf


def test_定價照代理商牌價_專案價照一般CUE(monkeypatch):
    pricing = {("2008傳媒", ac.PLATFORM_FAMILY): {20: 2550}, ("2008傳媒", ac.PLATFORM_WJF): {20: 4000}}
    monkeypatch.setattr(ga, "_agency_pricing", lambda: pricing)
    m = ga.build_model("2008傳媒", _rows(), 700000, S, E)
    fam, wjf = m["sheets"]
    main, reb = fam["rows"]
    assert main["region_label"] == "全省" and main["spots"] == 640          # 六區併成一列全省
    assert main["list_total"] == 2550 * 640 and reb["list_total"] == 2550 * 64
    assert reb["net_display"] == "回饋"
    mag, sup = wjf["rows"]
    assert mag["list_total"] == 4000 * 526 and sup["net_display"] == ac.NET_ON_MAG
    assert main["net_display"] + mag["net_display"] == 700000              # 專案價合計＝一般CUE 預算
    assert "AC" not in str(fam["fees"]) or fam["fees"].get("no_ac")


def test_全家只能全省():
    assert ga.config_problems({"全家廣播": {"is_national": False}, "新鮮視": {"is_national": True}})
    assert not ga.config_problems({"全家廣播": {"is_national": True}, "家樂福": {}})


def test_備註請款比照代理商CUE(monkeypatch):
    monkeypatch.setattr(ga, "_agency_pricing", lambda: None)
    m = ga.build_model("凱絡", _rows(), 700000, S, E)
    assert m["remarks"] == ac.default_remarks("凱絡", date(2027, 2, 26))
    assert m["payment_note"] == ac.default_payment_note(S, E, 700000)
    assert m["carat_uni_head"].startswith("專案價")
    assert ga.build_model("2008傳媒", _rows(), 700000, S, E)["remarks"] == ac.default_remarks("2008傳媒")

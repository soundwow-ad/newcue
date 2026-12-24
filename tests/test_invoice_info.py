# -*- coding: utf-8 -*-
"""發票資訊計算：張數、現折、製作費、備註、缺項（spec 回簽訂檔與發票申請 §2）。"""
from datetime import date

import cue_store as cs
import invoice_info as ii
from ragic_booking import order_from_cue as oc


def _snap(nets=(400000,), prod=0, disc="", **cust):
    ws = [{"label": "", "start": date(2027, 1 + i, 1), "end": date(2027, 1 + i, 15),
           "rows": [{"platform": "全家廣播", "region": "全省", "seconds": 20, "spots": 10, "net": n, "kind": "main", "schedule": []}]}
          for i, n in enumerate(nets)]
    return cs.make_snapshot("一般CUE", {"client": "甲", "product": "產品乙", "prod_cost": prod}, ws,
                            customer=dict({"編號": "C1", "名稱": "甲公司", "統編": "12345675", "主管": "李", "類別": "直客",
                                           "客服": ["陳"], "現折": disc}, **cust))


def _inp(snap, **kw):
    return dict(ii.default_input(snap), **kw)


def test_扣現折後開():
    s = _snap(disc="0.02")
    i = _inp(s, disc=ii.NET_OF_DISC, dates=["2026-12-24"])
    assert ii.build_items(s, i)[0]["amount"] == 392000 and ii.order_disc(i) == "0.02"
    assert ii.suggest(s, i) == "2026/12/24 開 392,000（未稅，已扣現折 2%）"
    assert ii.missing(s, i) == []


def test_開全額也要寫明():
    s = _snap(disc="0.02")
    i = _inp(s, disc=ii.FULL, dates=["2026-12-24"])
    assert ii.suggest(s, i).startswith("2026/12/24 開 400,000（未稅，現折 2% 不扣，開全額）")


def test_客戶有現折時一定要選():
    s = _snap(disc="0.02")
    assert "現折開立方式" in ii.missing(s, _inp(s))[0]
    assert "客戶有現折 2%" in ii.missing(s, _inp(s, disc=ii.NO_DISC))[0]
    assert ii.missing(_snap(), _inp(_snap())) == []          # 沒有現折不用選


def test_分兩次第二次自動算():
    s = _snap((250000,))
    i = _inp(s, mode=ii.TWICE, dates=["2027-01-04", "2027-02-01"], amounts=[200000])
    assert [x["amount"] for x in ii.build_items(s, i)] == [200000, 50000]
    assert "第2張 2027/02/01 開 50,000（未稅）" in ii.suggest(s, i)
    assert ii.missing(s, i) == []
    assert "第2次金額要大於 0" in ii.missing(s, dict(i, amounts=[250000]))[0]
    assert ii.missing(s, dict(i, dates=["2027-01-04"])) == []      # 開立日非必填


def test_多波合開與分波():
    s = _snap((100000, 50001), disc="0.02")
    m = _inp(s, disc=ii.NET_OF_DISC, dates=["2027-02-28"])
    assert m["mode"] == ii.MERGED and len(ii.build_items(s, m)) == 1
    assert ii.order_dates(s, m) == ["2027/02/28"] * 2 and "2 波合開一張" in ii.suggest(s, m)
    w = dict(m, mode=ii.BY_WAVE, dates=["2027-01-20", "2027-02-20"])
    assert [x["amount"] for x in ii.build_items(s, w)] == [98000, 49001]
    assert ii.order_dates(s, w) == ["2027/01/20", "2027/02/20"]
    assert sum(x["amount"] for x in ii.build_items(s, w)) == ii.expected_total(s, w)
    orders = oc.build_orders(s, 發票開立日=ii.order_dates(s, w))
    assert [o.發票開立日業務 for o in orders] == ["2027/01/20", "2027/02/20"]


def test_製作費另開且不扣現折():
    s = _snap((200000,), prod=8000, disc="0.02")
    i = _inp(s, disc=ii.NET_OF_DISC, dates=["2027-01-20"], prod_company=ii.COMPANIES[2])
    a, b = ii.build_items(s, i)
    assert (a["amount"], b["amount"], b["kind"], b["date"]) == (196000, 8000, "製作費", "2027-01-20")
    assert "8,000（未稅，製作費）" in ii.suggest(s, i) and "開立公司 聲活" in ii.suggest(s, i)
    one = ii.build_items(s, dict(i, prod=ii.PROD_TOGETHER))
    assert len(one) == 1 and one[0]["amount"] == 204000


def test_自訂多張檢查合計與抬頭():
    s = _snap((100000,))
    i = _inp(s, mode=ii.CUSTOM, count=2, dates=["2027-01-04", "2027-01-04"], amounts=[60000, 30000],
             titles=["", "乙公司"], taxes=["", "123"])
    miss = "；".join(ii.missing(s, i))
    assert "合計 90,000 要等於應開總額 100,000" in miss and "統編「123」不正確" in miss
    i.update(amounts=[60000, 40000], taxes=["", "87654322"])
    assert ii.missing(s, i) == [] and "，抬頭 乙公司，統編 87654322" in ii.suggest(s, i)


def test_備註打什麼就是什麼():
    s = _snap(disc="0.02")
    text = "拆50萬\n  電子發票 "
    i = _inp(s, disc=ii.NET_OF_DISC, dates=["2027-01-20"], remark=text)
    assert ii.pack(s, i)["remark"] == text                                   # 原文，不加標籤、不自動補字
    assert ii.missing(s, i) == []
    p = _snap()
    assert ii.suggest(p, _inp(p)) == "" and ii.quick_remarks(p, _inp(p))[0] == ("鉛筆備註", "請鉛筆備註:0101-0115 產品乙")   # 一般案子欄位就夠


def test_舊存檔開啟不算異動_改了才算():
    old = _snap()
    old["review"] = {"params": {"發票開立日": {"__date__": "2027-02-12"}, "現折": "0"}}
    new = _snap()
    new["invoice"] = ii.pack(new, ii.input_of(old))
    assert new["invoice"]["input"]["dates"] == ["2027-02-12"] and not cs.has_changes(old, new)
    new["invoice"] = ii.pack(new, dict(ii.input_of(old), dates=["2027-02-15"]))
    assert cs.diff_summary(old, new) == ["發票資訊修改"]


def test_訂檔收入被改過要提醒():
    s = _snap((100000,), prod=5000)
    o = oc.build_orders(s)
    assert ii.order_gap(s, o, _inp(s)) == ""
    o[0].收入明細[0]["實收金額未稅"] = 90000
    assert "95,000" in ii.order_gap(s, o, _inp(s))


def test_波段數改變要重選():
    s = _snap((1, 2))
    assert "請重選" in ii.missing(s, _inp(s, mode=ii.ONE))[-1]


def test_開立公司對應():
    i = _inp(_snap())
    assert ii.company_full(i, "東吳") == "東吳廣告股份有限公司" and ii.company_full(i, "錄音室") == ii.COMPANIES[2]
    assert ii.company_full(dict(i, company=ii.COMPANIES[1]), "東吳") == ii.COMPANIES[1]


def test_統編檢查():
    assert all(ii.tax_ok(x) for x in ("無", "00000005", "12345675"))          # 第 7 碼是 7 有特例
    assert not any(ii.tax_ok(x) for x in ("", None, "-", "_", "12345678", "00000000", "1234567", "80335062.", "１２３４５６７５"))
    ok = dict(dates=["2027-01-20"], disc=ii.NO_DISC)
    for bad in ("-", "80335062.", ""):
        s = _snap()
        s["customer"]["統編"] = bad
        assert any("統編" in x for x in ii.missing(s, _inp(s, **ok))), bad     # 主檔代用值不能直接帶
        assert ii.missing(s, _inp(s, **ok, tax="00000005")) == [] == ii.missing(s, _inp(s, **ok, tax="無"))
    s = _snap()
    assert any("統編也要填" in x for x in ii.missing(s, _inp(s, **ok, title="別家公司")))   # 只改抬頭會變成抬頭統編不同家
    assert ii.missing(s, _inp(s, **ok)) == []

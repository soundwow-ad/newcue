# -*- coding: utf-8 -*-
"""第 3 階段：客服身分、客戶缺項提醒、核對清單、發票預覽。"""
import cue_store as cs
import invoice_info as ii
import invoice_preview as ip
import order_check as oc2
import ragic_ui
from ragic_booking import order_from_cue as oc
from tests.test_invoice_info import _inp, _snap


def test_客服依群組判斷():
    assert oc2.is_service({"groups": ["EVERYONE", "客服部"]})
    assert not oc2.is_service({"groups": ["業務"]}) and not oc2.is_service(None)
    assert oc2.is_service({"groups": ["Service"]}, "service，營運") and not oc2.is_service({"groups": ["客服"]}, "Service")


def test_客服可訂檔但不是主管(monkeypatch):
    monkeypatch.setenv("RAGIC_REVIEWERS", "boss@x.com")
    monkeypatch.setenv("RAGIC_SALES_CAN_BOOK", "false")
    ragic_ui.st.session_state.clear()
    ragic_ui.st.session_state[ragic_ui.SS_USER] = {"email": "s@x.com", "name": "客服甲", "groups": ["客服"]}
    assert ragic_ui.__dict__.get("_orig_can_book", ragic_ui.can_book)() and not ragic_ui.is_reviewer()
    ragic_ui.st.session_state.clear()


def test_客戶主檔缺項():
    assert oc2.customer_gaps({"編號": "C1", "主管": "", "類別": "", "業務": ["甲"], "統編": "1"}) == ["主管", "客戶類別"]
    assert oc2.customer_gaps(None) == [] and oc2.customer_gaps({"主管": ""}) == []


def _od(s, **p):
    p = dict({"公司": "東吳", "類別": "商品", "現折": "0.02", "退佣": "0.15", "客服": ["陳"]}, **p)
    return {"params": p, "orders": oc.build_orders(s, applicant="客服甲", company="東吳", 發票開立日="2026/12/24")}


def test_核對清單內容與提醒():
    s = _snap(disc="0.02", 退佣="0.1")
    s["owner"], s["save_no"] = {"name": "業務乙"}, "S1-001"
    s["invoice"] = ii.pack(s, _inp(s, disc=ii.NET_OF_DISC, dates=["2026-12-24"]))
    rows = {k: (v, w) for k, v, w in oc2.rows(s, _od(s), version="v2", sender="客服甲", sign="回簽.pdf")}
    assert rows["CUE 版本"] == ("S1-001　v2", "") and rows["業務／送出人"][0].endswith("／客服甲")
    assert "10 檔" in rows["走期／平台"][0] and "400,000 元" in rows["走期／平台"][0]
    assert rows["現折"] == ("2%（扣現折後開）", "") and "主檔 10%" in rows["退佣"][1]
    assert rows["發票 1/1"][0] == "2026/12/24 開 392,000（未稅）｜甲公司｜12345678｜東吳廣告股份有限公司"
    dirty = oc2.rows(s, _od(s), version="v2", sender="x", sign="", dirty=True)
    assert "還沒存檔" in dirty[0][2]


def test_發票預覽():
    s = _snap(disc="0.02")
    s["invoice"] = ii.pack(s, _inp(s, mode=ii.TWICE, disc=ii.NET_OF_DISC, dates=["2026-12-24", "2027-01-24"], amounts=[200000], remark="拆兩次<"))
    html = ip.invoice_html(s, _od(s)["orders"], applicant="客服甲", sign="回簽.pdf")
    assert len(ip.forms(s)) == 1 and "發票申請單 1／1" in html and "待開立" in html
    assert "200,000" in html and "192,000" in html and "拆兩次&lt;" in html and "【" not in html and "miss" not in html.split("</style>")[1]
    assert "未填" in ip.invoice_html(_snap())                       # 還沒填、還沒帶訂檔也能看


def test_發票預覽_分波與製作費各一張單_文字跳脫():
    s = _snap((100000, 50000), prod=8000)
    s["customer"]["名稱"] = "<b>甲</b>"
    s["invoice"] = ii.pack(s, _inp(s, mode=ii.BY_WAVE, dates=["2027-01-20", "2027-02-20"]))
    html = ip.invoice_html(s, _od(s)["orders"])
    assert len(ip.forms(s)) == 3 and "（製作費）" in html and "<b>甲</b>" not in html

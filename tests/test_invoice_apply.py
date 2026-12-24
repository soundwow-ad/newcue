# -*- coding: utf-8 -*-
"""第 5 階段：送出訂檔後建立發票申請單（走假 Ragic，用正式的寫入程式）。"""
import pytest

import fake_ragic as fr
import invoice_info as ii
from ragic_booking import fields as rf
from ragic_booking import invoice_apply as ia
from ragic_booking import write as rw
from tests.test_fake_ragic import _book, fake  # noqa: F401


def _ready(tmp_path, cust="測試餅乾", waves=1, **inp):
    snap, _o, res, _a = _book(tmp_path, rf.search_customers(cust)[0], waves)
    assert res["ok"], res
    snap["booking"] = {"cue_id": res["cue_id"], "orders": res["orders"]}
    _inv(snap, **dict({"dates": ["2027-02-01", "2027-03-01"], "remark": "請鉛筆備註:甲\n第二行"}, **inp))
    return snap


def _inv(snap, **inp):
    snap["invoice"] = ii.pack(snap, dict(ii.input_of(snap), **inp))


def _go(snap, tmp_path):
    f = tmp_path / "回簽.pdf"
    snap["invoice_apply"] = ia.apply_all(snap, applicant="測試客服", files={"cue": str(f), "sign": str(f)}, order_company="東吳")
    return snap["invoice_apply"]


def _forms():
    return [fr._out(ia.FORM_INVOICE, r, x, False) for r, x in fr.STORE.forms.get(ia.FORM_INVOICE, {}).items()]


def test_單張_欄位與讀回比對(fake, tmp_path):   # noqa: F811
    ap = _go(_ready(tmp_path), tmp_path)
    f, = _forms()
    assert not ap["error"] and ap["forms"][0]["diff"] == [] and ap["forms"][0]["no"] == f["單號"]
    assert f["開立公司"] == "東吳廣告股份有限公司" and f["開立發票頭抬頭"] == "測試食品股份有限公司"
    assert (f["開立發票統編"], f["發票開立日"], f["備註"]) == ("00000005", "2027/02/01", "請鉛筆備註:甲\n第二行")   # 備註原文
    assert f["申請人"] == "測試客服" and f["實收金額總計(未稅)"] == "200000" and f["訂檔CUE表"].endswith("回簽.pdf")
    assert [k for k, _t in ia.messages(ap)] == ["success"]


def test_重送與存檔遺失都不重複(fake, tmp_path):   # noqa: F811
    snap = _ready(tmp_path)
    _go(snap, tmp_path)
    _go(snap, tmp_path)
    snap.pop("invoice_apply")            # 回寫 CUE 存檔失敗 → 沒記到
    ap = _go(snap, tmp_path)
    assert len(_forms()) == 1 and "沿用" in ap["forms"][0]["note"] and not ia.pending(snap, "東吳")


def test_人工已申請就擋下_退回的不算(fake, tmp_path):   # noqa: F811
    snap = _ready(tmp_path)
    no = rw.read_record(rf.FORM_ORDER, snap["booking"]["orders"][0]["rid"])["訂檔單號"]
    rid = fr.STORE.put(ia.FORM_INVOICE, {ia.InvF.訂檔單號: no, "單號": "TC-1", "簽核狀態": "P", ia.InvF.發票開立日: "2027/01/05"})
    ap = _go(snap, tmp_path)
    assert "TC-1" in ap["error"] and not ap["forms"] and len(_forms()) == 1
    fr.STORE.forms[ia.FORM_INVOICE][rid]["簽核狀態"] = "REJ"
    assert not _go(snap, tmp_path)["error"] and len(_forms()) == 2


def test_分兩次開用同一張單(fake, tmp_path):   # noqa: F811
    ap = _go(_ready(tmp_path, mode=ii.TWICE, amounts=[150000]), tmp_path)
    f, = _forms()
    assert (f["開立二次發票"], f["二次開立發票日"]) == ("待開立", "2027/03/01") and not ap["forms"][0]["diff"]


def test_多波合開一張_分波各一張(fake, tmp_path):   # noqa: F811
    snap = _ready(tmp_path, waves=2, mode=ii.MERGED)
    _go(snap, tmp_path)
    assert len(_forms()) == 1
    fr.STORE.forms.pop(ia.FORM_INVOICE)
    snap.pop("invoice_apply")
    _inv(snap, mode=ii.BY_WAVE)
    ap = _go(snap, tmp_path)
    assert [f["發票開立日"] for f in _forms()] == ["2027/02/01", "2027/03/01"]
    assert len({f["order_no"] for f in ap["forms"]}) == 2


def test_零元波不建_合開掛有金額的波(fake, tmp_path):   # noqa: F811
    snap = _ready(tmp_path, waves=2, mode=ii.BY_WAVE)
    snap["waves"][0]["rows"][0]["net"] = 0
    assert [f["wave"] for f in ia.plan(snap)] == [2]
    _inv(snap, mode=ii.MERGED)
    assert [f["wave"] for f in ia.plan(snap)] == [2]


def test_建到一半失敗_重送只補沒完成的(fake, tmp_path):   # noqa: F811
    snap = _ready(tmp_path, waves=2, mode=ii.BY_WAVE)
    real, n = rw.create_record_with_files, []

    def flaky(*a, **k):
        n.append(1)
        return rw.WriteResult(ok=False, form=ia.FORM_INVOICE, error="斷線") if len(n) == 2 else real(*a, **k)
    snap["invoice_apply"] = ia.apply_all(snap, applicant="x", order_company="東吳", creator=flaky)
    assert "斷線" in snap["invoice_apply"]["error"] and ia.pending(snap, "東吳") == 1
    snap["invoice_apply"] = ia.apply_all(snap, applicant="x", order_company="東吳")
    assert not snap["invoice_apply"]["error"] and len(_forms()) == 2


def test_回錯誤但其實建好_沿用(fake, tmp_path):   # noqa: F811
    def lying(*a, **k):
        rw.create_record_with_files(*a, **k)
        return rw.WriteResult(ok=False, form=ia.FORM_INVOICE, error="Post-workflow")
    ap = ia.apply_all(_ready(tmp_path), applicant="x", order_company="東吳", creator=lying)
    assert not ap["error"] and len(ap["forms"]) == len(_forms()) == 1 and "已建立" in ap["forms"][0]["note"]


@pytest.mark.parametrize("change", [{"mode": ii.CUSTOM, "amounts": [100000, 100000]}, {"dates": ["2027-02-09"]}, {"remark": "改"}])
def test_送過後又改_不多建只提醒(fake, tmp_path, change):   # noqa: F811
    snap = _ready(tmp_path)
    _go(snap, tmp_path)
    _inv(snap, **change)
    assert ia.stale(snap, "東吳")
    ap = _go(snap, tmp_path)
    assert "又改過" in ap["error"] and len(_forms()) == 1


def test_比對抓得到統編差一碼():
    p = {ia.InvF.開立發票統編: "22102023", ia.InvF.實收金額總計: "1,000"}
    rec = {"開立發票統編": "22102024", "實收金額總計(未稅)": "1000"}
    assert [x.split("：")[0] for x in ia.compare(p, rec)] == ["開立發票統編"]


def test_沒開始簽核要提醒_缺開立公司擋下(fake, tmp_path):   # noqa: F811
    f = {"no": "TC-9", "rid": "9", "label": "", "order_no": "OD", "date": "", "note": "", "diff": [], "sign": "N"}
    assert "開始簽核" in ia.messages({"forms": [f]})[1][1]
    assert ia.blanks(_ready(tmp_path)) == ["發票資訊：開立公司"]


def test_測試失敗關鍵字可試重送(fake, tmp_path):   # noqa: F811
    snap = _ready(tmp_path, remark="測試失敗")
    assert "故意失敗" in _go(snap, tmp_path)["error"]
    assert not _go(snap, tmp_path)["error"]


def test_建單後連動欄位也核對():
    p = {ia.InvF.客戶: "甲公司", ia.InvF.平台: ["新鮮視", "企頻"], ia.InvF.除佣實收總計: "100.50"}
    rec = {"客戶": "乙公司", "平台": ["企頻", "新鮮視"], "除佣實收總計(未稅)": "100.5"}
    assert [x.split("：")[0] for x in ia.compare(p, rec, linked=True)] == ["客戶"] and ia.compare(p, rec) == []


def test_沒填開立日_先不建單_補了才建(fake, tmp_path):   # noqa: F811
    from ragic_booking import invoice_change as ic
    snap = _ready(tmp_path, dates=[])
    assert ii.missing(snap, ii.input_of(snap)) == [] and ia.missing(snap, "東吳") == []
    ap = _go(snap, tmp_path)
    assert not ap["forms"] and not ap["error"] and ap["wait"] == 1 and not _forms()
    assert any("沒填開立日" in t for _k, t in ia.messages(ap))
    _inv(snap, dates=["2027-02-01"])
    snap["invoice_apply"] = ic.sync(snap, applicant="測試客服", order_company="東吳")
    assert [f["發票開立日"] for f in _forms()] == ["2027/02/01"] and not snap["invoice_apply"]["wait"]
    _inv(snap, dates=[])                              # 已建單後清掉日期：不能把 Ragic 的日期清空
    ap = ic.sync(snap, applicant="測試客服", order_company="東吳")
    assert _forms()[0]["發票開立日"] == "2027/02/01" and "開立日是空的" in ap["forms"][0]["todo"][0]


def test_分波_只填一波_先建那一波(fake, tmp_path):   # noqa: F811
    from ragic_booking import invoice_change as ic
    snap = _ready(tmp_path, waves=2, mode=ii.BY_WAVE, dates=["2027-02-01", ""])
    ap = _go(snap, tmp_path)
    assert len(_forms()) == 1 and ap["wait"] == 1 and not ap["error"]
    _inv(snap, dates=["2027-02-01", "2027-03-01"])
    snap["invoice_apply"] = ic.sync(snap, applicant="測試客服", order_company="東吳")
    assert sorted(f["發票開立日"] for f in _forms()) == ["2027/02/01", "2027/03/01"]
    assert not snap["invoice_apply"]["wait"] and not snap["invoice_apply"]["error"]

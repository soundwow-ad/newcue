# -*- coding: utf-8 -*-
"""第 6 階段：異動回簽 CUE（走假 Ragic，用正式的寫入程式）。"""
import copy
from datetime import date

import pytest

import fake_ragic as fr
import invoice_info as ii
import ragic_ui
from ragic_booking import fields as rf
from ragic_booking import invoice_apply as ia
from ragic_booking import invoice_change as ic
from ragic_booking import order_change as ch
from ragic_booking import order_from_cue as oc
from ragic_booking import write as rw
from tests.test_fake_ragic import _book, fake  # noqa: F401

PARAMS = dict(applicant="測試客服", company="東吳", 收款日期="2027/03/31", 發票開立日="2027/02/01")


@pytest.fixture
def env(fake, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setattr(ragic_ui, "change_enabled", lambda: True)
    f = tmp_path / "回簽.pdf"
    return tmp_path, f


def _ready(env, waves=2, cust="測試汽車", **inp):
    tmp, _f = env
    snap, _o, res, _a = _book(tmp, rf.search_customers(cust)[0], waves)
    snap["booking"] = {"cue_id": res["cue_id"], "orders": res["orders"]}
    snap["invoice"] = ii.pack(snap, dict(ii.input_of(snap), dates=["2027-02-01", "2027-03-01"], remark="甲", **inp))
    snap["invoice_apply"] = _sync(env, snap)
    assert not snap["invoice_apply"]["error"]
    return snap


def _sync(env, snap):
    return ic.sync(snap, applicant="測試客服", files={"cue": str(env[1]), "sign": str(env[1])}, order_company="東吳")


def _orders(snap, **kw):
    return oc.build_orders(snap, **dict(PARAMS, **kw))


def _send(env, snap, on, monkeypatch, od=None, orders=None):
    monkeypatch.setattr(ch, "today", lambda: on)
    new = env[0] / "新回簽.pdf"
    new.write_bytes(b"new")
    res = ragic_ui._change(snap, orders or _orders(snap), dict({"signback": new}, **(od or {})),
                           {rf.OrderF.訂檔CUE表: str(new), rf.OrderF.客戶回簽檔: str(new)}, "測試客服")
    return res


def _cut(snap, wave, net, spots=None):
    r = snap["waves"][wave]["rows"][0]
    r["net"] = net
    if spots:
        r["spots"] = spots


def _end(snap, i):
    return ch._date(rw.read_record(rf.FORM_ORDER, snap["booking"]["orders"][i]["rid"])["執行結束日期"])


def _all(form):
    return [fr._out(form, r, x, False) for r, x in fr.STORE.forms.get(form, {}).items()]


def test_剛送完沒有差異(env):
    snap = _ready(env)
    items = ch.plan(snap, _orders(snap), on=date(2020, 1, 1))
    assert [x["diff"] for x in items] == [[], []] and {x["route"] for x in items} == {ch.UPDATE}


def test_結束日當天直接更新_隔天走異動單(env):
    snap = _ready(env, 1)
    _cut(snap, 0, 150000)
    end = _end(snap, 0)
    assert ch.plan(snap, _orders(snap), on=end)[0]["route"] == ch.UPDATE
    x = ch.plan(snap, _orders(snap), on=date.fromordinal(end.toordinal() + 1))[0]
    assert x["route"] == ch.FORM and [d[0] for d in x["diff"]] == ["收入明細"]


def test_直接更新_訂檔現折回簽檔與發票都換(env, monkeypatch):
    snap = _ready(env, 1)
    _cut(snap, 0, 150000, 90)
    res = _send(env, snap, date(2020, 1, 1), monkeypatch, orders=_orders(snap, 現折="0.03"))
    assert res["ok"] and not res["changes"] and any("收入明細" in x for x in res["summary"])
    r = rw.read_record(rf.FORM_ORDER, snap["booking"]["orders"][0]["rid"])
    assert (r["實收金額總計(未稅)"], r["平台檔數總計"], r["現折%"]) == ("150000", "90", "0.03")
    assert "新回簽" in r["客戶回簽檔/業務回簽檔"][-1]
    ap = _sync(env, snap)
    f, = _all(ia.FORM_INVOICE)
    assert f["實收金額總計(未稅)"] == "150000" and f["現折%"] == "0.03" and ap["forms"][0]["note"] == "已更新" and not ap["forms"][0]["todo"]


def test_多波_播完的走異動單_沒播完的直接更新(env, monkeypatch):
    snap = _ready(env, 2)
    old = [rw.read_record(rf.FORM_ORDER, o["rid"])["實收金額總計(未稅)"] for o in snap["booking"]["orders"]]
    _cut(snap, 0, 50000)
    _cut(snap, 1, 70000)
    on = date.fromordinal(_end(snap, 0).toordinal() + 1)
    assert on <= _end(snap, 1)
    res = _send(env, snap, on, monkeypatch)
    assert res["ok"], res
    now = [rw.read_record(rf.FORM_ORDER, o["rid"])["實收金額總計(未稅)"] for o in snap["booking"]["orders"]]
    assert now == [old[0], "70000"]
    c = _all(ch.FORM_CHANGE)[-1]
    assert c["單號"].startswith("BC-") and c["訂檔單號"] == res["changes"][0]["order_no"] and "新回簽" in c["訂檔CUE表"]
    before, = c[f"_subtable_{ch.SUB_OLD}"].values()
    after, = c[f"_subtable_{ch.SUB_NEW}"].values()
    assert (before["實收金額(未稅)"], after["實收金額(未稅)"], after["除佣金額(未稅)"]) == (old[0], "50000", "41650")
    # 重送：同內容不再建單
    snap["order_changes"] = res["changes"]
    assert _send(env, snap, on, monkeypatch)["ok"] and len(_all(ch.FORM_CHANGE)) == 2      # 含一張舊的


def test_播完沒改的波段不建單(env, monkeypatch):
    snap = _ready(env, 2)
    _cut(snap, 1, 70000)
    res = _send(env, snap, date.fromordinal(_end(snap, 0).toordinal() + 1), monkeypatch)
    assert res["ok"] and not res["changes"] and len(_all(ch.FORM_CHANGE)) == 1


def test_過期後只改發票開立日_不用異動單(env):
    snap = _ready(env, 1)
    x = ch.plan(snap, _orders(snap, 發票開立日="2027/02/09"), on=date(2030, 1, 1))[0]
    assert x["route"] == ch.SAME and [d[0] for d in x["diff"]] == ["發票開立日"]


def test_過期波段的發票用異動後金額(env, monkeypatch):
    snap = _ready(env, 1)
    _cut(snap, 0, 50000)
    snap["order_changes"] = _send(env, snap, date(2030, 1, 1), monkeypatch)["changes"]
    ap = _sync(env, snap)
    f, = _all(ia.FORM_INVOICE)
    assert f["實收金額總計(未稅)"] == "50000" and f["除佣實收總計(未稅)"] == "41650" and not ap["forms"][0]["todo"]


def test_自行填單_只記錄不建(env, monkeypatch):
    snap = _ready(env, 1)
    _cut(snap, 0, 50000)
    res = _send(env, snap, date(2030, 1, 1), monkeypatch, od={"manual": {1}})
    assert res["ok"] and res["changes"][0]["manual"] and len(_all(ch.FORM_CHANGE)) == 1
    monkeypatch.setattr(ragic_ui, "change_enabled", lambda: False)      # 開關沒開也不建
    assert _send(env, snap, date(2030, 1, 1), monkeypatch)["changes"][0]["manual"]


def test_異動單失敗_訂檔不動可重送(env, monkeypatch):
    snap = _ready(env, 2)
    _cut(snap, 0, 50000)
    _cut(snap, 1, 70000)
    on = date.fromordinal(_end(snap, 0).toordinal() + 1)
    before = copy.deepcopy(fr.STORE.forms[rf.FORM_ORDER])
    monkeypatch.setattr(rf, "_get_json", lambda *_a, **_k: {})
    res = _send(env, snap, on, monkeypatch)
    assert not res["ok"] and "查不到" in res["error"] and not res["partial"]
    assert [o["rid"] for o in res["orders"]] == [o["rid"] for o in snap["booking"]["orders"]]
    assert fr.STORE.forms[rf.FORM_ORDER] == before


def test_更新到一半失敗_後面波段不漏記(env):
    snap = _ready(env, 2)
    bad = rw.WriteResult(ok=False, form="x", error="壞了")
    res = oc.update_booking(snap, _orders(snap), booking=snap["booking"], updater=lambda *_a: bad)
    assert not res["ok"] and [o["wave"] for o in res["orders"]] == [1, 2]
    final = {}
    assert "partial" not in ragic_ui.book_record(dict(final, booking=snap["booking"]), dict(res, partial=False), "x", ok=False)


def test_波段變少_訂檔留著並提醒(env, monkeypatch):
    snap = _ready(env, 2)
    two = copy.deepcopy(snap["waves"][1])
    snap["waves"] = snap["waves"][:1]
    res = _send(env, snap, date(2020, 1, 1), monkeypatch)
    assert res["ok"] and res["dropped"][0]["wave"] == 2 and len(res["orders"]) == 1
    # 又加回來：沿用原訂檔，不重建
    snap["booking"] = {"cue_id": "1", "orders": res["orders"], "dropped": res["dropped"]}
    snap["waves"].append(two)
    res = _send(env, snap, date(2020, 1, 1), monkeypatch)
    assert res["ok"] and len(fr.STORE.forms[rf.FORM_ORDER]) == 2 and not res["dropped"]


def test_發票已開立_不更新並列出異動表內容(env, monkeypatch):
    snap = _ready(env, 1)
    next(iter(fr.STORE.forms[ia.FORM_INVOICE].values()))["發票號碼"] = "AB12345678"
    _cut(snap, 0, 150000)
    _send(env, snap, date(2020, 1, 1), monkeypatch)
    ap = _sync(env, snap)
    f, = _all(ia.FORM_INVOICE)
    assert f["實收金額總計(未稅)"] != "150000" and ap["forms"][0]["date"] == f["發票開立日"]
    text = "".join(t for _k, t in ia.messages(ap))
    assert "發票開立異動申請表" in text and "AB12345678" in text and "→ 150000" in text


def test_鎖定改不了_提示財務(env, monkeypatch):
    snap = _ready(env, 1)
    next(iter(fr.STORE.forms[ia.FORM_INVOICE].values()))[ia.InvF.備註] = "測試鎖定"
    _cut(snap, 0, 150000)
    _send(env, snap, date(2020, 1, 1), monkeypatch)
    todo = "".join(_sync(env, snap)["forms"][0]["todo"])
    assert "聯絡財務" in todo and "鎖定" in todo and "附件沒有加上新的" in todo


def test_合開改分波_沿用一張補建一張_改回來多的提示作廢(env):
    snap = _ready(env, 2)
    first = _all(ia.FORM_INVOICE)[0]["單號"]
    once = copy.deepcopy(snap["invoice"])
    snap["invoice"] = ii.pack(snap, dict(ii.input_of(snap), mode=ii.BY_WAVE, dates=["2027-02-01", "2027-03-01"]))
    snap["invoice_apply"] = _sync(env, snap)
    assert [f["no"] for f in snap["invoice_apply"]["forms"]][0] == first and len(_all(ia.FORM_INVOICE)) == 2
    assert not ia.stale(snap, "東吳") and not ia.pending(snap, "東吳")
    snap["invoice"] = once
    ap = _sync(env, snap)
    assert len(_all(ia.FORM_INVOICE)) == 2 and "作廢" in ap["forms"][1]["todo"][0]


def test_分兩次改回一張_二次欄清空(env):
    snap = _ready(env, 1, mode=ii.TWICE, amounts=[100000])
    assert _all(ia.FORM_INVOICE)[0]["開立二次發票"] == "待開立"
    snap["invoice"] = ii.pack(snap, dict(ii.input_of(snap), mode=ii.ONE, amounts=[]))
    ap = _sync(env, snap)
    f, = _all(ia.FORM_INVOICE)
    assert not f["開立二次發票"] and not f["二次開立發票日"] and not ap["forms"][0]["todo"]


def test_附件被拒絕要報錯(monkeypatch, tmp_path):
    f = tmp_path / "a.pdf"
    f.write_bytes(b"x")
    monkeypatch.setattr(rw.requests, "post", lambda *_a, **_k: fr._response("u", {"status": "INVALID", "msg": "locked"}))
    assert not rw.upload_file("forms12/17", "1", "1", str(f)).ok


def test_附件是附加_發票單不重複(env, monkeypatch):
    """12-24 真 Ragic：訂檔附件會連動到發票單，系統又傳一次 → 同一份新 CUE 出現兩次。"""
    snap = _ready(env, 1)
    _cut(snap, 0, 150000)
    _send(env, snap, date(2020, 1, 1), monkeypatch)
    new = str(env[0] / "新回簽.pdf")
    for _ in range(2):      # 重送也不再多一份
        ap = ic.sync(snap, applicant="測試客服", files={"cue": new, "sign": new}, order_company="東吳")
        inv, = _all(ia.FORM_INVOICE)
        for col in ("訂檔CUE表", "客戶回簽檔/業務回簽檔"):
            assert len(inv[col]) == 2 and "新回簽" in inv[col][-1]      # 舊的一份＋新的一份
        assert not ap["forms"][0]["todo"]
        snap["invoice_apply"] = ap


def test_負號與歸零列():
    assert ch._num("-") == 0 and ch._num("-5") == -5 and ch._num("1,200") == 1200
    assert ch._income_txt([("新鮮視", "30", "0", "-"), ("全家", "20", "5", "1,000")]) == "全家 20秒 5檔 1,000元"

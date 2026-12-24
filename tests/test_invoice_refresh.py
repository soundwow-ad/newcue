# -*- coding: utf-8 -*-
"""與 Ragic 同步發票申請單：刪除、開立、退回、斷線。"""
import pytest

import fake_ragic as fr
from ragic_booking import invoice_apply as ia
from ragic_booking import invoice_refresh as ir
from ragic_booking import write as rw
from tests.test_fake_ragic import fake  # noqa: F401
from tests.test_invoice_apply import _go, _ready


def _do(snap, **kw):
    snap["invoice_apply"], msgs = ir.refresh(snap, order_company="東吳", at="now", **kw)
    return " ".join(t for _k, t in msgs)


def test_刪除後移除紀錄並可重送(fake, tmp_path):   # noqa: F811
    snap = _ready(tmp_path)
    rid = _go(snap, tmp_path)["forms"][0]["rid"]
    assert "都還在" in _do(snap) and not ia.pending(snap, "東吳")
    fr.STORE.forms[ia.FORM_INVOICE].pop(rid)
    assert "已刪除" in _do(snap) and not snap["invoice_apply"]["forms"] and ia.pending(snap, "東吳") == 1
    ap = _go(snap, tmp_path)
    assert not ap["error"] and len(ap["forms"]) == 1 and ap["forms"][0]["rid"] != rid


def test_刪除後讀單筆回錯誤訊息也認得(fake, tmp_path):   # noqa: F811
    snap = _ready(tmp_path)
    rid = _go(snap, tmp_path)["forms"][0]["rid"]
    fr.STORE.forms[ia.FORM_INVOICE].pop(rid)
    read = lambda form, r: {"status": "ERROR", "code": 404} if form == ia.FORM_INVOICE else rw.read_record(form, r)  # noqa: E731
    assert "已刪除" in _do(snap, reader=read)


def test_斷線不能當成刪除(fake, tmp_path):   # noqa: F811
    snap = _ready(tmp_path)
    _go(snap, tmp_path)

    def down(*_a):
        raise RuntimeError("斷線")
    with pytest.raises(RuntimeError):
        ir.refresh(snap, order_company="東吳", reader=down, lister=down)
    assert len(snap["invoice_apply"]["forms"]) == 1
    assert "可能已被刪除" in _do(snap, reader=down) and len(snap["invoice_apply"]["forms"]) == 1   # 單筆讀不到、查詢查得到＝還在


def test_查詢回錯誤要丟例外(monkeypatch):
    monkeypatch.setattr(ir.rf, "_get_json", lambda _u: {"status": "ERROR", "msg": "超過次數"})
    with pytest.raises(RuntimeError):
        ir._by_order("OD1")


def test_開立與退回與不一致(fake, tmp_path):   # noqa: F811
    snap = _ready(tmp_path)
    f = _go(snap, tmp_path)["forms"][0]
    rec = fr.STORE.forms[ia.FORM_INVOICE][f["rid"]]
    rec["簽核狀態"] = "REJ"
    _do(snap)
    assert any("已被退回" in t for _k, t in ia.messages(snap["invoice_apply"]))
    rec["簽核狀態"], rec["發票號碼"] = "F", "ZZ1"
    keep = rec[ia.InvF.開立公司]
    rec[ia.InvF.開立公司] = "別家"
    _do(snap)
    txt = " ".join(t for _k, t in ia.messages(snap["invoice_apply"]))
    assert "已開立發票：ZZ1" in txt and "別家" in txt
    rec[ia.InvF.開立公司] = keep
    _do(snap)
    assert not snap["invoice_apply"]["forms"][0]["diff"]

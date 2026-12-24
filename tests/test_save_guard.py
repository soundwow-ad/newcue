# -*- coding: utf-8 -*-
"""存檔前檢查別人有沒有改過、流程進度條、簽核中更新的提醒。"""
import copy

import cue_store as cs
import flow_steps as fs
import save_guard as sg
from config import RAGIC_MAP
from ragic_booking import cue2
from ragic_booking import invoice_apply as ia


def _snap(**k):
    s = cs.make_snapshot("一般CUE", {"client": "客戶A", "product": "布丁"}, [{"start": "2027-01-01", "end": "2027-01-31", "rows": []}])
    return dict(cs.next_version(None, s, "業務甲"), **k)


def _on_ragic(monkeypatch, snap):
    rec = {RAGIC_MAP["details"]: cs.details_text(snap, "")} if snap else None
    monkeypatch.setattr(cue2, "get_record", lambda u, k, r: rec)


def test_same_record_can_save(monkeypatch):
    s = _snap()
    _on_ragic(monkeypatch, s)
    assert sg.conflict("u", "k", "1", copy.deepcopy(s)) == ""


def test_booked_by_service_blocks_old_copy(monkeypatch):
    old = _snap()
    _on_ragic(monkeypatch, dict(copy.deepcopy(old), status=cs.BOOKED, booking={"by": "客服乙", "cue_id": "1", "orders": [{"wave": 1, "rid": "5"}]}))
    msg = sg.conflict("u", "k", "1", old)
    assert "客服乙" in msg and "沒有存檔" in msg


def test_unreadable_blocks(monkeypatch):
    _on_ragic(monkeypatch, None)
    assert "讀不到" in sg.conflict("u", "k", "1", _snap())


def test_steps_unsaved_vs_saved():
    s = _snap()
    assert fs.states(s, False)[2] is False and fs.states(s, True)[2] is True
    assert fs.states(s, True)[1] is False                    # 開立日沒填不能打勾
    assert fs.states(dict(s, status=cs.BOOKED), True)[4] is True


def test_notify_finance_only_when_in_approval():
    f = {"no": "TC-1", "order_no": "OD1", "date": "2027/01/31", "sign": "P", "label": "單張", "wave": 1, "rid": "9", "diff": [], "note": "已更新", "status": "", "todo": [], "opened": ""}
    txt = lambda x: " ".join(t for _k, t in ia.messages({"forms": [x], "error": ""}))   # noqa: E731
    assert "貼給財務" not in txt(f)
    assert "實收金額總計(未稅) 100 → 200" in txt(dict(f, notify="實收金額總計(未稅) 100 → 200"))

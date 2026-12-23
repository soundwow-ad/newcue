# -*- coding: utf-8 -*-
"""假 Ragic 測試模式：走正式的存檔／CUE號／訂檔程式，確認不連外、流程可走完。"""
import socket
from datetime import date

import pytest
import requests

import cue_store as cs
import fake_mode
import fake_ragic as fr
from ragic_booking import cue2, write as rw
from ragic_booking import fields as rf
from ragic_booking import order_from_cue as oc


@pytest.fixture
def fake(monkeypatch):
    monkeypatch.setenv("RAGIC_FAKE", "true")
    monkeypatch.delenv("RAGIC_API_KEY", raising=False)
    import config
    monkeypatch.setattr(config, "DEFAULT_RAGIC_KEY", "")
    monkeypatch.setattr(socket, "create_connection", lambda *a, **k: pytest.fail("不可以連外"))
    fr.STORE.reset()
    assert fr.sync({})
    yield
    fr.uninstall()
    fr.STORE.reset()


def _snap(cust, waves=1):
    row = lambda p, s, n, a: {"platform": p, "region": "全省", "seconds": s, "spots": n, "net": a, "kind": "main", "schedule": []}  # noqa: E731
    ws = [{"start": date(2027, 1 + i, 1), "end": date(2027, 1 + i, 28), "rows": [row("全家廣播", 15, 100, 200000)]} for i in range(waves)]
    return cs.make_snapshot("一般CUE", {"client": cust.名稱, "product": cust.產品, "payment_date": date(2027, 3, 31)}, ws,
                            customer={"編號": cust.編號, "名稱": cust.名稱, "產品": cust.產品, "類別": cust.類別, "業務": cust.業務,
                                      "主管": cust.主管, "客服": cust.客服, "付款條件": cust.付款條件, "統編": cust.統編,
                                      "現折": cust.現折pct, "退佣": cust.退佣pct})


def test_正式站有金鑰時不會啟用(monkeypatch):
    monkeypatch.setenv("RAGIC_FAKE", "true")
    monkeypatch.setenv("RAGIC_API_KEY", "real")
    assert not fake_mode.on()
    ss = {}
    assert not fr.sync(ss) and ss == {} and fr._ORIG is None


def test_沒設開關時設定照舊(monkeypatch):
    import config
    monkeypatch.delenv("RAGIC_FAKE", raising=False)
    monkeypatch.setenv("RAGIC_WRITE_ENABLED", "false")
    assert config._secret("RAGIC_WRITE_ENABLED") == "false"


def test_啟用後開放寫入但不寄信(fake, monkeypatch):
    import config
    monkeypatch.setenv("MAIL_USER", "x@y.z")
    assert config._secret("RAGIC_WRITE_ENABLED") == "true" and config._secret("MAIL_USER") == ""


def test_只攔ragic網域():
    assert fr._is_ragic("https://ap16.ragic.com/soundwow/cue/2") and fr._is_ragic("https://AP16.RAGIC.COM/x")
    assert not fr._is_ragic("https://docs.google.com/x?u=ragic.com") and not fr._is_ragic("https://notragic.com")


def test_未知路徑也不連外(fake):
    assert requests.get("https://ap16.ragic.com/AUTH?u=a&p=b", timeout=5).json() == -1


def test_客戶搜尋(fake):
    got = rf.search_customers("測試廣告代理")
    assert len(got) == 1 and got[0].現折pct == "0.02" and got[0].客服 == ["測試客服"]
    assert rf.search_customers("真的客戶") == []


def test_存檔更新下載附件(fake):
    r = cue2.save_record(fake_mode.URL, fr.FAKE_KEY, {"1015309": "甲"}, {"1015320": ("a.xlsx", b"xx", "app/x")})
    assert r.ok and r.serial.endswith("-001")
    assert cue2.save_record(fake_mode.URL, fr.FAKE_KEY, {"1015309": "乙"}, rid=r.rid).ok
    recs = cue2.list_all(fake_mode.URL, fr.FAKE_KEY)
    assert len(recs) == 1 and recs[0]["1015309"] == "乙"
    assert cue2.download_file(fake_mode.URL, fr.FAKE_KEY, recs[0]["1015320"]) == b"xx"


def _book(tmp_path, cust, waves=1):
    snap = _snap(cust, waves)
    a = oc.apply_cue(snap, applicant="測試客服", serial="20270101-001")
    assert a["ok"], a
    snap["cue_apply"] = a["cue_apply"]
    orders = oc.build_orders(snap, applicant="測試客服", company="東吳", 收款日期="2027/03/31", 發票開立日="2027/02/01")
    f = tmp_path / "回簽.pdf"
    f.write_bytes(b"pdf")
    att = {"all": {rf.OrderF.訂檔CUE表: str(f), rf.OrderF.客戶回簽檔: str(f)}}
    return snap, orders, oc.submit_booking(snap, orders, applicant="測試客服", attachments=att), att


def test_多波訂檔與更新(fake, tmp_path):
    cust = rf.search_customers("測試汽車")[0]
    snap, orders, res, att = _book(tmp_path, cust, waves=2)
    assert res["ok"], res
    assert snap["cue_apply"]["cue_id"] == "1160101"
    recs = [rw.read_record(rf.FORM_ORDER, o["rid"]) for o in res["orders"]]
    assert [r["CUE"] for r in recs] == ["1160101-2-1", "1160101-2-2"]
    r = recs[0]
    assert r["訂檔單號"].startswith("OD") and r["平台檔數總計"] == "100" and r["產業別"] == "交通工具"
    assert float(r["除佣實收總計(未稅)"]) == pytest.approx(float(r["實收金額總計(未稅)"]) * 0.98 * 0.85, abs=1)
    # 重送不重複建立
    again = oc.submit_booking(snap, orders, applicant="x", attachments=att)
    assert again["ok"] and len(fr.STORE.forms[rf.FORM_ORDER]) == 2
    # 改檔次後更新原訂檔：同一筆、收入列就地改
    snap["waves"][0]["rows"][0]["spots"] = 120
    orders = oc.build_orders(snap, applicant="x", company="東吳", 收款日期="2027/03/31", 發票開立日="2027/02/01")
    up = oc.update_booking(snap, orders, booking={"cue_id": "1160101", "orders": res["orders"]}, attachments=att)
    assert up["ok"], up
    r = rw.read_record(rf.FORM_ORDER, res["orders"][0]["rid"])
    assert r["平台檔數總計"] == "120" and len(r[f"_subtable_{rf.OrderF.SUB_INCOME}"]) == 1


def test_主檔缺主管會被擋(fake):
    a = oc.apply_cue(_snap(rf.search_customers("測試缺主管")[0]), applicant="x", serial="1")
    assert not a["ok"] and "主管" in a["error"] and not fr.STORE.forms.get(rf.FORM_CUE_APPLY)


def test_缺回簽檔會被擋(fake, tmp_path):
    snap, orders, res, att = _book(tmp_path, rf.search_customers("測試餅乾")[0])
    assert res["ok"]
    orders[0].CUE號 = "9999999"
    r = rw.create_record(rf.FORM_ORDER, rf.order_payload_json(orders[0]))
    assert not r.ok and "客戶回簽檔" in r.error


def test_交換案除佣乘三成(fake, tmp_path):
    snap, orders, _res, att = _book(tmp_path, rf.search_customers("測試餅乾")[0])
    for r in orders[0].收入明細:
        r["類別"] = "交換"
    oc.update_booking(snap, orders, booking={"cue_id": snap["cue_apply"]["cue_id"], "orders": _res["orders"]}, attachments=att)
    r = rw.read_record(rf.FORM_ORDER, _res["orders"][0]["rid"])
    assert float(r["除佣實收總計(未稅)"]) == pytest.approx(float(r["實收金額總計(未稅)"]) * 0.3, abs=1)


def test_沒填發票開立日要列為缺項(fake):
    snap = _snap(rf.search_customers("測試餅乾")[0])
    miss = oc.missing(snap, oc.build_orders(snap, applicant="x", company="東吳", 收款日期="2027/03/31"))["訂檔"]
    assert any("發票開立日" in m and "② 開票收款" in m for m in miss)

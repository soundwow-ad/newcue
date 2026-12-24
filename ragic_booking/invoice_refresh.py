# -*- coding: utf-8 -*-
"""與 Ragic 同步（只讀 Ragic，不改 Ragic）：發票申請單在 Ragic 被刪、送簽、退回、開立後，把 CUE 系統的紀錄更新成現況。
刪掉的單會從紀錄移除，之後可重新送出。spec：docs/specs/回簽訂檔與發票申請.md §4.2。"""
from __future__ import annotations

import urllib.parse

from ragic_booking import fields as rf
from ragic_booking import invoice_apply as ia
from ragic_booking import invoice_change as ic


def _by_order(order_no):
    """這張訂檔在 Ragic 的所有申請單（含退回）{rid: 紀錄}。查詢失敗會丟例外。"""
    q = urllib.parse.quote(str(order_no))
    data = rf._get_json(f"{rf.form_url(ia.FORM_INVOICE)}?api&v=3&where={ia.InvF.訂檔單號},eq,{q}")
    if data and not any(isinstance(x, dict) for x in data.values()):   # {"status":"ERROR",...}＝查詢失敗，不能當成沒資料
        raise RuntimeError(str(data.get("msg") or data)[:120])
    return {str(r): x for r, x in data.items() if isinstance(x, dict)}


def _exists(f, reader, lister):
    """回傳紀錄；確定已刪除才回空的。直接讀讀不到時，再用訂檔單號查一次，兩邊都沒有才算刪除（免得斷線被當成刪除）。"""
    try:
        rec = reader(ia.FORM_INVOICE, f["rid"]) or {}
    except Exception:  # noqa: BLE001  有的情況刪除後讀單筆會回錯誤，以下面的查詢為準
        rec = {}
    if rec.get("單號"):
        return rec
    hit = lister(f["order_no"]).get(str(f["rid"])) or {}
    return hit if hit.get("單號") else {}


def refresh(snap, *, order_company="", remark_mark="", at="", reader=None, lister=None):
    """回傳 (新的 invoice_apply, [(等級, 文字)])。讀取失敗丟例外，呼叫端不要存。"""
    from ragic_booking import write as rw
    reader, lister = reader or rw.read_record, lister or _by_order
    old = snap.get("invoice_apply") or {}
    out, msgs, orders = [], [], {}
    for o in (snap.get("booking") or {}).get("orders", []):
        rec = {}
        try:
            rec = reader(rf.FORM_ORDER, str(o["rid"])) or {}
        except Exception:  # noqa: BLE001  只提醒，不影響發票單的同步
            pass
        if rec.get("訂檔單號"):
            orders[int(o["wave"])] = rec
        else:
            msgs.append(("warning", f"第 {o['wave']} 波的訂檔在 Ragic 讀不到，可能已被刪除，請到 Ragic 確認。系統沒有改這筆訂檔的紀錄。"))
    plans = {} if ia.stale(snap, order_company) else {p["key"]: p for p in ia.plan(snap, order_company)}
    remark = remark_mark + str(ia.ii.input_of(snap)["remark"] or "")
    tax = str((snap.get("customer") or {}).get("統編") or "")
    for f in old.get("forms") or []:
        name = f["no"] or "#" + f["rid"]
        rec = _exists(f, reader, lister)
        if not rec:
            msgs.append(("info", f"發票申請單 {name} 在 Ragic 已刪除，已從這份 CUE 的紀錄移除。"))
            continue
        new = dict(f, no=str(rec.get("單號") or ""), sign=str(rec.get("簽核狀態") or ""),
                   date=str(rec.get("發票開立日") or ""), opened=ic.opened(rec), notify="")
        p = plans.get(f["key"])
        if p and p["wave"] in orders:      # 有人在 Ragic 改好了，不一致的提醒就要消失；改壞了也要看得到
            want = ia.payload(p, orders[p["wave"]], applicant="", remark=remark, tax=tax)
            new["diff"] = ia.compare(want, rec, linked=True)
            if not new["diff"]:
                new["todo"] = []
        out.append(new)
    if old.get("forms") and len(out) == len(old["forms"]) and not msgs:
        msgs.append(("success", "已同步，發票申請單都還在 Ragic。"))
    elif not old.get("forms") and not msgs:
        msgs.append(("success", "已同步，訂檔還在 Ragic；這份還沒有發票申請單。"))
    return dict(old, forms=out, synced=at), msgs

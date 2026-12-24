# -*- coding: utf-8 -*-
"""異動後同步發票申請單（第 6 階段）。spec：docs/specs/回簽訂檔與發票申請.md §6。

- 還沒開立（發票號碼空白）→ 更新原申請單，讀回確認；Ragic 不給改（已進簽核鎖定）就提示聯絡財務。
- 已開立 → 不動，提示走「發票開立異動申請表」並列出要填的內容。
- 變多張 → 補建；變少張 → 不刪，提示作廢。
"""
from __future__ import annotations

import os

from ragic_booking import fields as rf
from ragic_booking import invoice_apply as ia
from ragic_booking import order_change as ch

F = ia.InvF
_FILES = (("cue", F.訂檔CUE表, "訂檔CUE表"), ("sign", F.客戶回簽檔, "客戶回簽檔/業務回簽檔"))


def opened(rec):
    """財務填了發票號碼＝已開立（200 筆實際資料，號碼是財務開完才填）。"""
    return "、".join(str(rec.get(k)) for k in ("發票號碼", "發票號碼(2)", "發票號碼(3)", "二次發票號碼") if rec.get(k))


def _pair(forms, plans):
    """舊單對新計畫：先對同 key，剩下的照順序（例如單張改成分波，第一張沿用）。回傳 (配對, 多出來的舊單)。"""
    left = list(forms)
    got = {}
    for p in plans:
        f = next((x for x in left if x["key"] == p["key"]), None)
        if f:
            got[p["key"]] = f
            left.remove(f)
    for p in plans:
        if p["key"] not in got and left:
            got[p["key"]] = left.pop(0)
    return [(got[p["key"]], p) for p in plans if p["key"] in got], left


def _paper(rec, p, no):
    """「發票開立異動申請表」要填的內容。"""
    it = {"客戶名稱": ("開立發票頭抬頭", F.開立發票頭抬頭), "統一編號": ("開立發票統編", F.開立發票統編),
          "發票開立日": ("發票開立日", F.發票開立日), "訂檔實收(未稅)": ("實收金額總計(未稅)", F.實收金額總計)}
    rows = [f"{k} {a}" + (f" → {b}" if a != b else "（不變）") for k, a, b in
            ((k, str(rec.get(n) or "空白"), str(p.get(fid) or "空白")) for k, (n, fid) in it.items())]
    return f"原申請單號 {rec.get('單號') or ''}、原發票號碼 {no}；" + "；".join(rows)


def _full(p):
    """要比對的欄位都明送（含清空），例如分兩次改回一張時要把二次開立清掉。"""
    return {**{fid: "" for fid in ia._CHECK.values()}, **p}


def _vals(v):
    return [str(x) for x in (v if isinstance(v, (list, tuple)) else [v]) if x]


def _moved(want, rec):
    """改了哪些欄位（舊 → 新），給客服通知財務用。"""
    out = []
    for name, fid in ia._CHECK.items():
        a, b = (ia._norm(x, name in ia._NUM) for x in (rec.get(name), want.get(fid)))
        if a != b:
            out.append(f"{name} {a or '空白'} → {b or '空白'}")
    return "；".join(out)


def _linked(rec, order, col, path):
    """發票單存檔時 Ragic 會從訂檔連動附件；這次的檔案已連動過來就不要再傳（12-24 真 Ragic 實測：附件是附加，再傳會重複）。"""
    src, have = _vals(order.get(col)), set(_vals(rec.get(col)))
    return bool(src) and os.path.basename(path) in src[-1] and set(src) <= have


def sync(snap, *, applicant, files=None, order_company="", remark_mark="", at="",
         reader=None, updater=None, uploader=None, **kw):
    """回傳要存進 snap["invoice_apply"] 的內容。沒送過申請單的照第一次送的規則（含防重複）。kw 轉給 apply_all。"""
    from ragic_booking import write as rw
    reader, updater, uploader = reader or rw.read_record, updater or rw.update_record, uploader or rw.upload_file
    old = snap.get("invoice_apply") or {}
    if reader is not rw.read_record:
        kw["reader"] = reader
    run = lambda s: ia.apply_all(s, applicant=applicant, files=files, order_company=order_company,   # noqa: E731
                                 remark_mark=remark_mark, at=at, **kw)
    if not old.get("forms"):
        return run(snap)
    rids = {int(o["wave"]): str(o["rid"]) for o in (snap.get("booking") or {}).get("orders", []) if o.get("rid")}
    remark = remark_mark + str(ia.ii.input_of(snap)["remark"] or "")
    tax = str((snap.get("customer") or {}).get("統編") or "")
    skipped = {int(o["wave"]) for o in (snap.get("booking") or {}).get("orders", []) if o.get("action") == "未更新"}   # 走異動單的波段，訂檔上還是舊檔
    pairs, extra = _pair(old["forms"], ia.plan(snap, order_company))
    forms, orders = [], {}
    try:      # 先全部讀完再動手，避免改一半才發現讀不到
        for w in {p["wave"] for _f, p in pairs}:
            orders[w] = dict(reader(rf.FORM_ORDER, rids[w]), **ch.override(snap, w))
        recs = {f["rid"]: reader(ia.FORM_INVOICE, f["rid"]) or {} for f in old["forms"]}
        recs = {r: (x if x.get("單號") else {}) for r, x in recs.items()}   # 已刪除的單 Ragic 可能回錯誤訊息而不是空的
        gone = [f["no"] or f["rid"] for f, _p in pairs if not recs[f["rid"]]]
        if gone:
            raise RuntimeError("讀不到申請單 " + "、".join(gone) + "；如果是在 Ragic 刪掉了，請先到「CUE 管理」按「🔄 與 Ragic 同步」")
    except Exception as e:  # noqa: BLE001
        return dict(old, error=f"更新發票申請單前檢查失敗：{e}")
    for f, p in pairs:
        rec = recs[f["rid"]]
        if not ia.dated(p):      # 已建的申請單不能把日期清成空白
            forms.append(dict(f, key=p["key"], note="", notify="", todo=["發票資訊的開立日是空的，系統沒有更新這張，請補上日期再送一次異動"]))
            continue
        want = ia.payload(p, orders[p["wave"]], applicant=applicant, remark=remark, tax=tax)
        want.pop(F.申請人, None)          # 申請人維持原本送的人
        diff, no = ia.compare(want, rec), opened(rec)
        todo, note, notify, before = [], "", "", rec
        if str(rec.get("簽核狀態") or "") == ia.REJECTED:
            if diff:
                todo.append("這張已被退回，系統沒有更新，請到 Ragic 處理")
        elif no:
            if diff:
                todo.append("發票已開立，系統沒有更新。請到 Ragic 填「發票開立異動申請表」：" + _paper(rec, want, no))
        else:
            err = ""
            new_files = [(k, fid, col, files[k]) for k, fid, col in _FILES if (files or {}).get(k) and os.path.exists(files[k])]
            use_link = p["wave"] not in skipped
            order = orders[p["wave"]]
            if diff or (use_link and any(not _linked(rec, order, col, path) for _k, _f, col, path in new_files)):   # 存一次才會連動附件
                r = updater(ia.FORM_INVOICE, f["rid"], _full(want))
                err = "" if r.ok else str(r.error)
            names = {}
            now = (reader(ia.FORM_INVOICE, f["rid"]) or {}) if new_files and use_link else {}
            for _k, fid, col, path in new_files:
                ok = (use_link and _linked(now, order, col, path)) or uploader(ia.FORM_INVOICE, f["rid"], fid, path).ok
                names[col] = os.path.basename(path) if ok else None
            rec = reader(ia.FORM_INVOICE, f["rid"]) or {}
            left = ia.compare(want, rec)
            if left:
                todo.append("Ragic 沒有改成功（可能已進簽核鎖定）" + (f"：{err[:120]}" if err else "") + "。請聯絡財務改這幾欄：" + "；".join(left))
            elif diff:
                note = "已更新"
                if str(rec.get("簽核狀態") or "") in ia.STARTED:
                    notify = _moved(want, before)
            lost = [c for c, n in names.items() if not n or n not in str(rec.get(c) or "")]
            if lost:
                todo.append("附件沒有加上新的：" + "、".join(lost))
        forms.append(dict(ia._result(p, f["rid"], rec, want, note), todo=todo, notify=notify, date=str(rec.get("發票開立日") or "")))   # 顯示 Ragic 實際的日期
    for f in extra:
        no = opened(recs[f["rid"]])
        forms.append(dict(f, key=f"x{f['rid']}", diff=[], note="", todo=[
            "異動後不需要這張了，系統不會刪除，" + (f"發票已開立（{no}），請走「發票開立異動申請表」" if no else "請到 Ragic 作廢並通知財務")]))
    new = dict(snap, invoice_apply=dict(old, forms=forms, error="", sig=ia._sig(snap, order_company)))
    return dict(run(new), at=at, by=applicant)


def status_lines(snap, reader=None):
    """送出前先告訴客服每張申請單會怎麼處理。"""
    from ragic_booking import write as rw
    reader = reader or rw.read_record
    out = []
    for f in (snap.get("invoice_apply") or {}).get("forms") or []:
        rec = reader(ia.FORM_INVOICE, f["rid"]) or {}
        rec = rec if rec.get("單號") else {}
        no = opened(rec)
        out.append(f"{f['no'] or '#' + f['rid']}：" + ("在 Ragic 讀不到；如果已刪除，請先到「CUE 管理」按「🔄 與 Ragic 同步」" if not rec else
                   f"發票已開立（{no}），有異動要走「發票開立異動申請表」" if no else "還沒開立，有異動會更新這張申請單"))
    return out

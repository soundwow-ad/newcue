# -*- coding: utf-8 -*-
"""存檔前檢查：這份 CUE 在你開啟之後有沒有被別人更新過。
業務出 CUE、客服送訂檔是不同人；業務開著舊版再存檔，會把客服剛送出的訂檔紀錄蓋掉，之後就可能重複建訂檔。"""
from __future__ import annotations

import json

_KEYS = ("version", "status", "booking", "cue_apply", "gift", "invoice_apply")


def stamp(snap):
    import cue_store as cs
    s = snap or {}
    return json.dumps([cs.to_jsonable(s.get(k)) for k in _KEYS] + [len(s.get("history") or [])],
                      ensure_ascii=False, sort_keys=True, default=str)


def conflict(url, key, rid, base):
    """沒問題回空字串；被別人改過、或讀不到現況回訊息（呼叫端不要存檔）。base＝你手上這份的快照。"""
    import cue_store as cs
    from ragic_booking import cue2
    rec = cue2.get_record(url, key, rid)
    if not rec or not cue2.details_of(rec):
        return "讀不到 Ragic 上這份 CUE 的現況，先不存檔，請稍後再試（可能是連線問題，或這筆已在 Ragic 刪除）"
    now = cs.parse_snapshot(cue2.details_of(rec))
    if not now or stamp(now) == stamp(base):
        return ""
    last = (now.get("history") or [{}])[-1]
    who = (now.get("booking") or {}).get("by") or last.get("by") or "其他人"
    return (f"這份 CUE 在你開啟之後已被更新（{who}，目前 v{now.get('version', '')} {cs.status_of(now)}），"
            "為避免蓋掉對方的資料，這次沒有存檔或送出。請先記下你改的內容，再重新開啟這份 CUE")


def touch(rid, base, new):
    """同一個人在 CUE 管理更新後，讓編輯中的那份也用新紀錄，免得回去存檔被自己擋下。
    編輯中的本來就是舊版（≠ base）時不動，存檔時照樣會被擋。"""
    import streamlit as st
    rec = st.session_state.get("cue_record")
    if rec and str(rec.get("rid")) == str(rid) and stamp(rec.get("snap")) == stamp(base):
        st.session_state["cue_record"] = dict(rec, snap=new)

# -*- coding: utf-8 -*-
"""異動回簽 CUE 的核對畫面：逐波列出 Ragic 現值與這次要送的差異、怎麼處理（第 6 階段，spec §6）。"""
from html import escape

import streamlit as st

from ragic_booking import order_change as ch

_HOW = {ch.UPDATE: "✏️ 直接更新原訂檔", ch.FORM: "📄 已過結束日，走訂檔異動申請單", ch.NEW: "➕ 新增一張訂檔", ch.SAME: "— 已過結束日，訂檔不用異動"}


@st.cache_data(ttl=60, show_spinner="讀取 Ragic 訂檔中…")
def _read(form, rid, stamp):  # noqa: ARG001  stamp：送出後要重讀
    from ragic_booking import write as rw
    return rw.read_record(form, rid) or {}


def _reader(snap):
    stamp = f"{(snap.get('booking') or {}).get('at')}{len(snap.get('history') or [])}"
    return lambda form, rid: _read(form, rid, stamp)


def _table(diff):
    td = "border:1px solid #ddd;padding:5px 8px;white-space:pre-wrap;vertical-align:top"
    out = [f"<table style='border-collapse:collapse;width:100%;font-size:14px'><tr><th style='{td}'>項目</th>"
           f"<th style='{td}'>Ragic 現在</th><th style='{td}'>這次送出</th></tr>"]
    out += [f"<tr><td style='{td};font-weight:600'>{escape(k)}</td><td style='{td}'>{escape(a) or '空白'}</td>"
            f"<td style='{td};background:#fff6d6'>{escape(b) or '空白'}</td></tr>" for k, a, b in diff]
    return "".join(out) + "</table>"


def render(snap, od, key_prefix, *, can_form):
    """回傳還不能送的原因；客服選擇自己填異動單的波段放 od["manual"]。"""
    from ragic_booking import invoice_change as ic
    orders = od.get("orders") or []
    st.markdown("#### 🔁 異動內容")
    try:
        items = ch.plan(snap, orders, reader=_reader(snap))
        inv = ic.status_lines(snap, reader=_reader(snap))
    except Exception as e:  # noqa: BLE001
        st.error(f"讀取 Ragic 失敗，先不要送出：{e}")
        return ["讀取 Ragic 訂檔"]
    manual, block, multi = set(), [], len(items) > 1
    for x in items:
        d = orders[x["wave"] - 1]
        st.markdown((f"**第 {x['wave']} 波** " if multi else "") + f"{x['no']}｜{_HOW[x['route']]}"
                    + (f"（原結束日 {x['end']:%Y/%m/%d}）" if x["end"] else ""))
        if x["diff"]:
            st.html(_table(x["diff"]))
        elif x["route"] == ch.UPDATE:
            st.caption("訂檔欄位沒有差異，只會加上這次的 CUE 表與回簽檔（舊檔會留著，最後一個是最新的）。")
        extra = ch.foreign_rows(x, d) if x["route"] == ch.UPDATE else []
        if extra:
            st.warning("Ragic 有 CUE 對不上的收入列，系統不會動，送出後請核對金額有沒有重複：" + "；".join(extra))
        if x["route"] == ch.NEW:
            st.caption("CUE號 申請表的「總波段」不會自動改，請到 Ragic 調整。")
        if x["route"] != ch.FORM:
            continue
        if x["sent"]:
            st.caption("這份異動已處理過（" + (x["sent"].get("no") or "自行填單") + "），不會重複建單。")
            continue
        auto = can_form and st.checkbox("由系統建立訂檔異動申請單（自己到 Ragic 填就取消勾選）", value=True,
                                        key=f"{key_prefix}_chg_form_{x['wave']}")
        if not auto:
            manual.add(x["wave"])
            if not can_form:
                st.caption("系統沒有開放建立異動申請單，請自行到 Ragic 填。")
        with st.expander("異動申請單內容（可複製）", expanded=not auto):
            st.code(ch.form_text(x, d), language=None)
    for o in ch.dropped(snap, orders):
        st.warning(f"CUE 已拿掉第 {o['wave']} 波，但 Ragic 還有訂檔 #{o['rid']}。系統不會刪，請到 Ragic 處理。")
    if inv:
        st.markdown("**🧾 發票申請單**　" + "　".join(inv))
    od["manual"] = manual
    if not od.get("signback") and not st.checkbox("這次不用重新回簽（只改發票資訊或營運加贈），沿用原回簽檔", key=f"{key_prefix}_chg_oldsign"):
        block.append("新的客戶回簽檔（或勾選不用重新回簽）")
    return block

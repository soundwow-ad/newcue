# -*- coding: utf-8 -*-
"""假 Ragic 測試模式的畫面：頂端提示、切換測試身分、看假 Ragic 收到什麼、清空。只在測試模式顯示。"""
import streamlit as st

import fake_ragic as fr
from ragic_booking import fields as rf
from ragic_booking import order_change as ch

FORMS = [("訂檔", rf.FORM_ORDER), ("發票申請單", fr.FORM_INVOICE), ("訂檔異動申請單", ch.FORM_CHANGE), ("CUE號申請", rf.FORM_CUE_APPLY), ("CUE 存檔", fr.FORM_CUE), ("客戶", rf.FORM_CUSTOMER)]


def _unlocked(u):
    """開發者登入後才能切換；切成測試身分後仍可再切。"""
    return bool(u) and ("開發者" in (u.get("groups") or []) or u.get("email") in {x["email"] for x in fr.USERS})


def render_identity(user_key):
    """側欄：切換測試身分。"""
    u = st.session_state.get(user_key)
    if not _unlocked(u):
        st.caption("🧪 測試模式：請用下方「開發者登入」，登入後可切換業務／客服／主管身分。")
        return
    st.caption("🧪 切換測試身分（目前：" + u["name"] + "）")
    cols = st.columns(2)
    for i, x in enumerate(fr.USERS):
        if cols[i % 2].button(x["name"], key=f"fake_user_{i}", use_container_width=True,
                              disabled=u.get("email") == x["email"]):
            st.session_state[user_key] = dict(x)
            st.session_state["is_supervisor"] = False   # 主管密碼模式不跟著身分走，免得業務身分看到全部
            st.session_state["_new_cue_pending"] = True   # 換人＝換一台電腦：不沿用上一位正在做的 CUE
            st.session_state.pop("cue_mode", None)
            st.rerun()


def _flat(form, rid):
    rec = fr._out(form, rid, fr.STORE.forms[form][rid], False)
    main = {k: "、".join(map(str, v)) if isinstance(v, list) else str(v)
            for k, v in rec.items() if not k.startswith("_") and v not in ("", None, [])}
    subs = {k: list(v.values()) for k, v in rec.items() if k.startswith("_subtable_")}
    return main, subs


_SUB_NAME = {f"_subtable_{rf.OrderF.SUB_INCOME}": "收入相關資訊", f"_subtable_{rf.OrderF.SUB_MATERIAL}": "素材",
             f"_subtable_{rf.OrderF.SUB_NEED}": "需求或狀況說明",
             f"_subtable_{ch.SUB_OLD}": "原訂檔收入", f"_subtable_{ch.SUB_NEW}": "異動後收入"}


def _open_invoice(rid):
    fr.STORE.forms[fr.FORM_INVOICE][rid]["發票號碼"] = f"ZZ{int(rid):08d}"
    st.cache_data.clear()


def _delete_invoice(rid):
    fr.STORE.forms[fr.FORM_INVOICE].pop(rid, None)
    st.cache_data.clear()


def render_banner():
    """頁首：提醒是假資料＋檢視收到的內容。"""
    st.warning("🧪 **測試模式**：客戶、CUE號、訂檔、發票申請單都是假的，不會進公司 Ragic；重新啟動後清空。請勿在這裡做要給客戶的 CUE。")
    with st.expander("🔎 看假 Ragic 收到什麼", expanded=False):
        name = st.radio("表單", [n for n, _f in FORMS], horizontal=True, key="fake_view_form")
        form = dict(FORMS)[name]
        rids = sorted(fr.STORE.forms.get(form, {}), key=int, reverse=True)
        if not rids:
            st.caption("還沒有資料。")
        elif form == fr.FORM_CUE:
            st.caption(f"共 {len(rids)} 筆存檔；內容請到「📁 CUE 管理」看。")
        else:
            title = {rf.FORM_ORDER: ("訂檔單號", "CUE", "客戶"), fr.FORM_INVOICE: ("單號", "訂檔單號", "開立發票頭抬頭"),
                     ch.FORM_CHANGE: ("單號", "訂檔單號", "客戶"), rf.FORM_CUE_APPLY: ("CUE號", "客戶名稱", "產品名稱"),
                     rf.FORM_CUSTOMER: ("客戶編號", "客戶名稱", "產品名稱")}[form]
            data = {r: _flat(form, r) for r in rids}
            rid = st.selectbox("選一筆", rids, key=f"fake_view_{form}",
                               format_func=lambda r: "｜".join(data[r][0].get(k, "") for k in title))
            main, subs = data[rid]
            st.dataframe([{"欄位": k, "內容": v} for k, v in main.items()], hide_index=True, use_container_width=True)
            for k, rows in subs.items():
                st.caption(_SUB_NAME.get(k, k))
                st.dataframe([{a: str(b) for a, b in r.items()} for r in rows], hide_index=True, use_container_width=True)
            if form == fr.FORM_INVOICE and not main.get("發票號碼"):   # 用 on_click：中途 rerun 會讓下方畫面的選擇被重設
                st.button("🧪 模擬財務開立這張發票", key="fake_open_inv", on_click=_open_invoice, args=(rid,))
            if form == fr.FORM_INVOICE:
                st.button("🧪 模擬在 Ragic 刪除這張單", key="fake_del_inv", on_click=_delete_invoice, args=(rid,))
        if st.button("🗑 清空測試資料（所有人的）", key="fake_reset"):
            with fr._LOCK:
                fr.STORE.reset()
            st.cache_data.clear()
            st.session_state["_new_cue_pending"] = True   # ragic_ui.SS_NEW_CUE：下次執行清空表單
            st.rerun()

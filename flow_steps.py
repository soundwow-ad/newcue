# -*- coding: utf-8 -*-
"""流程進度條：讓業務、客服一眼看出這份 CUE 走到哪、下一步要做什麼。"""
from __future__ import annotations

STEPS = ["排 CUE", "填發票資訊", "存檔、下載給客戶回簽", "申請 CUE號、上傳回簽", "送出訂檔與發票"]
HINT = ["", "填發票開立日等資訊；報價階段可以先跳過，直接存檔。", "按「💾 存檔到 Ragic」，存檔後就能下載 Excel／PDF 給客戶回簽。",
        "客戶回簽後，到「📁 CUE 管理」選這份，申請 CUE號、上傳回簽檔。", "核對清單、勾選後送出訂檔。"]


def states(snap, saved, has_sign=False):
    """五步是否完成。"""
    import cue_store as cs
    import invoice_info as ii
    from ragic_booking import order_from_cue as oc
    inp = ii.input_of(snap)
    return [True, not ii.missing(snap, inp) and all(ii.order_dates(snap, inp)), bool(saved),
            bool(oc.current_cue(snap).get("cue_id")) and bool(has_sign), cs.status_of(snap) == cs.BOOKED]


def render(snap, saved, has_sign=False, here=False):
    """here＝已在 CUE 管理頁（提示不用再叫人過去）。"""
    import streamlit as st
    done = states(snap, saved, has_sign)
    if done[4]:
        done = [True] * 5
    now = next((i for i, d in enumerate(done) if not d), None)
    if now == 1 and done[2]:      # 發票資訊可以晚點填：已存檔就指向下一步，不要卡在這
        now = next((i for i in (3, 4) if not done[i]), 1)
    cells = []
    for i, name in enumerate(STEPS):
        bg, fg, bd = ("#EAF7EE", "#1B6B36", "#9AD5AE") if done[i] else ("#8B3DFF", "#FFFFFF", "#8B3DFF") if i == now else ("#FFFFFF", "#6B6478", "#DCD3EC")
        cells.append(f'<div style="flex:1 1 150px;padding:8px 10px;border:1.5px solid {bd};border-radius:8px;background:{bg};color:{fg};'
                     f'font-size:.9rem;font-weight:600;text-align:center">{"✓" if done[i] else i + 1}　{name}</div>')
    st.html('<div style="display:flex;flex-wrap:wrap;gap:6px">' + "".join(cells) + "</div>")
    if now is None:
        st.caption("✅ 已完成。客戶之後要改，請到「📁 CUE 管理 → 異動回簽 CUE」。")
    else:
        import invoice_info as ii
        need = bool(ii.missing(snap, ii.input_of(snap)))
        tip = "" if done[1] or now == 1 else "　發票資訊還沒填完，送出前要補。" if need else "　發票開立日還沒填，可以之後再補。"
        hint = "客戶回簽後，在下方申請 CUE號、上傳回簽檔。" if here and now == 3 else HINT[now]
        st.caption(f"👉 下一步：{hint}{tip}")

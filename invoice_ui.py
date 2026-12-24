# -*- coding: utf-8 -*-
"""🧾 發票資訊的畫面（第 2 階段）。計算在 invoice_info.py；spec docs/specs/回簽訂檔與發票申請.md §2。"""
from datetime import date

import streamlit as st

import invoice_info as ii

SS_DATA = "inv_data"        # 填寫內容備份：Streamlit 切到別頁會清掉元件值，回來時用這份補回
SS_LOAD = "_inv_load"       # 開啟存檔時要載入的內容（下一次畫面執行才套用）


def request_load(snap):
    """開啟存檔時呼叫：下次畫出發票資訊前，換成那份存檔的內容。"""
    st.session_state[SS_LOAD] = ii.input_of(snap)


def _d(iso):
    return date.fromisoformat(iso) if iso else None


def _s(d):
    return d.isoformat() if d else ""


def render(snap, *, base=None, prefix="inv", expander=True):
    """畫出發票資訊並寫進 snap["invoice"]。base：已存的快照（預設值來源）；expander=False＝外層已是收合區塊。"""
    ss = st.session_state
    data_key = SS_DATA if prefix == "inv" else f"{prefix}_data"
    if prefix == "inv" and SS_LOAD in ss:
        ss[data_key] = ss.pop(SS_LOAD)
        for k in [k for k in ss if str(k).startswith("inv_w_")]:
            del ss[k]
    cur = dict(ii.input_of(base or snap), **(ss.get(data_key) or {}))
    modes = ii.modes(snap)
    if cur["mode"] not in modes:      # 波段數變了（單波 ↔ 多波）
        cur["mode"] = ii.CUSTOM if cur["mode"] == ii.CUSTOM else modes[0]
        ss.pop(f"{prefix}_w_mode", None)

    def key(name, val):
        k = f"{prefix}_w_{name}"
        if k not in ss:
            ss[k] = val
        return k

    # 標題與展開狀態固定：跟著內容變的話，填到一半會自己收起來
    box = st.expander("🧾 發票資訊（業務填；內部用，不會印在 CUE 上）", expanded=True) if expander else st.container(border=True)
    with box:
        if not expander:
            st.markdown("**🧾 發票資訊**")
        st.caption("送出訂檔時會帶進訂檔與發票申請單。報價階段可以先留空，送出訂檔前要填好。")
        inp = _form(snap, cur, key, modes)
        items = ii.build_items(snap, inp)
        gaps = [x.removeprefix("發票資訊：") for x in ii.missing(snap, inp)]
        need = items if inp["mode"] == ii.BY_WAVE else items[:1]
        gaps = [f"{it['label']}發票開立日" for it in need if not it["date"] and it["kind"] != "製作費"] + gaps
        if gaps:
            st.warning("送出訂檔前還缺：" + "、".join(gaps))
        else:
            st.success("發票資訊齊全。")
        early = [it for it in items if it["date"] and it["date"] < date.today().isoformat()]
        if early:
            st.warning("開立日已經過了：" + "、".join(ii.slash(it["date"]) for it in early) + "，請確認日期或直接聯絡財務。")
    ss[data_key] = inp
    snap["invoice"] = ii.pack(snap, inp)
    return snap["invoice"]


def _append(k, text):
    old = str(st.session_state.get(k) or "").rstrip()
    if text not in old:
        st.session_state[k] = f"{old}\n{text}" if old else text


def _form(snap, cur, key, modes):
    from ragic_booking import order_from_cue as oc
    inp = dict(cur)
    dates, amounts = list(cur["dates"]), list(cur["amounts"])
    at = lambda seq, i, d="": seq[i] if i < len(seq) else d   # noqa: E731
    prod = ii.prod_cost(snap)

    inp["mode"] = st.radio("怎麼開", modes, horizontal=True, key=key("mode", cur["mode"]))
    c1, c2 = st.columns([3, 1])
    inp["disc"] = c1.radio("現折", ii.DISC_CHOICES, horizontal=True,
                           key=key("disc", cur["disc"] or None), index=None,
                           help="訂檔的現折也用這裡的設定。製作費不扣現折。") or ""
    if inp["disc"] != ii.NO_DISC:
        inp["rate"] = c2.number_input("現折 %", min_value=0.0, max_value=100.0, step=0.5, format="%.2f",
                                      key=key("rate", float(cur["rate"] or ii.master_disc(snap) or 0)))
    want = ii.expected_total(snap, inp)
    show = lambda n: "請先選現折" if not inp["disc"] else f"{n:,}"   # noqa: E731  沒選就顯示金額會被誤認成已定案

    def day(col, label, i):
        return _s(col.date_input(label, key=key(f"date{i}", _d(at(dates, i)))))

    def money(col, label, i):
        v = col.number_input(label, min_value=0, step=1000, key=key(f"amt{i}", at(amounts, i, None)), value=None)
        return None if v is None else int(v)

    apart = bool(prod) and cur["prod"] == ii.PROD_APART
    if prod:
        inp["prod"] = st.radio(f"製作費 {prod:,}", [ii.PROD_APART, ii.PROD_TOGETHER], horizontal=True,
                               key=key("prod", cur["prod"]))
        apart = inp["prod"] == ii.PROD_APART
    media = want - (prod if apart else 0)

    if inp["mode"] == ii.TWICE:
        a, b, c, d = st.columns(4)
        d1, a1 = day(a, "第1次開立日", 0), money(b, "第1次金額（未稅）", 0)
        d2 = day(c, "第2次開立日", 1)
        d.metric("第2次金額（自動）", "—" if a1 is None else show(media - a1))
        inp["dates"], inp["amounts"] = [d1, d2], [a1]
    elif inp["mode"] == ii.BY_WAVE:
        inp["dates"], inp["amounts"] = [], []
        items = ii.build_items(snap, dict(inp, dates=dates))
        for i in range(len(snap.get("waves", []))):
            a, b = st.columns(2)
            inp["dates"].append(day(a, f"第{i + 1}波開立日", i))
            b.metric(f"第{i + 1}波應開（未稅）", show(items[i]["amount"]))
    elif inp["mode"] == ii.CUSTOM:
        n = st.number_input("張數", min_value=2, max_value=ii.MAX_ITEMS, step=1, key=key("count", int(cur["count"])))
        inp["count"], inp["dates"], inp["amounts"], inp["titles"], inp["taxes"] = int(n), [], [], [], []
        for i in range(int(n)):
            a, b, c, d = st.columns(4)
            inp["dates"].append(day(a, f"第{i + 1}張開立日", i))
            inp["amounts"].append(money(b, "金額（未稅）", i))
            inp["titles"].append(c.text_input("抬頭（同客戶免填）", key=key(f"title{i}", at(cur["titles"], i))).strip())
            inp["taxes"].append(d.text_input("統編（同客戶免填）", key=key(f"tax{i}", at(cur["taxes"], i))).strip())
        st.caption(f"各張合計 {sum(x or 0 for x in inp['amounts']):,}／應開 {media:,}"
                   + ("（製作費另開一張，不算在內）" if apart else ""))
    else:
        a, b = st.columns(2)
        inp["dates"], inp["amounts"] = [day(a, "發票開立日", 0)], []
        b.metric("應開金額（未稅，自動）", show(media))
    if apart:
        a, b = st.columns(2)
        inp["prod_date"] = _s(a.date_input("製作費發票開立日（空白＝同第一張）", key=key("prod_date", _d(cur["prod_date"]))))
        opts = [""] + ii.COMPANIES
        inp["prod_company"] = b.selectbox("製作費開立公司", opts, key=key("prod_company", cur["prod_company"]),
                                          format_func=lambda x: x or "同託播")

    cust = snap.get("customer") or {}
    a, b, c = st.columns(3)
    auto = ii.COMPANY_FULL.get(oc.default_company(snap), "")
    inp["company"] = a.selectbox("開立公司", [""] + ii.COMPANIES, key=key("company", cur["company"]),
                                 format_func=lambda x: x or f"依訂檔公司（{auto or '未定'}）")
    if inp["mode"] != ii.CUSTOM:
        inp["title"] = b.text_input("抬頭（跟客戶主檔不同才填）", placeholder=cust.get("名稱") or "帶入客戶後自動帶",
                                    key=key("title", cur["title"])).strip()
        inp["tax"] = c.text_input("統編（跟客戶主檔不同才填）", placeholder=str(cust.get("統編") or ""),
                                  key=key("tax", cur["tax"])).strip()
    k = key("remark", cur["remark"])
    inp["remark"] = st.text_area("備註（打什麼，發票申請單的備註就是什麼）", height=110, key=k, placeholder="例：電子發票，請備註走期與個案名")
    quick = ii.quick_remarks(snap, inp)
    st.caption("常用備註：按一下加到備註最後面，可以再改")
    for i, (col, (label, text)) in enumerate(zip(st.columns(4), quick)):
        col.button(f"＋ {label}", key=f"{k}_fill{i}", on_click=_append, args=(k, text), width="stretch",
                   help="加入：\n\n" + text.replace("\n", "\n\n"))
    return inp

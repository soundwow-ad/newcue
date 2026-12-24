# -*- coding: utf-8 -*-
"""🧾 發票資訊的畫面（第 2 階段）。計算在 invoice_info.py；spec docs/specs/回簽訂檔與發票申請.md §2。"""
from datetime import date

import streamlit as st

import invoice_info as ii

SS_DATA = "inv_data"        # 填寫內容備份：Streamlit 切到別頁會清掉元件值，回來時用這份補回
SS_LOAD = "_inv_load"       # 開啟存檔時要載入的內容（下一次畫面執行才套用）


SS_DRAWN = "_inv_drawn"     # 這一輪表頭已畫的欄位（render 不重複畫）
SS_CUST = "_inv_cust"       # 目前發票資訊對應的客戶編號


def request_load(snap):
    """開啟存檔時呼叫：下次畫出發票資訊前，換成那份存檔的內容。"""
    st.session_state[SS_LOAD] = ii.input_of(snap)


def _d(iso):
    return date.fromisoformat(iso) if iso else None


def _s(d):
    return d.isoformat() if d else ""


def _clear(names, prefix="inv"):
    for n in names:
        st.session_state.pop(f"{prefix}_w_{n}", None)


def _follow_customer(cust):
    """換客戶（或剛帶入客戶）：現折、抬頭、統編要跟著新客戶，不能沿用上一個。"""
    ss = st.session_state
    now, prev = str(cust.get("編號") or ""), ss.get(SS_CUST)
    ss[SS_CUST] = now
    if prev is None or prev == now:
        return
    rate = ii.rate_pct(cust.get("現折"))
    new = {"disc": "" if rate else ii.NO_DISC, "rate": rate}
    if prev:
        new.update(title="", tax="", titles=[], taxes=[])
    names = {"disc": None, "disc_any": new["disc"] or None, "rate": float(rate)}
    if prev:
        names.update({k: "" for k in ["title", "tax"] + [f"{k}{n}" for k in ("title", "tax") for n in range(ii.MAX_ITEMS)]})
    for n, v in names.items():      # 直接覆寫，不刪掉再重建
        if f"inv_w_{n}" in ss:
            ss[f"inv_w_{n}"] = v
    ss[SS_DATA] = dict(ss.get(SS_DATA) or {}, **new)


def _prep(snap, base, prefix):
    """回傳 (備份用的 key, 目前內容, 建 widget key 的函式)。"""
    ss = st.session_state
    data_key = SS_DATA if prefix == "inv" else f"{prefix}_data"
    if prefix == "inv":
        if SS_LOAD in ss:
            ss[data_key] = ss.pop(SS_LOAD)
            for k in [k for k in ss if str(k).startswith("inv_w_")]:
                del ss[k]
            ss.pop(SS_CUST, None)
        _follow_customer(snap.get("customer") or {})
    cur = dict(ii.input_of(base or snap), **(ss.get(data_key) or {}))

    def key(name, val):
        k = f"{prefix}_w_{name}"
        if k not in ss:
            ss[k] = val
        return k
    return data_key, cur, key


def _fields(snap, cur, key, cols=None):
    """一定要看的欄位：開立日、備註；客戶有現折才問怎麼開；主檔統編不能用才要填統編。回傳畫了哪些。"""
    ss, cust = st.session_state, snap.get("customer") or {}
    a, b = cols or st.columns([1, 3])
    a.date_input("發票開立日（可之後補）", key=key("date0", _d((cur["dates"] or [""])[0])),
                 help="內部用，不印在 CUE 上。非必填：沒填也能訂檔，補了日期才會建立發票申請單。分次或分波開時，這裡是第一張的日期。")
    b.text_area("發票備註（打什麼，發票申請單就帶什麼）", height=68, key=key("remark", cur["remark"]),
                placeholder="例：電子發票，請備註走期與個案名；沒有可留空")
    drawn = {"date0", "remark"}
    rate = ii.master_disc(snap)
    bad = bool(cust.get("編號")) and not ii.tax_ok(cust.get("統編"))
    if not rate and not bad:
        return drawn
    c, d = st.columns([1, 1])
    if rate:
        k = key("disc", cur["disc"] or None)
        if ss[k] not in (ii.NET_OF_DISC, ii.FULL):
            ss[k] = None
        c.radio(f"這個客戶有現折 {float(ss.get(key('rate', float(cur['rate'] or rate))) or rate):g}%，發票怎麼開？", [ii.NET_OF_DISC, ii.FULL],
                index=None, horizontal=True, key=k, help="製作費不扣現折。")
        drawn.add("disc")
    if bad:
        d.text_input(f"發票統編（客戶主檔是「{cust.get('統編') or '空白'}」，不能開發票）", key=key("tax", cur["tax"]),
                     placeholder=f"8 碼統編；國外或個人填「{ii.NO_TAX}」")
        drawn.add("tax")
    return drawn


def quick(cols=None):
    """表頭的發票開立日、備註（Danny 12-24：放在統一編號旁，不要另外一大區）。其餘自動帶，少見的開法在存檔區展開。"""
    ss = st.session_state
    saved = (ss.get("cue_record") or {}).get("snap") or {}
    snap = {"customer": ss.get("ragic_customer") or {}, "review": saved.get("review"), "invoice": saved.get("invoice")}
    _k, cur, key = _prep(snap, None, "inv")
    ss[SS_DRAWN] = _fields(snap, cur, key, cols)


def beside(label, value="", **kw):
    """統一編號＋發票開立日＋備註排同一列；回傳統一編號。"""
    a, b, c = st.columns([1, 1, 3])
    out = a.text_input(label, **kw) if "key" in kw else a.text_input(label, value, **kw)
    quick((b, c))
    return out


def render(snap, *, base=None, prefix="inv", compact=False):
    """整理發票資訊並寫進 snap["invoice"]。畫面只留一行結果＋「特殊開法」收合區；必填欄位在表頭（quick），
    CUE 管理沒有表頭，compact=True 時由這裡畫。base：已存的快照（預設值來源）。"""
    ss = st.session_state
    data_key, cur, key = _prep(snap, base, prefix)
    drawn = None if prefix != "inv" else ss.pop(SS_DRAWN, None)
    modes = ii.modes(snap)
    if cur["mode"] not in modes:      # 波段數變了（單波 ↔ 多波）
        cur["mode"] = ii.CUSTOM if cur["mode"] == ii.CUSTOM else modes[0]
        _clear(["mode"], prefix)
    if drawn is None:
        drawn = _fields(snap, cur, key)
    line = st.container()
    with st.expander("⚙️ 發票特殊開法（分次、分波、抬頭或開立公司不同、製作費、常用備註；一般不用動）", expanded=False):
        inp = _form(snap, cur, key, modes, drawn)
    items = ii.build_items(snap, inp)
    gaps = [x.removeprefix("發票資訊：") for x in ii.missing(snap, inp)]
    nodate = [it["label"] or "發票" for it in items if not it["date"] and it["kind"] != "製作費"]
    with line:
        if gaps:
            st.caption("🧾 發票：送出訂檔前還要補 " + "、".join(gaps))
        elif nodate:
            st.caption(f"🧾 {'、'.join(nodate)}開立日還沒填：可以先存檔、訂檔，補了日期才會建立發票申請單。")
        else:
            st.caption("🧾 發票：" + "；".join(f"{it['label'] + ' ' if it['label'] else ''}{ii.slash(it['date'])} 開 {int(it['amount']):,}（未稅）"
                                            for it in items))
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


def _form(snap, cur, key, modes, drawn):
    from ragic_booking import order_from_cue as oc
    inp = dict(cur)
    dates, amounts = list(cur["dates"]), list(cur["amounts"])
    at = lambda seq, i, d="": seq[i] if i < len(seq) else d   # noqa: E731
    prod = ii.prod_cost(snap)

    inp["mode"] = st.radio("怎麼開", modes, horizontal=True, key=key("mode", cur["mode"]))
    ss = st.session_state
    c1, c2 = st.columns([3, 1])
    if "disc" in drawn:
        inp["disc"] = ss.get(key("disc", None)) or ""
    else:
        inp["disc"] = c1.radio("現折", ii.DISC_CHOICES, horizontal=True,
                               key=key("disc_any", cur["disc"] or None), index=None,
                               help="訂檔的現折也用這裡的設定。製作費不扣現折。") or ""
    if inp["disc"] != ii.NO_DISC:
        inp["rate"] = c2.number_input("現折 %", min_value=0.0, max_value=100.0, step=0.5, format="%.2f",
                                      key=key("rate", float(cur["rate"] or ii.master_disc(snap) or 0)))
    want = ii.expected_total(snap, inp)
    show = lambda n: "請先選現折" if not inp["disc"] else f"{n:,}"   # noqa: E731  沒選就顯示金額會被誤認成已定案

    def day(col, label, i):
        if not i:      # 第一張的日期在表頭填，不重複顯示輸入框
            v = ss.get(key("date0", _d(at(dates, 0))))
            col.caption(label)
            col.markdown(f"{v:%Y/%m/%d}" if v else "請在上方「發票開立日」填")
            return _s(v)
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
        inp["dates"], inp["amounts"] = [_s(ss.get(key("date0", _d(at(dates, 0)))))], []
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
        if "tax" not in drawn:
            inp["tax"] = c.text_input("統編（跟客戶主檔不同才填）", placeholder=str(cust.get("統編") or ""),
                                      key=key("tax", cur["tax"])).strip()
    if "tax" in drawn:
        inp["tax"] = str(ss.get(key("tax", "")) or "").strip()
    k = key("remark", cur["remark"])
    inp["remark"] = ss.get(k) or ""
    quick = ii.quick_remarks(snap, inp)
    st.caption("常用備註：按一下加到上方「發票備註」最後面，可以再改")
    for i, (col, (label, text)) in enumerate(zip(st.columns(4), quick)):
        col.button(f"＋ {label}", key=f"{k}_fill{i}", on_click=_append, args=(k, text), width="stretch",
                   help="加入：\n\n" + text.replace("\n", "\n\n"))
    return inp

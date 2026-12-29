# -*- coding: utf-8 -*-
"""
簡易模式 v2 UI（Streamlit）—— 三步：選組合 → 輸預算 → 選開始日，自動出預覽（§9）

計算走 simple_model.build_model；Excel 走 simple_excel.render；預覽走 simple_html。
內部成本不出現在客戶檔案；Google Sheet 斷線用內建備援並警示，不 crash。
"""
import dataclasses
from datetime import date, timedelta

import streamlit as st
import streamlit.components.v1 as components

import simple_config as sc
import simple_model as sm
import simple_excel as se
import simple_html as shtml
import simple_preview as spv
import simple_general as sg
from utils import safe_filename
from pdf_converter import xlsx_bytes_to_pdf_bytes

_XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


# =============================================================================
# 資料來源：把 app 傳入的雲端設定轉成 SheetData；缺漏處以內建備援補
# =============================================================================
def _to_sheetdata(store_counts_num, pricing_db, sec_factors):
    fb = sm.fallback_sheetdata()
    try:
        pricing = {}
        # 全家廣播 / 新鮮視
        for media in ("全家廣播", "新鮮視"):
            md = pricing_db.get(media) if pricing_db else None
            if not md:
                pricing[media] = fb.pricing[media]
                continue
            std_map = md.get("_Region_Std_Spots", {})
            regs = {}
            for region in ["全省"] + list(sc.REGIONS_ORDER):
                cell = md.get(region)
                if isinstance(cell, list) and len(cell) >= 2:
                    regs[region] = {"List": cell[0], "Net": cell[1],
                                    "Std": std_map.get(region, fb.pricing[media][region]["Std"])}
                elif region in fb.pricing[media]:
                    regs[region] = fb.pricing[media][region]
            pricing[media] = regs
        # 家樂福
        cf = pricing_db.get("家樂福") if pricing_db else None
        if cf:
            pricing["家樂福"] = {}
            for k in ("量販_全省", "超市_全省"):
                c = cf.get(k)
                if c:
                    pricing["家樂福"][k] = {"List": c["List"], "Net": c["Net"], "Std": c["Std_Spots"]}
                else:
                    pricing["家樂福"][k] = fb.pricing["家樂福"][k]
        else:
            pricing["家樂福"] = fb.pricing["家樂福"]

        stores = {}
        scn = store_counts_num or {}
        stores["全家廣播"] = {r: int(scn.get(r, fb.stores["全家廣播"][r])) for r in sc.REGIONS_ORDER}
        stores["新鮮視"] = {r: int(scn.get(f"新鮮視_{r}", fb.stores["新鮮視"][r])) for r in sc.REGIONS_ORDER}
        stores["家樂福"] = {"量販": int(scn.get("家樂福_量販", fb.stores["家樂福"]["量販"])),
                          "超市": int(scn.get("家樂福_超市", fb.stores["家樂福"]["超市"]))}

        factors = {m: dict(sec_factors.get(m, fb.factors[m])) for m in ("全家廣播", "新鮮視", "家樂福")} \
            if sec_factors else {m: dict(fb.factors[m]) for m in fb.factors}
        return sm.SheetData(pricing=pricing, factors=factors, stores=stores,
                            agency_pricing=None, from_fallback=False), None
    except Exception as e:  # noqa: BLE001 — 任何轉換失敗都退回備援，不可 crash
        return fb, str(e)


@st.cache_data(ttl=600, show_spinner=False)
def _generate(combo_key, budget, start_iso, end_iso, client, tax_id, product,
              sales, campaign, prod_cost, made_iso, _data, regions=None,
              party_b="", party_b_tax="", payment_date="", sign_iso="", billing="", barter=False):
    start = date.fromisoformat(start_iso)
    end = date.fromisoformat(end_iso)
    model = sm.build_model(combo_key, budget, start, end, client=client, tax_id=tax_id,
                           product=product, sales=sales, campaign=campaign,
                           prod_cost=prod_cost, today=date.fromisoformat(made_iso), data=_data,
                           regions=list(regions) if regions else None,
                           party_b=party_b, party_b_tax=party_b_tax, payment_date=payment_date,
                           sign_deadline=date.fromisoformat(sign_iso) if sign_iso else None,
                           billing_month=billing, barter=barter)
    xlsx = se.render(model, formulas=True)
    xlsx_val = se.render(model, formulas=False)
    htmls = shtml.render_html(model)
    return model, xlsx, xlsx_val, htmls


# 一鍵CUE 公司格式：東吳＝簡易模式原版面（宜歆範本）；聲活／鉑霖＝一般CUE 同款版面（simple_general）
FORMAT_OPTIONS = ["東吳", "聲活", "鉑霖"]   # 12-16：元朗（交換合約）只在一般流程的「交換專案CUE」出現
BARTER_FORMATS = {"元朗"}   # 交換合約格式：檔次依定價核算（宜歆 10/22 #4-2）


@st.cache_data(ttl=600, show_spinner=False)
def _render_general(fmt, sales_full, combo_key, budget, start_iso, end_iso, client, tax_id, product,
                    sales, campaign, prod_cost, made_iso, _data, regions=None, payment_date="",
                    bonus=None, _bonus_data=None, sign_iso="", billing="", barter=False):
    """聲活／鉑霖（或有加贈的東吳）：同一份簡易模式 model，改用一般 CUE renderer 產 Excel／HTML。
    bonus：檔次調整（加贈）設定；_bonus_data＝(pricing_db, sec_factors, store_counts_num, regions_order)。"""
    model, _x, _xv, _h = _generate(combo_key, budget, start_iso, end_iso, client, tax_id, product,
                                   sales, campaign, prod_cost, made_iso, _data, regions,
                                   payment_date=payment_date, sign_iso=sign_iso, billing=billing,
                                   barter=barter)
    tf = _bonus_transform(model, bonus, _bonus_data)
    return (sg.render_xlsx(model, fmt, sales_person=sales_full, transform=tf),
            sg.render_htmls(model, fmt, transform=tf))


def _bonus_transform(model, bonus, bonus_data):
    """加贈設定 → 一般 CUE rows 轉換函式（無設定回 None）。"""
    if not bonus or not bonus_data:
        return None
    from bonus_adjust import apply_bonus
    pdb, fac, stores, regs = bonus_data
    return lambda rows: apply_bonus(rows, bonus, model.start, model.end, pdb, fac, stores, regs)


def _next_monday_after(days_ahead=10):
    d = date.today() + timedelta(days=days_ahead)
    while d.weekday() != 0:
        d += timedelta(days=1)
    return d


_REACH_TABLE_NAME = {"全家廣播": "全家通路廣播", "新鮮視": "TV（新鮮視）",
                     "家樂福": "萬家福．樂家康通路廣播"}


def _summary_cards(items):
    """摘要數字卡：取代 st.metric（固定欄寬，大數字會被截成「…」）。
    卡片寬度隨內容、放不下自動換行，數字永遠完整顯示。"""
    from html import escape
    cards = "".join(
        f'<div style="flex:1 1 auto;min-width:max-content;padding:4px 16px 8px 0;">'
        f'<div style="font-size:0.875rem;opacity:0.75;white-space:nowrap;">{escape(lbl)}</div>'
        f'<div style="font-size:1.9rem;line-height:1.3;white-space:nowrap;">{escape(val)}</div></div>'
        for lbl, val in items)
    st.markdown(f'<div style="display:flex;flex-wrap:wrap;gap:4px 8px;margin-bottom:12px;">{cards}</div>',
                unsafe_allow_html=True)


def _render_reach(sheet, family):
    """📣 預估曝光／人流區塊（§4.1）：逐平台×地區明細 + 可複製客戶用文字 + 計算方式。"""
    from agency_cue import rhu
    reach = sheet.reach or {}
    by_plat = reach.get("by_platform") or []
    if not by_plat:
        return
    est = "（估算，依子公司規則延伸）" if family in ("2008", "carat", "ddrive") else ""
    st.markdown(f"**📣 預估曝光／人流（{sheet.seconds}秒版）**{est}"
                "　　:gray[依公司「各平台人流計算方式」逐地區試算]")

    rows = []
    for e in by_plat:
        pname = _REACH_TABLE_NAME.get(e["platform"], e["platform"])
        regs = e.get("regions") or [{
            "label": "全區", "stores": e["stores"], "spots": e["spots"],
            "impressions": e["impressions"], "traffic": e["traffic"]}]
        for i, r in enumerate(regs):
            rows.append({
                "平台": pname if i == 0 else "",
                "地區／通路": r["label"],
                "店數": f"{r['stores']:,}",
                "檔次": f"{r['spots']:,}",
                "總曝光次數": f"{r['impressions']:,}",
                "曝光期間店舖總人流量": f"{rhu(r['traffic']):,}",
            })
        # 平台小計
        rows.append({
            "平台": "", "地區／通路": "小計", "店數": f"{e['stores']:,}",
            "檔次": f"{e['spots']:,}", "總曝光次數": f"{e['impressions']:,}",
            "曝光期間店舖總人流量": f"{rhu(e['traffic']):,}",
        })
    tot = reach.get("total", {})
    rows.append({
        "平台": "合計", "地區／通路": "", "店數": "", "檔次": "",
        "總曝光次數": f"{tot.get('impressions', 0):,}",
        "曝光期間店舖總人流量": f"{rhu(tot.get('traffic', 0)):,}",
    })
    st.dataframe(rows, hide_index=True, use_container_width=True)

    lines = reach.get("lines") or []
    if lines:
        st.caption("📋 複製給客戶（公司格式：各平台合計，右上角可一鍵複製）")
        st.code("\n".join(lines), language=None)
    with st.expander("計算方式"):
        st.caption("全家企頻／新鮮視：每店每日人流 1,000 人 ÷ 24 小時 ÷ 6 窗口 × 各地區店數 × 檔次（逐區加總）；"
                   "萬家福：660,000 ÷ 14 小時 × 量販檔次；"
                   "樂家康：200,000 ÷ 24 小時 × 0.75 × 超市檔次。"
                   "（萬家福．樂家康總曝光固定 860,000，與檔次天數無關）")


def _pills(label, options, fmt, key, default_index=0):
    """st.pills（Streamlit≥1.40）；不支援時退回 radio。"""
    try:
        val = st.pills(label, options, format_func=fmt, key=key,
                       default=options[default_index], selection_mode="single")
        return val if val is not None else options[default_index]
    except Exception:
        return st.radio(label, options, format_func=fmt, key=key + "_r",
                        index=default_index, horizontal=True)


# =============================================================================
# 主 UI
# =============================================================================
def render_simple_cue(store_counts_num=None, pricing_db=None, sec_factors=None,
                      regions_order=None, sales_map=None, family="subsidiary"):
    """family="subsidiary"：簡易模式（子公司組合）；"agency"：代理商CUE 分頁內的一鍵模板（2008／凱絡／佳聖）。"""
    is_agency = family == "agency"
    # 從 Ragic「我的 CUE」開啟時的覆寫值（無 key 的欄位以此為預設值；開新 CUE 時清除）
    _ov = cue_store_from(st.session_state.get("_simple_restore") or {})
    st.title("⚡ 代理商一鍵 CUE" if is_agency else "⚡ 一鍵 CUE")
    st.caption("選平台組合 → 輸入預算 → 選開始日，立即顯示與公司範本一致的預覽，可下載 Excel／PDF。")

    data, err = _to_sheetdata(store_counts_num, pricing_db, sec_factors)
    if err or data.from_fallback:
        st.warning(f"設定檔讀取異常，改用內建備援價格（{sc.SHEET_FALLBACK_DATE}）。"
                   + (f"（{err}）" if err else ""))

    # 【1】平台組合
    st.markdown("**【1】平台組合**")
    # 兩邊 widget key 分開：切換模式時，另一邊選過的組合不會帶進來（選項不在清單內會出錯）
    all_keys = sc.AGENCY_COMBOS if is_agency else sc.SUBSIDIARY_COMBOS
    combo_key = _pills("平台組合", all_keys, lambda k: sc.COMBOS[k]["label"],
                       key="agency_simple_combo" if is_agency else "simple_combo")
    st.caption("　" + sc.COMBOS[combo_key]["hint"])

    # 公司格式（僅子公司組合；代理商模板有自己的抬頭）
    fmt = "東吳"
    if not is_agency:
        if st.session_state.get("simple_format") not in FORMAT_OPTIONS:
            st.session_state.pop("simple_format", None)   # 舊存檔的元朗 → 回預設
        fmt = st.radio("選擇格式", FORMAT_OPTIONS, horizontal=True, key="simple_format",
                       help="東吳：公司範本版面。聲活／鉑霖：與一般CUE 選該格式時的版面相同。交換合約請用 CUE 類型「交換專案CUE」。")
        if fmt in BARTER_FORMATS:
            st.caption("📌 **交換合約**：檔次依**定價**核算（企頻全省 40 萬、新鮮視全省 15 萬），不依實收價。")
    barter = fmt in BARTER_FORMATS

    # 【2】預算
    st.markdown("**【2】預算（未稅 Net）**")
    if "simple_budget2" not in st.session_state:
        st.session_state["simple_budget2"] = 250000
    try:
        pick = st.pills("常用預算", sc.BUDGET_PRESETS,
                        format_func=lambda a: f"{a // 10000}萬",
                        selection_mode="single", key="budget_pills")
        if pick:
            st.session_state["simple_budget2"] = pick
    except Exception:
        bc0 = st.columns(len(sc.BUDGET_PRESETS))
        for i, amt in enumerate(sc.BUDGET_PRESETS):
            if bc0[i].button(f"{amt // 10000}萬", key=f"bp_{amt}"):
                st.session_state["simple_budget2"] = amt
    bc = st.columns([2, 3])
    budget = bc[0].number_input(
        "金額", min_value=10000, step=10000,
        value=int(st.session_state["simple_budget2"]), format="%d",
        label_visibility="collapsed")
    st.session_state["simple_budget2"] = int(budget)
    bc[1].markdown(f"含 5% 稅約 **${int(round(budget * 1.05)):,}**")

    # 【3】走期
    st.markdown("**【3】走期**")
    d1, d2, d3 = st.columns([2, 2, 2])
    with d1:
        start = st.date_input("開始日", value=_ov.get("start", _next_monday_after()), format="YYYY-MM-DD")
    with d2:
        weeks = st.select_slider("週數", options=list(range(1, sc.MAX_WEEKS + 1)), value=_ov.get("weeks", 2))
    default_end = start + timedelta(days=weeks * 7 - 1)
    # 讀回的結束日只在開始日／週數沒改時沿用（改了就回到自動計算）
    if _ov.get("end") and _ov.get("start") == start and _ov.get("weeks") == weeks:
        default_end = _ov["end"]
    with d3:
        end = st.date_input("結束日", value=default_end, format="YYYY-MM-DD")
    if end < start:
        end = default_end
    ndays = (end - start).days + 1
    sign = start - timedelta(days=7)
    st.caption(f"　共 {ndays} 天，回簽 {sign:%m/%d}、素材 {sign:%m/%d} 前")
    if ndays > sc.MAX_DAYS:
        st.error(f"組合快排單張最多 {sc.MAX_WEEKS} 週（{sc.MAX_DAYS} 天）；"
                 "更長走期請用一般 CUE 分月製作。")
        return
    if start < date.today() + timedelta(days=7):
        st.warning("距上檔不足 7 天，回簽／素材時程可能來不及。")

    # 甲乙方／付款／其他（收合）
    import ragic_ui
    # 10/14 實測：同事找不到改客戶名稱／選業務的地方 → 標題寫出內含欄位（標題固定，避免打字時收合）
    with st.expander("客戶名稱／業務／產品／付款／甲乙方（點開修改）"):
        st.caption("甲方＝客戶、乙方＝我方（供應商）。回簽截止日、請款月份、付款兌現日期存檔前必填（會寫入 Ragic）。")
        pcol = st.columns(2)
        for _k in ("simple_client", "simple_tax", "simple_product"):
            st.session_state.setdefault(_k, "")   # 可由 Ragic 客戶帶入
        client = pcol[0].text_input("甲方／客戶名稱", key="simple_client")
        tax_id = pcol[0].text_input("甲方統一編號", key="simple_tax")
        if fmt == "東吳":
            party_b = pcol[1].text_input("乙方名稱（我方）", _ov.get("party_b", ""))
            party_b_tax = pcol[1].text_input("乙方統一編號", _ov.get("party_b_tax", ""))
        else:
            # 聲活／鉑霖版面的公司抬頭與乙方由一般CUE 版面固定帶入
            party_b = party_b_tax = ""
            pcol[1].caption(f"乙方：依{fmt}格式自動帶入")

        e1, e2, e3 = st.columns(3)
        sign_deadline = e1.date_input("回簽截止日 *", _ov.get("sign") or sign, format="YYYY-MM-DD")
        import remark_defaults as _rd   # 12-21：請款月份播畢當月（過 25 號算下個月）、付款兌現日播畢後一個月
        billing = e1.text_input("請款月份 *", _ov.get("billing") or _rd.billing_month(end, "roc"))
        if _ov.get("payment"):
            st.session_state.setdefault("simple_payment", _ov["payment"])
        _rd.follow(st.session_state, "simple_payment", _rd.roc_dot(_rd.payment_date(end)))
        payment_date = e1.text_input("付款兌現日期 *（民國，如 115.11.30）", key="simple_payment")
        product = e2.text_input("產品名稱", key="simple_product")
        sales_options = list(sales_map.keys()) if sales_map else []
        _s_opts = ["—"] + sales_options
        _s_idx = (_s_opts.index(_ov["sales_name"]) if _ov.get("sales_name") in _s_opts
                  else ragic_ui.default_sales_index(sales_options, offset=1) or 0)
        sales_name = e2.selectbox("業務", _s_opts, index=_s_idx) if sales_options else "—"
        # 下拉顯示姓名、傳暱稱給 model（檔名用暱稱，§3-1）
        sales = "" if sales_name == "—" else (sales_map.get(sales_name) or sales_name)
        prod_cost = e3.number_input("製作費（未稅）", min_value=0, value=int(_ov.get("prod_cost", 0)), step=1000)
        campaign = e3.text_input("Campaign（2008 用）", _ov.get("campaign", ""))

    # 進階：指定投放區域（僅子公司；含全家企頻／新鮮視的區塊才有分區）
    regions = ()
    combo_def = sc.COMBOS[combo_key]
    region_medias = [m for m in combo_def.get("blocks", []) if m in ("全家廣播", "新鮮視")]
    if region_medias and combo_def["family"] == "subsidiary":
        disp = "／".join(sc.PLATFORM_DISPLAY[m] for m in region_medias)
        with st.expander("🌏 進階：指定投放區域（預設全省）"):
            st.caption(f"僅影響 {disp} 區塊。留空＝全省（套裝價）；勾選特定區域＝只投該區，"
                       "預算集中、以各區牌價加總試算檔次。（家樂福不分區，不受影響）")
            picked = st.multiselect(
                "投放區域", options=list(sc.REGIONS_ORDER),
                format_func=lambda r: sc.REGION_LABELS.get(r, r),
                default=[], key="simple_regions")
            regions = tuple(r for r in sc.REGIONS_ORDER if r in picked)
            if regions and len(regions) < len(sc.REGIONS_ORDER):
                st.info("已指定 " + "、".join(sc.REGION_LABELS[r] for r in regions)
                        + f"（共 {len(regions)} 區）—— 非全省，分區聚合規則待老闆確認。")

    st.divider()
    if budget <= 0 or ndays <= 0:
        st.error("請輸入正確的預算與走期。")
        return

    try:
        with st.spinner("產生中…"):
            model, xlsx, xlsx_val, htmls = _generate(
                combo_key, int(budget), start.isoformat(), end.isoformat(),
                client, tax_id, product, sales, campaign, int(prod_cost),
                date.today().isoformat(), data, regions,
                party_b=party_b, party_b_tax=party_b_tax, payment_date=payment_date,
                sign_iso=sign_deadline.isoformat(), billing=billing, barter=barter)
        # 檔次調整（加贈，不收費）：簡易範本沒有加贈列，有加贈時東吳改用一般CUE 東吳版面
        bonus = {}
        _bonus_data = (pricing_db or {}, sec_factors or {}, store_counts_num or {}, list(regions_order or sc.REGIONS_ORDER))
        if is_agency:
            with st.expander("📌 檔次調整（加贈，不收費）", expanded=False):
                st.caption("代理商一鍵模板不支援加贈列；需要加贈請改用「自訂代理商CUE」。")
        else:
            from bonus_adjust import render_bonus_ui
            all_rows = [r for s_ in model.sheets for r in sg.sheet_to_rows(s_)]
            bonus = render_bonus_ui(all_rows, start, end, _bonus_data[3], key_prefix="simple_")
            if bonus and fmt == "東吳":
                st.caption("有加贈檔次時，東吳格式改用一般CUE 的東吳版面（簡易範本沒有加贈列）。")
        if fmt != "東吳" or bonus:
            with st.spinner("產生中…"):
                xlsx_val, htmls = _render_general(
                    fmt, sales_name if sales_name != "—" else "",
                    combo_key, int(budget), start.isoformat(), end.isoformat(),
                    client, tax_id, product, sales, campaign, int(prod_cost),
                    date.today().isoformat(), data, regions, payment_date=payment_date,
                    bonus=bonus or None, _bonus_data=_bonus_data,
                    sign_iso=sign_deadline.isoformat(), billing=billing, barter=barter)
    except Exception as e:  # noqa: BLE001
        st.error(f"產生失敗：{e}")
        st.exception(e)
        return

    # 摘要
    s0 = model.sheets[0]
    grand = s0.fees.get("grand") or s0.fees.get("total")
    total_spots0 = sum(r.spots for b in s0.blocks for r in b.rows)
    from agency_cue import rhu as _rhu
    reach_traffic0 = _rhu((s0.reach or {}).get("total", {}).get("traffic", 0))
    _summary_cards([
        ("秒數版本", f"{len(model.sheets)}"),
        ("走期天數", f"{ndays}"),
        ("Package (Net)", f"${int(budget):,}"),
        ("Grand Total", f"${int(grand):,}"),
        ("總檔次（首版）", f"{total_spots0:,}"),
        ("預估總人流（首版）", f"{reach_traffic0:,}"),
    ])

    # 下載
    #   主要：值版 —— 開啟即見數字（公式版在 Excel 受保護檢視/未重算時 rate 會空白）
    #   次要：公式版 —— 業務可改每日檔次讓 rate/Total 自動更新
    fname = safe_filename(model.filename)
    # edit_fname = safe_filename(fname.replace(".xlsx", "-可編輯.xlsx"))  # 可編輯版隱藏中
    # 下載移到下方「☁️ 存檔到 Ragic」：存檔後才能下載（第 5 期，每張出過的 CUE 納入統計）
    pdf = None
    if spv.has_soffice():
        pdf, _tag, _msg = xlsx_bytes_to_pdf_bytes(xlsx_val, fname)
        if not pdf:
            st.caption(f"（PDF 產生失敗：{_msg}）")
    dc = st.columns(4)
    st.caption("⬇️ 下載 Excel／PDF 請到頁面下方「☁️ 存檔到 Ragic」，存檔後即可下載。")
    if dc[3].button("🔁 重新整理設定檔"):
        st.cache_data.clear()
        st.rerun()

    # 預覽（每秒數一個 tab）：優先 PDF 頁面影像，否則退回 HTML
    pngs = None
    if spv.has_soffice():
        with st.spinner("產生預覽…"):
            pngs = spv.xlsx_to_page_pngs(xlsx_val)
        if pngs is not None and len(pngs) != len(model.sheets):
            st.info(f"PDF 頁數（{len(pngs)}）與分頁數（{len(model.sheets)}）不符，改用網頁預覽。")
            pngs = None

    tabs = st.tabs([f"{s.seconds}秒版" for s in model.sheets])
    for idx, (tab, (title, html), sheet) in enumerate(zip(tabs, htmls, model.sheets)):
        with tab:
            total_spots = sum(r.spots for b in sheet.blocks for r in b.rows)
            g = sheet.fees.get("grand") or sheet.fees.get("total")
            st.caption(f"{sheet.seconds}秒版 ｜ 總檔次 {total_spots:,} ｜ Grand Total ${int(g):,}")
            _render_reach(sheet, model.family)
            st.divider()
            if pngs is not None:
                st.image(pngs[idx], use_container_width=True)
            else:
                components.html(html, height=shtml.estimate_height(sheet) if fmt == "東吳" and not bonus else 700,
                                scrolling=True)
            with st.expander("檔次明細（僅供業務/主管，不進客戶檔案）"):
                for blk in sheet.blocks:
                    disp = sc.PLATFORM_DISPLAY.get(
                        {"全家廣播": "全家廣播", "新鮮視": "新鮮視", "家樂福": "家樂福量販"}
                        .get(blk.platform, blk.platform), blk.platform)
                    main = next((r for r in blk.rows if r.kind == "main"), blk.rows[0])
                    st.write(f"**{disp}**：主檔次 {main.spots:,}／每日 {main.schedule[0] if main.schedule else 0}")
                if model.family == "subsidiary":
                    fill = sheet.hidden_net_total / sheet.budget * 100 if sheet.budget else 0
                    st.caption(f"隱藏實收 ${int(sheet.hidden_net_total):,}／填滿率 {fill:.1f}%")

    _save_to_ragic(model, is_agency, fmt, fname, xlsx_val, pdf,
                   combo_key="agency_simple_combo" if is_agency else "simple_combo",
                   ov={"start": start, "weeks": weeks, "end": end, "party_b": party_b, "party_b_tax": party_b_tax,
                       "payment": payment_date, "sales_name": sales_name, "prod_cost": int(prod_cost),
                       "campaign": campaign, "sign": sign_deadline, "billing": billing},
                   sales=sales, budget=int(budget), transform=_bonus_transform(model, bonus, _bonus_data),
                   sales_full=sales_name if sales_name != "—" else "")


def cue_store_from(d):
    import cue_store as cs
    return cs.from_jsonable(d)


def _agency_dl_xlsx(model, xlsx_val):
    """代理商 2008／凱絡：下載／存檔的 Excel 給公式版（點進去看得到算法），補值版當快取值
    （受保護檢視不空白；12-29 Cristy：凱絡-純喫茶下載後沒公式）。其他組合、失敗時照舊給值版。"""
    if getattr(model, "family", "") not in ("2008", "carat"):
        return xlsx_val
    try:
        from xlsx_formula_values import merge_formula_values
        return merge_formula_values(se.render(model, formulas=True), xlsx_val)
    except Exception:  # noqa: BLE001
        return xlsx_val


def _picked_files(model, sheet, fmt, fname, transform=None, sales_full=""):
    """只含採用秒數版那一張的 Excel／PDF（存檔附件與下載用）。
    預覽仍列出所有秒數版給業務比較，但給客戶的檔案只留選定的那一張（宜歆回饋）。"""
    sub = dataclasses.replace(model, sheets=[sheet])
    if fmt != "東吳" or transform:
        xlsx = sg.render_xlsx(sub, fmt, sales_person=sales_full, transform=transform)
    else:
        xlsx = se.render(sub, formulas=False)
    pdf = None
    if spv.has_soffice():
        pdf, _tag, _msg = xlsx_bytes_to_pdf_bytes(xlsx, fname)   # PDF 用值版
    if fmt == "東吳" and not transform:
        xlsx = _agency_dl_xlsx(sub, xlsx)
    return {"xlsx": (fname, xlsx),
            "pdf": (safe_filename(fname.replace(".xlsx", ".pdf")), pdf) if pdf else None}


def _save_to_ragic(model, is_agency, fmt, fname, xlsx_val, pdf, *, combo_key, ov, sales, budget, transform=None,
                   sales_full=""):
    """Ragic 存檔（第 2 期）。簡易模式各秒數版是給客戶挑的選項，存檔時選定採用的秒數版。"""
    import cue_store as cs
    import ragic_ui
    from bonus_adjust import bonus_keys
    secs = [s.seconds for s in model.sheets]
    pick_key = "agency_simple_pick_sec" if is_agency else "simple_pick_sec"
    if st.session_state.get(pick_key) not in secs:
        st.session_state.pop(pick_key, None)
    sec = st.selectbox("這份 CUE 採用的秒數版（存檔／訂檔以此為準）", secs, key=pick_key,
                       format_func=lambda x: f"{x}秒版")
    sheet = model.sheets[secs.index(sec)]
    if transform:   # 有加贈：與輸出同一份 rows（加贈列實收 0）
        rows = cs.norm_general_rows(transform(sg.sheet_to_rows(sheet)))
    else:
        rows = cs.norm_simple_sheet(model, sheet)
    if model.family == "subsidiary":
        rows = cs.scale_net(rows, budget)
    header = {"client": model.client, "tax_id": model.tax_id, "product": model.product,
              "format": fmt if not is_agency else sc.COMBOS[model.combo_key]["label"],
              "sales": sales, "start": model.start, "end": model.end, "budget": budget, "final": budget,
              "prod_cost": model.sheets[0].prod_cost, "seconds_pick": sec}
    restore = ragic_ui.capture([combo_key, combo_key + "_r", "simple_format", "simple_budget2", "simple_client",
                                "simple_tax", "simple_product", "simple_regions", "simple_payment", pick_key] + bonus_keys("simple_"))
    restore["_simple_restore"] = ov
    mode = "代理商一鍵" if is_agency else "簡易模式"
    snap = cs.make_snapshot(mode, header, [{"label": "", "start": model.start, "end": model.end, "rows": rows}],
                            restore=restore, customer=st.session_state.get(ragic_ui.SS_CUSTOMER))
    if len(model.sheets) == 1:
        files = {"xlsx": (fname, _agency_dl_xlsx(model, xlsx_val) if fmt == "東吳" and not transform else xlsx_val),
                 "pdf": (safe_filename(fname.replace(".xlsx", ".pdf")), pdf) if pdf else None}
    else:   # 多秒數版：只輸出採用的那一張（存檔／下載時才產生）
        files = lambda: _picked_files(model, sheet, fmt, fname, transform, sales_full)  # noqa: E731
    # 回簽截止日／請款月份／付款兌現日：存檔必填（10/14 實測 cue/2 這三欄空白）
    pay = parse_roc_date(ov.get("payment"))
    snap["header"]["payment_date"] = cs.to_jsonable(pay)   # 訂檔「收款日期」預設
    save_block = ([] if str(ov.get("billing") or "").strip() else ["請款月份"])         + ([] if pay else ["付款兌現日期（民國，如 115.11.30）"])
    from config import RAGIC_MAP
    ragic_ui.render_save_panel(
        snap, files=files, save_block=save_block,
        extra_fields={RAGIC_MAP["date_sign"]: str(ov.get("sign") or ""), RAGIC_MAP["bill_month"]: ov.get("billing", ""),
                      RAGIC_MAP["date_pay"]: str(pay or "")},
        key_prefix="agsimple_save" if is_agency else "simple_save")


def parse_roc_date(text):
    """付款兌現日期文字 → date：民國 115.11.30／115/11/30／115-11-30，或西元 2026-11-30；佔位（XX）或無法辨識回 None。"""
    import re
    m = re.fullmatch(r"\s*(\d{2,4})\s*[./\-年]\s*(\d{1,2})\s*[./\-月]\s*(\d{1,2})\s*日?\s*", str(text or ""))
    if not m:
        return None
    y, mo, d = (int(x) for x in m.groups())
    if y < 1911:
        y += 1911
    try:
        return date(y, mo, d)
    except ValueError:
        return None

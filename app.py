"""
Cue Sheet Pro (媒體排程生成系統)
重構版本 - 模組化架構

用途: 協助業務生成媒體排程表 (Cue表)，支援 HTML 預覽、Excel/PDF 下載及 Ragic 資料庫串接。
維護注意: 此系統依賴外部 Google Sheet 作為設定檔，以及 LibreOffice 進行 PDF 轉檔。
"""

import tw_time  # noqa: F401  最先載入：主機是 UTC，時區先固定成台灣
import calendar
import streamlit as st
import traceback
import time
from datetime import timedelta, datetime, date
from decimal import Decimal, ROUND_HALF_UP


def _last_day_of_next_month():
    """下一個月的最後一天（用於年約季約付款兌現日預設）。"""
    today = date.today()
    if today.month == 12:
        return date(today.year + 1, 1, 31)
    _, last = calendar.monthrange(today.year, today.month + 1)
    return date(today.year, today.month + 1, last)


def _last_day_of_month_after(d):
    """給定某日，回傳「該日所在月份的下一個月」的最後一天（用於各波段付款兌現日預設）。"""
    if d is None:
        return _last_day_of_next_month()
    if d.month == 12:
        _, last = calendar.monthrange(d.year + 1, 1)
        return date(d.year + 1, 1, last)
    _, last = calendar.monthrange(d.year, d.month + 1)
    return date(d.year, d.month + 1, last)


def _slice_rows_to_segment(rows, start_date, seg_start, seg_end):
    """將 rows 的 schedule 切出波段區間，回傳新 rows（不改動原 list）。"""
    from copy import deepcopy
    seg_d0 = (seg_start - start_date).days
    seg_d1 = (seg_end - start_date).days
    seg_days = (seg_end - seg_start).days + 1
    out = []
    for r in rows:
        nr = deepcopy(r)
        if "schedule" in nr and isinstance(nr["schedule"], list):
            full = nr["schedule"]
            nr["schedule"] = full[seg_d0 : seg_d1 + 1] if seg_d0 >= 0 and seg_d1 < len(full) else [0] * seg_days
            if nr.get("is_health") and full:   # 全民健康視：曝光依波段天數比例
                nr["impressions"] = int(round((nr.get("impressions") or 0) * seg_days / len(full)))
        out.append(nr)
    return out


_PLAT_PERIOD_LABEL = {"全家廣播": "全家廣播", "新鮮視": "新鮮視", "家樂福": "萬家福．樂家康", "全民健康視": "全民健康視"}


def _render_platform_period_ui(medias, start_date, end_date):
    """各平台不同走期（小花 1124-4：12/1–14 走新鮮視、12/15–28 走萬家福，同一張 CUE）。
    回傳 {media: (開始, 結束)}，只含與整張走期不同的平台；未啟用回傳 {}。做法同「各區走期不同」：檔次照預算算、平均排進該平台走期。"""
    ss = st.session_state
    with st.expander("📅 各平台走期不同", expanded=bool(ss.get("plat_period_on"))):
        if not st.checkbox("啟用各平台走期", key="plat_period_on",
                           help="例：12/1～12/14 走新鮮視、12/15～12/28 走萬家福，同一張 CUE。各平台檔次照預算算，平均排進自己的走期，其他日子 CUE 上留空。"):
            return {}
        st.caption(f"每個平台的走期須在 {start_date:%Y/%m/%d}～{end_date:%Y/%m/%d} 內；回饋門檻、付款日仍以整張走期為準。")
        out = {}
        for m in medias:
            ks, ke = f"plat_period_s_{m}", f"plat_period_e_{m}"
            ss[ks] = min(max(ss.get(ks, start_date), start_date), end_date)
            ss[ke] = min(max(ss.get(ke, end_date), start_date), end_date)
            c1, c2 = st.columns(2)
            s_ = c1.date_input(f"{_PLAT_PERIOD_LABEL.get(m, m)} 開始", key=ks, min_value=start_date, max_value=end_date)
            e_ = c2.date_input(f"{_PLAT_PERIOD_LABEL.get(m, m)} 結束", key=ke, min_value=start_date, max_value=end_date)
            if e_ < s_:
                st.warning(f"{_PLAT_PERIOD_LABEL.get(m, m)}：結束日早於開始日，沿用整張走期。")
                continue
            if (s_, e_) != (start_date, end_date):
                out[m] = (s_, e_)
        return out


def _merge_platform_periods(region_periods, plat_periods, rows):
    """平台走期展開成該平台每一區的走期；該區已有自己的走期（各區走期不同）時以區為準。"""
    for m, period in (plat_periods or {}).items():
        rp = dict(region_periods.get(m) or {})
        for r in rows:
            if r.get("media") == m and r.get("region") not in rp:
                rp[r.get("region")] = period
        region_periods[m] = rp
    return region_periods


def _render_region_period_ui(prefix, regs, start_date, end_date):
    """各區不同走期（spec：各區不同走期.md）：回傳 {區域: (開始, 結束)}，只含與整張走期不同的區；未啟用回傳 {}。"""
    ss = st.session_state
    with st.expander("📅 各區走期不同", expanded=bool(ss.get(f"{prefix}use_region_period"))):
        if not st.checkbox("啟用各區走期", key=f"{prefix}use_region_period",
                           help="例：北區走 1/1～1/31、桃竹苗只走 1/1～1/15。該區檔次會平均排進自己的走期，其他日子 CUE 上留空。各區預算請用上方「自訂區域比例」。"):
            return {}
        st.caption(f"每區走期須在 {start_date:%Y/%m/%d}～{end_date:%Y/%m/%d} 內。")
        out = {}
        for r in regs:
            ks, ke = f"{prefix}period_s_{r}", f"{prefix}period_e_{r}"
            # 整張走期改過時，把超出範圍的舊值夾回走期內（widget 建立前改值）
            ss[ks] = min(max(ss.get(ks, start_date), start_date), end_date)
            ss[ke] = min(max(ss.get(ke, end_date), start_date), end_date)
            c1, c2 = st.columns(2)
            s = c1.date_input(f"{r} 開始", key=ks, min_value=start_date, max_value=end_date)
            e = c2.date_input(f"{r} 結束", key=ke, min_value=start_date, max_value=end_date)
            if e < s:
                st.warning(f"{r}：結束日早於開始日，此區沿用整張走期。")
                continue
            if (s, e) != (start_date, end_date):
                out[r] = (s, e)
        return out


def _parse_amount(raw):
    """金額欄文字 → 數字：可填 150000、150,000、15萬；空白或看不懂回 0。"""
    t = str(raw or "").replace(",", "").replace("，", "").replace(" ", "").replace("$", "")
    mult = 1
    if t.endswith("萬"):
        t, mult = t[:-1], 10000
    try:
        return max(0.0, float(t) * mult) if t else 0.0
    except ValueError:
        return 0.0


def _plat_amt_key(share_key):
    return share_key.replace("_share", "_amt")


def _plat_share_sync(keys, total):
    """平台預算 % ｜ 金額擇一填（12-22）：widget 建立前把另一欄換算好。以最後編輯的那種為準（plat_share_src）。"""
    ss = st.session_state
    if ss.get("plat_share_src") == "amt":
        amts = {k: _parse_amount(ss.get(_plat_amt_key(k))) for k in keys}
        tot = sum(amts.values())
        if tot > 0:
            for k in keys:
                ss[k] = int(round(amts[k] / tot * 100))
    else:
        for k in keys:
            v = ss.get(k) or 0
            ss[_plat_amt_key(k)] = f"{int(round(total * v / 100)):,}" if v and total > 0 else ""


def _plat_share(key, keys):
    """某平台的精確預算 %：金額模式照金額比例（不受整數 % 四捨五入影響），否則用 % 欄。"""
    ss = st.session_state
    if ss.get("plat_share_src") == "amt":
        tot = sum(_parse_amount(ss.get(_plat_amt_key(k))) for k in keys)
        if tot > 0:
            return _parse_amount(ss.get(_plat_amt_key(key))) / tot * 100
    return ss.get(key) or 0


def _plat_share_warn(keys, total):
    ss = st.session_state
    if ss.get("plat_share_src") == "amt" and keys:
        tot = sum(_parse_amount(ss.get(_plat_amt_key(k))) for k in keys)
        if abs(tot - total) >= 1:
            st.warning(f"各平台金額合計 {tot:,.0f}，與總預算 {total:,.0f} 不同；會依各平台金額的比例分配。")
    else:
        _warn_share_total(keys)


def _on_plat_amt_edit():
    st.session_state["plat_share_src"] = "amt"


def _plat_amt_input(share_key, container=st):
    container.text_input("或填金額", key=_plat_amt_key(share_key), placeholder="如 150000 或 15萬",
                         on_change=_on_plat_amt_edit, help="% 與金額擇一填：填金額就照金額比例分配，% 自動換算。")


def _parse_pct(raw):
    try:
        return float(str(raw or "").strip() or 0)
    except ValueError:
        return 0.0


def _on_region_edit(prefix, region, kind, regions, base):
    """自訂區域比例：填了某區的 % 或金額 → 其他區自動補剩下的（宜歆 8-2 後續）。
    手填過的區依序記在 {prefix}region_manual，最多保留「區數−1」個（滿了丟最早填的）；沒手填的區均分差額。"""
    ss = st.session_state
    ss[f"{prefix}region_src"] = kind
    order = [r for r in ss.get(f"{prefix}region_manual", []) if r in regions and r != region] + [region]
    order = order[-(len(regions) - 1):] if len(regions) > 1 else order
    ss[f"{prefix}region_manual"] = order
    auto = [r for r in regions if r not in order]
    if not auto or (kind == "amt" and base <= 0):
        return
    key = (lambda r: f"{prefix}region_amt_{r}") if kind == "amt" else (lambda r: f"{prefix}region_{r}")
    parse = _parse_amount if kind == "amt" else _parse_pct
    rest = max(0.0, (base if kind == "amt" else 100.0) - sum(parse(ss.get(key(r))) for r in order))
    if kind == "amt":
        each = int(rest // len(auto))
        vals = [each] * (len(auto) - 1) + [int(round(rest)) - each * (len(auto) - 1)]   # 尾差給最後一區
        for r, v in zip(auto, vals):
            ss[key(r)] = f"{v:,}"
    else:
        each = round(rest / len(auto), 1)
        vals = [each] * (len(auto) - 1) + [round(rest - each * (len(auto) - 1), 1)]
        for r, v in zip(auto, vals):
            ss[key(r)] = f"{v:.1f}"


def _rebalance_shares(keys, changed, manual_key):
    """預算 % 連動（第二階段 A1）：計算見 share_rebalance.rebalance_shares，這裡只讀寫 session。"""
    ss = st.session_state
    vals, ss[manual_key] = rebalance_shares({k: ss.get(k) for k in keys}, changed, ss.get(manual_key, []))
    for k, v in vals.items():
        ss[k] = v


def _bolin_net_terms_inputs():
    """鉑霖格式：退傭％、現折％（主管 11/26 Q2）。預設帶 Ragic 客戶的退佣／現折，換客戶時重帶；回傳 (退傭, 現折)。"""
    ss = st.session_state
    cust = ss.get("ragic_customer") or {}
    ck = str(cust.get("編號") or "")
    # 第一次、或換了客戶才重帶；讀回存檔（有值但沒有標記）時保留存檔的值
    if "bolin_rebate_pct" not in ss or (ss.get("_bolin_terms_cust") is not None and ss["_bolin_terms_cust"] != ck):
        ss["bolin_rebate_pct"] = pct_value(cust.get("退佣"))
        ss["bolin_cash_pct"] = pct_value(cust.get("現折"))
    ss["bolin_rebate_pct"] = float(ss["bolin_rebate_pct"] or 0)
    ss["bolin_cash_pct"] = float(ss.get("bolin_cash_pct") or 0)
    ss["_bolin_terms_cust"] = ck
    with st.expander("💰 鉑霖實收價（已計退傭＋現折）", expanded=bool(ss["bolin_rebate_pct"] or ss["bolin_cash_pct"])):
        b1, b2 = st.columns(2)
        b1.number_input("退傭 %", 0.0, 100.0, step=1.0, key="bolin_rebate_pct")
        b2.number_input("現折 %", 0.0, 100.0, step=0.5, key="bolin_cash_pct")
        reb, disc = ss["bolin_rebate_pct"], ss["bolin_cash_pct"]
        if reb or disc:
            st.caption(f"CUE 費用區 Grand Total 下會多一列黃底「實收價(含稅) 已計{net_terms_label(reb, disc)}」"
                       + ("；備註第 6 點加註現金折扣。" if disc else "。"))
        else:
            st.caption("兩者都是 0 時不顯示實收價列。預設帶 Ragic 客戶的退佣／現折。")
    return (reb, disc)


def _current_gift(pct):
    """第二階段 2-5：這次存檔的加贈申請（主管設定＝直接核准；業務同 % 沿用上一版核准結果）。"""
    ss = st.session_state
    rec = ss.get(ragic_ui.SS_RECORD) or {}
    prev = rec.get("snap") if rec.get("mode") == "一般CUE" else None
    u = ragic_ui.current_user() or {}
    return build_gift(pct, ss.get("gift_reason", ""), u.get("name", ""),
                      by_supervisor=bool(ss.get("is_supervisor")), prev_snap=prev)


def _save_plan(rows, ndays, net_price, start, end):
    ss = st.session_state
    name = (ss.get("plan_name") or "").strip() or next_name(ss.get("cue_plans", []))
    ss["cue_plans"] = add_plan(ss.get("cue_plans", []), make_plan(name, rows, ndays, net_price, start, end))
    ss["plan_name"] = next_name(ss["cue_plans"])


def _render_benefit_panel(rows, ndays, net_price, start, end, grand_total=None, client="", product=""):
    """第二階段 2-2：媒體效益說明（主管 LINE：產出媒體效益分析／效益說明話術）；
    2-3 存成方案、兩版效益比較；2-4 一頁式報價頁（主管 Q4）。"""
    s = benefit_summary(rows, ndays, net_price, start, end)
    t = s["total"]
    if not t["impressions"]:
        return
    with st.expander("📣 媒體效益說明（可複製給客戶）", expanded=False):
        c = st.columns(4)
        c[0].metric("總曝光次數", f"{t['impressions']:,}")
        c[1].metric("店舖人流（人次）", f"{t['traffic'] / 10000:,.0f} 萬" if t["traffic"] >= 100000 else f"{t['traffic']:,}",
                    help=f"{t['traffic']:,} 人次")
        c[2].metric("每千次曝光成本", f"${t['cpm']:,.0f}" if t["cpm"] else "—")
        c[3].metric("總檔次（含加贈）", f"{t['spots']:,}", f"加贈 {t['gift_spots']:,} 檔" if t["gift_spots"] else None)
        st.dataframe([{"平台": p["name"], "店／面數": f"{p['stores']:,} {p['unit']}", "檔次": p["spots"],
                       "其中加贈": p["gift_spots"], "曝光": p["impressions"], "加贈帶來曝光": p["gift_impressions"],
                       "店舖人流": p["traffic"]} for p in s["platforms"]], hide_index=True, use_container_width=True)
        st.caption("說明文字（右上角可一鍵複製）：")
        st.code("\n".join(s["text"]), language=None)

        st.markdown("**📄 一頁式報價頁**（貼提案用，不是合約）")
        try:
            _q = build_quote_pdf(rows, ndays, net_price, grand_total or net_price, start, end, client=client, product=product)
            st.download_button("⬇️ 下載報價頁 PDF", _q, file_name=f"{client or '客戶'} 報價頁.pdf", mime="application/pdf",
                               key="quote_pdf_dl")
        except Exception as e:  # noqa: BLE001
            st.caption(f"報價頁產生失敗：{e}")

        st.markdown("**⚖️ 方案比較**（同一客戶想比較兩、三種排法時：每排好一種就存一次）")
        ss = st.session_state
        plans = ss.get("cue_plans", [])
        ss.setdefault("plan_name", next_name(plans))
        pc1, pc2, pc3 = st.columns([2, 1, 1])
        pc1.text_input("方案名稱", key="plan_name", label_visibility="collapsed")
        pc2.button("➕ 存成方案", key="plan_save", on_click=_save_plan, args=(rows, ndays, net_price, start, end),
                   help=f"最多 {MAX_PLANS} 個，只存在這次開啟的畫面，重新整理會清空。")
        if plans and pc3.button("清空方案", key="plan_clear"):
            ss["cue_plans"] = []
            ss["plan_name"] = next_name([])
            st.rerun()
        if plans:
            st.caption("已存：" + "、".join(p["name"] for p in plans))
        if len(plans) >= 2:
            st.dataframe(compare_rows(plans), hide_index=True, use_container_width=True)
            for n in best_notes(plans):
                st.markdown(f"- {n}")
            try:
                st.download_button("⬇️ 下載方案總覽 PDF", build_compare_pdf(plans, client=client),
                                   file_name=f"{client or '客戶'} 方案總覽.pdf", mime="application/pdf", key="plan_pdf_dl")
            except Exception as e:  # noqa: BLE001
                st.caption(f"方案總覽產生失敗：{e}")


def _warn_share_total(keys, label="預算"):
    total = sum(int(st.session_state.get(k) or 0) for k in keys)
    if keys and total != 100:
        st.warning(f"{label}佔比目前合計 {total}%，需為 100%，請調整。")


def _region_share_inputs(prefix, regions, base):
    """自訂區域比例：每區「%」與「金額」擇一填，另一欄自動換算（宜歆 8-2；base＝該平台預算）。
    以最後編輯的那一種為準（{prefix}region_src＝pct／amt），回傳 {區域: %}（金額為準時用精確比例，不受 % 顯示四捨五入影響）。"""
    ss = st.session_state
    src_key = f"{prefix}region_src"
    pk = lambda r: f"{prefix}region_{r}"
    ak = lambda r: f"{prefix}region_amt_{r}"
    use_amt = ss.get(src_key) == "amt" and base > 0
    # widget 建立前同步另一欄
    for r in regions:
        if use_amt:
            a = _parse_amount(ss.get(ak(r)))
            ss[pk(r)] = f"{a / base * 100:.1f}" if a else ""
        else:
            v = _parse_pct(ss.get(pk(r)))
            ss[ak(r)] = f"{int(round(base * v / 100)):,}" if v and base > 0 else ""
    for r in regions:
        c1, c2 = st.columns(2)
        c1.text_input(f"{r} %", key=pk(r), on_change=_on_region_edit, args=(prefix, r, "pct", regions, base))
        c2.text_input(f"{r} 金額", key=ak(r), placeholder="如 150000 或 15萬",
                      on_change=_on_region_edit, args=(prefix, r, "amt", regions, base))
    if use_amt:
        amts = {r: _parse_amount(ss.get(ak(r))) for r in regions}
        total = sum(amts.values())
        if total and abs(total - base) >= 1:
            st.warning(f"各區金額合計 {total:,.0f}，與此平台預算 {base:,.0f} 不同；會依各區金額的比例分配。")
        # 依金額比例換成合計 100%（全省計價不會自動正規化）
        return {r: a / total * 100 for r, a in amts.items()} if total else {r: 0.0 for r in regions}
    st.caption(f"此平台預算 {base:,.0f}；% 與金額擇一填，另一欄自動換算。")
    return {r: _parse_pct(ss.get(pk(r))) for r in regions}


def _round_half_up(value):
    return int(Decimal(str(value)).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def _get_cue_segment_rem(i, seg_end, def_sign):
    """取得一般 CUE 第 i 波段的備註 list（從 session_state 讀取）。"""
    seg_data = st.session_state.get("cue_seg_remarks", {}).get(i, {})
    _sig = seg_data.get("sign_deadline", def_sign)
    _bill = seg_data.get("billing_month") or _rd.billing_month(seg_end)
    _pay = seg_data.get("payment_date") or _rd.payment_date(seg_end)
    if isinstance(_sig, datetime):
        _sig = _sig.date() if hasattr(_sig, "date") else _sig
    if isinstance(_pay, datetime):
        _pay = _pay.date() if hasattr(_pay, "date") else _pay
    if seg_data.get("live_update_remarks", True):
        return get_remarks_text(_sig, _bill, _pay)
    raw = (st.session_state.get(f"cue_seg_remarks_{i}", "") or "").strip().split("\n")
    rem = [line.strip() for line in raw if line.strip()]
    return rem if rem else get_remarks_text(_sig, _bill, _pay)

# =============================================================================
# 導入所有模組
# =============================================================================
from config import (
    GSHEET_SHARE_URL,
    DEFAULT_RAGIC_URL,
    DEFAULT_RAGIC_KEY,
    RAGIC_FIELD_SERIAL,
    RAGIC_MAP,
    REGIONS_ORDER,
    DURATIONS,
    SUPERVISOR_PASSWORD,
    AGENCY_PASSWORD
)
from share_rebalance import rebalance_shares
from rebate_rules import project_negotiation_platforms
from net_terms import pct_value, net_terms_label, apply_cash_discount
import remark_defaults as _rd   # 請款月份／付款兌現日預設（12-21）
from pitch import upsell_hints, benefit_summary
from plan_compare import make_plan, add_plan, next_name, compare_rows, best_notes, MAX_PLANS
from quote_page import build_quote_pdf, build_compare_pdf
from gift_review import build_gift, pending_remark
from utils import (
    safe_filename,
    build_cue_filename,
    get_remarks_text,
    format_campaign_details,
    build_ragic_details_full,
    build_platform_detail_text,
    build_platform_text,
    expand_schedule_to_calendar,
    apply_region_periods,
)
from data_loader import load_config_from_cloud
from calculator import calculate_plan_data, render_logic_panel
from rebate import compute_rebate_rows, merge_rebate_into_rows, get_rebate_summary_text, compute_bonus_rebate_rows, compute_bonus_rebate_rows_from_allocation, get_rebate_qualified_platforms, get_rebate_qualification_detail, get_row_groups, compute_custom_bonus_rows
from html_generator import generate_html_preview
from excel_renderer import generate_excel_from_scratch
from pdf_converter import xlsx_bytes_to_pdf_bytes
from annual_quarter_cue import build_wave_rows, distribute_by_wave_days, round_to_even, wave_net_total, apply_wave_price_override, AGENCY_MEDIA, agency_combo_ok, build_wave_agency_model
from agency_ui import render_agency_cue, render_annual_agency_waves
from simple_cue import render_simple_cue
import ragic_ui
import cue_admin
import fake_ragic   # 測試站的假 Ragic（Secrets RAGIC_FAKE，正式站不啟用）
from bonus_adjust import render_bonus_ui, apply_bonus, bonus_keys, agency_groups, render_agency_bonus_ui, apply_agency_bonus
from fixed_projects import FIXED_PROJECTS, build_project_rows, project_days, project_seconds_text, project_total_list
from ragic_api import (
    search_ragic_records,
    restore_state_from_ragic,
    _ragic_number,
)

# =============================================================================
# 頁面設定 (Page Config)
# =============================================================================
st.set_page_config(
    layout="wide",
    page_title="Cue Sheet Pro"
)

# 字體加深：說明小字、欄位標題、側欄字預設偏淡灰，明亮底色下加深讓同事看清楚
st.markdown(
    """
    <style>
    [data-testid="stCaptionContainer"], .stCaption,
    [data-testid="stWidgetLabel"] p, [data-testid="stWidgetLabel"] label {
        color: #222222 !important;
        opacity: 1 !important;
    }
    [data-testid="stWidgetLabel"] p { font-weight: 600; }
    [data-testid="stMarkdownContainer"] p, [data-testid="stMarkdownContainer"] li {
        color: #111111;
    }
    /* 明亮活潑底色：主畫面粉紫→淡天藍漸層、側欄粉紫漸層、上方橫條透明 */
    .stApp {
        background: linear-gradient(135deg, #FFFAFE 0%, #FCF9FF 50%, #F5FBFF 100%) fixed;
    }
    [data-testid="stHeader"] { background: transparent; }
    [data-testid="stSidebar"] > div:first-child {
        background: linear-gradient(180deg, #FFF5FC 0%, #F8F3FF 100%);
    }
    /* 輸入框白底、紫框，在漸層上比較清楚 */
    [data-baseweb="input"], [data-baseweb="select"] > div, [data-baseweb="textarea"] {
        background-color: #FFFFFF !important;
        border-color: #D9C2FF !important;
    }
    /* 按鈕字維持原本顏色（主要按鈕是藍底白字） */
    button [data-testid="stMarkdownContainer"] p { color: inherit; }
    /* 12-15 Jonathan：所有可選的選項更明顯。一般單選／勾選改成有框的小標籤，選中淡紫底；
       保留圓點／勾勾讓人看得出能點。須放在 nav_group／nav_make 規則之前（同權重，後者覆蓋）。 */
    [data-testid="stRadio"] [role="radiogroup"] { gap: 8px; flex-wrap: wrap; }
    [data-testid="stRadio"] label[data-baseweb="radio"],
    [data-testid="stCheckbox"] label[data-baseweb="checkbox"] {
        padding: 5px 12px 5px 8px; margin: 0;
        border: 1.5px solid #E3D4FF; border-radius: 8px; background: #FFFFFF;
        cursor: pointer; transition: border-color .15s ease, background .15s ease;
    }
    [data-testid="stRadio"] label[data-baseweb="radio"]:hover,
    [data-testid="stCheckbox"] label[data-baseweb="checkbox"]:hover { border-color: #8B3DFF; }
    [data-testid="stRadio"] label[data-baseweb="radio"]:has(input:checked),
    [data-testid="stCheckbox"] label[data-baseweb="checkbox"]:has(input:checked) {
        background: #F3EBFF; border-color: #8B3DFF;
    }
    [data-testid="stRadio"] label[data-baseweb="radio"]:has(input:checked) p,
    [data-testid="stCheckbox"] label[data-baseweb="checkbox"]:has(input:checked) p { color: #4B1FA8 !important; font-weight: 700; }
    [data-testid="stCheckbox"] label[data-baseweb="checkbox"] { display: inline-flex; width: auto; }
    /* 欄位標題（每一步要填的東西）：深紫加粗，一眼看出「這裡要選」 */
    [data-testid="stWidgetLabel"] p { color: #3A1780 !important; font-size: 0.95rem; }
    /* 段落小標（① 這次的客戶、1. 基本資料…）：左側紫色粗線，分出步驟 */
    [data-testid="stMarkdownContainer"] h3, [data-testid="stMarkdownContainer"] h4 {
        border-left: 5px solid #8B3DFF; padding: 2px 0 2px 10px; margin-top: 0.6rem;
        background: linear-gradient(90deg, rgba(139, 61, 255, 0.08), transparent 70%); border-radius: 2px;
    }
    /* 摺疊區塊標題加粗、紫框，看得出可以點開 */
    [data-testid="stExpander"] details { border: 1.5px solid #E3D4FF !important; border-radius: 10px; background: #FFFFFF; }
    [data-testid="stExpander"] summary p { font-weight: 700; color: #3A1780; }
    /* 製作模式三大類（nav_group）：放大成膠囊按鈕，選中者紫底白字（12-15 Jonathan：要顯眼） */
    .st-key-nav_group [role="radiogroup"] { gap: 14px; flex-wrap: wrap; }
    .st-key-nav_group label[data-baseweb="radio"] {
        padding: 12px 28px; margin: 0;
        border: 2px solid #C9A8FF; border-radius: 999px;
        background: #FFFFFF; box-shadow: 0 2px 6px rgba(139, 61, 255, 0.12);
        cursor: pointer; transition: all .15s ease;
    }
    .st-key-nav_group label[data-baseweb="radio"] > div:first-child { display: none; }
    .st-key-nav_group label[data-baseweb="radio"] p {
        font-size: 1.3rem !important; font-weight: 700; color: #4B1FA8 !important; margin: 0;
    }
    .st-key-nav_group label[data-baseweb="radio"]:hover { border-color: #8B3DFF; transform: translateY(-1px); }
    .st-key-nav_group label[data-baseweb="radio"]:has(input:checked) {
        background: linear-gradient(135deg, #8B3DFF 0%, #B26BFF 100%); border-color: #8B3DFF;
        box-shadow: 0 4px 12px rgba(139, 61, 255, 0.35);
    }
    .st-key-nav_group label[data-baseweb="radio"]:has(input:checked) p { color: #FFFFFF !important; }
    /* CUE 類型（nav_make）：中型標籤，比三大類小、比一般選項大；選中淡紫底紫字 */
    .st-key-nav_make [role="radiogroup"] { gap: 10px; flex-wrap: wrap; }
    .st-key-nav_make label[data-baseweb="radio"] {
        padding: 6px 18px; margin: 0;
        border: 1.5px solid #DCC8FF; border-radius: 10px; background: #FFFFFF;
        cursor: pointer; transition: all .15s ease;
    }
    .st-key-nav_make label[data-baseweb="radio"] > div:first-child { display: none; }
    .st-key-nav_make label[data-baseweb="radio"] p {
        font-size: 1.05rem !important; font-weight: 600; color: #5B3A99 !important; margin: 0;
    }
    .st-key-nav_make label[data-baseweb="radio"]:hover { border-color: #8B3DFF; }
    .st-key-nav_make label[data-baseweb="radio"]:has(input:checked) {
        background: #EFE4FF; border-color: #8B3DFF;
    }
    .st-key-nav_make label[data-baseweb="radio"]:has(input:checked) p { color: #4B1FA8 !important; font-weight: 700; }
    </style>
    """,
    unsafe_allow_html=True,
)

# =============================================================================
# Session State 初始化 (State Initialization)
# =============================================================================
DEFAULT_STATES = {
    "is_supervisor": False,      # 主管權限開關（開啟後可修改專案優惠價／覆寫成交價）
    "allow_sales_excel_download": True,  # 主管可控制一般業務是否可下載 Excel
    "allow_sales_pdf_download": True,    # 主管可控制一般業務是否可下載 PDF
    "allow_sales_excel_download_ui": True,  # 側欄 UI 狀態（避免 widget 狀態覆蓋實際設定）
    "allow_sales_pdf_download_ui": True,    # 側欄 UI 狀態（避免 widget 狀態覆蓋實際設定）
    "rad_share": 100,            # 廣播預算佔比
    "fv_share": 0,               # 新鮮視預算佔比
    "cf_share": 0,               # 家樂福預算佔比
    "cb_rad": True,              # 啟用廣播
    "cb_fv": False,              # 啟用新鮮視
    "cb_cf": False,              # 啟用家樂福
    "cb_hv": False,              # 啟用全民健康視（12-15，同一張 CUE；health_mix.py）
    "cb_cart": False,            # 萬家福手推車（12-22，cart_media.py）
    "cart_n": 1,
    "cart_months": 2,
    "cart_gift_months": 3,       # 滿 75 萬贈 600 台（12-23，cart_gift.py）
    "cart_gift_n": 6,
    "hv_share": 0,               # 健康視預算佔比
    "hv_sec": 15,
    "hv_days": "週一至週五",
    "ragic_url": DEFAULT_RAGIC_URL,
    "ragic_key": DEFAULT_RAGIC_KEY,
    "ragic_confirm_state": False, # 上傳確認視窗狀態
    # --- UI Widget Keys 的預設值 (避免 set_state 與 widget 初始化衝突) ---
    "rad_nat": True,
    "rad_reg": REGIONS_ORDER,
    "rad_sec": [20],
    "fv_nat": False,
    "fv_reg": ["北區"],
    "fv_sec": [10],
    "cf_sec": [20],
    # 自訂區域比例 (僅 全家廣播/新鮮視 使用；全省時 6 區加總 100%，區域時選中的區加總 100%)
    "rad_use_region_share": False,
    "fv_use_region_share": False,
    "apply_rebate": False,
    "bonus_rebate_pct": 0,
    "is_barter_contract": False,
    "cue_mode": "簡易模式",
}

# 一般CUE「3. 媒體投放設定」中預設值來自 DEFAULT_STATES 的元件 key（見畫元件前的同步）
_GENERAL_MEDIA_WIDGET_KEYS = ("cb_rad", "cb_fv", "cb_cf", "rad_nat", "rad_reg", "rad_sec", "rad_share",
                              "fv_nat", "fv_reg", "fv_sec", "fv_share", "cf_sec", "cf_share",
                              "rad_use_region_share", "fv_use_region_share", "cb_hv", "hv_sec", "hv_share", "hv_days",
                              "rad_amt", "fv_amt", "cf_amt", "hv_amt", "cb_cart", "cart_n", "cart_months", "cart_gift",
                              "cart_gift_months", "cart_gift_n")


def _init_session_state():
    """在 main() 內呼叫，避免 import 時 st.session_state 未就緒導致 KeyError。"""
    try:
        for key, default_val in DEFAULT_STATES.items():
            st.session_state.setdefault(key, default_val)
    except KeyError:
        pass


def _get_ragic_extra_state(row_groups):
    """
    從 session_state 彙整「投放參數詳情」擴充欄位（交換/回饋/分波段/備註/業務加贈等），
    供寫入 Ragic details 後可 100% 還原。
    """
    ss = st.session_state
    state = {}
    # 基本與分段
    for k in ("is_barter_contract", "cue_mode", "temp_format_type", "use_date_segments", "apply_rebate",
              "apply_nat_rad_rebate", "rebate_nat_destination", "apply_nat_cf_rebate",
              "apply_region_rad_rebate", "rebate_region_destination",
              "bonus_rebate_pct", "cue_live_update_remarks", "rad_use_region_share", "fv_use_region_share",
              "rad_region_src", "fv_region_src", "plat_share_src", "rad_amt", "fv_amt", "cf_amt", "hv_amt"):
        if k in ss:
            state[k] = ss[k]
    if ss.get("use_date_segments") and "date_segments" in ss and ss["date_segments"]:
        state["date_segments"] = [[str(s), str(e)] for s, e in ss["date_segments"]]
    # 回饋／主管加贈：bonus 相關鍵（動態鍵如 bonus_rs_20 用 session_state 掃描）
    for k, v in list(ss.items()):
        if isinstance(k, str) and k.startswith("bonus_") and k not in state:
            if isinstance(v, (bool, int, float, str)) or (isinstance(v, list) and all(isinstance(x, str) for x in v)):
                state[k] = v
    # 萬家福手推車（12-22）
    for k, v in list(ss.items()):
        if isinstance(k, str) and (k == "cb_cart" or k.startswith("cart_")) and isinstance(v, (bool, int, float, str)):
            state[k] = v
    # 備註
    for k in ("cue_sign_deadline", "cue_billing_month", "cue_payment_date", "cue_remarks_text"):
        if k in ss and ss[k] is not None:
            state[k] = ss[k]
    # 各波段備註
    if "cue_seg_remarks" in ss and ss["cue_seg_remarks"]:
        state["cue_seg_remarks"] = {}
        for i, data in ss["cue_seg_remarks"].items():
            state["cue_seg_remarks"][str(i)] = {kk: (vv.isoformat() if hasattr(vv, "isoformat") and not isinstance(vv, type) else vv) for kk, vv in data.items()}
    # 區域比例
    if "_rad_region_list" in ss and ss["_rad_region_list"]:
        state["_rad_region_list"] = list(ss["_rad_region_list"])
        for r in ss["_rad_region_list"]:
            for key in (f"rad_region_{r}", f"rad_region_amt_{r}"):
                if key in ss:
                    state[key] = ss[key]
    if "_fv_region_list" in ss and ss["_fv_region_list"]:
        state["_fv_region_list"] = list(ss["_fv_region_list"])
        for r in ss["_fv_region_list"]:
            for key in (f"fv_region_{r}", f"fv_region_amt_{r}"):
                if key in ss:
                    state[key] = ss[key]
    # 各平台不同走期（開關＋各平台起訖日）
    if ss.get("plat_period_on"):
        state["plat_period_on"] = True
        for k, v in list(ss.items()):
            if isinstance(k, str) and k.startswith(("plat_period_s_", "plat_period_e_")):
                state[k] = v
    # 各區不同走期（開關＋各區起訖日）
    for pre in ("rad_", "fv_"):
        if ss.get(f"{pre}use_region_period"):
            state[f"{pre}use_region_period"] = True
            for k, v in list(ss.items()):
                if isinstance(k, str) and (k.startswith(f"{pre}period_s_") or k.startswith(f"{pre}period_e_")):
                    state[k] = v
    # 業務加贈：依 row_groups 的 skey 從 session_state 讀取
    if row_groups:
        custom = []
        for g in row_groups:
            media, sec, region_key = g["key"]
            skey = f"cb_{media}_{sec}_{region_key}".replace(" ", "_")
            if ss.get(f"cb_en_{skey}") and (ss.get(f"cb_spots_{skey}") or 0) > 0:
                custom.append({
                    "key": [media, str(sec), region_key],
                    "enabled": True,
                    "spots_per_day": ss.get(f"cb_spots_{skey}", 0),
                    "date_start": ss.get(f"cb_start_{skey}"),
                    "date_end": ss.get(f"cb_end_{skey}"),
                })
        if custom:
            state["custom_bonus"] = custom
    return state


# 各製作模式「客戶名稱／統編／產品」輸入欄的 session key（Ragic 客戶帶入用）
# 一般CUE 欄位無 key，以 temp_* 當預設值（同「載入舊排程」機制）
_CUSTOMER_TARGETS = {
    "簡易模式": {"client": "simple_client", "tax": "simple_tax", "product": "simple_product"},
    "一般CUE": {"client": "temp_client_name", "tax": "temp_tax_id", "product": "temp_product_name"},
    "年約季約細CUE": {"client": "aq_client", "tax": "aq_tax", "product": "aq_product"},
    "專案CUE": {"client": "fp_client", "tax": "fp_tax", "product": "fp_product"},
    # 代理商：一鍵模板沿用簡易模式欄位、自訂用 ag_*（無統編欄）
    "代理商CUE": {"client": "ag_client", "product": "ag_product"},
}


def _customer_bar(cue_mode):
    """① 這次的客戶：先選既有／新客戶／先做 CUE（客戶之後再帶入）才顯示表單（宜歆 #7-1）；回傳 True＝可顯示表單。"""
    targets = dict(_CUSTOMER_TARGETS.get(cue_mode, {}))
    if cue_mode == "代理商CUE" and str(st.session_state.get("agency_sub_mode", "一鍵")).startswith("一鍵"):
        targets = dict(_CUSTOMER_TARGETS["簡易模式"])
    return ragic_ui.customer_gate(targets, key_prefix="cust")


def _agency_unlock_gate(key_prefix="agency"):
    """代理商格式需密碼（本次登入解鎖一次即可，已登入主管免輸入）；已解鎖回傳 True。"""
    if st.session_state.get("is_supervisor") or st.session_state.get("agency_unlocked"):
        return True
    st.info("🔒 代理商格式需輸入密碼才能使用")
    _apwd = st.text_input("代理商CUE 密碼", type="password", key=f"{key_prefix}_pwd_input")
    if st.button("解鎖", key=f"{key_prefix}_unlock_btn"):
        if _apwd == AGENCY_PASSWORD:
            st.session_state.agency_unlocked = True
            st.rerun()
        else:
            st.error("密碼錯誤")
    return False


AQ_AGENCY_FORMATS = ["2008傳媒", "凱絡"]


def _aq_media(m):
    """畫面顯示用：家樂福已改名萬家福．樂家康（combo 的 media 仍存「家樂福」，回饋／Ragic 靠它比對）。"""
    return "萬家福．樂家康" if m == "家樂福" else m


def _render_annual_quarter_cue(store_counts_num, pricing_db, sec_factors, regions_order, fmt_options, fmt_idx, sales_map):
    """年約／季約細 CUE：以已知檔次與實收分配至各波段，每波段獨立 Excel/PDF。每個廣告組合可個別設定每波檔次與實收；若不知道各波分配則填該組合總檔次／總實收後按「依天數均分」。"""
    st.caption("以已知**執行區域、平台、秒數**設定各波段檔次與實收；若不知各波分配，可填該**廣告組合**的總檔次／總實收後按「依波段天數均分」。")
    if "aq_combos" not in st.session_state:
        st.session_state.aq_combos = []
    if "aq_waves" not in st.session_state:
        st.session_state.aq_waves = []

    combos = st.session_state.aq_combos
    n_combos = len(combos)

    def _ensure_wave_combo_arrays():
        """確保每波都有 combo_spots / combo_net 且長度等於目前組合數。"""
        for w in st.session_state.aq_waves:
            if "combo_spots" not in w:
                w["combo_spots"] = [w.get("spots", 0)] if "spots" in w else []
                w["combo_net"] = [w.get("net", 0)] if "net" in w else []
            while len(w["combo_spots"]) < n_combos:
                w["combo_spots"].append(0)
                w["combo_net"].append(0)
            if len(w["combo_spots"]) > n_combos:
                w["combo_spots"] = w["combo_spots"][:n_combos]
                w["combo_net"] = w["combo_net"][:n_combos]

    loaded_fmt = st.session_state.get("temp_format_type", "東吳")
    if st.session_state.get("aq_format") not in list(fmt_options) + AQ_AGENCY_FORMATS:
        st.session_state.pop("aq_format", None)   # 舊存檔選過已移除的格式（如元朗）→ 回預設，免得選項不在清單內出錯
    try:
        fmt_idx_cur = fmt_options.index(loaded_fmt)
    except Exception:
        fmt_idx_cur = 0
    format_type = st.radio("選擇格式", list(fmt_options) + AQ_AGENCY_FORMATS, index=fmt_idx_cur, key="aq_format",
                           horizontal=True, format_func=lambda f: "2008" if f == "2008傳媒" else f,
                           help="2008／凱絡：每波產出代理商格式 CUE（限全家企頻、萬家福．樂家康，全省；需代理商密碼）。")
    is_agency_fmt = format_type in AQ_AGENCY_FORMATS
    if is_agency_fmt and not _agency_unlock_gate("aq_agency"):
        return
    sales_options = list(sales_map.keys()) if sales_map else []
    def_client = st.session_state.get("temp_client_name", "萬國通路")
    def_tax = st.session_state.get("temp_tax_id", "")
    def_prod = st.session_state.get("temp_product_name", "統一布丁")
    # 預設值只在第一次寫入 session（之後由 Ragic 帶入或使用者輸入覆寫，不再傳 value 以免衝突警告）
    for _k, _v in (("aq_client", def_client), ("aq_tax", def_tax), ("aq_product", def_prod)):
        st.session_state.setdefault(_k, _v)
    client_name = st.text_input("客戶名稱", key="aq_client")
    import invoice_ui
    client_tax_id = invoice_ui.beside("統一編號", key="aq_tax")
    product_name = st.text_input("產品名稱", key="aq_product")
    if sales_options and "aq_sales" not in st.session_state:
        st.session_state["aq_sales"] = sales_options[ragic_ui.default_sales_index(sales_options) or 0]   # 預設登入者
    sales_person = st.selectbox("業務名稱", options=sales_options, key="aq_sales") if sales_options else ""

    st.markdown("---")
    st.markdown("#### 廣告組合（平台、區域、秒數）")
    col_list, col_add = st.columns([1, 1])
    with col_add:
        media_aq = st.selectbox("平台", list(AGENCY_MEDIA) if is_agency_fmt else ["全家廣播", "新鮮視", "家樂福"],
                                format_func=lambda m: "萬家福．樂家康" if m == "家樂福" else m,
                                key="aq_add_media")
        if media_aq == "家樂福" or is_agency_fmt:
            region_aq = "全省"
        else:
            region_aq = st.selectbox("區域", ["全省"] + list(regions_order), key="aq_add_region")
        sec_aq = st.selectbox("秒數", DURATIONS, key="aq_add_sec")
        if st.button("➕ 加入組合"):
            st.session_state.aq_combos.append({"media": media_aq, "region": region_aq, "seconds": int(sec_aq)})
            for w in st.session_state.aq_waves:
                if "combo_spots" not in w:
                    w["combo_spots"] = [w.get("spots", 0)] if "spots" in w else []
                    w["combo_net"] = [w.get("net", 0)] if "net" in w else []
                w["combo_spots"].append(0)
                w["combo_net"].append(0)
            st.rerun()
    with col_list:
        if not st.session_state.aq_combos:
            st.info("請在右側選擇平台、區域、秒數後按「加入組合」。")
        else:
            for i, c in enumerate(st.session_state.aq_combos):
                st.text(f"【{_aq_media(c['media'])}】{c['region']} {c['seconds']}秒")
                if st.button("刪除", key=f"aq_del_{i}"):
                    st.session_state.aq_combos.pop(i)
                    for w in st.session_state.aq_waves:
                        if "combo_spots" in w and len(w["combo_spots"]) > i:
                            w["combo_spots"].pop(i)
                        if "combo_net" in w and len(w["combo_net"]) > i:
                            w["combo_net"].pop(i)
                    st.rerun()

    _ensure_wave_combo_arrays()
    if is_agency_fmt:
        _bad = [f"【{_aq_media(c['media'])}】{c['region']} {c['seconds']}秒" for c in combos if not agency_combo_ok(c)]
        if _bad:
            st.warning("代理商格式只支援全家廣播（全省）與萬家福．樂家康，以下組合不會出現在 CUE 上：" + "、".join(_bad))

    st.markdown("#### 波段設定（只設定每波起訖日）")
    import default_dates as _ddw   # 12-23：預設開始日＝今天＋7 天
    if st.button("➕ 新增一波段", key="aq_add_wave"):
        st.session_state.aq_waves.append({
            "start": _ddw.start(), "end": _ddw.end(_ddw.start()),
            "combo_spots": [0] * n_combos, "combo_net": [0] * n_combos
        })
        st.rerun()
    waves = st.session_state.aq_waves
    if waves:
        st.caption("可為每個波段設定「波段最終價格覆寫」：輸入後該波 CUE 表之總實收將以此金額為準（不需主管登入）。")
        for i in range(len(waves)):
            w = st.session_state.aq_waves[i]
            c1, c2, c3, c4, c5 = st.columns([1, 2, 2, 2, 1])
            with c1:
                st.caption(f"波段 {i+1}")
            with c2:
                s = st.date_input("開始日", w.get("start", _ddw.start()), key=f"aq_w_start_{i}", label_visibility="collapsed")
            with c3:
                end_default = w.get("end", _ddw.end(s))
                if end_default < s:
                    end_default = s
                e = st.date_input("結束日", end_default, min_value=s, key=f"aq_w_end_{i}", label_visibility="collapsed")
            with c4:
                ov = w.get("price_override")
                ov_val = int(ov) if ov is not None and ov != "" else None
                price_override = st.number_input(
                    "波段最終價格覆寫 (0=不覆寫)",
                    min_value=0,
                    value=ov_val if ov_val is not None else 0,
                    step=1000,
                    key=f"aq_w_price_override_{i}",
                    help="輸入後此波 CUE 表總實收將以此金額為準，各列依比例縮放"
                )
                st.session_state.aq_waves[i]["price_override"] = price_override if price_override and price_override > 0 else None
            with c5:
                if st.button("刪除此波", key=f"aq_w_del_{i}"):
                    st.session_state.aq_waves.pop(i)
                    st.rerun()
            st.session_state.aq_waves[i]["start"] = s
            st.session_state.aq_waves[i]["end"] = e
    else:
        st.info("請先「新增一波段」，再於下方表格填寫各波檔次與實收。")

    st.markdown("#### 檔次與實收（廣告組合 × 波段：一表輸入）")
    if n_combos > 0 and waves:
        # 總計列：用於依天數均分
        st.caption("若不知各波分配，請填下列總檔次／總實收後按「依波段天數均分」。")
        tot_cols = []
        for j in range(n_combos):
            tot_cols.extend([f"aq_ct_spots_{j}", f"aq_ct_net_{j}"])
        n_tot_cols = len(tot_cols)
        row_tot = st.columns([2] + [1] * n_tot_cols + [1])
        with row_tot[0]:
            st.markdown("**總計（均分用）**")
        for j in range(n_combos):
            c = combos[j]
            lbl = f"【{_aq_media(c['media'])}】{c['region']} {c['seconds']}秒"
            with row_tot[1 + j*2]:
                st.number_input(lbl + " 總檔次", min_value=0, value=st.session_state.get(f"aq_ct_spots_{j}", 0), key=f"aq_ct_spots_{j}", label_visibility="collapsed")
            with row_tot[2 + j*2]:
                st.number_input(lbl + " 總實收", min_value=0, value=st.session_state.get(f"aq_ct_net_{j}", 0), key=f"aq_ct_net_{j}", label_visibility="collapsed")
        with row_tot[-1]:
            if st.button("🔄 依波段天數均分", key="aq_btn_distribute"):
                if not st.session_state.aq_waves:
                    st.warning("請先「新增一波段」再使用均分。")
                else:
                    _ensure_wave_combo_arrays()
                    wave_tuples = [(w["start"], w["end"]) for w in st.session_state.aq_waves]
                    for j in range(n_combos):
                        tot_sp = int(st.session_state.get(f"aq_ct_spots_{j}", 0) or 0)
                        tot_nt = int(st.session_state.get(f"aq_ct_net_{j}", 0) or 0)
                        distributed = distribute_by_wave_days(tot_sp, tot_nt, wave_tuples)
                        for i, (sp, nt) in enumerate(distributed):
                            if i < len(st.session_state.aq_waves) and j < len(st.session_state.aq_waves[i]["combo_spots"]):
                                st.session_state.aq_waves[i]["combo_spots"][j] = sp
                                st.session_state.aq_waves[i]["combo_net"][j] = nt
                                st.session_state[f"aq_tbl_spots_{i}_{j}"] = sp
                                st.session_state[f"aq_tbl_net_{i}_{j}"] = nt
                    st.success("已依波段天數均分至各波。")
                    st.rerun()

        # 表頭
        h_cols = st.columns([2, 1, 1] + [1, 1] * n_combos + [1])
        with h_cols[0]:
            st.markdown("**波段**")
        with h_cols[1]:
            st.markdown("**開始日**")
        with h_cols[2]:
            st.markdown("**結束日**")
        for j in range(n_combos):
            c = combos[j]
            short = f"{_aq_media(c['media'])}{c['region']}{c['seconds']}s"
            with h_cols[3 + j*2]:
                st.markdown(f"**{short} 檔次**")
            with h_cols[4 + j*2]:
                st.markdown(f"**{short} 實收**")
        with h_cols[-1]:
            st.markdown("**操作**")

        # 資料行：每波一行，每格一個 number_input 放在對應 column
        for i in range(len(st.session_state.aq_waves)):
            w = st.session_state.aq_waves[i]
            cs = w.get("combo_spots", [0] * n_combos)
            cn = w.get("combo_net", [0] * n_combos)
            cols = st.columns([2, 1, 1] + [1, 1] * n_combos + [1])
            with cols[0]:
                st.caption(f"波段 {i+1}")
            with cols[1]:
                st.caption(str(w.get("start", "")))
            with cols[2]:
                st.caption(str(w.get("end", "")))
            for j in range(n_combos):
                key_sp = f"aq_tbl_spots_{i}_{j}"
                key_nt = f"aq_tbl_net_{i}_{j}"
                default_sp = int(cs[j]) if j < len(cs) else 0
                default_nt = int(cn[j]) if j < len(cn) else 0
                with cols[3 + j*2]:
                    if key_sp not in st.session_state:
                        sp = st.number_input("檔次", min_value=0, value=default_sp, key=key_sp, label_visibility="collapsed")
                    else:
                        sp = st.number_input("檔次", min_value=0, key=key_sp, label_visibility="collapsed")
                with cols[4 + j*2]:
                    if key_nt not in st.session_state:
                        nt = st.number_input("實收", min_value=0, value=default_nt, key=key_nt, label_visibility="collapsed")
                    else:
                        nt = st.number_input("實收", min_value=0, key=key_nt, label_visibility="collapsed")
                st.session_state.aq_waves[i]["combo_spots"][j] = sp
                st.session_state.aq_waves[i]["combo_net"][j] = nt
            with cols[-1]:
                if st.button("刪除", key=f"aq_tbl_del_{i}"):
                    st.session_state.aq_waves.pop(i)
                    st.rerun()
    elif n_combos > 0 and not waves:
        st.caption("請先在上方「波段設定」新增至少一波段。")

    combos = st.session_state.aq_combos
    waves = st.session_state.aq_waves
    if not combos:
        st.warning("請至少加入一組廣告組合。")
        return
    if not waves:
        return
    _ensure_wave_combo_arrays()

    if is_agency_fmt:
        _aq_out = render_annual_agency_waves(format_type, combos, waves, client_name, product_name)
        _aq_save_panel(format_type, _aq_out, client_name, client_tax_id, product_name, sales_person, sales_map)
        return

    # 各波段備註以各波自己的三個欄位為準，不再使用上方範本
    _def_sign = datetime.now() + timedelta(days=3)
    if isinstance(_def_sign, datetime):
        _def_sign = _def_sign.date()
    _def_pay = _last_day_of_next_month()

    st.markdown("---")
    st.subheader("📝 各波段備註（每個波段可分別設定）")
    st.caption("以下每個波段都有獨立的「回簽／請款月份／付款兌現日」與備註全文；付款兌現日預設為**該波段播畢後一個月**、請款月份預設播畢當月（過 25 號算下個月）。勾選「依上列日期即時更新備註」後，修改上方欄位時下方條列會即時變動；不勾選時可手動編輯或按鈕產生。")
    for i, w in enumerate(waves):
        start_d = w["start"]
        end_d = w["end"]
        # 各波預設：付款兌現日 = 波段結束日的下個月最後一天
        _def_pay_wave = _rd.payment_date(end_d)
        _rd.follow(st.session_state.aq_waves[i], "payment_date", _def_pay_wave, st.session_state, f"aq_wave_pay_{i}")
        if "sign_deadline" not in w or w.get("sign_deadline") is None:
            st.session_state.aq_waves[i]["sign_deadline"] = _def_sign
        _rd.follow(st.session_state.aq_waves[i], "billing_month", _rd.billing_month(end_d), st.session_state, f"aq_wave_bill_{i}")
        w = st.session_state.aq_waves[i]
        _sig = w.get("sign_deadline", _def_sign)
        _bill = w.get("billing_month") or _rd.billing_month(end_d)
        _pay = w.get("payment_date", _def_pay_wave)
        if isinstance(_sig, datetime):
            _sig = _sig.date() if hasattr(_sig, "date") else _def_sign
        if isinstance(_pay, datetime):
            _pay = _pay.date() if hasattr(_pay, "date") else _def_pay_wave
        _ta_val = w.get("remarks_text") or "\n".join(get_remarks_text(_sig, _bill, _pay))
        with st.expander(f"**波段 {i+1}**：{start_d} ~ {end_d} — 本波備註", expanded=(i == 0)):
            st.caption("回簽及進單期限、請款月份、付款兌現日期（請款月份預設播畢當月、過 25 號算下個月；付款兌現日預設播畢後一個月）；勾選「即時更新」後改欄位會即時更新下方條列。")
            r1, r2, r3 = st.columns(3)
            with r1:
                _sig = st.date_input("回簽及進單期限", _sig, key=f"aq_wave_sign_{i}")
            with r2:
                _bill = st.text_input("請款月份", _bill, key=f"aq_wave_bill_{i}", placeholder="例：2027年5月")
            with r3:
                _pay = st.date_input("付款兌現日期（預設本波播畢後一個月）", _pay, key=f"aq_wave_pay_{i}")
            st.session_state.aq_waves[i]["sign_deadline"] = _sig
            st.session_state.aq_waves[i]["billing_month"] = _bill
            st.session_state.aq_waves[i]["payment_date"] = _pay
            live_update = st.checkbox(
                "依上列日期即時更新備註（修改欄位時下方條列會動態改變）",
                value=st.session_state.aq_waves[i].get("live_update_remarks", True),
                key=f"aq_wave_live_rem_{i}",
            )
            st.session_state.aq_waves[i]["live_update_remarks"] = live_update
            if live_update:
                _gen_rem = "\n".join(get_remarks_text(_sig, _bill, _pay))
                st.session_state[f"aq_wave_remarks_{i}"] = _gen_rem
                st.session_state.aq_waves[i]["remarks_text"] = _gen_rem
            if not live_update and st.button("依上列日期重新產生本波備註", key=f"aq_wave_rem_btn_{i}"):
                _new_rem = "\n".join(get_remarks_text(_sig, _bill, _pay))
                st.session_state.aq_waves[i]["remarks_text"] = _new_rem
                st.session_state[f"aq_wave_remarks_{i}"] = _new_rem
                st.rerun()
            if live_update:
                _display_val = _gen_rem
            else:
                _display_val = st.session_state.get(f"aq_wave_remarks_{i}", _ta_val) or _ta_val
            st.text_area(
                "本波備註內容",
                value=_display_val,
                height=200,
                key=f"aq_wave_remarks_{i}",
                label_visibility="collapsed",
                placeholder="留空則依上列三個日期欄位自動產生。可輸入多行，每行會成為一條備註。",
                disabled=live_update,
            )
            if not live_update:
                st.session_state.aq_waves[i]["remarks_text"] = st.session_state.get(f"aq_wave_remarks_{i}", _ta_val) or ""

    st.markdown("---")
    # 檔次調整（加贈，不收費）：一份設定套用到各波（加贈日期自動限縮在各波走期內）
    _tmpl = next((r for r in (build_wave_rows(combos, w["start"], w["end"], [max(x, 2) for x in (w.get("combo_spots") or [2] * len(combos))],
                                              [0] * len(combos), pricing_db, sec_factors, store_counts_num, regions_order)
                              for w in waves) if r), [])
    _aq_bonus = render_bonus_ui(_tmpl, min(w["start"] for w in waves), max(w["end"] for w in waves),
                                regions_order, key_prefix="aq_")

    st.subheader("📥 各波段下載（每波獨立 Excel / PDF）")
    _aq_out = []   # 各波結果，供 Ragic 存檔
    for i, w in enumerate(waves):
        start_d = w["start"]
        end_d = w["end"]
        cs = w.get("combo_spots", [])
        cn = w.get("combo_net", [])
        if not cs and not cn:
            cs = [0] * len(combos)
            cn = [0] * len(combos)
        wave_spots_list = [cs[j] if j < len(cs) else 0 for j in range(len(combos))]
        wave_net_list = [cn[j] if j < len(cn) else 0 for j in range(len(combos))]
        if sum(wave_spots_list) <= 0 and sum(wave_net_list) <= 0:
            st.caption(f"波段 {i+1}：{start_d} ~ {end_d} — 請輸入各組合檔次或實收")
            continue
        rows = build_wave_rows(combos, start_d, end_d, wave_spots_list, wave_net_list, pricing_db, sec_factors, store_counts_num, regions_order)
        if not rows:
            st.caption(f"波段 {i+1}：無法產出（請檢查定價表是否有該組合）")
            continue
        total_days_wave = (end_d - start_d).days + 1
        total_list_wave = sum(r.get("rate_display", 0) for r in rows if isinstance(r.get("rate_display"), (int, float)))
        budget_wave = wave_net_total(rows)
        # 波段最終價格覆寫：若有設定則以該金額為總實收，各組合實收依比例縮放
        price_override = w.get("price_override") if isinstance(w.get("price_override"), (int, float)) and w.get("price_override") > 0 else None
        if price_override is not None and budget_wave > 0:
            budget_wave = apply_wave_price_override(rows, price_override)
        rows = apply_bonus(rows, _aq_bonus, start_d, end_d, pricing_db, sec_factors, store_counts_num, regions_order)
        # 年約/季約細 CUE：標題 Product 僅顯示「秒數種類」一次，例如「5秒」而不是重複多次
        unique_secs = sorted(list({r['seconds'] for r in rows}))
        p_str = f"{'、'.join([f'{s}秒' for s in unique_secs])} {product_name}"
        _wave_default_rem = "\n".join(get_remarks_text(
            w.get("sign_deadline", _def_sign),
            w.get("billing_month") or _rd.billing_month(w["end"]),
            w.get("payment_date") or _rd.payment_date(w["end"]),
        ))
        _wave_rem_raw = st.session_state.get(f"aq_wave_remarks_{i}") or w.get("remarks_text") or _wave_default_rem
        _wave_rem = [line.strip() for line in (_wave_rem_raw or "").strip().split("\n") if line.strip()]
        if not _wave_rem:
            _wave_rem = get_remarks_text(
                w.get("sign_deadline", _def_sign),
                w.get("billing_month") or _rd.billing_month(w["end"]),
                w.get("payment_date") or _rd.payment_date(w["end"]),
            )
        with st.expander(f"波段 {i+1} 預覽：{start_d} ~ {end_d}", expanded=False):
            html_preview = generate_html_preview(rows, total_days_wave, start_d, end_d, client_name, client_tax_id, p_str, format_type, _wave_rem, total_list_wave, budget_wave + _round_half_up(budget_wave * 0.05), budget_wave, 0)
            if isinstance(html_preview, list):
                for idx, one_html in enumerate(html_preview):
                    st.caption(f"第 {idx+1} 頁")
                    st.components.v1.html(one_html, height=400, scrolling=True)
            else:
                st.components.v1.html(html_preview, height=400, scrolling=True)
        xlsx_bytes = generate_excel_from_scratch(format_type, start_d, end_d, client_name, client_tax_id, product_name, rows, _wave_rem, budget_wave, 0, sales_person, total_list_wave)
        pdf_bytes, _, _ = xlsx_bytes_to_pdf_bytes(xlsx_bytes)
        import cue_store as _cst
        _aq_out.append({"label": f"波段{i+1}", "start": start_d, "end": end_d,
                        "payment_date": w.get("payment_date") or _rd.payment_date(w["end"]),
                        "rows": _cst.scale_net(_cst.norm_general_rows(rows), budget_wave),
                        "xlsx": (f"Cue_{safe_filename(client_name)}_波段{i+1}_{start_d}_{end_d}.xlsx", xlsx_bytes),
                        "pdf": (f"Cue_{safe_filename(client_name)}_波段{i+1}_{start_d}_{end_d}.pdf", pdf_bytes)})
        st.caption(f"波段 {i+1}：{start_d} ~ {end_d}｜下載請到下方「☁️ 存檔到 Ragic」")
    _aq_save_panel(format_type, _aq_out, client_name, client_tax_id, product_name, sales_person, sales_map)


def _aq_save_panel(format_type, waves_out, client_name, client_tax_id, product_name, sales_person, sales_map):
    """年約季約 Ragic 存檔（第 2 期）：一份年約＝一筆存檔，各波結果放快照；附件放第 1 波的 Excel／PDF。"""
    import cue_store as cs
    if not waves_out:
        return
    budget = sum(r["net"] for w in waves_out for r in w["rows"])
    snap = cs.make_snapshot(
        "年約季約細CUE",
        {"client": client_name, "tax_id": client_tax_id, "product": product_name, "format": format_type,
         "sales": (sales_map or {}).get(sales_person, sales_person), "start": min(w["start"] for w in waves_out),
         "end": max(w["end"] for w in waves_out), "budget": budget, "final": budget, "prod_cost": 0},
        [{k: w[k] for k in ("label", "start", "end", "rows", "payment_date") if k in w} for w in waves_out],
        restore={**ragic_ui.capture(["aq_combos", "aq_waves", "aq_format", "aq_client", "aq_tax", "aq_product",
                                     "aq_sales", "aq_ag_campaign", "aq_ag_uni",
                                     "aq_ag_ac", "aq_ag_ac_free"] + bonus_keys("aq_") + bonus_keys("aqag_")),
                 # 由 aq_waves 重算的表格／備註欄位，開啟時先清掉讓預設值從 aq_waves 帶入
                 "_clear_prefixes": ["aq_tbl_", "aq_w_", "aq_wave_", "aq_ct_", "aq_ag_mat_", "aq_ag_sign_",
                                     "aq_ag_rem_", "aq_ag_pay_"]},
        customer=st.session_state.get(ragic_ui.SS_CUSTOMER))
    def _files():
        """各波 Excel 合成一檔（每波一張工作表），PDF 由合併檔產生。"""
        from xlsx_merge import merge_xlsx
        merged = merge_xlsx([(w["label"], w["xlsx"][1]) for w in waves_out if w.get("xlsx")])
        pdf, _m, _e = xlsx_bytes_to_pdf_bytes(merged)
        name = (f"Cue_{safe_filename(client_name)}_年約{len(waves_out)}波_"
                f"{snap['header']['start']['__date__']}_{snap['header']['end']['__date__']}")
        return {"xlsx": (name + ".xlsx", merged), "pdf": (name + ".pdf", pdf) if pdf else None}

    def _files_all():
        d = _files()
        xl = [(f"⬇️ {w['label']} Excel", w["xlsx"][0], w["xlsx"][1],
               "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
              for w in waves_out if w.get("xlsx")]
        pdf = [(f"⬇️ {w['label']} PDF", w["pdf"][0], w["pdf"][1], "application/pdf")
               for w in waves_out if w.get("pdf") and w["pdf"][1]]
        d["extra"] = xl + pdf
        return d

    ragic_ui.render_save_panel(snap, files=_files_all, key_prefix="aq_save")


def _render_fixed_project_cue(project_name, format_type, store_counts_num, sales_map, pricing_db=None, sec_factors=None, regions_order=None):
    """一般 CUE 的固定專案：走期／秒數／檔次／實收鎖死，只填客戶資料與備註日期（spec：固定專案_中元限定.md）。"""
    p = FIXED_PROJECTS[project_name]
    ndays = project_days(p)
    budget = p["budget"]
    st.info(
        f"🔒 **固定專案，走期／秒數／檔次／金額不能修改**\n\n"
        f"走期 {p['start']:%Y/%m/%d} ~ {p['end']:%Y/%m/%d}（{ndays} 天）｜ {project_seconds_text(p)} ｜ "
        f"實收 ${budget:,}（未稅）"
    )

    c1, c2, c3, c4 = st.columns(4)
    with c1:
        st.session_state.setdefault("fp_client", st.session_state.get("temp_client_name", ""))
        st.session_state.setdefault("fp_tax", st.session_state.get("temp_tax_id", ""))
        st.session_state.setdefault("fp_product", st.session_state.get("temp_product_name", ""))
        client_name = st.text_input("客戶名稱", key="fp_client")
    with c2:
        product_name = st.text_input("產品名稱", key="fp_product")
    with c3:
        prod_cost = st.number_input("製作費 (未稅)", value=0.0, step=1000.0, key="fp_prod_cost")
    with c4:
        sales_options = list(sales_map.keys()) if sales_map else []
        if sales_options and "fp_sales" not in st.session_state:
            st.session_state["fp_sales"] = sales_options[ragic_ui.default_sales_index(sales_options) or 0]   # 預設登入者
        sales_person = st.selectbox("業務名稱", options=sales_options, key="fp_sales") if sales_options else ""
    import invoice_ui
    client_tax_id = invoice_ui.beside("統一編號", key="fp_tax")

    _def_sign = date.today() + timedelta(days=3)
    with st.expander("📝 備註欄位設定", expanded=False):
        rc1, rc2, rc3 = st.columns(3)
        sign_deadline = rc1.date_input("回簽及進單期限", _def_sign, key="fp_sign_deadline")
        billing_month = rc2.text_input("請款月份", _rd.billing_month(p["end"]), key="fp_billing_month")
        payment_date = rc3.date_input("付款兌現日期（預設播畢後一個月）", _rd.payment_date(p["end"]), key="fp_payment_date")
        rem = get_remarks_text(sign_deadline, billing_month, payment_date, project_remark=p["remark"])
        st.text("\n".join(rem))

    rows = build_project_rows(p, store_counts_num)
    total_list = project_total_list(rows)
    # 檔次調整（加贈，不收費）：加在定價合計之後，不影響專案價
    _bonus = render_bonus_ui(rows, p["start"], p["end"], regions_order or [], key_prefix="fp_")
    rows = apply_bonus(rows, _bonus, p["start"], p["end"], pricing_db or {}, sec_factors or {},
                       store_counts_num or {}, regions_order or [])
    grand_total = budget + _round_half_up(budget * 0.05)
    p_str = f"{project_seconds_text(p)} {product_name}"

    st.markdown("---")
    st.subheader("📄 CUE 表預覽")
    html_preview = generate_html_preview(rows, ndays, p["start"], p["end"], client_name, client_tax_id, p_str, format_type,
                                         rem, total_list, grand_total, budget, prod_cost, medium_label=p["medium"])
    for idx, one_html in enumerate(html_preview if isinstance(html_preview, list) else [html_preview]):
        st.components.v1.html(one_html, height=700, scrolling=True)

    xlsx_bytes = generate_excel_from_scratch(format_type, p["start"], p["end"], client_name, client_tax_id, product_name, rows,
                                             rem, budget, prod_cost, sales_person, total_list, medium_label=p["medium"])
    _nick = sales_map.get(sales_person, sales_person) if sales_person else ""
    fn = lambda ext: build_cue_filename(client_name, rows, budget, _nick, ext=ext, seg_label=p["short"])
    # 下載移到下方「☁️ 存檔到 Ragic」：存檔後才能下載（第 5 期）
    pdf_bytes, _, err = xlsx_bytes_to_pdf_bytes(xlsx_bytes)
    if not pdf_bytes:
        st.warning(f"PDF 生成失敗: {err}")
    # Ragic 存檔（第 2 期）
    import cue_store as cs
    _rows_n = cs.scale_net(cs.norm_general_rows(rows), budget)
    _snap = cs.make_snapshot(
        "專案CUE",
        {"client": client_name, "tax_id": client_tax_id, "product": product_name, "format": format_type,
         "sales": _nick, "start": p["start"], "end": p["end"], "budget": budget, "final": budget,
         "prod_cost": prod_cost, "project": project_name, "payment_date": payment_date},
        [{"label": p["short"], "start": p["start"], "end": p["end"], "rows": _rows_n}],
        restore={**ragic_ui.capture(["cue_fixed_project", "fp_client", "fp_tax", "fp_product", "fp_prod_cost",
                                     "fp_sales", "fp_sign_deadline", "fp_billing_month", "fp_payment_date"]
                                    + bonus_keys("fp_")),
                 "temp_format_type": format_type},
        customer=st.session_state.get(ragic_ui.SS_CUSTOMER))
    ragic_ui.render_save_panel(
        _snap, files={"xlsx": (fn("xlsx"), xlsx_bytes), "pdf": (fn("pdf"), pdf_bytes) if pdf_bytes else None},
        extra_fields={RAGIC_MAP["date_sign"]: str(sign_deadline), RAGIC_MAP["bill_month"]: billing_month,
                      RAGIC_MAP["date_pay"]: str(payment_date)},
        key_prefix="fp_save")


# =============================================================================
# 主程式邏輯 (Main Execution Block)
# =============================================================================
# ---- 製作模式選單（12-15 版面調整，spec docs/specs/製作模式版面.md）----
NAV_ESTIMATE, NAV_MAKE, NAV_AGENCY = "🧮 預估核算", "📝 做 CUE", "🤝 代理商CUE"
MAKE_MODES = {   # 第二排顯示名 → 內部模式值
    # 12-15「簡易模式」改名「組合快排」（內部模式值不變）
    "組合快排": "簡易模式", "一般CUE": "一般CUE", "年約季約": "年約季約細CUE",
    "專案CUE": "專案CUE", "交換專案CUE": "交換專案CUE",   # 12-16：交換合約獨立成一類，其他類型不再出現交換／元朗
    "健康視單排": "健康視CUE",   # 12-15 改名：與一般CUE 勾健康視區分
}
BARTER_MODE = "交換專案CUE"   # 畫面走一般CUE 流程、固定交換合約；存檔模式仍記「一般CUE」（header barter=True）
BARTER_FORMATS = ["元朗", "東吳", "聲活", "鉑霖"]   # 元朗＝交換合約專用抬頭（預設）
BARTER_KINDS = ["門市平台（可加健康視）", "只有全民健康視"]
MODE_DESC = {
    "預估核算": "不用登客戶：用預算算檔次、或用檔次算預算，順便看曝光與人流。",
    "簡易模式": "只選平台組合＋輸入預算，自動產各秒數版 CUE，最快。",
    "一般CUE": "自己設定平台、區域、秒數比例，可加回饋、分段、各區不同走期；健康視和其他平台一起賣，在這裡勾「全民健康視」排同一張。",
    "年約季約細CUE": "以已知檔次與實收分配到各波段，每波段獨立存檔。",
    "專案CUE": "走期／檔次／金額固定的專案（如萬家福／樂家康過年、中元限定）。",
    "交換專案CUE": "廣告交換都在這裡：有門市平台的排法同一般CUE（檔次依定價核算、不提供回饋，格式預設元朗）；只交換健康視選「只有全民健康視」。",
    "健康視CUE": "只賣全民健康視時用：健康視專用版面，可加贈列（公益贈檔）、自填曝光次數。和其他平台一起賣請用「一般CUE」勾健康視。",
    "代理商CUE": "2008傳媒／佳聖／凱絡專用格式（需密碼）。",
}
ADMIN_MODES = ("CUE 管理", "統計")


def _nav_group_of(mode):
    if mode == "預估核算":
        return NAV_ESTIMATE
    if mode == "代理商CUE":
        return NAV_AGENCY
    if mode in MAKE_MODES.values():
        return NAV_MAKE
    return None   # CUE 管理／統計（側欄）


def _on_nav_group():
    g = st.session_state.get("nav_group")
    if g == NAV_ESTIMATE:
        st.session_state["cue_mode"] = "預估核算"
    elif g == NAV_AGENCY:
        st.session_state["cue_mode"] = "代理商CUE"
    elif g == NAV_MAKE:
        st.session_state["cue_mode"] = st.session_state.get("_last_make_mode", "簡易模式")


def _on_nav_make():
    st.session_state["cue_mode"] = MAKE_MODES.get(st.session_state.get("nav_make"), "簡易模式")


def _fv_secs_input(key, label="秒數"):
    """新鮮視秒數：可從下拉選，也可直接打字新增（如 83 秒）；計價以 5 秒進位（utils.get_sec_factor）。
    回傳排序後的整數秒數清單；畫在 app.py（不依賴其他模組新函式，避免 Cloud 舊模組問題）。"""
    ss = st.session_state

    def _norm(vals):
        out = set()
        for x in vals or []:
            try:
                v = int(float(str(x).replace("秒", "").strip()))
            except ValueError:
                continue
            if 0 < v <= 600:
                out.add(v)
        return sorted(out)

    if key in ss:
        ss[key] = _norm(ss[key])
    opts = sorted(set(DURATIONS) | set(ss.get(key) or []))
    st.multiselect(label, opts, key=key, accept_new_options=True,
                   on_change=lambda: ss.__setitem__(key, _norm(ss.get(key))),
                   help="新鮮視可直接打字填秒數（如 83），按 Enter 加入；CUE 顯示原秒數，計價以 5 秒進位（83→85、86→90）。")
    ck = f"{key}_custom"   # 12-15 Jonathan：明顯的「自訂秒數」框，業務直接填（不用在下拉裡打字）
    ss.setdefault(ck, 0)

    def _add_custom():
        v = int(ss.get(ck) or 0)
        if v > 0:
            ss[key] = _norm(list(ss.get(key) or []) + [v])
        ss[ck] = 0

    st.number_input("✏️ 自訂秒數（填好按 Enter）", min_value=0, max_value=600, step=1, key=ck,
                    on_change=_add_custom, help="新鮮視秒數可自己填；CUE 顯示原秒數，計價以 5 秒進位（83→85、86→90）。")
    secs = _norm(ss.get(key))
    odd = [f"{x}秒 → 以 {-(-x // 5) * 5} 秒計價" for x in secs if x % 5]
    if odd:
        st.caption("⏱ " + "；".join(odd))
    return secs


def _render_mode_nav():
    """兩排選單；回傳目前模式。radio 的值每次由 cue_mode 推回去，所以存檔開啟／側欄切換都會同步。"""
    ss = st.session_state
    mode = ss.get("cue_mode") or "簡易模式"
    if _nav_group_of(mode) is None and mode not in ADMIN_MODES:
        mode = "簡易模式"
    ss["cue_mode"] = mode
    ss["nav_group"] = _nav_group_of(mode)
    st.radio("製作模式", [NAV_ESTIMATE, NAV_MAKE, NAV_AGENCY], key="nav_group", horizontal=True,
             on_change=_on_nav_group, label_visibility="collapsed")
    if mode in MAKE_MODES.values():
        ss["_last_make_mode"] = mode
        ss["nav_make"] = next(k for k, v in MAKE_MODES.items() if v == mode)
        st.radio("CUE 類型", list(MAKE_MODES), key="nav_make", horizontal=True, on_change=_on_nav_make)
    if mode in MODE_DESC:
        st.caption(MODE_DESC[mode])
    elif mode in ADMIN_MODES:
        st.caption("從側欄進入；點上方任一類回到製作 CUE。")
    return mode


def _service_landing():
    """客服登入後直接到 CUE 管理（客服的工作是送件，不是排 CUE）；每次登入只帶一次，之後照自己點的。"""
    ss = st.session_state
    who = (ragic_ui.current_user() or {}).get("email", "")
    if ss.get("_landed") == who:
        return
    ss["_landed"] = who
    if who and ragic_ui.is_service() and not ragic_ui.customer_ok() and ss.get("cue_mode") in (None, "簡易模式"):
        ss["cue_mode"] = "CUE 管理"


def _go_admin(mode):
    st.session_state["cue_mode"] = mode


def _render_admin_nav():
    """側欄：CUE 管理、統計（原本在製作模式那排）。"""
    cur = st.session_state.get("cue_mode")
    c1 = c2 = st.container()
    c1.button("📁 CUE 管理", key="nav_admin_manage", use_container_width=True, on_click=_go_admin, args=("CUE 管理",),
              type="primary" if cur == "CUE 管理" else "secondary")
    c2.button("📊 統計", key="nav_admin_stats", use_container_width=True, on_click=_go_admin, args=("統計",),
              type="primary" if cur == "統計" else "secondary")


def main():
    import period_split as _psp0
    _psp0.set(False)   # 跨月拆表預設日曆月；一般CUE 勾「依起日每滿一個月」時才改（12-22）
    ragic_ui.apply_new_cue_reset()   # 🆕 開新的 CUE：在畫任何元件前清空（保留登入、主管模式）
    _init_session_state()
    _fake = fake_ragic.sync(st.session_state)
    if _fake:
        import fake_ragic_ui
        fake_ragic_ui.render_banner()
    try:
        with st.spinner("正在讀取 Google 試算表設定檔..."):
            STORE_COUNTS, STORE_COUNTS_NUM, PRICING_DB, SEC_FACTORS, SALES_MAP, err_msg = load_config_from_cloud(GSHEET_SHARE_URL)
        
        if err_msg:
            st.error(f"❌ 設定檔載入失敗: {err_msg}")
            st.stop()
        
        # --- Sidebar 邏輯 (登入與設定) ---
        _service_landing()
        with st.sidebar:
            ragic_ui.render_login_sidebar()
            if _fake:
                fake_ragic_ui.render_identity(ragic_ui.SS_USER)
            st.markdown("---")
            _render_admin_nav()
            st.markdown("---")
            ragic_ui.render_my_cues_sidebar()
            st.markdown("---")
            # 平常用不到的收起來（主管登入後自動展開）
            with st.expander("⚙️ 主管登入與設定", expanded=bool(st.session_state.is_supervisor)):
                st.markdown("**🕵️ 主管登入**")
                if not st.session_state.is_supervisor:
                    pwd = st.text_input("輸入密碼", type="password", key="pwd_input")
                    if st.button("登入"):
                        if pwd == SUPERVISOR_PASSWORD:
                            st.session_state.is_supervisor = True
                            st.session_state.pop("_supervisor_final_budget", None)
                            st.session_state["supervisor_override_price"] = ""
                            st.rerun()
                        else:
                            st.error("密碼錯誤")
                else:
                    st.success("✅ 目前狀態：主管模式")
                    if st.button("登出"):
                        st.session_state.is_supervisor = False
                        st.rerun()
                if st.session_state.is_supervisor:
                    st.markdown("#### 🔐 下載權限設定")
                    excel_allowed = st.checkbox(
                        "允許一般業務下載 Excel",
                        key="allow_sales_excel_download_ui",
                    )
                    pdf_allowed = st.checkbox(
                        "允許一般業務下載 PDF",
                        key="allow_sales_pdf_download_ui",
                    )
                    # 真正生效的設定值
                    st.session_state["allow_sales_excel_download"] = bool(excel_allowed)
                    st.session_state["allow_sales_pdf_download"] = bool(pdf_allowed)
                else:
                    # 非主管也渲染同一組 checkbox（唯讀），避免 widget state 在登出後被清掉而回到預設 True
                    st.markdown("#### 🔐 下載權限設定")
                    st.session_state["allow_sales_excel_download_ui"] = bool(st.session_state.get("allow_sales_excel_download", True))
                    st.session_state["allow_sales_pdf_download_ui"] = bool(st.session_state.get("allow_sales_pdf_download", True))
                    st.checkbox(
                        "允許一般業務下載 Excel",
                        key="allow_sales_excel_download_ui",
                        disabled=True,
                    )
                    st.checkbox(
                        "允許一般業務下載 PDF",
                        key="allow_sales_pdf_download_ui",
                        disabled=True,
                    )
                # 覆寫欄位：預設空白，輸入數字後才啟用覆寫
                st.caption("🔒 專案優惠價覆寫")
                _ov_raw = st.text_input("最終成交價", value=st.session_state.get("supervisor_override_price", ""), key="supervisor_override_price", label_visibility="collapsed", placeholder="留空則以總預算計", disabled=not st.session_state.is_supervisor)
                if st.session_state.is_supervisor:
                    _ov_stripped = (_ov_raw or "").strip().replace(",", "")
                    if _ov_stripped:
                        try:
                            _ov_num = float(_ov_stripped)
                            if _ov_num >= 0:
                                st.session_state._supervisor_final_budget = _ov_num
                                st.caption(f"⚠️ 以 ${_ov_num:,.0f} 結算")
                            else:
                                st.session_state.pop("_supervisor_final_budget", None)
                                st.caption("請輸入 ≥ 0 的數字")
                        except ValueError:
                            st.session_state.pop("_supervisor_final_budget", None)
                            st.caption("請輸入有效數字")
                    else:
                        st.session_state.pop("_supervisor_final_budget", None)
            
                st.markdown("---")
                st.markdown("**☁️ Ragic 連線設定**")
            
                if st.session_state.is_supervisor:
                    st.session_state.ragic_url = st.text_input("Ragic 表單網址", value=st.session_state.ragic_url)
                    st.session_state.ragic_key = st.text_input("Ragic API Key", value=st.session_state.ragic_key, type="password")
                else:
                    st.text_input("Ragic 表單網址", value=st.session_state.ragic_url, disabled=True)
            
                st.markdown("---")
                if st.button("🧹 清除快取"):
                    st.cache_data.clear()
                    st.rerun()
                st.caption(f"Streamlit {st.__version__}")
            with st.expander("🔍 搜尋舊排程（舊版存檔）", expanded=bool(st.session_state.get("found_records"))):
                # --- 新增功能: Ragic 搜尋與載入 (強化版 UI) ---
                search_kw = st.text_input("輸入 Cue號 或 關鍵字", placeholder="例如: 1001 或 萬國通路")
                if st.button("搜尋 Ragic"):
                    if not st.session_state.ragic_key:
                        st.error("請先設定 Ragic API Key")
                    else:
                        found = search_ragic_records(st.session_state.ragic_url, st.session_state.ragic_key, search_kw)
                        st.session_state['found_records'] = found
                        if not found: st.warning("查無資料")
            
                if 'found_records' in st.session_state and st.session_state['found_records']:
                    st.markdown("---")
                    records = st.session_state['found_records']
                
                    # 建立搜尋結果選單的顯示格式
                    def format_search_result(idx):
                        rec = records[idx]
                    
                        # 取得各欄位資料，若無則顯示空白 (使用 RAGIC_MAP 統一管理)
                        c_name = rec.get(RAGIC_MAP['client'], '')
                        p_name = rec.get(RAGIC_MAP['product'], '')
                        s_date = rec.get(RAGIC_MAP['date_start'], '')
                        sales = rec.get(RAGIC_MAP['sales'], '')
                    
                        # 抓取真實 Cue 號 (如果 RAGIC_FIELD_SERIAL 沒填對，就只會顯示空)
                        real_cue = rec.get(RAGIC_FIELD_SERIAL, '') 
                    
                        # 日期簡化
                        date_str = s_date.split(' ')[0] if s_date else "無日期"
                    
                        return f"📅 {date_str} | 🏢 {c_name} - 📦 {p_name} ({sales}) | 🔢 {real_cue}"

                    selected_idx = st.selectbox(
                        "選擇一筆資料", 
                        range(len(records)), 
                        format_func=format_search_result
                    )
                
                    # 顯示選中項目的詳細預覽卡片
                    sel_rec = records[selected_idx]
                    with st.container():
                        st.markdown(f"**詳細預覽 #{sel_rec.get('_ragicId')}**")
                        st.caption(f"Cue號: {sel_rec.get(RAGIC_FIELD_SERIAL, '未設定')}")
                        col_p1, col_p2 = st.columns(2)
                        col_p1.metric("預算", f"${_ragic_number(sel_rec.get(RAGIC_MAP['budget_raw'])):,.0f}")
                        col_p2.metric("製作費", f"${_ragic_number(sel_rec.get(RAGIC_MAP['prod_cost'])):,.0f}")
                        st.text(f"走期: {sel_rec.get(RAGIC_MAP['date_start'],'')} ~ {sel_rec.get(RAGIC_MAP['date_end'],'')}")
                
                    if st.button("📋 載入此專案設定"):
                        success, msg = restore_state_from_ragic(sel_rec)
                        if success:
                            st.success(msg)
                            time.sleep(1)
                            st.rerun()
                        else:
                            st.error(msg)
                
                    # 除錯區塊: 顯示所有欄位 ID
                    st.markdown("---")
                    with st.expander("🛠️ 除錯模式：查看欄位 ID"):
                        st.write("請對照下表找到 Cue號 對應的 Key，並修改程式碼中的 RAGIC_FIELD_SERIAL")
                        st.json(sel_rec)

        # --- Main Content 邏輯 (輸入與報表) ---
        t1, t2 = st.columns([5, 1], vertical_alignment="bottom")
        t1.title("CUE表生成器")
        with t2:
            ragic_ui.render_new_cue_button()
        
        # 修改：處理格式的預設選擇 (東吳/聲活/鉑霖)
        loaded_fmt = st.session_state.get('temp_format_type', '東吳')
        fmt_options = ["東吳", "聲活", "鉑霖"]   # 12-16：元朗（交換合約）只在「交換專案CUE」出現
        try:
            fmt_idx = fmt_options.index(loaded_fmt)
        except:
            fmt_idx = 0
        
        # 製作模式（先分流：簡易模式／代理商CUE 與「選擇格式／交換合約」無關，須在其之前分流）
        # 12-15 版面：第一排三大類（預估核算／做 CUE／代理商CUE），做 CUE 再選第二排；CUE 管理、統計移到側欄。
        # session_state["cue_mode"] 仍是唯一的模式值（存檔還原、測試都靠它），兩排 radio 只是它的畫面。
        if ragic_ui.NAV_KEY in st.session_state:   # 從「我的 CUE」／CUE 管理開啟存檔
            st.session_state["cue_mode"] = st.session_state.pop(ragic_ui.NAV_KEY)
        cue_mode = _render_mode_nav()
        if cue_mode == "CUE 管理":
            cue_admin.render_manage()
            return
        if cue_mode == "統計":
            cue_admin.render_stats()
            return
        if cue_mode == "預估核算":   # 不需客戶關卡、不存檔（新模組，避免 Cloud 舊模組問題）
            import inspect
            from estimate import render_estimate
            from data_loader import load_health_pricing_from_cloud
            params = inspect.signature(render_estimate).parameters
            kw = {"store_counts": STORE_COUNTS_NUM, "health_pricing": load_health_pricing_from_cloud(GSHEET_SHARE_URL)}
            if not all(k in params for k in kw):   # Cloud 仍是舊模組：先照舊顯示，提醒 Reboot
                st.info("人流／健康視核算需重啟 app 才會出現（Manage app → ⋮ → Reboot app）。")
            render_estimate(PRICING_DB, SEC_FACTORS, **{k: v for k, v in kw.items() if k in params})
            return
        if cue_mode in ("簡易模式", "年約季約細CUE") and not _customer_bar(cue_mode):
            return

        if cue_mode == "簡易模式":
            render_simple_cue(STORE_COUNTS_NUM, PRICING_DB, SEC_FACTORS, REGIONS_ORDER, SALES_MAP)
            return

        if cue_mode == "代理商CUE":
            # 代理商案僅限負責業務：輸入密碼解鎖（本次登入有效）；已登入主管免輸入
            if not _agency_unlock_gate("agency"):
                return
            # 一鍵CUE：原簡易模式中的 2008／凱絡模板（2026-10-08 由簡易模式移入）；自訂：原代理商CUE
            ag_mode = st.radio("代理商CUE 方式", ["一鍵CUE（模板）", "自訂代理商CUE", "全民健康視（2008傳媒）", "全民健康視（凱絡）"], key="agency_sub_mode",
                               horizontal=True, help="一鍵CUE：選 2008／凱絡／佳聖模板＋預算＋開始日即出，用法同簡易模式。自訂：逐項設定平台、秒數、檔次。全民健康視：報價同健康視CUE，分 2008傳媒、凱絡 兩種版面。")
            if ag_mode in ("全民健康視（2008傳媒）", "全民健康視（凱絡）"):   # 自帶客戶關卡（同健康視CUE）
                from data_loader import load_health_pricing_from_cloud
                if ag_mode == "全民健康視（凱絡）":
                    from health_carat import render_agency as render_health_agency
                else:
                    from health_2008 import render_agency as render_health_agency
                render_health_agency(SALES_MAP, load_health_pricing_from_cloud(GSHEET_SHARE_URL))
                return
            if not _customer_bar(cue_mode):
                return
            if ag_mode == "一鍵CUE（模板）":
                render_simple_cue(STORE_COUNTS_NUM, PRICING_DB, SEC_FACTORS, REGIONS_ORDER, SALES_MAP, family="agency")
            else:
                render_agency_cue(SALES_MAP)
            return

        if cue_mode == "年約季約細CUE":
            # 年約季約自帶「選擇格式」（含 2008／凱絡），外層不再重複顯示
            _render_annual_quarter_cue(STORE_COUNTS_NUM, PRICING_DB, SEC_FACTORS, REGIONS_ORDER, fmt_options, fmt_idx, SALES_MAP)
            return

        if cue_mode == "健康視CUE":   # 宜歆 #6：自帶格式（東吳／聲活／鉑霖）與客戶關卡
            from data_loader import load_health_pricing_from_cloud
            from health_cue import render_health_cue
            render_health_cue(SALES_MAP, load_health_pricing_from_cloud(GSHEET_SHARE_URL))
            return

        is_barter_contract = cue_mode == BARTER_MODE
        if is_barter_contract:   # 交換專案CUE：以下全部走一般CUE 流程
            # 12-16 Jonathan：廣告交換都放這裡，只交換健康視也在這裡排（用健康視單排的版面），不用切到健康視單排
            _bk = st.radio("交換內容", BARTER_KINDS, key="barter_kind", horizontal=True,
                           help="只交換全民健康視：用健康視專用版面（可加贈列、自填曝光次數）。有門市平台：排法同一般CUE，也可勾健康視一起排。")
            if _bk == BARTER_KINDS[1]:
                from data_loader import load_health_pricing_from_cloud
                from health_cue import render_health_cue
                render_health_cue(SALES_MAP, load_health_pricing_from_cloud(GSHEET_SHARE_URL), formats=BARTER_FORMATS)
                return
            cue_mode = "一般CUE"
            if st.session_state.get("barter_format") not in BARTER_FORMATS:
                st.session_state.pop("barter_format", None)
            format_type = st.radio("選擇格式", BARTER_FORMATS, horizontal=True, key="barter_format",
                                   help="元朗＝交換合約專用抬頭（版面同聲活）；也可用其他公司抬頭。")
        else:
            import general_agency as _ga   # 12-23：一般CUE 可套 2008／凱絡版面，報價照一般CUE
            _fmt_list = list(fmt_options) + (list(_ga.FORMATS) if cue_mode == "一般CUE" else [])
            _fmt_i = _fmt_list.index(loaded_fmt) if loaded_fmt in _fmt_list else fmt_idx
            format_type = st.radio("選擇格式", _fmt_list, index=_fmt_i, horizontal=True,
                                   format_func=lambda f: _ga.LABEL.get(f, f),
                                   help="2008／凱絡：版面同代理商CUE，但報價照一般CUE（不套統一個案的凌晨補償、專案回饋、AC）；"
                                        "限全家廣播、新鮮視（都只能全省）、萬家福．樂家康。")
        st.session_state["is_barter_contract"] = is_barter_contract
        if not _customer_bar(cue_mode):   # 宜歆 #7-1：選完模式、格式先確認客戶
            return
        if cue_mode == "專案CUE":
            project_name = st.selectbox("專案", list(FIXED_PROJECTS), key="cue_fixed_project",
                                        help="走期、秒數、檔次與金額皆固定，只需填客戶資料。")
            _render_fixed_project_cue(project_name, format_type, STORE_COUNTS_NUM, SALES_MAP, PRICING_DB, SEC_FACTORS, REGIONS_ORDER)
            return
        if is_barter_contract:   # 12-16：交換合約改由 CUE 類型「交換專案CUE」選，不再有勾選框
            st.caption("🔁 **交換合約**：檔次依定價核算，不提供回饋。")
        net_terms = _bolin_net_terms_inputs() if format_type == "鉑霖" else None

        c1, c2, c3, c4, c5_sales = st.columns(5)
        # 載入資料後的預設值
        def_client = st.session_state.get('temp_client_name', "萬國通路")
        def_tax = st.session_state.get('temp_tax_id', "")
        def_prod = st.session_state.get('temp_product_name', "統一布丁")
        def_budget = float(st.session_state.get("_total_budget_for_sidebar", st.session_state.get('temp_budget', 1000000)))
        def_cost = float(st.session_state.get('temp_prod_cost', 0))
        def_sales_idx = ragic_ui.default_sales_index(list(SALES_MAP.keys()) if SALES_MAP else []) or 0   # 預設登入者
        
        # 嘗試還原業務選項
        loaded_sales = st.session_state.get('temp_sales')
        sales_options = list(SALES_MAP.keys()) if SALES_MAP else []
        if loaded_sales and loaded_sales in sales_options:
             def_sales_idx = sales_options.index(loaded_sales)
        elif loaded_sales:
             # 如果載入的是綽號，反查
             inv_map = {v: k for k, v in SALES_MAP.items()}
             if loaded_sales in inv_map:
                 def_sales_idx = sales_options.index(inv_map[loaded_sales])
        
        with c1: 
            client_name = st.text_input("客戶名稱", def_client)
        with c2: product_name = st.text_input("產品名稱", def_prod)
        with c3:
            total_budget_input = st.number_input("總預算 (未稅 Net)", value=def_budget, step=10000.0)
        st.session_state["_total_budget_for_sidebar"] = float(total_budget_input)
        with c4: prod_cost_input = st.number_input("製作費 (未稅)", value=def_cost, step=1000.0)
        
        with c5_sales: 
            sales_person = st.selectbox("業務名稱", options=sales_options, index=def_sales_idx)
        import invoice_ui
        client_tax_id = invoice_ui.beside("統一編號", def_tax)

        final_budget_val = total_budget_input
        if st.session_state.is_supervisor:
            final_budget_val = float(st.session_state.get("_supervisor_final_budget", total_budget_input))

        c5, c6 = st.columns(2)
        import default_dates as _dd   # 12-23：預設開始日＝今天＋7 天（原本固定 2026/01/01）
        def_s_date = st.session_state.get('temp_start_date') or _dd.start()
        def_e_date = st.session_state.get('temp_end_date') or _dd.end(def_s_date if isinstance(def_s_date, date) else _dd.start())
        with c5: start_date = st.date_input("開始日", def_s_date)
        with c6: end_date = st.date_input("結束日", def_e_date)
        if _dd.too_early(start_date):
            st.warning(_dd.too_early(start_date))
        days_count = (end_date - start_date).days + 1

        # 分段執行：可選擇多個波段日期，未執行日 cue 表顯示空白，檔次依執行天數計算
        if "use_date_segments" not in st.session_state:
            st.session_state.use_date_segments = False
        if "date_segments" not in st.session_state:
            st.session_state.date_segments = []

        use_date_segments = st.checkbox("分段執行／跳週（例：走一週停一週，未執行日留空，同一張 CUE）", value=st.session_state.use_date_segments, key="use_date_segments")
        if not use_date_segments:
            st.caption("💡 客戶要跳週、中間停播？勾上方「分段執行」，一張 CUE 就能完成，不用做兩份。")
            # 走期超過 31 天且跨月：原本每月一個分頁，可選放同一頁（spec docs/specs/跨月同一頁.md）
            if days_count > 31 and (start_date.year, start_date.month) != (end_date.year, end_date.month):
                st.checkbox("📄 多月份放同一頁（各月表格上下排在同一個分頁，抬頭、備註只出現一次）",
                            key="one_sheet_months")
                st.checkbox("📆 依走期起日每滿一個月分段（例：1/25～3/14 分成 1/25～2/24、2/25～3/14；不勾＝依日曆月）",
                            key="roll_months")
        if use_date_segments:
            if not st.session_state.date_segments:
                st.session_state.date_segments = [(start_date, end_date)]
            # 若先前儲存的波段超出目前起訖，夾在範圍內，避免 date_input 報錯
            segs_raw = list(st.session_state.date_segments)
            segs = [(max(start_date, min(end_date, s)), max(start_date, min(end_date, e))) for s, e in segs_raw]
            if segs != segs_raw:
                st.session_state.date_segments = segs
            for i in range(len(segs)):
                col_a, col_b, col_c = st.columns([2, 2, 1])
                with col_a:
                    st.date_input("波段開始", value=segs[i][0], key=f"seg_start_{i}", min_value=start_date, max_value=end_date)
                with col_b:
                    st.date_input("波段結束", value=segs[i][1], key=f"seg_end_{i}", min_value=start_date, max_value=end_date)
                with col_c:
                    if st.button("刪除", key=f"seg_del_{i}"):
                        st.session_state.date_segments.pop(i)
                        st.rerun()
            new_segs = []
            for i in range(len(segs)):
                s = st.session_state.get(f"seg_start_{i}")
                e = st.session_state.get(f"seg_end_{i}")
                if s is not None and e is not None:
                    new_segs.append((s, e))
            if new_segs:
                st.session_state.date_segments = new_segs
            if st.button("➕ 新增一波段"):
                st.session_state.date_segments.append((start_date, end_date))
                st.rerun()
            segments = sorted(st.session_state.date_segments)
            active_days = sum((e - s).days + 1 for s, e in segments)
            st.caption(f"執行天數共 **{active_days}** 天（用於計算檔次分配）")
        else:
            segments = [(start_date, end_date)]
            active_days = days_count
            st.session_state.date_segments = []

        total_days = days_count  # 表頭與欄數仍為完整走期
        if use_date_segments:
            st.info(f"📅 走期 **{total_days}** 天（分段執行 **{active_days}** 天）")
        else:
            st.info(f"📅 走期共 **{days_count}** 天")

        _cue_def_sign = datetime.now() + timedelta(days=3)
        if isinstance(_cue_def_sign, datetime):
            _cue_def_sign = _cue_def_sign.date()
        _cue_def_pay = _rd.payment_date(end_date)

        # 有分波段（2 個以上）時只顯示「各波段備註」，隱藏「備註欄位設定」；取消分波段或僅一波段時才顯示「備註欄位設定」
        if not (use_date_segments and segments and len(segments) > 1):
            st.session_state.setdefault("cue_sign_deadline", _cue_def_sign)
            _rd.follow(st.session_state, "cue_billing_month", _rd.billing_month(end_date))   # 跟著走期結束日，業務改過的不動
            _rd.follow(st.session_state, "cue_payment_date", _cue_def_pay)
            st.session_state.setdefault("cue_live_update_remarks", True)
            with st.expander("📝 備註欄位設定", expanded=False):
                st.caption("回簽／請款月份／付款兌現日（請款月份預設播畢當月、播畢日過 25 號算下個月；付款兌現日預設播畢後一個月）；勾選「即時更新」後修改欄位時下方備註條列會動態改變。")
                rc1, rc2, rc3 = st.columns(3)
                sign_deadline = rc1.date_input("回簽及進單期限", st.session_state.get("cue_sign_deadline", _cue_def_sign), key="cue_sign_deadline")
                billing_month = rc2.text_input("請款月份", st.session_state.get("cue_billing_month") or _rd.billing_month(end_date), key="cue_billing_month", placeholder="例：2027年5月")
                payment_date = rc3.date_input("付款兌現日期（預設播畢後一個月）", st.session_state.get("cue_payment_date", _cue_def_pay), key="cue_payment_date")
                cue_live = st.checkbox("依上列日期即時更新備註（修改欄位時下方條列會動態改變）", value=st.session_state.get("cue_live_update_remarks", True), key="cue_live_update_remarks")
                if cue_live:
                    _gen_rem = "\n".join(get_remarks_text(sign_deadline, billing_month, payment_date))
                    st.session_state.cue_remarks_text = _gen_rem
                if not cue_live and st.button("依上列日期重新產生備註", key="cue_rem_refresh"):
                    st.session_state.cue_remarks_text = "\n".join(get_remarks_text(sign_deadline, billing_month, payment_date))
                    st.rerun()
                _rem_display = "\n".join(get_remarks_text(sign_deadline, billing_month, payment_date)) if cue_live else (st.session_state.get("cue_remarks_text", "") or "\n".join(get_remarks_text(sign_deadline, billing_month, payment_date)))
                st.text_area("備註全文", value=_rem_display, height=200, key="cue_remarks_text", label_visibility="collapsed", placeholder="留空則依上列三個日期欄位自動產生。", disabled=cue_live)

        if use_date_segments and segments and len(segments) > 1:
            st.markdown("#### 📝 各波段備註（有分波段時可分別設定）")
            st.caption("每個波段可設定獨立的回簽／請款月份／付款兌現日與備註；付款兌現日預設為**該波段播畢後一個月**、請款月份預設播畢當月（過 25 號算下個月）。")
            if "cue_seg_remarks" not in st.session_state:
                st.session_state.cue_seg_remarks = {}
            for i, (seg_start, seg_end) in enumerate(segments):
                _def_pay_seg = _rd.payment_date(seg_end)
                st.session_state.cue_seg_remarks.setdefault(i, {}).setdefault("sign_deadline", _cue_def_sign)
                _rd.follow(st.session_state.cue_seg_remarks[i], "billing_month", _rd.billing_month(seg_end), st.session_state, f"cue_seg_bill_{i}")
                _rd.follow(st.session_state.cue_seg_remarks[i], "payment_date", _def_pay_seg, st.session_state, f"cue_seg_pay_{i}")
                st.session_state.cue_seg_remarks.setdefault(i, {}).setdefault("live_update_remarks", True)
                seg_data = st.session_state.cue_seg_remarks[i]
                _s = seg_data.get("sign_deadline", _cue_def_sign)
                _b = seg_data.get("billing_month") or _rd.billing_month(seg_end)
                _p = seg_data.get("payment_date", _def_pay_seg)
                if isinstance(_s, datetime):
                    _s = _s.date() if hasattr(_s, "date") else _s
                if isinstance(_p, datetime):
                    _p = _p.date() if hasattr(_p, "date") else _p
                with st.expander(f"**波段 {i+1}**：{seg_start} ~ {seg_end} — 本波備註", expanded=(i == 0)):
                    r1, r2, r3 = st.columns(3)
                    with r1:
                        _s = st.date_input("回簽及進單期限", _s, key=f"cue_seg_sign_{i}")
                    with r2:
                        _b = st.text_input("請款月份", _b, key=f"cue_seg_bill_{i}", placeholder="例：2027年5月")
                    with r3:
                        _p = st.date_input("付款兌現日期（預設本波播畢後一個月）", _p, key=f"cue_seg_pay_{i}")
                    st.session_state.cue_seg_remarks[i]["sign_deadline"] = _s
                    st.session_state.cue_seg_remarks[i]["billing_month"] = _b
                    st.session_state.cue_seg_remarks[i]["payment_date"] = _p
                    seg_live = st.checkbox("依上列日期即時更新備註", value=seg_data.get("live_update_remarks", True), key=f"cue_seg_live_{i}")
                    st.session_state.cue_seg_remarks[i]["live_update_remarks"] = seg_live
                    if seg_live:
                        _gen_seg = "\n".join(get_remarks_text(_s, _b, _p))
                        st.session_state[f"cue_seg_remarks_{i}"] = _gen_seg
                        st.session_state.cue_seg_remarks[i]["remarks_text"] = _gen_seg
                    if not seg_live and st.button("依上列日期重新產生本波備註", key=f"cue_seg_rem_btn_{i}"):
                        _gen_seg = "\n".join(get_remarks_text(_s, _b, _p))
                        st.session_state[f"cue_seg_remarks_{i}"] = _gen_seg
                        st.session_state.cue_seg_remarks[i]["remarks_text"] = _gen_seg
                        st.rerun()
                    _seg_display = "\n".join(get_remarks_text(_s, _b, _p)) if seg_live else (st.session_state.get(f"cue_seg_remarks_{i}", "") or "\n".join(get_remarks_text(_s, _b, _p)))
                    st.text_area("本波備註", value=_seg_display, height=180, key=f"cue_seg_remarks_{i}", label_visibility="collapsed", disabled=seg_live)

        st.markdown("### 媒體投放設定")
        # 預設值是在前幾次執行（還沒畫這些元件時）放進 session 的，Streamlit 不會同步到畫面
        # → 畫面顯示沒勾、程式卻當有勾，一操作就整塊消失。畫元件前重新指定一次，強制同步到畫面。
        for _k in _GENERAL_MEDIA_WIDGET_KEYS:
            if _k in st.session_state:
                st.session_state[_k] = st.session_state[_k]
        col_cb1, col_cb2, col_cb3, col_cb4, col_cb5 = st.columns(5)
        
        # Slider 連動邏輯
        def on_media_change():
            st.session_state.pop("_share_manual", None)
            st.session_state["plat_share_src"] = "pct"   # 勾選／取消平台：回到 % 均分
            active = []
            if st.session_state.get("cb_rad"): active.append("rad_share")
            if st.session_state.get("cb_fv"): active.append("fv_share")
            if st.session_state.get("cb_cf"): active.append("cf_share")
            if st.session_state.get("cb_hv"): active.append("hv_share")
            if not active: return
            share = 100 // len(active)
            for key in active: st.session_state[key] = share
            rem = 100 - sum([st.session_state[k] for k in active])
            st.session_state[active[0]] += rem

        def _active_share_keys():
            return [k for cb, k in (("cb_rad", "rad_share"), ("cb_fv", "fv_share"), ("cb_cf", "cf_share"), ("cb_hv", "hv_share"))
                    if st.session_state.get(cb)]

        def on_slider_change(changed_key):
            st.session_state["plat_share_src"] = "pct"
            _rebalance_shares(_active_share_keys(), changed_key, "_share_manual")

        def on_sec_slider_change(media_prefix, changed_sec, all_secs):
            _rebalance_shares([f"{media_prefix}{s}" for s in all_secs], f"{media_prefix}{changed_sec}",
                              f"_{media_prefix}manual")

        def auto_fill_region_remainder(prefix, region_list):
            """將目前未填（空或 0）的區域均分剩餘比例，使加總接近 100%。寫入 pending key，下一輪再套用到 widget key（避免 Streamlit 不允許同 run 內改 widget key）。"""
            current = {}
            for r in region_list:
                k = f"{prefix}region_{r}"
                val = st.session_state.get(k, "")
                if val == "" or val is None:
                    val = 0.0
                else:
                    try:
                        val = float(val)
                    except (TypeError, ValueError):
                        val = 0.0
                current[r] = max(0.0, min(100.0, val))
            unfilled = [r for r in region_list if current[r] == 0]
            total_filled = sum(current[r] for r in region_list) - sum(current[r] for r in unfilled)
            result = {}
            if not unfilled:
                n = len(region_list)
                base = round(100.0 / n, 1)
                for i, r in enumerate(region_list):
                    v = round(100.0 - base * (n - 1), 1) if i == n - 1 else base
                    result[r] = str(v)
            else:
                remainder = 100.0 - total_filled
                per = remainder / len(unfilled)
                for i, r in enumerate(unfilled):
                    if i == len(unfilled) - 1:
                        v = round(remainder - per * (len(unfilled) - 1), 1)
                    else:
                        v = round(per, 1)
                    result[r] = str(v)
                for r in region_list:
                    if r not in result:
                        result[r] = str(current[r]) if current[r] == int(current[r]) else str(round(current[r], 1))
            total = sum(float(result.get(r, 0) or 0) for r in region_list)
            if abs(total - 100) > 0.01:
                first_r = region_list[0]
                cur = float(result.get(first_r, 0) or 0)
                result[first_r] = str(round(cur + (100 - total), 1))
            st.session_state[f"_{prefix}region_pending"] = result

        def clear_region_values(prefix, region_list):
            """清空所有區域比例；寫入 pending key，下一輪再套用。"""
            st.session_state[f"_{prefix}region_pending"] = {r: "" for r in region_list}

        def on_region_slider_change(media_prefix, changed_region, all_regions):
            """自訂區域比例：使用者挪動某一區時，其餘區「均分」剩餘比例，使未挪動的區數值都一樣，
            這樣只有被加重的那一區會高於最低比例、觸發個別計價，其他區維持全省計價。"""
            key_changed = f"{media_prefix}region_{changed_region}"
            new_val = st.session_state[key_changed]
            rem = max(0, 100 - new_val)
            others = [r for r in all_regions if r != changed_region]
            if not others:
                st.session_state[key_changed] = 100
                return
            # 剩餘比例均分給其他區，避免未挪動的區還要另外計價
            base = rem // len(others)
            remainder = rem - base * len(others)
            for i, r in enumerate(others):
                other_key = f"{media_prefix}region_{r}"
                st.session_state[other_key] = base + (1 if i < remainder else 0)

        is_rad = col_cb1.checkbox("全家廣播", key="cb_rad", on_change=on_media_change)
        is_fv = col_cb2.checkbox("新鮮視", key="cb_fv", on_change=on_media_change)
        is_cf = col_cb3.checkbox("萬家福．樂家康", key="cb_cf", on_change=on_media_change)
        is_hv = col_cb4.checkbox("全民健康視", key="cb_hv", on_change=on_media_change,
                                 help="診所螢幕，以曝光次數計；和其他平台排在同一張 CUE。")
        is_cart = col_cb5.checkbox("萬家福手推車", key="cb_cart",
                                   help="與創立配合：以店為單位（100／200 台），每家填專案價、另外加在總預算上；萬家福滿 75 萬可送 600 台。")

        _plat_share_sync(_active_share_keys(), total_budget_input)   # % ｜ 金額擇一填（12-22）
        _plat_share_warn(_active_share_keys(), total_budget_input)
        m1, m2, m3 = st.columns(3)
        config = {}
        region_periods = {}   # 各區不同走期 {media: {區域: (開始, 結束)}}
        
        if is_rad:
            with m1:
                st.markdown("#### 📻 全家廣播")
                
                # 修改：移除預設值參數，完全依賴 key (已在 DEFAULT_STATES 初始化)
                is_nat = st.checkbox("全省聯播", key="rad_nat")
                regs = ["全省"] if is_nat else st.multiselect("區域", REGIONS_ORDER, key="rad_reg")
                if not is_nat and len(regs) == 6:
                    is_nat = True
                    regs = ["全省"]
                    st.info("✅ 已選滿6區，自動轉為全省聯播")
                
                # 修改：移除預設值參數
                secs = st.multiselect("秒數", DURATIONS, key="rad_sec")
                st.number_input("預算 %", 0, 100, step=1, key="rad_share", on_change=on_slider_change, args=("rad_share",))
                _plat_amt_input("rad_share")
                
                sorted_secs = sorted(secs)
                if sorted_secs:
                    keys_to_check = [f"rs_{s}" for s in sorted_secs]
                    if any(k not in st.session_state for k in keys_to_check):
                        st.session_state.pop("_rs_manual", None)
                        default_val = 100 // len(sorted_secs)
                        for i, s in enumerate(sorted_secs):
                            k = f"rs_{s}"
                            if i == len(sorted_secs) - 1:
                                st.session_state[k] = 100 - (default_val * (len(sorted_secs)-1))
                            else:
                                st.session_state[k] = default_val
                    
                    sec_shares = {}
                    for s in sorted_secs:
                        st.number_input(
                            f"{s}秒 %", 0, 100, step=1,
                            key=f"rs_{s}",
                            on_change=on_sec_slider_change,
                            args=("rs_", s, sorted_secs)
                        )
                        sec_shares[s] = st.session_state[f"rs_{s}"]
                    _warn_share_total([f"rs_{x}" for x in sorted_secs], "秒數")

                    # 自訂區域比例：一開始格子皆為空；可輸入加重區域，再按「填完加重區域，均分剩餘」或「清空數值」
                    region_share_regions = REGIONS_ORDER if is_nat else regs
                    with st.expander("📍 自訂區域比例", expanded=False):
                        use_region_share_rad = st.checkbox("啟用自訂區域比例", key="rad_use_region_share", help="可依所選區域調整預算分配比例；全省時最低比例用全省計價，其餘用各區計價。格子一開始為空，可輸入加重區域後按「填完加重區域，均分剩餘」。")
                        if use_region_share_rad:
                            pending_key = "_rad_region_pending"
                            if pending_key in st.session_state:
                                pending = st.session_state[pending_key]
                                for r in region_share_regions:
                                    st.session_state[f"rad_region_{r}"] = pending.get(r, "")
                                del st.session_state[pending_key]
                                st.session_state["rad_region_src"] = "pct"   # 按鈕改的是 %，以 % 為準
                                st.session_state.pop("rad_region_manual", None)
                            keys_region = [f"rad_region_{r}" for r in region_share_regions]
                            if any(k not in st.session_state for k in keys_region):
                                for k in keys_region:
                                    st.session_state[k] = ""
                            st.session_state["_rad_region_list"] = region_share_regions
                            region_shares_rad = _region_share_inputs("rad_", region_share_regions, total_budget_input * _plat_share("rad_share", _active_share_keys()) / 100.0)
                            btn_col1, btn_col2 = st.columns(2)
                            with btn_col1:
                                if st.button("填完加重區域，均分剩餘", key="rad_auto_fill_btn", help="已填的區域保留，空欄位均分剩餘比例使加總為 100%"):
                                    auto_fill_region_remainder("rad_", st.session_state.get("_rad_region_list", REGIONS_ORDER))
                                    st.rerun()
                            with btn_col2:
                                if st.button("清空數值", key="rad_clear_btn", help="清空所有區域比例"):
                                    clear_region_values("rad_", st.session_state.get("_rad_region_list", REGIONS_ORDER))
                                    st.rerun()
                        else:
                            region_shares_rad = None

                    if not is_nat and len(regs) >= 2 and not use_date_segments:
                        _rp = _render_region_period_ui("rad_", regs, start_date, end_date)
                        if _rp:
                            region_periods["全家廣播"] = _rp
                    config["全家廣播"] = {"is_national": is_nat, "regions": regs, "sec_shares": sec_shares, "share": _plat_share("rad_share", _active_share_keys()), "region_shares": region_shares_rad}

        if is_fv:
            with m2:
                st.markdown("#### 📺 新鮮視")
                
                # 修改：移除預設值參數，完全依賴 key
                is_nat = st.checkbox("全省聯播", key="fv_nat")
                regs = ["全省"] if is_nat else st.multiselect("區域", REGIONS_ORDER, key="fv_reg")
                if not is_nat and len(regs) == 6:
                    is_nat = True
                    regs = ["全省"]
                    st.info("✅ 已選滿6區，自動轉為全省聯播")
                
                # 修改：移除預設值參數
                secs = _fv_secs_input("fv_sec")   # 12-15：新鮮視可自填秒數（如 83 秒）
                st.number_input("預算 %", 0, 100, step=1, key="fv_share", on_change=on_slider_change, args=("fv_share",))
                _plat_amt_input("fv_share")
                
                sorted_secs = sorted(secs)
                if sorted_secs:
                    keys_to_check = [f"fs_{s}" for s in sorted_secs]
                    if any(k not in st.session_state for k in keys_to_check):
                        st.session_state.pop("_fs_manual", None)
                        default_val = 100 // len(sorted_secs)
                        for i, s in enumerate(sorted_secs):
                            k = f"fs_{s}"
                            if i == len(sorted_secs) - 1:
                                st.session_state[k] = 100 - (default_val * (len(sorted_secs)-1))
                            else:
                                st.session_state[k] = default_val
                    
                    sec_shares = {}
                    for s in sorted_secs:
                        st.number_input(
                            f"{s}秒 %", 0, 100, step=1,
                            key=f"fs_{s}",
                            on_change=on_sec_slider_change,
                            args=("fs_", s, sorted_secs)
                        )
                        sec_shares[s] = st.session_state[f"fs_{s}"]
                    _warn_share_total([f"fs_{x}" for x in sorted_secs], "秒數")

                    region_share_regions_fv = REGIONS_ORDER if is_nat else regs
                    with st.expander("📍 自訂區域比例", expanded=False):
                        use_region_share_fv = st.checkbox("啟用自訂區域比例", key="fv_use_region_share", help="可依所選區域調整預算分配比例；全省時最低比例用全省計價，其餘用各區計價。格子一開始為空，可輸入加重區域後按「填完加重區域，均分剩餘」。")
                        if use_region_share_fv:
                            pending_key_fv = "_fv_region_pending"
                            if pending_key_fv in st.session_state:
                                pending_fv = st.session_state[pending_key_fv]
                                for r in region_share_regions_fv:
                                    st.session_state[f"fv_region_{r}"] = pending_fv.get(r, "")
                                del st.session_state[pending_key_fv]
                                st.session_state["fv_region_src"] = "pct"   # 按鈕改的是 %，以 % 為準
                                st.session_state.pop("fv_region_manual", None)
                            keys_region_fv = [f"fv_region_{r}" for r in region_share_regions_fv]
                            if any(k not in st.session_state for k in keys_region_fv):
                                for k in keys_region_fv:
                                    st.session_state[k] = ""
                            st.session_state["_fv_region_list"] = region_share_regions_fv
                            region_shares_fv = _region_share_inputs("fv_", region_share_regions_fv, total_budget_input * _plat_share("fv_share", _active_share_keys()) / 100.0)
                            btn_col1_fv, btn_col2_fv = st.columns(2)
                            with btn_col1_fv:
                                if st.button("填完加重區域，均分剩餘", key="fv_auto_fill_btn", help="已填的區域保留，空欄位均分剩餘比例使加總為 100%"):
                                    auto_fill_region_remainder("fv_", st.session_state.get("_fv_region_list", REGIONS_ORDER))
                                    st.rerun()
                            with btn_col2_fv:
                                if st.button("清空數值", key="fv_clear_btn", help="清空所有區域比例"):
                                    clear_region_values("fv_", st.session_state.get("_fv_region_list", REGIONS_ORDER))
                                    st.rerun()
                        else:
                            region_shares_fv = None

                    if not is_nat and len(regs) >= 2 and not use_date_segments:
                        _rp = _render_region_period_ui("fv_", regs, start_date, end_date)
                        if _rp:
                            region_periods["新鮮視"] = _rp
                    config["新鮮視"] = {"is_national": is_nat, "regions": regs, "sec_shares": sec_shares, "share": _plat_share("fv_share", _active_share_keys()), "region_shares": region_shares_fv}

        if is_cf:
            with m3:
                st.markdown("#### 🛒 萬家福．樂家康")
                # 修改：移除預設值參數
                secs = st.multiselect("秒數", DURATIONS, key="cf_sec")
                st.number_input("預算 %", 0, 100, step=1, key="cf_share", on_change=on_slider_change, args=("cf_share",))
                _plat_amt_input("cf_share")
                
                sorted_secs = sorted(secs)
                if sorted_secs:
                    keys_to_check = [f"cs_{s}" for s in sorted_secs]
                    if any(k not in st.session_state for k in keys_to_check):
                        st.session_state.pop("_cs_manual", None)
                        default_val = 100 // len(sorted_secs)
                        for i, s in enumerate(sorted_secs):
                            k = f"cs_{s}"
                            if i == len(sorted_secs) - 1:
                                st.session_state[k] = 100 - (default_val * (len(sorted_secs)-1))
                            else:
                                st.session_state[k] = default_val
                    
                    sec_shares = {}
                    for s in sorted_secs:
                        st.number_input(
                            f"{s}秒 %", 0, 100, step=1,
                            key=f"cs_{s}", 
                            on_change=on_sec_slider_change, 
                            args=("cs_", s, sorted_secs)
                        )
                        sec_shares[s] = st.session_state[f"cs_{s}"]
                    _warn_share_total([f"cs_{x}" for x in sorted_secs], "秒數")
                
                    config["家樂福"] = {"regions": ["全省"], "sec_shares": sec_shares, "share": _plat_share("cf_share", _active_share_keys())}

        # 全民健康視（12-15）：不進 config（回饋／加贈／各平台走期都不含），算好後另加一列
        hv_cfg = None
        if is_hv:
            import health_cue as _hc
            import health_mix as _hm
            from data_loader import load_health_pricing_from_cloud
            _hv_pricing = load_health_pricing_from_cloud(GSHEET_SHARE_URL) or _hc.DEFAULT_PRICING
            _hv_secs = sorted(_hv_pricing)
            if st.session_state.get("hv_sec") not in _hv_secs:
                st.session_state["hv_sec"] = 15 if 15 in _hv_secs else _hv_secs[0]
            st.markdown("#### 🏥 全民健康視")
            h1, h2, h3 = st.columns(3)
            h1.selectbox("秒數", _hv_secs, key="hv_sec", format_func=lambda x: f"{x}秒")
            h2.number_input("預算 %", 0, 100, step=1, key="hv_share", on_change=on_slider_change, args=("hv_share",))
            _plat_amt_input("hv_share", h2)
            h3.radio("執行日", _hm.DAYS_OPTIONS, key="hv_days", horizontal=True)
            _hv_net = total_budget_input * _plat_share("hv_share", _active_share_keys()) / 100.0
            if _hv_net > 0:
                _c = _hc.calc(st.session_state.hv_sec, _hv_net, _hv_pricing)
                st.caption(f"實收 ${_c['net']:,} → 曝光 **{_c['impressions']:,}** 次、定價 ${_c['list']:,}"
                           "（CUE 上檔次欄寫曝光次數，每日格子寫執行日）")
                hv_cfg = {"seconds": st.session_state.hv_sec, "net": _hv_net, "days": st.session_state.hv_days,
                          "pricing": _hv_pricing}
            else:
                st.caption("預算 % 填大於 0 才會排進 CUE。")
            if not config:
                st.info("這裡需要至少一個門市平台（全家廣播／新鮮視／萬家福．樂家康）。"
                        + ("只交換健康視請在上方「交換內容」選「只有全民健康視」。" if is_barter_contract else "只排健康視請用「健康視單排」。"))

        # 萬家福手推車（12-22，cart_media.py）：每家填專案價、另加在總預算上（12-23 cart_paid.py）；滿 75 萬贈送（cart_gift.py）
        cart_cfg = None
        if is_cart:
            import cart_media as _cm
            st.markdown("#### 🛒 萬家福手推車")
            k1, k2 = st.columns(2)
            k1.number_input("店數（收費）", 0, 30, step=1, key="cart_n", help="一間店 100 台起；店名還沒確定可空白，CUE 上顯示 XX店，之後再補。只排滿額贈送就填 0。")
            k2.radio("執行月數（從上掛日起算）", _cm.MONTHS, key="cart_months", horizontal=True, format_func=lambda m: f"{m} 個月")
            _cart_stores = []
            for _i in range(int(st.session_state.get("cart_n") or 0)):
                c1_, c2_, c3_ = st.columns([3, 1, 2])
                c1_.text_input(f"第 {_i + 1} 家店名", key=f"cart_store_{_i}", placeholder="可空白，之後補")
                c2_.selectbox("台數", _cm.TIERS, key=f"cart_qty_{_i}", format_func=lambda q: f"{q} 台")
                _q = st.session_state.get(f"cart_qty_{_i}") or 100
                c3_.markdown(f"專案價（＝定價）  \n**${_cm.price(_q):,}**")   # 12-23 Jonathan：100 台 6 萬，定價＝實收，不給改
                _cart_stores.append((st.session_state.get(f"cart_store_{_i}") or "", _q, _cm.price(_q)))
            _cf_budget = total_budget_input * _plat_share("cf_share", _active_share_keys()) / 100.0 if is_cf else 0
            _cart_gift = []
            import cart_gift as _cg
            if _cf_budget >= _cm.GIFT_THRESHOLD:
                if st.checkbox(f"萬家福預算 {_cf_budget:,.0f} 已達 75 萬：送手推車 {_cg.TOTAL} 台（只製作一次）", key="cart_gift"):
                    g1, g2 = st.columns(2)
                    g1.radio("贈送執行月數（從上掛日起算）", _cg.MONTHS, key="cart_gift_months", horizontal=True,
                             format_func=lambda m: f"{m} 個月", help="原 75 萬走三個月＝每月 200 台（2 間）；客戶要一或兩個月做完也可以。")
                    g2.number_input("分幾家店", 1, _cg.MAX_STORES, step=1, key="cart_gift_n",
                                    help="六家各 100 台，或一家 600 台都可以；店名都空白時 CUE 合併成一列。")
                    _gn = int(st.session_state.get("cart_gift_n") or _cg.MAX_STORES)
                    if st.session_state.get("cart_gift_nprev") != _gn:      # 店數一改，台數重新平分
                        for _i, _q in enumerate(_cg.even_split(_gn)):
                            st.session_state[f"cart_gift_qty_{_i}"] = _q
                        st.session_state["cart_gift_nprev"] = _gn
                    for _i in range(_gn):
                        c1_, c2_ = st.columns([3, 1])
                        c1_.text_input(f"贈送第 {_i + 1} 家店名", key=f"cart_gift_store_{_i}", placeholder="可空白，之後補")
                        c2_.selectbox("台數", _cg.QTY_OPTIONS, key=f"cart_gift_qty_{_i}", format_func=lambda q: f"{q} 台")
                        _cart_gift.append((st.session_state.get(f"cart_gift_store_{_i}") or "", st.session_state.get(f"cart_gift_qty_{_i}") or 100))
                    _gsum = sum(q for _s, q in _cart_gift)
                    _gm = int(st.session_state.get("cart_gift_months") or _cg.DEFAULT_MONTHS)
                    if _gsum != _cg.TOTAL:
                        st.warning(f"贈送台數合計 {_gsum} 台，應為 {_cg.TOTAL} 台。")
                    else:
                        st.caption(f"共 {_cg.TOTAL} 台、製作一次" + (f"，每月 {_cg.TOTAL // _gm} 台" if _gm > 1 else "，一個月內執行完畢") + "。")
            else:
                st.caption(f"萬家福．樂家康預算達 75 萬可送手推車 {_cg.TOTAL} 台；目前 {_cf_budget:,.0f}。")
            if _cart_stores or _cart_gift:
                cart_cfg = {"stores": _cart_stores, "gift": _cart_gift, "months": st.session_state.get("cart_months") or 2,
                            "gift_months": st.session_state.get("cart_gift_months") or 3}
                _cart_net = sum(int(_n or 0) for _s, _c, _n in _cart_stores)
                st.caption(f"手推車收費 ${_cart_net:,}（定價＝實收，每 100 台 {_cm.PRICE_PER_100:,}）另外加在總預算上"
                           f"（CUE 專案價合計＝{total_budget_input:,.0f}＋{_cart_net:,}）"
                           + ("；滿額贈送寫「贈送」。" if _cart_gift else "。"))
            else:
                st.caption("店數填 1 以上（或勾滿額贈送）才會排進 CUE。")

        # 12-23：一般CUE 套 2008／凱絡版面 → 全家只能全省、不放健康視／手推車
        import general_agency as _ga
        _is_ag = _ga.is_agency_format(format_type)
        if _is_ag and config:
            _agp = _ga.config_problems(config)
            if hv_cfg or cart_cfg:
                _agp.append("2008／凱絡格式只能排全家廣播、新鮮視、萬家福．樂家康；請取消全民健康視／萬家福手推車，或改用東吳／聲活／鉑霖格式。")
            for _t in _agp:
                st.error(_t)
            if _agp:
                config = {}

        # --- 運算與輸出邏輯 ---
        if config:
            _plat_medias = list(config) + (["全民健康視"] if hv_cfg else [])   # 12-22：健康視也可以有自己的走期
            _plat_periods = (_render_platform_period_ui(_plat_medias, start_date, end_date)
                             if len(_plat_medias) >= 2 and not use_date_segments else {})
            _hv_period = _plat_periods.pop("全民健康視", None)
            # 檔次依「執行天數」計算；若有分段則產出後再展開為完整日曆（未執行日填 0）
            # 交換合約：檔次依定價計算（use_list_price_for_spots=True），且不套用回饋
            rows, total_list_accum, logs = calculate_plan_data(config, total_budget_input, active_days, PRICING_DB, SEC_FACTORS, STORE_COUNTS_NUM, REGIONS_ORDER, use_list_price_for_spots=is_barter_contract)
            if use_date_segments and segments:
                for row in rows:
                    row["schedule"] = expand_schedule_to_calendar(row["schedule"], segments, start_date, end_date)
            # 回饋贈檔：最多三種回饋並存，每種可獨立選擇要/不要（交換合約不提供回饋）
            qual = get_rebate_qualification_detail(config, total_budget_input, active_days) if not is_barter_contract else {}
            _proj_nego = project_negotiation_platforms(config, total_budget_input) if not is_barter_contract else []
            if _proj_nego:   # 主管 11/26 Q1：100 萬以上專案談，不給預設回饋
                st.info(f"💼 {'、'.join(_proj_nego)} 全省預算達 100 萬以上，依回饋比例表為**專案洽談**，系統不自動給回饋；需要回饋請由主管在「加贈回饋 %」設定。")
            apply_nat_rad = False
            rebate_nat_destination = None
            apply_nat_cf = False
            apply_region_rad = False
            rebate_region_destination = None
            if not is_barter_contract:
                # 回饋 1：全省全家廣播達標 → 可選「全省全家預算×% 回饋全家」或「回饋家樂福」
                if qual.get("nat_rad"):
                    apply_nat_rad = st.checkbox(
                        "套用「全省全家廣播達標」回饋",
                        value=st.session_state.get("apply_nat_rad_rebate", True),
                        key="apply_nat_rad_rebate",
                        help="依全省全家廣播預算×回饋% 回饋到全家廣播或萬家福．樂家康（下方擇一）。",
                    )
                    if apply_nat_rad:
                        rebate_nat_destination = st.radio(
                            "回饋到",
                            options=["全家廣播", "家樂福"],
                            index=0,
                            key="rebate_nat_destination",
                            horizontal=True,
                            format_func=lambda m: "萬家福．樂家康" if m == "家樂福" else m,
                            help="可選擇依該預算×% 回饋在「全省全家廣播」或「全省萬家福．樂家康」。",
                        )
                else:
                    for k in ("apply_nat_rad_rebate", "rebate_nat_destination"):
                        if k in st.session_state:
                            del st.session_state[k]
                # 回饋 2：家樂福達標 → 家樂福預算×% 回饋家樂福（與回饋1可併存）
                if qual.get("nat_cf"):
                    apply_nat_cf = st.checkbox(
                        "套用「萬家福．樂家康達標」回饋",
                        value=st.session_state.get("apply_nat_cf_rebate", True),
                        key="apply_nat_cf_rebate",
                        help="依萬家福．樂家康預算×回饋% 回饋到全省萬家福．樂家康。可與「全省全家達標→萬家福．樂家康」併存。",
                    )
                else:
                    if "apply_nat_cf_rebate" in st.session_state:
                        del st.session_state["apply_nat_cf_rebate"]
                # 回饋 3：單區全家達標 → 選回饋顯示區域
                if qual.get("region_rad"):
                    apply_region_rad = st.checkbox(
                        "套用「單區全家廣播達標」回饋",
                        value=st.session_state.get("apply_region_rad_rebate", True),
                        key="apply_region_rad_rebate",
                        help="單區達標僅能回饋單區全家廣播，可選擇要顯示在哪一區。",
                    )
                    if apply_region_rad:
                        region_options = ["北區", "桃竹苗", "中區", "雲嘉南"]
                        idx_opt = 0
                        if st.session_state.get("rebate_region_destination") in region_options:
                            idx_opt = region_options.index(st.session_state["rebate_region_destination"])
                        rebate_region_destination = st.selectbox(
                            "回饋顯示區域",
                            options=region_options,
                            index=idx_opt,
                            key="rebate_region_destination",
                            help="可選擇要顯示在北區/桃竹苗/中區/雲嘉南哪一區，不必與購買區域相同。",
                        )
                else:
                    for k in ("apply_region_rad_rebate", "rebate_region_destination"):
                        if k in st.session_state:
                            del st.session_state[k]
            rebate_result = compute_rebate_rows(
                config, total_budget_input, active_days, rows, PRICING_DB, SEC_FACTORS, STORE_COUNTS_NUM, REGIONS_ORDER,
                apply_nat_rad=apply_nat_rad, rebate_nat_destination=rebate_nat_destination,
                apply_nat_cf=apply_nat_cf,
                apply_region_rad=apply_region_rad, rebate_region_destination=rebate_region_destination,
            ) if not is_barter_contract else []
            if isinstance(rebate_result, tuple):
                rebate_inserts, rebate_logs = rebate_result
            else:
                rebate_inserts = rebate_result
                rebate_logs = []
            rebate_summary = get_rebate_summary_text(
                rebate_inserts, config=config, total_budget=total_budget_input, active_days=active_days,
                qual=qual, apply_nat_rad=apply_nat_rad, rebate_nat_destination=rebate_nat_destination,
                apply_nat_cf=apply_nat_cf, apply_region_rad=apply_region_rad, rebate_region_destination=rebate_region_destination,
            )
            if not is_barter_contract:
                apply_rebate = st.checkbox("套用回饋贈檔", value=st.session_state.get("apply_rebate", False), key="apply_rebate", help="勾選後，表內會顯示符合門檻的回饋贈檔列。")
            else:
                apply_rebate = False
            if rebate_summary and not is_barter_contract:
                st.caption(f"📌 **本次可回饋：** {rebate_summary}")
            if not is_barter_contract:   # 第二階段 2-1：加碼優惠提示（主管 LINE）
                try:
                    _hints = upsell_hints(config, total_budget_input, rows)
                except TypeError:   # Cloud 推版後可能沿用舊 pitch（無 rows 參數）→ 不帶檔數，避免整頁錯誤（11/27 業務回報）
                    _hints = upsell_hints(config, total_budget_input)
                for _h in _hints:
                    st.info(f"💡 **加碼提示**：{_h}")
            # 主管加贈回饋：僅主管可填 %，回饋金額可任意分配至平台／區域／秒數（仿 3. 媒體投放設定，無自訂區域比例）
            bonus_pct_val = None
            bonus_config = {}
            _is_sup = bool(st.session_state.get("is_supervisor"))
            if not is_barter_contract:   # 第二階段 2-5：業務也可填，存檔後送主管核准（主管 11/26 Q3）
                bonus_input = st.number_input("加贈回饋 %（主管）" if _is_sup else "申請加贈回饋 %（需主管核准）", min_value=0, max_value=100, value=st.session_state.get("bonus_rebate_pct", 0) or 0, step=1, key="bonus_rebate_pct",
                                              help="例如廣告預算 100 萬、回饋 5% → 5 萬元可於下方自由分配至平台、區域、秒數及比重。"
                                                   + ("" if _is_sup else "業務填寫後存檔會標「待主管核准」，核准前不能送出訂檔。"))
                if bonus_input and bonus_input > 0:
                    bonus_pct_val = int(bonus_input)
                    rebate_budget = int(round(total_budget_input * bonus_pct_val / 100.0))
                    st.caption(f"💰 **加贈回饋金額：${rebate_budget:,}**（可於下方分配至平台／區域／秒數）")
                    if not _is_sup:
                        st.text_input("申請理由（給主管看）", key="gift_reason", placeholder="例：年底掃單，客戶承諾 1 月續約；100 萬以上專案洽談")

                    # 主管回饋分配 UI：仿「3. 媒體投放設定」，無自訂區域比例
                    def bonus_on_media_change():
                        st.session_state.pop("_bonus_share_manual", None)
                        active = []
                        if st.session_state.get("bonus_cb_rad"): active.append("bonus_rad_share")
                        if st.session_state.get("bonus_cb_fv"): active.append("bonus_fv_share")
                        if st.session_state.get("bonus_cb_cf"): active.append("bonus_cf_share")
                        if not active: return
                        share = 100 // len(active)
                        for key in active: st.session_state[key] = share
                        rem = 100 - sum([st.session_state[k] for k in active])
                        st.session_state[active[0]] += rem

                    def bonus_on_slider_change(changed_key):
                        keys = [k for cb, k in (("bonus_cb_rad", "bonus_rad_share"), ("bonus_cb_fv", "bonus_fv_share"),
                                                ("bonus_cb_cf", "bonus_cf_share")) if st.session_state.get(cb)]
                        _rebalance_shares(keys, changed_key, "_bonus_share_manual")

                    def bonus_on_sec_slider_change(media_prefix, changed_sec, all_secs):
                        for s_ in all_secs:
                            st.session_state.setdefault(f"{media_prefix}{s_}", 0)
                        _rebalance_shares([f"{media_prefix}{s_}" for s_ in all_secs], f"{media_prefix}{changed_sec}",
                                          f"_{media_prefix}manual")

                    st.markdown("#### 主管回饋分配（平台／區域／秒數／比重）")
                    b_cb1, b_cb2, b_cb3 = st.columns(3)
                    is_b_rad = b_cb1.checkbox("全家廣播", key="bonus_cb_rad", on_change=bonus_on_media_change)
                    is_b_fv = b_cb2.checkbox("新鮮視", key="bonus_cb_fv", on_change=bonus_on_media_change)
                    is_b_cf = b_cb3.checkbox("萬家福．樂家康", key="bonus_cb_cf", on_change=bonus_on_media_change)

                    b_m1, b_m2, b_m3 = st.columns(3)
                    if is_b_rad:
                        with b_m1:
                            st.markdown("##### 📻 全家廣播")
                            is_b_nat_rad = st.checkbox("全省聯播", key="bonus_rad_nat")
                            b_regs_rad = ["全省"] if is_b_nat_rad else st.multiselect("區域", REGIONS_ORDER, key="bonus_rad_reg")
                            if not is_b_nat_rad and len(b_regs_rad) == 6:
                                b_regs_rad = ["全省"]
                                st.info("✅ 已選滿6區，視為全省")
                            b_secs_rad = st.multiselect("秒數", DURATIONS, key="bonus_rad_sec")
                            st.number_input("預算 %", 0, 100, step=1, key="bonus_rad_share", on_change=bonus_on_slider_change, args=("bonus_rad_share",))
                            sorted_b_secs_rad = sorted(b_secs_rad)
                            if sorted_b_secs_rad:
                                for k in [f"bonus_rs_{s}" for s in sorted_b_secs_rad]:
                                    if k not in st.session_state:
                                        default_val = 100 // len(sorted_b_secs_rad)
                                        for i, s in enumerate(sorted_b_secs_rad):
                                            kk = f"bonus_rs_{s}"
                                            st.session_state[kk] = 100 - (default_val * (len(sorted_b_secs_rad) - 1)) if i == len(sorted_b_secs_rad) - 1 else default_val
                                        break
                                b_sec_shares_rad = {}
                                for s in sorted_b_secs_rad:
                                    st.number_input(f"{s}秒 %", 0, 100, step=1, key=f"bonus_rs_{s}", on_change=bonus_on_sec_slider_change, args=("bonus_rs_", s, sorted_b_secs_rad))
                                    b_sec_shares_rad[s] = st.session_state.get(f"bonus_rs_{s}", 0)
                                bonus_config["全家廣播"] = {"is_national": is_b_nat_rad, "regions": b_regs_rad if b_regs_rad else ["全省"], "sec_shares": b_sec_shares_rad, "share": st.session_state.get("bonus_rad_share", 0)}
                    if is_b_fv:
                        with b_m2:
                            st.markdown("##### 📺 新鮮視")
                            is_b_nat_fv = st.checkbox("全省聯播", key="bonus_fv_nat")
                            b_regs_fv = ["全省"] if is_b_nat_fv else st.multiselect("區域", REGIONS_ORDER, key="bonus_fv_reg")
                            if not is_b_nat_fv and len(b_regs_fv) == 6:
                                b_regs_fv = ["全省"]
                                st.info("✅ 已選滿6區，視為全省")
                            b_secs_fv = _fv_secs_input("bonus_fv_sec")
                            st.number_input("預算 %", 0, 100, step=1, key="bonus_fv_share", on_change=bonus_on_slider_change, args=("bonus_fv_share",))
                            sorted_b_secs_fv = sorted(b_secs_fv)
                            if sorted_b_secs_fv:
                                for k in [f"bonus_fs_{s}" for s in sorted_b_secs_fv]:
                                    if k not in st.session_state:
                                        default_val = 100 // len(sorted_b_secs_fv)
                                        for i, s in enumerate(sorted_b_secs_fv):
                                            kk = f"bonus_fs_{s}"
                                            st.session_state[kk] = 100 - (default_val * (len(sorted_b_secs_fv) - 1)) if i == len(sorted_b_secs_fv) - 1 else default_val
                                        break
                                b_sec_shares_fv = {}
                                for s in sorted_b_secs_fv:
                                    st.number_input(f"{s}秒 %", 0, 100, step=1, key=f"bonus_fs_{s}", on_change=bonus_on_sec_slider_change, args=("bonus_fs_", s, sorted_b_secs_fv))
                                    b_sec_shares_fv[s] = st.session_state.get(f"bonus_fs_{s}", 0)
                                bonus_config["新鮮視"] = {"is_national": is_b_nat_fv, "regions": b_regs_fv if b_regs_fv else ["全省"], "sec_shares": b_sec_shares_fv, "share": st.session_state.get("bonus_fv_share", 0)}
                    if is_b_cf:
                        with b_m3:
                            st.markdown("##### 🛒 萬家福．樂家康")
                            b_secs_cf = st.multiselect("秒數", DURATIONS, key="bonus_cf_sec")
                            st.number_input("預算 %", 0, 100, step=1, key="bonus_cf_share", on_change=bonus_on_slider_change, args=("bonus_cf_share",))
                            sorted_b_secs_cf = sorted(b_secs_cf)
                            if sorted_b_secs_cf:
                                for k in [f"bonus_cs_{s}" for s in sorted_b_secs_cf]:
                                    if k not in st.session_state:
                                        default_val = 100 // len(sorted_b_secs_cf)
                                        for i, s in enumerate(sorted_b_secs_cf):
                                            kk = f"bonus_cs_{s}"
                                            st.session_state[kk] = 100 - (default_val * (len(sorted_b_secs_cf) - 1)) if i == len(sorted_b_secs_cf) - 1 else default_val
                                        break
                                b_sec_shares_cf = {}
                                for s in sorted_b_secs_cf:
                                    st.number_input(f"{s}秒 %", 0, 100, step=1, key=f"bonus_cs_{s}", on_change=bonus_on_sec_slider_change, args=("bonus_cs_", s, sorted_b_secs_cf))
                                    b_sec_shares_cf[s] = st.session_state.get(f"bonus_cs_{s}", 0)
                                bonus_config["家樂福"] = {"regions": ["全省"], "sec_shares": b_sec_shares_cf, "share": st.session_state.get("bonus_cf_share", 0)}

            # 業務加贈檔次（＝第 3 期檔次調整，共用 bonus_adjust）：同平台、同秒數、同區域可加「加贈」列，預算不變
            custom_bonus_config = render_bonus_ui(rows, start_date, end_date, REGIONS_ORDER, key_prefix="")

            # 合併回饋與加贈：兩者皆依「原始 rows」的 index；同一 index 先插門檻回饋再插業務加贈、主管加贈
            all_inserts = []
            bonus_rebate_logs = []
            if apply_rebate and rebate_inserts:
                all_inserts.extend(rebate_inserts)
            if custom_bonus_config:
                custom_inserts, _ = compute_custom_bonus_rows(rows, custom_bonus_config, start_date, end_date, PRICING_DB, SEC_FACTORS, STORE_COUNTS_NUM, REGIONS_ORDER)
                if custom_inserts:
                    all_inserts.extend(custom_inserts)
            if bonus_pct_val is not None and bonus_pct_val > 0 and bonus_config:
                rebate_budget = int(round(total_budget_input * bonus_pct_val / 100.0))
                bonus_inserts, bonus_rebate_logs = compute_bonus_rebate_rows_from_allocation(bonus_config, rebate_budget, active_days, rows, PRICING_DB, SEC_FACTORS, STORE_COUNTS_NUM, REGIONS_ORDER)
                if bonus_inserts:
                    all_inserts.extend(bonus_inserts)
            if all_inserts:
                # 排序：同 index 時 門檻回饋(0) -> 業務加贈(1) -> 主管加贈(2)
                all_inserts.sort(key=lambda x: (x[0], 0 if (x[1].get("is_rebate") and not x[1].get("is_bonus_rebate")) else (1 if x[1].get("is_custom_bonus") else 2)))
                rows = merge_rebate_into_rows(rows, all_inserts)
            if use_date_segments and segments:
                for row in rows:
                    if (row.get("is_rebate") or row.get("is_custom_bonus")) and "schedule" in row:
                        row["schedule"] = expand_schedule_to_calendar(row["schedule"], segments, start_date, end_date)
            _merge_platform_periods(region_periods, _plat_periods, rows)
            if region_periods:
                apply_region_periods(rows, region_periods, start_date, end_date)
            rows_core = rows   # 不含健康視：效益說明、加贈群組用
            if hv_cfg:
                _hv_row = _hm.make_row(hv_cfg["seconds"], hv_cfg["net"], total_days, hv_cfg["days"], hv_cfg["pricing"])
                if _hv_period:
                    import health_period as _hp
                    _hp.apply(_hv_row, start_date, end_date, _hv_period)
                rows = rows + [_hv_row]
                total_list_accum += _hv_row["rate_display"]
            if cart_cfg:
                import cart_media as _cm
                import cart_gift as _cg
                import cart_paid as _cpd
                _cart_rows = (_cpd.make_rows(cart_cfg["stores"], cart_cfg["months"], total_days)
                              + _cg.make_rows(cart_cfg["gift"], cart_cfg.get("gift_months") or 3, total_days))
                rows = rows + _cart_rows
                total_list_accum += sum(r["rate_display"] for r in _cart_rows)
                final_budget_val = final_budget_val + _cpd.paid_total(_cart_rows)   # 手推車金額另加在總預算上（12-23）
            prod_cost = prod_cost_input 
            vat = _round_half_up((final_budget_val + (prod_cost or 0)) * 0.05)   # 製作費也課稅（同簡易模式、鉑霖樣張）
            grand_total = final_budget_val + (prod_cost or 0) + vat
            
            p_str = f"{'、'.join([f'{s}秒' for s in sorted(list(set(r['seconds'] for r in rows if not r.get('is_cart'))))])} {product_name}"
            _cue_live = st.session_state.get("cue_live_update_remarks", True)
            _sig = st.session_state.get("cue_sign_deadline", datetime.now().date())
            _bill = st.session_state.get("cue_billing_month") or _rd.billing_month(end_date)
            _pay = st.session_state.get("cue_payment_date") or _rd.payment_date(end_date)
            if isinstance(_sig, datetime):
                _sig = _sig.date() if hasattr(_sig, "date") else _sig
            if isinstance(_pay, datetime):
                _pay = _pay.date() if hasattr(_pay, "date") else _pay
            if _cue_live:
                rem = get_remarks_text(_sig, _bill, _pay)
            else:
                _rem_raw = (st.session_state.get("cue_remarks_text", "") or "").strip().split("\n")
                rem = [line.strip() for line in _rem_raw if line.strip()]
                if not rem:
                    rem = get_remarks_text(_sig, _bill, _pay)
            if net_terms:
                rem = apply_cash_discount(rem, net_terms[1])
            if hv_cfg:
                rem = _hm.add_remarks(rem, rows)
            _gift = _current_gift(bonus_pct_val)   # 第二階段 2-5：加贈申請狀態
            _gift_rem = pending_remark(_gift)
            if _gift_rem:
                rem = list(rem) + [_gift_rem]
                st.warning(f"🎁 {_gift_rem.lstrip('※')}" + ("　申請理由：" + _gift["reason"] if _gift.get("reason") else ""))
            sign_deadline = _sig
            billing_month = _bill
            payment_date = _pay

            # 顯示運算邏輯（含回饋檔次計算、主管額外回饋計算）
            render_logic_panel(logs, use_list_price_for_spots=is_barter_contract, rebate_logs=rebate_logs if not is_barter_contract else [], bonus_rebate_logs=bonus_rebate_logs)
            _render_benefit_panel(rows_core, active_days, final_budget_val - (_cpd.paid_total(rows) if cart_cfg else 0), start_date, end_date, grand_total, client_name, product_name)

            st.markdown("---")
            st.subheader("📄 CUE 表預覽")

            # 檔名比照簡易模式：MMDD 客戶 平台(秒數) N萬專案-業務
            _sales_nick = SALES_MAP.get(sales_person, sales_person) if sales_person else ""
            def _cue_fn(_rows, ext, seg_label=""):
                return build_cue_filename(client_name, _rows, final_budget_val, _sales_nick, ext=ext, seg_label=seg_label)

            _cue_def_s = st.session_state.get("cue_sign_deadline", datetime.now().date())
            if isinstance(_cue_def_s, datetime):
                _cue_def_s = _cue_def_s.date() if hasattr(_cue_def_s, "date") else _cue_def_s

            _gen_extra = []   # 分波段各波下載（第 5 期：存檔後在存檔區下載）
            if use_date_segments and segments and len(segments) > 1 and not _is_ag:
                # 各波金額：照該波實際檔次分（同存檔 split_waves；原本每波都印整檔實收，業務排虹牌六波出錯 12-17）
                # 六波放同一個 Excel（每波一個分頁），存檔／Ragic 附件也是這份（原本只存第 1 波）
                import month_split as _ms
                import cue_store as _cst0
                from excel_renderer import render_excel_into as _rei
                import openpyxl as _oxl
                _wv_net = [sum(r["net"] for r in w["rows"]) for w in _cst0.split_waves(
                    _cst0.scale_net(_cst0.norm_general_rows(rows), int(final_budget_val)), start_date, segments)]
                _wv_days = [(e - s).days + 1 for s, e in segments]
                _wv_prod = _ms.month_amounts(prod_cost or 0, [d / sum(_wv_days) for d in _wv_days])
                _wb_all = _oxl.Workbook()
                _wb_all.remove(_wb_all.active)
                for i, (seg_start, seg_end) in enumerate(segments):
                    seg_rem = _get_cue_segment_rem(i, seg_end, _cue_def_s)
                    if net_terms:
                        seg_rem = apply_cash_discount(seg_rem, net_terms[1])
                    if hv_cfg:
                        seg_rem = _hm.add_remarks(seg_rem, rows)
                    if _gift_rem:
                        seg_rem = list(seg_rem) + [_gift_rem]
                    seg_days = (seg_end - seg_start).days + 1
                    segment_rows, _ps, _ls = _ms.split_rows(rows, (seg_start - start_date).days, seg_days,
                                                            seg_days / sum(_wv_days))
                    seg_budget, seg_prod = int(_wv_net[i]), int(_wv_prod[i])
                    seg_list = int(round(total_list_accum * _ls)) if total_list_accum else total_list_accum
                    seg_grand = seg_budget + seg_prod + _round_half_up((seg_budget + seg_prod) * 0.05)
                    html_seg = generate_html_preview(segment_rows, seg_days, seg_start, seg_end, client_name, client_tax_id, p_str, format_type, seg_rem, seg_list, seg_grand, seg_budget, seg_prod, net_terms=net_terms)
                    with st.expander(f"波段 {i+1}：{seg_start} ~ {seg_end}（專案價 ${seg_budget:,}）", expanded=(i == 0)):
                        if isinstance(html_seg, list):
                            for idx, one_html in enumerate(html_seg):
                                st.caption(f"第 {idx+1} 頁")
                                st.components.v1.html(one_html, height=500, scrolling=True)
                        else:
                            st.components.v1.html(html_seg, height=500, scrolling=True)
                        xlsx_seg = generate_excel_from_scratch(format_type, seg_start, seg_end, client_name, client_tax_id, product_name, segment_rows, seg_rem, seg_budget, seg_prod, sales_person, seg_list, net_terms=net_terms)
                        _rei(format_type, seg_start, seg_end, client_name, client_tax_id, product_name, segment_rows, seg_rem, seg_budget, seg_prod, sales_person, seg_list, wb=_wb_all, sheet_prefix=f"波段{i+1}", net_terms=net_terms)
                        pdf_seg, _, _ = xlsx_bytes_to_pdf_bytes(xlsx_seg)
                        _gen_extra.append((f"⬇️ 波段{i+1} Excel", _cue_fn(segment_rows, "xlsx", f"波段{i+1}"), xlsx_seg, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"))
                        if pdf_seg:
                            _gen_extra.append((f"⬇️ 波段{i+1} PDF", _cue_fn(segment_rows, "pdf", f"波段{i+1}"), pdf_seg, "application/pdf"))
                st.caption(f"各波專案價合計 ${sum(int(x) for x in _wv_net):,}（＝總專案價）。存檔後下載的 Excel／PDF 是全部 {len(segments)} 波放同一個檔案（每波一個分頁）；上方也可單獨下載各波。")
                import io as _io
                _buf = _io.BytesIO()
                _wb_all.save(_buf)
                _xlsx_ragic = _buf.getvalue()
                _pdf_ragic, _, _ = xlsx_bytes_to_pdf_bytes(_xlsx_ragic)
            elif _is_ag:
                # 12-23：2008／凱絡版面（general_agency.py；報價照一般CUE，一份 Excel 每平台秒數一張）
                from agency_ui import build_agency_html as _bah
                from agency_excel import generate_agency_excel as _gae
                _ag_model = _ga.build_model(format_type, rows, int(final_budget_val), start_date, end_date,
                                            client_name, product_name, None, prod_cost)   # 備註比照代理商CUE
                st.components.v1.html(_bah(_ag_model), height=700, scrolling=True)
                xlsx_temp = _gae(_ag_model)
                pdf_bytes, method, err = xlsx_bytes_to_pdf_bytes(xlsx_temp)
                if not pdf_bytes:
                    st.warning(f"PDF 生成失敗: {err}")
                st.caption("⬇️ 下載 Excel／PDF 請到下方「☁️ 存檔到 Ragic」，存檔後即可下載。")
                _xlsx_ragic, _pdf_ragic = xlsx_temp, pdf_bytes
            else:
                # 單一預覽與下載（無分波段或僅一波段）
                import period_split as _psp
                _psp.set(bool(st.session_state.get("roll_months")) and total_days > 31)
                html_preview = generate_html_preview(rows, total_days, start_date, end_date, client_name, client_tax_id, p_str, format_type, rem, total_list_accum, grand_total, final_budget_val, prod_cost, net_terms=net_terms)
                _one_sheet = bool(st.session_state.get("one_sheet_months")) and total_days > 31
                if _one_sheet:
                    import one_sheet as _os1
                    html_preview = _os1.join_html_pages(html_preview)
                if isinstance(html_preview, list):
                    for idx, one_html in enumerate(html_preview):
                        st.caption(f"第 {idx+1} 頁")
                        st.components.v1.html(one_html, height=700, scrolling=True)
                else:
                    st.components.v1.html(html_preview, height=700, scrolling=True)
                if _psp.is_rolling():   # 快取版的 key 不含拆表方式 → 起日滿月時直接算，不吃快取（12-22）
                    from excel_renderer import render_excel_into as _rei1
                    xlsx_temp = _rei1(format_type, start_date, end_date, client_name, client_tax_id, product_name, rows, rem, final_budget_val, prod_cost, sales_person, total_list_accum, net_terms=net_terms)
                else:
                    xlsx_temp = generate_excel_from_scratch(format_type, start_date, end_date, client_name, client_tax_id, product_name, rows, rem, final_budget_val, prod_cost, sales_person, total_list_accum, net_terms=net_terms)
                if _one_sheet:
                    from utils import split_period_by_months as _spm
                    xlsx_temp = _os1.stack_months(xlsx_temp, start_date, end_date, _psp.ranges(start_date, end_date))
                pdf_bytes, method, err = xlsx_bytes_to_pdf_bytes(xlsx_temp)
                if not pdf_bytes:
                    st.warning(f"PDF 生成失敗: {err}")
                st.caption("⬇️ 下載 Excel／PDF 請到下方「☁️ 存檔到 Ragic」，存檔後即可下載。")
                _xlsx_ragic, _pdf_ragic = xlsx_temp, pdf_bytes

            # Ragic 存檔（第 2 期：取代原「上傳至 Ragic」；同一份再存＝更新同一筆、版本 +1）
            import cue_store as _cst
            row_groups_upload = get_row_groups(rows_core, REGIONS_ORDER)
            _norm = _cst.scale_net(_cst.norm_general_rows(rows), int(final_budget_val))
            _waves = (_cst.split_waves(_norm, start_date, segments) if use_date_segments and segments and len(segments) > 1
                      else [{"label": "", "start": start_date, "end": end_date, "rows": _norm}])
            # 付款兌現日 → 訂檔「收款日期」預設（分波段時各波各自）
            _segrem = st.session_state.get("cue_seg_remarks") or {}
            for _i, _w in enumerate(_waves):
                _pd = (_segrem.get(_i) or _segrem.get(str(_i)) or {}).get("payment_date") if len(_waves) > 1 else st.session_state.get("cue_payment_date")
                if _pd:
                    _w["payment_date"] = _pd.date() if isinstance(_pd, datetime) else _pd
            _snap = _cst.make_snapshot(
                "一般CUE",
                {"client": client_name, "tax_id": client_tax_id, "product": product_name, "format": format_type,
                 "sales": SALES_MAP.get(sales_person, sales_person), "start": start_date, "end": end_date,
                 "budget": total_budget_input, "final": final_budget_val, "prod_cost": prod_cost_input,
                 "barter": bool(is_barter_contract)},
                _waves, customer=st.session_state.get(ragic_ui.SS_CUSTOMER),
                restore={**{k: st.session_state.get(k) for k in ("cb_hv", "hv_share", "hv_sec", "hv_days")},
                         "one_sheet_months": bool(st.session_state.get("one_sheet_months")),
                         "roll_months": bool(st.session_state.get("roll_months"))})
            if _gift:
                _snap["gift"] = _gift
            # 一般CUE 讀回沿用原本 [EXT] 還原，欄位與舊上傳一致
            _extra = {
                RAGIC_MAP['budget_raw']: total_budget_input,
                RAGIC_MAP['budget_fin']: final_budget_val,
                RAGIC_MAP['date_sign']: str(sign_deadline),
                RAGIC_MAP['bill_month']: billing_month,
                RAGIC_MAP['date_pay']: str(payment_date),
                RAGIC_MAP['platform_detail']: build_platform_detail_text(rows, config),
                RAGIC_MAP['total_spots']: int(sum((d if isinstance(d, (int, float)) else 0)
                                                  for r in rows for d in (r.get("schedule") or []))),
            }
            ragic_ui.render_save_panel(
                _snap,
                files={"xlsx": (_cue_fn(rows, "xlsx"), _xlsx_ragic),
                       "pdf": (_cue_fn(rows, "pdf"), _pdf_ragic) if _pdf_ragic else None,
                       "extra": _gen_extra},
                legacy_details=build_ragic_details_full(config, _get_ragic_extra_state(row_groups_upload)),
                extra_fields=_extra, key_prefix="gen_save")

    except Exception as e:
        st.error("程式執行發生錯誤，請聯絡開發者。")
        st.error(traceback.format_exc())

if __name__ == "__main__":
    main()

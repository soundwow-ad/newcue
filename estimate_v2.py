"""預估核算（原 estimate.py，12-29 改名讓 Cloud 免 Reboot 載入新版）：不登客戶、不存檔，用預算算檔次或用檔次算預算（spec docs/specs/預估核算.md）。

計算與一般CUE `calculator.calculate_plan_data` 相同：每檔實作價 = Net ÷ Std_Spots × 秒數係數。
純計算函式不碰 streamlit，可獨立測試；畫面在 render_estimate。
"""
import math

from calculator import _get_std_spots
from config import DURATIONS, REGIONS_ORDER
from utils import get_sec_factor, region_display
from simple_reach import compute_reach_from_rows

PLATFORMS = {"全家廣播": "全家廣播", "新鮮視": "新鮮視", "萬家福．樂家康": "家樂福",
             "全民健康視": "全民健康視"}   # 顯示名 → pricing key（健康視價格另讀 HealthPricing）
HEALTH = "全民健康視"
NATIONAL_ONLY = ("萬家福．樂家康", HEALTH)   # 只算全省、不顯示區域（12-15 Jonathan：新鮮視、全家企頻仍可選區）
NATIONAL = "全省"
MODE_BUDGET = "預算 → 檔次"
MODE_SPOTS = "檔次 → 預算"


def unit_prices(platform, region, sec, pricing_db, sec_factors):
    """回傳 (每檔實作價 float, 每檔定價 int, 超市換算比 or None)；查不到價格回 None。"""
    media = PLATFORMS.get(platform, platform)
    db = (pricing_db or {}).get(media)
    if not db:
        return None
    factor = get_sec_factor(media, sec, sec_factors)
    if media == "家樂福":
        h, s = db.get("量販_全省"), db.get("超市_全省")
        if not h:
            return None
        std = h["Std_Spots"]
        ratio = (s["Std_Spots"] / std) if s else None
        return h["Net"] / std * factor, int(h["List"] / std * factor), ratio
    if region not in db:
        return None
    is_nat = region == NATIONAL
    lst, net = db[region]
    std = _get_std_spots(db, region, is_nat, media)
    return net / std * factor, int(lst / std * factor), None


def even_spots(budget, unit_net):
    """預算 → 檔次：無條件進位、補偶數、最少 2 檔（同一般CUE）。"""
    n = math.ceil(budget / unit_net) if budget > 0 else 0
    if n % 2:
        n += 1
    return n or 2


def reach_rows(res, store_counts):
    """把一列核算結果展成一般CUE 的 rows（全省＝六區各一列，同檔次），供 compute_reach_from_rows 算曝光／人流。"""
    sc = store_counts or {}
    media = PLATFORMS.get(res["平台"], res["平台"])
    if media == "家樂福":
        return [{"media": media, "region": "全省量販", "program_num": sc.get("家樂福_量販", 0), "spots": res["檔次"]},
                {"media": media, "region": "全省超市", "program_num": sc.get("家樂福_超市", 0),
                 "spots": res.get("超市檔次", 0)}]
    regs = REGIONS_ORDER if res["區域"] == NATIONAL else [res["區域"]]
    key = (lambda r: f"新鮮視_{r}") if media == "新鮮視" else (lambda r: r)
    return [{"media": media, "region": r, "program_num": sc.get(key(r), 0), "spots": res["檔次"]} for r in regs]


VAT_RATE = 0.05


def vat(net):
    """稅金 5%，四捨五入到元（同 CUE 的 VAT）。"""
    return int(net * VAT_RATE + 0.5)


def store_text(res, store_counts):
    """區域旁的店數／螢幕數（12-29 業務）：全家廣播、萬家福．樂家康算店，新鮮視算面（同 CUE 上的寫法）；
    全省＝六區加總；健康視固定 300+面；查不到回「—」。"""
    if res.get("health"):
        return "300+面"
    if not store_counts:
        return "—"
    rows = reach_rows(res, store_counts)
    if PLATFORMS.get(res["平台"]) == "家樂福":
        h, s = (int(r["program_num"] or 0) for r in rows)
        return f"量販 {h:,}店／超市 {s:,}店" if h or s else "—"
    n = sum(int(r["program_num"] or 0) for r in rows)
    if not n:
        return "—"
    return f"{n:,}面" if PLATFORMS.get(res["平台"]) == "新鮮視" else f"{n:,}店"


def add_reach(res, store_counts, days=30):
    """在核算結果加上 曝光、人流（公式同 CUE 上的預估曝光／人流）；回傳展開的 rows 供合計。"""
    rows = reach_rows(res, store_counts)
    t = compute_reach_from_rows(rows, days)["total"]
    res["曝光"], res["人流"] = int(t["impressions"]), int(t["traffic"] + 0.5)
    return rows


def health_line(sec, value, mode, health_pricing=None):
    """全民健康視：沒有檔次，依實收算曝光（同健康視CUE）；檔次→預算方向時 value 視為曝光次數反推實收。"""
    import health_cue as hc
    pricing = health_pricing or hc.DEFAULT_PRICING
    out = {"平台": HEALTH, "區域": NATIONAL, "秒數": sec}
    if int(sec) not in pricing:
        return {**out, "error": f"全民健康視只有 {'/'.join(str(k) for k in sorted(pricing))} 秒"}
    value = float(value or 0)
    if value <= 0:
        return {**out, "error": "請填大於 0 的數字"}
    if mode == MODE_BUDGET:
        c = hc.calc(sec, value, pricing)
        imp, net, lst = c["impressions"], c["net"], c["list"]
    else:
        direct = pricing[int(sec)][1]
        imp = int(value)
        net = hc._rnd(direct * imp / hc.BASE_IMPRESSIONS)
        lst = hc.calc_row({"seconds": sec, "net": net, "impressions": imp}, pricing)["list"]
    return {**out, "health": True, "檔次": 0, "實收": net, "定價": lst, "曝光": imp,
            "note": "健康視無檔次，依實收算曝光" if mode == MODE_BUDGET else "健康視：輸入值當曝光次數"}


def estimate_line(platform, region, sec, value, mode, pricing_db, sec_factors, days=30, health_pricing=None):
    """單列核算；value 為預算（MODE_BUDGET）或檔次（MODE_SPOTS）。回傳 dict，含 error 表示無法計算。"""
    if platform == HEALTH:
        return health_line(sec, value, mode, health_pricing)
    out = {"平台": platform, "區域": region, "秒數": sec}
    if platform in NATIONAL_ONLY and region != NATIONAL:
        return {**out, "error": f"{platform}只有全省"}
    p = unit_prices(platform, region, sec, pricing_db, sec_factors)
    if not p:
        return {**out, "error": "設定表查不到這個平台／區域的價格"}
    unit_net, unit_list, sup_ratio = p
    value = float(value or 0)
    if value <= 0:
        return {**out, "error": "請填大於 0 的數字"}
    if mode == MODE_BUDGET:
        spots = even_spots(value, unit_net)
        net = round(value)
    else:
        spots = int(value)
        net = int(spots * unit_net + 0.5)
    res = {**out, "每檔實作價": unit_net, "檔次": spots, "實收": net,
           "定價": unit_list * spots, "每日約": spots / days if days else None}
    if sup_ratio is not None:
        res["超市檔次"] = int(spots * sup_ratio)
    notes = []
    if platform == "新鮮視" and int(sec) % 5:   # 自填秒數：計價以 5 秒進位（utils.get_sec_factor）
        notes.append(f"以 {-(-int(sec) // 5) * 5} 秒計價")
    if mode == MODE_SPOTS and spots % 2:
        notes.append("一般CUE 檔次會補成偶數")
    if notes:
        res["note"] = "；".join(notes)
    return res


def _int_sec(x):
    """下拉打字新增的秒數是字串（如 "83"、"83 秒"）→ 整數；不合法回 None。"""
    try:
        v = int(float(str(x).replace("秒", "").strip()))
    except (TypeError, ValueError):
        return None
    return v if 0 < v <= 600 else None


def render_estimate(pricing_db, sec_factors, store_counts=None, health_pricing=None):
    import pandas as pd
    import streamlit as st

    st.markdown("### 🧮 預估核算")
    st.caption("不用登客戶、不存檔：先算預算與檔次。公式同一般CUE（每檔實作價 = 實作價 ÷ 標準檔次 × 秒數係數）；不含回饋／加贈。全民健康視沒有檔次，依實收算曝光（同健康視CUE）。")
    c1, c2 = st.columns([2, 1])
    mode = c1.radio("核算方向", [MODE_BUDGET, MODE_SPOTS], key="est_mode", horizontal=True)
    days = c2.number_input("走期天數（算每日檔次）", 1, 366, 30, key="est_days")
    is_budget = mode == MODE_BUDGET
    tag = "b" if is_budget else "s"
    val_label = "預算（元）" if is_budget else "檔次"
    st.caption("每列一項：直接點下拉選平台、區域、秒數，再填數字（新鮮視秒數自己填，如 83）。多區請按「＋ 新增一列」。"
               "萬家福．樂家康、全民健康視只算全省；健康視在「檔次 → 預算」時填曝光次數。")

    ss = st.session_state
    ids = ss.setdefault("est_ids", [0])
    results, errors, all_rows = [], [], []
    for n, rid in enumerate(list(ids)):
        cols = st.columns([2.2, 1.8, 1.2, 2, 0.6], vertical_alignment="bottom")
        show = n == 0   # 只有第一列顯示欄位標題，下面幾列對齊
        vis = "visible" if show else "collapsed"
        plat = cols[0].selectbox("平台", list(PLATFORMS), key=f"est_p_{rid}", label_visibility=vis)
        if plat in NATIONAL_ONLY:   # 不顯示區域選單，只標示全省
            region = NATIONAL
            with cols[1]:
                head = ("<div style='color:#3A1780;font-weight:600;font-size:.95rem;margin-bottom:6px'>區域</div>"
                        if show else "")
                st.markdown(head + "<div style='padding:8px 2px;color:#4B1FA8;font-weight:700'>全省</div>",
                            unsafe_allow_html=True)
        else:
            region = cols[1].selectbox("區域", [NATIONAL] + list(REGIONS_ORDER), key=f"est_r_{rid}",
                                       format_func=region_display, label_visibility=vis)
        skey = f"est_s_{rid}"
        if plat == "新鮮視":   # 12-15 Jonathan：新鮮視秒數讓業務自己填（如 83），計價 5 秒進位
            nkey = f"est_sn_{rid}"
            ss.setdefault(nkey, _int_sec(ss.get(skey)) or 20)
            sec = cols[2].number_input("✏️ 秒數", min_value=1, max_value=600, step=1,
                                       key=nkey, label_visibility=vis,
                                       help="新鮮視秒數自己填（如 83）；計價以 5 秒無條件進位（83→85、86→90），結果表備註會寫計價秒數。")
        else:
            secs = sorted(health_pricing or __import__("health_cue").DEFAULT_PRICING) if plat == HEALTH \
                else list(DURATIONS)
            if ss.get(skey) not in secs:
                ss[skey] = 20 if 20 in secs else secs[0]
            sec = cols[2].selectbox("秒數", secs, key=skey, format_func=lambda x: f"{x} 秒", label_visibility=vis)
        sec = _int_sec(sec) or 20
        lab = val_label if plat != HEALTH or is_budget else "曝光次數"
        vkey = f"est_v_{tag}_{rid}"
        ss.setdefault(vkey, 100000 if is_budget else 100)
        value = cols[3].number_input(lab if show else f"{lab}（第 {n + 1} 列）", min_value=0,
                                     step=10000 if is_budget else 2, key=vkey,
                                     label_visibility="visible" if show or lab != val_label else "collapsed")
        if len(ids) > 1 and cols[4].button("🗑", key=f"est_del_{rid}", help="刪除這一列"):
            ids.remove(rid)
            st.rerun()
        r = estimate_line(plat, region, int(sec), value, mode, pricing_db, sec_factors, days, health_pricing)
        if "error" in r:
            errors.append(f"第 {n + 1} 列：{r['error']}")
        else:
            if store_counts and not r.get("health"):
                all_rows += add_reach(r, store_counts, days)
            results.append(r)
    if st.button("＋ 新增一列", key="est_add"):
        ids.append(max(ids) + 1)
        st.rerun()

    for e in errors:
        st.warning(e)
    if not results:
        return

    table = []
    show_reach = any("曝光" in r for r in results)
    for r in results:
        if r.get("health"):
            row = {"每檔實作價": "—", "檔次": "—", "每日約": "—"}
        else:
            row = {"每檔實作價": f"{r['每檔實作價']:,.2f}",
                   "檔次": f"{r['檔次']:,}" + (f"（超市 {r['超市檔次']:,}）" if "超市檔次" in r else ""),
                   "每日約": f"{r['每日約']:.1f}"}
        reach = {}
        if show_reach:
            reach = {"曝光": f"{r['曝光']:,}" if "曝光" in r else "—",
                     "人流": f"{r['人流']:,}" if "人流" in r else "—"}
        table.append({"平台": r["平台"], "區域": region_display(r["區域"]),
                      "店數／螢幕": store_text(r, store_counts), "秒數": f"{r['秒數']}秒", **row,
                      "實收（未稅）": f"{r['實收']:,}", "稅金 5%": f"{vat(r['實收']):,}",
                      "含稅金額": f"{r['實收'] + vat(r['實收']):,}",
                      "定價": f"{r['定價']:,}", **reach, "備註": r.get("note", "")})
    st.dataframe(pd.DataFrame(table), hide_index=True, use_container_width=True,
                 column_config={"區域": st.column_config.TextColumn(width="medium"),
                                "店數／螢幕": st.column_config.TextColumn(width="medium")})
    tot_net, tot_list = sum(r["實收"] for r in results), sum(r["定價"] for r in results)
    tot_vat = vat(tot_net)   # 合計稅金照總額算（同 CUE），可能與各列稅金加總差 1 元
    m1, m2, m3 = st.columns(3)
    m1.metric("實收預估合計（未稅）", f"${tot_net:,}")
    m2.metric("稅金 5%", f"${tot_vat:,}")
    m3.metric("含稅合計", f"${tot_net + tot_vat:,}")
    m6, m7, _ = st.columns(3)
    m6.metric("定價合計", f"${tot_list:,}")
    m7.metric("總檔次", f"{sum(r['檔次'] for r in results):,}")
    health_imp = sum(r["曝光"] for r in results if r.get("health"))
    if all_rows or health_imp:
        reach = compute_reach_from_rows(all_rows, days)["total"] if all_rows else {"impressions": 0, "traffic": 0}
        m4, m5, _ = st.columns(3)
        m4.metric("總曝光次數", f"{int(reach['impressions']) + health_imp:,}")
        if all_rows:
            m5.metric("曝光期間店舖總人流", f"{int(reach['traffic'] + 0.5):,}")
        st.caption("曝光＝店數×檔次；人流公式同 CUE 上的預估曝光／人流（萬家福．樂家康曝光為固定值，同平台多列只算一次）。"
                   + ("全民健康視曝光已含在總曝光，無人流。" if health_imp else ""))
    st.caption("實收未稅、不含製作費；含稅＝實收＋5% 稅金。正式出 CUE 請到「簡易模式」或「一般CUE」。")

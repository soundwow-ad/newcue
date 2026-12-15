"""預估核算：不登客戶、不存檔，用預算算檔次或用檔次算預算（spec docs/specs/預估核算.md）。

計算與一般CUE `calculator.calculate_plan_data` 相同：每檔實作價 = Net ÷ Std_Spots × 秒數係數。
純計算函式不碰 streamlit，可獨立測試；畫面在 render_estimate。
"""
import math

from calculator import _get_std_spots
from config import DURATIONS, REGIONS_ORDER
from utils import get_sec_factor, region_display
from simple_reach import compute_reach_from_rows

PLATFORMS = {"全家廣播": "全家廣播", "新鮮視": "新鮮視", "萬家福．樂家康": "家樂福"}   # 顯示名 → pricing key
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


def add_reach(res, store_counts, days=30):
    """在核算結果加上 曝光、人流（公式同 CUE 上的預估曝光／人流）；回傳展開的 rows 供合計。"""
    rows = reach_rows(res, store_counts)
    t = compute_reach_from_rows(rows, days)["total"]
    res["曝光"], res["人流"] = int(t["impressions"]), int(t["traffic"] + 0.5)
    return rows


def estimate_line(platform, region, sec, value, mode, pricing_db, sec_factors, days=30):
    """單列核算；value 為預算（MODE_BUDGET）或檔次（MODE_SPOTS）。回傳 dict，含 error 表示無法計算。"""
    out = {"平台": platform, "區域": region, "秒數": sec}
    if platform == "萬家福．樂家康" and region != NATIONAL:
        return {**out, "error": "萬家福．樂家康只有全省（量販＋超市）"}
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
    if mode == MODE_SPOTS and spots % 2:
        res["note"] = "一般CUE 檔次會補成偶數"
    return res


def render_estimate(pricing_db, sec_factors, store_counts=None):
    import pandas as pd
    import streamlit as st

    st.markdown("### 🧮 預估核算")
    st.caption("不用登客戶、不存檔：先算預算與檔次。公式同一般CUE（每檔實作價 = 實作價 ÷ 標準檔次 × 秒數係數）；不含回饋／加贈。")
    c1, c2 = st.columns([2, 1])
    mode = c1.radio("核算方向", [MODE_BUDGET, MODE_SPOTS], key="est_mode", horizontal=True)
    days = c2.number_input("走期天數（算每日檔次）", 1, 366, 30, key="est_days")
    val_col = "預算（元）" if mode == MODE_BUDGET else "檔次"
    regions = [NATIONAL] + list(REGIONS_ORDER)
    default = pd.DataFrame([{"平台": "全家廣播", "區域": NATIONAL, "秒數": 20, val_col: 100000 if mode == MODE_BUDGET else 100}])
    st.caption("每列一項；多區請多加幾列（表格下方「＋」）。萬家福．樂家康只有全省。")
    df = st.data_editor(
        default, key=f"est_rows_{'b' if mode == MODE_BUDGET else 's'}", num_rows="dynamic", use_container_width=True,
        column_config={
            "平台": st.column_config.SelectboxColumn("平台", options=list(PLATFORMS), required=True),
            "區域": st.column_config.SelectboxColumn("區域", options=regions, required=True),
            "秒數": st.column_config.SelectboxColumn("秒數", options=DURATIONS, required=True),
            val_col: st.column_config.NumberColumn(val_col, min_value=0, step=1000 if mode == MODE_BUDGET else 2, format="%d"),
        })

    results, errors, all_rows = [], [], []
    for i, row in df.iterrows():
        if not row.get("平台") or pd.isna(row.get(val_col)):
            continue
        r = estimate_line(row["平台"], row.get("區域") or NATIONAL, int(row.get("秒數") or 20), row[val_col],
                          mode, pricing_db, sec_factors, days)
        if "error" in r:
            errors.append(f"第 {i + 1} 列：{r['error']}")
        else:
            if store_counts:
                all_rows += add_reach(r, store_counts, days)
            results.append(r)
    for e in errors:
        st.warning(e)
    if not results:
        return

    table = []
    for r in results:
        spots = f"{r['檔次']:,}" + (f"（超市 {r['超市檔次']:,}）" if "超市檔次" in r else "")
        table.append({"平台": r["平台"], "區域": region_display(r["區域"]), "秒數": f"{r['秒數']}秒",
                      "每檔實作價": f"{r['每檔實作價']:,.2f}", "檔次": spots,
                      "每日約": f"{r['每日約']:.1f}", "實收預估": f"{r['實收']:,}", "定價": f"{r['定價']:,}",
                      **({"曝光": f"{r['曝光']:,}", "人流": f"{r['人流']:,}"} if "曝光" in r else {}),
                      "備註": r.get("note", "")})
    st.dataframe(pd.DataFrame(table), hide_index=True, use_container_width=True)
    tot_net, tot_list = sum(r["實收"] for r in results), sum(r["定價"] for r in results)
    m1, m2, m3 = st.columns(3)
    m1.metric("實收預估合計", f"${tot_net:,}")
    m2.metric("定價合計", f"${tot_list:,}")
    m3.metric("總檔次", f"{sum(r['檔次'] for r in results):,}")
    if all_rows:
        reach = compute_reach_from_rows(all_rows, days)   # 同平台同區多列（多秒數）檔次合併算
        m4, m5, _ = st.columns(3)
        m4.metric("總曝光次數", f"{int(reach['total']['impressions']):,}")
        m5.metric("曝光期間店舖總人流", f"{int(reach['total']['traffic'] + 0.5):,}")
        st.caption("曝光＝店數×檔次；人流公式同 CUE 上的預估曝光／人流（萬家福．樂家康曝光為固定值，同平台多列只算一次）。")
    st.caption("實收未稅、不含製作費。正式出 CUE 請到「簡易模式」或「一般CUE」。")

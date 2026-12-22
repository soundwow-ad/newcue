"""
工具函式模組 (Utility Functions)
包含字串處理、數學計算、HTML 轉義等通用功能
"""

import re
import json
from datetime import datetime, timedelta, date
from config import REGION_DISPLAY_MAP


def parse_count_to_int(x):
    """將輸入值 (可能是字串含逗號) 轉換為整數。"""
    if x is None:
        return 0
    if isinstance(x, (int, float)):
        return int(x)
    s = str(x)
    m = re.findall(r"[\d,]+", s)
    return int(m[0].replace(",", "")) if m else 0


def safe_filename(name: str) -> str:
    """移除檔名中的非法字元，避免下載時檔名錯誤。"""
    return re.sub(r'[\\/*?:"<>|]', "_", name).strip()


def html_escape(s):
    """HTML 特殊字元轉義，防止 HTML Injection 或格式跑版。"""
    if s is None:
        return ""
    return str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;").replace("'", "&#39;")


def region_display(region):
    """將簡寫區域轉為完整顯示名稱 (用於報表顯示)。"""
    return REGION_DISPLAY_MAP.get(region, region)


def billing_seconds(media_type, seconds):
    """計價秒數：新鮮視秒數可由業務自填（如 83 秒），計價以 5 秒為單位無條件進位（83→85、86→90）。
    CUE 上仍顯示原秒數；其他平台原樣回傳。"""
    if media_type in ("新鮮視", "全家新鮮視"):
        s = int(seconds)
        return -(-s // 5) * 5
    return seconds


def get_sec_factor(media_type, seconds, sec_factors):
    """
    取得秒數加成係數 (Factor)。
    若查無特定秒數，嘗試以 10, 20, 15, 30 為基準進行比例換算。
    """
    seconds = billing_seconds(media_type, seconds)   # 新鮮視自填秒數依 5 秒進位計價（12-15）
    factors = sec_factors.get(media_type)
    if not factors:
        if media_type == "新鮮視":
            factors = sec_factors.get("全家新鮮視")
        elif media_type == "全家廣播":
            factors = sec_factors.get("全家廣播")
    if not factors:
        return 1.0
    if seconds in factors:
        return factors[seconds]
    # 若無直接定義，嘗試推算
    for base in [10, 20, 15, 30]:
        if base in factors:
            return (seconds / base) * factors[base]
    return 1.0


def calculate_schedule(total_spots, days):
    """
    排程分配演算法：將總檔次 (total_spots) 平均分配到天數 (days)。
    若無法整除，餘數優先分配給前幾天。
    邏輯：計算單日基礎檔次，再處理餘數。
    """
    if days <= 0:
        return []
    # 確保偶數邏輯 (若需要) - 此處原始邏輯似乎是以 2 為倍數基礎進行計算
    if total_spots % 2 != 0:
        total_spots += 1
    base, rem = divmod(total_spots // 2, days)
    sch = [base + (1 if i < rem else 0) for i in range(days)]
    return [x * 2 for x in sch]


def split_period_by_months(start_dt, end_dt):
    """
    將走期依「日曆月」切為多段。若僅單月則回傳 [(start_dt, end_dt)]；
    若跨月則回傳 [(第一月start, 第一月end), (第二月start, 第二月end), ...]。
    用於 CUE 表走期超過一個月時分上下月顯示。
    """
    start_date = start_dt.date() if hasattr(start_dt, "date") else start_dt
    end_date = end_dt.date() if hasattr(end_dt, "date") else end_dt
    out = []
    cur = start_date
    while cur <= end_date:
        if cur.month == 12:
            last_in_month = date(cur.year, 12, 31)
        else:
            last_in_month = date(cur.year, cur.month + 1, 1) - timedelta(days=1)
        seg_end = min(last_in_month, end_date)
        out.append((cur, seg_end))
        if seg_end >= end_date:
            break
        cur = seg_end + timedelta(days=1)
    if hasattr(start_dt, "time") and callable(getattr(start_dt, "time", None)):
        def to_dt(d):
            if hasattr(d, "hour"):
                return d
            return datetime.combine(d, start_dt.time()) if isinstance(start_dt, datetime) else d
        return [(to_dt(a), to_dt(b)) for a, b in out]
    return out


def expand_schedule_to_calendar(schedule_active, segments, start_date, end_date):
    """
    將「僅含執行日」的排程展開為完整日曆（start_date～end_date）。
    segments: 波段 list of (start_dt, end_dt)，須在 [start_date, end_date] 內。
    未執行日填 0（報表顯示為空白）。
    """
    total_days = (end_date - start_date).days + 1
    result = [0] * total_days
    active_idx = 0
    for seg_start, seg_end in sorted(segments):
        d = seg_start
        while d <= seg_end:
            day_index = (d - start_date).days
            if 0 <= day_index < total_days and active_idx < len(schedule_active):
                result[day_index] = schedule_active[active_idx]
            active_idx += 1
            d += timedelta(days=1)
    return result


def apply_region_periods(rows, region_periods, start_date, end_date):
    """各區不同走期（spec：各區不同走期.md）：該區的列總檔次不變，重新平均排進該區走期，走期外填 0。
    region_periods: {media: {region: (start, end)}}；排程已全在該區走期內的列（如加贈自設日期）不動。
    會就地修改 rows 的 schedule，也回傳 rows。"""
    total_days = (end_date - start_date).days + 1
    for row in rows:
        period = (region_periods.get(row.get("media")) or {}).get(row.get("region"))
        sch = row.get("schedule")
        if not period or not isinstance(sch, list) or len(sch) != total_days:
            continue
        p0 = max(0, (period[0] - start_date).days)
        p1 = min(total_days - 1, (period[1] - start_date).days)
        if p1 < p0:
            continue
        if not any(v for i, v in enumerate(sch) if i < p0 or i > p1):
            continue
        total, days = sum(sch), p1 - p0 + 1
        if total % 2 == 0:
            spread = calculate_schedule(total, days)
        else:   # 奇數（加贈每日檔次可為奇數）不補成偶數，總檔次維持不變
            base, rem = divmod(total, days)
            spread = [base + (1 if i < rem else 0) for i in range(days)]
        row["schedule"] = [0] * p0 + spread + [0] * (total_days - p1 - 1)
    return rows


# 第 7 點：曝光／人流算法說明（主管 2026-11-26 Q6，算法同 simple_reach／各平台人流計算方式.xlsx）
REACH_REMARK = ("7.曝光次數與店舖人流量為預估值：總曝光次數＝各區播出店數 × 檔次；全家店舖人流量以每店每日平均來客 1,000 人換算；"
                "萬家福／樂家康依通路提供之每日來客數換算。實際數據以通路結案報告為準。")


def get_remarks_text(sign_deadline, billing_month, payment_date, project_remark=None):
    """生成一般 CUE 合約備註文字（依 116 年度專案版 1~6 點）。
    project_remark：固定專案限定的第 8 點（如中元專案），一般排程不傳。第 7 點固定為曝光／人流算法說明。
    payment_date 可傳 date（轉民國年）或已排好的文字（簡易模式手填，原樣帶入）。簡易模式子公司組合也共用這份。"""
    d_str = (f"{sign_deadline.strftime('%Y/%m/%d')} ({'一二三四五六日'[sign_deadline.weekday()]})"
             if sign_deadline else "____/__/__ (__)")
    # 付款兌現日用民國年（例：116.03.10）
    if isinstance(payment_date, str):
        p_str = payment_date.strip() or "___.__.__"
    else:
        p_str = f"{payment_date.year - 1911}.{payment_date.strftime('%m.%d')}" if payment_date else "___.__.__"
    lines = [
        f"1.請於 {d_str} 中午12:00前 回簽及進單，方可順利上檔。",
        "2.通路店鋪數與開機率至少七成(以上)。每日因加盟數調整，或遇店舖年度季度改裝、設備維護升級及保修等狀況，會有一定幅度增減。",
        "3.託播方需於上檔前 5 個工作天，提供廣告帶(mp3)、影片/影像 1920x1080 (mp4)。",
        "4.結案資料以電子版提供為主，不另行提供紙本結案。雲端資料保留2個月（自提供日起算），敬請於期限內自行下載留存，逾期資料恕不保留。",
        f"5.雙方同意費用請款月份 : {billing_month}，如有修正必要，將另行E-Mail告知，並視為正式合約之一部分。",
        f"6.付款兌現日期：{p_str}",
        REACH_REMARK,
    ]
    if project_remark:
        lines.append(f"8.{project_remark}")
    return lines


def cue_station(r, default=""):
    """CUE 表 Station／頻道欄顯示文字。萬家福．樂家康逐列分開：量販＝萬家福、超市＝樂家康。
    只改顯示，rows 的 region（全省量販／全省超市）仍供回饋、Ragic 邏輯比對。"""
    if r.get("station"):
        return r["station"]
    if r.get("media") == "家樂福":
        return "樂家康" if "超市" in str(r.get("region", "")) else "萬家福"
    return default


# 同版面、不同抬頭的公司格式（宜歆 10/21 #4：交換合約固定用「元朗有限公司」抬頭，版面同聲活）
FORMAT_ALIASES = {
    "元朗": {"base": "聲活", "title": "元朗-媒體計劃排程表", "company": "元朗有限公司 統編 60455991"},
}


def base_format(fmt):
    """格式 → 實際版面（元朗＝聲活版面）。"""
    return FORMAT_ALIASES.get(fmt, {}).get("base", fmt)


# 東吳／聲活／鉑霖 CUE 的播出地區寫法（宜歆 10/21 #5，比照實際送客戶的 CUE）；
# 只改顯示，rows 的 region 仍是 北區／中區／東區（定價、回饋、Ragic 靠它）
CUE_REGION_NAMES = {"北區": "北北基", "中區": "中彰投", "雲嘉南": "雲嘉南（含離島）", "東區": "宜花東"}   # 含離島：主管 11/26 Q5


def cue_location(r):
    """CUE 表 Location／播出地區欄顯示文字：家樂福列顯示「量販店／超市」，其餘地區改實際寫法（北區→北北基…）。"""
    if r.get("media") == "家樂福":
        return "超市" if "超市" in str(r.get("region", "")) else "量販店"
    reg = r.get("region", "")
    return CUE_REGION_NAMES.get(reg, reg)


def remark_color(text, blue_payment=False):
    """一般 CUE 備註字色（Excel RGB）。依內容判斷，不看編號，舊版手改備註（素材在第 4 點）也不會錯色。
    紅：回簽期限、託播方素材；藍：專案限定條款（限定N席），聲活／鉑霖另含付款兌現日。"""
    t = (text or "").strip()
    if "回簽及進單" in t or "託播方需於上檔前" in t or t.startswith("※本排程"):   # ※：加贈待主管核准（2-5）
        return "FF0000"
    if "限定" in t and "席" in t:
        return "0000FF"
    if blue_payment and "付款兌現日期" in t:
        return "0000FF"
    return "000000"


def format_campaign_details(config):
    """將複雜的媒體設定 config 轉為字串，以便存入 Ragic 的「詳細設定」欄位。"""
    details = []
    for media, settings in config.items():
        sec_str = ", ".join([f"{s}秒({p}%)" for s, p in settings.get("sec_shares", {}).items()])
        reg_str = "全省聯播" if settings.get("is_national") else "/".join(settings.get("regions", []))
        _sh = settings.get('share')
        _sh = int(round(_sh)) if isinstance(_sh, float) else _sh   # 金額模式的精確比例：文字寫整數（還原 regex 只吃整數）
        info = f"【{media}】 預算佔比: {_sh}% | 秒數分配: {sec_str} | 區域: {reg_str}"
        details.append(info)
    return "\n".join(details)


# 投放參數詳情擴充：Ragic details 欄位中 [EXT] 之後的 JSON 鍵名（供寫入/還原對照）
RAGIC_EXT_KEYS = [
    "is_barter_contract", "cue_mode", "temp_format_type", "use_date_segments", "date_segments",
    "apply_rebate", "apply_nat_rad_rebate", "rebate_nat_destination", "apply_nat_cf_rebate",
    "apply_region_rad_rebate", "rebate_region_destination",
    "bonus_rebate_pct", "bonus_cb_rad", "bonus_rad_nat", "bonus_rad_reg", "bonus_rad_share", "bonus_rad_sec",
    "bonus_cb_fv", "bonus_fv_nat", "bonus_fv_reg", "bonus_fv_share", "bonus_fv_sec",
    "bonus_cb_cf", "bonus_cf_share", "bonus_cf_sec",
    "cue_sign_deadline", "cue_billing_month", "cue_payment_date", "cue_live_update_remarks", "cue_remarks_text",
    "cue_seg_remarks", "custom_bonus", "gift_reason", "bolin_rebate_pct", "bolin_cash_pct",
    "rad_use_region_share", "fv_use_region_share", "_rad_region_list", "_fv_region_list",
]


def build_ragic_details_full(config, state_dict):
    """
    組裝「投放參數詳情」完整字串：媒體區塊（與舊版相容）+ [EXT] + JSON（交換/回饋/分波段/備註等），
    供上傳至 Ragic 的 details 欄位，以利 100% 還原。
    state_dict: 來自 app 的 session_state 子集，僅含可序列化鍵；日期請先轉成 str。
    """
    media_block = format_campaign_details(config)
    # 只取出可序列化的 state，且 date/datetime 轉字串
    def _to_serializable(obj):
        if obj is None:
            return None
        if isinstance(obj, (date, datetime)) and not isinstance(obj, type):
            return obj.isoformat()
        if isinstance(obj, list):
            return [_to_serializable(x) for x in obj]
        if isinstance(obj, dict):
            return {str(kk): _to_serializable(vv) for kk, vv in obj.items()}
        return obj

    out = {}
    for k, v in state_dict.items():
        if v is None:
            continue
        out[k] = _to_serializable(v)
    ext_json = json.dumps(out, ensure_ascii=False, default=str)
    return media_block + "\n[EXT]\n" + ext_json


def build_platform_detail_text(rows, config):
    """
    產出 Ragic「平台細項」欄位文字：只要有投放的平台/區域（含回饋、加贈等插入列）就記錄。
    - 家樂福：有出現就顯示「家樂福」
    - 全家廣播：全省（is_national 或 regions=['全省']）顯示「全家全頻」；非全省則依區域顯示「全家北頻/桃頻/中頻/南頻/高頻/宜頻」
    - 新鮮視：全省顯示「新鮮視全區」；非全省則依區域顯示「新鮮視北北基/桃竹苗/中彰投/雲嘉南/高高屏/宜花東」
    """
    if not rows:
        return ""

    region_to_family = {
        "北區": "北頻",
        "桃竹苗": "桃頻",
        "中區": "中頻",
        "雲嘉南": "南頻",
        "高屏": "高頻",
        "東區": "宜頻",
    }
    region_to_fv = {
        "北區": "北北基",
        "桃竹苗": "桃竹苗",
        "中區": "中彰投",
        "雲嘉南": "雲嘉南",
        "高屏": "高高屏",
        "東區": "宜花東",
    }

    # 先從 rows 收集實際出現的平台/區域（含回饋/加贈等插入列）
    seen = {"全家廣播": set(), "新鮮視": set(), "家樂福": False}
    for r in rows:
        media = r.get("media")
        if media == "家樂福":
            seen["家樂福"] = True
            continue
        region = r.get("region")
        if media in ("全家廣播", "新鮮視") and region:
            seen[media].add(str(region))

    out = []

    # 全家廣播：若 config 判定為全省，顯示「全家全頻」；否則依實際出現區域列出
    rad_cfg = config.get("全家廣播") if isinstance(config, dict) else None
    rad_is_nat = bool(rad_cfg and (rad_cfg.get("is_national") or rad_cfg.get("regions") == ["全省"]))
    if seen["全家廣播"]:
        if rad_is_nat:
            out.append("全家全頻")
        else:
            order = ["北區", "桃竹苗", "中區", "雲嘉南", "高屏", "東區"]
            for reg in order:
                if reg in seen["全家廣播"] and reg in region_to_family:
                    out.append(f"全家{region_to_family[reg]}")

    # 家樂福
    if seen["家樂福"]:
        out.append("家樂福")

    # 新鮮視：若 config 判定為全省，顯示「新鮮視全區」；否則依實際出現區域列出
    fv_cfg = config.get("新鮮視") if isinstance(config, dict) else None
    fv_is_nat = bool(fv_cfg and (fv_cfg.get("is_national") or fv_cfg.get("regions") == ["全省"]))
    if seen["新鮮視"]:
        if fv_is_nat:
            out.append("新鮮視全區")
        else:
            order = ["北區", "桃竹苗", "中區", "雲嘉南", "高屏", "東區"]
            for reg in order:
                if reg in seen["新鮮視"] and reg in region_to_fv:
                    out.append(f"新鮮視{region_to_fv[reg]}")

    if any(r.get("media") == "全民健康視" for r in rows):   # 健康視CUE（Ragic 平台欄可存，2026-10-30 實測）
        out.append("全民健康視")

    # 去重並保序，上傳 Ragic 時以逗號隔開
    dedup = []
    for x in out:
        if x not in dedup:
            dedup.append(x)
    return ",".join(dedup)


def build_platform_text(rows):
    """
    產出 Ragic「平台」欄位文字（逗號分隔）：
    - 全家廣播相關 -> 全家企頻
    - 家樂福 -> 家樂福企頻
    - 新鮮視相關 -> 新鮮視
    """
    if not rows:
        return ""
    media_map = {
        "全家廣播": "全家企頻",
        "家樂福": "家樂福企頻",
        "新鮮視": "新鮮視",
        "全民健康視": "全民健康視",
    }
    order = ["全家企頻", "家樂福企頻", "新鮮視", "全民健康視"]
    seen = set()
    for r in rows:
        media = r.get("media")
        label = media_map.get(media)
        if label:
            seen.add(label)
    return ",".join([x for x in order if x in seen])


def build_cue_filename(client, rows, budget, sales_nick="", today=None, ext="xlsx", seg_label=""):
    """一般 CUE 檔名，比照簡易模式命名規則：
    MMDD 客戶 平台(秒數) N萬專案[-波段X]-業務.ext
    例：1005 萬國通路 全家+新鮮視(10.20秒) 25萬專案-宜.xlsx"""
    today = today or date.today()
    plat_map = {"全家廣播": "全家", "新鮮視": "新鮮視", "家樂福": "萬家福.樂家康"}
    seen = {plat_map.get(r.get("media")) for r in (rows or [])}
    plats = "+".join(p for p in ["全家", "新鮮視", "萬家福.樂家康"] if p in seen)
    secs = ".".join(str(s) for s in sorted({int(r["seconds"]) for r in (rows or []) if r.get("seconds") is not None}))
    sec_part = f"({secs}秒)" if secs else ""
    man = f"{(budget or 0) / 10000:g}"
    parts = [today.strftime("%m%d"), client or ""]
    if plats or sec_part:
        parts.append(f"{plats}{sec_part}")
    parts.append(f"{man}萬專案")
    name = " ".join(p for p in parts if p)
    if seg_label:
        name += f"-{seg_label}"
    if sales_nick:
        name += f"-{sales_nick}"
    return safe_filename(f"{name}.{ext}")

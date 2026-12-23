"""跨月拆表（走期超過 31 天）時，每列與每月金額怎麼分。

原本一律照「該月天數 ÷ 總天數」攤，平台走期／各區走期不同時會出錯：
某平台只排 4 月，3、5 月檔次是 0，卻照天數分到預算（2026-12-17 Tina 台中院開幕 CUE）。
改成：每列照「該月實際檔次 ÷ 該列總檔次」分；整張的專案價照付費列的牌價分到各月。
沒有檔次的列（或健康視列）維持照天數。
"""
import health_mix as hm
import health_period as hp

FREE_FLAGS = ("is_rebate", "is_custom_bonus", "is_bonus_rebate", "is_bonus", "is_cart")   # is_cart：手推車（金額由 cart_paid.month_budgets 另算）


def _num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def row_ratio(row, day_offset, days_in_month, day_ratio):
    """這列在本月佔全期的比例：有排程就看檔次，否則照天數。"""
    if hm.is_health(row):
        return hp.ratio(row, day_offset, days_in_month, day_ratio)   # 健康視有自己的走期時照走期內天數
    if row.get("is_cart"):             # 手推車：整筆價值放第一個月，不照天數攤（12-23：避免出現 28,182 這種數字）
        return 1.0 if day_offset == 0 else 0.0
    sch = row.get("schedule")
    if isinstance(sch, (list, tuple)):
        vals = [v for v in sch if _num(v)]
        total = sum(vals)
        if total > 0:
            part = sum(v for v in sch[day_offset:day_offset + days_in_month] if _num(v))
            return part / total
    return day_ratio


def _idle(row, row_month):
    """整期有排檔、但這個月一檔都沒有的列：該月分頁不顯示（Jonathan 12-17：全家廣播只排 4 月，3／5 月拿掉）。"""
    if hm.is_health(row):
        return hp.idle(row_month)
    def _sum(sch):
        return sum(v for v in (sch or []) if _num(v)) if isinstance(sch, (list, tuple)) else 0
    return _sum(row.get("schedule")) > 0 and _sum(row_month.get("schedule")) == 0


def is_free(row):
    return any(row.get(k) for k in FREE_FLAGS)


def split_rows(rows, day_offset, days_in_month, day_ratio):
    """切出本月的列（排程切片、金額照該列比例）。回傳 (本月列, 付費牌價比例, 全部牌價比例)。"""
    out = []
    paid_all = paid_part = list_all = list_part = 0.0
    for r in rows:
        ratio = row_ratio(r, day_offset, days_in_month, day_ratio)
        r2 = dict(r)
        sch = r.get("schedule", [])
        r2["schedule"] = sch[day_offset:day_offset + days_in_month]
        if isinstance(r.get("hv_mask"), (list, tuple)):
            r2["hv_mask"] = list(r["hv_mask"][day_offset:day_offset + days_in_month])
        for k in ("rate_display", "pkg_display", "nat_pkg_display"):
            if _num(r.get(k)):
                r2[k] = int(round(r[k] * ratio))
        hm.scale(r2, ratio)
        if not _idle(r, r2) and not (r.get("is_cart") and ratio == 0):
            out.append(r2)
        rate = r.get("rate_display")
        if _num(rate):
            list_all += rate
            list_part += rate * ratio
            if not is_free(r):
                paid_all += rate
                paid_part += rate * ratio
    if not out:                        # 整月都沒檔次（如跳週的空檔月）：照舊全列出，表格不空白
        out = [dict(r, schedule=r.get("schedule", [])[day_offset:day_offset + days_in_month]) for r in rows
               if not (r.get("is_cart") and day_offset)]   # 手推車只在第一個月
    list_share = list_part / list_all if list_all else day_ratio
    paid_share = paid_part / paid_all if paid_all else day_ratio
    return out, paid_share, list_share


def month_amounts(total, shares):
    """把 total 照各月比例分，四捨五入後差額補到最後一個月，加總等於 total。"""
    vals = [int(round(total * s)) for s in shares]
    if vals:
        vals[-1] += int(round(total)) - sum(vals)
    return vals


def plan(rows, month_ranges, start_dt, total_days):
    """每個月回傳 (m_start, m_end, 本月列, 付費比例, 牌價比例, 天數比例)。"""
    res = []
    for m_start, m_end in month_ranges:
        try:
            day_offset = max(0, (m_start - start_dt).days)
        except Exception:
            day_offset = 0
        days_in_month = (m_end - m_start).days + 1
        day_ratio = days_in_month / total_days if total_days else 0
        rows_month, paid_share, list_share = split_rows(rows, day_offset, days_in_month, day_ratio)
        res.append((m_start, m_end, rows_month, paid_share, list_share, day_ratio))
    return res

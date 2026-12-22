"""一般CUE 的全民健康視列可以有自己的走期（各平台走期不同；spec docs/specs/平台金額與健康視走期.md）。

健康視沒有每日檔次，CUE 上每日格子合併寫「執行週一至週五」。有自己的走期時，列上加 hv_mask
（每天 0／1，對齊整張走期），合併格只畫在走期內；跨月拆表照走期內天數分金額／曝光。
獨立新模組：Streamlit Cloud 推版後新模組必定重新載入。
"""
from datetime import timedelta


def mask(start_date, end_date, period):
    days = (end_date - start_date).days + 1
    p0, p1 = period
    return [1 if p0 <= start_date + timedelta(days=i) <= p1 else 0 for i in range(days)]


def apply(row, start_date, end_date, period):
    """設定健康視列的走期（period＝(開始, 結束)）；就地修改並回傳 row。"""
    if period:
        row["hv_mask"] = mask(start_date, end_date, period)
    return row


def span(r, ndays):
    """這張表（ndays 天）裡健康視合併格的 (起始位移, 天數)；沒設走期＝(0, ndays)，表內沒走到＝(0, 0)。"""
    m = r.get("hv_mask")
    if not isinstance(m, (list, tuple)):
        return 0, ndays
    idx = [i for i, v in enumerate(m[:ndays]) if v]
    if not idx:
        return 0, 0
    return idx[0], idx[-1] - idx[0] + 1


def ratio(r, day_offset, days_in_month, day_ratio):
    """跨月拆表：本月佔健康視走期的比例；沒設走期照天數。"""
    m = r.get("hv_mask")
    if not isinstance(m, (list, tuple)) or not sum(m):
        return day_ratio
    return sum(m[day_offset:day_offset + days_in_month]) / sum(m)


def idle(r_month):
    """本月完全不在健康視走期內（有設走期才算）。"""
    m = r_month.get("hv_mask")
    return isinstance(m, (list, tuple)) and not any(m)

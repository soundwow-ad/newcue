"""跨月 CUE 拆表方式（2026-12-22 Jonathan）：預設依日曆月；可選「依走期起日每滿一個月」。

例：走期 1/25～3/14 → 日曆月＝1/25–1/31、2/1–2/28、3/1–3/14；
起日滿月＝1/25–2/24、2/25–3/14。
渲染器（excel_renderer／html_generator／one_sheet）呼叫 ranges()／label()，不改既有函式簽名；
一般CUE 每次執行前用 set() 指定這次要不要依起日滿月（thread-local，各 session 互不影響）。
獨立新模組：Streamlit Cloud 推版後新模組必定重新載入。
"""
import calendar
import threading
from datetime import date, datetime, timedelta

_local = threading.local()


def set(rolling):
    _local.rolling = bool(rolling)


def is_rolling():
    return bool(getattr(_local, "rolling", False))


def _d(v):
    return v.date() if isinstance(v, datetime) else v


def add_months(d, k):
    m = d.month - 1 + k
    y, m = d.year + m // 12, m % 12 + 1
    return date(y, m, min(d.day, calendar.monthrange(y, m)[1]))


def rolling_ranges(start, end):
    start, end = _d(start), _d(end)
    out, k = [], 0
    while True:
        s = add_months(start, k)
        if s > end:
            break
        e = min(add_months(start, k + 1) - timedelta(days=1), end)
        out.append((s, e))
        k += 1
    return out


def ranges(start, end):
    if is_rolling():
        return rolling_ranges(start, end)
    from utils import split_period_by_months
    return split_period_by_months(start, end)


def label(m_start, m_end):
    """分頁名稱：日曆月＝「3月」；起日滿月＝「1.25-2.24」（分頁名不能有 /）。"""
    if is_rolling():
        return f"{m_start.month}.{m_start.day}-{m_end.month}.{m_end.day}"
    return f"{m_start.month}月"


def whole_label(start, end, month_ranges):
    """合成一頁時的分頁名稱。"""
    if is_rolling():
        return f"{start.month}.{start.day}-{end.month}.{end.day}"
    return f"{month_ranges[0][0].month}-{month_ranges[-1][1].month}月"

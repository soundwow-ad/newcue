"""開始日／結束日預設值（2026-12-23 Jonathan：每次編排不要一直出現 2026/01/01）。

規則：開始日最早是今天起 7 天後（12/23 編排 → 12/30 起）；結束日預設開始日起 31 天。
獨立新模組：Streamlit Cloud 推版後新模組必定重新載入。
"""
from datetime import date, timedelta

LEAD_DAYS = 7
SPAN_DAYS = 31


def earliest(today=None):
    """最早可排的開始日＝今天＋7 天。"""
    return (today or date.today()) + timedelta(days=LEAD_DAYS)


def start(today=None):
    return earliest(today)


def end(s):
    """結束日預設：開始日起 31 天（含開始日）。"""
    return s + timedelta(days=SPAN_DAYS - 1)


def too_early(s, today=None):
    """開始日早於今天＋7 天 → 回傳提醒文字；否則空字串。"""
    if hasattr(s, "date"):
        s = s.date()
    e = earliest(today)
    if s < e:
        return f"開始日需在今天起 {LEAD_DAYS} 天後（最早 {e:%Y/%m/%d}），請確認走期。"
    return ""

"""CUE 備註「請款月份」「付款兌現日期」預設（Jonathan 12-21）。

- 請款月份＝播畢當月；播畢日超過當月 25 號（26 號起）則為下個月。
- 付款兌現日期＝播畢日的一個月後（同日；該月沒有這天取月底，如 1/31 → 2/28）。
業務改過就以業務的為準；沒改過的預設會跟著走期結束日變（原本寫死「2026年2月」、走期改了也不動）。
獨立模組：Streamlit Cloud 推版後可能沿用舊模組，新函式放新檔才不會 ImportError。
"""
import calendar
from datetime import date, datetime

LEGACY_BILLING = "2026年2月"   # 舊版寫死的預設，讀到一律視為沒填


def _d(v):
    return v.date() if isinstance(v, datetime) else v


def billing_ym(end):
    end = _d(end)
    y, m = end.year, end.month
    if end.day > 25:
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return y, m


def billing_month(end, style="ad"):
    """style：ad＝2027年5月（一般CUE）／roc＝116年5月（簡易模式）／roc_slash＝116/5月（健康視）。"""
    y, m = billing_ym(end)
    if style == "roc":
        return f"{y - 1911}年{m}月"
    if style == "roc_slash":
        return f"{y - 1911}/{m}月"
    return f"{y}年{m}月"


def payment_date(end):
    end = _d(end)
    y, m = (end.year + 1, 1) if end.month == 12 else (end.year, end.month + 1)
    return date(y, m, min(end.day, calendar.monthrange(y, m)[1]))


def roc_dot(d):
    """民國日期文字 116.06.13（簡易模式付款兌現日欄位格式）。"""
    d = _d(d)
    return f"{d.year - 1911}.{d.month:02d}.{d.day:02d}"


def _blank(v):
    return v is None or (isinstance(v, str) and (not v.strip() or v.strip() == LEGACY_BILLING or "XX" in v))


def follow(store, key, new, widget_store=None, widget_key=None):
    """預設跟著走期走：store[key] 沒填／舊寫死值／仍是上次自動帶的值 → 換成新預設；業務改過的不動。
    store 可以是 st.session_state 或波段 dict；widget_key 有給時同步寫入該欄位元件（keyed 元件只認 session 值）。
    回傳目前的值。"""
    mark = f"_auto_{key}"
    cur = store.get(key)
    if _blank(cur) or (mark in store and _d(cur) == _d(store[mark])):
        if cur != new:
            store[key] = new
            if widget_store is not None and widget_key:
                widget_store[widget_key] = new
        store[mark] = new
    return store.get(key)

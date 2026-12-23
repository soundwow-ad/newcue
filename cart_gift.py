"""萬家福手推車「滿 75 萬贈送 600 台」（2026-12-23 Jonathan 重新說明規則；spec docs/specs/萬家福手推車.md）。

- 600 台全部只送一次製作。
- 可分 1～6 家店（六家各 100 台，或一家 600 台都可以）。
- 原本 75 萬是走三個月 → 每月 200 台（2 間）；客戶要一個月或兩個月內做完也可以。
- 店名都還沒定：合併成一列（XX店 共N家／600台手推車）。
- 有填店名分多列時，每日格子跨列合併成一格、只寫一次「共製作一次」。
獨立新模組：Streamlit Cloud 推版後新模組必定重新載入（不在既有 cart_media 加新函式）。
"""
import cart_media as _cm

TOTAL = 600
MAX_STORES = 6
MONTHS = (1, 2, 3)
DEFAULT_MONTHS = 3
QTY_OPTIONS = tuple(range(100, TOTAL + 1, 100))


def even_split(n):
    """n 家店平分 600 台（以 100 台為單位，餘數給前面幾家）。"""
    n = max(1, min(int(n), MAX_STORES))
    base, rem = divmod(TOTAL // 100, n)
    return [(base + (1 if i < rem else 0)) * 100 for i in range(n)]


def days_text(total, months):
    months = int(months)
    cn = {1: "一", 2: "兩", 3: "三"}.get(months, str(months))
    per = f"，每月{int(total / months)}台" if months > 1 else ""
    return f"執行前三週提供檔案審核確認，帆布材質{int(total)}台共製作一次，從上掛日開始起算共{cn}個月{per}"


def make_rows(stores, months, ndays):
    """stores：[(店名, 台數)]。回傳贈送列；店名全空白合併成一列。"""
    stores = [((s or "").strip(), int(q or 0)) for s, q in stores if int(q or 0) > 0]
    if not stores:
        return []
    total = sum(q for _s, q in stores)
    text = days_text(total, months)
    if not any(s for s, _q in stores):
        n = len(stores)
        r = _cm.make_row("", total, months, ndays, gift=True)
        r["region"] = "XX店" if n == 1 else f"XX店（共{n}家）"
        r["days_text"] = text
        return [r]
    rows = []
    for i, (s, q) in enumerate(stores):
        r = _cm.make_row(s, q, months, ndays, gift=True)
        r["days_text"] = text
        if len(stores) > 1:
            if i == 0:
                r["cart_block"] = len(stores)      # 每日格子往下合併幾列
            else:
                r["cart_merge_up"] = True
        rows.append(r)
    return rows

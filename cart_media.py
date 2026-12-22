"""一般CUE 平台「萬家福手推車」（與創立配合；spec docs/specs/萬家福手推車.md）。

以店為單位（100 台／200 台），通常搭配萬家福專案搭贈、只呈現價值；萬家福預算滿 75 萬可送 6 家。
CUE 上每店一列，每日格子合併寫執行說明（沿用健康視合併格機制），檔次欄寫 1。
獨立新模組：Streamlit Cloud 推版後新模組必定重新載入。
"""
CART = "萬家福手推車"
STATION = "萬家福"
PRICE_PER_100 = 60000
TIERS = (100, 200)
MONTHS = (1, 2, 3)
GIFT_THRESHOLD = 750000
GIFT_STORES = 6
DAYPART = "09-23"
SIZE = "W30x30Hcm"
_CN = {1: "一", 2: "兩", 3: "三"}


def is_cart(r):
    return bool(r.get("is_cart")) or r.get("media") == CART


def days_text(months):
    return f"執行前三週提供檔案審核確認，帆布材質含製作一次，從上掛日開始起算共{_CN.get(int(months), months)}個月"


def price(carts):
    return int(PRICE_PER_100 * int(carts) / 100)


def make_row(store, carts, months, ndays, gift=False):
    return {
        "media": CART, "region": (store or "").strip() or "XX店", "station": STATION,
        "program_num": f"{int(carts)}台手推車", "daypart": DAYPART, "seconds": 0, "size_text": SIZE,
        "spots": 0, "schedule": [0] * int(ndays),
        "rate_display": price(carts), "pkg_display": "贈送" if gift else "搭贈",
        "is_pkg_member": False, "nat_pkg_display": 0, "is_cart": True,
        "days_text": days_text(months), "spots_text": "1", "skip_store_total": True,
    }


def make_rows(stores, months, ndays, gift_stores=()):
    """stores／gift_stores：[(店名, 台數)]。回傳手推車列（搭贈在前、贈送在後）。"""
    return ([make_row(s, c, months, ndays) for s, c in stores]
            + [make_row(s, c, months, ndays, gift=True) for s, c in gift_stores])


def secs(rows):
    """CUE 標題／廣告規格用的秒數（手推車列不算）。"""
    return sorted({r["seconds"] for r in rows if not is_cart(r)})

"""萬家福手推車收費列（2026-12-23 Jonathan：手推車沒有一般搭贈，每列都要金額；只有專案贈送例外）。

- 每家店：店名、台數、專案價（業務填，預設＝定價每 100 台 60,000）。
- 手推車金額「另外加在總預算上」：CUE 專案價合計＝總預算＋手推車；其他平台照總預算分配不受影響。
- 渲染時每列專案價分配（row_net）先扣掉手推車金額再分給其他列；跨月拆表手推車金額整筆算第一個月。
獨立新模組：Streamlit Cloud 推版後新模組必定重新載入。
"""
import cart_media as _cm


def _num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def make_rows(stores, months, ndays):
    """stores：[(店名, 台數, 專案價)]。"""
    rows = []
    for s, q, net in stores:
        r = _cm.make_row(s, q, months, ndays)
        r["pkg_display"] = int(round(net if _num(net) else _cm.price(q)))
        rows.append(r)
    return rows


def paid_total(rows):
    """手推車收費列的專案價合計（贈送列寫「贈送」不算）。"""
    return sum(int(r["pkg_display"]) for r in rows if _cm.is_cart(r) and _num(r.get("pkg_display")))


def month_budgets(total, plan):
    """跨月拆表各月專案價：手推車金額照它出現的月份（第一個月）整筆算，其餘照付費比例分。"""
    import month_split as _ms
    carts = [paid_total(p[2]) for p in plan]
    rest = _ms.month_amounts(total - sum(carts), [p[3] for p in plan])
    return [a + b for a, b in zip(rest, carts)]

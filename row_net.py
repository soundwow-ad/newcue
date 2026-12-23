"""CUE 每列「專案價」改顯示該列實際分到的實收（Jonathan 12-21：定價是定價、專案價是專案價）。

原本非全省的列，專案價欄直接放定價×檔次（與定價欄同數字），全省聯播合併格放全省聯播定價，
只有 Total 列才是實收 → 客戶看各列加總對不上合計。
做法：渲染前把該表的實收（Total 列的專案價）照各付費單位的定價比例分下去：
- 一般列：權重＝pkg_display（原本就是定價×檔次）→ 改寫 pkg_display。
- 全省打包（is_pkg_member，同平台同 nat_pkg_display 為一包、合併一格）：權重＝nat_pkg_display → 改寫整包的 nat_pkg_display。
- 回饋／加贈列不分（照舊顯示「回饋」「加贈」）。
尾差給權重最大的那一份；各份加總＝實收。回傳新的 rows（複製），不改呼叫端的資料。
"""

FREE_FLAGS = ("is_rebate", "is_custom_bonus", "is_bonus_rebate", "is_bonus", "is_cart")   # is_cart：手推車（收費列自帶專案價、贈送列寫贈送）


def _num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def apply(rows, total):
    if not rows or not _num(total):
        return rows
    out = [dict(r) for r in rows]
    total = total - sum(int(r["pkg_display"]) for r in out   # 手推車收費列金額另加在總預算上（12-23），先扣掉
                        if r.get("is_cart") and _num(r.get("pkg_display")))
    units = {}     # key -> [權重, [列 index], 欄位]
    for i, r in enumerate(out):
        if any(r.get(f) for f in FREE_FLAGS):
            continue
        if r.get("is_pkg_member"):
            v = r.get("nat_pkg_display")
            if not _num(v):
                continue
            k = ("pkg", r.get("media"), v)
            u = units.setdefault(k, [v, [], "nat_pkg_display"])
            u[1].append(i)
        else:
            v = r.get("pkg_display")
            if not _num(v):
                continue
            units[("row", i)] = [v, [i], "pkg_display"]
    weight = sum(u[0] for u in units.values())
    if weight <= 0:
        return rows
    keys = list(units)
    alloc = {k: int(round(total * units[k][0] / weight)) for k in keys}
    big = max(keys, key=lambda k: units[k][0])
    alloc[big] += int(round(total)) - sum(alloc.values())
    for k in keys:
        _w, idxs, field = units[k]
        for i in idxs:
            out[i][field] = alloc[k]
    return out

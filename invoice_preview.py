# -*- coding: utf-8 -*-
"""發票申請預覽：把 🧾 發票資訊畫成仿 Ragic「發票申請單-V3」，讓送出的人再核對一次（Danny 2026-12-23）。

純函式（不依賴 streamlit）。發票申請單由程式建立在第 5 階段，目前只預覽。
"""
from html import escape

import invoice_info as ii
from ragic_order_preview import _BG, _CSS, _num


def resolved_items(snap, order_company=""):
    """每張發票，空白的抬頭／統編／開立公司補成實際會用的值（客戶主檔、訂檔公司對應）。"""
    from ragic_booking import order_from_cue as oc
    inp, cust = ii.input_of(snap), snap.get("customer") or {}
    comp = ii.company_full(inp, order_company or oc.default_company(snap))
    out = []
    for it in ii.build_items(snap, inp):
        out.append(dict(it, title=it["title"] or cust.get("名稱") or "", tax=it["tax"] or str(cust.get("統編") or ""),
                        company=it["company"] or comp))
    return out


def forms(snap, order_company=""):
    """要建幾張發票申請單：分兩次＝同一張單的「開立二次發票」；其餘一張發票一張單。[(主發票, 第二次或 None)]"""
    items = resolved_items(snap, order_company)
    if ii.input_of(snap)["mode"] == ii.TWICE and len(items) >= 2:
        return [(items[0], items[1])] + [(it, None) for it in items[2:]]
    return [(it, None) for it in items]


def _money(v):
    return "" if v is None else f"{int(v):,}"


def summary_html(items):
    """每張發票一列：開立日、應開金額、抬頭、統編、開立公司；缺的標紅。"""
    out = ["<table><tr>" + "".join(f"<th>{h}</th>" for h in
                                    ("發票", "開立日", "應開金額(未稅)", "抬頭", "統編", "開立公司")) + "</tr>"]
    for i, it in enumerate(items, 1):
        cells = [f"第{i}張" + (f"（{it['label']}）" if it["label"] else ""), ii.slash(it["date"]), _money(it["amount"]),
                 it["title"], it["tax"], it["company"]]
        out.append("<tr>" + "".join(f'<td class="{"" if c else "miss"}">{escape(str(c)) or "未填"}</td>' for c in cells) + "</tr>")
    known = [int(it["amount"]) for it in items if it["amount"] is not None]
    out.append(f'<tr class="tot"><td colspan="2">共 {len(items)} 張</td><td colspan="4">合計 {sum(known):,}</td></tr></table>')
    return "".join(out)


def invoice_html(snap, orders=None, *, applicant="", sign=""):
    """整份發票預覽：上方每張發票摘要，下方逐張仿 Ragic 發票申請單。"""
    inp, cust, orders = ii.input_of(snap), snap.get("customer") or {}, orders or []
    comp = orders[0].公司 if orders else ""
    remark = ii.remark(snap, inp)
    out = [_CSS, '<div class="rg"><div class="note">發票申請單預覽（🔗＝Ragic 選訂檔單號後自動帶入；紅底＝還沒填）</div>',
           "<h4>要開的發票</h4>", summary_html(resolved_items(snap, comp))]
    fs = forms(snap, comp)
    by_wave = inp["mode"] == ii.BY_WAVE
    for i, (it, second) in enumerate(fs):
        part = [orders[i]] if by_wave and i < len(orders) else orders
        rows = [r for d in part for r in d.收入明細]
        disc, reb = (_num(part[0].現折pct), _num(part[0].退佣)) if part else (_num(ii.order_disc(inp)), 0)
        net = sum(_num(r.get("實收金額未稅")) for r in rows)
        after = sum(_num(r.get("實收金額未稅")) * (0.3 if r.get("類別") == "交換" else 1) for r in rows) * (1 - disc) * (1 - reb)
        first = part[0] if part else None
        g = lambda name: getattr(first, name, "") if first else ""   # noqa: E731
        join = lambda v: "、".join(v) if isinstance(v, (list, tuple)) else str(v or "")   # noqa: E731
        cue = "、".join(f"{d.CUE號 or '(CUE號)'}-{d.波段}-{len(orders)}" for d in part)
        # (欄名, 值, 種類)：f＝系統寫入必填、t＝選填、a＝Ragic 帶入
        cells = [("申請人", applicant, "f"), ("訂檔單號", "（送出訂檔後產生）", "a"), ("CUE", cue, "a"),
                 ("訂檔CUE表／回簽檔", sign, "a"),
                 ("客戶", cust.get("名稱"), "a"), ("產品名稱", g("產品名稱"), "a"), ("業務", join(g("業務開發客戶")), "a"),
                 ("平台", "、".join(dict.fromkeys(join(d.平台) for d in part)), "a"),
                 ("付款條件", g("付款條件") or cust.get("付款條件"), "a"), ("收款日期", g("收款日期"), "a"),
                 ("現折%", f"{disc * 100:g}%", "a"), ("退佣", f"{reb * 100:g}%", "a"),
                 ("實收金額總計(未稅)", f"{net:,.0f}" if rows else "", "a"), ("除佣實收總計(未稅)", f"{after:,.0f}" if rows else "", "a"),
                 ("開立發票資料", "從訂檔", "f"), ("開立公司", it["company"], "f"),
                 ("抬頭", it["title"], "f"), ("開立發票統編", it["tax"], "f"), ("發票開立日", ii.slash(it["date"]), "f"),
                 ("應開金額(未稅)", _money(it["amount"]) + "（寫在備註）" if it["amount"] is not None else "", "f")]
        if second:
            cells += [("開立二次發票", "待開立", "f"), ("二次開立發票日", ii.slash(second["date"]), "f"),
                      ("第二次金額(未稅)", _money(second["amount"]) + "（寫在備註）" if second["amount"] is not None else "", "f"),
                      ("", "", "t")]
        out.append(f"<h4>發票申請單 {i + 1}／{len(fs)}" + (f"（{escape(it['label'])}）" if it["label"] and not second else "") + "</h4><table>")
        for n in range(0, len(cells), 4):
            out.append("<tr>")
            for name, v, kind in cells[n:n + 4]:
                v = str(v or "")
                cls = "v lk" if kind == "a" else ("v miss" if kind == "f" and not v else "v")
                out.append(f'<td class="l" style="background:{_BG["p" if kind == "f" else "o"]}">{escape(name)}</td>'
                           f'<td class="{cls}">{escape(v)}</td>')
            out.append("</tr>")
        out.append(f'<tr><td class="l" style="background:{_BG["p"]}">備註</td><td class="v" colspan="7">'
                   f'{escape(remark).replace(chr(10), "<br>")}</td></tr></table>')
    out.append("</div>")
    return "".join(out)

# -*- coding: utf-8 -*-
"""健康視CUE 凱絡格式（spec：docs/specs/健康視CUE_2008格式.md「凱絡」節；樣張：統一 PH9.0 1201-1229／0104-0129）。
報價／曝光與健康視相同（health_cue.calc_rows），只換凱絡版面：
每個走期一個工作表；A.C 3% 顯示「-」（不收，同 simple_excel_agency 凱絡）；VAT＝Sub-Total×5%；
整頁都是回饋（實收 0）時 Sub-Total 顯示回饋文字（紅），VAT／Grand-Total 空白。"""
import io
from datetime import date

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, Side

import health_cue as h

FORMAT = "凱絡"
TITLE = "凱絡媒體服務(股)公司媒體排期表"
HEADS = ["媒體別", "通路", "時段", "素材", "播出家數", "定價\n(Net)", "總曝光次數", "專案價\n(Net)", "執行日期"]


def render_agency(sales_map, pricing=None):
    """代理商CUE →「全民健康視（凱絡）」：健康視畫面、格式固定凱絡（與 2008傳媒 分開兩個入口）。"""
    import inspect

    import streamlit as st
    if "formats" not in inspect.signature(h.render_health_cue).parameters:
        st.warning("程式剛更新，請到 Streamlit 的 Manage app → Reboot app 後再試。")
        return
    h.render_health_cue(sales_map, pricing, formats=[FORMAT])


def _md(d):
    return f"{d.month}/{d.day}"


def sheets_of(rows):
    """依走期（開始, 結束）分頁，保持列的原順序。回傳 [(start, end, [(row_index, row)])]。"""
    out, idx = [], {}
    for i, r in enumerate(rows):
        k = (r["start"], r["end"])
        if k not in idx:
            idx[k] = len(out)
            out.append((r["start"], r["end"], []))
        out[idx[k]][2].append((i, r))
    return out


def sheet_fees(items):
    """一頁的 Sub-Total／VAT／Grand；整頁實收 0 時 label＝第一個回饋文字（VAT／Grand 為 None）。"""
    net = sum(it["net"] for it in items)
    if net == 0:
        label = next((it["label"] for it in items if it["label"]), "專案回饋")
        return {"net": 0, "label": label, "vat": None, "grand": None}
    vat = h._rnd(net * h.VAT)
    return {"net": net, "label": "", "vat": vat, "grand": net + vat}


def remarks(start, sign_deadline, fee):
    """凱絡備註；回傳 [(文字, 顏色)]，第 5 點請款說明紅字。"""
    sd = (f"{_md(sign_deadline)}({'一二三四五六日'[sign_deadline.weekday()]})" if isinstance(sign_deadline, date)
          else "__/__(__)")
    bill = f"${fee['net']:,}(Net)" if not fee["label"] else fee["label"]
    return [
        ("1.更改媒體排期表請於播出前十個工作天通知。", None),
        ("2.以上報價僅適用於本次的專案優惠價，而非代表媒體單次購買價格；若中途停Cue，則已執行之廣告檔次，以單檔單次計費。", None),
        ("3.客戶選擇凱絡公司提供的媒體服務，客戶並同意接受凱絡公司的條款（CARAT TERMS OF BUSINESS）的約束。 "
         "CARAT TERMS OF BUSINESS網址：http://file.carat.com.tw/legal/Carat_terms_of_business.pdf。", None),
        (f"4.請於{sd}中午前簽回Cue表確認，並傳真至(02)2717-3011，謝謝", None),
        (f"5.請款說明：{start.month}月媒體費{bill}", "FF0000"),
        ("6.若遇不可抗力因素致媒體長期停播，將按實際播出天數與曝光量，依專案優惠比例核算結案。", None),   # 12-16 Jonathan：所有健康視 CUE 加不可抗力停播條款
        ("7.■以下請PM填寫：", None),
        ("★廣告稿件已送品牌創意檢視表電子化系統核准製作?", None),
        ("□是，文件編號__________________費用分攤明細__________________。", None),
        ("□否，請於上CUE前完成電子流程送簽。", None),
    ]


# =============================================================================
# Excel（值版）
# =============================================================================
_FN = "微軟正黑體"
_T, _M = Side(style="thin"), Side(style="medium")
_C = Alignment(horizontal="center", vertical="center", wrap_text=True)
_L = Alignment(horizontal="left", vertical="center")
_R = Alignment(horizontal="right", vertical="center")
_ACC = '_("$"* #,##0_);_("$"* \\(#,##0\\);_("$"* "-"??_);_(@_)'
_NUM = "#,##0"
_LAST = 9   # I 欄（執行日期，樣張 I:AJ 合併，這裡用一個寬欄）


def _font(size=10, bold=False, color=None):
    return Font(name=_FN, size=size, bold=bold, color=color)


def _box(ws, r1, r2, c1=1, c2=_LAST):
    for r in range(r1, r2 + 1):
        for c in range(c1, c2 + 1):
            b = ws.cell(r, c).border
            ws.cell(r, c).border = Border(left=_M if c == c1 else b.left, right=_M if c == c2 else b.right,
                                          top=_M if r == r1 else b.top, bottom=_M if r == r2 else b.bottom)


def _fill_sheet(ws, d, start, end, pairs, items, made):
    for col, w in {"A": 16, "B": 16, "C": 14, "D": 20, "E": 12, "F": 14, "G": 13, "H": 14, "I": 80}.items():
        ws.column_dimensions[col].width = w

    def put(r, c, v, font=None, align=None, fmt=None):
        cell = ws.cell(r, c, v)
        cell.font = font or _font()
        if align:
            cell.alignment = align
        if fmt:
            cell.number_format = fmt
        return cell

    put(1, 1, TITLE, _font(14, True))
    for r, (lab, val) in enumerate([("客　戶：", d.get("client", "")), ("產　品：", d.get("ad_name", "")),
                                    ("日　期：", f"{made:%Y/%m/%d}")], start=2):
        put(r, 7, lab, _font(11), _R)
        put(r, 8, val, _font(11), _L)
    put(4, 1, f"{start.year}年{start.month}月")
    put(5, 1, f"{start:%Y.%m.%d}-{end:%Y.%m.%d}", _font(11))
    for r, hgt in {1: 18, 5: 16, 6: 18, 7: 18, 8: 18}.items():
        ws.row_dimensions[r].height = hgt

    for c, t in enumerate(HEADS, start=1):
        ws.merge_cells(start_row=6, start_column=c, end_row=8, end_column=c)
        put(6, c, t, _font(10, True), _C)
    D0 = 9
    for k, ((_i, row), it) in enumerate(zip(pairs, items)):
        r = D0 + k
        ws.row_dimensions[r].height = 40
        vals = [h.PLATFORM, "全台全科診所", "07:00-22:00", f"{row['seconds']}秒影片\n1920x1080 (MP4)", "300面"]
        for c, v in enumerate(vals, start=1):
            put(r, c, v, align=_C)
        put(r, 6, it["list"], align=_R, fmt=_ACC)
        put(r, 7, it["impressions"], align=_C, fmt=_NUM)
        if it["label"]:
            put(r, 8, it["label"], _font(10, True, "FF0000"), _C)
        else:
            put(r, 8, it["net"], _font(10, True), _R, _ACC)
        put(r, 9, f"{_md(row['start'])}-{_md(row['end'])}", align=_C)
    last = D0 + len(pairs) - 1
    for r in range(6, last + 1):
        for c in range(1, _LAST + 1):
            ws.cell(r, c).border = Border(left=_T, right=_T, top=_T, bottom=_T)
    _box(ws, 6, last)
    for c in range(1, _LAST + 1):   # 表頭底線細、資料底線粗（同樣張）
        b = ws.cell(last, c).border
        ws.cell(last, c).border = Border(left=b.left, right=b.right, top=b.top, bottom=_M)

    f = sheet_fees(items)
    g0 = last + 3                   # 費用區（樣張 G12:H15）
    ws.row_dimensions[last + 1].height = 16
    _box(ws, last + 1, last + 1)
    labels = [("Sub-Total", f["label"] or f["net"]), ("A.C　3%", "-"), ("VAT　5%", f["vat"]),
              ("Grand-Total", f["grand"])]
    for k, (lab, val) in enumerate(labels):
        r = g0 + k
        ws.row_dimensions[r].height = 20
        bold = lab == "Grand-Total"
        put(r, 7, lab, _font(10, bold))
        red = k == 0 and bool(f["label"])
        if val is not None:
            put(r, 8, val, _font(10, bold, "FF0000" if red else None), _R, None if isinstance(val, str) else _NUM)
    for c in (7, 8):
        ws.cell(g0 + 2, c).border = Border(bottom=_T)
        ws.cell(g0 + 3, c).border = Border(bottom=_M)
    fee_end = g0 + 5
    _box(ws, last + 2, fee_end)

    sg = fee_end + 1                # 簽核列
    ws.row_dimensions[sg + 1].height = 30
    put(sg + 1, 1, "部主管：_________")
    put(sg + 1, 4, "課主管：_________")
    put(sg + 1, 7, "媒體窗口：_________")
    put(sg + 1, 9, "承辦PM：_________", align=Alignment(horizontal="center", vertical="center"))
    _box(ws, sg, sg + 2)
    _box(ws, sg + 3, sg + 3)

    rr = sg + 4                     # 備註
    rem = remarks(start, d.get("sign_deadline"), f)
    ws.merge_cells(start_row=rr, start_column=1, end_row=rr + len(rem) - 1, end_column=1)
    put(rr, 1, "備\n\n\n\n註", _font(10, True), _C)
    for k, (text, color) in enumerate(rem):
        ws.row_dimensions[rr + k].height = 18
        put(rr + k, 2, text, _font(10, color=color), _L)
        ws.cell(rr + k, 2).border = Border(left=_T)
    _box(ws, rr, rr + len(rem) - 1)

    ws.page_setup.orientation = "landscape"
    ws.page_setup.paperSize = 9
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = 1, 1
    ws.print_area = f"A1:I{rr + len(rem) - 1}"


def build_excel(d, made=None):
    """d：同 health_cue.build_excel。每個走期一頁。回傳 xlsx bytes。"""
    rows = h.rows_of(d)
    items, _tot = h.calc_rows(rows, d.get("pricing"))
    made = made or date.today()
    wb = Workbook()
    first = True
    for start, end, pairs in sheets_of(rows):
        title = f"{h.PLATFORM} {start:%m%d}-{end:%m%d}"
        ws = wb.active if first else wb.create_sheet()
        ws.title = title[:31]
        first = False
        _fill_sheet(ws, d, start, end, pairs, [items[i] for i, _r in pairs], made)
    buf = io.BytesIO()
    import col_autofit as _caf   # 12-28：秒數規格等字放不下就加寬（Cristy：字不要被切掉）
    for _ws in wb.worksheets:
        _caf.autofit(_ws)
    wb.save(buf)
    return buf.getvalue()


def preview_html(d, made=None):
    from utils import html_escape as e
    rows = h.rows_of(d)
    items, _tot = h.calc_rows(rows, d.get("pricing"))
    made = made or date.today()
    th = "".join(f"<th>{x.replace(chr(10), '<br>')}</th>" for x in HEADS)
    parts = []
    for start, end, pairs in sheets_of(rows):
        its = [items[i] for i, _r in pairs]
        f = sheet_fees(its)
        td = ""
        for (_i, row), it in zip(pairs, its):
            price = (f"<b style='color:#f00'>{e(it['label'])}</b>" if it["label"] else f"<b>${it['net']:,}</b>")
            td += (f"<tr><td>{h.PLATFORM}</td><td>全台全科診所</td><td>07:00-22:00</td>"
                   f"<td>{row['seconds']}秒影片<br>1920x1080 (MP4)</td><td>300面</td><td>${it['list']:,}</td>"
                   f"<td>{it['impressions']:,}</td><td>{price}</td><td>{_md(row['start'])}-{_md(row['end'])}</td></tr>")
        sub = f"<span style='color:#f00'>{e(f['label'])}</span>" if f["label"] else f"{f['net']:,}"
        fee = "".join(f"<tr><td style='padding-right:16px'>{a}</td><td style='text-align:right'>{b}</td></tr>" for a, b in [
            ("Sub-Total", sub), ("A.C　3%", "-"), ("VAT　5%", "" if f["vat"] is None else f"{f['vat']:,}"),
            ("<b>Grand-Total</b>", "" if f["grand"] is None else f"<b>{f['grand']:,}</b>")])
        rem = "".join(f"<div style='color:#{c or '000'}'>{e(t)}</div>"
                      for t, c in remarks(start, d.get("sign_deadline"), f))
        parts.append(f"""<div style="margin-bottom:18px">
<div style="font-size:16px;font-weight:bold">{TITLE}</div>
<div>客戶：{e(d.get('client', ''))}　產品：{e(d.get('ad_name', ''))}　日期：{made:%Y/%m/%d}</div>
<div>{start.year}年{start.month}月　{start:%Y.%m.%d}-{end:%Y.%m.%d}</div>
<table border=1 cellspacing=0 cellpadding=4 style="border-collapse:collapse;text-align:center;margin:6px 0">
<tr>{th}</tr>{td}</table><table style="margin-left:auto;margin-right:30%">{fee}</table>{rem}</div>""")
    return ("<div style=\"font-family:'Microsoft JhengHei',sans-serif;font-size:12px\">"
            + "<hr>".join(parts) + "</div>")

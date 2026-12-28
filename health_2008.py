# -*- coding: utf-8 -*-
"""健康視CUE 2008傳媒格式（spec：docs/specs/健康視CUE_2008格式.md）。
報價／曝光與健康視相同（health_cue.calc_rows），只換成 2008 版面：Client 抬頭、AC 3%、※ 備註。"""
import io

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, Side

import health_cue as h

FORMAT = "2008傳媒"
COMPANY = "2008傳媒行銷股份有限公司"
AC_DEFAULT = 3.0
MEDIA = "全民健康視\n全科診所"
DAYPART = "07:00-22:00"
REMARKS_FIXED = [
    ("※廣告覆蓋範圍合作診間，唯各診所休診日不一，實際播出頻次與時段將視個別診所營業狀態與合約投放期彈性調整。", None),
    ("※廣告素材至少需要播出日之7天前給予(週六.週日除外)，若無如期給予素材檔次會如期順延", None),
    ("※ 若實際曝光次數未達約定標準，將協助延長執行期間，直至達成約定曝光次數為止。", "0000FF"),
    ("※若遇不可抗力因素致媒體長期停播，將按實際播出天數與曝光量，依專案優惠比例核算結案。", None),   # 12-16 Jonathan：所有健康視 CUE 加不可抗力停播條款
]
EXTRA_REMARK_DEFAULT = "※ 若後續年度總發稿量達100萬，符合年約需求則贈送一組專案回饋，剩餘之回饋執行方式待後續客戶提供"


def fees(net, ac_pct=AC_DEFAULT):
    """Budget／AC／Tax／TOTAL（同 agency_cue._build_fees 2008：Tax＝(Budget＋AC)×5%，四捨五入）。"""
    ac = h._rnd(net * float(ac_pct) / 100.0)
    tax = h._rnd((net + ac) * h.VAT)
    return {"budget": net, "ac_pct": float(ac_pct), "ac": ac, "tax": tax, "total": net + ac + tax}


def list_total(rows, pricing=None):
    """定價合計：各列未四捨五入定價加總後才四捨五入（同樣張 Excel SUM：416,666.7＋104,166.7＝520,833）。"""
    total = 0.0
    for row in rows:
        list_tax, direct, _p = (pricing or h.DEFAULT_PRICING)[int(row["seconds"])]
        imp = row.get("impressions")
        total += (list_tax / (1 + h.VAT) * (float(imp) / h.BASE_IMPRESSIONS if imp is not None
                                           else float(row.get("net") or 0) / direct))
    return h._rnd(total)


def remarks(extra=None):
    """固定三點＋補充備註（每行一點、藍字；extra None＝預設那句）。"""
    extra = EXTRA_REMARK_DEFAULT if extra is None else extra
    lines = [s.strip() for s in str(extra or "").splitlines() if s.strip()]
    return REMARKS_FIXED + [(s, "0000FF") for s in lines]


def render_agency(sales_map, pricing=None):
    """代理商CUE →「全民健康視（2008傳媒）」：健康視畫面、格式固定 2008傳媒（凱絡另一個入口，見 health_carat）。
    新函式放新模組（Cloud 舊模組不會有）；health_cue 若仍是舊版（不收 formats）提示 Reboot。"""
    import inspect

    import streamlit as st
    if "formats" not in inspect.signature(h.render_health_cue).parameters:
        st.warning("程式剛更新，請到 Streamlit 的 Manage app → Reboot app 後再試。")
        return
    h.render_health_cue(sales_map, pricing, formats=[FORMAT])


def _md(d):
    return f"{d.month}/{d.day}"


def run_text(row):
    return f"{_md(row['start'])}-{_md(row['end'])}"


def period_text(rows):
    s, e = min(r["start"] for r in rows), max(r["end"] for r in rows)
    return f"{s.year}/{s.month}/{s.day}-{e.year}/{e.month}/{e.day}"


def ac_label(pct):
    return f"AC {pct:g}%"


# =============================================================================
# Excel（值版）
# =============================================================================
_FN = "微軟正黑體"
_THIN, _MED = Side(style="thin"), Side(style="medium")
_C = Alignment(horizontal="center", vertical="center", wrap_text=True)
_L = Alignment(horizontal="left", vertical="center")
_R = Alignment(horizontal="right", vertical="center")
_ACC = '_("$"* #,##0_);_("$"* (#,##0);_("$"* "-"_);_(@_)'   # $ 靠左、數字靠右（同樣張）
_NUM = "#,##0"


def _font(size=12, bold=False, color=None):
    return Font(name=_FN, size=size, bold=bold, color=color)


def build_excel(d, ac_pct=AC_DEFAULT, extra_remarks=None):
    """d：同 health_cue.build_excel（client／ad_name／rows／pricing…）。回傳 xlsx bytes。"""
    rows = h.rows_of(d)
    items, tot = h.calc_rows(rows, d.get("pricing"))
    f = fees(tot["net"], ac_pct)
    n = len(rows)
    wb = Workbook()
    ws = wb.active
    ws.title = h.PLATFORM
    for col, w in {"A": 19, "B": 19, "C": 22, "D": 33, "E": 18, "F": 20, "G": 21}.items():
        ws.column_dimensions[col].width = w

    def put(r, c, v, font=None, align=None, fmt=None):
        cell = ws.cell(r, c, v)
        cell.font = font or _font()
        if align:
            cell.alignment = align
        if fmt:
            cell.number_format = fmt
        return cell

    head = [("Client", d.get("client", "")), ("Media Agency", COMPANY), ("Advertising Agency", ""),
            ("Product", d.get("ad_name", "")), ("Campaign", ""), ("Period", period_text(rows))]
    for i, (lab, val) in enumerate(head, start=1):
        ws.row_dimensions[i].height = 24
        put(i, 1, lab, _font(14), _L)
        put(i, 2, val, _font(14), _L)

    H, D0 = 8, 9                     # 表頭列、第一筆資料列
    T = D0 + n                       # 合計列
    ws.row_dimensions[H].height = 42
    for c, t in enumerate(["媒體型態", "播出時段", "定價", "單位", "總曝光次數", "合計", "執行說明"], start=1):
        put(H, c, t, align=_C)
    same_run = len({run_text(r) for r in rows}) == 1
    for i, (row, it) in enumerate(zip(rows, items)):
        r = D0 + i
        ws.row_dimensions[r].height = 48
        put(r, 1, MEDIA, align=_C)
        put(r, 2, DAYPART, align=_C)
        put(r, 3, it["list"], align=_R, fmt=_ACC)
        put(r, 4, f"{row['seconds']}秒\n影片/影像 1920x1080 (MP4)", align=_C)
        put(r, 5, it["impressions"], align=_C, fmt=_NUM)
        if it["label"]:
            put(r, 6, it["label"], _font(color="0000FF"), _C)
        else:
            put(r, 6, it["net"], align=_R, fmt=_ACC)
        if not same_run or i == 0:
            put(r, 7, run_text(row), align=_C)
    if same_run and n > 1:
        ws.merge_cells(start_row=D0, start_column=7, end_row=T - 1, end_column=7)
    ws.row_dimensions[T].height = 30
    put(T, 3, list_total(rows, d.get("pricing")), align=_R, fmt=_ACC)
    put(T, 5, tot["impressions"], align=_C, fmt=_NUM)
    put(T, 6, tot["net"], align=_R, fmt=_ACC)
    for r in range(H, T + 1):
        for c in range(1, 8):
            ws.cell(r, c).border = Border(left=_MED if c == 1 else _THIN, right=_MED if c == 7 else _THIN,
                                          top=_MED if r in (H, D0, T) else _THIN,
                                          bottom=_MED if r in (H, T) else _THIN)

    fr = T + 2                       # 費用區
    for i, (lab, val) in enumerate([("Budget (net) :", f["budget"]), (f"{ac_label(f['ac_pct'])} :", f["ac"]),
                                    ("5% Tax :", f["tax"]), ("TOTAL :", f["total"])]):
        r = fr + i
        ws.row_dimensions[r].height = 26
        put(r, 5, lab, _font(13), _R)
        put(r, 6, val, _font(13), _R, _ACC)
        for c in (5, 6):
            ws.cell(r, c).border = Border(bottom=_THIN)

    rr = fr + 5                      # 備註
    for i, (text, color) in enumerate(remarks(extra_remarks)):
        ws.row_dimensions[rr + i].height = 24
        put(rr + i, 1, text, _font(13, color=color), _L)

    ws.page_setup.orientation = "landscape"
    ws.page_setup.paperSize = 9
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = 1, 1
    ws.print_area = f"A1:G{rr + len(remarks(extra_remarks))}"
    buf = io.BytesIO()
    import col_autofit as _caf   # 12-28：秒數規格等字放不下就加寬（Cristy：字不要被切掉）
    for _ws in wb.worksheets:
        _caf.autofit(_ws)
    wb.save(buf)
    return buf.getvalue()


# =============================================================================
# 預覽
# =============================================================================
def preview_html(d, ac_pct=AC_DEFAULT, extra_remarks=None):
    from utils import html_escape as e
    rows = h.rows_of(d)
    items, tot = h.calc_rows(rows, d.get("pricing"))
    f = fees(tot["net"], ac_pct)
    same_run = len({run_text(r) for r in rows}) == 1
    head = "".join(f"<tr><td style='padding-right:24px'>{a}</td><td>{e(b)}</td></tr>" for a, b in [
        ("Client", d.get("client", "")), ("Media Agency", COMPANY), ("Advertising Agency", ""),
        ("Product", d.get("ad_name", "")), ("Campaign", ""), ("Period", period_text(rows))])
    th = "".join(f"<th>{x}</th>" for x in ["媒體型態", "播出時段", "定價", "單位", "總曝光次數", "合計", "執行說明"])
    td = ""
    for i, (row, it) in enumerate(zip(rows, items)):
        price = f"<span style='color:#00f'>{e(it['label'])}</span>" if it["label"] else f"${it['net']:,}"
        run = ""
        if not same_run:
            run = f"<td>{run_text(row)}</td>"
        elif i == 0:
            run = f"<td rowspan='{len(rows)}'>{run_text(row)}</td>"
        td += (f"<tr><td>全民健康視<br>全科診所</td><td>{DAYPART}</td><td>${it['list']:,}</td>"
               f"<td>{row['seconds']}秒<br>影片/影像 1920x1080 (MP4)</td><td>{it['impressions']:,}</td>"
               f"<td>{price}</td>{run}</tr>")
    td += (f"<tr><td></td><td></td><td>${list_total(rows, d.get('pricing')):,}</td><td></td><td>{tot['impressions']:,}</td>"
           f"<td>${tot['net']:,}</td><td></td></tr>")
    fee = "".join(f"<tr><td style='text-align:right;padding-right:12px'>{a}</td><td style='text-align:right'>${b:,}</td></tr>"
                  for a, b in [("Budget (net) :", f["budget"]), (f"{ac_label(f['ac_pct'])} :", f["ac"]),
                               ("5% Tax :", f["tax"]), ("TOTAL :", f["total"])])
    rem = "".join(f"<div style='color:#{c or '000'}'>{e(t)}</div>" for t, c in remarks(extra_remarks))
    return f"""<div style="font-family:'Microsoft JhengHei',sans-serif;font-size:13px">
<table style="margin-bottom:8px">{head}</table>
<table border=1 cellspacing=0 cellpadding=5 style="border-collapse:collapse;text-align:center">
<tr>{th}</tr>{td}</table>
<table style="margin:8px 0 8px auto">{fee}</table>{rem}</div>"""

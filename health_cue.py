# -*- coding: utf-8 -*-
"""健康視CUE（全民健康視，診所螢幕）：單列、走期區間、無每日檔次（spec：docs/specs/健康視CUE.md）。
曝光次數＝384,000 × 預算 ÷ 該秒數 300面直客報價未稅；定價欄＝定價未稅 × 預算 ÷ 直客報價未稅（宜歆 11/3 #6-2）。
價格表讀 Google 設定表「HealthPricing」分頁，讀不到用下方內建值。
多列（宜歆 11/4 #9／#10）：第 2 列起為加贈／其他列；每列可自行填入曝光次數（定價＝定價未稅 × 曝光 ÷ 384,000），
專案價欄可改顯示紅字（公益贈檔等）。"""
import io
from datetime import date, timedelta

from openpyxl import Workbook
from openpyxl.drawing.image import Image as OpenpyxlImage
from openpyxl.styles import Alignment, Border, Font, Side

PLATFORM = "全民健康視"
BASE_IMPRESSIONS = 384000   # 每一個「300面直客報價未稅」的曝光次數（各秒數相同；11/3 起由專案價改直客報價）
VAT = 0.05
# 秒數 → (定價含稅, 300面直客報價未稅, 專案價含稅)；未稅＝含稅 ÷ 1.05（宜歆 10/29 #6）
# 計算基準＝300面直客報價未稅（宜歆 11/3 #6-2：改 300 面後賣價異動）；專案價含稅只留著參考
DEFAULT_PRICING = {
    10: (262500, 200000, 175000),
    15: (393750, 300000, 262500),
    20: (525000, 400000, 315000),
    25: (656250, 500000, 420000),
    30: (787500, 600000, 472500),
}
FORMATS = ["東吳", "聲活", "鉑霖", "2008傳媒", "凱絡"]   # 2008傳媒／凱絡 版面見 health_2008.py／health_carat.py
BRANDS = {   # 抬頭與 FROM 公司（版面同參考檔，只換文字；鉑霖另加 Mobi 標誌）
    "東吳": ("東吳廣告-媒體計劃排程表 Media Schedule", "東吳廣告"),
    "聲活": ("聲活數位-媒體計劃排程表 Media Schedule", "聲活數位"),
    "鉑霖": ("鉑霖行動行銷-媒體計劃排程表 Mobi Media Schedule", "鉑霖行動行銷"),
    "元朗": ("元朗-媒體計劃排程表 Media Schedule", "元朗有限公司"),   # 12-16：交換專案CUE 只交換健康視用（交換合約抬頭）
}
DAYS_OPTIONS = ["週一至週五", "每日"]
IMP_MODES = ["依實收自動算", "自行填入"]   # 宜歆 11/4 #10：送檔時業務直接填曝光次數
MAX_EXTRA = 5                              # 加贈／其他列上限（#9）


def _rnd(x):
    return int(x + 0.5) if x >= 0 else -int(-x + 0.5)


def calc(seconds, budget, pricing=None):
    """回傳 {"impressions","list","net","vat","gross"}（皆整數）。"""
    list_tax, direct, _proj_tax = (pricing or DEFAULT_PRICING)[int(seconds)]
    budget = float(budget or 0)
    net = _rnd(budget)
    vat = _rnd(budget * VAT)
    return {"impressions": _rnd(BASE_IMPRESSIONS * budget / direct),
            "list": _rnd(list_tax / (1 + VAT) * budget / direct),
            "net": net, "vat": vat, "gross": net + vat}


def calc_row(row, pricing=None):
    """單列：row＝{"seconds","net","impressions"(None＝依實收自動算),"label"}。
    回傳 {"impressions","list","net","label"}；label 非空時專案價欄顯示紅字文字。"""
    list_tax, direct, _proj_tax = (pricing or DEFAULT_PRICING)[int(row["seconds"])]
    budget = float(row.get("net") or 0)
    imp = row.get("impressions")
    if imp is None:
        imp, lst = _rnd(BASE_IMPRESSIONS * budget / direct), _rnd(list_tax / (1 + VAT) * budget / direct)
    else:   # 自行填入曝光次數（#10：業務只填秒數、曝光、實收）
        imp = int(imp)
        lst = _rnd(list_tax / (1 + VAT) * imp / BASE_IMPRESSIONS)
    net = _rnd(budget)
    label = str(row.get("label") or "").strip() or ("贈檔" if net == 0 else "")
    return {"impressions": imp, "list": lst, "net": net, "label": label}


def calc_rows(rows, pricing=None):
    """多列：回傳 (各列 calc_row, 合計 {"impressions","list","net","vat","gross"})；VAT 依實收合計。"""
    items = [calc_row(r, pricing) for r in rows]
    net = sum(x["net"] for x in items)
    vat = _rnd(net * VAT)
    return items, {"impressions": sum(x["impressions"] for x in items), "list": sum(x["list"] for x in items),
                   "net": net, "vat": vat, "gross": net + vat}


def rows_of(d):
    """d["rows"]；舊資料（單列）由 seconds／budget／start／end／days 組成。"""
    if d.get("rows"):
        return d["rows"]
    return [{"seconds": d["seconds"], "start": d["start"], "end": d["end"], "days": d.get("days", DAYS_OPTIONS[0]),
             "net": d["budget"], "impressions": None, "label": ""}]


def count_days(start, end, days_opt):
    """走期內的執行天數（週一至週五只數平日）。"""
    n = (end - start).days + 1
    if n <= 0:
        return 0
    if days_opt == "每日":
        return n
    return sum(1 for i in range(n) if (start + timedelta(days=i)).weekday() < 5)


def roc_month(d):
    return f"{d.year - 1911}/{d.month}月"


def roc_date(d):
    return f"{d.year - 1911}/{d.month}/{d.day}"


def default_billing(end):
    """請款月份預設：播畢當月、播畢日過 25 號算下個月（Jonathan 12-21，全模式一致，見 remark_defaults.py）。"""
    import remark_defaults as _rd
    y, m = _rd.billing_ym(end)
    return roc_month(date(y, m, 1))


def default_payment(end):
    """付款兌現日預設：播畢後一個月（Jonathan 12-21，同其他模式）。"""
    import remark_defaults as _rd
    return _rd.payment_date(end)


def remarks(sign_deadline, billing_month, payment_date):
    """健康視專用備註（不用 utils.get_remarks_text）。回傳 [(文字, 顏色)]，顏色 None＝黑。"""
    d = (f"{sign_deadline:%Y/%m/%d} ({'一二三四五六日'[sign_deadline.weekday()]})" if sign_deadline else "____/__/__ (__)")
    pay = roc_date(payment_date) if isinstance(payment_date, date) else (str(payment_date or "").strip() or "___/__/__")
    return [
        (f"1. 請於 {d} 下午1500前回簽。", "FF0000"),
        ("2. 因應場域屬性，診所開診與休診時段不一，故不保證每家診所每日與各時段曝光次數維持一致，曝光記錄以後台系統數據為最終依據。", None),
        ("3. 託播方需於上檔前 5 個工作天，提供影片/影像 1920x1080 (MP4)。", "FF0000"),
        (f"4. 雙方同意費用請款月份 : {billing_month} ，如有修正必要，將另行告知，並視為正式合約之一部分。", None),
        (f"5. 付款兌現日期：{pay}前兌現。", None),
        ("6. 若實際曝光次數未達購買總量，將延長執行期至達成保證曝光數為止。", "0000FF"),
        ("7. 若遇不可抗力因素致媒體長期停播，將按實際播出天數與曝光量，依專案優惠比例核算結案。", None),   # 12-16 Jonathan：所有健康視 CUE 加不可抗力停播條款
    ]


def period_text(start, end, days_opt):
    return f"{start:%m/%d}-{end:%m/%d}\n執行{days_opt}"


def filename(client, seconds, budget, sales_nick="", ext="xlsx", today=None):
    today = today or date.today()
    parts = [today.strftime("%m%d"), client or "", f"{PLATFORM}({seconds}秒)", f"{budget / 10000:g}萬" if budget else ""]
    from utils import safe_filename
    return safe_filename(" ".join(p for p in parts if p) + (f"-{sales_nick}" if sales_nick else "")) + f".{ext}"


# =============================================================================
# Excel（值版；版面照參考檔 1151005 全民健康視 1123-1222）
# =============================================================================
_F = "微軟正黑體"
_MED, _THIN = Side(style="medium"), Side(style="thin")
_C = Alignment(horizontal="center", vertical="center", wrap_text=True)
_L = Alignment(horizontal="left", vertical="center")
_R = Alignment(horizontal="right", vertical="center")
_MONEY = '"$"#,##0_);[Red]\\("$"#,##0\\)'
_NUM = "#,##0_);[Red](#,##0)"


def _font(size, bold=False, color=None):
    return Font(name=_F, size=size, bold=bold, color=color)


def build_excel(d, logo_bytes=None):
    """d：{"format","client","advertiser","tax_id","ad_name","sales","rows"(見 rows_of),
    "sign_deadline","billing_month","payment_date"}（pricing 可選；舊單列欄位 seconds/budget/start/end/days 亦可）。
    回傳 xlsx bytes。資料列從第 9 列起，之後依序 Total、廣告主三列、備註。"""
    rows = rows_of(d)
    items, r = calc_rows(rows, d.get("pricing"))
    n = len(rows)
    T = 9 + n                     # Total 列
    title, company = BRANDS.get(d.get("format"), BRANDS["鉑霖"])
    wb = Workbook()
    ws = wb.active
    ws.title = "全民健康視"
    for col, w in {"A": 1.8, "B": 32.8, "C": 24.9, "D": 21.2, "E": 27.9, "F": 48.8, "G": 47.3,
                   "H": 30.3, "I": 33.0, "J": 33.0}.items():
        ws.column_dimensions[col].width = w
    heights = {1: 54, 2: 60, 3: 41.5, 4: 41.5, 5: 52.45, 6: 41.5, 7: 71, 8: 71, T: 87.75,
               T + 1: 87, T + 2: 87, T + 3: 87, T + 4: 40.5}
    heights.update({9 + i: 123 for i in range(n)})
    for row, h in heights.items():
        ws.row_dimensions[row].height = h

    def put(ref, val, font, align=None, fmt=None):
        c = ws[ref]
        c.value = val
        c.font = font
        if align:
            c.alignment = align
        if fmt:
            c.number_format = fmt
        return c

    put("B1", title, _font(36, True), _L)
    put("B2", "全民健康視專案", _font(30, True), _L)
    if logo_bytes:
        try:
            img = OpenpyxlImage(io.BytesIO(logo_bytes))
            scale = 150 / img.height
            img.height, img.width = 150, int(img.width * scale)
            img.anchor = "I1"
            ws.add_image(img)
        except Exception:  # noqa: BLE001
            pass
    put("B3", "TO：", _font(25, True), _L)
    put("C3", d.get("client", ""), _font(25, True), _L)
    put("B4", "FROM：", _font(25, True), _L)
    put("C4", f"{company} - {d.get('sales', '')}", _font(25, True), _L)
    put("B5", "客戶名稱：", _font(25, True), _L)
    put("C5", d.get("client", ""), _font(25, True), _L)
    put("B6", "廣告名稱：", _font(26, True), _L)
    put("C6", d.get("ad_name", ""), _font(26, True), _L)
    for row in (5, 6):
        for ci, col in enumerate("BCDEFGHIJ"):
            ws[f"{col}{row}"].border = Border(left=_MED if col == "B" else None, right=_MED if col == "J" else None,
                                              top=_MED if row == 5 else None, bottom=_MED)

    heads = ["頻道", "播出地區", "播出店數", "播出時間", "規格", "執行期間", "曝光次數", "定價", "專案價"]
    cols = "BCDEFGHIJ"
    for col, h in zip(cols, heads):
        ws.merge_cells(f"{col}7:{col}8")
        put(f"{col}7", h, _font(25, h == "專案價"), _C)
    fmts = [None] * 6 + [_NUM, _MONEY, _MONEY]
    for i, (row, it) in enumerate(zip(rows, items)):
        vals = [f"{PLATFORM}\n全科別診所", "全台", "300+面", "07:00-22:00",
                f"{row['seconds']}秒\n影片/影像 1920x1080 (MP4)",
                period_text(row["start"], row["end"], row.get("days") or DAYS_OPTIONS[0]),
                it["impressions"], it["list"], it["label"] or it["net"]]
        for col, v, f in zip(cols, vals, fmts):
            if col == "J" and it["label"]:   # 專案價欄改顯示紅字（公益贈檔等，#9）
                put(f"{col}{9 + i}", v, _font(26, True, "FF0000"), _C)
            else:
                put(f"{col}{9 + i}", v, _font(26, color="0000FF" if col == "J" else None), _C, f)
    put(f"F{T}", "Total", _font(25, True), _C)
    put(f"H{T}", r["impressions"], _font(26, True), _C, _NUM)
    put(f"I{T}", r["list"], _font(26, True), _C, _MONEY)
    put(f"J{T}", r["net"], _font(26, True, "0000FF"), _C, _MONEY)
    for row in range(7, T + 1):
        for col in cols:
            ws[f"{col}{row}"].border = Border(left=_MED if col == "B" else _THIN, right=_MED if col == "J" else _THIN,
                                              top=_MED if row in (7, 9, T) else (_THIN if row > 9 else None),
                                              bottom=_MED if row in (8, T) else _THIN)

    put(f"B{T + 1}", "廣  告  主：", _font(28, True), _L)
    put(f"C{T + 1}", d.get("advertiser") or d.get("client", ""), _font(28), _L)
    put(f"B{T + 2}", "統一編號：", _font(28, True), _L)
    put(f"C{T + 2}", d.get("tax_id", ""), _font(28), _L)
    put(f"B{T + 3}", "客戶簽章：", _font(28, True), _L)
    put(f"I{T + 1}", "製作 ", _font(25, True), _R)
    put(f"J{T + 1}", "客戶提供", _font(25, True), _C)
    put(f"I{T + 2}", "5% VAT ", _font(25, True), _R)
    put(f"J{T + 2}", r["vat"], _font(25, True), _C, _MONEY)
    put(f"I{T + 3}", "專案含稅價 ", _font(26, True, "0000FF"), _C)
    put(f"J{T + 3}", r["gross"], _font(30, True, "0000FF"), _C, _MONEY)
    for row in (T + 1, T + 2, T + 3):
        for col in cols:
            ws[f"{col}{row}"].border = Border(left=_MED if col in ("B", "I") else None,
                                              right=_MED if col in ("H", "I", "J") else None,
                                              top=_THIN if col in ("I", "J") and row > T + 1 else None,
                                              bottom=_MED if row == T + 3 else (_THIN if col in ("I", "J") else None))

    put(f"B{T + 4}", "Remarks：本排程表經雙方確認後視同合約之延伸，具同等法律約束力與效力", _font(26, True), _L)
    _rem = remarks(d.get("sign_deadline"), d.get("billing_month", ""), d.get("payment_date"))
    for i, (text, color) in enumerate(_rem):
        ws.row_dimensions[T + 5 + i].height = 34.5
        put(f"B{T + 5 + i}", text, _font(24, True, color), _L)

    ws.page_setup.orientation = "landscape"
    ws.page_setup.paperSize = 9
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = 1, 1
    ws.print_area = f"A1:J{T + 4 + len(_rem)}"
    buf = io.BytesIO()
    import col_autofit as _caf   # 12-28：秒數規格等字放不下就加寬（Cristy：字不要被切掉）
    for _ws in wb.worksheets:
        _caf.autofit(_ws)
    wb.save(buf)
    return buf.getvalue()


# =============================================================================
# 畫面
# =============================================================================
def preview_html(d, pricing=None):
    """簡單預覽（數字與備註），完整版面看下載的 Excel／PDF。"""
    from utils import html_escape as e
    rows = rows_of(d)
    items, r = calc_rows(rows, pricing or d.get("pricing"))
    title, company = BRANDS.get(d.get("format"), BRANDS["鉑霖"])
    th = "".join(f"<th>{h}</th>" for h in ["頻道", "播出地區", "播出店數", "播出時間", "規格", "執行期間", "曝光次數", "定價", "專案價"])
    td = ""
    for row, it in zip(rows, items):
        price = (f"<b style='color:#f00'>{e(it['label'])}</b>" if it["label"]
                 else f"<b style='color:#00f'>${it['net']:,}</b>")
        cells = [f"{PLATFORM}<br>全科別診所", "全台", "300+面", "07:00-22:00",
                 f"{row['seconds']}秒<br>影片/影像 1920x1080 (MP4)",
                 e(period_text(row["start"], row["end"], row.get("days") or DAYS_OPTIONS[0])).replace("\n", "<br>"),
                 f"{it['impressions']:,}", f"${it['list']:,}", price]
        td += "<tr>" + "".join(f"<td>{c}</td>" for c in cells) + "</tr>"
    rem = "".join(f"<div style='color:#{c or '000'}'>{e(t)}</div>"
                  for t, c in remarks(d["sign_deadline"], d["billing_month"], d["payment_date"]))
    return f"""<div style="font-family:'Microsoft JhengHei',sans-serif;font-size:13px">
<div style="font-size:18px;font-weight:bold">{e(title)}</div><div style="font-weight:bold">全民健康視專案</div>
<div>TO：{e(d['client'])}　FROM：{e(company)} - {e(d['sales'])}　廣告名稱：{e(d.get('ad_name', ''))}</div>
<table border=1 cellspacing=0 cellpadding=4 style="border-collapse:collapse;text-align:center;margin:6px 0">
<tr>{th}</tr>{td}
<tr><td colspan=5></td><td><b>Total</b></td><td><b>{r['impressions']:,}</b></td><td><b>${r['list']:,}</b></td><td><b style='color:#00f'>${r['net']:,}</b></td></tr>
<tr><td colspan=7 style="text-align:left">廣告主：{e(d.get('advertiser') or d['client'])}　統一編號：{e(d.get('tax_id', ''))}</td><td>製作</td><td>客戶提供</td></tr>
<tr><td colspan=7></td><td>5% VAT</td><td>${r['vat']:,}</td></tr>
<tr><td colspan=7></td><td style="color:#00f">專案含稅價</td><td style="color:#00f"><b>${r['gross']:,}</b></td></tr>
</table><div><b>Remarks：本排程表經雙方確認後視同合約之延伸，具同等法律約束力與效力</b></div>{rem}</div>"""


def render_health_cue(sales_map, pricing=None, formats=None):
    """formats：可選格式（代理商CUE 的 2008傳媒、凱絡 各自一個入口、只給一種；只有一個時不顯示選項）。"""
    import streamlit as st

    import cue_store as cs
    import ragic_ui
    from config import RAGIC_MAP
    from pdf_converter import get_cloud_logo_bytes, xlsx_bytes_to_pdf_bytes

    pricing = pricing or DEFAULT_PRICING
    ss = st.session_state
    ss.setdefault("hc_client", ss.get("temp_client_name", ""))
    ss.setdefault("hc_tax", ss.get("temp_tax_id", ""))
    formats = formats or FORMATS
    if ss.get("hc_format") not in formats:
        ss["hc_format"] = formats[0]
    fmt = st.radio("選擇格式", formats, key="hc_format", horizontal=True) if len(formats) > 1 else formats[0]
    if not ragic_ui.customer_gate({"client": "hc_client", "tax": "hc_tax"}, key_prefix="cust"):
        return

    c1, c2, c3 = st.columns(3)
    client = c1.text_input("客戶名稱", key="hc_client")
    tax = c1.text_input("統一編號", key="hc_tax")
    advertiser = c2.text_input("廣告主（空白＝同客戶名稱）", key="hc_advertiser")
    ad_name = c2.text_input("廣告名稱（選填）", key="hc_ad_name")
    secs = sorted(pricing)
    sales_options = list(sales_map.keys()) if sales_map else []
    if sales_options and "hc_sales" not in ss:
        ss["hc_sales"] = sales_options[ragic_ui.default_sales_index(sales_options) or 0]   # 預設登入者
    sales = c3.selectbox("業務名稱", sales_options, key="hc_sales") if sales_options else ""

    def row_inputs(k, title):
        """一列的輸入；k＝各欄 session key。回傳 (row dict, 錯誤／提示訊息或 None)。"""
        st.markdown(f"**{title}**")
        a, b, c, dd = st.columns(4)
        sec = a.selectbox("秒數", secs, key=k["seconds"], format_func=lambda x: f"{x}秒")
        start = b.date_input("開始日", key=k["start"])
        end = c.date_input("結束日", key=k["end"])
        days = dd.radio("執行日", DAYS_OPTIONS, key=k["days"], horizontal=True)
        e1, e2, e3, e4 = st.columns(4)
        manual = e1.radio("曝光次數", IMP_MODES, key=k["mode"], horizontal=True) == IMP_MODES[1]
        imp = e2.number_input("曝光次數（自行填入）", min_value=0, step=1000, key=k["imp"]) if manual else None
        net = e3.number_input("實收（未稅）" if manual else "預算／實收（未稅）", min_value=0, step=10000, key=k["net"])
        label = e4.text_input("專案價欄改顯示文字（選填）", key=k["label"], placeholder="例：公益贈檔",
                              help="有填就在專案價欄以紅字顯示這段文字（不顯示金額）；實收 0 又沒填時顯示「贈檔」")
        if manual:
            with st.expander("🧮 用檔次試算曝光次數（每天小時 × 每小時檔數 × 天數 × 面數）"):
                q1, q2, q3, q4, q5 = st.columns(5)
                hrs = q1.number_input("每天播出小時", min_value=0, value=8, key=f"{k['imp']}_hrs")
                per = q2.number_input("每小時檔數", min_value=0, value=3, key=f"{k['imp']}_per")
                nd = q3.number_input(f"天數（{days}）", min_value=0, value=count_days(start, end, days),
                                     key=f"{k['imp']}_days_{start}_{end}_{days}")
                faces = q4.number_input("面數", min_value=0, value=300, key=f"{k['imp']}_faces")
                total = int(hrs * per * nd * faces)
                q5.metric("試算曝光", f"{total:,}")
                st.button("帶入曝光次數", key=f"{k['imp']}_apply", on_click=lambda v=total, key=k["imp"]: ss.__setitem__(key, v))
        row = {"seconds": sec, "start": start, "end": end, "days": days, "impressions": imp, "net": net, "label": label}
        if end < start:
            return row, ("error", f"{title}：結束日不能早於開始日")
        if manual and not imp:
            return row, ("info", f"{title}：請填曝光次數")
        if not manual and not net:
            return row, ("info", "請輸入預算" if k["net"] == "hc_budget" else f"{title}：請輸入實收，或改成自行填入曝光次數")
        return row, None

    main_keys = {"seconds": "hc_seconds", "start": "hc_start", "end": "hc_end", "days": "hc_days", "mode": "hc_imp_mode",
                 "imp": "hc_impressions", "net": "hc_budget", "label": "hc_label"}
    ss.setdefault("hc_seconds", 15 if 15 in secs else secs[0])
    ss.setdefault("hc_budget", 300000)
    ss.setdefault("hc_start", date.today() + timedelta(days=14))
    ss.setdefault("hc_end", ss["hc_start"] + timedelta(days=29))
    rows, msgs = [], []
    row, msg = row_inputs(main_keys, "第 1 列")
    rows.append(row)
    msgs.append(msg)
    n_extra = st.number_input("➕ 加贈／其他列（回饋、專案贈檔、公益贈檔…）", min_value=0, max_value=MAX_EXTRA, step=1,
                              key="hc_extra_n")
    extra_keys = []
    for i in range(int(n_extra)):
        k = {f: f"hc_x{i}_{f}" for f in main_keys}
        extra_keys += list(k.values())
        for f, v in {"seconds": row["seconds"], "start": row["start"], "end": row["end"], "days": row["days"],
                     "mode": IMP_MODES[1], "imp": 0, "net": 0, "label": "贈檔"}.items():
            ss.setdefault(k[f], v)
        with st.container(border=True):
            r_, m_ = row_inputs(k, f"第 {i + 2} 列")
        rows.append(r_)
        msgs.append(m_)

    start, end = min(x["start"] for x in rows), max(x["end"] for x in rows)
    with st.expander("📝 備註欄位設定", expanded=True):
        r1, r2, r3 = st.columns(3)
        sign = r1.date_input("回簽期限", date.today() + timedelta(days=3), key="hc_sign_deadline")
        import remark_defaults as _rd
        _rd.follow(st.session_state, "hc_billing_month", default_billing(end))   # 跟著走期，業務改過的不動
        _rd.follow(st.session_state, "hc_payment_date", default_payment(end))
        billing = r2.text_input("請款月份", key="hc_billing_month")
        pay = r3.date_input("付款兌現日期（預設播畢後一個月）", key="hc_payment_date")
        is_2008 = fmt == "2008傳媒"
        if is_2008:   # 2008 版面：AC%、※補充備註（回簽／請款／付款日仍存 Ragic，不印在 CUE 上）
            import health_2008 as h8
            ss.setdefault("hc_2008_extra", h8.EXTRA_REMARK_DEFAULT)
            ss.setdefault("hc_2008_ac", h8.AC_DEFAULT)
            a1, a2 = st.columns([1, 3])
            ac_pct = a1.number_input("AC %", min_value=0.0, max_value=100.0, step=0.5,
                                     key="hc_2008_ac")
            extra_rem = a2.text_area("補充備註（藍字，每行一點；不要可清空）", key="hc_2008_extra", height=80)
    for m in msgs:
        if m:
            (st.error if m[0] == "error" else st.info)(m[1])
    if any(msgs):
        return

    nick = sales_map.get(sales, sales) if sales else ""
    d = {"format": fmt, "client": client, "advertiser": advertiser, "tax_id": tax, "ad_name": ad_name,
         "sales": nick, "rows": rows, "sign_deadline": sign, "billing_month": billing, "payment_date": pay,
         "pricing": pricing}
    items, r = calc_rows(rows, pricing)
    seconds = rows[0]["seconds"]
    m1, m2, m3, m4 = st.columns(4)
    m1.metric("曝光次數", f"{r['impressions']:,}")
    m2.metric("定價", f"${r['list']:,}")
    m3.metric("專案價（未稅）", f"${r['net']:,}")
    if is_2008:
        m4.metric("TOTAL（含 AC、稅）", f"${h8.fees(r['net'], ac_pct)['total']:,}")
    else:
        m4.metric("專案含稅價", f"${r['gross']:,}")
    st.caption(f"依實收自動算：曝光次數 ＝ 384,000 × 實收 ÷ 該秒數 300面直客報價未稅（{seconds}秒 {pricing[seconds][1]:,.0f}）；"
               "自行填入：定價 ＝ 該秒數定價未稅 × 曝光次數 ÷ 384,000")
    st.markdown("---")
    st.subheader("📥 檔案下載區")
    is_carat = fmt == "凱絡"
    if is_carat:
        import health_carat as hk
    if is_2008:
        st.components.v1.html(h8.preview_html(d, ac_pct, extra_rem), height=520 + 60 * (len(rows) - 1), scrolling=True)
    elif is_carat:
        st.components.v1.html(hk.preview_html(d), height=560 * len(hk.sheets_of(rows)), scrolling=True)
    else:
        st.components.v1.html(preview_html(d, pricing), height=480 + 60 * (len(rows) - 1), scrolling=True)

    def files():
        if is_2008:
            xl = h8.build_excel(d, ac_pct, extra_rem)
        elif is_carat:
            xl = hk.build_excel(d)
        else:
            xl = build_excel(d, get_cloud_logo_bytes() if fmt == "鉑霖" else None)
        pdf, _, err = xlsx_bytes_to_pdf_bytes(xl)
        if not pdf:
            st.warning(f"PDF 生成失敗: {err}")
        return {"xlsx": (filename(client, seconds, r["net"], nick), xl),
                "pdf": (filename(client, seconds, r["net"], nick, ext="pdf"), pdf) if pdf else None}

    snap_rows = [cs._row(PLATFORM, "全台", x["seconds"], 0, None, net=it["net"], lst=it["list"],
                         kind="main" if j == 0 else "bonus") for j, (x, it) in enumerate(zip(rows, items))]
    snap = cs.make_snapshot(
        "健康視CUE",
        {"client": client, "tax_id": tax, "product": ad_name, "format": fmt, "sales": nick, "start": start, "end": end,
         "budget": r["net"], "final": r["net"], "prod_cost": 0, "payment_date": pay, "impressions": r["impressions"],
         "advertiser": advertiser, "days": rows[0]["days"],
         "barter": ss.get("cue_mode") == "交換專案CUE"},   # 12-16：從交換專案CUE 排的，重開回交換專案CUE
        [{"label": "", "start": start, "end": end, "rows": snap_rows}],
        restore=ragic_ui.capture(["hc_format", "hc_client", "hc_tax", "hc_advertiser", "hc_ad_name", "hc_sales",
                                  *main_keys.values(), "hc_extra_n", *extra_keys, "hc_sign_deadline",
                                  "hc_billing_month", "hc_payment_date", "hc_2008_ac", "hc_2008_extra"]),
        customer=ss.get(ragic_ui.SS_CUSTOMER))
    ragic_ui.render_save_panel(
        snap, files=files, allow_style_excel=False, booking=False,
        extra_fields={RAGIC_MAP["date_sign"]: str(sign), RAGIC_MAP["bill_month"]: billing,
                      RAGIC_MAP["date_pay"]: str(pay)},
        key_prefix="hc_save")

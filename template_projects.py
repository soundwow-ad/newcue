"""
範本型專案 CUE：直接用業務提供的 Excel 總表當範本，只換客戶名稱，檔次／金額公式原樣保留。
與 fixed_projects.py（萬家福逐日 CUE）不同：這類專案是「月份檔次＋公式」的總表格式，
重畫成逐日 CUE 會失去公式（使用者要求：檔次公式都要存在），所以改成範本套用。
範本放 assets/project_templates/，客戶名稱位置寫 {客戶名稱}。
規格：docs/specs/範本型專案CUE.md
"""

import calendar
import io
import os
import re
import zipfile
from datetime import date, timedelta

import openpyxl

_TPL_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", "project_templates")
CLIENT_PLACEHOLDER = "{客戶名稱}"

# 月份欄：(欄位, 該欄起日, 該欄迄日)；檔次列從範本讀，Ragic 存檔時換算成逐日 schedule
TEMPLATE_PROJECTS = {
    "全家 三線音波 300萬 A專案（0930）": {
        "short": "三線音波A",
        "file": "0930_三線音波300萬_A專案.xlsx",
        "start": date(2027, 2, 1),
        "end": date(2027, 5, 7),
        "seconds": 10,
        "price_cell": "E57",          # 專案優惠（含稅）
        "first_row": 6, "last_row": 53,
        "months": [("E", date(2027, 2, 1), date(2027, 2, 28)),
                   ("F", date(2027, 3, 1), date(2027, 3, 31)),
                   ("G", date(2027, 4, 1), date(2027, 4, 30)),
                   ("H", date(2027, 5, 1), date(2027, 5, 7))],
        "price_col": "J",             # 賣價（區塊第一列）
        "total_col": "I",             # 總計
    },
}

_REGION_BY_LABEL = {
    "基隆.台北.新北": "北區", "桃園.新竹.苗栗": "桃竹苗", "台中.彰化.南投": "中區",
    "雲林.嘉義.台南": "雲嘉南", "高雄.屏東": "高屏", "宜蘭.花蓮.台東": "東區",
}


# ---------------------------------------------------------------------------
# 公式計算（只支援範本用到的：數字、+-*/()、儲存格參照、SUM(範圍)）
# ---------------------------------------------------------------------------
_RANGE = re.compile(r"SUM\(\s*\$?([A-Z]+)\$?(\d+)\s*:\s*\$?([A-Z]+)\$?(\d+)\s*\)", re.I)
_REF = re.compile(r"\$?\b([A-Z]{1,3})\$?(\d+)\b")


def evaluate_sheet(ws):
    """回傳 {座標: 值}（含公式計算結果）。無法計算的公式給 None。"""
    raw = {c.coordinate: c.value for row in ws.iter_rows() for c in row if c.value is not None}
    memo, busy = {}, set()

    def val(coord):
        if coord in memo:
            return memo[coord]
        v = raw.get(coord)
        if isinstance(v, str) and v.startswith("="):
            if coord in busy:          # 循環參照
                return 0
            busy.add(coord)
            v = _eval_formula(v[1:])
            busy.discard(coord)
        memo[coord] = v
        return v

    def num(coord):
        v = val(coord)
        return v if isinstance(v, (int, float)) and not isinstance(v, bool) else 0

    def rng(c1, r1, c2, r2):
        a, b = openpyxl.utils.column_index_from_string(c1), openpyxl.utils.column_index_from_string(c2)
        return sum(num(f"{openpyxl.utils.get_column_letter(ci)}{ri}")
                   for ci in range(min(a, b), max(a, b) + 1) for ri in range(min(int(r1), int(r2)), max(int(r1), int(r2)) + 1))

    def _eval_formula(expr):
        single = _REF.fullmatch(expr.strip())
        if single:                     # =A6 這類可能是文字
            return val(f"{single.group(1)}{single.group(2)}")
        py = _RANGE.sub(lambda m: repr(rng(*m.groups())), expr)
        py = _REF.sub(lambda m: repr(num(f"{m.group(1)}{m.group(2)}")), py)
        if not re.fullmatch(r"[\d\.\s\+\-\*/\(\)e]+", py):
            return None
        try:
            return eval(py, {"__builtins__": {}}, {})   # 已限定只含數字與運算符
        except ZeroDivisionError:
            return 0
        except Exception:
            return None

    return {k: val(k) for k in raw}


def _fmt_num(v):
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return repr(v) if isinstance(v, float) else str(v)


def _xml_escape(s):
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _fill_cache(xlsx_bytes, values_by_sheet):
    """把計算結果寫進公式格的快取值，Excel 受保護檢視／PDF 才看得到數字（公式保留）。"""
    cell = re.compile(r'<c r="([A-Z]+\d+)"([^>]*)><f>([^<]*)</f>(?:<v\s*/>|<v>[^<]*</v>)?</c>')
    src = zipfile.ZipFile(io.BytesIO(xlsx_bytes))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as dst:
        for info in src.infolist():
            data = src.read(info.filename)
            m = re.fullmatch(r"xl/worksheets/sheet(\d+)\.xml", info.filename)
            if m and int(m.group(1)) in values_by_sheet:
                vals = values_by_sheet[int(m.group(1))]

                def rep(mm):
                    coord, attrs, f = mm.groups()
                    v = vals.get(coord)
                    attrs = re.sub(r'\s+t="[^"]*"', "", attrs)
                    if isinstance(v, bool) or v is None:
                        return f'<c r="{coord}"{attrs}><f>{f}</f></c>'
                    if isinstance(v, (int, float)):
                        return f'<c r="{coord}"{attrs}><f>{f}</f><v>{_fmt_num(v)}</v></c>'
                    return f'<c r="{coord}"{attrs} t="str"><f>{f}</f><v>{_xml_escape(str(v))}</v></c>'
                data = cell.sub(rep, data.decode("utf-8")).encode("utf-8")
            dst.writestr(info, data)
    return out.getvalue()


# ---------------------------------------------------------------------------
# 產出
# ---------------------------------------------------------------------------
def _load(p):
    return openpyxl.load_workbook(os.path.join(_TPL_DIR, p["file"]))


def build_xlsx(p, client_name):
    """範本 → xlsx bytes：換客戶名稱，公式保留並補快取值。回傳 (bytes, 計算值 dict)。"""
    wb = _load(p)
    ws = wb.worksheets[0]
    for row in ws.iter_rows():
        for c in row:
            if isinstance(c.value, str) and CLIENT_PLACEHOLDER in c.value:
                c.value = c.value.replace(CLIENT_PLACEHOLDER, client_name or "")
    vals = evaluate_sheet(ws)
    buf = io.BytesIO()
    wb.save(buf)
    return _fill_cache(buf.getvalue(), {1: vals}), vals


def project_price(p, vals=None):
    """(專案價含稅, 未稅)。"""
    if vals is None:
        vals = evaluate_sheet(_load(p).worksheets[0])
    gross = vals.get(p["price_cell"]) or 0
    return gross, int(round(gross / 1.05))


def build_rows(p, vals):
    """範本檔次 → 一般 CUE rows（給 Ragic 存檔／統計）。月份檔次平均到每日；0 檔的列略過。"""
    ndays = (p["end"] - p["start"]).days + 1
    rows, block_media, block_daypart, block_unit = [], "全家廣播", "", 0
    for r in range(p["first_row"], p["last_row"] + 1):
        a = vals.get(f"A{r}")
        if isinstance(a, str) and a.strip():
            block_media = "新鮮視" if "VISION" in a.upper() else "全家廣播"
        d = vals.get(f"D{r}")
        if isinstance(d, str) and d.strip():
            block_daypart = d.split("\n")[0].strip()
            tot = vals.get(f"{p['total_col']}{r}") or 0
            price = vals.get(f"{p['price_col']}{r}") or 0
            block_unit = price / tot if tot else 0
        label = str(vals.get(f"B{r}") or "").strip("【】 ")
        region = _REGION_BY_LABEL.get(label)
        if not region:
            continue
        sch = [0] * ndays
        for col, s, e in p["months"]:
            n = vals.get(f"{col}{r}") or 0
            days = (e - s).days + 1
            per, extra = divmod(int(n), days)
            for i in range(days):
                sch[(s - p["start"]).days + i] = per + (1 if i < extra else 0)
        spots = sum(sch)
        if not spots:
            continue
        rows.append({
            "media": block_media, "region": region, "daypart": block_daypart,
            "seconds": p["seconds"], "spots": spots, "schedule": sch,
            "rate_display": round(block_unit * spots), "pkg_display": None,
            "is_pkg_member": True, "nat_pkg_display": project_price(p, vals)[1],
        })
    return rows


def preview_html(ws_vals, p):
    """簡單 HTML 預覽（值，含合併格）。"""
    wb = _load(p)
    ws = wb.worksheets[0]
    merged = {}
    covered = set()
    for mr in ws.merged_cells.ranges:
        merged[(mr.min_row, mr.min_col)] = (mr.max_row - mr.min_row + 1, mr.max_col - mr.min_col + 1)
        for rr in range(mr.min_row, mr.max_row + 1):
            for cc in range(mr.min_col, mr.max_col + 1):
                if (rr, cc) != (mr.min_row, mr.min_col):
                    covered.add((rr, cc))
    max_col = 11
    out = ["<style>table{border-collapse:collapse;font-family:'Microsoft JhengHei',sans-serif;font-size:12px;color:#111}"
           "td{border:1px solid #999;padding:2px 5px;white-space:pre-wrap;text-align:center;vertical-align:middle}</style><table>"]
    hidden = {r for r, d in ws.row_dimensions.items() if d.hidden}
    for r in range(1, 66):
        if r in hidden:
            continue
        out.append("<tr>")
        for c in range(1, max_col + 1):
            if (r, c) in covered:
                continue
            coord = f"{openpyxl.utils.get_column_letter(c)}{r}"
            v = ws_vals.get(coord)
            if isinstance(v, float):
                v = f"{v:,.0f}" if abs(v) >= 100 else f"{v:,.2f}"
            elif isinstance(v, int):
                v = f"{v:,}"
            span = merged.get((r, c), (1, 1))
            if span[0] > 1:   # 合併範圍扣掉隱藏列
                span = (sum(1 for rr in range(r, r + span[0]) if rr not in hidden), span[1])
            if not span[0]:
                continue
            txt = _xml_escape(str(v)) if v not in (None, " ") else ""
            align = " style='text-align:left'" if c == 2 and r >= 59 else ""
            out.append(f"<td rowspan={span[0]} colspan={span[1]}{align}>{txt}</td>")
        out.append("</tr>")
    out.append("</table>")
    return "".join(out)


# ---------------------------------------------------------------------------
# 畫面
# ---------------------------------------------------------------------------
def _last_day_next_month(d):
    y, m = (d.year + (d.month == 12), d.month % 12 + 1)
    return date(y, m, calendar.monthrange(y, m)[1])


def render_template_project_cue(project_name, sales_map):
    import streamlit as st
    import ragic_ui
    import cue_store as cs
    from config import RAGIC_MAP
    from pdf_converter import xlsx_bytes_to_pdf_bytes
    from utils import build_cue_filename

    p = TEMPLATE_PROJECTS[project_name]
    xlsx_preview, vals0 = build_xlsx(p, "")
    gross, net = project_price(p, vals0)
    st.info(f"🔒 **範本專案，走期／檔次／金額照總表、公式保留，只填客戶資料**\n\n"
            f"走期 {p['start']:%Y/%m/%d} ~ {p['end']:%Y/%m/%d} ｜ {p['seconds']}秒 ｜ "
            f"專案優惠 ${gross:,.0f}（含稅；未稅 ${net:,}）")
    st.caption("此專案使用總表原版格式（聲活數位抬頭），上方「選擇格式」不影響。")

    c1, c2, c3 = st.columns(3)
    with c1:
        st.session_state.setdefault("tp_client", st.session_state.get("temp_client_name", ""))
        st.session_state.setdefault("tp_tax", st.session_state.get("temp_tax_id", ""))
        client_name = st.text_input("客戶名稱", key="tp_client")
        client_tax_id = st.text_input("統一編號", key="tp_tax")
    with c2:
        st.session_state.setdefault("tp_product", st.session_state.get("temp_product_name", ""))
        product_name = st.text_input("產品名稱", key="tp_product")
    with c3:
        sales_options = list(sales_map.keys()) if sales_map else []
        if sales_options and "tp_sales" not in st.session_state:
            st.session_state["tp_sales"] = sales_options[ragic_ui.default_sales_index(sales_options) or 0]
        sales_person = st.selectbox("業務名稱", options=sales_options, key="tp_sales") if sales_options else ""

    with st.expander("📝 存檔用日期（不印在總表上）", expanded=False):
        rc1, rc2, rc3 = st.columns(3)
        sign_deadline = rc1.date_input("回簽及進單期限", date.today() + timedelta(days=3), key="tp_sign_deadline")
        billing_month = rc2.text_input("請款月份", f"{p['end'].year}年{p['end'].month}月", key="tp_billing_month")
        payment_date = rc3.date_input("付款兌現日期", _last_day_next_month(p["end"]), key="tp_payment_date")

    xlsx_bytes, vals = build_xlsx(p, client_name)
    rows = build_rows(p, vals)

    st.markdown("---")
    st.subheader("📥 檔案下載區")
    st.components.v1.html(preview_html(vals, p), height=700, scrolling=True)

    _nick = sales_map.get(sales_person, sales_person) if sales_person else ""
    fn = lambda ext: build_cue_filename(client_name, rows, net, _nick, ext=ext, seg_label=p["short"])
    pdf_bytes, _, err = xlsx_bytes_to_pdf_bytes(xlsx_bytes, fn("xlsx"))
    if not pdf_bytes:
        st.warning(f"PDF 生成失敗: {err}")

    _rows_n = cs.scale_net(cs.norm_general_rows(rows), net)
    snap = cs.make_snapshot(
        "專案CUE",
        {"client": client_name, "tax_id": client_tax_id, "product": product_name, "format": "聲活",
         "sales": _nick, "start": p["start"], "end": p["end"], "budget": net, "final": net,
         "prod_cost": 0, "project": project_name, "payment_date": payment_date},
        [{"label": p["short"], "start": p["start"], "end": p["end"], "rows": _rows_n}],
        restore={**ragic_ui.capture(["cue_fixed_project", "tp_client", "tp_tax", "tp_product", "tp_sales",
                                     "tp_sign_deadline", "tp_billing_month", "tp_payment_date"])},
        customer=st.session_state.get(ragic_ui.SS_CUSTOMER))
    ragic_ui.render_save_panel(
        snap, files={"xlsx": (fn("xlsx"), xlsx_bytes), "pdf": (fn("pdf"), pdf_bytes) if pdf_bytes else None},
        extra_fields={RAGIC_MAP["date_sign"]: str(sign_deadline), RAGIC_MAP["bill_month"]: billing_month,
                      RAGIC_MAP["date_pay"]: str(payment_date)},
        key_prefix="tp_save")

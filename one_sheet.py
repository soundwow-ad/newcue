"""跨月 CUE 放同一頁（spec：docs/specs/跨月同一頁.md）。

把「每月一個分頁」的活頁簿合成一個分頁、月份上下排：
抬頭取第一個月（執行期間改全期）、各月表格依序往下、日期欄數以最長月為準（右側欄位對齊）、
最後加全期合計，備註與簽章只放一次。PDF 由這份 Excel 轉出，自然也是同一頁。
"""
import io
import re
from copy import copy
from datetime import datetime, date

from openpyxl import load_workbook
from openpyxl.utils import get_column_letter

TOTAL_LABELS = ("製作", "5% VAT", "Grand Total")


def _is_day(v):
    return isinstance(v, (int, datetime, date)) and not isinstance(v, bool)


def _layout(ws):
    """找出表頭列、第一個日期欄、天數、備註起始列。找不到回 None。"""
    hr = None
    for r in range(1, min(ws.max_row, 30) + 1):
        if str(ws.cell(r, 1).value or "").strip() in ("頻道", "Station"):
            hr = r
            break
    if hr is None:
        return None
    ds = next((c for c in range(2, ws.max_column + 1) if _is_day(ws.cell(hr, c).value)), None)
    if ds is None:
        return None
    d = 0
    while _is_day(ws.cell(hr, ds + d).value):
        d += 1
    fr = None
    for r in range(hr + 1, ws.max_row + 1):
        for c in range(1, ws.max_column + 1):
            v = ws.cell(r, c).value
            if isinstance(v, str) and (v.startswith("Remarks") or v.startswith("甲")):
                fr = r
                break
        if fr:
            break
    if fr is None:
        return None
    return {"hr": hr, "ds": ds, "d": d, "fr": fr}


def _cmap(lay, D):
    ds, d = lay["ds"], lay["d"]
    return lambda c: c if c < ds + d else c + (D - d)


def _copy_rows(src, dst, r0, r1, dr0, cmap, pad_cols=()):
    for r in range(r0, r1 + 1):
        dr = dr0 + (r - r0)
        h = src.row_dimensions[r].height
        if h is not None:
            dst.row_dimensions[dr].height = h
        for c in range(1, src.max_column + 1):
            cell = src.cell(r, c)
            if cell.value is None and not cell.has_style:
                continue
            t = dst.cell(dr, cmap(c))
            t.value = cell.value
            if cell.has_style:
                t._style = copy(cell._style)
        if pad_cols:   # 較短月份多出的日期格：沿用最後一天的框線樣式、內容留空
            last = src.cell(r, pad_cols[0] - 1)
            if last.has_style:
                for c in pad_cols:
                    dst.cell(dr, c)._style = copy(last._style)
    for mr in src.merged_cells.ranges:
        if mr.min_row >= r0 and mr.max_row <= r1:
            dst.merge_cells(start_row=dr0 + mr.min_row - r0, start_column=cmap(mr.min_col),
                            end_row=dr0 + mr.max_row - r0, end_column=cmap(mr.max_col))
    return dr0 + (r1 - r0) + 1


def _totals(ws, lay):
    """這個月的 製作／VAT／Grand Total 值與標籤位置。"""
    out = {}
    for r in range(lay["hr"], lay["fr"]):
        for c in range(1, ws.max_column + 1):
            v = ws.cell(r, c).value
            if isinstance(v, str) and v.strip() in TOTAL_LABELS:
                val = ws.cell(r, c + 1).value
                out[v.strip()] = (r, c, val if isinstance(val, (int, float)) else 0)
    return out


def _period_texts(d):
    return [f"{d:%Y.%m.%d}", f"{d.year}. {d:%m}. {d:%d}"]


_SPEC = "廣告規格："
_SEC_RE = re.compile(r"(\d+)秒")
_DW_PROD = re.compile(r"^((?:\d+秒、)*\d+秒) (.*)$", re.S)


def _head_cells(ws, last_row):
    """抬頭區的秒數格：(種類, cell)。聲活／鉑霖＝「廣告規格：…」；東吳＝Product／Medium 右邊那格。"""
    for row in ws.iter_rows(min_row=1, max_row=last_row):
        for c in row:
            v = c.value
            if not isinstance(v, str):
                continue
            if v.startswith(_SPEC):
                yield "spec", c
            elif v.strip() in ("Product：", "Medium :"):
                nxt = ws.cell(c.row, c.column + 1)
                if isinstance(nxt.value, str):
                    yield ("prod" if v.startswith("Product") else "medium"), nxt


def _merge_spec(new, sheets, lays, last_row):
    """抬頭的秒數（廣告規格／東吳 Product、Medium）改列全部月份（原本只抓第一個月：3 月只有新鮮視就漏了廣播 20 秒，12-23）。"""
    secs, media = set(), []
    for ws, lay in zip(sheets, lays):
        for kind, c in _head_cells(ws, lay["hr"] - 2):
            if kind == "spec":
                secs.update(int(x) for x in _SEC_RE.findall(c.value[len(_SPEC):]))
            elif kind == "prod":
                m = _DW_PROD.match(c.value)
                if m:
                    secs.update(int(x) for x in _SEC_RE.findall(m.group(1)))
            else:
                media += [x for x in c.value.split("/") if x and x not in media]
    for kind, c in list(_head_cells(new, last_row)):
        if kind == "spec" and secs:
            c.value = _SPEC + " ".join(f"{x}秒廣告" for x in sorted(secs))
        elif kind == "prod" and secs:
            m = _DW_PROD.match(c.value)
            if m:
                c.value = "、".join(f"{x}秒" for x in sorted(secs)) + " " + m.group(2)
        elif kind == "medium" and len(media) > 1:
            c.value = "/".join(sorted(media, key=lambda x: (x == "全民健康視", x)))


def stack_months(xlsx_bytes, start_dt, end_dt, month_ranges):
    """每月一分頁 → 同一分頁月份上下排。無法辨識版面時原樣回傳。"""
    wb = load_workbook(io.BytesIO(xlsx_bytes))
    sheets = list(wb.worksheets)
    if len(sheets) < 2:
        return xlsx_bytes
    lays = [_layout(ws) for ws in sheets]
    if any(l is None for l in lays) or len({l["ds"] for l in lays}) != 1:
        return xlsx_bytes
    D = max(l["d"] for l in lays)
    ds = lays[0]["ds"]
    base, blay = sheets[0], lays[0]
    widest = sheets[[l["d"] for l in lays].index(D)]

    import period_split as _psp
    new = wb.create_sheet(title=_psp.whole_label(start_dt, end_dt, month_ranges))
    # 欄寬：以最長月的分頁為準（右側欄位已對齊到同一欄）
    for c in range(1, widest.max_column + 1):
        L = get_column_letter(c)
        if widest.column_dimensions[L].width:
            new.column_dimensions[L].width = widest.column_dimensions[L].width

    # 抬頭（第一個月的標題區），執行期間改全期
    m0_end = month_ranges[0][1]
    cm0 = _cmap(blay, D)
    row = _copy_rows(base, new, 1, blay["hr"] - 2, 1, cm0,
                     tuple(range(blay["ds"] + blay["d"], blay["ds"] + D)))
    for r in range(1, blay["hr"] - 1):
        for c in range(1, new.max_column + 1):
            v = new.cell(r, c).value
            if isinstance(v, str):
                for old, full in zip(_period_texts(m0_end), _period_texts(end_dt)):
                    v = v.replace(old, full)
                new.cell(r, c).value = v
    _merge_spec(new, sheets, lays, blay["hr"] - 1)

    # 各月表格（從月份列到備註前一列）
    sums = {k: 0 for k in TOTAL_LABELS}
    for ws, lay in zip(sheets, lays):
        cm = _cmap(lay, D)
        pad = tuple(range(lay["ds"] + lay["d"], lay["ds"] + D))
        row = _copy_rows(ws, new, lay["hr"] - 1, lay["fr"] - 1, row, cm, pad)
        for k, (_, _, v) in _totals(ws, lay).items():
            sums[k] += v

    # 全期合計（樣式沿用最長月的 Grand Total 列）
    wlay = lays[sheets.index(widest)]
    tots = _totals(widest, wlay)
    if "Grand Total" in tots:
        gr, gc, _ = tots["Grand Total"]
        lab_style, val_style = widest.cell(gr, gc)._style, widest.cell(gr, gc + 1)._style
        h = widest.row_dimensions[gr].height
        note = next((widest.cell(r, 1) for r in range(wlay["hr"], wlay["fr"])
                     if str(widest.cell(r, 1).value or "").startswith("【")), None)
        s0, e0 = month_ranges[0][0], month_ranges[-1][1]
        c = new.cell(row, 1)
        c.value = f"【全期合計 {s0:%Y.%m.%d} - {e0:%Y.%m.%d}】"
        if note is not None:
            c._style = copy(note._style)
        net = sums["Grand Total"] - sums["5% VAT"] - sums["製作"]
        for label, val in (("全期專案價", net), ("全期製作", sums["製作"]),
                           ("全期 VAT", sums["5% VAT"]), ("全期總計", sums["Grand Total"])):
            a_ = new.cell(row, gc); a_.value = label; a_._style = copy(lab_style)
            b_ = new.cell(row, gc + 1); b_.value = val; b_._style = copy(val_style)
            if h:
                new.row_dimensions[row].height = h
            row += 1
        row += 1

    # 備註、簽章（取最長月的分頁：版面本來就是 D 天寬，短月份的備註欄位會往左擠）
    _copy_rows(widest, new, wlay["fr"], widest.max_row, row, _cmap(wlay, D))

    # 圖片（鉑霖 logo）與列印設定沿用第一頁
    for img in list(base._images):
        try:
            img.anchor._from.col = cm0(img.anchor._from.col + 1) - 1
        except Exception:
            pass
        new.add_image(img)
    new.page_setup.orientation = base.page_setup.orientation
    new.page_setup.paperSize = base.page_setup.paperSize
    new.page_margins = copy(base.page_margins)
    new.print_options.horizontalCentered = base.print_options.horizontalCentered
    new.sheet_view.showGridLines = base.sheet_view.showGridLines
    new.sheet_properties.pageSetUpPr.fitToPage = True
    new.page_setup.fitToWidth = 1
    new.page_setup.fitToHeight = 1 if len(sheets) <= 3 else 0

    for ws in sheets:
        wb.remove(ws)
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


_REM_RE = re.compile(r"<div style='margin-top:10px; font-size:11px;'><b>Remarks")


def join_html_pages(pages):
    """網頁預覽：各月頁合成一頁（抬頭一次、表格依序、備註一次）。"""
    if not isinstance(pages, list) or len(pages) < 2:
        return pages
    try:
        bodies = [p.split("<body>", 1)[1].rsplit("</body>", 1)[0] for p in pages]
        head = pages[0].split("<body>", 1)[0] + "<body>"
        parts = []
        for i, b in enumerate(bodies):
            m = _REM_RE.search(b)
            table = b[:m.start()] if m else b
            parts.append(table)
            if i == len(bodies) - 1 and m:
                parts.append(b[m.start():])
        return head + "<hr style='border:none;margin:6px 0;'>".join(parts) + "</body></html>"
    except Exception:
        return "".join(pages)

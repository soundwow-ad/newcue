"""CUE 表格欄寬自動撐開：表格內置中的文字／金額放不下就加寬該欄，字不被切掉、不被擠成兩行
（2026-12-24 Cristy：手推車「100台手推車」「W30x30Hcm」被擠成兩行，要求全部格式字都不要被切掉）。

- 只看置中對齊的儲存格（表格本體都是置中）；左對齊的抬頭標籤、備註、曝光說明本來就向右溢出，不動。
- 跨多欄的合併格（標題、合併的每日格子）不動。
- 一行放不下 → 加寬該欄到放得下；但要超過 MAX_WIDTH 才放得下，
  改成加寬到 MAX_WIDTH 並把列高撐到換行後放得下，避免整張表被撐太寬、縮印變小。
- 字寬係數用 Excel AutoFit 實測（微軟正黑體，openpyxl 產的活頁簿）：16 級中文一字≈3.1 欄寬、數字≈1.78。
獨立新模組：Streamlit Cloud 推版後新模組必定重新載入。
"""
import math
import unicodedata
from datetime import date, datetime

MAX_WIDTH = 46.0    # 單欄最多撐到這麼寬，再放不下就換行＋撐列高（12-28 Cristy：新鮮視「影片/影像 1920x1080 (mp4)」要一行放完，16 級約 43）
_PAD = 2.5          # 左右留白＋換行判斷的安全邊（AutoFit 實測留白≈1，再加 1.5 保險）
_LINE = 1.5         # 一行字高：Excel 畫面 ≈ 字級 × 1.3 pt，匯出 PDF 會更高 → 抓 1.5 保險
_NARROW = set(".,:;'|!()[]{}/-\\ `")
_THIN = set("iljftrI1")       # 1 另外算數字寬，這裡只影響字母
_WIDE = set("mwMW@%")


def _char_w(ch, bold):
    """一個字在 1 級字的欄寬（乘上字級即為欄寬單位）。"""
    if unicodedata.east_asian_width(ch) in ("W", "F"):
        return 0.194
    if ch.isdigit() or ch in "$#+=<>*~^_?":
        w = 0.111
    elif ch in _NARROW:
        w = 0.057
    elif ch in _WIDE:
        w = 0.19
    elif ch in _THIN:
        w = 0.06
    elif ch.isupper():
        w = 0.13
    elif ch.isalpha():
        w = 0.093
    else:
        w = 0.1
    return w * (1.05 if bold else 1.0)


def text_width(text, size=16, bold=False):
    """一行放完 text 所需欄寬（含留白）。"""
    return round(sum(_char_w(ch, bold) for ch in str(text)) * size * 1.04 + _PAD, 1)   # 1.04：換行判斷比 AutoFit 嚴


def _display_text(cell):
    v = cell.value
    if v is None or isinstance(v, bool) or isinstance(v, (date, datetime)):
        return None
    if isinstance(v, (int, float)):
        fmt = str(cell.number_format or "")
        if "%" in fmt:
            return f"{v * 100:.0f}%"
        s = f"{v:,.0f}" if "," in fmt else (f"{v:g}" if isinstance(v, float) else str(v))
        return ("$" + s) if "$" in fmt else s
    s = str(v)
    return s if s.strip() and not s.startswith("=") else None


def _font(cell):
    return float(getattr(cell.font, "size", None) or 11), bool(getattr(cell.font, "bold", False))


def need_width(cell):
    """一行放完這格最長一行所需欄寬；不需檢查回 None。"""
    s = _display_text(cell)
    if s is None:
        return None
    size, bold = _font(cell)
    return max(text_width(line, size, bold) for line in s.split("\n"))


def _lines_at(cell, width):
    """欄寬 width 時這格要幾行（手動換行＋自動折行）。"""
    size, bold = _font(cell)
    avail = max(1.0, width - _PAD)
    return sum(max(1, math.ceil((text_width(l, size, bold) - _PAD) / avail)) for l in str(_display_text(cell)).split("\n"))


def _cells(ws, min_col, max_col):
    """表格內要檢查的格：(cell, 列起, 列迄)；跳過合併格內部與跨多欄的合併格。"""
    merged = {(r.min_row, r.min_col): r for r in ws.merged_cells.ranges}
    inside = {(r, c) for rng in ws.merged_cells.ranges
              for r in range(rng.min_row, rng.max_row + 1) for c in range(rng.min_col, rng.max_col + 1)
              if (r, c) != (rng.min_row, rng.min_col)}
    for row in ws.iter_rows():
        for cell in row:
            if (cell.row, cell.column) in inside or cell.column < min_col or (max_col and cell.column > max_col):
                continue
            if getattr(cell.alignment, "horizontal", None) not in ("center", "centerContinuous"):
                continue
            if _display_text(cell) is None:
                continue
            rng = merged.get((cell.row, cell.column))
            if rng and rng.max_col > rng.min_col:
                continue
            yield cell, (rng.min_row if rng else cell.row), (rng.max_row if rng else cell.row)


def _col_w(ws, col):
    from openpyxl.utils import get_column_letter
    return float(ws.column_dimensions[get_column_letter(col)].width or 8.43)


def _height(ws, r0, r1):
    return sum(float(ws.row_dimensions[r].height or 15) for r in range(r0, r1 + 1))


def violations(ws, min_col=1, max_col=None):
    """回傳 [(座標, 文字, 需要寬, 目前寬)]：置中文字在目前欄寬會被擠成多行（且列高放不下多行時算切字）。"""
    out = []
    for cell, r0, r1 in _cells(ws, min_col, max_col):
        need, cur = need_width(cell), _col_w(ws, cell.column)
        if need <= cur:
            if "\n" in str(cell.value) and _lines_at(cell, cur) * _font(cell)[0] * _LINE > _height(ws, r0, r1) + 0.5:
                out.append((cell.coordinate, _display_text(cell), need, cur))   # 手動多行但列高不夠
            continue
        if cur >= MAX_WIDTH and _lines_at(cell, cur) * _font(cell)[0] * _LINE <= _height(ws, r0, r1) + 0.5:
            continue          # 已到最寬、換行後列高放得下
        out.append((cell.coordinate, _display_text(cell), need, cur))
    return out


def autofit(ws, min_col=1, max_col=None):
    """加寬放不下的欄（最多 MAX_WIDTH，只加寬不收窄），再把仍需換行的格的列高撐開。回傳 {欄字母: 新寬}。"""
    from openpyxl.utils import get_column_letter
    want = {}
    cells = list(_cells(ws, min_col, max_col))
    for cell, _r0, _r1 in cells:
        need, cur = need_width(cell), _col_w(ws, cell.column)
        if need > cur:
            col = get_column_letter(cell.column)
            want[col] = max(want.get(col, cur), min(need, max(MAX_WIDTH, cur)))
    for col, w in want.items():
        ws.column_dimensions[col].width = w
    for cell, r0, r1 in cells:   # 欄寬定案後，多行的格列高不夠就撐開（加在最後一列）
        need_h = _lines_at(cell, _col_w(ws, cell.column)) * _font(cell)[0] * _LINE
        have = _height(ws, r0, r1)
        if need_h > have + 0.5:
            ws.row_dimensions[r1].height = round(float(ws.row_dimensions[r1].height or 15) + need_h - have, 1)
    return want

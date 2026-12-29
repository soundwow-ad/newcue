# -*- coding: utf-8 -*-
"""
公式版 xlsx ＋ 值版 xlsx → 「有公式、也有快取值」的 xlsx。

簡易模式代理商組合（2008／凱絡）的 Excel 原本只給值版：openpyxl 寫的公式沒有快取值，
受保護檢視／PDF 會空白（地雷）。但代理商要點進儲存格看得到算法（12-29 Cristy：凱絡-純喫茶下載後沒公式）。
這裡拿同一個 model 的值版當快取值，補進公式版每個公式格的 <v>，
檔案一開就有數字、點進去又看得到公式；Excel 重算時也會得到同樣的數字（測試有核對）。
兩版版面必須逐格相同（同一個 renderer 只差 formulas 旗標）。
"""
import io
import re
import zipfile
from xml.sax.saxutils import escape, unescape

from openpyxl import load_workbook

# <c r="I8" s="5"><f>G8*H8</f><v></v></c>（openpyxl 寫法；也容許 <v/> 或沒有 <v>）
_CELL = re.compile(r'<c r="([A-Z]+\d+)"([^>]*)><f>([^<]*)</f>(?:<v\s*/>|<v></v>)?</c>')


def _sheet_paths(zf):
    """工作表名稱 → zip 內 xml 路徑（照 workbook.xml 與 rels 對應）。"""
    wb_xml = zf.read("xl/workbook.xml").decode("utf-8")
    rels = zf.read("xl/_rels/workbook.xml.rels").decode("utf-8")
    rid2t = {m.group(1): m.group(2) for m in re.finditer(r'<Relationship[^>]*Id="([^"]+)"[^>]*Target="([^"]+)"', rels)}
    rid2t.update({m.group(2): m.group(1) for m in re.finditer(r'<Relationship[^>]*Target="([^"]+)"[^>]*Id="([^"]+)"', rels)})
    out = {}
    for m in re.finditer(r'<sheet [^>]*name="([^"]+)"[^>]*r:id="([^"]+)"', wb_xml):
        t = rid2t.get(m.group(2), "")
        t = t.lstrip("/")
        out[unescape(m.group(1), {"&quot;": '"', "&apos;": "'"})] = t if t.startswith("xl/") else "xl/" + t
    return out


def _v(val):
    """快取值 → (t 屬性, <v> 內容)；None 表示不補。"""
    if val is None:
        return None
    if isinstance(val, bool):
        return ' t="b"', "1" if val else "0"
    if isinstance(val, (int, float)):
        return "", str(int(val)) if float(val).is_integer() else repr(float(val))
    return ' t="str"', escape(str(val))


def merge_formula_values(formula_bytes, value_bytes):
    """回傳公式版 xlsx bytes，每個公式格補上值版同位置的值當快取。"""
    vwb = load_workbook(io.BytesIO(value_bytes))
    vals = {ws.title: ws for ws in vwb.worksheets}
    src = zipfile.ZipFile(io.BytesIO(formula_bytes))
    path2title = {p: t for t, p in _sheet_paths(src).items()}
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as dst:
        for info in src.infolist():
            data = src.read(info.filename)
            ws = vals.get(path2title.get(info.filename))
            if ws is not None:
                def rep(m, ws=ws):
                    coord, attrs, f = m.group(1), m.group(2), m.group(3)
                    tv = _v(ws[coord].value)
                    if tv is None:
                        return m.group(0)
                    attrs = re.sub(r'\s+t="[^"]*"', "", attrs)
                    return f'<c r="{coord}"{attrs}{tv[0]}><f>{f}</f><v>{tv[1]}</v></c>'
                data = _CELL.sub(rep, data.decode("utf-8")).encode("utf-8")
            dst.writestr(info, data)
    return out.getvalue()

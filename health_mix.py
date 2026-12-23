"""一般CUE 加「全民健康視」平台（同一張 CUE；spec docs/specs/一般CUE加健康視.md）。

健康視以曝光次數計、沒有每日檔次：CUE 上排一列，檔次欄寫曝光次數，每日格子合併寫「執行週一至週五」。
放獨立新模組：Streamlit Cloud 推版後新模組必定重新載入，不受舊模組快取影響。
"""
from openpyxl.styles import Alignment
from openpyxl.utils import get_column_letter

import health_cue as hc

HEALTH = "全民健康視"
STATION = "全民健康視\n全科別診所"
REGION = "全台"
STORES = "300+面"
DAYPART = "07:00-22:00"
SPEC = "影片/影像 1920x1080 (MP4)"
SPOTS_COL_WIDTH = 17.5     # Excel 欄寬：放得下「1,234,567次」（16 號字）
DAYS_OPTIONS = hc.DAYS_OPTIONS   # ["週一至週五", "每日"]


def is_health(r):
    return bool(r.get("is_health")) or r.get("media") == HEALTH


def make_row(seconds, net, ndays, days_opt=DAYS_OPTIONS[0], pricing=None):
    """一般CUE rows 格式的健康視列。net＝健康視分到的預算（未稅）。"""
    c = hc.calc(int(seconds), net, pricing)
    return {
        "media": HEALTH, "region": REGION, "station": STATION, "program_num": STORES,
        "daypart": DAYPART, "seconds": int(seconds), "spots": 0, "schedule": [0] * int(ndays),
        "rate_display": c["list"], "pkg_display": c["net"], "is_pkg_member": False, "nat_pkg_display": 0,
        "is_health": True, "impressions": c["impressions"], "days_text": f"執行{days_opt}",
        "skip_store_total": True,
    }


def split_out(rows):
    """(其他平台列, 健康視列)。"""
    return [r for r in rows if not is_health(r)], [r for r in rows if is_health(r)]


def scale(r, ratio):
    """跨月拆頁／分段：健康視列的曝光依天數比例（金額由呼叫端照原本規則拆）。"""
    if is_health(r) and isinstance(r.get("impressions"), (int, float)):
        r["impressions"] = int(round(r["impressions"] * ratio))
    return r


def spots_text(r):
    if r.get("spots_text"):          # 萬家福手推車：檔次欄寫 1（cart_media.py）
        return r["spots_text"]
    return f"{int(r.get('impressions') or 0):,}次"


def remarks(start_no):
    """一般CUE 備註後面加的健康視三條（編號接續）。"""
    return [
        f"{start_no}.全民健康視：因應場域屬性，診所開診與休診時段不一，故不保證每家診所每日與各時段曝光次數維持一致，"
        "曝光記錄以後台系統數據為最終依據。",
        f"{start_no + 1}.全民健康視：若實際曝光次數未達購買總量，將延長執行期至達成保證曝光數為止。",
        f"{start_no + 2}.全民健康視：若遇不可抗力因素致媒體長期停播，將按實際播出天數與曝光量，依專案優惠比例核算結案。",   # 12-16 Jonathan：所有健康視 CUE 加不可抗力停播條款
    ]


def add_remarks(rem, rows):
    """有健康視列時，在備註後面加健康視兩條；已加過不重複。"""
    rem = list(rem or [])
    if not any(is_health(r) for r in rows) or any("全民健康視：" in t for t in rem):
        return rem
    return rem + remarks(len(rem) + 1)


def patch_excel_row(ws, row, first_day_col, ndays, spots_col, r, font=None):
    """Excel：每日格子合併寫執行日、檔次欄寫曝光次數。健康視有自己的走期（hv_mask）時只合併走期內的格子。"""
    import health_period as hp
    off, ndays = hp.span(r, ndays)
    first_day_col += off
    if ndays > 0 and r.get("cart_merge_up") and _merge_up(ws, row, first_day_col, first_day_col + ndays - 1):
        pass                             # 手推車贈送多店：與上一列合併成一格（600 台只製作一次）
    elif ndays > 0:
        c = ws.cell(row, first_day_col)
        c.value = r.get("days_text") or ""
        if font is not None:
            c.font = font
        c.alignment = Alignment(horizontal="center", vertical="center")
        if ndays > 1:
            ws.merge_cells(start_row=row, start_column=first_day_col, end_row=row, end_column=first_day_col + ndays - 1)
    s = ws.cell(row, spots_col)
    s.value = spots_text(r)
    letter = get_column_letter(spots_col)   # 檔次欄原本只容得下數字，「153,600次」要加寬
    if (ws.column_dimensions[letter].width or 0) < SPOTS_COL_WIDTH:
        ws.column_dimensions[letter].width = SPOTS_COL_WIDTH
    s.number_format = "@"
    s.alignment = Alignment(horizontal="center", vertical="center")


def _merge_up(ws, row, c0, c1):
    """把本列 c0～c1 併進上一列同欄位的合併格；找不到上一列的合併格就回 False（照單列寫）。"""
    for rng in list(ws.merged_cells.ranges):
        if rng.min_col == c0 and rng.max_col == c1 and rng.max_row == row - 1:
            top = rng.min_row
            ws.unmerge_cells(str(rng))
            ws.merge_cells(start_row=top, start_column=c0, end_row=row, end_column=c1)
            return True
    return False


def html_cells(r, ndays):
    """HTML：每日格子合併一格＋檔次格（取代原本逐日 td 與合計 td）。"""
    from utils import html_escape
    import health_period as hp
    total = max(int(ndays), 1)
    off, n = hp.span(r, int(ndays))
    if n <= 0:
        cells = "<td></td>" * total
    elif r.get("cart_merge_up"):        # 手推車贈送多店：上一列的合併格已 rowspan 蓋住
        cells = "<td></td>" * off + "<td></td>" * (total - off - n)
    else:
        rs = f" rowspan='{int(r['cart_block'])}'" if int(r.get("cart_block") or 1) > 1 else ""
        cells = ("<td></td>" * off
                 + f"<td colspan='{n}'{rs} style='text-align:center'>{html_escape(r.get('days_text') or '')}</td>"
                 + "<td></td>" * (total - off - n))
    return cells + f"<td style='font-weight:bold; background-color:#f0f0f0;'>{spots_text(r)}</td></tr>"

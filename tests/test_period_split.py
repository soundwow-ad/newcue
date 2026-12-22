"""跨月拆表：依走期起日每滿一個月（period_split.py；Jonathan 12-22）。"""
import io
from datetime import date

from openpyxl import load_workbook

import one_sheet
import period_split as ps
from excel_renderer import render_excel_into
from utils import get_remarks_text


def test_起日滿月切法():
    assert ps.rolling_ranges(date(2027, 1, 25), date(2027, 3, 14)) == [
        (date(2027, 1, 25), date(2027, 2, 24)), (date(2027, 2, 25), date(2027, 3, 14))]
    assert ps.rolling_ranges(date(2027, 1, 31), date(2027, 3, 31))[0] == (date(2027, 1, 31), date(2027, 2, 27))


def _rows(n):
    return [{"media": "全家廣播", "region": "全省", "program_num": 4000, "daypart": "07:00-23:00", "seconds": 20,
             "spots": 8 * n, "schedule": [8] * n, "rate_display": 300000, "pkg_display": 300000, "is_pkg_member": False}]


def test_excel依起日滿月分頁與合成一頁():
    s, e = date(2027, 1, 25), date(2027, 3, 14)
    try:
        ps.set(True)
        x = render_excel_into("鉑霖", s, e, "客戶", "1", "產品", _rows((e - s).days + 1),
                              get_remarks_text(date(2027, 1, 20), "2027年3月", date(2027, 4, 14)), 200000, 0, "承辦人", 300000)
        assert load_workbook(io.BytesIO(x)).sheetnames == ["1.25-2.24", "2.25-3.14"]
        y = one_sheet.stack_months(x, s, e, ps.ranges(s, e))
        wb = load_workbook(io.BytesIO(y))
        assert wb.sheetnames == ["1.25-3.14"]
        vals = [c.value for r in wb.active.iter_rows() for c in r]
        assert "全期總計" in vals and 210000 in vals
    finally:
        ps.set(False)
    assert ps.ranges(s, e)[0] == (s, date(2027, 1, 31))     # 沒勾回到日曆月

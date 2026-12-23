"""開始日預設＝今天＋7 天（default_dates.py，12-23 Jonathan）。"""
from datetime import date, datetime

import default_dates as dd


def test_預設開始日今天加7天():
    t = date(2026, 12, 23)
    assert dd.start(t) == date(2026, 12, 30)
    assert dd.end(dd.start(t)) == date(2027, 1, 29)


def test_太早提醒():
    t = date(2026, 12, 23)
    assert dd.too_early(date(2026, 12, 29), t)
    assert not dd.too_early(date(2026, 12, 30), t)
    assert not dd.too_early(datetime(2027, 1, 5), t)

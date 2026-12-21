"""請款月份／付款兌現日預設（remark_defaults.py；Jonathan 12-21）。"""
from datetime import date

import remark_defaults as rd


def test_請款月份_播畢當月_過25號算下個月():
    assert rd.billing_month(date(2027, 5, 13)) == "2027年5月"
    assert rd.billing_month(date(2027, 5, 25)) == "2027年5月"
    assert rd.billing_month(date(2027, 5, 26)) == "2027年6月"
    assert rd.billing_month(date(2027, 12, 31)) == "2028年1月"
    assert rd.billing_month(date(2027, 5, 13), "roc") == "116年5月"


def test_付款兌現日_播畢後一個月():
    assert rd.payment_date(date(2027, 5, 13)) == date(2027, 6, 13)
    assert rd.payment_date(date(2027, 1, 31)) == date(2027, 2, 28)
    assert rd.payment_date(date(2027, 12, 20)) == date(2028, 1, 20)
    assert rd.roc_dot(date(2027, 6, 3)) == "116.06.03"


def test_預設跟著走期_業務改過的不動():
    ss = {}
    assert rd.follow(ss, "bill", "2027年5月") == "2027年5月"
    assert rd.follow(ss, "bill", "2027年6月") == "2027年6月"     # 沒改過：跟著走期變
    ss["bill"] = "發票開立日2027年3月1日"                          # 業務自己改
    assert rd.follow(ss, "bill", "2027年7月") == "發票開立日2027年3月1日"


def test_舊寫死的2026年2月與佔位XX視為沒填():
    ss = {"bill": "2026年2月", "pay": "116.XX.XX"}
    widget = {}
    rd.follow(ss, "bill", "2027年5月", widget, "w_bill")
    rd.follow(ss, "pay", "116.06.13")
    assert ss["bill"] == "2027年5月" and widget["w_bill"] == "2027年5月" and ss["pay"] == "116.06.13"

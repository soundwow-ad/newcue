# -*- coding: utf-8 -*-
"""廣告名稱切換／複製客戶建新產品的純邏輯（spec docs/specs/廣告名稱切換與複製客戶.md）。"""
from datetime import date

import ad_names

SEL = {"rid": "1", "名稱": "測試汽車股份有限公司", "統編": "11112222", "產品": "租車"}


def test_siblings_同統編去重且自己排第一():
    found = [SEL, {"rid": "2", "名稱": "測試汽車", "統編": "11112222", "產品": "叫車"},
             {"rid": "3", "名稱": "測試汽車股份有限公司", "統編": "11112222", "產品": "租車"},
             {"rid": "4", "名稱": "別家", "統編": "99999999", "產品": "豪車"},
             {"rid": "5", "名稱": "測試汽車", "統編": "11112222", "產品": "中古車"}]
    out = ad_names.siblings(SEL, found)
    assert [c["rid"] for c in out] == ["1", "5", "2"]


def test_siblings_沒統編用客戶名稱():
    sel = {"rid": "1", "名稱": "小店", "統編": "", "產品": "A"}
    out = ad_names.siblings(sel, [{"rid": "2", "名稱": "小 店", "統編": "", "產品": "B"},
                                  {"rid": "3", "名稱": "大店", "統編": "", "產品": "C"}])
    assert [c["產品"] for c in out] == ["A", "B"]


def test_siblings_搜尋漏掉自己也補回():
    assert ad_names.siblings(SEL, []) == [SEL]


def test_prefill_from_raw():
    raw = {"客戶名稱": "測試汽車股份有限公司", "統一編號": "11112222", "產品名稱": "租車", "客戶類別": "直客",
           "產業別": "交通工具", "業務": ["王業務"], "主管": "李主管", "客服": ["王業務"], "初次託播金額": "150000",
           "承辦人": "陳窗口", "職稱": "課長", "專線/分機": "02-1234-5678 #100", "電子郵件信箱": "",
           "帳款聯絡人": "陳窗口", "專線/分機2": "02-1234-5678 #100", "通訊地址": "台北市某區",
           "客戶重要注意事項": "無", "工商登記公示資料": "hash@商工登記.pdf", "付款條件": "播畢付款",
           "現折%": "", "退佣%": "0", "每月結帳日": "2022/01/11", "每月請款日": "2022/01/10", "付款方式": ["匯款"]}
    pf = ad_names.prefill_from_raw(raw, " 春節檔 ")
    assert pf["product"] == "春節檔" and pf["name"] == "測試汽車股份有限公司" and pf["tax"] == "11112222"
    assert pf["sales"] == "王業務" and pf["cs"] == ["王業務"] and pf["paymethod"] == ["匯款"]
    assert pf["phone"] == pf["ar_phone"] == "02-1234-5678 #100"
    assert pf["close"] == date(2022, 1, 11) and pf["bill"] == date(2022, 1, 10)
    assert pf["file"] == "hash@商工登記.pdf" and ad_names.file_name(pf["file"]) == "商工登記.pdf"


def test_prefill_空值不爆():
    pf = ad_names.prefill_from_raw({}, "X")
    assert pf["close"] is None and pf["note"] == "無" and pf["rebate"] == "0" and pf["file"] == ""

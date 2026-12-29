# -*- coding: utf-8 -*-
"""預估核算：預算→檔次須與一般CUE（calculate_plan_data）同結果；檔次→預算反推一致。"""
import pytest
from streamlit.testing.v1 import AppTest

from calculator import calculate_plan_data
from estimate_v2 import MODE_BUDGET, MODE_SPOTS, estimate_line

REGS = ["北區", "桃竹苗", "中區", "雲嘉南", "高屏", "東區"]


def _db():
    def media(nat, std_nat, reg, std_reg):
        d = {"Day_Part": "07-23", "_Region_Std_Spots": {"全省": std_nat}, "Std_Spots": std_nat, "全省": nat}
        for r in REGS:
            d[r] = reg
            d["_Region_Std_Spots"][r] = std_reg
        return d
    return {
        "全家廣播": media([400000, 300000], 480, [100000, 80000], 480),
        "新鮮視": media([500000, 360000], 504, [120000, 90000], 336),
        "家樂福": {"量販_全省": {"List": 300000, "Net": 240000, "Std_Spots": 420, "Day_Part": "x"},
                 "超市_全省": {"List": 100000, "Net": 80000, "Std_Spots": 720, "Day_Part": "x"}},
    }


FACTORS = {"全家廣播": {10: 0.5, 20: 1.0, 30: 1.5}, "新鮮視": {10: 0.5, 20: 1.0}, "家樂福": {20: 1.0, 30: 1.4}}


def _cue_spots(media, region, sec, budget):
    nat = region == "全省"
    cfg = {media: {"share": 100, "sec_shares": {sec: 100}, "is_national": nat, "regions": ["全省"] if nat else [region]}}
    rows, total_list, _ = calculate_plan_data(cfg, budget, 30, _db(), FACTORS, {"家樂福_量販": 1, "家樂福_超市": 1}, REGS)
    return rows[0]["spots"], total_list, rows


@pytest.mark.parametrize("plat,media,region,sec,budget", [
    ("全家廣播", "全家廣播", "全省", 20, 640000),
    ("全家廣播", "全家廣播", "中區", 30, 123456),
    ("新鮮視", "新鮮視", "全省", 10, 250000),
    ("新鮮視", "新鮮視", "北區", 20, 99999),
    ("萬家福．樂家康", "家樂福", "全省", 30, 300000),
])
def test_預算算檔次同一般CUE(plat, media, region, sec, budget):
    r = estimate_line(plat, region, sec, budget, MODE_BUDGET, _db(), FACTORS)
    spots, total_list, rows = _cue_spots(media, region, sec, budget)
    assert r["檔次"] == spots and r["實收"] == budget
    if region == "全省" or media == "家樂福":
        assert r["定價"] == total_list
    if media == "家樂福":
        assert r["超市檔次"] == rows[1]["spots"]


def test_檔次算預算反推回同檔次():
    r = estimate_line("全家廣播", "全省", 20, 1000, MODE_SPOTS, _db(), FACTORS)
    assert r["實收"] == 625000   # 300000/480 × 1000
    back = estimate_line("全家廣播", "全省", 20, r["實收"], MODE_BUDGET, _db(), FACTORS)
    assert back["檔次"] == 1000
    odd = estimate_line("全家廣播", "全省", 20, 101, MODE_SPOTS, _db(), FACTORS)
    assert "偶數" in odd["note"]


def test_錯誤輸入():
    assert "error" in estimate_line("萬家福．樂家康", "北區", 20, 1000, MODE_BUDGET, _db(), FACTORS)
    assert "error" in estimate_line("全家廣播", "全省", 20, 0, MODE_BUDGET, _db(), FACTORS)
    assert "error" in estimate_line("全家廣播", "全省", 20, 1000, MODE_BUDGET, {}, FACTORS)


def _script():
    from estimate_v2 import render_estimate
    db = {"\u5168\u5bb6\u5ee3\u64ad": {"Day_Part": "x", "_Region_Std_Spots": {"\u5168\u7701": 480}, "Std_Spots": 480, "\u5168\u7701": [400000, 300000]}}
    from config import REGIONS_ORDER
    render_estimate(db, {"\u5168\u5bb6\u5ee3\u64ad": {20: 1.0}}, store_counts={r: 100 for r in REGIONS_ORDER})


def test_畫面():
    at = AppTest.from_function(_script, default_timeout=60).run()
    assert not at.exception, at.exception
    assert any(m.label == "實收預估合計（未稅）" and m.value == "$100,000" for m in at.metric)
    assert any(m.label == "總曝光次數" and m.value == "96,000" for m in at.metric)   # 600 店 × 160 檔
    at.radio(key="est_mode").set_value("檔次 → 預算").run()
    assert not at.exception, at.exception
    assert any(m.label == "實收預估合計（未稅）" and m.value == "$62,500" for m in at.metric)


STORES = {**{r: 100 + i for i, r in enumerate(REGS)}, **{f"新鮮視_{r}": 50 + i for i, r in enumerate(REGS)},
          "家樂福_量販": 120, "家樂福_超市": 220}


@pytest.mark.parametrize("plat,media,region,sec,budget", [
    ("全家廣播", "全家廣播", "全省", 20, 640000),
    ("新鮮視", "新鮮視", "北區", 20, 99999),
    ("萬家福．樂家康", "家樂福", "全省", 30, 300000),
])
def test_人流同一般CUE(plat, media, region, sec, budget):
    from estimate_v2 import add_reach
    from simple_reach import compute_reach_from_rows
    r = estimate_line(plat, region, sec, budget, MODE_BUDGET, _db(), FACTORS)
    add_reach(r, STORES, 30)
    nat = region == "全省"
    cfg = {media: {"share": 100, "sec_shares": {sec: 100}, "is_national": nat, "regions": ["全省"] if nat else [region]}}
    rows, _, _ = calculate_plan_data(cfg, budget, 30, _db(), FACTORS, STORES, REGS)
    t = compute_reach_from_rows(rows, 30)["total"]
    assert r["曝光"] == int(t["impressions"]) and r["人流"] == int(t["traffic"] + 0.5)
    assert r["人流"] > 0


def test_健康視同健康視CUE():
    import health_cue as hc
    r = estimate_line("全民健康視", "全省", 15, 250000, MODE_BUDGET, _db(), FACTORS)
    c = hc.calc(15, 250000)
    assert (r["曝光"], r["實收"], r["定價"]) == (c["impressions"], c["net"], c["list"]) == (320000, 250000, 312500)
    back = estimate_line("全民健康視", "全省", 15, 320000, MODE_SPOTS, _db(), FACTORS)   # 曝光次數 → 實收
    assert back["實收"] == 250000 and back["曝光"] == 320000
    assert "error" in estimate_line("全民健康視", "全省", 60, 1000, MODE_BUDGET, _db(), FACTORS)


def _script_health():
    from config import REGIONS_ORDER
    from estimate_v2 import render_estimate
    db = {"\u5168\u5bb6\u5ee3\u64ad": {"Day_Part": "x", "_Region_Std_Spots": {"\u5168\u7701": 480}, "Std_Spots": 480,
                                     "\u5168\u7701": [400000, 300000]}}
    render_estimate(db, {"\u5168\u5bb6\u5ee3\u64ad": {20: 1.0}}, store_counts={r: 100 for r in REGIONS_ORDER})


def test_畫面_健康視():
    at = AppTest.from_function(_script_health, default_timeout=60)
    at.session_state["est_ids"] = [0, 5]
    at.session_state["est_p_5"] = "全民健康視"
    at.session_state["est_s_5"] = 15
    at.session_state["est_v_b_5"] = 250000
    at.run()
    assert not at.exception, at.exception
    assert not at.warning, [w.value for w in at.warning]
    assert any(m.label == "實收預估合計（未稅）" and m.value == "$350,000" for m in at.metric)
    assert any(m.label == "總曝光次數" and m.value == "416,000" for m in at.metric)   # 96,000 + 健康視 320,000


def test_畫面_下拉新增刪除():
    at = AppTest.from_function(_script, default_timeout=60).run()
    assert [sb.label for sb in at.selectbox][:3] == ["平台", "區域", "秒數"]   # 看得到的下拉選單
    at.button(key="est_add").click().run()
    assert not at.exception, at.exception
    assert at.session_state["est_ids"] == [0, 1]
    assert any(m.label == "實收預估合計（未稅）" and m.value == "$200,000" for m in at.metric)
    at.selectbox(key="est_p_1").set_value("萬家福．樂家康").run()
    assert not [sb for sb in at.selectbox if sb.key == "est_r_1"]           # 只有全省、不顯示區域選單
    at.selectbox(key="est_p_1").set_value("新鮮視").run()
    assert [sb for sb in at.selectbox if sb.key == "est_r_1"]                # 新鮮視可選區域
    at.button(key="est_del_1").click().run()
    assert at.session_state["est_ids"] == [0]
    assert any(m.label == "實收預估合計（未稅）" and m.value == "$100,000" for m in at.metric)


def _script_fv():
    from estimate_v2 import render_estimate
    db = {"\u65b0\u9bae\u8996": {"Day_Part": "x", "_Region_Std_Spots": {"\u5168\u7701": 504}, "Std_Spots": 504,
                               "\u5168\u7701": [500000, 360000]}}
    render_estimate(db, {"\u65b0\u9bae\u8996": {5: 0.5, 10: 1.0, 20: 2.0, 30: 3.0}})


def test_畫面_新鮮視自填秒數():
    at = AppTest.from_function(_script_fv, default_timeout=60)
    at.session_state["est_p_0"] = "新鮮視"
    at.run()
    at.number_input(key="est_sn_0").set_value(83).run()
    assert not at.exception, at.exception
    assert any(m.label == "總檔次" and m.value == "18" for m in at.metric)   # 100,000 ÷ (360000/504×8.5) → 17 → 補偶數 18


def test_稅金與含稅():
    # 12-29 業務：未稅後面加稅金 5%、含稅金額
    from estimate_v2 import vat
    assert vat(51429) == 2571 and vat(100000) == 5000 and vat(10) == 1   # 0.5 進位


def test_店數螢幕數():
    # 12-29 業務：區域旁顯示店數／螢幕數（新鮮視算面、其他算店；全省＝六區加總）
    from estimate_v2 import store_text
    fam = estimate_line("全家廣播", "全省", 20, 640000, MODE_BUDGET, _db(), FACTORS)
    assert store_text(fam, STORES) == f"{sum(100 + i for i in range(len(REGS))):,}店"
    fv = estimate_line("新鮮視", "北區", 20, 99999, MODE_BUDGET, _db(), FACTORS)
    assert store_text(fv, STORES) == f"{STORES['新鮮視_北區']}面"
    wjf = estimate_line("萬家福．樂家康", "全省", 30, 300000, MODE_BUDGET, _db(), FACTORS)
    assert store_text(wjf, STORES) == "量販 120店／超市 220店"
    hl = estimate_line("全民健康視", "全省", 15, 250000, MODE_BUDGET, _db(), FACTORS)
    assert store_text(hl, STORES) == "300+面"
    assert store_text(fam, None) == "—"


def test_畫面_稅金欄與店數():
    at = AppTest.from_function(_script, default_timeout=60).run()
    assert not at.exception, at.exception
    assert any(m.label == "稅金 5%" and m.value == "$5,000" for m in at.metric)
    assert any(m.label == "含稅合計" and m.value == "$105,000" for m in at.metric)
    df = at.dataframe[0].value
    assert list(df.columns[:3]) == ["平台", "區域", "店數／螢幕"]
    assert {"實收（未稅）", "稅金 5%", "含稅金額"} <= set(df.columns)
    assert df.iloc[0]["店數／螢幕"] == "600店" and df.iloc[0]["含稅金額"] == "105,000"

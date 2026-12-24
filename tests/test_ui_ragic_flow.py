# -*- coding: utf-8 -*-
"""Ragic 存檔流程的畫面測試（AppTest；假 Ragic，不連線寫入）。
需要讀 Google 試算表設定檔（與正式 app 相同）；讀不到時略過。"""
import io
import os
from datetime import date

import pytest
from openpyxl import load_workbook

pytest.importorskip("streamlit.testing.v1")
from streamlit.testing.v1 import AppTest  # noqa: E402

HARNESS = os.path.join(os.path.dirname(__file__), "ui_harness_ragic.py")
USER = {"email": "a@x.com", "name": "王小明", "groups": []}
COMBOS = [{"media": "全家廣播", "region": "全省", "seconds": 15}, {"media": "家樂福", "region": "全省", "seconds": 20}]


def _app(mode, **state):
    at = AppTest.from_file(HARNESS, default_timeout=600)
    at.session_state["ragic_user"] = USER
    at.session_state["cue_mode"] = mode
    at.session_state["simple_payment"] = "115.12.31"   # 簡易模式存檔必填（佔位 XX 會擋存檔）
    for k, v in state.items():
        at.session_state[k] = v
    at.run()
    if any("設定檔載入失敗" in e.value for e in at.error):
        pytest.skip("讀不到 Google 試算表設定檔")
    return at


def _ok(at):
    assert not at.exception, at.exception[0].value
    assert not [e.value for e in at.error], [e.value for e in at.error]


def _rec(at):
    return at.session_state["cue_record"]


def test_simple_save_update_dirty_reopen():
    at = _app("簡易模式")
    at.text_input(key="simple_client").input("客戶A").run()
    at.button(key="simple_save_btn").click().run()
    _ok(at)
    assert _rec(at)["snap"]["version"] == 1
    assert not any("尚未存檔" in w.value for w in at.warning)
    at.session_state["simple_budget2"] = 300000
    at.run()
    assert any("尚未存檔" in w.value for w in at.warning)                  # 改了沒存要提醒
    at.button(key="simple_save_btn").click().run()
    _ok(at)
    assert _rec(at)["snap"]["version"] == 2 and list(at.session_state["_fake_db"]) == ["100"]   # 更新同一筆
    assert any("預算" in c for c in _rec(at)["snap"]["history"][-1]["changes"])
    # 換模式、弄亂欄位後從「我的 CUE」開啟
    at.session_state["cue_mode"] = "一般CUE"
    at.session_state["simple_client"] = "zzz"
    at.run()
    at.button(key="mycue_open").click().run()
    _ok(at)
    assert at.session_state["cue_mode"] == "簡易模式"
    assert at.text_input(key="simple_client").value == "客戶A" and at.session_state["simple_budget2"] == 300000
    assert not any("尚未存檔" in w.value for w in at.warning)              # 剛開啟＝與存檔一致


def test_fixed_project_save():
    at = _app("專案CUE")
    at.button(key="fp_save_btn").click().run()
    _ok(at)
    assert _rec(at)["snap"]["waves"][0]["rows"][0]["platform"] == "家樂福"


def test_annual_save_merges_wave_files_and_restores():
    waves = [{"start": date(2027, 1, 4), "end": date(2027, 1, 31), "combo_spots": [800, 300], "combo_net": [100000, 90000]},
             {"start": date(2027, 3, 1), "end": date(2027, 3, 31), "combo_spots": [800, 0], "combo_net": [100000, 0]}]
    at = _app("年約季約細CUE", aq_combos=COMBOS, aq_waves=waves)
    at.text_input(key="aq_client").input("年約客戶").run()
    at.button(key="aq_save_btn").click().run()
    _ok(at)
    snap = _rec(at)["snap"]
    assert len(snap["waves"]) == 2 and sum(r["net"] for w in snap["waves"] for r in w["rows"]) == 290000
    xl = at.session_state["_fake_last_files"]["1015320"][1]
    assert load_workbook(io.BytesIO(xl)).sheetnames == ["波段1", "波段2"]   # 各波合成一檔
    at.session_state["cue_mode"] = "簡易模式"
    at.session_state["aq_waves"] = []
    at.run()
    at.button(key="mycue_open").click().run()
    _ok(at)
    assert at.text_input(key="aq_client").value == "年約客戶"
    assert at.number_input(key="aq_tbl_net_0_1").value == 90000


def test_annual_agency_wave_settings_persist():
    waves = [{"start": date(2027, 1, 4), "end": date(2027, 1, 31), "combo_spots": [800, 300], "combo_net": [100000, 90000]}]
    at = _app("年約季約細CUE", aq_combos=COMBOS, aq_waves=waves, agency_unlocked=True)
    at.radio(key="aq_format").set_value("凱絡").run()
    rem = next(t for t in at.text_area if t.key.startswith("aq_ag_rem_0_"))
    rem.input("自訂備註一行").run()
    at.text_input(key="aq_ag_pay_0").input("自訂請款").run()
    at.button(key="aq_save_btn").click().run()
    _ok(at)
    assert _rec(at)["snap"]["header"]["format"] == "凱絡"
    at.session_state["cue_mode"] = "簡易模式"
    at.session_state["aq_waves"] = []
    at.run()
    at.button(key="mycue_open").click().run()
    _ok(at)
    rem = next(t for t in at.text_area if t.key.startswith("aq_ag_rem_0_"))
    assert rem.value == "自訂備註一行" and at.text_input(key="aq_ag_pay_0").value == "自訂請款"


def test_general_cue_save_and_reopen():
    at = _app("一般CUE")
    at.button(key="gen_save_btn").click().run()
    _ok(at)
    snap = _rec(at)["snap"]
    assert sum(r["net"] for r in snap["waves"][0]["rows"]) == int(snap["header"]["final"])
    at.button(key="mycue_open").click().run()
    _ok(at)
    assert at.session_state["cue_mode"] == "一般CUE"


@pytest.mark.parametrize("sub,btn,mode", [("自訂代理商CUE", "ag_save_btn", "代理商CUE"),
                                          ("一鍵CUE（模板）", "agsimple_save_btn", "代理商一鍵")])
def test_agency_save(sub, btn, mode):
    at = _app("代理商CUE", agency_unlocked=True, agency_sub_mode=sub)
    at.button(key=btn).click().run()
    _ok(at)
    assert _rec(at)["snap"]["mode"] == mode


def test_not_logged_in_no_save_button():
    at = AppTest.from_file(HARNESS, default_timeout=600)
    at.session_state["cue_mode"] = "簡易模式"
    at.run()
    assert not any(b.key == "simple_save_btn" for b in at.button)


# ---------------------------------------------------------------- 第 3 期：檔次調整（加贈）
def _enable_bonus(at, prefix, spots=3):
    at.run()   # AppTest：存檔觸發 st.rerun 後的下一次操作可能沒送進去，先補跑一次（瀏覽器操作無此問題）
    cb = next(c for c in at.checkbox if str(c.key).startswith(f"{prefix}cb_en_"))
    skey = cb.key[len(f"{prefix}cb_en_"):]
    cb.check()
    at.number_input(key=f"{prefix}cb_spots_{skey}").set_value(spots)
    at.run()
    return skey


def _xlsx_text(at):
    wb = load_workbook(io.BytesIO(at.session_state["_fake_last_files"]["1015320"][1]))
    return " ".join(str(c.value) for ws in wb.worksheets for r in ws.iter_rows() for c in r if c.value is not None)


def _totals(snap):
    rows = [r for w in snap["waves"] for r in w["rows"]]
    return sum(r["spots"] for r in rows), sum(r["net"] for r in rows), [r["kind"] for r in rows]


@pytest.mark.parametrize("mode,prefix,btn,state", [
    ("專案CUE", "fp_", "fp_save_btn", {}),
    ("簡易模式", "simple_", "simple_save_btn", {}),
    ("一般CUE", "", "gen_save_btn", {}),
    ("年約季約細CUE", "aq_", "aq_save_btn",
     {"aq_combos": COMBOS, "aq_waves": [{"start": date(2027, 1, 4), "end": date(2027, 1, 31),
                                         "combo_spots": [800, 300], "combo_net": [100000, 90000]}]}),
])
def test_bonus_adds_spots_keeps_net(mode, prefix, btn, state):
    at = _app(mode, **state)
    at.button(key=btn).click().run()
    _ok(at)
    s1, n1, _ = _totals(_rec(at)["snap"])
    _enable_bonus(at, prefix)
    assert any("尚未存檔" in w.value for w in at.warning)
    at.button(key=btn).click().run()
    _ok(at)
    snap = _rec(at)["snap"]
    s2, n2, kinds = _totals(snap)
    assert s2 > s1 and n2 == n1 and "bonus" in kinds                  # 加贈：檔次增加、實收不變
    assert snap["version"] == 2 and any("檔次" in c for c in snap["history"][-1]["changes"])
    assert "加贈" in _xlsx_text(at)                                    # Excel 重新產出含加贈列
    # 開啟還原後加贈設定仍在
    at.session_state["cue_mode"] = "專案CUE" if mode != "專案CUE" else "簡易模式"
    at.run()
    at.button(key="mycue_open").click().run()
    _ok(at)
    assert any(str(c.key).startswith(f"{prefix}cb_en_") and c.value for c in at.checkbox)
    assert not any("尚未存檔" in w.value for w in at.warning)


@pytest.mark.parametrize("fmt", ["2008傳媒", "凱絡"])
def test_bonus_agency_annual(fmt):
    waves = [{"start": date(2027, 1, 4), "end": date(2027, 1, 31), "combo_spots": [800, 300], "combo_net": [100000, 90000]}]
    at = _app("年約季約細CUE", aq_combos=COMBOS, aq_waves=waves, agency_unlocked=True)
    at.radio(key="aq_format").set_value(fmt).run()
    at.button(key="aq_save_btn").click().run()
    s1, n1, _ = _totals(_rec(at)["snap"])
    _enable_bonus(at, "aqag_", spots=4)
    at.button(key="aq_save_btn").click().run()
    _ok(at)
    s2, n2, _ = _totals(_rec(at)["snap"])
    assert s2 > s1 and n2 == n1


def test_bonus_agency_custom():
    at = _app("代理商CUE", agency_unlocked=True, agency_sub_mode="自訂代理商CUE")
    at.button(key="ag_save_btn").click().run()
    s1, n1, _ = _totals(_rec(at)["snap"])
    _enable_bonus(at, "ag_", spots=5)
    at.button(key="ag_save_btn").click().run()
    _ok(at)
    s2, n2, _ = _totals(_rec(at)["snap"])
    assert s2 == s1 + 5 * 31 and n2 == n1          # 預設走期 31 天（12-23 起今天＋7 天開始），每日 +5


# ---------------------------------------------------------------- 第 5 期：編號、先存再下載、送出即成交、營運加贈、管理、統計
import re  # noqa: E402

CUSTOMER = {"rid": "9", "編號": "C01399", "名稱": "客戶甲股份有限公司", "統編": "12345675", "產品": "產品乙",
            "類別": "直客", "業務": "王小明", "主管": "李主管", "客服": ["陳客服"], "付款條件": "月結30天",
            "現折": "5", "退佣": "0"}
BOSS = {"email": "boss@x.com", "name": "營運主管 Boss", "groups": []}


def _after_rerun(at, *keys, **values):
    """AppTest：按鈕觸發 st.rerun 後，舊畫面元件可能已不存在，先補值再重跑（瀏覽器無此問題）。"""
    for kind in ("text_input", "text_area", "selectbox", "date_input", "multiselect", "checkbox", "toggle"):   # 訂檔資料區送出後換新 key
        for w in getattr(at, kind):
            if w.key and ("_od_" in w.key or "_chk_" in w.key or "_cue_" in w.key or "_chg_" in w.key) and w.key not in at.session_state and w.key not in values:
                at.session_state[w.key] = {"multiselect": [], "date_input": None, "checkbox": False, "toggle": False,
                                                "selectbox": (getattr(w, "options", None) or [""])[0]}.get(kind, "")
    for k in keys:
        if k not in at.session_state:
            at.session_state[k] = ""
    for k, v in values.items():
        if k not in at.session_state:
            at.session_state[k] = v
    at.run()


def _has(at, key):
    return any(b.key == key for b in at.button)


def _apply_cue(at, prefix):
    """兩段式：先存檔（才有模擬編號）→ 🎫 申請 CUE號（已有 CUE號 時跳過）。"""
    at.run()
    if not _has(at, f"{prefix}_cue_apply") and not _has(at, f"{prefix}_cue_drop") and _has(at, f"{prefix}_btn"):
        at.button(key=f"{prefix}_btn").click().run()
        at.run()
    if _has(at, f"{prefix}_cue_apply"):
        at.button(key=f"{prefix}_cue_apply").click().run()
        at.run()


def _fill_invoice(at, prefix="inv"):
    """🧾 發票資訊：開立日＋現折開立方式（測試客戶有現折 5%）。"""
    at.run()
    at.radio(key=f"{prefix}_w_disc").set_value("扣現折後開").run()
    at.date_input(key=f"{prefix}_w_date0").set_value(date(2027, 2, 12)).run()


def _confirm(at):
    """勾選送出前核對清單。"""
    if any(str(c.key).endswith("_chg_oldsign") for c in at.checkbox) and not at.session_state["_fake_sign"]:
        next(c for c in at.checkbox if str(c.key).endswith("_chg_oldsign")).check().run()
    next(c for c in at.checkbox if "_chk_" in str(c.key)).check().run()


def _book(at, prefix):
    _fill_invoice(at)
    _apply_cue(at, prefix)
    pay = next(d.key for d in at.date_input if str(d.key).startswith(prefix) and str(d.key).endswith("_od_pay"))   # 送出過就換新 key
    at.date_input(key=pay).set_value(date(2027, 2, 28)).run()
    assert at.button(key=f"{prefix}_submit").disabled      # 其他都齊了，還沒勾核對清單不能送
    _confirm(at)
    btn = at.button(key=f"{prefix}_submit")
    assert not btn.disabled, btn.help
    btn.click().run()
    _after_rerun(at)
    _ok(at)


def test_save_number_and_download_after_save():
    at = _app("簡易模式", simple_client="客戶甲")
    assert not at.get("download_button")                            # 未存檔不能下載
    at.button(key="simple_save_btn").click().run()
    at.run()
    _ok(at)
    snap = _rec(at)["snap"]
    assert re.fullmatch(r"A\d{4}-001", snap["save_no"])            # 王小明無英文名 → 信箱 a@x.com 的 A
    assert snap["owner"]["email"] == "a@x.com"
    assert at.get("download_button")                                # 存檔後可下載（AppTest 讀不到下載鈕 key，只看有無）
    at.session_state["simple_budget2"] = 300000
    at.run()
    assert not at.get("download_button")                            # 改了沒存又不能下載
    at.button(key="simple_save_btn").click().run()
    at.run()
    assert _rec(at)["snap"]["save_no"] == snap["save_no"]           # 改版本沿用編號
    at.radio(key="simple_save_how").set_value(at.radio(key="simple_save_how").options[1]).run()
    at.button(key="simple_save_btn").click().run()
    at.run()
    assert _rec(at)["snap"]["save_no"].endswith("-002")             # 另存新的一筆給新號


def test_book_is_deal_then_adjust_updates_booking():
    at = _app("簡易模式", ragic_customer=CUSTOMER, simple_client="客戶甲", _fake_sign=True)
    _book(at, "simple_save")
    snap = _rec(at)["snap"]
    assert snap["status"] == "已訂檔" and snap["booking"]["cue_id"] == "1160101"
    assert at.session_state["_fake_booking_calls"][-1][0] == "submit"
    assert at.session_state["_fake_booking_serial"] == "S" + _rec(at)["rid"]   # 新存檔先存拿模擬編號再申請 CUE號
    assert len(at.session_state["_fake_db"]) == 1                              # 先存＋送出後再存＝同一筆
    assert len(at.session_state["_fake_booking_calls"][-1][2]) == 2          # 訂檔CUE表＋客戶回簽檔
    assert at.session_state["_fake_files"][_rec(at)["rid"]]["1015884"][0] == "回簽.pdf"
    assert at.session_state["_fake_booking_calls"][-1][3][0].startswith("【newcue 系統測試】")   # 測試期標記
    assert at.session_state["_fake_test_log"] == [("cue", "1160101"), ("orders", "1160101", ["OD500"])]
    _enable_bonus(at, "simple_")
    at.button(key="simple_save_btn").click().run()
    at.run()
    assert _rec(at)["snap"]["status"] == "已訂檔－有異動未送審"
    at.session_state["_fake_sign"] = False                                   # 營運加贈不用重新回簽：沿用上次的
    at.run()
    _book(at, "simple_save")
    assert at.session_state["_fake_booking_calls"][-1] == ("update", "1160101", ["500"])
    assert _rec(at)["snap"]["status"] == "已訂檔"


def test_book_blocked_without_customer_signback_or_flag():
    at = _app("簡易模式", simple_client="客戶甲")
    btn = at.button(key="simple_save_submit")
    assert btn.disabled and "客戶回簽檔" in btn.help and "客戶編號" in btn.help
    at = _app("簡易模式", ragic_customer=CUSTOMER, simple_client="客戶甲", _fake_sign=True, _fake_booking_on=False)
    at.date_input(key="simple_save_od_pay").set_value(date(2027, 2, 28)).run()
    btn = at.button(key="simple_save_submit")
    assert btn.disabled and "RAGIC_BOOKING_ENABLED" in btn.help


def test_sales_cannot_apply_cue_or_book():
    """10-30：開放業務測試期間，申請 CUE號／送出訂檔限主管與開發者，業務只能存檔。"""
    at = _app("簡易模式", ragic_customer=CUSTOMER, simple_client="客戶甲", _fake_sign=True, _fake_can_book=False)
    at.button(key="simple_save_btn").click().run()
    at.run()
    _ok(at)
    assert _rec(at)["rid"]                                                        # 存檔照常
    assert not _has(at, "simple_save_cue_apply") and not _has(at, "simple_save_submit")   # 業務不顯示訂檔欄位與送出鈕
    assert any("由客服到" in i.value for i in at.info)
    assert "_fake_booking_calls" not in at.session_state                         # 沒有任何 CUE號／訂檔呼叫


def test_test_period_cue_quota():
    """測試期：本月 cue/6 已滿 15 筆 → 申請 CUE號 鈕擋住並說明。"""
    at = _app("簡易模式", ragic_customer=CUSTOMER, simple_client="客戶甲", _fake_test_count=15)
    at.button(key="simple_save_btn").click().run()
    at.run()
    btn = at.button(key="simple_save_cue_apply")
    assert btn.disabled and "15 筆上限" in btn.help
    assert any("15／15" in c.value for c in at.caption)


def test_customer_gate_and_new_cue():
    """宜歆 #7：表單前先選客戶；🆕 開新的 CUE 清空欄位但保留登入。"""
    at = _app("一般CUE", _test_gate=True, _fake_customers=[CUSTOMER])
    _ok(at)
    assert at.radio(key="cust_gate").value is None
    assert not any(x.label == "客戶名稱" for x in at.text_input)                  # 表單還沒出現
    at.radio(key="cust_gate").set_value("Ragic 既有客戶").run()
    at.text_input(key="cust_cust_q").input("客戶甲").run()
    at.button(key="cust_cust_apply").click().run()
    at.run()
    _ok(at)
    assert at.session_state["ragic_customer"]["編號"] == "C01399"
    assert any(x.label == "客戶名稱" and x.value == CUSTOMER["名稱"] for x in at.text_input)   # 帶入並放行
    at.button(key="new_cue_btn").click().run()                                 # 清空會連 _test_gate 一起清 → 立即檢查
    _ok(at)
    at.session_state["_test_gate"] = True
    assert "ragic_customer" not in at.session_state and at.session_state["ragic_user"] == USER   # 清空但仍登入
    assert at.session_state["cue_mode"] == "一般CUE" and at.radio(key="cust_gate").value is None
    at.radio(key="cust_gate").set_value("先做 CUE，客戶之後再帶入").run()
    at.run()
    _ok(at)
    assert any(x.label == "客戶名稱" for x in at.text_input)


def test_health_cue_save_and_book():
    """宜歆 #6：健康視CUE 可存檔（平台寫全民健康視）；12-23 第 4 階段起可送出訂檔。"""
    at = _app("健康視CUE", hc_client="客戶甲", ragic_customer=CUSTOMER)
    _ok(at)
    assert [m.value for m in at.metric][:2] == ["384,000", "$375,000"]                # 預設 15秒 30 萬
    at.button(key="hc_save_btn").click().run()
    at.run()
    _ok(at)
    rec = _rec(at)
    assert rec["mode"] == "健康視CUE" and rec["snap"]["header"]["impressions"] == 384000
    from config import RAGIC_MAP
    row = at.session_state["_fake_db"][rec["rid"]]
    assert row[RAGIC_MAP["platform"]] == "全民健康視"
    assert at.session_state["_fake_last_files"][RAGIC_MAP["file_xls"]][0].endswith("全民健康視(15秒) 30萬-" + row[RAGIC_MAP["sales"]] + ".xlsx")
    at.session_state["_fake_sign"] = True
    _book(at, "hc_save")
    snap = _rec(at)["snap"]
    assert snap["status"] == "已訂檔"
    inc = snap["review"]["params"]["收入"][0]
    assert [(r["平台細項"], r["平台檔數"], r["秒數"], r["實收金額未稅"]) for r in inc] == [("健康視", 384000, 15, 300000)]


def test_health_cue_gift_row_and_manual_impressions():
    """宜歆 11/4 #9／#10：加贈列自填曝光、專案價欄紅字；主列也可自行填入曝光、實收 0。"""
    at = _app("健康視CUE", hc_client="客戶甲", ragic_customer=CUSTOMER, hc_seconds=30, hc_budget=100000)
    _ok(at)
    at.number_input(key="hc_extra_n").set_value(1).run()
    _ok(at)
    assert at.text_input(key="hc_x0_label").value == "贈檔" and at.radio(key="hc_x0_mode").value == "自行填入"
    assert any("第 2 列：請填曝光次數" in i.value for i in at.info)
    at.number_input(key="hc_x0_imp").set_value(80000).run()
    at.text_input(key="hc_x0_label").input("公益贈檔").run()
    _ok(at)
    met = lambda: [m.value for m in at.metric if m.label != "試算曝光"]   # noqa: E731（排除檔次試算）
    assert met()[:3] == ["144,000", "$281,250", "$100,000"]
    at.button(key="hc_save_btn").click().run()
    at.run()
    _ok(at)
    snap = _rec(at)["snap"]
    assert snap["header"]["impressions"] == 144000 and snap["restore"]["hc_x0_label"] == "公益贈檔"
    # #10：主列改自行填入、實收 0，用檔次試算帶入 8 小時 × 3 檔 × 20 天 × 300 面
    at.number_input(key="hc_extra_n").set_value(0).run()
    at.radio(key="hc_imp_mode").set_value("自行填入").run()
    at.number_input(key="hc_budget").set_value(0).run()
    days_key = next(n.key for n in at.number_input if n.key and n.key.startswith("hc_impressions_days_"))
    at.number_input(key=days_key).set_value(20).run()
    at.button(key="hc_impressions_apply").click().run()
    _ok(at)
    assert at.number_input(key="hc_impressions").value == 144000
    assert met()[:4] == ["144,000", "$281,250", "$0", "$0"]


def test_order_panel_inline_customer_and_fields():
    """宜歆 10/21：缺客戶編號等找不到去哪填 → 訂檔區直接搜尋帶入客戶、補客戶類別，播證名稱預設廣告主-產品。"""
    at = _app("簡易模式", _fake_customers=[dict(CUSTOMER, 類別="")], _fake_sign=True)
    btn = at.button(key="simple_save_submit")
    assert btn.disabled and "客戶編號（訂檔區搜尋帶入）" in btn.help
    at.text_input(key="simple_save_od_cust_q").input("客戶甲").run()
    at.button(key="simple_save_od_cust_apply").click().run()
    _after_rerun(at, inv_w_disc_any=None)
    _ok(at)
    assert at.session_state["ragic_customer"]["編號"] == "C01399"
    assert at.session_state["simple_client"] == "客戶甲股份有限公司"            # 上方空白的客戶名稱回填
    btn = at.button(key="simple_save_submit")
    assert "客戶類別（請到 Ragic 客戶主檔補" in btn.help and "客戶編號" not in btn.help   # 連動欄：去主檔補
    at.session_state["ragic_customer"] = dict(CUSTOMER, 類別="廣代")                   # 主檔補好後重新帶入
    at.run()
    assert "素材後補" in at.text_input(key="simple_save_od_need").value                # 沒放素材 → 預設寫素材後補
    btn = at.button(key="simple_save_submit")
    assert btn.disabled and "CUE號（先申請" in btn.help                     # 兩段式：先申請 CUE號
    _apply_cue(at, "simple_save")                                              # 存檔 → 申請（AppTest 重跑會清欄位，故先做）
    assert at.session_state["_fake_booking_calls"][0] == ("apply", "S" + _rec(at)["rid"])   # 帶存檔模擬編號
    at.text_area(key="simple_save_od_mat_names").input("B篇.30秒").run()             # 只有篇名、素材後補
    _ok(at)
    at.text_input(key="simple_save_od_need").input("10/21 提供CUE+回簽").run()
    btn = at.button(key="simple_save_submit")
    assert btn.disabled and "發票開立日（發票欄位）" in btn.help and "現折開立方式" in btn.help
    _fill_invoice(at)
    at.text_input(key="simple_save_od_need").input("10/21 提供CUE+回簽").run()
    _confirm(at)
    btn = at.button(key="simple_save_submit")
    assert not btn.disabled, btn.help                                          # 收款日期取付款兌現日 115.12.31
    btn.click().run()
    _after_rerun(at)
    _ok(at)
    import cue_store as cs
    p = cs.from_jsonable(_rec(at)["snap"]["review"]["params"])
    assert p["客戶類別"] == "廣代" and p["客服"] == ["陳客服"]
    # 只有篇名的素材 Ragic 會丟（10-22 實測 852）→ 併進需求說明，不建素材列
    assert p["需求說明"] == "10/21 提供CUE+回簽（素材後補：B篇.30秒）" and p["素材"] == []
    assert p["現折"] == "0.05" and p["文案"] == ["無"]


def test_ops_bonus_mark_and_rebook():
    at = _app("專案CUE", ragic_customer=CUSTOMER, fp_client="客戶甲", _fake_sign=True)
    _book(at, "fp_save")
    no = _rec(at)["snap"]["save_no"]
    # 營運主管開啟業務的存檔 → 加贈 → 存檔：標記營運加贈，編號、存檔人不變
    at.session_state["ragic_user"] = BOSS
    at.session_state["is_supervisor"] = True
    at.session_state["cue_mode"] = "CUE 管理"
    at.run()
    at.button(key="adm_open").click().run()
    _after_rerun(at)
    _enable_bonus(at, "fp_")
    at.button(key="fp_save_btn").click().run()
    _after_rerun(at)
    snap = _rec(at)["snap"]
    assert snap["ops"]["by"] == BOSS["name"] and snap["save_no"] == no and snap["owner"]["email"] == "a@x.com"
    assert snap["history"][-1]["changes"][0] == "【營運加贈】"
    # 送出更新就完成，沒有審核步驟
    _book(at, "fp_save")
    snap = _rec(at)["snap"]
    assert snap["status"] == "已訂檔" and "audit" not in snap
    assert not _has(at, "fp_save_au_ok")


def test_manage_and_stats_views():
    at = _app("簡易模式", simple_client="客戶甲", ragic_customer=CUSTOMER, _fake_sign=True)
    at.button(key="simple_save_btn").click().run()
    at.run()
    _book(at, "simple_save")
    at.session_state["cue_mode"] = "專案CUE"
    at.run()
    at.button(key="fp_save_btn").click().run()
    at.run()
    # 業務：CUE 管理只看自己的；送出訂檔可直接從清單送
    at.session_state["cue_mode"] = "CUE 管理"
    at.run()
    _ok(at)
    df = at.dataframe[0].value
    assert len(df) == 2 and any(str(x).startswith("★") for x in df["編號"])
    # 統計
    at.session_state["cue_mode"] = "統計"
    at.run()
    _ok(at)
    m = {x.label: x.value for x in at.metric}
    assert m["出 CUE 張數"] == "2" and m["成交張數"] == "1" and m["成交率"] == "50%"
    # 主管：看得到全部，沒有待審；已訂檔的可載入附件
    at.session_state["ragic_user"] = BOSS
    at.session_state["is_supervisor"] = True
    at.session_state["cue_mode"] = "CUE 管理"
    at.run()
    _ok(at)
    assert at.selectbox(key="adm_status").value == "全部" and len(at.dataframe[0].value) == 2
    assert "待審" not in at.selectbox(key="adm_status").options and "審核" not in at.dataframe[0].value
    at.selectbox(key="adm_status").select("成交").run()
    assert _has(at, "adm_file_load") and not _has(at, "adm_au_ok")
    _ok(at)
    # 其他業務看不到
    at.session_state["is_supervisor"] = False
    at.session_state["ragic_user"] = {"email": "b@x.com", "name": "B 業務 Bob", "groups": []}
    at.session_state["cue_mode"] = "CUE 管理"
    at.run()
    assert not at.dataframe


def test_manage_submit_saved_record():
    at = _app("專案CUE", ragic_customer=CUSTOMER, fp_client="客戶甲")
    at.button(key="fp_save_btn").click().run()
    at.run()
    at.session_state["cue_mode"] = "CUE 管理"
    at.session_state["_fake_sign"] = True
    at.run()
    kp = next(d.key for d in at.date_input if str(d.key).endswith("_od_pay")).removesuffix("_od_pay")
    assert kp.startswith("adm_r")          # 每份 CUE 用自己的欄位，切換時不會沿用上一份填的
    at.date_input(key=f"{kp}_od_pay").set_value(date(2027, 2, 28)).run()
    assert at.button(key="adm_submit").disabled                              # 尚未申請 CUE號
    inv = next(r.key for r in at.radio if str(r.key).startswith("adminv") and r.key.endswith("_w_disc")).removesuffix("_w_disc")
    _fill_invoice(at, inv)
    at.button(key=f"{kp}_cue_apply").click().run()
    _after_rerun(at, **{f"{kp}{k}": v for k, v in dict(_od_company="", _od_cat="商品", _od_pay=None,
                 _od_cs=[], _od_cert="", _od_need="", _od_rebate="0", _od_mat="",
                 _od_cw=["無"], _od_mat_names="", _od_preview=False, _cue_exist="").items()})
    at.date_input(key=f"{kp}_od_pay").set_value(date(2027, 2, 28)).run()
    _confirm(at)
    chk = {c.key: True for c in at.checkbox if "_chk_" in str(c.key)}
    btn = at.button(key="adm_submit")
    assert not btn.disabled, btn.help
    btn.click().run()
    _after_rerun(at, **{f"{kp}{k}": v for k, v in dict(_od_company="", _od_cat="商品", _od_pay=None, _od_ccat="",
                 _od_cs=[], _od_cert="", _od_need="", _od_rebate="0", _od_mat="",
                 _od_cw=["無"], _od_mat_names="", _od_preview=False).items()}, **chk)
    _ok(at)
    rid = next(iter(at.session_state["_fake_db"]))
    import cue_store as cs
    snap = cs.parse_snapshot(at.session_state["_fake_db"][rid]["1015319"])
    assert snap["status"] == "已訂檔" and snap["booking"]["cue_id"] == "1160101"


def test_general_cue_region_periods_save_and_reopen():
    """各區不同走期（spec：各區不同走期.md）：桃竹苗只走 1/1～1/15，存檔快照 1/16 起為 0，重開可還原。"""
    at = _app("一般CUE", rad_nat=False, rad_reg=["北區", "桃竹苗"], rad_use_region_period=True,
              temp_start_date=date(2026, 1, 1), temp_end_date=date(2026, 1, 31),   # 12-23 起預設改今天＋7 天，這裡固定 1 月
              rad_period_s_桃竹苗=date(2026, 1, 1), rad_period_e_桃竹苗=date(2026, 1, 15))
    _ok(at)
    at.button(key="gen_save_btn").click().run()
    _ok(at)
    rows = _rec(at)["snap"]["waves"][0]["rows"]
    tao = [r for r in rows if r["region"] == "桃竹苗"]
    north = [r for r in rows if r["region"] == "北區"]
    assert tao and north
    assert all(sum(r["schedule"][15:]) == 0 and sum(r["schedule"]) == r["spots"] for r in tao)
    assert all(r["schedule"][-1] > 0 for r in north)
    at.session_state["rad_use_region_period"] = False
    at.run()
    at.button(key="mycue_open").click().run()
    _ok(at)
    assert at.session_state["rad_use_region_period"] is True
    assert at.session_state["rad_period_e_桃竹苗"] == date(2026, 1, 15)


def test_general_cue_region_amounts_sync_pct():
    """宜歆 8-2：自訂區域比例可填金額，% 自動換算（預算 20 萬：北區 15 萬＝75%、桃竹苗 5 萬＝25%）；改填 % 時金額跟著變。"""
    at = _app("一般CUE", rad_nat=False, rad_reg=["北區", "桃竹苗"], rad_use_region_share=True)
    _ok(at)
    next(n for n in at.number_input if n.label.startswith("總預算")).set_value(200000.0).run()
    at.text_input(key="rad_region_amt_北區").input("15萬").run()
    at.text_input(key="rad_region_amt_桃竹苗").input("50,000").run()
    _ok(at)
    assert at.text_input(key="rad_region_北區").value == "75.0"
    assert at.text_input(key="rad_region_桃竹苗").value == "25.0"
    assert not at.warning or not any("合計" in w.value for w in at.warning)
    at.text_input(key="rad_region_北區").input("60").run()
    at.text_input(key="rad_region_桃竹苗").input("40").run()
    _ok(at)
    assert at.text_input(key="rad_region_amt_北區").value == "120,000"
    assert at.text_input(key="rad_region_amt_桃竹苗").value == "80,000"



def test_region_amount_auto_fills_rest():
    """填一區金額 → 其他區自動補剩下的；最後填的保留，最早填的吸收差額。"""
    at = _app("一般CUE", rad_nat=False, rad_reg=["北區", "桃竹苗", "中區"], rad_use_region_share=True)
    next(n for n in at.number_input if n.label.startswith("總預算")).set_value(1000000.0).run()
    at.text_input(key="rad_region_amt_北區").input("70萬").run()
    _ok(at)
    assert at.text_input(key="rad_region_amt_桃竹苗").value == "150,000"
    assert at.text_input(key="rad_region_amt_中區").value == "150,000"
    at.text_input(key="rad_region_amt_桃竹苗").input("200000").run()
    assert at.text_input(key="rad_region_amt_中區").value == "100,000"
    at.text_input(key="rad_region_amt_中區").input("50000").run()          # 北區（最早填）吸收差額
    assert at.text_input(key="rad_region_amt_北區").value == "750,000"
    assert at.text_input(key="rad_region_北區").value == "75.0"
    at.text_input(key="rad_region_桃竹苗").input("10").run()               # % 也照同規則
    assert at.text_input(key="rad_region_北區").value == "85.0"


# 各平台不同走期（小花 1124-4：12/1–14 走新鮮視、12/15–28 走萬家福，同一張 CUE）
# 放在本檔：測試外殼會替換 ragic_booking 函式，獨立成檔會依檔名排在 test_test_log 前面而干擾它
def test_新鮮視前半月_萬家福後半月():
    at = AppTest.from_file(HARNESS, default_timeout=600)
    at.session_state["ragic_user"] = {"email": "a@x.com", "name": "王小明", "groups": []}
    at.session_state["cue_mode"] = "一般CUE"
    at.session_state["一般CUE_gate"] = "先做 CUE，客戶之後再帶入"
    at.session_state["temp_budget"] = 250000
    at.session_state["temp_start_date"] = date(2026, 12, 1)
    at.session_state["temp_end_date"] = date(2026, 12, 28)
    at.run()
    if any("設定檔載入失敗" in e.value for e in at.error):
        pytest.skip("讀不到 Google 試算表設定檔")

    def cb(label):
        return next(c for c in at.checkbox if c.label == label)

    cb("全家廣播").uncheck(); at.run()
    cb("新鮮視").check(); at.run()
    cb("萬家福．樂家康").check(); at.run()
    cb("啟用各平台走期").check(); at.run()
    at.date_input(key="plat_period_e_新鮮視").set_value(date(2026, 12, 14)); at.run()
    at.date_input(key="plat_period_s_家樂福").set_value(date(2026, 12, 15)); at.run()
    at.button(key="gen_save_btn").click().run()
    assert not at.exception
    rows = at.session_state["cue_record"]["snap"]["waves"][0]["rows"]
    assert len(rows) >= 3
    for r in rows:
        nz = [i for i, v in enumerate(r["schedule"]) if v]
        if "全省" in str(r.get("region")):        # 萬家福量販／樂家康超市
            assert nz[0] == 14 and nz[-1] == 27
        else:                                       # 新鮮視
            assert nz[0] == 0 and nz[-1] == 13


# 贈檔權限申請（第二階段 2-5）＋ Email 通知（主管 11/27）：沒設寄信帳號時提示業務自行通知
def test_業務加贈申請_主管核准():
    at = AppTest.from_file(HARNESS, default_timeout=600)
    at.session_state["ragic_user"] = {"email": "a@x.com", "name": "王小明", "groups": []}
    at.session_state["cue_mode"] = "一般CUE"
    at.session_state["一般CUE_gate"] = "先做 CUE，客戶之後再帶入"
    at.run()
    if any("設定檔載入失敗" in e.value for e in at.error):
        pytest.skip("讀不到 Google 試算表設定檔")
    next(n for n in at.number_input if n.key == "bonus_rebate_pct").set_value(5).run()
    at.text_input(key="gift_reason").input("年底掃單").run()
    at.button(key="gen_save_btn").click().run()
    assert not at.exception
    g = at.session_state["cue_record"]["snap"]["gift"]
    assert g["status"] == "待核准" and g["reason"] == "年底掃單"
    assert any("加贈回饋 5% 待主管核准" in c.value for c in at.caption)
    msg = next(s.value for s in at.success if "已存檔" in s.value)
    assert "尚未設定寄信帳號" in msg and "請自行通知主管" in msg and "not defined" not in msg
    at.session_state["is_supervisor"] = True
    at.run()
    at.button(key="gen_save_gift_ok").click().run()
    assert at.session_state["cue_record"]["snap"]["gift"]["status"] == "核准"


def test_mode_nav_two_tiers_and_sidebar():
    """12-15 版面：三大類＋做 CUE 第二排；CUE 管理／統計在側欄。"""
    at = _app("簡易模式")
    _ok(at)
    assert at.radio(key="nav_group").value == "📝 做 CUE" and at.radio(key="nav_make").value == "組合快排"
    at.radio(key="nav_make").set_value("年約季約").run()
    _ok(at)
    assert at.session_state["cue_mode"] == "年約季約細CUE"
    at.radio(key="nav_group").set_value("🧮 預估核算").run()
    _ok(at)
    assert at.session_state["cue_mode"] == "預估核算" and not [r for r in at.radio if r.key == "nav_make"]
    at.radio(key="nav_group").set_value("📝 做 CUE").run()
    assert at.session_state["cue_mode"] == "年約季約細CUE"          # 記住上次的 CUE 類型
    at.button(key="nav_admin_stats").click().run()
    _ok(at)
    assert at.session_state["cue_mode"] == "統計" and at.radio(key="nav_group").value is None
    at.radio(key="nav_group").set_value("🤝 代理商CUE").run()
    _ok(at)
    assert at.session_state["cue_mode"] == "代理商CUE"


def test_新鮮視自填83秒():
    """12-15：新鮮視秒數可自填（83 秒），CUE 存 83 秒、畫面提示以 85 秒計價。"""
    at = AppTest.from_file(HARNESS, default_timeout=600)
    at.session_state["ragic_user"] = {"email": "a@x.com", "name": "王小明", "groups": []}
    at.session_state["cue_mode"] = "一般CUE"
    at.session_state["一般CUE_gate"] = "先做 CUE，客戶之後再帶入"
    at.session_state["temp_budget"] = 250000
    at.run()
    if any("設定檔載入失敗" in e.value for e in at.error):
        pytest.skip("讀不到 Google 試算表設定檔")
    next(c for c in at.checkbox if c.label == "全家廣播").uncheck(); at.run()
    next(c for c in at.checkbox if c.label == "新鮮視").check(); at.run()
    at.number_input(key="fv_sec_custom").set_value(83).run()   # 自訂秒數框：填 83 按 Enter
    _ok(at)
    assert 83 in at.session_state["fv_sec"] and at.session_state["fv_sec_custom"] == 0
    at.multiselect(key="fv_sec").set_value(["83"]).run()        # 下拉打字新增的值是字串，也要能用
    _ok(at)
    assert at.session_state["fv_sec"] == [83]
    assert any("83秒 → 以 85 秒計價" in c.value for c in at.caption)
    at.button(key="gen_save_btn").click().run()
    _ok(at)
    rows = at.session_state["cue_record"]["snap"]["waves"][0]["rows"]
    secs = {r.get("seconds") for r in rows if r.get("seconds")}
    assert secs == {83}, rows[:1]


def test_一般CUE加健康視同一張():
    """12-15：全家廣播＋全民健康視同一張 CUE；健康視列存檔 spots 0、實收＝預算×%；重開可還原。"""
    at = _app("一般CUE")
    at.checkbox(key="cb_hv").check().run()
    _ok(at)
    assert at.number_input(key="rad_share").value + at.number_input(key="hv_share").value == 100
    assert any("曝光" in c.value and "次" in c.value for c in at.caption)
    at.button(key="gen_save_btn").click().run()
    _ok(at)
    snap = _rec(at)["snap"]
    rows = snap["waves"][0]["rows"]
    hv = [r for r in rows if r["platform"] == "全民健康視"]
    assert len(hv) == 1 and hv[0]["spots"] == 0 and hv[0]["net"] > 0
    assert sum(r["net"] for r in rows) == int(snap["header"]["final"])
    assert snap["restore"]["cb_hv"] is True
    at.session_state["cb_hv"] = False
    at.run()
    at.button(key="mycue_open").click().run()
    _ok(at)
    assert at.session_state["cb_hv"] is True


def test_同客戶換廣告名稱與複製建新產品():
    """12-16：帶入客戶後可選同客戶其他廣告名稱、只用在這張 CUE 的新名稱，或複製客戶資料建新產品。"""
    import ragic_ui
    sib = dict(CUSTOMER, rid="10", 編號="C01400", 產品="產品丙")
    other = dict(CUSTOMER, rid="11", 編號="C09999", 名稱="別家", 統編="87654322", 產品="別家產品")
    at = _app("簡易模式", _fake_customers=[CUSTOMER, sib, other], ragic_customer=CUSTOMER, simple_product="產品乙")
    _ok(at)
    pick = at.selectbox(key="cust_ad_pick")
    assert pick.options == ["產品乙", "產品丙", ragic_ui.ad_names.NEW_OPTION]   # 別家不列
    pick.set_value("產品丙").run()
    at.run()
    _ok(at)
    assert at.session_state["ragic_customer"]["編號"] == "C01400" and at.session_state["simple_product"] == "產品丙"
    # 新名稱只用在這張 CUE：客戶編號不變
    at.selectbox(key="cust_ad_pick").set_value(ragic_ui.ad_names.NEW_OPTION).run()
    at.text_input(key="cust_ad_new").input("春節檔").run()
    at.button(key="cust_ad_use").click().run()
    at.run()
    _ok(at)
    assert at.session_state["simple_product"] == "春節檔" and at.session_state["ragic_customer"]["編號"] == "C01400"
    # 複製客戶建新產品：右邊新增客戶表單預填
    at.session_state["_fake_cust_raw"] = {"客戶名稱": "客戶甲股份有限公司", "統一編號": "12345675", "客戶類別": "直客",
                                         "承辦人": "林窗口", "專線/分機": "02-1234", "工商登記公示資料": "h@登記.pdf"}
    at.text_input(key="cust_ad_new").input("尾牙檔").run()
    at.button(key="cust_ad_copy").click().run()
    at.run()
    _ok(at)
    assert at.text_input(key="newcust_product").value == "尾牙檔"
    assert at.text_input(key="newcust_name").value == "客戶甲股份有限公司"
    assert at.text_input(key="newcust_contact").value == "林窗口"
    assert at.checkbox(key="newcust_reuse_biz").value is True
    at.button(key="newcust_pf_clear").click().run()
    at.run()
    _ok(at)
    assert "_newcust_prefill" not in at.session_state


def test_帶入客戶時直接填新廣告名稱():
    at = _app("簡易模式", _test_gate=True, _fake_customers=[CUSTOMER])
    at.radio(key="cust_gate").set_value("Ragic 既有客戶").run()
    at.text_input(key="cust_cust_q").input("客戶甲").run()
    at.text_input(key="cust_cust_newad").input("春節檔").run()
    at.button(key="cust_cust_apply").click().run()
    at.run()
    _ok(at)
    assert at.session_state["ragic_customer"]["編號"] == "C01399" and at.session_state["simple_product"] == "春節檔"


def test_交換專案CUE獨立一類():
    """12-16：交換合約改成 CUE 類型「交換專案CUE」；一般CUE／組合快排不再有元朗、交換勾選。"""
    at = _app("一般CUE")
    _ok(at)
    assert "交換專案CUE" in at.radio(key="nav_make").options
    assert not any(c.label == "是否為交換合約" for c in at.checkbox)
    assert not any("元朗" in r.options for r in at.radio)
    at.radio(key="nav_make").set_value("交換專案CUE").run()
    _ok(at)
    assert at.session_state["cue_mode"] == "交換專案CUE"
    assert at.radio(key="barter_format").value == "元朗" and at.session_state["is_barter_contract"] is True
    at.button(key="gen_save_btn").click().run()
    _ok(at)
    snap = _rec(at)["snap"]
    assert snap["mode"] == "一般CUE" and snap["header"]["barter"] is True and snap["header"]["format"] == "元朗"
    at.radio(key="nav_make").set_value("一般CUE").run()
    _ok(at)
    assert at.session_state["is_barter_contract"] is False
    at.button(key="mycue_open").click().run()
    at.run()
    _ok(at)
    assert at.session_state["cue_mode"] == "交換專案CUE" and at.radio(key="barter_format").value == "元朗"
    at.radio(key="nav_make").set_value("組合快排").run()
    _ok(at)
    assert "元朗" not in at.radio(key="simple_format").options


def test_交換專案CUE只交換健康視():
    """12-16：交換專案CUE 選「只有全民健康視」直接用健康視版面排，存檔重開回交換專案CUE。"""
    at = _app("交換專案CUE", hc_client="客戶甲", ragic_customer=CUSTOMER)
    at.radio(key="barter_kind").set_value("只有全民健康視").run()
    _ok(at)
    assert at.session_state["cue_mode"] == "交換專案CUE"
    assert at.radio(key="hc_format").options[0] == "元朗" and at.radio(key="hc_format").value == "元朗"
    at.button(key="hc_save_btn").click().run()
    _ok(at)
    rec = _rec(at)
    assert rec["mode"] == "健康視CUE" and rec["snap"]["header"]["barter"] is True
    at.radio(key="barter_kind").set_value("門市平台（可加健康視）").run()
    at.radio(key="nav_make").set_value("一般CUE").run()
    at.button(key="mycue_open").click().run()
    at.run()
    _ok(at)
    assert at.session_state["cue_mode"] == "交換專案CUE" and at.radio(key="barter_kind").value == "只有全民健康視"


def test_記住登入_網址帶記號重開免登入():
    """12-16：登入後網址加 ?t=，新的連線（重新整理／app 重啟）帶同網址自動登入；登出拿掉。只有宜歆的帳號。"""
    assert not _app("簡易模式").query_params.get("t")                      # 其他人不記住
    yi = {"email": "yi@x.com", "name": "蔡宜歆", "groups": []}
    at = _app("簡易模式", ragic_user=yi)
    tok = at.query_params.get("t")
    tok = tok[0] if isinstance(tok, list) else tok
    assert tok
    at2 = AppTest.from_file(HARNESS, default_timeout=600)
    at2.query_params["t"] = tok
    at2.run()
    assert not at2.exception
    assert at2.session_state["ragic_user"]["email"] == yi["email"]
    at2.button(key="ragic_logout").click().run()
    assert "ragic_user" not in at2.session_state and not at2.query_params.get("t")
    at3 = AppTest.from_file(HARNESS, default_timeout=600)
    at3.query_params["t"] = tok[:-2] + "xx"
    at3.run()
    assert "ragic_user" not in at3.session_state


# 跨月放同一頁（spec：docs/specs/跨月同一頁.md；Jonathan 12-17）
def test_跨月放同一頁_勾選後Excel只有一個分頁():
    import io
    from openpyxl import load_workbook
    at = AppTest.from_file(HARNESS, default_timeout=600)
    at.session_state["ragic_user"] = {"email": "a@x.com", "name": "王小明", "groups": []}
    at.session_state["cue_mode"] = "一般CUE"
    at.session_state["一般CUE_gate"] = "先做 CUE，客戶之後再帶入"
    at.session_state["temp_budget"] = 200000
    at.session_state["temp_start_date"] = date(2027, 3, 15)
    at.session_state["temp_end_date"] = date(2027, 5, 13)
    at.run()
    if any("設定檔載入失敗" in e.value for e in at.error):
        pytest.skip("讀不到 Google 試算表設定檔")
    at.checkbox(key="one_sheet_months").check().run()
    _ok(at)
    at.button(key="gen_save_btn").click().run()
    _ok(at)
    assert _rec(at)["snap"]["restore"]["one_sheet_months"] is True
    files = at.session_state["gen_save_dl_files"]
    xlsx = next(v for v in (files.values() if isinstance(files, dict) else files)
                if isinstance(v, (tuple, list)) and len(v) >= 2 and str(v[0]).endswith(".xlsx"))[1]
    wb = load_workbook(io.BytesIO(xlsx))
    assert wb.sheetnames == ["3-5月"]


# 分段執行多波：各波專案價照該波檔次分（原本每波都印整檔實收，虹牌六波 12-17），全部波段放同一個 Excel
def test_分段執行各波實收分開且放同一個檔案():
    import io
    from openpyxl import load_workbook
    at = AppTest.from_file(HARNESS, default_timeout=600)
    at.session_state["ragic_user"] = {"email": "a@x.com", "name": "王小明", "groups": []}
    at.session_state["cue_mode"] = "一般CUE"
    at.session_state["一般CUE_gate"] = "先做 CUE，客戶之後再帶入"
    at.session_state["temp_budget"] = 300000
    at.session_state["temp_start_date"] = date(2027, 3, 1)
    at.session_state["temp_end_date"] = date(2027, 3, 31)
    at.session_state["use_date_segments"] = True
    at.session_state["date_segments"] = [(date(2027, 3, 1), date(2027, 3, 7)), (date(2027, 3, 15), date(2027, 3, 21)),
                                         (date(2027, 3, 25), date(2027, 3, 31))]
    at.run()
    if any("設定檔載入失敗" in e.value for e in at.error):
        pytest.skip("讀不到 Google 試算表設定檔")
    _ok(at)
    labels = [e.label for e in at.expander if e.label.startswith("波段 ")]
    assert len(labels) == 3
    amts = [int(l.split("$")[1].rstrip("）").replace(",", "")) for l in labels]
    assert sum(amts) == 300000 and all(a < 300000 for a in amts)
    at.button(key="gen_save_btn").click().run()
    _ok(at)
    files = at.session_state["gen_save_dl_files"]
    xlsx = next(v for v in (files.values() if isinstance(files, dict) else files)
                if isinstance(v, (tuple, list)) and len(v) >= 2 and str(v[0]).endswith(".xlsx"))[1]
    assert load_workbook(io.BytesIO(xlsx)).sheetnames == ["波段1", "波段2", "波段3"]


def test_帶入客戶後切換CUE類型_客戶欄位跟著帶():
    """12-17 業務回報：在組合快排帶入 Ragic 客戶後切到一般CUE，上方顯示該客戶，下方客戶名稱卻是預設萬國通路、統編空白。"""
    at = _app("簡易模式", _test_gate=True, _fake_customers=[CUSTOMER])
    at.radio(key="cust_gate").set_value("Ragic 既有客戶").run()
    at.text_input(key="cust_cust_q").input("客戶甲").run()
    at.button(key="cust_cust_apply").click().run()
    at.run()
    at.radio(key="nav_make").set_value("一般CUE").run()
    at.run()
    _ok(at)
    vals = {t.label: t.value for t in at.text_input if t.label in ("客戶名稱", "統一編號", "產品名稱")}
    assert vals == {"客戶名稱": "客戶甲股份有限公司", "統一編號": "12345675", "產品名稱": "產品乙"}
    at.radio(key="nav_make").set_value("組合快排").run()
    at.run()
    _ok(at)
    assert at.session_state["simple_client"] == "客戶甲股份有限公司"


# 12-22：平台預算 % ｜ 金額擇一填；填金額照金額比例，% 自動換算
def test_平台預算可填金額():
    at = _app("一般CUE", temp_budget=300000)
    at.checkbox(key="cb_fv").check().run()
    _ok(at)
    at.text_input(key="rad_amt").input("70000").run()
    at.text_input(key="fv_amt").input("23萬").run()
    _ok(at)
    assert at.session_state["plat_share_src"] == "amt"
    assert at.number_input(key="rad_share").value == 23 and at.number_input(key="fv_share").value == 77
    assert not [w.value for w in at.warning if "合計" in w.value]
    at.number_input(key="rad_share").set_value(50).run()     # 改 % → 回到 % 模式，金額跟著換算
    _ok(at)
    assert at.session_state["plat_share_src"] == "pct"
    assert at.text_input(key="rad_amt").value == "150,000"


# 12-22：三個平台裡健康視晚走：各平台走期列出健康視，CUE 上執行日只畫在健康視走期內
def test_健康視可以晚走():
    at = _app("一般CUE", temp_budget=200000, temp_start_date=date(2027, 3, 1), temp_end_date=date(2027, 3, 31))
    at.checkbox(key="cb_fv").check().run()
    at.checkbox(key="cb_hv").check().run()
    at.checkbox(key="plat_period_on").check().run()
    _ok(at)
    at.date_input(key="plat_period_s_全民健康視").set_value(date(2027, 3, 16)).run()
    _ok(at)
    at.button(key="gen_save_btn").click().run()
    _ok(at)
    files = at.session_state["gen_save_dl_files"]
    xlsx = next(v for v in (files.values() if isinstance(files, dict) else files)
                if isinstance(v, (tuple, list)) and len(v) >= 2 and str(v[0]).endswith(".xlsx"))[1]
    ws = load_workbook(io.BytesIO(xlsx)).active
    cell = next(c for row in ws.iter_rows() for c in row if isinstance(c.value, str) and c.value.startswith("執行週"))
    rng = next(m for m in ws.merged_cells.ranges if m.min_row == cell.row and m.min_col == cell.column)
    days = {}
    for row in ws.iter_rows(max_row=cell.row):   # 日期表頭在最上面，取第一次出現的
        for c in row:
            d = getattr(c.value, "day", None)   # 東吳表頭是日期，聲活／鉑霖是數字
            d = d if d is not None else (c.value if isinstance(c.value, int) and 1 <= c.value <= 31 else None)
            if d is not None:
                days.setdefault(d, c.column)
    assert rng.min_col == days[16] and rng.max_col == days[31]
    assert _rec(at)["snap"]["restore"].get("cb_hv") is True


# 萬家福手推車（與創立配合）：收費列每家填專案價、另加在總預算上（12-23）；萬家福滿 75 萬可勾送 600 台
def test_萬家福手推車搭贈與滿額贈送():
    at = _app("一般CUE", temp_budget=1000000, temp_start_date=date(2027, 3, 1), temp_end_date=date(2027, 3, 31))
    at.checkbox(key="cb_cf").check().run()
    at.text_input(key="rad_amt").input("250000").run()
    at.text_input(key="cf_amt").input("75萬").run()
    at.checkbox(key="cb_cart").check().run()
    _ok(at)
    at.text_input(key="cart_store_0").input("台中店").run()
    at.checkbox(key="cart_gift").check().run()
    _ok(at)
    at.button(key="gen_save_btn").click().run()
    _ok(at)
    files = at.session_state["gen_save_dl_files"]
    xlsx = next(v for v in (files.values() if isinstance(files, dict) else files)
                if isinstance(v, (tuple, list)) and len(v) >= 2 and str(v[0]).endswith(".xlsx"))[1]
    ws = load_workbook(io.BytesIO(xlsx)).active
    vals = [c.value for row in ws.iter_rows() for c in row if c.value is not None]
    assert vals.count("100台手推車") == 1 and "台中店" in vals
    assert "600台手推車" in vals and "XX店（共6家）" in vals   # 12-23：贈送店名都空白 → 合併一列
    assert "搭贈" not in vals and vals.count("贈送") == 1   # 12-23：手推車沒有一般搭贈，收費列寫金額
    assert vals.count(60000) == 2                           # 12-23：100 台定價＝實收＝60,000
    assert 360000 in vals
    assert any(isinstance(v, str) and "從上掛日開始起算共兩個月" in v for v in vals)
    assert any(isinstance(v, str) and "600台共製作一次" in v and "每月200台" in v for v in vals)
    assert not any(isinstance(v, str) and (v.startswith("0秒") or "、0秒" in v or " 0秒" in v) for v in vals)   # 手推車不算秒數
    assert 1060000 in vals                                  # 手推車金額另外加在總預算上
    from ragic_booking import order_from_cue as oc
    o = oc.build_orders(_rec(at)["snap"])[0]                 # 訂檔：金額合計跟 CUE 一致、手推車一列
    assert sum(int(r["實收金額未稅"]) for r in o.收入明細) == 1060000
    assert [int(r["實收金額未稅"]) for r in o.收入明細 if r["平台細項"] == "家樂福手推車"] == [60000] and "其他" in o.平台


# 12-23：贈送 600 台分兩家有店名 → 每日格子跨列合併（只製作一次）；跨月時整筆價值放第一個月
def test_萬家福手推車贈送分店跨月():
    at = _app("一般CUE", temp_budget=1000000, temp_start_date=date(2027, 3, 1), temp_end_date=date(2027, 4, 30))
    at.checkbox(key="cb_cf").check().run()
    at.text_input(key="rad_amt").input("250000").run()
    at.text_input(key="cf_amt").input("75萬").run()
    at.checkbox(key="cb_cart").check().run()
    at.number_input(key="cart_n").set_value(0).run()
    at.checkbox(key="cart_gift").check().run()
    at.number_input(key="cart_gift_n").set_value(2).run()
    at.radio(key="cart_gift_months").set_value(2).run()
    assert at.session_state["cart_gift_qty_0"] == 300 and at.session_state["cart_gift_qty_1"] == 300
    at.text_input(key="cart_gift_store_0").input("台中店").run()
    at.text_input(key="cart_gift_store_1").input("板橋店").run()
    _ok(at)
    at.button(key="gen_save_btn").click().run()
    _ok(at)
    files = at.session_state["gen_save_dl_files"]
    xlsx = next(v for v in (files.values() if isinstance(files, dict) else files)
                if isinstance(v, (tuple, list)) and len(v) >= 2 and str(v[0]).endswith(".xlsx"))[1]
    wb = load_workbook(io.BytesIO(xlsx))
    ws1, ws2 = wb.worksheets[0], wb.worksheets[1]
    cells = {c.value: c for row in ws1.iter_rows() for c in row if c.value is not None}
    assert "台中店" in cells and "板橋店" in cells and 180000 in cells
    r0, r1 = cells["台中店"].row, cells["板橋店"].row
    txt = next(c for row in ws1.iter_rows() for c in row if isinstance(c.value, str) and "共製作一次" in c.value)
    rng = next(m for m in ws1.merged_cells.ranges if m.min_row == txt.row and m.min_col == txt.column)
    assert rng.min_row == r0 and rng.max_row == r1
    assert not any(isinstance(c.value, str) and "手推車" in c.value for row in ws2.iter_rows() for c in row)


# 12-22：跨月可選依走期起日每滿一個月分段（1/25～3/14 → 1/25～2/24、2/25～3/14）
def test_依起日滿月分段():
    at = _app("一般CUE", temp_budget=200000, temp_start_date=date(2027, 1, 25), temp_end_date=date(2027, 3, 14))
    at.checkbox(key="roll_months").check().run()
    _ok(at)
    at.button(key="gen_save_btn").click().run()
    _ok(at)
    assert _rec(at)["snap"]["restore"]["roll_months"] is True
    files = at.session_state["gen_save_dl_files"]
    xlsx = next(v for v in (files.values() if isinstance(files, dict) else files)
                if isinstance(v, (tuple, list)) and len(v) >= 2 and str(v[0]).endswith(".xlsx"))[1]
    assert load_workbook(io.BytesIO(xlsx)).sheetnames == ["1.25-2.24", "2.25-3.14"]


# 12-23：一般CUE 可選 2008／凱絡版面，報價照一般CUE；全家只能全省
def _fmt_radio(at):
    return next(r for r in at.radio if r.label == "選擇格式")


@pytest.mark.parametrize("agency,head", [("2008傳媒", "Client"), ("凱絡", "凱絡媒體服務(股)公司廣播媒體排期表")])
def test_一般CUE套代理商版面(agency, head):
    at = _app("一般CUE", temp_budget=500000, temp_start_date=date(2027, 3, 1), temp_end_date=date(2027, 3, 31))
    _fmt_radio(at).set_value(agency).run()
    _ok(at)
    at.button(key="gen_save_btn").click().run()
    _ok(at)
    files = at.session_state["gen_save_dl_files"]
    xlsx = next(v for v in (files.values() if isinstance(files, dict) else files)
                if isinstance(v, (tuple, list)) and len(v) >= 2 and str(v[0]).endswith(".xlsx"))[1]
    wb = load_workbook(io.BytesIO(xlsx))
    vals = [c.value for ws in wb.worksheets for row in ws.iter_rows() for c in row if c.value is not None]
    assert head in vals
    assert 500000 in vals                                   # 專案價合計照一般CUE 預算
    assert not any(isinstance(v, str) and v.startswith("AC ") for v in vals)   # 不收 AC
    assert _rec(at)["snap"]["meta"]["format"] == agency if "meta" in _rec(at)["snap"] else True


def test_一般CUE代理商版面全家只能全省():
    at = _app("一般CUE", temp_budget=500000, temp_start_date=date(2027, 3, 1), temp_end_date=date(2027, 3, 31))
    _fmt_radio(at).set_value("凱絡").run()
    at.checkbox(key="rad_nat").uncheck().run()
    at.multiselect(key="rad_reg").set_value(["北區"]).run()
    assert any("只能買全省" in e.value for e in at.error)


def test_invoice_saved_and_restored():
    """發票資訊：改了要提醒存檔、存進快照、開別的 CUE 再開回來要還原、開新的 CUE 要清空。"""
    at = _app("簡易模式", ragic_customer=CUSTOMER, simple_client="客戶甲")
    at.button(key="simple_save_btn").click().run()
    at.run()
    assert not any("尚未存檔" in w.value for w in at.warning)
    _fill_invoice(at)
    assert any("尚未存檔" in w.value for w in at.warning)
    at.button(key="simple_save_btn").click().run()
    at.run()
    _ok(at)
    inv = _rec(at)["snap"]["invoice"]
    assert inv["input"]["dates"] == ["2027-02-12"] and inv["remark"] == ""      # 沒打就是空白
    assert _rec(at)["snap"]["history"][-1]["changes"] == ["發票資訊修改"]
    at.text_area(key="inv_w_remark").input("拆50萬").run()
    at.button(key="inv_w_remark_fill0").click().run()                            # 常用句接在後面、可再改
    v = at.text_area(key="inv_w_remark").value
    assert v.startswith("拆50萬\n請鉛筆備註:") and "【" not in v
    at.date_input(key="inv_w_date0").set_value(date(2027, 3, 1)).run()          # 沒存就開回存檔 → 以存檔為準
    at.button(key="mycue_open").click().run()
    at.run()
    _ok(at)
    assert at.date_input(key="inv_w_date0").value == date(2027, 2, 12)
    assert not any("尚未存檔" in w.value for w in at.warning)
    at.session_state["cue_mode"] = "CUE 管理"                                    # 切到別頁再回來不能掉
    at.run()
    at.session_state["cue_mode"] = "簡易模式"
    at.run()
    assert at.date_input(key="inv_w_date0").value == date(2027, 2, 12)


def test_service_sees_all_and_customer_gap_warning():
    """第 3 階段：客服看得到所有業務的 CUE（不能核准加贈、統計不開放）；客戶主檔缺主管一帶入就提醒；沒帶客戶不能傳回簽。"""
    at = _app("專案CUE", ragic_customer=dict(CUSTOMER, 主管=""), fp_client="客戶甲")
    assert any("主檔缺：主管" in w.value for w in at.warning)
    at.button(key="fp_save_btn").click().run()
    at.run()
    for groups, seen in (([], False), (["客服"], True)):
        at.session_state["ragic_user"] = {"email": "s@x.com", "name": "值班客服", "groups": groups}
        at.session_state["cue_mode"] = "CUE 管理"
        at.run()
        _ok(at)
        assert _has(at, "adm_open") is seen
    assert any("王小明" in o for o in at.radio(key="adm_folder").options)
    at.session_state["cue_mode"] = "統計"
    at.run()
    assert not at.dataframe


def test_舊畫面存檔不會蓋掉客服送出的訂檔():
    at = _app("專案CUE", ragic_customer=dict(CUSTOMER), fp_client="客戶甲")
    at.button(key="fp_save_btn").click().run()
    _ok(at)
    import cue_store as cs
    from config import RAGIC_MAP
    rec = _rec(at)
    db = at.session_state["_fake_db"]
    booked = dict(cs.parse_snapshot(db[rec["rid"]][RAGIC_MAP["details"]]), status=cs.BOOKED,
                  booking={"cue_id": "1160101", "by": "值班客服", "orders": [{"wave": 1, "rid": "500"}]})
    db[rec["rid"]][RAGIC_MAP["details"]] = cs.details_text(booked, "")      # 客服在另一台電腦送出
    at.text_input(key="fp_client").input("客戶乙").run()
    at.button(key="fp_save_btn").click().run()
    assert any("值班客服" in e.value and "沒有存檔" in e.value for e in at.error)
    now = cs.parse_snapshot(at.session_state["_fake_db"][rec["rid"]][RAGIC_MAP["details"]])
    assert now["booking"]["orders"] == [{"wave": 1, "rid": "500"}]


def test_客服登入先到CUE管理_只帶一次():
    at = _app("簡易模式", _cust_ok=False, ragic_user={"email": "s@x.com", "name": "值班客服", "groups": ["客服"]})
    assert at.session_state["cue_mode"] == "CUE 管理"
    at.session_state["cue_mode"] = "簡易模式"
    at.run()
    assert at.session_state["cue_mode"] == "簡易模式"


def test_換客戶_現折與發票欄位跟著新客戶():
    """有現折的客戶選過「扣現折後開」後換成沒現折的，不能沿用舊客戶的現折、抬頭、統編。"""
    at = _app("專案CUE", ragic_customer=dict(CUSTOMER), fp_client="客戶甲")
    at.radio(key="inv_w_disc").set_value("扣現折後開").run()
    at.text_input(key="inv_w_title").input("別的抬頭").run()
    at.session_state["ragic_customer"] = dict(CUSTOMER, 編號="C2", 名稱="客戶乙", 現折="")
    at.run()
    at.button(key="fp_save_btn").click().run()
    _ok(at)
    inp = _rec(at)["snap"]["invoice"]["input"]
    assert inp["disc"] == "沒有現折" and not inp["rate"] and inp["title"] == ""


def test_主檔統編不能用_表頭直接補():
    at = _app("專案CUE", ragic_customer=dict(CUSTOMER, 統編="-", 現折=""), fp_client="客戶甲")
    at.text_input(key="inv_w_tax").input("12345675").run()
    at.button(key="fp_save_btn").click().run()
    _ok(at)
    assert _rec(at)["snap"]["invoice"]["items"][0]["tax"] == "12345675"


def test_CUE管理_發票填好就收合_沒填才攤開():
    at = _app("專案CUE", ragic_customer=dict(CUSTOMER, 現折=""), fp_client="客戶甲")
    at.button(key="fp_save_btn").click().run()
    at.session_state["cue_mode"] = "CUE 管理"
    at.run()
    _ok(at)
    key = next(d.key for d in at.date_input if str(d.key).startswith("adminv"))
    inside = lambda: any(d.key.startswith("adminv") for e in at.expander for d in e.date_input if "修改自動帶入" in e.label)   # noqa: E731
    assert not inside()
    at.date_input(key=key).set_value(date(2027, 2, 12)).run()
    assert not inside()                                    # 填完不會跳走

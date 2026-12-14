# -*- coding: utf-8 -*-
"""代理商CUE →「全民健康視（2008／凱絡）」畫面冒煙測試：格式只給 2008傳媒／凱絡、預設 2008、預覽有 AC／TOTAL。"""
from streamlit.testing.v1 import AppTest


def _script():
    import streamlit as st

    import ragic_ui
    from health_2008 import render_agency
    st.session_state[ragic_ui.SS_CUST_OK] = True
    st.session_state.setdefault("hc_format", "x")   # leftover format from another mode (AppTest: ASCII only)
    render_agency({"sales": "s"})


def test_agency_health_2008_renders():
    at = AppTest.from_function(_script, default_timeout=60).run()
    assert not at.exception, at.exception
    assert at.session_state["hc_format"] == "2008傳媒"
    fmt = [r for r in at.radio if r.label == "選擇格式"]   # 代理商只給 2008傳媒／凱絡
    assert len(fmt) == 1 and list(fmt[0].options) == ["2008傳媒", "凱絡"]
    assert any(n.label == "AC %" for n in at.number_input)
    assert any(m.label == "TOTAL（含 AC、稅）" for m in at.metric)


def _script_carat():
    import streamlit as st

    import ragic_ui
    from health_2008 import render_agency
    st.session_state[ragic_ui.SS_CUST_OK] = True
    st.session_state["hc_format"] = "\u51f1\u7d61"
    render_agency({"sales": "s"})


def test_agency_health_carat_renders():
    at = AppTest.from_function(_script_carat, default_timeout=60).run()
    assert not at.exception, at.exception
    assert at.session_state["hc_format"] == "凱絡"
    assert not any(n.label == "AC %" for n in at.number_input)

# -*- coding: utf-8 -*-
"""代理商CUE →「全民健康視（2008傳媒）」畫面冒煙測試：格式固定 2008傳媒、不顯示格式選項、預覽有 AC／TOTAL。"""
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
    assert not [r for r in at.radio if r.label == "選擇格式"]
    assert any(n.label == "AC %" for n in at.number_input)
    assert any(m.label == "TOTAL（含 AC、稅）" for m in at.metric)

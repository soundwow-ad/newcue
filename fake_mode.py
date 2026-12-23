# -*- coding: utf-8 -*-
"""假 Ragic 測試模式的開關與固定設定（只給測試站，spec docs/specs/假Ragic測試模式.md）。
獨立模組：Streamlit Cloud 推版後可能沿用舊的 config，新東西放新檔才不會 ImportError。"""
import os

KEY = "FAKE"
URL = "https://ap16.ragic.com/soundwow/cue/2"   # 會被 fake_ragic 攔截，不會真的連線
REVIEWER = "boss@fake.test"
OVERRIDES = {
    "RAGIC_API_KEY": KEY, "RAGIC_URL": URL, "RAGIC_REVIEWERS": REVIEWER,
    "RAGIC_WRITE_ENABLED": "true", "RAGIC_BOOKING_ENABLED": "true", "RAGIC_INVOICE_ENABLED": "true", "RAGIC_CHANGE_ENABLED": "true", "RAGIC_SALES_CAN_BOOK": "true",
    "RAGIC_TEST_MODE": "false",                            # 不套每月 15 筆上限
    "MAIL_USER": "", "MAIL_PASSWORD": "", "MAIL_TO": "",   # 測試不寄信
}


def _raw(name):
    val = os.environ.get(name)
    if not val:
        try:
            import streamlit as st
            val = st.secrets[name] if name in st.secrets else ""
        except Exception:  # noqa: BLE001  沒有 secrets 檔＝沒設
            val = ""
    return str(val or "").strip()


def on():
    """RAGIC_FAKE="true" 且沒有設真的 RAGIC_API_KEY 才啟用：正式站有金鑰，誤設也不會變成假資料。"""
    return _raw("RAGIC_FAKE").lower() in ("1", "true", "yes") and not _raw("RAGIC_API_KEY")

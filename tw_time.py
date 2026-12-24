# -*- coding: utf-8 -*-
"""把程式時區固定成台灣。Streamlit Cloud 主機是 UTC：直接用 datetime.now()／date.today() 寫進 Ragic 會慢 8 小時，
早上 8 點前日期還會少一天。app.py 最先 import 這支，之後所有現在時間都是台灣時間。"""
import os
import time


def use_taipei():
    if hasattr(time, "tzset"):   # Windows 沒有 tzset，本機本來就是台灣時間
        os.environ["TZ"] = "CST-8"   # POSIX 寫法（UTC+8），不依賴主機有沒有裝時區資料
        time.tzset()


use_taipei()

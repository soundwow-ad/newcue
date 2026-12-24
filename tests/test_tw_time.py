# -*- coding: utf-8 -*-
"""主機是 UTC 時，寫進 Ragic 的時間仍要是台灣時間。"""
import subprocess
import sys
import time

import pytest


@pytest.mark.skipif(not hasattr(time, "tzset"), reason="Windows 沒有 tzset")
def test_now_is_taipei_even_if_host_is_utc():
    code = ("import tw_time\nfrom datetime import datetime, timezone, timedelta\n"
            "d = datetime.now() - datetime.now(timezone.utc).replace(tzinfo=None)\n"
            "assert abs(d - timedelta(hours=8)) < timedelta(minutes=1), d")
    import os
    subprocess.run([sys.executable, "-c", code], check=True, env=dict(os.environ, TZ="UTC"),
                   cwd=os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

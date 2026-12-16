# -*- coding: utf-8 -*-
"""記住登入的簽章 token（spec docs/specs/記住登入.md）。"""
import login_token as lt

U = {"email": "a@x.com", "name": "王小明", "groups": ["業務"]}


def test_簽章往返():
    t = lt.make(U, "k", now=1000)
    assert lt.verify(t, "k", now=2000) == U


def test_過期與竄改():
    t = lt.make(U, "k", now=1000, days=1)
    assert lt.verify(t, "k", now=1000 + 86400 + 1) is None
    assert lt.verify(t, "別的金鑰", now=1000) is None
    body, sig = t.split(".")
    fake = lt.make({"email": "boss@x.com", "name": "主管"}, "猜的", now=1000).split(".")[0]
    assert lt.verify(f"{fake}.{sig}", "k", now=1000) is None
    assert lt.verify("亂碼", "k") is None and lt.verify("", "k") is None


def test_沒金鑰不提供():
    assert lt.make(U, "") == "" and lt.verify("a.b", "") is None
    assert lt.secret_from(lambda k, d="": "") == ""
    assert lt.secret_from(lambda k, d="": "s1" if k == "LOGIN_TOKEN_SECRET" else "") == "s1"
    assert lt.secret_from(lambda k, d="": "key" if k == "RAGIC_API_KEY" else "")


def test_只有名單上的帳號():
    none = lambda k, d="": ""
    assert lt.allowed({"email": "y@x.com", "name": "蔡宜歆"}, none)
    assert not lt.allowed(U, none) and not lt.allowed(None, none)
    cfg = lambda k, d="": "A@X.com，陳" if k == "REMEMBER_LOGIN_USERS" else ""
    assert lt.allowed(U, cfg) and lt.allowed({"email": "z@x.com", "name": "陳大文"}, cfg)
    assert not lt.allowed({"email": "y@x.com", "name": "蔡宜歆"}, cfg)

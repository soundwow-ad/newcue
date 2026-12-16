# -*- coding: utf-8 -*-
"""記住登入（spec docs/specs/記住登入.md）：登入後在網址加簽章過的 ?t=，重新整理或 app 重啟後自動登入。
純邏輯：簽章／驗證，不碰 Streamlit。"""
import base64
import hashlib
import hmac
import json
import time

QUERY_KEY = "t"
DAYS = 7
DEFAULT_USERS = "宜歆"   # 12-16 Jonathan：只有宜歆的帳號記住登入；Secrets REMEMBER_LOGIN_USERS 可改（信箱或姓名，逗號分隔）


def allowed(user, get_secret):
    """這個帳號能不能記住登入：名單項目等於信箱，或出現在姓名裡。"""
    if not user:
        return False
    raw = str(get_secret("REMEMBER_LOGIN_USERS", "") or "").strip() or DEFAULT_USERS
    email = str(user.get("email") or "").strip().lower()
    name = str(user.get("name") or "")
    for item in (x.strip() for x in raw.replace("，", ",").split(",")):
        if item and (item.lower() == email or ("@" not in item and item in name)):
            return True
    return False


def _b64(b):
    return base64.urlsafe_b64encode(b).decode().rstrip("=")


def _unb64(s):
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def _sig(body, secret):
    return _b64(hmac.new(secret.encode(), body.encode(), hashlib.sha256).digest()[:16])


def make(user, secret, now=None, days=DAYS):
    """user：{"email","name","groups"} → 簽章 token；secret 空白回空字串（不提供記住登入）。"""
    if not secret or not user or not user.get("email"):
        return ""
    exp = int((now or time.time()) + days * 86400)
    body = _b64(json.dumps({"e": user["email"], "n": user.get("name", ""), "g": list(user.get("groups") or []),
                            "x": exp}, ensure_ascii=False, separators=(",", ":")).encode())
    return f"{body}.{_sig(body, secret)}"


def verify(token, secret, now=None):
    """驗證 token；正確且未過期回 user dict，否則 None。"""
    if not token or not secret or token.count(".") != 1:
        return None
    body, sig = token.split(".")
    if not hmac.compare_digest(sig, _sig(body, secret)):
        return None
    try:
        d = json.loads(_unb64(body))
    except (ValueError, json.JSONDecodeError):
        return None
    if int(d.get("x", 0)) < (now or time.time()):
        return None
    return {"email": d.get("e", ""), "name": d.get("n", ""), "groups": list(d.get("g") or [])}


def secret_from(get_secret):
    """簽章金鑰：Secrets LOGIN_TOKEN_SECRET；沒設時由既有密鑰推導（不必多設也能用）。"""
    s = str(get_secret("LOGIN_TOKEN_SECRET", "") or "").strip()
    if s:
        return s
    base = "|".join(str(get_secret(k, "") or "") for k in ("RAGIC_API_KEY", "DEV_LOGIN_PASSWORD", "SUPERVISOR_PASSWORD"))
    return hashlib.sha256(("newcue-login|" + base).encode()).hexdigest() if base.strip("|") else ""

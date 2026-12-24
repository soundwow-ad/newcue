# -*- coding: utf-8 -*-
"""假 Ragic（只給測試站用）。spec：docs/specs/假Ragic測試模式.md

Secrets 設 RAGIC_FAKE="true" 且「沒有」RAGIC_API_KEY 才啟用（正式站有金鑰，誤設也不會啟用）。
啟用後攔截所有往 ragic.com 的 requests 請求，由記憶體裡的假資料回應，永遠不連到真的 Ragic；
存檔、CUE號、訂檔、審核都走正式流程的同一份程式。資料全站共用，app 重啟即清空。

⚠️ 只模擬已知規則（必填、自動編號、部分連動），不代表真 Ragic 一定接受；上線前仍要用真 Ragic 少量實測。
"""
from __future__ import annotations

import itertools
import json
import threading
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qsl, urlparse

import requests

import config
import fake_mode
from ragic_booking import fields as rf
from ragic_booking import order_change as ch
from ragic_booking.invoice_apply import FORM_INVOICE, InvF
from ragic_booking.test_log import FORM_TEST_LOG, LogF

FAKE_KEY = fake_mode.KEY
FORM_CUE = "cue/2"
FORM_USER = "ragic-setup/1"
_TPE = timezone(timedelta(hours=8))
_LOCK = threading.RLock()

# 測試身分（側欄可切換）；群組名稱是暫定的，真實名稱待確認
USERS = [
    {"email": "sales-a@fake.test", "name": "測試業務甲", "groups": ["業務"]},
    {"email": "sales-b@fake.test", "name": "測試業務乙", "groups": ["業務"]},
    {"email": "service@fake.test", "name": "測試客服", "groups": ["客服"]},
    {"email": fake_mode.REVIEWER, "name": "測試主管", "groups": ["主管"]},
]

# 假客戶：涵蓋直客、有現折退佣的廣代、公家機關、主檔缺主管（測擋下的情況）
_CUSTOMERS = [
    {"客戶名稱": "測試食品股份有限公司", "產品名稱": "測試餅乾", "統一編號": "00000005", "客戶類別": "直客", "產業別": "食品類",
     "業務": ["測試業務甲"], "主管": "測試主管", "客服": ["測試客服"], "付款條件": "播畢付款", "現折%": "", "退佣%": "0"},
    {"客戶名稱": "測試食品股份有限公司", "產品名稱": "測試飲料", "統一編號": "00000005", "客戶類別": "直客", "產業別": "食品類",
     "業務": ["測試業務甲"], "主管": "測試主管", "客服": ["測試客服"], "付款條件": "播畢付款", "現折%": "", "退佣%": "0"},
    {"客戶名稱": "測試廣告代理有限公司", "產品名稱": "測試汽車", "統一編號": "00000016", "客戶類別": "廣代-商品", "產業別": "交通工具",
     "業務": ["測試業務乙"], "主管": "測試主管", "客服": ["測試客服"], "付款條件": "其他", "現折%": "0.02", "退佣%": "0.15"},
    {"客戶名稱": "測試市政府衛生局", "產品名稱": "測試健康宣導", "統一編號": "00000022", "客戶類別": "直客", "產業別": "公家機關",
     "業務": ["測試業務乙"], "主管": "測試主管", "客服": ["測試客服"], "付款條件": "播畢付款", "現折%": "", "退佣%": "0"},
    {"客戶名稱": "測試缺主管有限公司", "產品名稱": "測試擋單", "統一編號": "-", "客戶類別": "", "產業別": "其他類",
     "業務": ["測試業務甲"], "主管": "", "客服": ["測試客服"], "付款條件": "播畢付款", "現折%": "", "退佣%": "0"},
]

# ---------------------------------------------------------------- 欄位 ID ↔ Ragic 欄名
_LABEL_FIX = {
    "業務開發客戶": "業務(開發客戶)", "客戶回簽檔": "客戶回簽檔/業務回簽檔", "現折pct": "現折%", "退佣加現折pct": "退佣%+現折%",
    "退佣pct": "退佣%", "發票開立日業務": "發票開立日(業務)", "實收金額總計": "實收金額總計(未稅)",
    "除佣實收總計": "除佣實收總計(未稅)", "客戶編號成交": "客戶編號(成交)", "客戶名稱成交": "客戶名稱(成交)",
    "產品名稱成交": "產品名稱(成交)", "業務成交": "業務(成交)", "主管成交": "主管(成交)", "專線分機": "專線/分機",
    "帳款專線分機": "專線/分機2", "電子郵件": "電子郵件信箱", "實收金額未稅": "實收金額(未稅)", "除佣實收未稅": "除佣實收(未稅)",
    "說明": "需求或狀況說明", "音檔": "素材音檔",
}
_SUB_PREFIX = ("收入_", "素材_", "需求_")


def _labels(*classes):
    out = {}
    for cls in classes:
        for name, fid in vars(cls).items():
            if name.startswith(("_", "SUB_")) or not isinstance(fid, str):
                continue
            for p in _SUB_PREFIX:
                name = name.removeprefix(p)
            out[fid] = _LABEL_FIX.get(name, name)
    return out


LABELS = {
    rf.FORM_ORDER: _labels(rf.OrderF),
    rf.FORM_CUE_APPLY: _labels(rf.CueApplyF),
    rf.FORM_CUSTOMER: _labels(rf.CustomerF, rf.CustomerWriteF),
    FORM_TEST_LOG: _labels(LogF),
    FORM_INVOICE: _labels(InvF),
}
_CHG_SUB = {sub: {f"9{n}{i:02d}": c for i, c in enumerate(ch.SUB_COLS)} for n, sub in ((1, ch.SUB_OLD), (2, ch.SUB_NEW))}   # 真 ID 查不到，用假的
LABELS[ch.FORM_CHANGE] = {**_labels(ch.ChgF), **{fid: n for n, fid in ch._OLD.items()}, **{fid: n + "2" for n, fid in ch._NEW.items()},
                          **{fid: c for cols in _CHG_SUB.values() for fid, c in cols.items()}}
_O = rf.OrderF
_SUB_OF = {fid: sub for prefix, sub in (("收入_", _O.SUB_INCOME), ("素材_", _O.SUB_MATERIAL), ("需求_", _O.SUB_NEED))
           for name, fid in vars(_O).items() if name.startswith(prefix)}
_SUB_OF.update({fid: sub for sub, cols in _CHG_SUB.items() for fid in cols})
_MULTI = {_O.客服, _O.文案, _O.通知個人, _O.平台, _O.電台, _O.CUE表秒數, rf.CueApplyF.業務成交,
          rf.CustomerWriteF.客服, rf.CustomerWriteF.付款方式, rf.CustomerWriteF.業務, InvF.平台}


class _Store:
    def __init__(self):
        self.reset()

    def reset(self):
        self.forms = {}      # {表單: {rid: {欄位ID: 值}}}
        self.failed = set()  # 已故意失敗過一次的訂檔單號（測試重送用）
        self.files = {}      # {"hash@檔名": bytes}
        self.rid = itertools.count(1)
        self.sub = itertools.count(1)
        self.fid = itertools.count(1)
        ids = {v: k for k, v in LABELS[rf.FORM_CUSTOMER].items()}
        for i, c in enumerate(_CUSTOMERS, 1):
            rec = {ids[k]: v for k, v in c.items()}
            rec[rf.CustomerF.客戶編號] = f"T{i:05d}"
            self.put(rf.FORM_CUSTOMER, rec)
        # 一張舊的異動申請單：程式靠既有單據對出收入子表的欄位 ID
        self.put(ch.FORM_CHANGE, {"單號": "BC-202601-001", ch.ChgF.訂檔單號: "OD20260101001", ch.ChgF.申請日期: "2026/01/01", "Approval": "F",
                                  **{f"_subtable_{s}": {str(next(self.sub)): {f: "0" for f in cols}} for s, cols in _CHG_SUB.items()}})

    def put(self, form, rec):
        rid = str(next(self.rid))
        rec["_ts"] = time.time() * 1000
        self.forms.setdefault(form, {})[rid] = rec
        return rid


STORE = _Store()


def _now():
    return datetime.now(_TPE)


def _f(v):
    try:
        return float(str(v or 0).replace(",", ""))
    except ValueError:
        return 0.0


def _n(v):
    return str(int(round(v)))


def _next_no(form, fid, prefix, width):
    """同前綴流水號 +1。"""
    used = [str(r.get(fid, "")) for r in STORE.forms.get(form, {}).values()]
    nums = [int(u[len(prefix):]) for u in used if u.startswith(prefix) and u[len(prefix):].isdigit()]
    return f"{prefix}{max(nums, default=0) + 1:0{width}d}"


# ---------------------------------------------------------------- 寫入
def _save_file(spec):
    name, body = spec[0], spec[1]
    data = body if isinstance(body, bytes) else body.read()
    val = f"fake{next(STORE.fid):06d}@{name}"
    STORE.files[val] = data
    return val


def _parse_body(data, files, js):
    """requests 的 json／data／files → (主表欄位, {子表: {列號: {欄: 值}}})。"""
    main, subs = {}, {}

    def put(key, val):
        fid, _, row = str(key).partition("_")
        if row and fid in _SUB_OF:
            subs.setdefault(_SUB_OF[fid], {}).setdefault(row, {})[fid] = val
        else:
            main[str(key)] = val

    if js is not None:
        for k, v in js.items():
            if str(k).startswith("_subtable_"):
                for row, cols in v.items():
                    subs.setdefault(str(k)[len("_subtable_"):], {})[str(row)] = {str(a): b for a, b in cols.items()}
            else:
                put(k, v)
    pairs = list(data.items()) if isinstance(data, dict) else list(data or [])
    got = {}
    for k, v in pairs:
        if k not in ("api", "v"):
            got.setdefault(str(k), []).append(v)
    for k, vs in got.items():
        put(k, vs if k in _MULTI or len(vs) > 1 else vs[0])
    items = files.items() if isinstance(files, dict) else (files or [])
    for k, spec in items:
        put(k, _save_file(spec))
    return main, subs


def _merge_subs(rec, subs):
    for sub, rows in subs.items():
        cur = rec.setdefault(f"_subtable_{sub}", {})
        for row, cols in rows.items():
            if row.startswith("-"):
                row = str(next(STORE.sub))
            cur.setdefault(row, {}).update(cols)


def _missing(form, rec):
    """真 Ragic 會擋的必填（依 docs/specs/訂檔資料補齊.md 與 10/16 實測）。"""
    if form == rf.FORM_CUE_APPLY:
        need = {"客戶編號(成交)": rf.CueApplyF.客戶編號成交, "客戶名稱": rf.CueApplyF.客戶名稱, "主管": rf.CueApplyF.主管,
                "起走日期": rf.CueApplyF.起走日期, "總波段": rf.CueApplyF.總波段}
    elif form == rf.FORM_ORDER:
        need = {n: getattr(_O, n) for n in ("公司", "訂檔人", "客戶編號", "客戶類別", "平台", "執行開始日期", "執行結束日期",
                                             "CUE表秒數", "CUE表總檔數", "電台播證開立名稱", "收款日期", "退佣", "客服", "客戶",
                                             "業務主管", "訂檔CUE表", "客戶回簽檔")}
        need["現折%"], need["業務(開發客戶)"] = _O.現折pct, _O.業務開發客戶
        need["發票開立日(業務)"] = _O.發票開立日業務
    elif form == rf.FORM_CUSTOMER:
        C = rf.CustomerWriteF
        need = {n: getattr(C, n) for n, _h in rf.REQUIRED_CUSTOMER_HARD}
        need["工商登記公示資料"] = C.工商登記公示資料
    elif form == FORM_INVOICE:
        need = {n: getattr(InvF, n) for n in ("申請人", "訂檔單號", "開立發票資料", "開立公司", "開立發票頭抬頭", "開立發票統編", "發票開立日")}
    else:
        need = {}
    return [n for n, fid in need.items() if rec.get(fid) in (None, "", [])]


def _find(form, fid, val):
    return next((r for r in STORE.forms.get(form, {}).values() if val and str(r.get(fid, "")) == str(val)), {})


def _derive(form, rec, new):
    """自動編號、公式、連動欄。"""
    now = _now()
    if form == FORM_CUE:
        if new:
            rec[config.RAGIC_FIELD_SERIAL] = _next_no(form, config.RAGIC_FIELD_SERIAL, now.strftime("%Y%m%d-"), 3)
    elif form == rf.FORM_CUSTOMER:
        if new:
            rec[rf.CustomerF.客戶編號] = _next_no(form, rf.CustomerF.客戶編號, "T", 5)
    elif form == rf.FORM_CUE_APPLY:
        if new:
            A = rf.CueApplyF
            y, m = (int(x) for x in str(rec[A.起走日期]).replace("-", "/").split("/")[:2])
            base = rf.serial_base(y, m)
            rec[A.序號依據], rec[A.CUE號] = base, _next_no(form, A.CUE號, base, 2)
    elif form == rf.FORM_ORDER:
        stamp = now.strftime("%Y/%m/%d %H:%M:%S")
        if new:
            rec[_O.訂檔單號] = _next_no(form, _O.訂檔單號, now.strftime("OD%Y%m%d"), 3)
            rec[_O.建立日期] = stamp[:10]
            cust = _find(rf.FORM_CUSTOMER, rf.CustomerF.客戶編號, rec.get(_O.客戶編號))
            rec.setdefault(_O.產業別, cust.get(rf.CustomerF.產業別, ""))
            total = str(_find(rf.FORM_CUE_APPLY, rf.CueApplyF.CUE號, rec.get(_O.CUE號)).get(rf.CueApplyF.總波段) or "1")
            no, wave = rec.get(_O.CUE號, ""), rec.get(_O.波段, "1")
            rec[_O.總波段] = total
            rec[_O.CUE] = no if total == "1" else f"{no}-{total}-{wave}"
        rec[_O.修改日期] = stamp
        disc, comm = _f(rec.get(_O.現折pct)), _f(rec.get(_O.退佣))
        rec[_O.退佣加現折pct] = f"{disc + comm:g}"
        # Ragic 訂檔畫面註明：未稅×(1-現折%)×(1-退佣%)，類別「交換」再 ×0.3；勾「換為退佣%+現折%數」才用相加
        keep = 1 - disc - comm if str(rec.get(_O.是否換算除佣實收)) == "Yes" else (1 - disc) * (1 - comm)
        rows = list((rec.get(f"_subtable_{_O.SUB_INCOME}") or {}).values())
        for r in rows:
            r[_O.收入_除佣實收未稅] = _n(_f(r.get(_O.收入_實收金額未稅)) * keep * (0.3 if r.get(_O.收入_類別) == "交換" else 1))
        rec[_O.平台檔數總計] = _n(sum(_f(r.get(_O.收入_平台檔數)) for r in rows))
        rec[_O.實收金額總計] = _n(sum(_f(r.get(_O.收入_實收金額未稅)) for r in rows))
        rec[_O.除佣實收總計] = _n(sum(_f(r.get(_O.收入_除佣實收未稅)) for r in rows))
        rec[_O.所有平台] = ",".join(dict.fromkeys(str(r.get(_O.收入_平台細項, "")) for r in rows))


def _derive_invoice(rec):
    """發票申請單：自動單號、開始簽核；儲存後把開立日回寫到訂檔「發票開立日」（12-23 對照真單據）。"""
    rec["發票號碼"] = ""
    rec["單號"] = _next_no(FORM_INVOICE, "單號", _now().strftime("TC-%Y%m%d-"), 3)
    rec["簽核狀態"] = "P"
    _find(rf.FORM_ORDER, _O.訂檔單號, rec[InvF.訂檔單號])["發票開立日"] = rec[InvF.發票開立日]


def _write(form, rid, data, files, js):
    main, subs = _parse_body(data, files, js)
    if form == FORM_INVOICE and not rid:
        no = str(main.get(InvF.訂檔單號, ""))
        if "測試失敗" in str(main.get(InvF.備註, "")) and no not in STORE.failed:   # 備註寫「測試失敗」＝第一次故意失敗，可試重送
            STORE.failed.add(no)
            return {"status": "ERROR", "code": 500, "msg": "（假 Ragic）故意失敗一次，請按重送"}
        if not _find(rf.FORM_ORDER, _O.訂檔單號, no):
            return {"status": "INVALID", "code": 303, "msg": f"（假 Ragic）沒有訂檔單號 {no}"}
    if rid:
        rec = STORE.forms.get(form, {}).get(rid)
        if rec is None:
            return {"status": "ERROR", "code": 404, "msg": f"（假 Ragic）找不到 {form}/{rid}"}
        if form == FORM_INVOICE and "測試鎖定" in str(rec.get(InvF.備註, "")):   # 備註寫「測試鎖定」＝簽核中不給改
            return {"status": "ERROR", "code": 403, "msg": "（假 Ragic）簽核中已鎖定，不能修改"}
        for k in (files or {}):      # 附件欄是附加，不會取代（12-24 真 Ragic 實測）
            old = rec.get(k) or []
            if k in main and old:
                main[k] = (old if isinstance(old, list) else [old]) + [main[k]]
        rec.update(main)
        rec["_ts"] = time.time() * 1000
    else:
        rec = main
    if not rid:
        miss = _missing(form, rec)
        if miss:
            return {"status": "INVALID", "code": 303, "msg": "（假 Ragic）必填欄位未填：" + "、".join(miss)}
    if form == FORM_INVOICE and main.get(InvF.訂檔單號):      # 存訂檔單號時，附件從訂檔連動（蓋掉一起送的檔案）
        src = _find(rf.FORM_ORDER, _O.訂檔單號, main[InvF.訂檔單號])
        for mine, his in ((InvF.訂檔CUE表, _O.訂檔CUE表), (InvF.客戶回簽檔, _O.客戶回簽檔)):
            if src.get(his):
                rec[mine] = list(src[his]) if isinstance(src[his], list) else src[his]
    _merge_subs(rec, subs)
    _derive(form, rec, not rid)
    if form == FORM_INVOICE and not rid:
        _derive_invoice(rec)
    if form == ch.FORM_CHANGE and not rid:
        rec["單號"], rec["Approval"] = _next_no(form, "單號", _now().strftime("BC-%Y%m-"), 3), "P"
    if not rid:
        rid = STORE.put(form, rec)
    if form == rf.FORM_CUE_APPLY and not rec.get(rf.CueApplyF.Cue表模擬編號):   # 10-21 實測：回 ERROR 但紀錄已建立
        return {"status": "ERROR", "code": 500, "ragicId": int(rid), "msg": "（假 Ragic）缺 Cue表模擬編號"}
    return {"status": "SUCCESS", "code": 200, "ragicId": int(rid), "rv": int(rid), "data": {rid: _out(form, rid, rec, True)}}


# ---------------------------------------------------------------- 讀取
def _out(form, rid, rec, eid):
    lab = {} if eid else LABELS.get(form, {})
    out = {"_ragicId": int(rid), "_dataTimestamp": int(rec.get("_ts", 0))}
    for k, v in rec.items():
        if k == "_ts":
            continue
        if k.startswith("_subtable_"):
            out[k] = {row: {lab.get(a, a): b for a, b in cols.items()} for row, cols in v.items()}
        else:
            out[lab.get(k, k)] = v
    return out


def _users_out():
    return {str(i): {"電子郵件信箱": u["email"], "使用者姓名": u["name"], "群組": u["groups"], "狀態": "ACTIVE"}
            for i, u in enumerate(USERS, 1)}


def _list(form, q, wheres):
    rows = sorted(STORE.forms.get(form, {}).items(), key=lambda kv: -int(kv[0]))
    for w in wheres:
        fid, op, val = (w.split(",", 2) + ["", ""])[:3]
        if op == "eq":
            rows = [(r, x) for r, x in rows if str(x.get(fid, "")) == val]
        elif op == "like":
            rows = [(r, x) for r, x in rows if val in str(x.get(fid, ""))]
    kw = str(q.get("fts", "")).strip()
    if kw:
        rows = [(r, x) for r, x in rows if kw in json.dumps(x, ensure_ascii=False, default=str)]
    off, lim = int(q.get("offset") or 0), int(q.get("limit") or 1000)
    eid = str(q.get("naming", "")).upper() == "EID"
    return {r: _out(form, r, x, eid) for r, x in rows[off:off + lim]}


def _response(url, payload, status=200):
    resp = requests.Response()
    resp.status_code, resp.url, resp.encoding = status, url, "utf-8"
    resp._content = payload if isinstance(payload, bytes) else json.dumps(payload, ensure_ascii=False, default=str).encode()
    return resp


def handle(method, url, params=None, data=None, files=None, js=None):
    """假 Ragic 的唯一入口：看網址與方法回應。"""
    u = urlparse(url)
    pairs = parse_qsl(u.query, keep_blank_values=True)
    pairs += list(params.items() if isinstance(params, dict) else (params or []))
    q = {k: v for k, v in pairs}
    parts = [p for p in u.path.split("/") if p]
    with _LOCK:
        if parts[-1:] == ["file.jsp"]:
            body = STORE.files.get(str(q.get("f", "")))
            return _response(url, body or b"", 200 if body else 404)
        if len(parts) not in (3, 4):
            return _response(url, -1)   # AUTH 等：帳密登入一律失敗（請用測試身分）
        form, rid = "/".join(parts[1:3]), parts[3] if len(parts) == 4 else None
        method = method.upper()
        if method == "GET":
            if form == FORM_USER:
                return _response(url, _users_out())
            if rid is None:
                return _response(url, _list(form, q, [str(v) for k, v in pairs if k == "where"]))
            rec = STORE.forms.get(form, {}).get(rid)
            eid = str(q.get("naming", "")).upper() == "EID"
            return _response(url, {rid: _out(form, rid, rec, eid)} if rec else {})
        if method == "POST":
            return _response(url, _write(form, rid, data, files, js))
        if method == "DELETE" and rid:
            STORE.forms.get(form, {}).pop(rid, None)
            return _response(url, {"status": "SUCCESS"})
        return _response(url, {"status": "ERROR", "msg": f"（假 Ragic）不支援 {method}"}, 405)


# ---------------------------------------------------------------- 攔截
_ORIG = None


def _is_ragic(url):
    host = (urlparse(str(url)).hostname or "").lower()
    return host == "ragic.com" or host.endswith(".ragic.com")


def install():
    """攔截 requests 往 ragic.com 的請求；重複呼叫無妨。其他網址（Google 設定表等）照常連線。"""
    global _ORIG
    if _ORIG is not None:
        return
    _ORIG = requests.Session.request

    def request(self, method, url, params=None, data=None, headers=None, cookies=None, files=None, auth=None,
                timeout=None, allow_redirects=True, proxies=None, hooks=None, stream=None, verify=None, cert=None,
                json=None):
        if _is_ragic(url):
            return handle(method, str(url), params, data, files, json)
        return _ORIG(self, method, url, params=params, data=data, headers=headers, cookies=cookies, files=files,
                     auth=auth, timeout=timeout, allow_redirects=allow_redirects, proxies=proxies, hooks=hooks,
                     stream=stream, verify=verify, cert=cert, json=json)

    requests.Session.request = request


def uninstall():
    global _ORIG
    if _ORIG is not None:
        requests.Session.request, _ORIG = _ORIG, None


def sync(session_state=None):
    """每次畫面執行先呼叫：依 Secrets 開或關。回傳是否啟用。"""
    on = fake_mode.on()
    if not on:
        uninstall()
        return False
    install()
    config.DEFAULT_RAGIC_KEY = FAKE_KEY   # Secrets 改了但模組還是舊值時也能用
    if session_state is not None:
        session_state["ragic_key"] = FAKE_KEY
        session_state["ragic_url"] = fake_mode.URL
    return True

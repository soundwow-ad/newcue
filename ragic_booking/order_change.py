# -*- coding: utf-8 -*-
"""異動回簽 CUE（第 6 階段）：已訂檔的 CUE 改過之後，逐波決定怎麼處理。spec：docs/specs/回簽訂檔與發票申請.md §6。

- 執行結束日當天或之前 → 直接更新原訂檔；過了結束日 → 不動原訂檔，建立「訂檔異動申請單」（forms12/26）。
- 比對的「異動前」一律讀 Ragic 訂檔現值，不用存檔快照：客服可能已在 Ragic 手動改過。
- 異動申請單的收入子表欄位 ID 查不到文件，執行時拿既有申請單（欄名／欄位ID 各讀一次）對出來；對不出來就不建單。
"""
from __future__ import annotations

import hashlib
import json
import os
from datetime import datetime, timedelta, timezone

from ragic_booking import fields as rf

FORM_CHANGE = "forms12/26"
SUB_OLD, SUB_NEW = "1015617", "1015657"     # 原訂檔收入／異動後收入
UPDATE, FORM, NEW, SAME = "update", "form", "new", "same"


class ChgF:
    申請人 = "1015624"
    申請日期 = "1015672"
    訂檔單號 = "1015583"
    訂檔CUE表 = "1015603"
    客戶回簽檔 = "1015604"


# 原訂檔欄名 → 申請單欄位 ID（照訂檔讀回的值帶）
_OLD = {"業務(開發客戶)": "1015584", "業務主管": "1015585", "公司": "1015586", "CUE號": "1015587", "波段": "1015588",
        "客服": "1015589", "CUE": "1015590", "總波段": "1015591", "訂檔人": "1015592", "客戶編號": "1015593", "客戶": "1015594",
        "產業別": "1015595", "客戶類別": "1015596", "產品名稱": "1015597", "平台": "1015598", "執行開始日期": "1015599",
        "執行結束日期": "1015600", "CUE表秒數": "1015601", "CUE表總檔數": "1015602", "電台播證開立名稱": "1015605",
        "素材走法": "1015606", "付款條件": "1015608", "現折%": "1015609", "退佣%+現折%": "1015610", "收款日期": "1015611",
        "退佣": "1015612", "是否將除佣實收換為退佣%+現折%數": "1015613"}
_NEW = {"付款條件": "1015625", "現折%": "1015626", "退佣%+現折%": "1015627", "收款日期": "1015628", "退佣": "1015629",
        "是否將除佣實收換為退佣%+現折%數": "1015630"}
SUB_COLS = ("類別", "業績年月", "平台細項", "平台檔數", "秒數", "錄音室製作費", "實收金額(未稅)", "除佣金額(未稅)")
_ON_FORM = ("收入明細", "現折%", "退佣", "收款日期")      # 申請單有「異動後」欄位可放的項目


def today():
    """台灣日期（Streamlit Cloud 主機是 UTC，直接用 date.today() 早上會差一天）。"""
    return datetime.now(timezone(timedelta(hours=8))).date()


def _date(v):
    try:
        return datetime.strptime(str(v or "").strip().replace("-", "/")[:10], "%Y/%m/%d").date()
    except ValueError:
        return None


def _num(v):
    try:      # Ragic 的 0 有時顯示成「-」
        return float(str(v or 0).replace(",", "").strip().replace("-", "0", str(v).strip() == "-"))
    except ValueError:
        return 0.0


def _g(v):
    return f"{round(_num(v), 6):g}" if abs(_num(v)) < 1e6 else f"{_num(v):.0f}"


def _list(v):
    v = v if isinstance(v, (list, tuple)) else str(v or "").split(",")
    return "、".join(sorted(str(x).strip() for x in v if str(x).strip()))


# ---------------------------------------------------------------- 異動前後
def _income_rows(rec):
    return [r for k, sub in (rec or {}).items() if str(k).startswith("_subtable_") and isinstance(sub, dict)
            for r in sub.values() if isinstance(r, dict) and "平台細項" in r]


def _line(plat, sec, spots, net):
    return f"{plat} {_g(sec)}秒 {_num(spots):,.0f}檔 {_num(net):,.0f}元"


def _income_txt(rows):
    return "\n".join(sorted(_line(*r) for r in rows if _num(r[2]) or _num(r[3])))   # 歸零的列視同沒有


def old_view(rec):
    g = lambda k: str(rec.get(k) or "").strip()   # noqa: E731
    return {"走期": f"{g('執行開始日期')}～{g('執行結束日期')}", "平台": _list(rec.get("平台")), "秒數": _list(rec.get("CUE表秒數")),
            "CUE表總檔數": _g(g("CUE表總檔數")), "播證名稱": g("電台播證開立名稱"),
            "收入明細": _income_txt([(r.get("平台細項"), r.get("秒數"), r.get("平台檔數"), r.get("實收金額(未稅)")) for r in _income_rows(rec)]),
            "現折%": _g(g("現折%")), "退佣": _g(g("退佣")), "收款日期": g("收款日期"), "發票開立日": g("發票開立日(業務)")}


def new_view(d):
    return {"走期": f"{d.執行開始日期}～{d.執行結束日期}", "平台": _list(d.平台), "秒數": _list(d.CUE表秒數),
            "CUE表總檔數": _g(d.CUE表總檔數), "播證名稱": str(d.電台播證開立名稱 or "").strip(),
            "收入明細": _income_txt([(r.get("平台細項"), r.get("秒數"), r.get("平台檔數"), r.get("實收金額未稅")) for r in d.收入明細]),
            "現折%": _g(d.現折pct), "退佣": _g(d.退佣), "收款日期": str(d.收款日期 or "").strip(),
            "發票開立日": str(d.發票開立日業務 or "").strip()}


def amounts(d):
    """異動後的金額（除佣公式同訂檔：未稅×(1-現折%)×(1-退佣%)，交換 ×0.3）。發票申請單在原訂檔不更新時用這組。"""
    keep = (1 - _num(d.現折pct)) * (1 - _num(d.退佣))
    rows = d.收入明細
    return {"實收金額總計(未稅)": f"{sum(_num(r.get('實收金額未稅')) for r in rows):.0f}",
            "除佣實收總計(未稅)": f"{sum(_num(r.get('實收金額未稅')) * (0.3 if r.get('類別') == '交換' else 1) for r in rows) * keep:.0f}",
            "現折%": _g(d.現折pct), "退佣": _g(d.退佣), "收款日期": str(d.收款日期 or "")}


_INV_ONLY = "發票開立日"       # 只跟發票有關，過期後只改這項不用填訂檔異動申請單


def _sig(d):
    v = new_view(d)
    v.pop(_INV_ONLY)
    return hashlib.md5(json.dumps(v, ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:12]


def active(snap):
    """已完整送過訂檔的才走異動流程（第一次送到一半的 partial 照原本補送）。"""
    bk = snap.get("booking") or {}
    return bool(bk.get("orders")) and not bk.get("partial")


def plan(snap, orders, *, reader=None, on=None):
    """逐波處理方式 [{"wave","rid","no","end","route","diff":[(項目,前,後)],"rec","sent"}]。
    sent＝同內容的異動申請單已送過（重送不重複建）。讀不到訂檔就丟例外，不猜。"""
    from ragic_booking import write as rw
    reader, on = reader or rw.read_record, on or today()
    bk = snap.get("booking") or {}
    rids = {int(o["wave"]): str(o["rid"]) for o in (bk.get("dropped") or []) + bk.get("orders", []) if o.get("rid")}
    done = {(c["wave"], c["sig"]): c for c in snap.get("order_changes") or []}
    out = []
    for i, d in enumerate(orders, 1):
        rid = rids.get(i)
        if not rid:
            out.append({"wave": i, "rid": "", "no": "", "end": None, "route": NEW, "diff": [], "rec": {}, "sent": None})
            continue
        rec = reader(rf.FORM_ORDER, rid) or {}
        if not rec.get("訂檔單號"):
            raise RuntimeError(f"讀不到第 {i} 波的訂檔（#{rid}），請到 Ragic 確認是否已刪除")
        a, b = old_view(rec), new_view(d)
        diff = [(k, a[k], b[k]) for k in a if a[k] != b[k]]
        end = _date(rec.get("執行結束日期"))       # 看原本的結束日：已播完才把走期延長，也算過期異動
        route = UPDATE if not end or on <= end else (FORM if any(k != _INV_ONLY for k, _a, _b in diff) else SAME)
        out.append({"wave": i, "rid": rid, "no": str(rec["訂檔單號"]), "end": end, "route": route, "diff": diff, "rec": rec,
                    "sent": done.get((i, _sig(d))) if route == FORM else None})
    return out


def dropped(snap, orders):
    """CUE 已拿掉、但 Ragic 還有訂檔的波段。系統不刪訂檔。"""
    bk = snap.get("booking") or {}
    seen = {}
    for o in (bk.get("dropped") or []) + (bk.get("orders") or []):
        if o.get("rid") and int(o["wave"]) > len(orders):
            seen[int(o["wave"])] = {"wave": int(o["wave"]), "rid": str(o["rid"])}
    return [seen[w] for w in sorted(seen)]


def foreign_rows(item, d):
    """Ragic 有、CUE 沒有對應的收入列（營運手動加或改過細項名稱）：更新時系統不會動，金額可能重複。"""
    from ragic_booking import order_from_cue as oc
    ours = set(oc.PLATFORM_LABEL.values()) | {oc.PROD_LABEL}
    mine = {(str(r.get("平台細項")), str(r.get("秒數") or "")) for r in d.收入明細}
    return [_line(r.get("平台細項"), r.get("秒數"), r.get("平台檔數"), r.get("實收金額(未稅)")) for r in _income_rows(item["rec"])
            if (str(r.get("平台細項")), str(r.get("秒數") or "")) not in mine and str(r.get("平台細項")) not in ours
            and (_num(r.get("平台檔數")) or _num(r.get("實收金額(未稅)")))]


# ---------------------------------------------------------------- 訂檔異動申請單
def sub_ids(getter=None):
    """{子表: {欄名: 欄位ID}}：同一批既有申請單用欄名、欄位ID 各讀一次，逐列逐欄對值。對不齊就丟例外。"""
    getter = getter or rf._get_json
    base = f"{rf.form_url(FORM_CHANGE)}?api&v=3&subtables=1&limit=50"
    names, eids = getter(base), getter(base + "&naming=EID")
    out = {}
    for sub in (SUB_OLD, SUB_NEW):
        key, found = f"_subtable_{sub}", {}
        for rid, rec in names.items():
            for row, cols in ((rec or {}).get(key) or {}).items():
                other = (((eids.get(rid) or {}).get(key)) or {}).get(row) or {}
                a = [(k, v) for k, v in cols.items() if not str(k).startswith("_")]
                b = [(k, v) for k, v in other.items() if not str(k).startswith("_")]
                if len(a) == len(b) and [v for _k, v in a] == [v for _k, v in b] and all(str(k).isdigit() for k, _v in b):
                    for (n, _v), (fid, _w) in zip(a, b):
                        if found.setdefault(n, fid) != fid:
                            raise RuntimeError("異動申請單的收入欄位對應不一致")
        lack = [c for c in SUB_COLS if c not in found]
        if lack:
            raise RuntimeError("查不到異動申請單的收入欄位：" + "、".join(lack))
        out[sub] = {c: found[c] for c in SUB_COLS}
    return out


def _after_rows(d, rec):
    """異動後收入列。錄音室製作費是成本，沿用原訂檔同平台＋秒數那列的值。"""
    cost = {(str(r.get("平台細項")), _g(r.get("秒數"))): r.get("製作成本") for r in _income_rows(rec)}
    keep = (1 - _num(d.現折pct)) * (1 - _num(d.退佣))
    return [{"類別": r.get("類別"), "業績年月": r.get("業績年月"), "平台細項": r.get("平台細項"), "平台檔數": r.get("平台檔數"),
             "秒數": r.get("秒數"), "錄音室製作費": cost.get((str(r.get("平台細項")), _g(r.get("秒數"))), "0"),
             "實收金額(未稅)": r.get("實收金額未稅"),
             "除佣金額(未稅)": f"{_num(r.get('實收金額未稅')) * keep * (0.3 if r.get('類別') == '交換' else 1):.0f}"} for r in d.收入明細]


def _after_main(d, rec):
    conv = str(rec.get("是否將除佣實收換為退佣%+現折%數") or "No")
    return {"付款條件": d.付款條件 or rec.get("付款條件"), "現折%": _g(d.現折pct), "退佣%+現折%": _g(_num(d.現折pct) + _num(d.退佣)),
            "收款日期": d.收款日期, "退佣": _g(d.退佣), "是否將除佣實收換為退佣%+現折%數": conv}


def form_tuples(item, d, ids, applicant, on=None):
    rec = item["rec"]
    p = [(ChgF.申請人, applicant), (ChgF.申請日期, f"{on or today():%Y/%m/%d}"), (ChgF.訂檔單號, item["no"])]
    p += [(fid, rec.get(n)) for n, fid in _OLD.items()] + [(_NEW[n], v) for n, v in _after_main(d, rec).items()]
    old = [{"錄音室製作費": r.get("製作成本"), "除佣金額(未稅)": r.get("除佣實收(未稅)"), **r} for r in _income_rows(rec)]
    subs = [(SUB_OLD, old)]
    if any(k == "收入明細" for k, _a, _b in item["diff"]):      # 收入沒變就照慣例留空
        subs.append((SUB_NEW, _after_rows(d, rec)))
    for sub, rows in subs:
        for n, r in enumerate(rows, 1):
            p += [(f"{ids[sub][c]}_-{n}", r.get(c)) for c in SUB_COLS]
    return [(k, str(x)) for k, v in p for x in (v if isinstance(v, (list, tuple)) else [v]) if x not in (None, "")]


def form_text(item, d):
    """整理好的異動內容（系統不能建單時給客服照抄）。"""
    out = [f"訂檔單號：{item['no']}", "── 異動後 ──"]
    out += [f"{k}：{v}" for k, v in _after_main(d, item["rec"]).items() if v not in (None, "")]
    if any(k == "收入明細" for k, _a, _b in item["diff"]):
        out += ["收入明細：" + "｜".join(f"{c} {r.get(c) if r.get(c) not in (None, '') else '0'}" for c in SUB_COLS) for r in _after_rows(d, item["rec"])]
    left = [f"{k}：{a or '空白'} → {b or '空白'}" for k, a, b in item["diff"] if k not in _ON_FORM]
    if left:
        out += ["── 申請單沒有欄位可放，請看新 CUE ──"] + left
    return "\n".join(out)


def _recent(no, on):
    import urllib.parse
    q = urllib.parse.quote(no)
    data = rf._get_json(f"{rf.form_url(FORM_CHANGE)}?api&v=3&where={ChgF.訂檔單號},eq,{q}")
    return {str(r) for r, x in data.items() if isinstance(x, dict) and str(x.get("訂檔單號")) == no
            and str(x.get("申請日期")) == f"{on:%Y/%m/%d}"}


def send_forms(snap, orders, items, *, applicant, files, manual=(), at="", creator=None, reader=None, getter=None, finder=None):
    """過期波段建立異動申請單。manual＝客服要自己到 Ragic 填的波段（只記錄，不建單）。
    回傳 {"changes": 要存進 snap["order_changes"] 的清單, "error": ""}；失敗就停，已建的會記下、重送不重複。"""
    from ragic_booking import write as rw
    creator, reader, finder = creator or rw.create_record_with_files, reader or rw.read_record, finder or _recent
    changes = list(snap.get("order_changes") or [])
    todo = [x for x in items if x["route"] == FORM and not x["sent"]]
    ids, on = None, today()
    att = {fid: files.get(k) for k, fid in (("cue", ChgF.訂檔CUE表), ("sign", ChgF.客戶回簽檔))}
    att = {k: v for k, v in att.items() if v and os.path.exists(v)}
    for x in todo:
        d = orders[x["wave"] - 1]
        row = {"wave": x["wave"], "order_no": x["no"], "sig": _sig(d), "after": amounts(d), "at": at, "by": applicant,
               "rid": "", "no": "", "sign": "", "manual": x["wave"] in manual}
        if not row["manual"]:
            try:
                ids = ids or sub_ids(getter)
                before = finder(x["no"], on)
                r = creator(FORM_CHANGE, form_tuples(x, d, ids, applicant, on), att)
                rid = str(r.rid or "")
                if not r.ok:      # 回錯誤但其實建好（訂檔、CUE號都發生過）→ 回頭找剛多出來的那張
                    rid = next(iter(sorted(finder(x["no"], on) - before)), "")
                    if not rid:
                        raise RuntimeError(str(r.error))
                rec = reader(FORM_CHANGE, rid) or {}
            except Exception as e:  # noqa: BLE001
                return {"changes": changes, "error": f"第 {x['wave']} 波訂檔異動申請單建立失敗：{e}"}
            row.update(rid=rid, no=str(rec.get("單號") or ""), sign=str(rec.get("Approval") or rec.get("簽核狀態") or ""))
        changes.append(row)
    return {"changes": changes, "error": ""}


def override(snap, wave):
    """過期異動的波段，原訂檔還是舊金額 → 發票申請單改用異動後的金額。沒有回 {}。"""
    hit = [c for c in snap.get("order_changes") or [] if c["wave"] == wave]
    return dict(hit[-1]["after"]) if hit else {}


def messages(changes):
    """異動申請單結果 → [(等級, 文字)]。"""
    out = []
    for c in changes or []:
        if c.get("manual"):
            out.append(("warning", f"第 {c['wave']} 波（{c['order_no']}）已過執行結束日，原訂檔沒有更新，請自行到 Ragic 填「訂檔異動申請單」"))
            continue
        name = f"訂檔異動申請單 {c['no'] or '#' + c['rid']}｜第 {c['wave']} 波 {c['order_no']}"
        out.append(("success", name + "｜原訂檔不更新，等簽核"))
        if c["sign"] not in ("P", "F"):
            out.append(("warning", f"{name} 還沒開始簽核，請到 Ragic 打開這張單按「開始簽核」：{rf.form_url(FORM_CHANGE, c['rid'])}"))
    return out

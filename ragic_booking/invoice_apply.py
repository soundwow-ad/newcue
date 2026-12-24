# -*- coding: utf-8 -*-
"""送出訂檔後建立 Ragic「發票申請單-V3」（forms4/31）。spec：docs/specs/回簽訂檔與發票申請.md §4。

- 每張單掛一張訂檔（訂檔單號）；內容取自 🧾 發票資訊，其餘照訂檔讀回的值明送（API 是否自動連動待實測）。
- 防重複：先查該訂檔在 Ragic 已有的申請單（退回 REJ 的不算）。內容相同＝上次其實建好了，沿用；不同＝人工已申請，擋下。
- 建單後讀回逐欄比對，不一致列出來，不自動改。
結果存 snap["invoice_apply"] = {"forms": [...], "error", "at", "by"}；重送只補還沒建好的。
"""
from __future__ import annotations

import os
import urllib.parse

import invoice_info as ii
import invoice_preview as ip
from ragic_booking import fields as rf

FORM_INVOICE = "forms4/31"
REJECTED = "REJ"
STARTED = ("P", "F")      # 簽核狀態：P＝簽核中、F＝已完成


class InvF:
    申請人 = "1015817"
    訂檔單號 = "1015819"
    訂檔CUE表 = "1015820"
    客戶回簽檔 = "1015821"
    客戶 = "1015822"
    產品名稱 = "1015823"
    付款條件 = "1015824"
    收款日期 = "1015825"
    平台 = "1015826"
    業務開發客戶 = "1015827"
    發票開立日 = "1015832"
    備註 = "1015833"
    統一編號 = "1015837"
    開立發票頭抬頭 = "1015838"
    開立發票統編 = "1015839"
    實收金額總計 = "1015843"
    除佣實收總計 = "1015844"
    開立二次發票 = "1015846"
    二次開立發票日 = "1015847"
    現折pct = "1015848"
    退佣 = "1015849"
    是否換算除佣實收 = "1015851"
    CUE = "1015869"
    開立公司 = "1015872"
    開立發票資料 = "1015876"


# 從訂檔讀回照送的欄位（訂檔欄名與發票單欄名相同）
_FROM_ORDER = {"客戶": InvF.客戶, "產品名稱": InvF.產品名稱, "付款條件": InvF.付款條件, "收款日期": InvF.收款日期,
               "平台": InvF.平台, "業務(開發客戶)": InvF.業務開發客戶, "實收金額總計(未稅)": InvF.實收金額總計,
               "除佣實收總計(未稅)": InvF.除佣實收總計, "現折%": InvF.現折pct, "退佣": InvF.退佣, "CUE": InvF.CUE,
               "是否將除佣實收換為退佣%+現折%數": InvF.是否換算除佣實收}
# 建單後讀回比對的欄位
_CHECK = {"訂檔單號": InvF.訂檔單號, "開立發票頭抬頭": InvF.開立發票頭抬頭, "開立發票統編": InvF.開立發票統編,
          "開立公司": InvF.開立公司, "發票開立日": InvF.發票開立日, "開立二次發票": InvF.開立二次發票,
          "二次開立發票日": InvF.二次開立發票日, "備註": InvF.備註, "實收金額總計(未稅)": InvF.實收金額總計,
          "現折%": InvF.現折pct, "退佣": InvF.退佣}
# 從訂檔帶來的欄位：建單後也核對（有送才比），抓 Ragic 自己連動成別的值
_CHECK_LINK = {n: _FROM_ORDER[n] for n in ("客戶", "產品名稱", "付款條件", "收款日期", "平台", "業務(開發客戶)",
                                          "除佣實收總計(未稅)", "CUE")} | {"統一編號": InvF.統一編號}
# 用來認出「上次其實建好了」的欄位
_SAME = ("開立發票頭抬頭", "開立發票統編", "開立公司", "發票開立日", "二次開立發票日", "備註")


def plan(snap, order_company=""):
    """要建的申請單 [{"key","label","wave","item","second"}]，wave 從 1 起。0 元的不建。
    分波＝各掛各波；製作費掛第 1 波（訂檔的製作收入列在那裡）；其餘掛第一個有金額的波段。"""
    by_wave = ii.input_of(snap)["mode"] == ii.BY_WAVE
    nets = ii.wave_nets(snap)
    first = next((i for i, n in enumerate(nets) if n), 0)
    out = []
    for i, (it, second) in enumerate(ip.forms(snap, order_company)):
        if not int(it["amount"] or 0) + int((second or {}).get("amount") or 0):
            continue
        wave = 0 if it["kind"] == "製作費" else (i if by_wave else first)
        label = "" if second else it["label"]
        out.append({"key": f"{i + 1}:{label}", "label": label, "wave": wave + 1, "item": it, "second": second})
    return out


def dated(form):
    """這張單的開立日都填了（分兩次開要兩個日期）。沒填的先不建，等補了再建。"""
    return bool(form["item"]["date"]) and (not form["second"] or bool(form["second"]["date"]))


def waiting(snap, order_company=""):
    """還沒建、而且在等開立日的申請單數。"""
    done = {f["key"] for f in (snap.get("invoice_apply") or {}).get("forms") or []}
    return len([f for f in plan(snap, order_company) if f["key"] not in done and not dated(f)])


def payload(form, order, *, applicant, remark, tax=""):
    """一張申請單的主表欄位 {欄位ID: 值}；order＝讀回的訂檔（欄名）。"""
    it, second = form["item"], form["second"]
    p = {InvF.申請人: applicant, InvF.訂檔單號: order.get("訂檔單號"), InvF.開立發票資料: "從訂檔",
         InvF.開立公司: it["company"], InvF.開立發票頭抬頭: it["title"], InvF.開立發票統編: it["tax"], InvF.統一編號: tax,
         InvF.發票開立日: ii.slash(it["date"]), InvF.備註: remark}
    if second:
        p[InvF.開立二次發票], p[InvF.二次開立發票日] = "待開立", ii.slash(second["date"])
    p.update({fid: order.get(name) for name, fid in _FROM_ORDER.items()})
    return {k: v for k, v in p.items() if v not in (None, "", [])}


def _tuples(p):
    return [(k, str(x)) for k, v in p.items() for x in (v if isinstance(v, (list, tuple)) else [v])]


def _norm(v, num=False):
    if isinstance(v, (list, tuple)):
        v = "、".join(sorted(str(x) for x in v))
    s = str(v if v is not None else "").replace("\r\n", "\n").replace("\r", "\n").strip()
    if num:
        try:
            return f"{float(s.replace(',', '') or 0):.4f}".rstrip("0").rstrip(".")
        except ValueError:
            pass
    return s


_NUM = ("實收金額總計(未稅)", "除佣實收總計(未稅)", "現折%", "退佣")   # 只有這幾欄當數字比；統編、日期照原文比


def compare(p, rec, linked=False):
    """送出的值 vs Ragic 讀回的值 → 不一致的欄位文字清單。"""
    out = []
    for name, fid in {**_CHECK, **({n: f for n, f in _CHECK_LINK.items() if p.get(f)} if linked else {})}.items():
        a, b = _norm(p.get(fid), name in _NUM), _norm(rec.get(name), name in _NUM)
        if a != b:
            out.append(f"{name}：送出「{a or '空白'}」，Ragic 是「{b or '空白'}」")
    return out


def _sig(snap, order_company=""):
    """申請內容指紋（張數、日期、金額、抬頭、公司、備註、各波金額）：送過之後有沒有再改。"""
    import hashlib
    import json
    body = [plan(snap, order_company), str(ii.input_of(snap)["remark"]).strip(), ii.wave_nets(snap)]
    return hashlib.md5(json.dumps(body, ensure_ascii=False, sort_keys=True, default=str).encode()).hexdigest()[:12]


def stale(snap, order_company=""):
    """已經建過申請單，但 CUE 金額或發票資訊後來又改了 → 提醒文字；沒有回空字串。"""
    ap = snap.get("invoice_apply") or {}
    if not ap.get("forms") or ap.get("sig") == _sig(snap, order_company):
        return ""
    return (f"已送出 {len(ap['forms'])} 張發票申請單後，CUE 金額或發票資訊又改過。申請單還沒跟著改，請從"
            "「CUE 管理 → 🔁 異動回簽 CUE」送出")


def find_existing(order_no):
    """這張訂檔在 Ragic 已有、未退回的申請單 {rid: 紀錄}。"""
    q = urllib.parse.quote(str(order_no))
    data = rf._get_json(f"{rf.form_url(FORM_INVOICE)}?api&v=3&where={InvF.訂檔單號},eq,{q}")
    return {str(r): x for r, x in data.items() if isinstance(x, dict) and str(x.get("訂檔單號", "")).strip() == str(order_no)
            and str(x.get("簽核狀態") or "") != REJECTED}


def _same(p, rec):
    return all(_norm(p.get(_CHECK[n])) == _norm(rec.get(n)) for n in _SAME)


def _result(form, rid, rec, p, note=""):
    return {"key": form["key"], "label": form["label"], "wave": form["wave"], "rid": str(rid),
            "no": str(rec.get("單號") or ""), "order_no": p.get(InvF.訂檔單號, ""), "date": p.get(InvF.發票開立日, ""),
            "diff": compare(p, rec, linked=True) if rec else ["讀不回申請單內容，請到 Ragic 確認"],
            "sign": str(rec.get("簽核狀態") or ""), "note": note}


def apply_all(snap, *, applicant, files=None, order_company="", remark_mark="", at="", creator=None, reader=None, finder=None):
    """建立還沒建好的申請單。files＝{"cue": 路徑, "sign": 路徑}。回傳要存進 snap["invoice_apply"] 的內容。
    先把所有訂檔查完再開始建：有人工申請過的就整批不建，避免建一半。"""
    from ragic_booking import write as rw
    creator, reader, finder = creator or rw.create_record_with_files, reader or rw.read_record, finder or find_existing
    prev = (snap.get("invoice_apply") or {}).get("forms") or []
    done = {f["key"]: f for f in prev}
    old = stale(snap, order_company)
    if old:
        return dict(snap["invoice_apply"], error=old)
    out = {"forms": list(prev), "error": "", "at": at, "by": applicant, "sig": _sig(snap, order_company)}
    todo = [f for f in plan(snap, order_company) if f["key"] not in done]
    out["wait"] = len([f for f in todo if not dated(f)])
    todo = [f for f in todo if dated(f)]
    if not todo:
        return out
    rids = {int(o["wave"]): str(o["rid"]) for o in (snap.get("booking") or {}).get("orders", []) if o.get("rid")}
    remark = remark_mark + str(ii.input_of(snap)["remark"] or "")
    tax = str((snap.get("customer") or {}).get("統編") or "")
    try:
        orders = {}
        for w in rids:
            orders[w] = reader(rf.FORM_ORDER, rids[w]) or {}
            if not orders[w].get("訂檔單號"):
                raise RuntimeError(f"讀不到第 {w} 波的訂檔單號")
        lost = [f["wave"] for f in todo if f["wave"] not in orders]
        if lost:
            raise RuntimeError(f"第 {lost[0]} 波還沒有訂檔")
        mine = {f["rid"] for f in prev}
        # 查這張 CUE 的所有波段，不只要掛單的那波：合開時人工可能申請在別波
        exist = {r: x for o in orders.values() for r, x in finder(o["訂檔單號"]).items() if r not in mine}
    except Exception as e:  # noqa: BLE001
        out["error"] = f"建立前檢查失敗：{e}"
        return out
    jobs = []
    for f in todo:
        p = payload(f, orders[f["wave"]], applicant=applicant, remark=remark, tax=tax)
        hit = next((r for r, x in exist.items() if str(x.get("訂檔單號")) == str(p[InvF.訂檔單號]) and _same(p, x)), None)
        if hit:
            out["forms"].append(_result(f, hit, exist.pop(hit), p, "Ragic 已有相同的申請單，沿用不重建"))
        else:
            jobs.append((f, p))
    if jobs and exist:
        out["error"] = ("Ragic 已有這張訂檔的發票申請單，沒有再建立，避免重複開票："
                        + "、".join(f"{x.get('單號') or '#' + r}（{x.get('訂檔單號')}，開立日 {x.get('發票開立日') or '空白'}）"
                                   for r, x in exist.items()))
        return out
    att = {fid: (files or {}).get(k) for k, fid in (("cue", InvF.訂檔CUE表), ("sign", InvF.客戶回簽檔))}
    for f, p in jobs:
        name = f"{f['label'] or '發票'}（第 {f['wave']} 波訂檔）"
        r = creator(FORM_INVOICE, _tuples(p), {k: v for k, v in att.items() if v and os.path.exists(v)})
        rid, note = r.rid, ""
        if not r.ok:
            # Ragic 回錯誤但可能其實建好了（訂檔、CUE號都發生過）→ 回頭找同內容的單
            known = {x["rid"] for x in out["forms"]}
            try:
                rid = next((i for i, x in finder(p[InvF.訂檔單號]).items() if i not in known and _same(p, x)), "")
            except Exception:  # noqa: BLE001
                rid = ""
            if not rid:
                out["error"] = f"{name}建立失敗：{r.error}"
                return out
            note = f"Ragic 回報「{str(r.error)[:80]}」，但申請單已建立"
        try:
            rec = reader(FORM_INVOICE, rid) or {}
        except Exception:  # noqa: BLE001
            rec = {}
        out["forms"].append(_result(f, rid, rec, p, note))
    return out


def pending(snap, order_company=""):
    """還沒建好的申請單數。"""
    done = {f["key"] for f in (snap.get("invoice_apply") or {}).get("forms") or []}
    return len([f for f in plan(snap, order_company) if f["key"] not in done])


def blanks(snap, order_company=""):
    """申請單必填但還空白的欄位（送訂檔前就擋，免得訂檔建好、發票才失敗）。開立日可以之後補，不在這裡擋。"""
    need = (("company", "開立公司"), ("title", "抬頭"), ("tax", "統編"))
    fs = plan(snap, order_company)
    return [f"發票資訊：{label}" for k, label in need if any(not str(f["item"][k] or "").strip() for f in fs)]


def missing(snap, order_company=""):
    """單獨送發票申請前的缺項（開立日另由 waiting 處理）。"""
    return list(dict.fromkeys(ii.missing(snap, ii.input_of(snap)) + blanks(snap, order_company)))


WAIT_HINT = "到「CUE 管理 → 🔁 異動回簽 CUE」填上開立日、勾「這次不用重新回簽」送出，就會一起補上"


def messages(res):
    """建立結果 → [(等級, 文字)]，等級 success／warning／error。"""
    out = []
    for f in (res or {}).get("forms") or []:
        name = f"{f['no'] or '#' + f['rid']}" + (f"（{f['label']}）" if f["label"] else "")
        out.append(("success", f"發票申請單 {name}｜訂檔 {f['order_no']}｜開立日 {f['date']}" + (f"｜{f['note']}" if f["note"] else "")))
        out += [("warning", f"{name}：{t}") for t in f.get("todo") or []]
        if f.get("notify"):
            out.append(("warning", f"{name} 之前已送簽，更新後簽核不會重來，請把這段貼給財務：「發票申請單 {f['no']} 已更改：{f['notify']}」"))
        if f["diff"] and not f.get("todo"):
            out.append(("warning", f"{name} 跟發票資訊不一致，請到 Ragic 核對：" + "；".join(f["diff"])))
        if f.get("opened"):
            out.append(("success", f"{name} 財務已開立發票：{f['opened']}"))
        elif f["sign"] == REJECTED:
            out.append(("warning", f"{name} 已被退回，請到 Ragic 處理：{rf.form_url(FORM_INVOICE, f['rid'])}"))
        elif f["sign"] not in STARTED:
            out.append(("warning", f"{name} 還沒開始簽核，請到 Ragic 打開這張單按「開始簽核」：{rf.form_url(FORM_INVOICE, f['rid'])}"))
    if (res or {}).get("wait"):
        out.append(("warning", f"還有 {res['wait']} 張發票沒填開立日，還沒建立發票申請單。{WAIT_HINT}。"))
    if (res or {}).get("error"):
        out.append(("error", "發票申請要處理：" + res["error"] + "。（訂檔已建立，不用重送訂檔）"))
    return out

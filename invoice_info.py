# -*- coding: utf-8 -*-
"""發票資訊（第 2 階段）：業務出 CUE 時填，存進快照 snap["invoice"]，訂檔與發票申請直接帶用。
spec：docs/specs/回簽訂檔與發票申請.md §2。只供內部，不印在 CUE 上。純計算，畫面在 invoice_ui.py。

snap["invoice"] = {"input": 業務填的內容, "items": [每張發票], "remark": 發票申請單備註全文}
金額一律未稅；日期一律 "YYYY-MM-DD" 字串，空白＝還沒填。
"""
from datetime import date

ONE, TWICE, BY_WAVE, CUSTOM = "開一張", "分兩次開", "分波開立", "自訂多張"
MERGED = "各波合開一張"
NO_DISC, NET_OF_DISC, FULL = "沒有現折", "扣現折後開", "開全額"
DISC_CHOICES = [NO_DISC, NET_OF_DISC, FULL]
PROD_APART, PROD_TOGETHER = "另開一張製作費發票", "跟託播開在同一張"
PENCIL, PRINTED, NO_NOTE = "鉛筆備註", "印在發票上", "不用備註"
NOTE_CHOICES = [PENCIL, PRINTED, NO_NOTE]
KIND_CHOICES = ["不指定", "電子發票", "紙本發票"]
MAX_ITEMS = 6

# 訂檔公司 → 發票開立公司全名（近期 154 筆有 151 筆照這個對應）；須與 Ragic 選項完全一致
COMPANY_FULL = {"東吳": "東吳廣告股份有限公司", "鉑霖": "鉑霖行動行銷有限公司", "聲活": "聲活數位科技股份有限公司",
                "錄音室": "聲活數位科技股份有限公司", "聲活(采藝)": "聲活數位科技股份有限公司"}
COMPANIES = ["東吳廣告股份有限公司", "鉑霖行動行銷有限公司", "聲活數位科技股份有限公司"]


def _rhu(x):
    return int(x + 0.5) if x >= 0 else -int(-x + 0.5)


def _iso(v):
    """date／{"__date__"}／"2027/02/12"／"2027-02-12" → "2027-02-12"；空白或看不懂回空字串。"""
    if isinstance(v, dict):
        v = v.get("__date__")
    if isinstance(v, date):
        return v.strftime("%Y-%m-%d")
    try:
        return date.fromisoformat(str(v or "").strip().replace("/", "-")[:10]).isoformat()
    except ValueError:
        return ""


def slash(iso):
    return (iso or "").replace("-", "/")


def rate_pct(v):
    """客戶主檔現折（"0.02"／"2%"／"2"）→ 百分比數字 2.0。"""
    from ragic_booking.order_from_cue import pct
    try:
        return round(float(pct(v) or 0) * 100, 4)
    except ValueError:
        return 0.0


def master_disc(snap):
    """上次訂檔填的現折優先，其次客戶主檔；百分比。"""
    last = ((snap.get("review") or {}).get("params") or {}).get("現折")
    return rate_pct(last) or rate_pct((snap.get("customer") or {}).get("現折"))


def modes(snap):
    return [MERGED, BY_WAVE, CUSTOM] if len(snap.get("waves", [])) > 1 else [ONE, TWICE, CUSTOM]


def default_input(snap):
    """還沒填過時的預設。舊存檔（送過訂檔）的開立日沿用上次送出的。"""
    d = ((snap.get("review") or {}).get("params") or {}).get("發票開立日")
    first = _iso(d[0] if isinstance(d, list) and d else d)
    rate = master_disc(snap)
    return {"mode": modes(snap)[0], "dates": [first] if first else [], "amounts": [], "titles": [], "taxes": [],
            "count": 2, "disc": "" if rate else NO_DISC, "rate": rate, "company": "", "title": "", "tax": "",
            "prod": PROD_APART, "prod_date": "", "prod_company": "", "kind": KIND_CHOICES[0],
            "note_how": PENCIL, "note": "", "finance": ""}


def input_of(snap):
    """目前的填寫內容；舊存檔沒有＝預設。缺的欄位補預設，避免日後加欄位時舊資料出錯。"""
    got = ((snap or {}).get("invoice") or {}).get("input") or {}
    return dict(default_input(snap or {}), **got)


def changed(old, new):
    """發票資訊有沒有改（只比業務填的內容；金額隨 CUE 走，CUE 改了本來就算異動）。"""
    if "invoice" not in new:
        return False
    return input_of(old) != input_of(new)


# ---------------------------------------------------------------- 金額
def wave_nets(snap):
    return [sum(int(r.get("net") or 0) for r in w.get("rows", [])) for w in snap.get("waves", [])]


def prod_cost(snap):
    return int((snap.get("header") or {}).get("prod_cost") or 0)


def payable(amount, inp):
    """託播應開金額：選「扣現折後開」才扣。"""
    return _rhu(amount * (1 - float(inp.get("rate") or 0) / 100)) if inp.get("disc") == NET_OF_DISC else int(amount)


def expected_total(snap, inp):
    """應開總額（未稅）＝託播（視選擇扣現折）＋製作費（不扣現折）。分波時逐波扣再加總，與各張發票一致。"""
    nets = wave_nets(snap)
    media = sum(payable(n, inp) for n in nets) if inp["mode"] == BY_WAVE else payable(sum(nets), inp)
    return media + prod_cost(snap)


def _at(seq, i, default=""):
    return seq[i] if i < len(seq) and seq[i] not in (None, "") else default


def build_items(snap, inp):
    """每張發票：{"label","date","amount","title","tax","company","kind"}；amount None＝還沒填。"""
    mode, nets, prod = inp["mode"], wave_nets(snap), prod_cost(snap)
    apart = bool(prod) and inp["prod"] == PROD_APART
    media = expected_total(snap, inp) - prod
    extra = 0 if apart else prod          # 同張：製作費併進第一張
    base = {"title": inp["title"], "tax": inp["tax"], "company": inp["company"], "kind": "託播"}

    def item(label, i, amount, **kw):
        return dict(base, label=label, date=_at(inp["dates"], i), amount=amount, **kw)

    if mode == TWICE:
        a = _at(inp["amounts"], 0, None)
        out = [item("第1次", 0, a), item("第2次", 1, None if a is None else media + extra - int(a))]
    elif mode == BY_WAVE:
        out = [item(f"第{i + 1}波", i, payable(n, inp) + (extra if i == 0 else 0)) for i, n in enumerate(nets)]
    elif mode == CUSTOM:
        out = [item(f"第{i + 1}張", i, _at(inp["amounts"], i, None)) for i in range(int(inp["count"]))]
        for i, it in enumerate(out):
            it["title"], it["tax"] = _at(inp["titles"], i, inp["title"]), _at(inp["taxes"], i, inp["tax"])
    else:
        out = [item("", 0, media + extra)]
    if apart:
        out.append(dict(base, label="製作費", date=inp["prod_date"] or _at(inp["dates"], 0), amount=prod,
                        company=inp["prod_company"] or inp["company"], kind="製作費"))
    return out


def order_disc(inp):
    """訂檔「現折%」欄（小數字串）：沒有現折＝"0"。"""
    return "0" if inp["disc"] == NO_DISC else f"{float(inp.get('rate') or 0) / 100:g}"


def order_gap(snap, orders, inp):
    """訂檔收入列被改過（加列、改金額、健康視未進訂檔）時，實收會跟發票依據的 CUE 金額不同 → 提醒文字。"""
    got = sum(int(float(r.get("實收金額未稅") or 0)) for d in orders for r in d.收入明細)
    want = sum(wave_nets(snap)) + prod_cost(snap)
    if got == want:
        return ""
    return f"訂檔實收合計 {got:,}，跟發票依據的 CUE 金額 {want:,} 不同，發票會照 CUE 金額開，請確認"


def order_dates(snap, inp):
    """各波訂檔「發票開立日(業務)」：分波＝各自的日期，其餘＝第一張的日期。格式 YYYY/MM/DD。"""
    n = len(snap.get("waves", []))
    if inp["mode"] == BY_WAVE:
        return [slash(_at(inp["dates"], i)) for i in range(n)]
    return [slash(_at(inp["dates"], 0))] * n


def company_full(inp, order_company):
    return inp.get("company") or COMPANY_FULL.get(order_company, "")


# ---------------------------------------------------------------- 備註
def default_note(snap):
    """「走期 個案名」，例 1201-1215 大腸癌防治。"""
    ws = [w for w in snap.get("waves", []) if _iso(w.get("start"))]
    span = ""
    if ws:
        a, b = min(_iso(w["start"]) for w in ws), max(_iso(w.get("end")) or _iso(w["start"]) for w in ws)
        span = f"{a[5:7]}{a[8:]}-{b[5:7]}{b[8:]}"
    return f"{span} {(snap.get('header') or {}).get('product') or ''}".strip()


def remark(snap, inp, items=None):
    """發票申請單「備註」全文。單子沒有應開金額欄，所以金額固定放最前面，避免財務照訂檔全額開。"""
    items = build_items(snap, inp) if items is None else items
    if inp["disc"] == NET_OF_DISC:
        how = f"已扣現折 {float(inp['rate'] or 0):g}%"
    elif inp["disc"] == FULL:
        how = f"有現折 {float(inp['rate'] or 0):g}%，開全額不扣"
    else:
        how = "" if inp["disc"] == NO_DISC else "現折開立方式未選，金額未定"
    lines, multi = [], len(items) > 1
    for i, it in enumerate(items, 1):
        amt = "（金額未填）" if it["amount"] is None else f"{int(it['amount']):,}"
        note = "，".join(x for x in ("未稅", "製作費不扣現折" if it["kind"] == "製作費" and how else
                                    "" if it["kind"] == "製作費" else how) if x)
        head = f"【應開 {i}/{len(items)}】" if multi else "【應開】"
        who = "".join(f"｜{k} {v}" for k, v in (("抬頭", it["title"]), ("統編", it["tax"])) if v)
        if it["kind"] == "製作費" and it["company"] and it["company"] != inp["company"]:
            who += f"｜開立公司 {it['company']}"
        lines.append(f"{head}{slash(it['date']) or '（日期未填）'} 開 {amt}（{note}）"
                     + (f" {it['label']}" if it["label"] else "") + who)
    if inp["mode"] == MERGED:
        lines.append(f"【合開】共 {len(snap.get('waves', []))} 波合開一張，請勿分波重複開立")
    if inp["kind"] != KIND_CHOICES[0]:
        lines.append(f"【類型】{inp['kind']}")
    if inp["note_how"] != NO_NOTE:
        text = inp["note"].strip() or default_note(snap)
        if text:
            lines.append(("【鉛筆備註】" if inp["note_how"] == PENCIL else "【印在發票上】") + text)
    if inp["finance"].strip():
        lines.append("【給財務】" + inp["finance"].strip())
    return "\n".join(lines)


# ---------------------------------------------------------------- 檢查
def missing(snap, inp):
    """送出訂檔前的缺項（出 CUE 階段可留空）。第一張／各波的開立日由訂檔必填檢查列出，這裡不重複。"""
    out = []
    rate = rate_pct((snap.get("customer") or {}).get("現折"))
    if inp["disc"] not in DISC_CHOICES:
        out.append("現折開立方式（扣現折後開／開全額）")
    elif inp["disc"] == NO_DISC and rate:
        out.append(f"現折開立方式（客戶有現折 {rate:g}%，請選扣現折後開或開全額）")
    elif inp["disc"] != NO_DISC and not float(inp["rate"] or 0):
        out.append("現折 %")
    if inp["mode"] not in modes(snap):
        out.append("發票張數（波段數改過，請重選）")
        return [f"發票資訊：{x}" for x in out]
    items = build_items(snap, inp)
    for i, it in enumerate(items):
        if not it["date"] and i and inp["mode"] != BY_WAVE and it["kind"] != "製作費":
            out.append(f"{it['label']}開立日")
        if it["amount"] is None:
            out.append(f"{it['label']}金額")
        elif int(it["amount"]) <= 0 and inp["mode"] in (TWICE, CUSTOM) and it["kind"] != "製作費":
            out.append(f"{it['label']}金額要大於 0")
        if it["tax"] and not (it["tax"].isdigit() and len(it["tax"]) == 8):
            out.append(f"{it['label']}統編要 8 碼數字")
    if inp["mode"] == CUSTOM and all(it["amount"] is not None for it in items):
        total, want = sum(int(it["amount"]) for it in items), expected_total(snap, inp)
        if total != want:
            out.append(f"各張合計 {total:,} 要等於應開總額 {want:,}")
    return [f"發票資訊：{x}" for x in dict.fromkeys(out)]


def pack(snap, inp):
    """組成要存進快照的內容。"""
    items = build_items(snap, inp)
    return {"input": inp, "items": items, "remark": remark(snap, inp, items)}

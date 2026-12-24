# -*- coding: utf-8 -*-
"""送出訂檔前的核對清單、客服身分、客戶主檔缺項提醒（第 3 階段；spec docs/specs/回簽訂檔與發票申請.md §3）。"""
import hashlib
from html import escape

import streamlit as st


# ---------------------------------------------------------------- 身分
def service_groups(raw):
    """Secrets RAGIC_SERVICE_GROUPS（逗號分隔的 Ragic 群組名）；沒設＝群組名含「客服」。"""
    return [x.strip().lower() for x in str(raw or "").replace("，", ",").split(",") if x.strip()]


def is_service(user, raw=""):
    """客服：依登入者的 Ragic 群組判斷，不維護名單（客服輪班，誰值班都要能處理全部案件）。"""
    groups = [str(g).strip().lower() for g in (user or {}).get("groups") or []]
    want = service_groups(raw)
    return any(g in want for g in groups) if want else any("客服" in g for g in groups)


# ---------------------------------------------------------------- 客戶主檔缺項
def customer_gaps(cust):
    """帶入的客戶缺哪些會擋訂檔的主檔欄位。"""
    need = (("主管", "主管"), ("類別", "客戶類別"), ("業務", "業務"))
    return [label for k, label in need if not (cust or {}).get(k)] if (cust or {}).get("編號") else []


def customer_warning(cust):
    gaps = customer_gaps(cust)
    if gaps:
        st.warning(f"⚠️ 客戶 {cust['編號']} 的 Ragic 主檔缺：{'、'.join(gaps)}。CUE 可以先做，"
                   "請先到 Ragic 客戶表補上再重新帶入，不然客戶回簽後會卡在申請 CUE號／送出訂檔。")
    import invoice_info as ii
    if (cust or {}).get("編號") and not ii.tax_ok(cust.get("統編")):      # 主檔約 16% 是「-」「_」等代用值
        st.warning(f"⚠️ 客戶 {cust['編號']} 的 Ragic 主檔統編是「{cust.get('統編') or '空白'}」，不能開發票。"
                   "請跟客戶要正確統編，填在「🧾 發票資訊」。")


# ---------------------------------------------------------------- 核對清單
def _txt(v):
    return "、".join(str(x) for x in v) if isinstance(v, (list, tuple)) else str(v or "")


def _pct(v):
    from ragic_booking.order_from_cue import pct
    try:
        return round(float(pct(v) or 0) * 100, 4)
    except ValueError:
        return 0.0


def rows(snap, od, *, version, sender, sign, dirty=False):
    """核對清單 [(項目, 內容, 提醒)]。內容取自真正會送出的訂檔（od["orders"]），不另外計算。"""
    import invoice_info as ii
    import invoice_preview as ip
    cust, orders, p = snap.get("customer") or {}, od.get("orders") or [], od.get("params") or {}
    owner = (snap.get("owner") or {}).get("name", "")
    out = [("CUE 版本", f"{snap.get('save_no') or '（尚未存檔）'}　{version}",
            "CUE 有改過還沒存檔，可能跟客戶簽的不一樣" if dirty else "")]
    out += [("回簽檔", sign, ""), ("客戶", f"{cust.get('編號', '')} {cust.get('名稱', '')}".strip(), ""),
            ("產品", _txt(orders[0].產品名稱) if orders else "", ""),
            ("業務／送出人", f"{_txt(cust.get('業務')) or owner or '—'}／{sender}", "")]
    from ragic_booking import order_from_cue as oc
    spots = net = 0
    health = bool(orders) and all(d.平台 == [oc.HEALTH] for d in orders)
    unit = "次曝光" if health else "檔"
    for d in orders:
        n = sum(int(float(r.get("實收金額未稅") or 0)) for r in d.收入明細)
        c = int(float(str(d.CUE表總檔數 or 0).replace(",", "")))
        extra = oc.filler_count(d)   # 手推車、混排健康視在 Ragic 各佔 1，不是檔次
        c -= extra
        spots, net = spots + c, net + n
        note = f"（Ragic 總檔數 {c + extra:,}，多 {extra} 是手推車／健康視）" if extra else ""
        out.append((f"第{d.波段}波" if len(orders) > 1 else "走期／平台",
                    f"{d.執行開始日期}～{d.執行結束日期}｜{_txt(d.平台)}｜{_txt(d.CUE表秒數)}秒｜{c:,} {unit}{note}｜{n:,} 元", ""))
    if len(orders) > 1:
        out.append(("合計", f"{spots:,} {unit}｜{net:,} 元（未稅）", ""))
    inp = ii.input_of(snap)
    disc, reb = _pct(p.get("現折")), _pct(p.get("退佣"))
    diff = lambda a, b: "跟客戶主檔不同（主檔 " + b + "）" if a != b else ""   # noqa: E731
    cs_now, cs_def = _txt(p.get("客服")), _txt(cust.get("客服"))
    out += [("公司／類別", f"{p.get('公司') or '—'}／{p.get('類別') or '—'}", ""),
            ("現折", f"{disc:g}%" + (f"（{inp['disc']}）" if disc else ""), diff(f"{disc:g}%", f"{_pct(cust.get('現折')):g}%")),
            ("退佣", f"{reb:g}%", diff(f"{reb:g}%", f"{_pct(cust.get('退佣')):g}%")),
            ("客服", cs_now or "—", diff(cs_now, cs_def) if cs_def else ""),
            ("播證名稱", "、".join(dict.fromkeys(_txt(d.電台播證開立名稱) for d in orders)), ""),
            ("收款日期", "、".join(dict.fromkeys(_txt(d.收款日期) for d in orders)), "")]
    items = ip.resolved_items(snap, p.get("公司") or "")
    for i, it in enumerate(items, 1):
        amt = "未填" if it["amount"] is None else f"{int(it['amount']):,}"
        out.append((f"發票 {i}/{len(items)}", f"{ii.slash(it['date']) or '未填'} 開 {amt}（未稅）"
                    f"{'｜' + it['label'] if it['label'] else ''}｜{it['title']}｜{it['tax']}｜{it['company']}", ""))
    out.append(("發票備註", inp["remark"].strip() or "（空白）", ""))
    return out


def confirm(rws, key_prefix):
    """畫出核對清單＋勾選；內容一變就要重新勾。回傳是否已核對。"""
    st.markdown("#### ✅ 送出前核對（請對照客戶回簽的 CUE）")
    html = ["<table style='border-collapse:collapse;width:100%;font-size:14px'>"]
    for k, v, warn in rws:
        bg = "background:#fff6d6;" if warn else ""
        html.append(f"<tr style='{bg}'><td style='border:1px solid #ddd;padding:5px 8px;width:130px;font-weight:600'>{escape(k)}</td>"
                    f"<td style='border:1px solid #ddd;padding:5px 8px;white-space:pre-wrap'>{escape(v)}"
                    + (f"<br><b>⚠️ {escape(warn)}</b>" if warn else "") + "</td></tr>")
    st.html("".join(html) + "</table>")
    sig = hashlib.md5(repr(rws).encode()).hexdigest()[:10]
    return st.checkbox("我已核對以上內容，跟客戶回簽的 CUE 一致", key=f"{key_prefix}_chk_{sig}")

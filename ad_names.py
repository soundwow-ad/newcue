# -*- coding: utf-8 -*-
"""廣告名稱切換／複製客戶建新產品（spec docs/specs/廣告名稱切換與複製客戶.md）。
純邏輯：不碰 Streamlit、不連 Ragic，方便測試。"""
from datetime import datetime

NEW_OPTION = "＋ 新的廣告名稱"


def _norm(s):
    return "".join(str(s or "").split())


def siblings(sel, found):
    """同一客戶（同統編；沒統編時同客戶名稱）在 Ragic 的各筆產品，依產品名稱去重。
    sel 一定在結果裡（搜尋漏掉時補回），排第一。回傳客戶 dict 清單。"""
    tax = _norm(sel.get("統編"))
    name = _norm(sel.get("名稱"))

    def same(c):
        return _norm(c.get("統編")) == tax if tax else _norm(c.get("名稱")) == name

    out, seen = [sel], {_norm(sel.get("產品"))}
    for c in found or []:
        p = _norm(c.get("產品"))
        if p and p not in seen and same(c):
            seen.add(p)
            out.append(c)
    return out[:1] + sorted(out[1:], key=lambda c: str(c.get("產品") or ""))


def _s(raw, k):
    v = raw.get(k, "")
    if isinstance(v, list):
        return "、".join(str(x) for x in v)
    return str(v or "").strip()


def _l(raw, k):
    v = raw.get(k, "")
    if isinstance(v, list):
        return [str(x).strip() for x in v if str(x).strip()]
    return [str(v).strip()] if str(v or "").strip() else []


def _d(raw, k):
    s = _s(raw, k)
    for fmt in ("%Y/%m/%d", "%Y-%m-%d"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            pass
    return None


def file_value(raw):
    """工商登記公示資料欄的值（Ragic 格式「hash@檔名」）；沒有回空字串。"""
    v = raw.get("工商登記公示資料", "")
    if isinstance(v, list):
        v = v[0] if v else ""
    return str(v or "").strip()


def file_name(fv):
    return fv.split("@", 1)[1] if "@" in fv else fv


def prefill_from_raw(raw, product):
    """Ragic 客戶原始紀錄（中文欄名）→ 「新增客戶」表單預填值（key 對應 render_new_customer 的欄位）。"""
    return {
        "name": _s(raw, "客戶名稱"), "tax": _s(raw, "統一編號"), "product": str(product or "").strip(),
        "cat": _s(raw, "客戶類別"), "industry": _s(raw, "產業別"), "amount": _s(raw, "初次託播金額"),
        "sales": (_l(raw, "業務") or [""])[0], "manager": _s(raw, "主管"), "cs": _l(raw, "客服"),
        "terms": _s(raw, "付款條件"), "paymethod": _l(raw, "付款方式"),
        "disc": _s(raw, "現折%"), "rebate": _s(raw, "退佣%") or "0",
        "contact": _s(raw, "承辦人"), "title": _s(raw, "職稱"), "phone": _s(raw, "專線/分機"),
        "email": _s(raw, "電子郵件信箱") or _s(raw, "電子郵件"),
        "ar": _s(raw, "帳款聯絡人"), "ar_phone": _s(raw, "專線/分機2"), "addr": _s(raw, "通訊地址"),
        "close": _d(raw, "每月結帳日"), "bill": _d(raw, "每月請款日"),
        "note": _s(raw, "客戶重要注意事項") or "無",
        "file": file_value(raw),
    }


__all__ = ["NEW_OPTION", "siblings", "prefill_from_raw", "file_value", "file_name"]

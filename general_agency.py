"""一般CUE 選 2008／凱絡格式（2026-12-23 Jonathan；spec docs/specs/一般CUE_2008凱絡格式.md）。

報價照一般CUE（預算→檔次、回饋、定價、專案價都和東吳／聲活／鉑霖一樣），只把版面換成
2008傳媒／凱絡的代理商表格（agency_excel.generate_agency_excel）。代理商CUE 那邊是統一個案專用，
有凌晨補償、專案回饋 40%、代理商牌價、AC，這裡都不套。

平台：全家廣播、新鮮視（都只能買全省，單區會和統一商品二衝突）、萬家福．樂家康。
健康視、手推車不在代理商版面內，略過並提醒。
獨立新模組：Streamlit Cloud 推版後新模組必定重新載入。
"""
from datetime import timedelta

import agency_cue as ac
import row_net

FORMATS = ("2008傳媒", "凱絡")
LABEL = {"2008傳媒": "2008", "凱絡": "凱絡"}
MEDIA = ("全家廣播", "新鮮視", "家樂福")
NATIONAL_ONLY = ("全家廣播", "新鮮視")
PLATFORM = {"全家廣播": ac.PLATFORM_FAMILY, "新鮮視": "新鮮視", "家樂福": ac.PLATFORM_WJF}
_FV_LABELS = {
    "2008傳媒": ("全省【全家便利商店】\n(新鮮視)", "全省"),
    "凱絡": ("全台 全家便利商店\n(新鮮視)", "全省\n全家便利商店"),
}
FREE_FLAGS = row_net.FREE_FLAGS
AGENCY_PRICED = ("全家廣播", "家樂福")   # 代理商價格表只有全家企頻、萬家福；新鮮視沿用一般CUE 定價


def _agency_pricing():
    """代理商牌價（設定檔 AgencyPricing 分頁）；讀不到用 config 內建表。"""
    try:
        import config
        from data_loader import load_agency_pricing_from_cloud
        return load_agency_pricing_from_cloud(config.GSHEET_SHARE_URL)
    except Exception:
        return None


def _num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def is_agency_format(fmt):
    return fmt in FORMATS


def config_problems(config):
    """全家廣播／新鮮視只能買全省。回傳要提醒的文字（空＝沒問題）。"""
    out = []
    for m in NATIONAL_ONLY:
        c = (config or {}).get(m)
        if c and not c.get("is_national"):
            name = "全家廣播" if m == "全家廣播" else "新鮮視"
            out.append(f"{name}只能買全省（單區會和統一商品二衝突），請勾「全省聯播」。")
    return out


def skipped_media(rows):
    """代理商版面放不下的平台（健康視、手推車…）。"""
    seen = []
    for r in rows:
        m = r.get("media")
        if m not in MEDIA and m not in seen:
            seen.append(m)
    return seen


def _free_label(r):
    v = r.get("pkg_display")
    return v if isinstance(v, str) and v else "回饋"


def _labels(agency, media, row):
    if media == "全家廣播":
        return ac._labels(agency, "family")
    if media == "新鮮視":
        lab, reg = _FV_LABELS.get(agency, _FV_LABELS["2008傳媒"])
        return lab, reg, row.get("daypart") or ""
    sup = "超市" in str(row.get("region") or "")
    return ac._labels(agency, "super" if sup else "mag")


def build_model(agency, rows, total_net, start_date, end_date, client_name="", product_name="",
                remarks=None, prod_cost=0, campaign=""):
    """一般CUE rows → 代理商 CUE model。total_net＝CUE 專案價合計（未稅，不含製作費）。"""
    rows = [r for r in rows if r.get("media") in MEDIA]
    alloc = row_net.apply(rows, total_net)          # 每列（全省一包）分到的實收，同一般CUE 版面
    material = ac.minus_business_days(start_date, 5)
    sheets, order = {}, []
    for orig, r in zip(rows, alloc):
        media, sec = r["media"], int(r.get("seconds") or 0)
        key = (media, sec)
        if key not in sheets:
            sheets[key] = {"platform": PLATFORM[media], "seconds": sec, "budget": 0, "is_rebate_wave": False,
                           "rows": [], "_groups": {}}
            order.append(key)
        sh = sheets[key]
        free = any(r.get(f) for f in FREE_FLAGS)
        sup = media == "家樂福" and "超市" in str(r.get("region") or "")
        # 全家廣播／新鮮視全省：各區列是同一份全省檔次 → 併成一列（同類型＋同標示為一組）
        if media in NATIONAL_ONLY:
            gk = ("free", _free_label(r)) if free else ("main",)
        else:
            gk = (r.get("region"), _free_label(r) if free else "main")
        g = sh["_groups"].get(gk)
        if g is None:
            lab, reg, dp = _labels(agency, media, r)
            if free:
                kind = ac.KIND_SUPER_REBATE if sup else ac.KIND_REBATE
            else:
                kind = ac.KIND_SUPER if sup else ac.KIND_MAIN
            g = {"kind": kind, "media_label": lab, "region_label": reg, "daypart": dp, "seconds": sec,
                 "spots": int(r.get("spots") or 0), "schedule": list(r.get("schedule") or []) or None,
                 "list_total": 0, "net": 0, "free": free, "label": _free_label(r) if free else "",
                 "pkg_seen": set(), "material": material if not sh["rows"] else ""}
            sh["_groups"][gk] = g
            sh["rows"].append(g)
        # 定價、實收累加（全省一包只算一次）
        if orig.get("is_pkg_member") and _num(orig.get("nat_pkg_display")):
            pk = orig.get("nat_pkg_display")
            if pk not in g["pkg_seen"]:
                g["pkg_seen"].add(pk)
                g["list_total"] += int(pk)
                if not free and _num(r.get("nat_pkg_display")):
                    g["net"] += int(r["nat_pkg_display"])
        else:
            if _num(orig.get("rate_display")):
                g["list_total"] += int(orig["rate_display"])
            if not free and _num(r.get("pkg_display")):
                g["net"] += int(r["pkg_display"])
    pricing = _agency_pricing()
    out_sheets = []
    for i, key in enumerate(order):
        sh = sheets[key]
        rows_out, net_sum = [], 0
        for k, g in enumerate(sh["rows"]):
            spots = g["spots"]
            if g["free"]:
                net_disp = g["label"]
            elif g["kind"] == ac.KIND_SUPER:
                net_disp = ac.NET_ON_MAG
            else:
                net_disp = g["net"]
                net_sum += g["net"]
            list_per = int(round(g["list_total"] / spots)) if spots and g["list_total"] else 0
            if key[0] in AGENCY_PRICED:        # 12-23 Jonathan：定價照代理商牌價（同代理商CUE），專案價照一般CUE
                list_per = ac.get_agency_list_price(agency, PLATFORM[key[0]], g["seconds"], pricing)
                g["list_total"] = 0 if g["kind"] in (ac.KIND_SUPER, ac.KIND_SUPER_REBATE) else list_per * spots
            show_label = g["media_label"] if (k == 0 or key[0] == "家樂福") else ""
            row = ac._new_row(g["kind"], show_label, g["region_label"], g["daypart"], g["seconds"], spots,
                              g["schedule"], list_per=list_per, list_total=g["list_total"],
                              market_per=list_per, uni_per=list_per, uni_total=g["list_total"],
                              net_display=net_disp, material=g["material"])
            row["list_per"] = list_per if (key[0] in AGENCY_PRICED or (list_per and list_per * spots == g["list_total"])) else 0
            if g["kind"] == ac.KIND_SUPER:
                row["uni_show"] = ""                       # 超市計價於量販
            else:
                row["uni_show"] = int(round(g["net"] / spots)) if spots and not g["free"] else "-"
            rows_out.append(row)
        prod = int(prod_cost or 0) if i == 0 else 0
        out_sheets.append({"platform": sh["platform"], "seconds": sh["seconds"], "budget": net_sum,
                           "is_rebate_wave": False, "rows": rows_out, "fees": fees(agency, net_sum, prod)})
    return {
        "agency": agency, "client_name": client_name, "product_name": product_name, "campaign": campaign,
        "start_date": start_date, "end_date": end_date, "budget_total": int(total_net),
        "material_due": material, "payment_note": ac.default_payment_note(start_date, end_date, int(total_net)),
        "remarks": list(remarks) if remarks is not None else agency_remarks(agency, start_date),
        "sheets": out_sheets, "logs": [], "general": True,
        "carat_uni_head": "專案價\n(檔/Net)",
    }


def agency_remarks(agency, start_date):
    """備註、請款說明完全比照代理商CUE（12-23 Jonathan）；凱絡簽回期限同代理商CUE 預設＝開始日前 3 天。"""
    sign = start_date - timedelta(days=3) if agency == "凱絡" else None
    return ac.default_remarks(agency, sign)


def fees(agency, net, prod=0):
    """費用區：照一般CUE，不收 AC；製作費放第一張表並一起課稅。"""
    base = int(net) + int(prod or 0)
    tax = ac.rhu(base * 0.05)
    if agency == "凱絡":
        return {"type": "carat", "subtotal": int(net), "ac_free": True, "ac": 0, "vat": tax,
                "grand": base + tax, "prod": int(prod or 0), "no_ac": True}
    return {"type": "2008", "budget_net": int(net), "ac_pct": 0, "ac": 0, "tax": tax, "total": base + tax,
            "prod": int(prod or 0), "no_ac": True}

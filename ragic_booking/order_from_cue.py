"""CUE 快照 → CUE號申請／訂檔草稿（第 4 期資料轉換；只組資料，不送出）。

對照 Ragic 訂檔表（forms12/17）實際用法（2026-10-13 讀 300 筆統計）：
- 收入子表一個平台一列：平台細項多寫平台層級「全家企頻／新鮮視／家樂福企頻」，製作費另一列「製作收入」；
  未見同平台依月份拆列 → 業績年月取該波開始月。
- 收入類別值：商品／公家／交換／統一（預設商品，交換合約＝交換）。
- 公司值：東吳／聲活／鉑霖／錄音室／聲活(采藝) → 預設取 CUE 格式；代理商（2008／凱絡）以聲活抬頭（Jonathan 2026-10-14）。
平台檔數：全省組合展開的六區列只計一次（Jonathan 2026-10-14），其餘列加總。
"""
from __future__ import annotations

from datetime import date

from ragic_booking import fields as rf

PLATFORM_LABEL = {"全家廣播": "全家企頻", "新鮮視": "新鮮視", "家樂福": "家樂福企頻"}
PROD_LABEL = "製作收入"
# 沒有檔次的平台（12-23 納入訂檔；比對 Ragic 9 月後 250 筆的實際填法，見 spec 回簽訂檔與發票申請 §7）
HEALTH, CART = "健康視", "家樂福手推車"
EXTRA_LABEL = {"全民健康視": HEALTH, "萬家福手推車": CART}
MAIN_PLATFORM = {CART: "其他"}   # 收入「平台細項」→ 主表「平台」（手推車在主表歸「其他」）


def _label(platform):
    return PLATFORM_LABEL.get(platform) or EXTRA_LABEL.get(platform) or platform


def _with_impressions(rows, header):
    """只有健康視的 CUE：檔數填曝光次數。舊存檔的列沒記曝光，用表頭的總曝光（放第一列）。"""
    if not rows or any(r.get("platform") != "全民健康視" for r in rows) or any(r.get("imp") for r in rows):
        return rows
    return [dict(r, imp=int(header.get("impressions") or 0) if i == 0 else 0) for i, r in enumerate(rows)]


def _count(label, members, all_labels):
    """收入列「平台檔數」：手推車＝1；健康視單排＝曝光次數、跟其他平台混排＝1；其餘＝檔次。"""
    if label == CART:
        return 1
    if label == HEALTH:
        return (sum(int(m.get("imp") or 0) for m in members) or 1) if all_labels == {HEALTH} else 1
    return count_spots(members)


def filler_count(d):
    """訂檔總檔數裡不是檔次的部分（手推車、混排健康視各填 1），核對檔次時要扣掉。"""
    rows = [r for r in d.收入明細 if r.get("平台細項") != PROD_LABEL]
    solo = all(r.get("平台細項") == HEALTH for r in rows)
    return sum(int(float(r.get("平台檔數") or 0)) for r in rows
               if r.get("平台細項") == CART or (r.get("平台細項") == HEALTH and not solo))


def notify_for(notify, platforms):
    """依平台挑 平台2／通知部門／通知個人。健康視通知對象同企頻；平台2 只有單排才填「健康視」（混排實際多留白）。"""
    if HEALTH in platforms:
        return dict(notify[True], 平台2=HEALTH if set(platforms) == {HEALTH} else "")
    return notify[rf.has_qp(platforms)]


# 收入子表成本欄：新建列送 0（訂檔表紅星、實際資料 0 居多），更新原訂檔時不送（營運可能已填）
COST_ZERO = {"製作成本": "0", "配音員費用": "0", "其他成本": "0"}
INCOME_CATEGORIES = ["商品", "公家", "交換", "統一"]
COMPANY_FROM_FORMAT = {"東吳": "東吳", "聲活": "聲活", "鉑霖": "鉑霖", "2008傳媒": "聲活", "凱絡": "聲活", "元朗": "聲活"}
AGENCY_MODES = ("代理商CUE", "代理商一鍵")
REGIONS6 = {"北區", "桃竹苗", "中區", "雲嘉南", "高屏", "東區"}


def default_company(snap):
    """訂檔「公司」預設：子公司格式＝格式名；代理商案（2008／凱絡，含一鍵模板）＝聲活。"""
    h = snap.get("header", {})
    if snap.get("mode") in AGENCY_MODES:
        return "聲活"
    return COMPANY_FROM_FORMAT.get(h.get("format"), "")


def count_spots(rows):
    """檔數：全家／新鮮視全省展開的六區列（同平台、秒數、類型、每日檔次，區域涵蓋六區）只計一次，其餘加總。"""
    groups = {}
    for r in rows:
        k = (r["platform"], r["seconds"], r.get("kind"), tuple(r.get("schedule") or ()), r["spots"])
        groups.setdefault(k, []).append(r)
    total = 0
    for (plat, _s, _k, _sch, spots), members in groups.items():
        regions = {m.get("region") for m in members}
        if plat in ("全家廣播", "新鮮視") and REGIONS6 <= regions:
            total += int(spots or 0) * (len(members) - len(REGIONS6) + 1)   # 六區算一次，多出的列照計
        else:
            total += sum(int(m.get("spots") or 0) for m in members)
    return total


def _d(v):
    """date／ISO 字串／{"__date__"} → yyyy/MM/dd。"""
    if isinstance(v, dict) and "__date__" in v:
        v = v["__date__"]
    if isinstance(v, str) and v:
        v = date.fromisoformat(v[:10])
    return v.strftime("%Y/%m/%d") if isinstance(v, date) else ""


def income_rows(wave, *, category="商品", company="", prod_cost=0):
    """單一波段的收入子表列（平台＋秒數一列）。業績年月＝該波開始日（Ragic 實際存完整日期，如 2026/11/08）。"""
    ym = _d(wave.get("start"))
    groups, members = {}, {}
    for r in wave.get("rows", []):
        lbl = _label(r["platform"])
        g = groups.setdefault((lbl, r["seconds"]), {"平台細項": lbl, "秒數": r["seconds"], "平台檔數": 0,
                                                    "實收金額未稅": 0, "業績年月": ym, "類別": category,
                                                    "公司": company, **COST_ZERO})
        g["實收金額未稅"] += int(r.get("net") or 0)
        members.setdefault((lbl, r["seconds"]), []).append(r)
    for k, g in groups.items():
        g["平台檔數"] = _count(k[0], members[k], {lbl for lbl, _s in groups})
    out = list(groups.values())
    if prod_cost:
        out.append({"平台細項": PROD_LABEL, "平台檔數": 0, "秒數": "", "實收金額未稅": int(prod_cost),
                    "業績年月": ym, "類別": category, "公司": company, **COST_ZERO})
    return out


# 送出前缺欄 → 在訂檔資料區的哪一段填（宜歆 10/21：只寫缺什麼，找不到去哪填）
# 客戶類別／付款條件／產業別／統編／業務／主管＝Ragic 依客戶編號連動（10-21 比對 300 筆：與主檔 95～100% 相同），
# 不在訂檔區改；主檔空白要去客戶表補（連動會帶主檔值）
WHERE = {"客戶編號": "① 客戶：搜尋帶入", "客戶類別": "請到 Ragic 客戶主檔補，訂檔會連動帶入", "客服": "① 客戶",
         "公司": "② 開票收款", "收款日期": "② 開票收款", "發票開立日業務": "🧾 發票資訊", "現折pct": "② 開票收款", "退佣": "② 開票收款",
         "電台播證開立名稱": "③ 播證",
         "訂檔人": "請重新登入", "平台": "CUE 內容", "CUE表秒數": "CUE 內容", "CUE表總檔數": "CUE 內容",
         "執行開始日期": "CUE 內容", "執行結束日期": "CUE 內容"}


SHOW = {"現折pct": "現折", "發票開立日業務": "發票開立日"}   # 程式欄名 → 畫面顯示


def advertiser(snap):
    """廣告主：CUE 上的客戶名稱（代理商案即廣告主），空白退回 Ragic 客戶主檔名稱。"""
    return (snap.get("header", {}).get("client") or (snap.get("customer") or {}).get("名稱") or "").strip()


def pct(v):
    """現折／退佣 → 訂檔用小數字串：'2%'→'0.02'、'0.02'→'0.02'、'2'→'0.02'（>1 視為百分比）；空白回 ''。"""
    s = str(v if v is not None else "").strip().replace("％", "%")
    if not s:
        return ""
    try:
        x = float(s.rstrip("%"))
    except ValueError:
        return s
    if s.endswith("%") or x > 1:
        x /= 100
    return f"{x:.4f}".rstrip("0").rstrip(".") or "0"


def derive_from_income(d):
    """主表的平台、CUE表秒數、CUE表總檔數由收入子表推（改表就跟著變；製作收入列不計）。"""
    rows = [r for r in d.收入明細 if r.get("平台細項") and r.get("平台細項") != PROD_LABEL]
    if not rows:
        return d
    d.平台 = list(dict.fromkeys(MAIN_PLATFORM.get(str(r["平台細項"]), str(r["平台細項"])) for r in rows))
    secs = set()
    for r in rows:
        try:
            sec = int(float(r.get("秒數")))
            if sec:   # 手推車秒數 0 不算
                secs.add(sec)
        except (TypeError, ValueError):
            pass
    d.CUE表秒數 = sorted(secs)
    d.CUE表總檔數 = sum(int(float(r.get("平台檔數") or 0)) for r in rows) or None
    return d


def default_category(snap):
    """收入類別預設（10-21 讀訂檔 300 筆）：產業別公家機關→公家（31/31）；客戶／產品含「統一」→統一；其餘商品。可改。"""
    h, cust = snap.get("header", {}), snap.get("customer") or {}
    if h.get("format") == "元朗" or h.get("barter"):   # 元朗抬頭／交換專案CUE＝交換合約
        return "交換"
    if "公家" in str(cust.get("產業別") or "") or "公家" in str(cust.get("類別") or ""):
        return "公家"
    if "統一" in f"{h.get('client') or ''}{h.get('product') or ''}{cust.get('名稱') or ''}{cust.get('產品') or ''}":
        return "統一"
    return "商品"


_CN = {1: "單", 2: "兩", 3: "三", 4: "四", 5: "五", 6: "六", 7: "七", 8: "八", 9: "九", 10: "十"}


def default_material_note(n_audio):
    """素材走法預設：1 支＝單支素材無走法；多支＝N支素材平均輪播（訂檔表最常見寫法）；沒素材＝空。"""
    if n_audio <= 0:
        return ""
    return "單支素材無走法" if n_audio == 1 else f"{_CN.get(n_audio, n_audio)}支素材平均輪播"


def default_cert_name(snap):
    """電台播證開立名稱預設＝「廣告主-產品」（訂檔表實際寫法，廣代案用廣告主不是代理商）。"""
    h = snap.get("header", {})
    product = (h.get("product") or (snap.get("customer") or {}).get("產品") or "").strip()
    return "-".join(x for x in (advertiser(snap), product) if x)


def wave_pay_dates(snap):
    """各波 CUE 上的付款兌現日（年約每波各自；其他模式取 header）→ yyyy/MM/dd，沒有回空字串。"""
    h = _d(snap.get("header", {}).get("payment_date"))
    return [_d(w.get("payment_date")) or h for w in snap.get("waves", [])]


def build_orders(snap, *, applicant="", company="", category="商品", 收款日期="", 發票開立日="", cue_no="",
                 客戶類別="", 客服=None, 播證名稱=None, 需求說明="", notify=None,
                 現折=None, 退佣=None, 文案=None, 素材走法="", 素材=None, 收入=None, 電台=None, cue_apply=None):
    """快照各波 → OrderDraft 清單（製作費只算在第 1 波）。客戶相關欄位取快照 customer。
    收款日期：有給＝各波相同；空白＝各波 CUE 上的付款兌現日。
    發票開立日：字串＝各波相同；清單＝逐波（分波開立）。
    客戶類別／客服：有給就覆蓋客戶主檔（主檔空白時在訂檔區補）。
    播證名稱：字串＝各波相同；清單＝逐波（空的退回預設「廣告主-產品」）。
    需求說明：建立「需求或狀況說明」子表一列（更新訂檔時為追加一列）。
    notify：rf.notify_defaults() 的結果，依平台含企頻與否帶 平台2／通知部門／通知個人；None 用 rf.NOTIFY_FALLBACK。
    現折／退佣：小數字串（0.02＝2%）；None＝客戶主檔，主檔空白＝0（主檔現折 96% 空白，訂檔必填）。
    文案：文案人員清單，None／空＝["無"]；素材走法：文字，可空。
    素材：[{"廣告篇名": str}]，每支一列（音檔／文案附件由呼叫端以 rf.material_file_keys 對應列號上傳）；各波相同。
    收入：逐波的收入子表列（畫面上可改格、加列；None 或該波 None＝依 CUE）。
          平台、CUE表秒數、CUE表總檔數一律由收入列推（實際訂檔：總檔數＝各列檔數加總；製作收入列不算平台）。
    電台：廣播電台清單（平台含「廣播」才送）。
    cue_apply：已申請的 CUE號 摘要（rf.cue_apply_summary；None＝取快照的 current_cue）；有就帶 CUE號，客戶名稱／產品／業務／主管以申請表為準
              （Ragic 選 CUE號 後由申請表連動，300 筆 95～99% 相同）。"""
    from datetime import datetime
    h = snap.get("header", {})
    cust = snap.get("customer") or {}
    company = company or default_company(snap)
    notify = notify or rf.NOTIFY_FALLBACK
    pays = wave_pay_dates(snap)
    cert_default = default_cert_name(snap)
    out = []
    for i, w in enumerate(snap.get("waves", [])):
        rows = _with_impressions(w.get("rows", []), h)
        w = dict(w, rows=rows)
        d = rf.OrderDraft()
        d.客戶編號 = cust.get("編號", "")
        d.客戶類別 = 客戶類別 or cust.get("類別", "")
        d.客戶名稱 = cust.get("名稱", "")
        d.CUE號 = cue_no
        d.波段 = str(i + 1)
        d.申請人 = d.訂檔人 = applicant
        d.公司 = company
        d.產品名稱 = h.get("product") or cust.get("產品", "")
        d.客服 = list(客服 if 客服 else (cust.get("客服") or []))
        d.業務開發客戶 = cust.get("業務", "")
        d.業務主管 = cust.get("主管", "")
        d.執行開始日期 = _d(w.get("start"))
        d.執行結束日期 = _d(w.get("end"))
        per = 播證名稱[i] if isinstance(播證名稱, (list, tuple)) and i < len(播證名稱) else 播證名稱
        d.電台播證開立名稱 = (per if isinstance(per, str) else "").strip() or cert_default
        d.現折pct = pct(現折 if 現折 is not None else cust.get("現折")) or "0"
        d.退佣 = pct(退佣 if 退佣 is not None else cust.get("退佣")) or "0"
        d.統一編號 = cust.get("統編", "")
        d.付款條件 = cust.get("付款條件", "")
        d.文案 = list(文案) if 文案 else ["無"]
        d.素材走法 = (素材走法 or "").strip()
        d.素材明細 = [{"廣告篇名": str(m.get("廣告篇名") or "").strip()} for m in (素材 or [])]
        d.收款日期 = 收款日期 or (pays[i] if i < len(pays) else "")
        d.發票開立日業務 = (發票開立日[i] if i < len(發票開立日) else "") if isinstance(發票開立日, (list, tuple)) else 發票開立日
        d.需求說明 = (需求說明 or "").strip()
        d.需求建立時間 = datetime.now().strftime("%Y/%m/%d %H:%M:%S") if d.需求說明 else ""
        d.收入明細 = income_rows(w, category=category, company=company,
                             prod_cost=(h.get("prod_cost") or 0) if i == 0 else 0)
        edited = 收入[i] if isinstance(收入, (list, tuple)) and i < len(收入) else None
        if edited is not None:
            d.收入明細 = [dict(COST_ZERO, **{k: v for k, v in r.items() if v not in (None, "")}) for r in edited]
        for r in d.收入明細:   # 手推車秒數 0、贈送金額 0 是正常值，送文字 "0" 才不會被當成沒填
            if r.get("平台細項") in (HEALTH, CART):
                r.update({k: "0" for k in ("秒數", "實收金額未稅") if r.get(k) == 0 and (k != "秒數" or r["平台細項"] == CART)})
        derive_from_income(d)   # 平台、CUE表秒數、CUE表總檔數
        nt = notify_for(notify, d.平台)
        d.平台2, d.通知部門, d.通知個人 = nt["平台2"], nt["通知部門"], list(nt["通知個人"])
        d.電台 = list(電台 or []) if "廣播" in d.平台 else []
        ca = cue_apply if cue_apply is not None else current_cue(snap)
        if ca.get("cue_id"):
            d.CUE號 = ca["cue_id"]
            d.客戶名稱 = ca.get("客戶名稱") or d.客戶名稱
            d.產品名稱 = ca.get("產品名稱") or d.產品名稱
            d.業務開發客戶 = ca.get("業務") or d.業務開發客戶
            d.業務主管 = ca.get("主管") or d.業務主管
        out.append(d)
    return out


def cue_apply_payload(snap, applicant="", serial=""):
    """CUE號申請表（forms13/4）建立內容：起走日＝第 1 波開始日、總波段＝波段數、Cue表模擬編號＝存檔模擬編號。"""
    cust = snap.get("customer") or {}
    waves = snap.get("waves", [])
    start = _d(waves[0].get("start")) if waves else ""
    return rf.cue_apply_payload_json(cust.get("編號", ""), start, str(len(waves)), applicant,
                                     snap.get("header", {}).get("product", ""), 客戶名稱=cust.get("名稱", ""),
                                     主管=cust.get("主管", ""), 業務=cust.get("業務", ""), 模擬編號=serial)


def cue_mismatch(snap):
    """已有 CUE號 但客戶換了 → 錯誤訊息；沒問題回空字串。"""
    ca = current_cue(snap)
    mine = (snap.get("customer") or {}).get("編號", "")
    if ca.get("客戶編號") and mine and ca["客戶編號"] != mine:
        return (f"CUE號 {ca['cue_id']} 是客戶 {ca['客戶編號']} 的，現在帶入的是 {mine}："
                "改回原客戶，或在 ⓪ 放棄這個 CUE號 重新申請")
    return ""


def missing(snap, orders):
    """送出前必填盤點：{"CUE號申請": [...], "訂檔": [...]}（附件另計）。
    「CUE號申請」＝按「申請 CUE號」的前提；「訂檔」另含「尚未申請 CUE號」。
    每項寫成「欄名（在哪裡填）」；只有部分波段缺時標出波段。"""
    cust = snap.get("customer") or {}
    out = {"CUE號申請": [], "訂檔": []}
    if not cust.get("編號"):
        out["CUE號申請"].append(f"客戶編號（{WHERE['客戶編號']}）")
    else:
        # CUE號申請表必填，取自客戶主檔；主檔空白時 Ragic 會整筆拒絕（10/16 實測 INVALID）
        for k in ("名稱", "主管"):
            if not str(cust.get(k) or "").strip():
                fname = "客戶名稱" if k == "名稱" else "主管"
                out["CUE號申請"].append(f"Ragic 客戶主檔的{fname}（{cust.get('編號')} 空白，請先到 Ragic 客戶表補上再送）")
    by_name = {}
    for wi, d in enumerate(orders, 1):
        m = rf.missing_required_order(d)
        # CUE號在送出時才申請，這裡不算缺；製作收入列沒有檔數／秒數（實際訂檔亦然），不算缺
        prod = {f"收入第{i}列.{k}" for i, r in enumerate(d.收入明細, 1) if r["平台細項"] == PROD_LABEL
                for k in ("平台檔數", "秒數")}
        for x in m.get("blocking", []):
            if x.startswith("CUE號") or x in prod:
                continue
            by_name.setdefault(x.split("（")[0], []).append(wi)
        if not d.客服:
            by_name.setdefault("客服", []).append(wi)
    if not current_cue(snap).get("cue_id"):
        out["訂檔"].insert(0, "CUE號（在 ⓪ 先申請，或輸入已申請的 CUE號）")
    elif cue_mismatch(snap):
        out["訂檔"].insert(0, cue_mismatch(snap))
    for name, waves in by_name.items():
        where = WHERE.get(name, "")
        part = "" if len(orders) <= 1 or len(waves) == len(orders) else "第" + "、".join(map(str, waves)) + "波 "
        out["訂檔"].append(f"{part}{SHOW.get(name, name)}" + (f"（{where}）" if where else ""))
    return out


def submit_booking(snap, orders, *, applicant="", attachments=None, submit=None, serial="", finder=None):
    """依序送出各波訂檔（寫入正式 Ragic，呼叫端須先確認已開放寫入）。
    第 1 波：申請 CUE號 → 建訂檔；之後各波沿用同一 CUE號、各自建訂檔（波段 = 2, 3 …）。
    attachments：{波段索引 或 "all": {欄位ID: 檔案路徑}}，如 訂檔CUE表、客戶回簽檔。
    serial：來源 CUE 存檔（cue/2）的模擬編號，CUE號申請必帶（見 rf.CueApplyF.Cue表模擬編號）。
    任一波失敗即停，回傳已完成結果（含 cueupload 的殘留 rid 偵測）。"""
    if submit is None:
        from ragic_booking.write import submit_full_order as submit
    if finder is None:
        finder = rf.find_order
    attachments = attachments or {}
    waves = snap.get("waves", [])
    start = _d(waves[0].get("start")) if waves else ""
    cue_id, results, warns = "", [], []
    for i, d in enumerate(orders):
        if cue_id:
            d.CUE號 = cue_id
        if d.CUE號:   # 已建過（前次回 ERROR 但其實建好、或中途失敗後重送）→ 沿用，不重建
            try:
                got = finder(d.CUE號, i + 1)
            except Exception:  # noqa: BLE001
                got = None
            if got:
                results.append({"ok": True, "cue_id": d.CUE號, "order_rid": got["rid"]})
                warns.append(f"第 {i + 1} 波 Ragic 已有訂檔 {got.get('訂檔單號') or '#' + got['rid']}，沿用不重建")
                cue_id = d.CUE號
                continue
        files = {**attachments.get("all", {}), **attachments.get(i, {})}
        r = submit(d, apply_cue=not d.CUE號, 起走日期=start, 總波段=str(len(orders)),
                   申請人=applicant, 產品名稱=d.產品名稱, attachments=files, 模擬編號=serial)
        results.append(r)
        cue_id = r.get("cue_id") or cue_id
        if r.get("warning"):
            warns.append(f"第 {i + 1} 波：{r['warning']}")
        if not r.get("ok"):
            # 已完成的波段一併回傳，呼叫端記進快照，重送時只補沒完成的（不重建、不重申請）
            done = [{"wave": j + 1, "rid": x.get("order_rid", ""), "action": "新增"}
                    for j, x in enumerate(results[:-1]) if x.get("order_rid")]
            return {"ok": False, "cue_id": cue_id, "results": results, "orders": done, "warning": "；".join(warns),
                    "error": f"第 {i + 1} 波：{r.get('error')}"}
    return {"ok": True, "cue_id": cue_id, "results": results, "error": "", "warning": "；".join(warns),
            "orders": [{"wave": i + 1, "rid": r.get("order_rid", ""), "action": "新增"} for i, r in enumerate(results)]}


def current_cue(snap):
    """這份 CUE 目前的 CUE號 摘要：cue_apply；舊資料只有 booking.cue_id 也算。沒有回 {}。"""
    ca = dict(snap.get("cue_apply") or {})
    if not ca.get("cue_id") and (snap.get("booking") or {}).get("cue_id"):
        ca = {"cue_id": snap["booking"]["cue_id"]}
    return ca


def apply_cue(snap, *, applicant="", serial="", creator=None, reader=None):
    """申請 CUE號（forms13/4）並讀回申請紀錄。回傳 {ok, cue_apply, error, warning}。
    Ragic 回 ERROR 但紀錄已建立且有 CUE號（10/21 實測）→ 沿用並帶 warning；讀不到 CUE號 → 失敗並報紀錄編號。"""
    from ragic_booking import write as rw
    creator = creator or rw.create_record
    reader = reader or rw.read_record
    r = creator(rf.FORM_CUE_APPLY, cue_apply_payload(snap, applicant, serial=serial))
    rec = {}
    if r.rid:
        try:
            rec = reader(rf.FORM_CUE_APPLY, r.rid) or {}
        except Exception:  # noqa: BLE001
            rec = {}
    summ = rf.cue_apply_summary(rec, r.rid) if rec else {}
    if summ.get("cue_id"):
        warn = "" if r.ok else f"Ragic 回報：{r.error}；但 CUE號已建立（申請紀錄 #{r.rid}），已沿用。"
        return {"ok": True, "cue_apply": summ, "error": "", "warning": warn}
    left = f"（Ragic 已建立申請紀錄 #{r.rid} 但沒有 CUE號，請到「新增CUE號申請表」刪除）" if r.rid else ""
    return {"ok": False, "cue_apply": {}, "error": (r.error or "讀不到 CUE號") + left, "warning": ""}


def use_existing_cue(snap, cue_id, *, finder=None):
    """沿用業務已在 Ragic 申請的 CUE號：查申請表，客戶編號須與帶入客戶相同。回傳 {ok, cue_apply, error}。"""
    finder = finder or rf.find_cue_apply
    summ = finder(cue_id)
    if not summ:
        return {"ok": False, "cue_apply": {}, "error": f"Ragic 申請表查無 CUE號 {cue_id}"}
    mine = (snap.get("customer") or {}).get("編號", "")
    if mine and summ.get("客戶編號") and summ["客戶編號"] != mine:
        return {"ok": False, "cue_apply": {},
                "error": f"CUE號 {cue_id} 是客戶 {summ['客戶編號']} {summ.get('客戶名稱', '')} 的，與這份 CUE 的客戶 {mine} 不同"}
    return {"ok": True, "cue_apply": summ, "error": ""}


# 更新既有訂檔時只改 CUE 帶來的欄位；勾選旗標、申請人、素材等營運端可能改過的欄位不動
_UPDATE_FIELDS = (rf.OrderF.平台, rf.OrderF.執行開始日期, rf.OrderF.執行結束日期, rf.OrderF.CUE表秒數,
                  rf.OrderF.CUE表總檔數, rf.OrderF.收款日期, rf.OrderF.發票開立日業務,
                  rf.OrderF.現折pct, rf.OrderF.退佣, rf.OrderF.電台播證開立名稱)   # 12-23 第 6 階段：送出前畫面會列前後差異


_COST_FIDS = {rf.OrderF.收入_製作成本, rf.OrderF.收入_配音員費用, rf.OrderF.收入_其他成本}


def _income_rowids(record):
    """讀回的訂檔紀錄 → {(平台細項, 秒數字串): 子表 row id}。"""
    out = {}
    for k, sub in (record or {}).items():
        if not str(k).startswith("_subtable_") or not isinstance(sub, dict):
            continue
        for rowid, row in sub.items():
            if isinstance(row, dict) and "平台細項" in row:
                out[(str(row.get("平台細項")), str(row.get("秒數") or ""))] = str(rowid)
    return out


def update_payload(d, record, sent=()):
    """已訂檔波段的更新內容：CUE 相關欄位＋收入子表（同平台＋秒數更新原列，新的平台加新列，
    CUE 已拿掉的平台列檔數／金額歸零保留痕跡）＋需求說明（有填才追加一列，既有列不動）。
    sent：上次由程式送出的平台細項。健康視／手推車以前是營運手動加的，只有程式送過的才歸零。"""
    full = rf.order_payload_json(d)
    p = {k: v for k, v in full.items() if k in _UPDATE_FIELDS}
    rowids = _income_rowids(record)
    sub_key = f"_subtable_{rf.OrderF.SUB_INCOME}"
    new_rows, n = {}, 0
    for _neg, row in (full.get(sub_key) or {}).items():
        key = (str(row.get(rf.OrderF.收入_平台細項, "")), str(row.get(rf.OrderF.收入_秒數, "")))
        if key in rowids:
            new_rows[rowids[key]] = {k: v for k, v in row.items() if k not in _COST_FIDS}
        else:
            n += 1
            new_rows[f"-{n}"] = row
    ours = set(PLATFORM_LABEL.values()) | {PROD_LABEL} | (set(EXTRA_LABEL.values()) & set(sent))
    for (plat, _sec), rowid in rowids.items():   # 只歸零程式產生的平台列，營運手加的其他列不動
        if rowid not in new_rows and plat in ours:
            new_rows[rowid] = {rf.OrderF.收入_平台檔數: "0", rf.OrderF.收入_實收金額未稅: "0"}
    if new_rows:
        p[sub_key] = new_rows
    need = full.get(f"_subtable_{rf.OrderF.SUB_NEED}")
    if need:   # 負號列 id＝新增一列
        p[f"_subtable_{rf.OrderF.SUB_NEED}"] = need
    return p


def update_booking(snap, orders, *, booking, attachments=None, applicant="",
                   reader=None, updater=None, uploader=None, submit=None, adder=None, skip=()):
    """已訂檔 CUE 調整後更新原訂檔（Jonathan 2026-10-14：不另開異動訂檔）。
    已有訂檔的波段：更新該筆（CUE 欄位＋收入子表）並重傳訂檔CUE表；本次有放素材則追加素材列（既有列不動）；
    新增的波段：以原 CUE號建新訂檔。
    skip：不更新的波段（已過結束日，走異動申請單）。失敗時 orders 仍包含還沒處理到的既有訂檔，重送才不會重建。
    回傳 {ok, cue_id, orders:[{wave, rid, action}], error}。"""
    from ragic_booking import write as rw
    reader = reader or rw.read_record
    updater = updater or rw.update_record
    uploader = uploader or rw.upload_file
    adder = adder or rw.add_rows_with_files
    if submit is None:
        submit = rw.submit_full_order
    attachments = attachments or {}
    cue_id = booking.get("cue_id", "")
    by_wave = {int(o["wave"]): str(o["rid"]) for o in booking.get("orders", []) if o.get("rid")}
    start = _d((snap.get("waves") or [{}])[0].get("start"))
    last = ((snap.get("review") or {}).get("params") or {}).get("收入") or []
    out = []

    def fail(msg):
        done = {o["wave"] for o in out}
        rest = [{"wave": w, "rid": r, "action": ""} for w, r in sorted(by_wave.items()) if w not in done and w <= len(orders)]
        return {"ok": False, "cue_id": cue_id, "orders": out + rest, "error": msg}

    for i, d in enumerate(orders):
        d.CUE號 = cue_id
        files = {**attachments.get("all", {}), **attachments.get(i, {})}
        rid = by_wave.get(i + 1)
        sent = {r.get("平台細項") for r in (last[i] if i < len(last) else None) or []}
        if rid and i + 1 in skip:
            out.append({"wave": i + 1, "rid": rid, "action": "未更新"})
        elif rid:
            res = updater(rf.FORM_ORDER, rid, update_payload(d, reader(rf.FORM_ORDER, rid), sent))
            if not res.ok and "Post-workflow" in str(res.error):   # 存檔後腳本錯誤：資料已寫入（10-22 實測）
                res.ok = True
            if not res.ok:
                return fail(f"第 {i + 1} 波更新失敗：{res.error}")
            for label, fid in (("訂檔CUE表", rf.OrderF.訂檔CUE表), ("客戶回簽檔", rf.OrderF.客戶回簽檔)):
                if files.get(fid):
                    up = uploader(rf.FORM_ORDER, rid, fid, files[fid])
                    if not up.ok:
                        return fail(f"第 {i + 1} 波{label}上傳失敗：{up.error}")
            if d.素材明細:
                mfiles = {k: v for k, v in files.items() if k.startswith((rf.OrderF.素材_音檔 + "_", rf.OrderF.素材_文案 + "_"))}
                ad = adder(rf.FORM_ORDER, rid, rf.material_rows_tuples(d.素材明細), mfiles)
                if not ad.ok:
                    return fail(f"第 {i + 1} 波素材上傳失敗：{ad.error}")
            out.append({"wave": i + 1, "rid": rid, "action": "更新"})
        else:
            r = submit(d, apply_cue=False, 起走日期=start, 總波段=str(len(orders)), 申請人=applicant,
                       產品名稱=d.產品名稱, attachments=files)
            if not r.get("ok"):
                return fail(f"第 {i + 1} 波新增失敗：{r.get('error')}")
            out.append({"wave": i + 1, "rid": r.get("order_rid", ""), "action": "新增"})
    return {"ok": True, "cue_id": cue_id, "orders": out, "error": ""}

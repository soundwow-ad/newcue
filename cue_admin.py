# -*- coding: utf-8 -*-
"""
CUE 管理與統計（Ragic 串接第 5 期）。規格：docs/specs/Ragic串接_第5期_存檔編號與統計.md

- 📁 CUE 管理：業務看自己的存檔；營運主管／管理員依業務分資料夾看全部。可開啟（編輯／營運加贈）、
  選一份存檔直接送出訂檔（附回簽檔，CUE Excel 取存檔時附在 Ragic 的檔案）；
  主管在這裡核准加贈申請（訂檔送出即完成，不經主管審核，12-23）。
- 📊 統計：依存檔編號年月，每位業務出 CUE 張數、成交張數、成交率、成交實收。
"""
from datetime import date

import streamlit as st

import cue_registry as reg
import cue_store as cs
import ragic_ui
from ragic_booking import order_change as ch

VIEWS = ["📁 全部存檔", "🔁 異動回簽 CUE（已訂檔的）"]
STATUS_NAME = {"未成交": "還沒送訂檔", "成交": "已送訂檔"}   # 顯示名
STATUS_FILTER = ["全部", "加贈待核准", "未成交", "成交", "退回"]


def _need_login():
    if not ragic_ui.current_user():
        st.info("請先在左側以 Ragic 帳號登入。")
        return True
    url, key = ragic_ui._ragic_conn()
    if not (url and key):
        st.info("尚未設定 Ragic 連線。")
        return True
    return False


def _load():
    url, key = ragic_ui._ragic_conn()
    try:
        return ragic_ui.all_saved(url, key)
    except Exception as e:  # noqa: BLE001
        st.error(f"讀取 Ragic 失敗：{e}")
        return []


def _visible(items, service=False):
    """主管看全部；service=True 時客服也看全部（統計頁仍只給主管）；業務只看自己存的（存檔人信箱）。"""
    u = ragic_ui.current_user() or {}
    if ragic_ui.is_reviewer() or (service and ragic_ui.is_service()):
        return items
    return [(r, s) for r, s in items if reg.owner_of(s).get("email") == u.get("email")]


def _date(v):
    v = cs.from_jsonable(v)
    return v.strftime("%Y/%m/%d") if isinstance(v, date) else ""


# 畫面顯示名（12-15 改名；快照裡的模式值不變）
MODE_LABEL = {"簡易模式": "組合快排", "健康視CUE": "健康視單排"}


def _row(rec, snap):
    h = snap.get("header", {})
    last = (snap.get("history") or [{}])[-1]
    return {
        "編號": reg.display_no(snap) or f"#{rec['_ragicId']}",
        "客戶": h.get("client") or "",
        "產品": h.get("product") or "",
        "模式": MODE_LABEL.get(snap.get("mode"), snap.get("mode") or ""),
        "走期": f"{_date(h.get('start'))}～{_date(h.get('end'))}",
        "實收": reg.net_total(snap),
        "狀態": ragic_ui.STATUS_LABEL.get(cs.status_of(snap), cs.status_of(snap)),
        "CUE號": (snap.get("booking") or {}).get("cue_id", ""),
        "版本": snap.get("version"),
        "最後修改": f"{last.get('at', '')} {last.get('by', '')}",
        "標記": "　".join(x for x in ("🎁營運加贈" if snap.get("ops") else "",
                                    _gift_label(snap)) if x),
    }


def _gift_label(snap):
    g = snap.get("gift") or {}
    return f"🎁加贈{g.get('pct')}%{g.get('status')}" if g else ""


def _status_ok(snap, flt):
    if flt == "加贈待核准":   # 第二階段 2-5
        return (snap.get("gift") or {}).get("status") == "待核准"
    if flt == "成交":
        return reg.is_deal(snap)
    if flt == "退回":
        return cs.status_of(snap) == cs.REJECTED
    if flt == "未成交":
        return not reg.is_deal(snap) and cs.status_of(snap) != cs.REJECTED
    return True


def render_manage():
    st.title("📁 CUE 管理")
    if st.session_state.get("adm_msg"):
        st.success(st.session_state.pop("adm_msg"))
    if _need_login():
        return
    items = _visible(_load(), service=True)
    reviewer = ragic_ui.is_reviewer()
    if reviewer or ragic_ui.is_service():
        # 資料夾：依業務分
        owners = {}
        for r, s in items:
            o = reg.owner_of(s)
            owners.setdefault(o.get("name") or "（舊存檔／無存檔人）", []).append((r, s))
        names = ["全部業務"] + sorted(owners, key=lambda n: -len(owners[n]))
        folder = st.radio("業務資料夾", names, horizontal=True, key="adm_folder",
                          format_func=lambda n: f"📁 {n}（{len(items) if n == '全部業務' else len(owners[n])}）")
        if folder != "全部業務":
            items = owners[folder]
        if not reviewer:
            st.caption("客服：收到客戶回簽後，搜尋這張 CUE → 下方「📨 送出訂檔」申請 CUE號、上傳回簽檔、核對後送出。")
        else:
            with st.expander("❓ 主管／營運怎麼用（加贈核准、營運加贈）", expanded=False):
                st.markdown(
                    "- **加贈申請**：狀態選「加贈待核准」→ 選一份 → 看申請 % 與理由 → 核准或退回（要看加贈分配可「📂 開啟」）。\n"
                    "- **營運加贈**：選一份 → 「📂 開啟（編輯／加贈）」→ 在 CUE 的「檔次調整（加贈）」加檔次 → "
                    "存檔（會標記營運加贈）；已訂檔的要再按「存檔並送出更新訂檔」，Ragic 原訂檔才會跟著改。\n"
                    "- **訂檔**：送出就完成，不用主管審核；要看 CUE 與回簽檔，選一份後按「📎 載入附件」。")
    else:
        st.caption("這裡列出你存過的 CUE；客服與營運主管可看到所有業務的資料夾。")
    view = st.radio("要做什麼", VIEWS, horizontal=True, key="adm_view")
    change = view == VIEWS[1]
    if change:
        items = sorted((x for x in items if ch.active(x[1])), key=lambda x: cs.status_of(x[1]) != cs.BOOKED_CHANGED)   # 改過還沒送的排前面
        st.info("1. 要改走期、檔次、金額：選一份 →「📂 開啟」改 CUE → 存檔 → 下載給客戶重新回簽。\n"
                "2. 收到新回簽後回到這裡選那一份，上傳回簽檔，核對前後差異再送出。\n"
                "3. 只改發票開立日、抬頭、備註：不用開啟 CUE，直接在下方改。")
    c1, c2 = st.columns([1, 2])
    flt = c1.selectbox("狀態", STATUS_FILTER, key="adm_status",
                       format_func=lambda x: f"{STATUS_NAME.get(x, x)}（{sum(_status_ok(s, x) for _r, s in items)}）")
    kw = c2.text_input("搜尋（編號、客戶、產品、CUE號）", key="adm_kw").strip()
    rows = []
    for r, s in items:
        if not _status_ok(s, flt):
            continue
        row = _row(r, s)
        if kw and not any(kw in str(v) for v in row.values()):
            continue
        rows.append((r, s, row))
    if not rows:
        ragic_ui.show_invoice_msgs("adm_inv")
        st.caption("沒有符合的存檔。")
        return
    st.dataframe([x[2] for x in rows], hide_index=True, use_container_width=True,
                 column_config={"實收": st.column_config.NumberColumn(format="localized")})
    by = {str(x[0]["_ragicId"]): x for x in rows}      # 記紀錄編號不記第幾筆：填到一半有人新存一份，也不會跳到別份 CUE
    name = lambda k: "｜".join((by[k][2]["編號"], f"{by[k][2]['客戶']} {by[k][2]['產品']}", by[k][2]["狀態"]))   # noqa: E731
    rec, snap, _row_d = by[st.selectbox("選一份", list(by), key="adm_pick", format_func=name)]
    import flow_steps
    flow_steps.render(snap, True, bool((snap.get("review") or {}).get("signback")), here=True)
    with st.expander("異動紀錄", expanded=False):
        for h in reversed(snap.get("history", [])):
            st.caption(f"v{h['v']}｜{h['at']}｜{h['by']}：" + "；".join(h.get("changes", [])))
    if snap.get("booking"):
        _files_box(rec, snap)
        for kind, text in ch.messages(snap.get("order_changes")):
            getattr(st, kind)(text)
        for o in (snap["booking"] or {}).get("dropped") or []:
            st.warning(f"CUE 已拿掉第 {o['wave']} 波，Ragic 訂檔 #{o['rid']} 還在，請到 Ragic 處理。")
        _invoice_box(rec, snap)
    ragic_ui.show_invoice_msgs("adm_inv")   # 剛送出的那份沒被選到時才會還在
    if reviewer and (snap.get("gift") or {}).get("status") == "待核准":
        _gift_box(rec, snap)
    b1, _b2 = st.columns(2)
    if b1.button("📂 開啟（編輯／加贈）", key="adm_open", type="primary"):
        ragic_ui.open_record(rec, snap)
    if change or not reg.is_deal(snap) or cs.status_of(snap) == cs.BOOKED_CHANGED:
        _submit_box(rec, snap)


def _files_box(rec, snap):
    """已送訂檔的那份：訂檔資訊＋下載 CUE／回簽檔，不用開啟 CUE。"""
    from config import RAGIC_MAP
    from ragic_booking import cue2
    st.markdown("#### 📎 訂檔與附件")
    bk = snap.get("booking") or {}
    rv = snap.get("review") or {}
    st.caption(f"CUE號 {bk.get('cue_id', '')}｜送出 {bk.get('at', '')} {bk.get('by', '')}｜"
               f"訂檔 {len(bk.get('orders') or [])} 筆｜回簽檔 {rv.get('signback') or '—'}")
    url, key = ragic_ui._ragic_conn()
    files = {"CUE Excel": RAGIC_MAP["file_xls"], "CUE PDF": RAGIC_MAP["file_pdf"], "客戶回簽檔": ragic_ui.SIGNBACK_FIELD}
    cache = st.session_state.setdefault("adm_file_files", {})
    ck = (rec["_ragicId"], snap.get("version"))
    if ck not in cache:
        if st.button("📎 載入附件（CUE、回簽檔）", key="adm_file_load"):
            got = []
            for label, fid in files.items():
                val = rec.get(fid)
                val = val[0] if isinstance(val, list) and val else val
                data = cue2.download_file(url, key, val) if val else None
                if data:
                    got.append((label, val.split("@", 1)[-1], data))
            cache[ck] = got
            st.rerun()
    else:
        cols = st.columns(max(1, len(cache[ck])))
        for i, (label, name, data) in enumerate(cache[ck]):
            cols[i].download_button(f"⬇️ {label}", data, file_name=name, key=f"adm_file_dl_{i}")
        if not cache[ck]:
            st.caption("這筆沒有附件。")


def _invoice_box(rec, snap):
    """發票申請單狀態與單獨重送（CUE Excel、回簽檔用存檔時附在 Ragic 的）。"""
    from config import RAGIC_MAP
    from ragic_booking import cue2
    url, key = ragic_ui._ragic_conn()
    if (st.session_state.get("adm_inv") or {}).get("rid") == rec["_ragicId"]:
        st.session_state.pop("adm_inv")   # 下面就會顯示同一份結果，不重複

    def saver(fn):
        import save_guard
        clash = save_guard.conflict(url, key, rec["_ragicId"], snap)
        if clash:
            return cue2.SaveResult(False, error=clash)
        new = ragic_ui.json_copy(snap)
        fn(new)
        r = cue2.save_record(url, key, {RAGIC_MAP["details"]: cs.details_text(new, cs.legacy_part(cue2.details_of(rec)))},
                             rid=rec["_ragicId"])
        if r.ok:
            save_guard.touch(rec["_ragicId"], snap, new)
            ragic_ui.all_saved.clear()
            st.cache_data.clear()
        return r

    def load():
        out = {}
        for k, fid in (("cue", RAGIC_MAP["file_xls"]), ("sign", ragic_ui.SIGNBACK_FIELD)):
            val = rec.get(fid)
            val = val[0] if isinstance(val, list) and val else val
            if val:
                out[k] = (val.split("@", 1)[-1], cue2.download_file(url, key, val))
        return out
    ragic_ui.render_invoice_apply(snap, "adm", saver, load)


def _gift_box(rec, snap):
    """第二階段 2-5：主管核准業務的加贈回饋申請（不用開啟 CUE）。"""
    from config import RAGIC_MAP
    from ragic_booking import cue2
    st.markdown("#### 🎁 加贈回饋申請")
    url, key = ragic_ui._ragic_conn()

    def save(new):
        import save_guard
        clash = save_guard.conflict(url, key, rec["_ragicId"], snap)
        if clash:
            return cue2.SaveResult(False, error=clash)
        legacy = cs.legacy_part(cue2.details_of(rec))
        r = cue2.save_record(url, key, {RAGIC_MAP["details"]: cs.details_text(new, legacy)}, rid=rec["_ragicId"])
        if r.ok:
            save_guard.touch(rec["_ragicId"], snap, new)
        return r

    if ragic_ui.render_gift_review_box(snap, save, "adm"):
        ragic_ui.all_saved.clear()
        st.session_state["adm_msg"] = f"✅ {reg.display_no(snap) or '#' + str(rec['_ragicId'])} 加贈申請已處理"
        st.rerun()


def _submit_box(rec, snap):
    """選一份存檔直接送出訂檔：補訂檔資料＋上傳回簽檔（CUE Excel 用存檔時附在 Ragic 的檔案）。"""
    from config import RAGIC_MAP
    from ragic_booking import cue2
    st.markdown("#### 🔁 異動回簽 CUE" if ch.active(snap) else "#### 📨 送出訂檔")
    from config import RAGIC_FIELD_SERIAL
    url, key = ragic_ui._ragic_conn()
    legacy = cs.legacy_part(cue2.details_of(rec))
    # 每份 CUE 用自己的欄位 key：共用 key 時，切到另一份會沿用上一份填的公司、收款日、退佣、回簽檔
    kp = f"adm_r{rec['_ragicId']}"

    import save_guard

    def saver(fn):   # ⓪ 申請／沿用 CUE號：改快照後只寫回 details
        clash = save_guard.conflict(url, key, rec["_ragicId"], snap)
        if clash:
            return cue2.SaveResult(False, error=clash)
        new = ragic_ui.json_copy(snap)
        fn(new)
        r = cue2.save_record(url, key, {RAGIC_MAP["details"]: cs.details_text(new, legacy)}, rid=rec["_ragicId"])
        if r.ok:
            save_guard.touch(rec["_ragicId"], snap, new)
            ragic_ui.all_saved.clear()
            st.cache_data.clear()
        return r
    od = ragic_ui.render_order_preview(snap, kp, prev_review=snap.get("review"), update=bool(snap.get("booking")),
                                       bind_session=False, cue_saver=saver, serial=str(rec.get(RAGIC_FIELD_SERIAL) or ""))
    has_sign = bool(od["signback"] or (snap.get("review") or {}).get("signback"))
    block = ([] if ragic_ui.write_enabled() else ["乾跑模式"]) \
        + ([] if ragic_ui.booking_enabled() else ["訂檔寫入未開放（RAGIC_BOOKING_ENABLED）"]) \
        + ([] if ragic_ui.can_book() else [ragic_ui.BOOK_DENIED]) + od["missing"] + ([] if has_sign else ["客戶回簽檔"])
    if not block:
        block = ragic_ui.order_confirm(snap, od, kp, version=f"v{snap.get('version', '')}",
                                       prev_sign=(snap.get("review") or {}).get("signback", ""))
    if block:
        st.caption("⚠️ 還不能送出，尚缺：" + "、".join(block))
    label = "📨 送出異動" if ch.active(snap) else "📨 補送訂檔" if snap.get("booking") else "📨 送出訂檔（成交）"
    if not st.button(label, key="adm_submit", disabled=bool(block),
                     help=("尚缺：" + "、".join(block)) if block else "以 ⓪ 的 CUE號 建立各波訂檔，算成交。"):
        return
    val = rec.get(RAGIC_MAP["file_xls"])
    val = val[0] if isinstance(val, list) and val else val
    xl = cue2.download_file(url, key, val) if val else None
    if not xl:
        st.error("找不到這份存檔的 CUE Excel，請先開啟並重新存檔一次。")
        return
    files_d = {"xlsx": (val.split("@", 1)[-1], xl)}
    u = ragic_ui.current_user() or {}
    clash = save_guard.conflict(url, key, rec["_ragicId"], snap)
    if clash:      # 兩位客服同時處理同一份、或業務剛改過
        st.error(clash + "。")
        ragic_ui.all_saved.clear()
        return
    final = ragic_ui.json_copy(snap)
    res = ragic_ui._book(final, od, files_d, rid=rec["_ragicId"])
    if not res.get("ok"):
        if res.get("orders"):   # 部分波段已建立：記下，重送只補沒完成的
            final["booking"] = ragic_ui.book_record(final, res, u.get("name", ""), ok=False)
            saver(lambda s: s.update({k: final[k] for k in ("booking", "order_changes") if k in final}))
        st.error(f"送出訂檔失敗：{res.get('error')}" + ("（已建立的已記錄，重送不會重複建立）" if res.get("orders") else ""))
        return
    cs.mark_booked(final, u.get("name", ""), od["params"], ragic_ui.book_record(final, res, u.get("name", ""), ok=True))
    final["history"][-1]["changes"] += res.get("summary") or []
    up = {}
    if od["signback"]:
        final["review"]["signback"] = od["signback"].name
        up[ragic_ui.SIGNBACK_FIELD] = (od["signback"].name, od["signback"].getvalue(), "application/octet-stream")
    sres = cue2.save_record(url, key, {RAGIC_MAP["details"]: cs.details_text(final, legacy)}, up, rid=rec["_ragicId"])
    if not sres.ok:
        st.error(f"訂檔已建立（CUE號 {final['booking'].get('cue_id')}），但回寫存檔失敗：{sres.error}，請通知系統管理員。")
        return
    save_guard.touch(rec["_ragicId"], snap, final)
    ragic_ui.all_saved.clear()
    st.session_state["adm_msg"] = (f"✅ {reg.display_no(final)} 已送出{'異動' if ch.active(snap) else '訂檔'}：CUE號 {final['booking'].get('cue_id')}"
                                   + (f"。⚠️ 提醒：{res['warning']}（訂檔已在 Ragic，不用刪）" if res.get("warning") else ""))
    if final.get("invoice_apply"):
        st.session_state["adm_inv"] = dict(final["invoice_apply"], rid=rec["_ragicId"])
    st.rerun()


def render_stats():
    st.title("📊 CUE 統計")
    if _need_login():
        return
    items = _visible(_load())
    snaps = [s for _r, s in items]
    years = sorted({2000 + p[1] for p in (reg.parse_no(s.get("save_no")) for s in snaps) if p} | {date.today().year},
                   reverse=True)
    c1, c2 = st.columns([1, 3])
    year = c1.selectbox("年度", years, key="stat_year")
    months = c2.multiselect("月份（不選＝全年）", list(range(1, 13)), format_func=lambda m: f"{m}月", key="stat_months")
    data = reg.stats(snaps, year=year, months=set(months) or None)
    if not data:
        st.caption("這段期間沒有存檔紀錄（統計只算新程式存檔、有編號的 CUE）。")
        return
    table = [{"業務": n, "代碼": d["code"], "出 CUE 張數": d["saved"], "成交張數": d["deals"],
              "成交率": f"{d['rate']:.0%}", "成交實收": d["deal_net"]}
             for n, d in sorted(data.items(), key=lambda kv: -kv[1]["saved"])]
    tot_s = sum(d["saved"] for d in data.values())
    tot_d = sum(d["deals"] for d in data.values())
    m1, m2, m3, m4 = st.columns(4)
    m1.metric("出 CUE 張數", f"{tot_s:,}")
    m2.metric("成交張數", f"{tot_d:,}")
    m3.metric("成交率", f"{(tot_d / tot_s if tot_s else 0):.0%}")
    m4.metric("成交實收", f"${sum(d['deal_net'] for d in data.values()):,}")
    st.dataframe(table, hide_index=True, use_container_width=True,
                 column_config={"成交實收": st.column_config.NumberColumn(format="$%d")})
    st.caption("出 CUE 張數＝依存檔編號年月計算的存檔數（同一份改版本不重複計）；成交＝已送出訂檔（退回不算）。")
    conflicts = reg.code_conflicts(snaps)
    if conflicts:
        st.warning("以下業務代碼重複，編號會混在一起，請在 Secrets 的 RAGIC_SALES_CODES 為其中一位指定代碼："
                   + "；".join(f"{c}：{'、'.join(n)}" for c, n in conflicts.items()))

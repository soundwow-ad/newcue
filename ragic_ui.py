# -*- coding: utf-8 -*-
"""
Ragic 串接的共用畫面（第 1 期：Ragic 帳號登入、客戶帶入、新增客戶）。
規格：docs/specs/Ragic串接_訂檔流程.md

寫入安全：新增客戶預設「乾跑」只顯示將送出的內容；Secrets 設 RAGIC_WRITE_ENABLED = "true"
才真的寫入 Ragic 客戶表。
"""
import os
import tempfile

import streamlit as st

import ad_names
import login_token
from config import _secret
from ragic_booking import auth
from ragic_booking import fields as rf

SS_USER = "ragic_user"           # 登入者 {"email","name","groups"}
SS_CUSTOMER = "ragic_customer"   # 目前帶入的客戶 {"編號","名稱","統編","產品","類別","現折","退佣",...}
SS_CUST_FILL = "_ragic_customer_fill"   # 訂檔區帶入的客戶：下次執行由頁首 customer_picker 回填空白的客戶名稱／統編／產品
SS_NEWCUST_PF = "_newcust_prefill"      # 「複製此客戶建新產品」的預填值（ad_names.prefill_from_raw）；送出成功或取消後清掉
NEWCUST_PREFIX = "newcust"


def write_enabled():
    return str(_secret("RAGIC_WRITE_ENABLED", "")).strip().lower() in ("1", "true", "yes")


def current_user():
    return st.session_state.get(SS_USER)


def match_sales(name, options):
    """登入者姓名 → 業務下拉中的對應選項（Ragic 名稱可能帶英文名，如「楊心瑀 Alison」）；對不到回 None。"""
    name = str(name or "").strip()
    if not name:
        return None
    for o in options:
        if o == name:
            return o
    for o in options:
        if o and (name.startswith(o) or o in name.split()):
            return o
    return None


def default_sales_index(options, offset=0):
    """業務下拉預設＝登入者本人（10/14 實測：業務留「—」→ 存檔表業務人員空白）；對不到回 None。"""
    u = current_user() or {}
    o = match_sales(u.get("name"), list(options))
    return None if o is None else list(options).index(o) + offset


@st.cache_data(ttl=600, show_spinner=False)
def _ragic_users():
    return auth.fetch_ragic_users(str(_secret("RAGIC_API_KEY", "")))


SS_PENDING = "ragic_pending_user"   # 預設密碼登入、尚未改密碼的使用者（改完才算登入）


def _pw_store():
    """密碼表＝newcue 設定檔 Google Sheet 的「登入密碼」分頁（可用 APP_PASSWORD_SHEET_URL 改）；
    需 Secrets [gcp_service_account]，未設定回 None。"""
    import app_passwords as ap
    import config
    url = str(_secret("APP_PASSWORD_SHEET_URL", "")).strip() or config.GSHEET_SHARE_URL
    try:
        sa = st.secrets.get("gcp_service_account")
    except Exception:  # noqa: BLE001
        sa = None
    if not (url and sa):
        return None
    return ap.PasswordStore.from_service_account(url, sa)


def login(account_id, pwd):
    """登入 → (使用者, 是否還在用預設密碼需先改)。
    有設密碼表：帳號＝公司信箱或員工工號，身分取 Ragic 使用者清單，密碼比對 Google Sheet（沒列＝預設 123456）。
    沒設密碼表（本機開發）：用 Ragic 帳密 AUTH（Streamlit Cloud 會被 Ragic 擋）。"""
    import app_passwords as ap
    store = _pw_store()
    if store is None:
        return auth.ragic_login(account_id, pwd), False
    try:
        users = _ragic_users()
    except Exception as e:  # noqa: BLE001
        raise auth.RagicAuthError(f"讀取 Ragic 使用者清單失敗：{e}") from e
    user = auth.user_from_list(account_id, users)
    try:
        ok, must_change = store.check(user.email, pwd)
    except ap.PasswordError as e:
        raise auth.RagicAuthError(str(e)) from e
    if not ok:
        raise auth.RagicAuthError("帳號或密碼錯誤（忘記密碼請找系統管理員 重設為 123456）")
    return user, must_change


def _change_password_form(email, key, need_old):
    """改密碼表單；成功回傳 True。need_old：已登入時要先輸入舊密碼。"""
    import app_passwords as ap
    store = _pw_store()
    if store is None:
        st.caption("尚未設定密碼表，無法改密碼。")
        return False
    with st.form(key, clear_on_submit=True):
        old = st.text_input("目前密碼", type="password") if need_old else None
        new = st.text_input(f"新密碼（至少 {ap.MIN_LEN} 個字）", type="password")
        again = st.text_input("再輸入一次新密碼", type="password")
        go = st.form_submit_button("更新密碼", type="primary")
    if not go:
        return False
    try:
        if need_old and not store.check(email, old)[0]:
            raise ap.PasswordError("目前密碼不正確")
        ap.check_new_password(new, again)
        store.set_password(email, new)
    except ap.PasswordError as e:
        st.error(str(e))
        return False
    return True


def dev_login_user(pwd):
    """開發者登入（給沒有公司 Ragic 帳號的開發者實測用）：只在 Secrets 設了 DEV_LOGIN_PASSWORD 的 app 啟用
    （正式 app 不設＝入口不出現）。密碼對 → 以 DEV_LOGIN_NAME／DEV_LOGIN_EMAIL 身分登入；否則 None。
    讀寫 Ragic 本來就用 Secrets 的 API Key，與登入身分無關。"""
    expect = str(_secret("DEV_LOGIN_PASSWORD", "")).strip()
    if not expect or pwd != expect:
        return None
    return {"email": str(_secret("DEV_LOGIN_EMAIL", "dev@newcue.local")).strip(),
            "name": str(_secret("DEV_LOGIN_NAME", "開發者")).strip(), "groups": ["開發者"]}


# =============================================================================
# 登入（側欄）
# =============================================================================
def _token_secret():
    return login_token.secret_from(_secret)


def _remember_login(u):
    """記住登入：網址加簽章 ?t=（7 天），重新整理或 app 重啟後自動登入（spec docs/specs/記住登入.md）。"""
    if not login_token.allowed(u, _secret):   # 只有名單上的帳號（預設宜歆）記住登入
        return
    try:
        tok = login_token.make(u, _token_secret())
        if tok and st.query_params.get(login_token.QUERY_KEY) != tok:
            st.query_params[login_token.QUERY_KEY] = tok
    except Exception:  # noqa: BLE001  記不住就算了，不影響登入
        pass


def _forget_login():
    try:
        st.query_params.pop(login_token.QUERY_KEY, None)
    except Exception:  # noqa: BLE001
        pass


def restore_login():
    """沒登入但網址帶有效的 ?t= → 直接登入；無效或過期就拿掉。"""
    if current_user() or st.session_state.get(SS_PENDING):
        return
    try:
        tok = st.query_params.get(login_token.QUERY_KEY)
    except Exception:  # noqa: BLE001
        return
    if not tok:
        return
    u = login_token.verify(tok, _token_secret())
    if u and login_token.allowed(u, _secret):
        st.session_state[SS_USER] = u
    else:
        _forget_login()


def render_login_sidebar():
    st.header("👤 Ragic 帳號")
    restore_login()
    pending = st.session_state.get(SS_PENDING)
    if pending:   # 預設密碼登入：改完密碼才算登入
        st.warning(f"{pending['name']}，第一次登入請先設定自己的密碼（預設密碼 123456 不能繼續使用）。")
        if _change_password_form(pending["email"], "pw_first_form", need_old=False):
            st.session_state[SS_USER] = st.session_state.pop(SS_PENDING)
            st.rerun()
        if st.button("取消", key="pw_first_cancel"):
            st.session_state.pop(SS_PENDING, None)
            st.rerun()
        return
    u = current_user()
    if u:
        remember = login_token.allowed(u, _secret)
        if remember and not st.query_params.get(login_token.QUERY_KEY):
            _remember_login(u)   # 已登入的人也補上（含第一次改完密碼）
        st.success(f"✅ {u['name']}")
        with st.expander("帳號資訊", expanded=False):
            st.caption(u["email"])
            st.caption("群組：" + ("、".join(u["groups"]) or "（無）"))
        if "開發者" not in (u.get("groups") or []):
            with st.expander("🔑 修改密碼", expanded=False):
                if _change_password_form(u["email"], "pw_change_form", need_old=True):
                    st.success("密碼已更新")
        if remember:
            st.caption("🔒 已記住登入 7 天：重新整理或 app 重啟不用再登入（網址含登入記號，勿把網址轉給別人；用公用電腦請按登出）。")
        if st.button("登出", key="ragic_logout"):
            st.session_state.pop(SS_USER, None)
            st.session_state.pop(SS_CUSTOMER, None)
            _forget_login()
            st.rerun()
        return
    with st.form("ragic_login_form", clear_on_submit=False):
        email = st.text_input("公司信箱或員工工號", key="ragic_login_email")
        pwd = st.text_input("密碼", type="password", key="ragic_login_pwd",
                            help="第一次登入請用預設密碼 123456，登入後會要求設定自己的密碼。")
        ok = st.form_submit_button("登入")
    st.caption("登入後才能存檔、下載與從 Ragic 帶入客戶。第一次登入密碼 123456；忘記密碼請找系統管理員。"
               "這是本 app 專用密碼，和 Ragic 密碼分開、不會同步（Ragic 擋雲端登入）。")
    if ok:
        try:
            user, must_change = login(email, pwd)
        except auth.RagicAuthError as e:
            st.error(str(e))   # 不 return：登入失敗時下方「開發者登入」入口仍要顯示
        else:
            info = {"email": user.email, "name": user.name, "groups": user.groups}
            st.session_state[SS_PENDING if must_change else SS_USER] = info
            st.session_state.pop("ragic_login_pwd", None)
            st.rerun()
    if str(_secret("DEV_LOGIN_PASSWORD", "")).strip():
        with st.expander("🛠 開發者登入", expanded=False):
            st.caption("開發者不用填上方信箱，只輸入 Secrets 的 DEV_LOGIN_PASSWORD。")
            dpwd = st.text_input("開發者密碼", type="password", key="dev_login_pwd")
            if st.button("以開發者身分登入", key="dev_login_btn"):
                du = dev_login_user(dpwd)
                if not du:
                    st.error("開發者密碼錯誤")
                    return
                st.session_state[SS_USER] = du
                st.session_state.pop("dev_login_pwd", None)
                st.rerun()


# =============================================================================
# 客戶帶入
# =============================================================================
@st.cache_data(ttl=300, show_spinner=False)
def _search(query):
    return [_cust_dict(c) for c in rf.search_customers(query, limit=30)]


def _cust_dict(c):
    return {"rid": c.rid, "編號": c.編號, "名稱": c.名稱, "統編": c.統編, "產品": c.產品,
            "類別": c.類別, "業務": c.業務, "主管": c.主管, "客服": list(c.客服), "付款條件": c.付款條件, "產業別": c.產業別,
            "現折": c.現折pct, "退佣": c.退佣pct}


def _cust_label(c):
    parts = [c["編號"], c["名稱"]]
    if c["產品"]:
        parts.append(f"／{c['產品']}")
    if c["統編"]:
        parts.append(f"（{c['統編']}）")
    return " ".join(p for p in parts if p)


def _apply(c, targets):
    """把客戶資料寫進該模式的輸入欄。targets：{"client"|"tax"|"product": session key}。"""
    vals = {"client": c["名稱"], "tax": c["統編"], "product": c["產品"]}
    for f, key in targets.items():
        if key and vals.get(f) is not None:
            st.session_state[key] = vals[f]
    st.session_state[SS_CUSTOMER] = c


def _sync_to_mode(c, targets):
    """帶入客戶後切換 CUE 類型（如組合快排→一般CUE）：這個類型的客戶欄位是空的就補上帶入的客戶。
    12-17 業務回報：上方顯示 Ragic 客戶傑立悠，下方客戶名稱卻是預設的萬國通路、統編空白。"""
    vals = {"client": c.get("名稱"), "tax": c.get("統編"), "product": c.get("產品")}
    for f, key in targets.items():   # 只補還沒填過的欄（讀回存檔、業務手改過的名稱不蓋掉）
        if key and vals.get(f) and not str(st.session_state.get(key) or "").strip():
            st.session_state[key] = vals[f]


def customer_picker(targets, key_prefix, expanded=False):
    """「從 Ragic 帶入客戶」區塊，放在客戶名稱欄位之上。
    targets：{"client": key, "tax": key, "product": key}，值為該模式輸入欄的 session key
    （一般CUE 傳 temp_* 預設值 key）。未登入時只顯示提示。"""
    pend = st.session_state.pop(SS_CUST_FILL, None)
    if pend:   # 只填空白欄，不蓋掉業務已輸入的名稱
        vals = {"client": pend.get("名稱"), "tax": pend.get("統編"), "product": pend.get("產品")}
        for f, key in targets.items():
            if key and vals.get(f) and not str(st.session_state.get(key) or "").strip():
                st.session_state[key] = vals[f]
    sel = st.session_state.get(SS_CUSTOMER)
    if sel:
        _sync_to_mode(sel, targets)
    title = f"🔗 Ragic 客戶：{sel['編號']} {sel['名稱']}" if sel else "🔎 從 Ragic 帶入客戶"
    exp = st.expander(title, expanded=expanded)
    if sel and current_user():   # 廣告名稱放在收合區塊外，帶入後直接看得到（12-16 Jonathan：收在裡面找不到）
        with st.container(border=True):
            _ad_name_box(sel, targets, key_prefix)
        import order_check
        order_check.customer_warning(sel)
    with exp:
        if not current_user():
            st.caption("請先在左側以 Ragic 帳號登入。")
            return
        if sel:
            st.caption(f"客戶編號 {sel['編號']}｜{sel['類別'] or '—'}｜統編 {sel['統編'] or '—'}｜"
                       f"現折 {sel['現折'] or '—'}％｜退佣 {sel['退佣'] or '—'}％｜付款 {sel['付款條件'] or '—'}")
            st.caption("要改 CUE 上顯示的客戶名稱，直接改下方客戶名稱欄（組合快排在「客戶名稱／業務…」展開區）；"
                       "改名不影響訂檔，送 Ragic 仍以這個客戶編號為準。")
            if st.button("取消帶入", key=f"{key_prefix}_cust_clear"):
                st.session_state.pop(SS_CUSTOMER, None)
                for k in (f"{key_prefix}_ad_pick", f"{key_prefix}_ad_new"):
                    st.session_state.pop(k, None)
                st.rerun()
        q = st.text_input("輸入統一編號、客戶名稱或客戶編號", key=f"{key_prefix}_cust_q")
        if not q.strip():
            return
        try:
            found = _search(q.strip())
        except Exception as e:  # noqa: BLE001
            st.error(f"查詢 Ragic 失敗：{e}")
            return
        if not found:
            st.info("查無此客戶，可在下方「新增客戶」。")
            return
        idx = st.selectbox(f"找到 {len(found)} 筆（同客戶不同產品會分開列）", range(len(found)),
                           format_func=lambda i: _cust_label(found[i]), key=f"{key_prefix}_cust_pick")
        newad = st.text_input("📝 廣告名稱（要用新的才填；不填＝用上面選的產品名稱）", key=f"{key_prefix}_cust_newad",
                              placeholder="例：2027 春節檔",
                              help="同客戶換新廣告名稱，不用在 Ragic 重建客戶；帶入後也可在下方「📝 廣告名稱」切換或複製客戶存回 Ragic。")
        if st.button("帶入這個客戶", key=f"{key_prefix}_cust_apply", type="primary"):
            _apply(found[idx], targets)
            if newad.strip():   # 沿用這個客戶編號，只換產品名稱
                _set_product(targets, newad.strip())
            st.session_state.pop(f"{key_prefix}_ad_pick", None)   # 廣告名稱選單跟著新客戶重來
            st.rerun()


# =============================================================================
# 廣告名稱：同客戶換／新增廣告名稱（spec docs/specs/廣告名稱切換與複製客戶.md）
# =============================================================================
def _siblings_of(sel):
    q = str(sel.get("統編") or sel.get("名稱") or "").strip()
    try:
        found = _search(q) if q else []
    except Exception:  # noqa: BLE001
        found = []
    return ad_names.siblings(sel, found)


def _customer_raw(rid):
    """讀 Ragic 客戶單筆完整資料（中文欄名）；讀不到回空 dict。"""
    try:
        d = rf._get_json(rf.form_url(rf.FORM_CUSTOMER, rid) + "?api&v=3")
    except Exception:  # noqa: BLE001
        return {}
    rec = d.get(str(rid)) if isinstance(d, dict) else None
    return rec if isinstance(rec, dict) else {}


def _set_product(targets, name):
    key = targets.get("product")
    if key:
        st.session_state[key] = name


def _start_copy(sel, name):
    raw = _customer_raw(sel.get("rid"))
    if not raw:
        st.error("讀不到這個客戶在 Ragic 的完整資料，請稍後再試或直接用「➕ 新增客戶到 Ragic」手填。")
        return False
    for k in [k for k in st.session_state if str(k).startswith(NEWCUST_PREFIX + "_")]:
        del st.session_state[k]   # 清掉舊輸入，預填值才會生效
    st.session_state[SS_NEWCUST_PF] = ad_names.prefill_from_raw(raw, name)
    return True


def _ad_name_box(sel, targets, key_prefix):
    """帶入客戶後：選這個客戶在 Ragic 已有的廣告名稱，或新增（只用在這張 CUE／複製客戶存回 Ragic）。"""
    sibs = _siblings_of(sel)
    names = [str(c.get("產品") or "（未填產品）") for c in sibs]
    opts = names + [ad_names.NEW_OPTION]
    pk = f"{key_prefix}_ad_pick"
    if st.session_state.get(pk) not in opts:
        st.session_state[pk] = names[0]
    choice = st.selectbox(f"📝 廣告名稱（這個客戶在 Ragic 有 {len(names)} 個）", opts, key=pk,
                          help="選既有的會改帶那一筆客戶（客戶編號跟著換）；客戶相同、廣告名稱是新的，選最下面「＋ 新的廣告名稱」。")
    if choice == ad_names.NEW_OPTION:
        new = st.text_input("輸入新的廣告名稱", key=f"{key_prefix}_ad_new", placeholder="例：2027 春節檔")
        b1, b2 = st.columns(2)
        if b1.button("只用在這張 CUE", key=f"{key_prefix}_ad_use", disabled=not new.strip(),
                     help="沿用目前的客戶編號訂檔，只把產品名稱改成新名稱；Ragic 客戶表不新增。"):
            _set_product(targets, new.strip())
            st.rerun()
        if b2.button("複製此客戶建新產品", key=f"{key_prefix}_ad_copy", disabled=not new.strip(),
                     help="把這個客戶的資料全部預填到右邊「➕ 新增客戶到 Ragic」，只換廣告名稱，檢查後送出。"):
            if _start_copy(sel, new.strip()):
                _set_product(targets, new.strip())
                st.rerun()
        return
    if choice != names[0]:
        _apply(sibs[names.index(choice)], targets)
        st.rerun()


# =============================================================================
# 新增客戶
# =============================================================================
@st.cache_data(ttl=3600, show_spinner=False)
def _options(field_name):
    try:
        return rf.customer_field_options(field_name)
    except Exception:  # noqa: BLE001
        return []


def _multi(label, opts, key, default=None):
    return st.multiselect(label, opts, default=[d for d in (default or []) if d in opts], key=key,
                          accept_new_options=True) if opts else \
        [x.strip() for x in st.text_input(label + "（多個以、分隔）", key=key).split("、") if x.strip()]


def _pick(label, opts, key, default=""):
    if opts:
        all_opts = [""] + opts + ([default] if default and default not in opts else [])
        idx = all_opts.index(default) if default in all_opts else 0
        return st.selectbox(label, all_opts, index=idx, key=key, accept_new_options=True)
    return st.text_input(label, default, key=key)


def render_new_customer(key_prefix=NEWCUST_PREFIX, expanded=False):
    """新增成交客戶（Ragic forms13/3）。必填齊才能送；未開啟寫入時只乾跑顯示內容。
    有「複製此客戶建新產品」的預填值時，欄位先帶原客戶資料（只換產品名稱）。"""
    u = current_user()
    pf = st.session_state.get(SS_NEWCUST_PF) or {}
    with st.expander("➕ 新增客戶到 Ragic" + ("（複製客戶建新產品）" if pf else ""), expanded=expanded or bool(pf)):
        if not u:
            st.caption("請先在左側以 Ragic 帳號登入。")
            return
        if pf:
            st.info(f"已複製「{pf.get('name', '')}」的資料，產品名稱填「{pf.get('product', '')}」。"
                    "請確認初次託播金額等欄位後送出。")
            if st.button("取消複製（清空表單）", key=f"{key_prefix}_pf_clear"):
                st.session_state.pop(SS_NEWCUST_PF, None)
                for kk in [kk for kk in st.session_state if str(kk).startswith(key_prefix + "_")]:
                    del st.session_state[kk]
                st.rerun()
        d = rf.CustomerDraft()
        k = lambda s: f"{key_prefix}_{s}"
        v = lambda f, dflt="": pf.get(f) or dflt
        cats = list(rf.CUSTOMER_CATEGORY_OPTIONS)
        if v("cat") and v("cat") not in cats:
            cats.append(v("cat"))
        c1, c2 = st.columns(2)
        with c1:
            d.客戶名稱 = st.text_input("客戶名稱 *", v("name"), key=k("name"))
            d.統一編號 = st.text_input("統一編號 *", v("tax"), key=k("tax"))
            d.產品名稱 = st.text_input("產品名稱 *", v("product"), key=k("product"))
            d.客戶類別 = st.selectbox("客戶類別 *", cats, index=cats.index(v("cat")) if v("cat") else 0, key=k("cat"))
            d.產業別 = _pick("產業別 *", _options("產業別"), k("industry"), default=v("industry"))
            d.初次託播金額 = st.text_input("初次託播金額（含稅）*", v("amount"), key=k("amount"))
        with c2:
            d.業務 = _pick("業務 *", _options("業務"), k("sales"), default=v("sales", u["name"]))
            d.主管 = _pick("主管", _options("主管"), k("manager"), default=v("manager"))
            d.客服 = _multi("客服 *", _options("客服"), k("cs"), default=v("cs", []))
            d.付款條件 = _pick("付款條件 *", rf.PAYMENT_TERM_OPTIONS, k("terms"), default=v("terms"))
            d.付款方式 = _multi("付款方式 *", rf.PAYMENT_METHOD_OPTIONS, k("paymethod"), default=v("paymethod", []))
            pc1, pc2 = st.columns(2)
            d.現折pct = pc1.text_input("現折 %", v("disc"), key=k("disc"))
            d.退佣pct = pc2.text_input("退佣 %", v("rebate", "0"), key=k("rebate"))
        c3, c4 = st.columns(2)
        with c3:
            d.承辦人 = st.text_input("承辦人（客戶窗口）*", v("contact"), key=k("contact"))
            d.職稱 = st.text_input("職稱", v("title"), key=k("title"))
            d.專線分機 = st.text_input("專線分機 *", v("phone"), key=k("phone"), placeholder="例：02-2396-3000 #305")
            d.電子郵件 = st.text_input("電子郵件", v("email"), key=k("email"))
        with c4:
            d.帳款聯絡人 = st.text_input("帳款聯絡人 *", v("ar"), key=k("ar"))
            # Ragic 帳款聯絡人另有必填「專線/分機2」（12-01 業務回報：漏送 → 被拒且訊息看不出是哪一個）
            _same = not pf or (v("ar_phone") or v("phone")) == v("phone")
            if st.checkbox("帳款聯絡人電話同承辦人", value=_same, key=k("ar_same")):
                d.帳款專線分機 = d.專線分機
            else:
                d.帳款專線分機 = st.text_input("帳款聯絡人專線分機 *", v("ar_phone"), key=k("ar_phone"),
                                               placeholder="例：02-2396-3000 #305")
            d.通訊地址 = st.text_input("通訊地址 *", v("addr"), key=k("addr"))
            dc1, dc2 = st.columns(2)
            _close = dc1.date_input("每月結帳日 *", value=pf.get("close"), key=k("close"))
            _bill = dc2.date_input("每月請款日 *", value=pf.get("bill"), key=k("bill"))
            d.每月結帳日 = _close.strftime("%Y/%m/%d") if _close else ""
            d.每月請款日 = _bill.strftime("%Y/%m/%d") if _bill else ""
        d.客戶重要注意事項 = st.text_input("客戶重要注意事項 *", v("note", "無"), key=k("note"))
        reuse = ""
        if pf.get("file"):
            if st.checkbox(f"沿用原客戶的工商登記公示資料（{ad_names.file_name(pf['file'])}）", value=True, key=k("reuse_biz")):
                reuse = pf["file"]
        biz = None if reuse else st.file_uploader("工商登記公示資料（PDF）*", type=["pdf"], key=k("biz"))

        miss = rf.missing_required_customer(d)["blocking"]
        if not biz and not reuse:
            miss.append("工商登記公示資料（上傳 PDF）")
        if miss:
            st.warning("尚缺必填：" + "、".join(m.split("（")[0] for m in miss))

        live = write_enabled()
        with st.popover("👀 預覽將寫入 Ragic 的內容"):
            st.json({"表單": rf.FORM_CUSTOMER, "欄位": rf.customer_payload_json(d),
                     "附件": biz.name if biz else (ad_names.file_name(reuse) if reuse else None)})
        if not live:
            st.info("目前為**乾跑模式**：只預覽、不會寫入 Ragic（管理者在 Secrets 設 RAGIC_WRITE_ENABLED 後才會正式寫入）。")
        if st.button("送出新增客戶", key=k("submit"), type="primary", disabled=bool(miss) or not live):
            _submit_customer(d, biz, reuse)


def _download_customer_file(fv):
    """下載原客戶的附件（hash@檔名）；失敗回 None。"""
    from config import DEFAULT_RAGIC_KEY
    from ragic_booking import cue2
    return cue2.download_file(rf.form_url(rf.FORM_CUSTOMER), DEFAULT_RAGIC_KEY, fv)


def _submit_customer(d, biz, reuse=""):
    from ragic_booking import write as rw
    if biz is not None:
        fname, content = biz.name, biz.getvalue()
    else:
        fname, content = ad_names.file_name(reuse), _download_customer_file(reuse)
        if not content:
            st.error("下載原客戶的工商登記公示資料失敗：請取消勾選「沿用」，改上傳 PDF。")
            return
    tuples = rf.customer_form_tuples(d)
    with tempfile.TemporaryDirectory() as td:
        path = os.path.join(td, os.path.basename(fname) or "工商登記.pdf")
        with open(path, "wb") as f:
            f.write(content)
        res = rw.create_record_with_files(rf.FORM_CUSTOMER, tuples, {rf.CustomerWriteF.工商登記公示資料: path})
    if not res.ok:
        st.error(f"新增失敗：{res.error}")
        return
    copied = bool(st.session_state.pop(SS_NEWCUST_PF, None))
    if copied:
        st.success(f"已新增「{d.產品名稱}」（Ragic 紀錄 {res.rid}）。到左邊「📝 廣告名稱」選它，就會改帶這一筆（客戶編號由 Ragic 自動產生）。")
    else:
        st.success(f"已新增客戶（Ragic 紀錄 {res.rid}）。客戶編號由 Ragic 自動產生，可用上方搜尋帶入。")
    st.cache_data.clear()


# =============================================================================
# 第 2 期：CUE 存檔（新建／更新版本）與「我的 CUE」讀回
# =============================================================================
SS_RECORD = "cue_record"
NAV_KEY = "_nav_cue_mode"   # 開啟存檔後要切換到的製作模式（app 在畫「製作模式」前套用）   # 目前編輯中的 Ragic 存檔 {"rid","serial","mode","snap"}

# 快照 mode → (製作模式 radio 值, 代理商子模式)
MODE_NAV = {
    "簡易模式": ("簡易模式", None),
    "一般CUE": ("一般CUE", None),
    "年約季約細CUE": ("年約季約細CUE", None),
    "專案CUE": ("專案CUE", None),
    "健康視CUE": ("健康視CUE", None),
    "代理商一鍵": ("代理商CUE", "一鍵CUE（模板）"),
    "代理商CUE": ("代理商CUE", "自訂代理商CUE"),
}


def capture(keys):
    """從 session 取出 keys 中存在的值（供快照 restore）。"""
    return {k: st.session_state[k] for k in keys if k in st.session_state}


def _ragic_conn():
    return st.session_state.get("ragic_url"), st.session_state.get("ragic_key")


def json_copy(obj):
    import json
    return json.loads(json.dumps(obj, ensure_ascii=False))


SIGNBACK_FIELD = "1015884"   # cue/2「客戶回簽/業務認簽」附件欄（送出訂檔時上傳客戶回簽檔）


def reviewers():
    """營運主管／管理員的 Ragic 信箱（Secrets RAGIC_REVIEWERS，逗號分隔）。"""
    raw = str(_secret("RAGIC_REVIEWERS", "")).replace("，", ",")
    return {x.strip().lower() for x in raw.split(",") if x.strip()}


def is_reviewer():
    """營運主管：信箱在 RAGIC_REVIEWERS 名單，或已用主管密碼登入。"""
    u = current_user()
    return bool(st.session_state.get("is_supervisor") or (u and u.get("email", "").lower() in reviewers()))


def is_service():
    """客服：可看到、處理所有業務的 CUE 並送出訂檔（不能核准加贈）。群組名見 Secrets RAGIC_SERVICE_GROUPS。"""
    import order_check
    return order_check.is_service(current_user(), _secret("RAGIC_SERVICE_GROUPS", ""))


def can_book():
    """可真的申請 CUE號／送出訂檔的人：客服、RAGIC_REVIEWERS 名單的主管信箱，或開發者登入。
    測試期間開放業務試用，只能存檔／下載，不能動到正式 CUE號與訂檔（主管密碼不算，避免業務知道密碼就能送）。"""
    u = current_user() or {}
    if u and sales_can_book():   # 2026-11-27 主管：出題讓業務測到訂檔（測試期保護仍在：cue/6、每月上限、【newcue 系統測試】）
        return True
    return bool(u) and (u.get("email", "").lower() in reviewers() or "開發者" in (u.get("groups") or []) or is_service())


def sales_can_book():
    """Secrets RAGIC_SALES_CAN_BOOK="true"：開放所有登入的業務申請 CUE號／送出訂檔（測完改回 false 或刪除）。"""
    return str(_secret("RAGIC_SALES_CAN_BOOK", "")).strip().lower() in ("1", "true", "yes")


BOOK_DENIED = "限客服／主管操作（業務請存檔後通知客服送出）"


def booking_enabled():
    """送出時是否真的寫入 CUE號申請／訂檔（正式表單，預設關閉）。"""
    return str(_secret("RAGIC_BOOKING_ENABLED", "")).strip().lower() in ("1", "true", "yes")


def invoice_enabled():
    """送出訂檔後是否接著建立發票申請單（正式表單，財務會直接看到，預設關閉）。"""
    return booking_enabled() and str(_secret("RAGIC_INVOICE_ENABLED", "")).strip().lower() in ("1", "true", "yes")


def test_mode():
    """測試期：程式申請的 CUE號／訂檔都記到 cue/6、訂檔需求說明加測試標記、每月 CUE號有上限。
    預設開；正式上線時 Secrets RAGIC_TEST_MODE="false" 關掉。"""
    return str(_secret("RAGIC_TEST_MODE", "true")).strip().lower() not in ("0", "false", "no")


def test_limit():
    try:
        return int(str(_secret("RAGIC_TEST_CUE_LIMIT", "")).strip() or 15)
    except ValueError:
        return 15


@st.cache_data(ttl=60, show_spinner=False)
def _test_month_count():
    from ragic_booking import test_log
    return test_log.count_this_month()


def my_code(u):
    import cue_registry as reg
    return reg.sales_code(u.get("name", ""), u.get("email", ""), reg.parse_overrides(_secret("RAGIC_SALES_CODES", "")))


@st.cache_data(ttl=60, show_spinner=False)
def all_saved(url, key):
    """cue/2 全部有快照的存檔 [(紀錄, 快照)]（新到舊）。"""
    import cue_store as cs
    from ragic_booking import cue2
    out = []
    for rec in cue2.list_all(url, key):
        snap = cs.parse_snapshot(cue2.details_of(rec))
        if snap:
            out.append((rec, snap))
    return out


def _new_save_no(u):
    """第一次存檔的編號：同代碼同年最大流水 +1（直接讀 Ragic，不用快取）。"""
    import cue_registry as reg
    all_saved.clear()
    url, key = _ragic_conn()
    nos = [s.get("save_no") for _r, s in all_saved(url, key)]
    return reg.next_no(my_code(u), nos)


def _upload_dict(files, style=None):
    """files（dict 或產生 dict 的函式）→ (files dict, cue/2 附件 {欄位ID: (檔名, bytes, mime)})。"""
    from config import RAGIC_MAP
    if callable(files):   # 合併多波附件較耗時，只在真的要用時才產生
        with st.spinner("產生檔案中…"):
            files = files()
    up = {}
    xl, pdf = (files or {}).get("xlsx"), (files or {}).get("pdf")
    if xl:
        up[RAGIC_MAP["file_xls"]] = (xl[0], xl[1], "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    if pdf and pdf[1]:
        up[RAGIC_MAP["file_pdf"]] = (pdf[0], pdf[1], "application/pdf")
    if style is not None and RAGIC_MAP.get("file_style_xls"):
        up[RAGIC_MAP["file_style_xls"]] = (style.name, style.getvalue(), "application/octet-stream")
    return files or {}, up


_XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _render_downloads(files, key_prefix, saved_ok):
    """存檔後才能下載（第 5 期：每張出過的 CUE 都納入統計）。files["extra"]＝各波個別檔案。"""
    if not saved_ok:
        st.caption("⬇️ 存檔後即可下載 Excel／PDF（內容有修改需再存一次）。")
        return
    can_x = st.session_state.get("is_supervisor", False) or st.session_state.get("allow_sales_excel_download", True)
    can_p = st.session_state.get("is_supervisor", False) or st.session_state.get("allow_sales_pdf_download", True)
    if callable(files):
        cache = f"{key_prefix}_dl_files"
        if cache not in st.session_state:
            if not st.button("📦 產生下載檔", key=f"{key_prefix}_dl_make"):
                return
            st.session_state[cache], _ = _upload_dict(files)
        files = st.session_state[cache]
    items = []
    if files.get("xlsx") and can_x:
        items.append(("⬇️ 下載 Excel", files["xlsx"][0], files["xlsx"][1], _XLSX))
    if files.get("pdf") and files["pdf"][1] and can_p:
        items.append(("⬇️ 下載 PDF", files["pdf"][0], files["pdf"][1], "application/pdf"))
    for label, name, data, mime in files.get("extra") or []:
        if (mime == _XLSX and can_x) or (mime != _XLSX and can_p):
            items.append((label, name, data, mime))
    if not items:
        st.caption("下載已由主管關閉")
        return
    cols = st.columns(min(len(items), 4))
    for i, (label, name, data, mime) in enumerate(items):
        cols[i % len(cols)].download_button(label, data, name, mime=mime, key=f"{key_prefix}_dl_{i}")


def render_save_panel(snap, *, files=None, legacy_details="", extra_fields=None, key_prefix="save",
                      allow_style_excel=True, save_block=None, booking=True):
    """存檔到 Ragic（cue/2）＋下載＋送出訂檔。
    - 第一次存檔給存檔編號（P2610-023）並記存檔人；同一份再存＝更新同一筆、版本 +1、編號不變。
    - 存檔後且內容未再改動才可下載。
    - 送出訂檔＝立即申請 CUE號＋建立各波訂檔＝成交；已訂檔後修改則更新原訂檔。
    files：{"xlsx": (檔名, bytes), "pdf": (檔名, bytes), "extra": [(按鈕, 檔名, bytes, mime)]}，或回傳該 dict 的函式。
    booking=False：只存檔／下載，不顯示訂檔區與送出鈕（目前各模式都支援訂檔）。"""
    import cue_registry as reg
    import cue_store as cs
    from config import RAGIC_MAP
    from ragic_booking import cue2

    st.markdown("---")
    msg_key = f"{key_prefix}_saved_msg"
    rec = st.session_state.get(SS_RECORD)
    linked = rec if rec and rec.get("mode") == snap.get("mode") else None
    lsnap = (linked or {}).get("snap") or {}
    import invoice_ui
    invoice_ui.render(snap, base=lsnap or None)   # 寫進 snap["invoice"]，之後的異動比對、存檔、訂檔都用它
    st.markdown("#### ☁️ 存檔到 Ragic")
    pv = lsnap.get("version", 0)
    dirty = bool(linked) and cs.has_changes(lsnap, snap)
    st.session_state["_cue_dirty"] = dirty
    if dirty:
        st.warning(f"⚠️ 內容已修改，尚未存檔（Ragic 上目前是 v{pv}）")
    elif st.session_state.get(msg_key):
        st.success(st.session_state[msg_key])
        show_invoice_msgs(msg_key + "_inv")
    if linked:
        _status_line(lsnap)
    if booking:
        import flow_steps
        flow_steps.render(lsnap if linked and not dirty else dict(json_copy(snap), cue_apply=(lsnap or {}).get("cue_apply")), bool(linked) and not dirty,
                          bool(((lsnap or {}).get("review") or {}).get("signback")))

    u = current_user()
    if not u:
        st.caption("以 Ragic 帳號登入後才能存檔與下載（每張出過的 CUE 都會記錄編號、納入統計）。")
        return

    as_new = True
    if linked:
        choice = st.radio("存檔方式", [f"更新 {reg.display_no(lsnap) or '#' + str(linked['rid'])}（v{pv} → v{pv + 1}）",
                                       "另存為新的一筆（新編號）"], key=f"{key_prefix}_how", horizontal=True)
        as_new = choice.startswith("另存")
        if not as_new:
            st.caption("本次異動：" + "；".join(cs.diff_summary(lsnap, snap)))
        if st.button("🆕 開新的 CUE（清空重來）", key=f"{key_prefix}_unlink"):
            request_new_cue()
    s = cs.summarize(snap)
    st.caption(f"{s['waves']} 波｜{(s['platform_detail'] or s['platform']).replace('家樂福', '萬家福．樂家康')}｜{s['seconds']}秒｜"
               f"總檔次 {s['total_spots']:,}｜實收合計 ${s['net_total']:,}")

    style = None
    if allow_style_excel:
        style = st.file_uploader("自調外觀 Excel（選填）", type=["xlsx", "xlsm", "xls"], key=f"{key_prefix}_style",
                                 help="僅能調整外觀及呈列方式，請勿調整每日檔次及金額（訂檔以程式資料為主）。")

    prev = None if as_new else lsnap
    final = cs.carry_over(prev, cs.next_version(prev, json_copy(snap), u["name"]))
    owner = reg.owner_of(final)
    ops_edit = bool(owner) and owner.get("email") and owner.get("email") != u.get("email") and is_reviewer()
    if ops_edit:   # 營運主管替業務加贈／調整：特別標記
        final["ops"] = {"by": u["name"], "at": final["history"][-1]["at"], "note": "營運加贈"}
        final["history"][-1]["changes"] = ["【營運加贈】"] + final["history"][-1]["changes"]
        st.info(f"🎁 你正在修改 {owner.get('name', '')} 的 CUE，存檔會標記「營運加贈」。")
    live = write_enabled()
    saved_ok = bool(linked) and not dirty
    save_slot = st.container()      # 存檔鈕放在下載上方（要等下面算完才知道能不能按）
    _render_downloads(files, key_prefix, saved_ok)

    booked_before = bool(final.get("booking"))
    saver = None
    if linked and not dirty and not as_new:
        def saver(fn):
            new = json_copy(lsnap)
            fn(new)
            return _save_snapshot_only(linked, new, legacy_details)
    od = render_order_preview(final, key_prefix, prev_review=(prev or {}).get("review"),
                              update=booked_before, cue_saver=saver, serial=str((linked or {}).get("serial") or "")) if booking and can_book() \
        else _auto_order(final) if booking else {"params": {}, "missing": [], "signback": None}
    if not live:
        st.info("目前為**乾跑模式**：只預覽、不會寫入 Ragic。")
    with st.expander("👀 預覽將寫入 Ragic 的內容（仿 Ragic 畫面）", expanded=False):
        import ragic_order_preview as rp
        att = (["（存檔時產生 Excel／PDF）"] if callable(files) else
               [f[0] for k, f in (files or {}).items() if f and k != "extra"]) + ([style.name] if style else [])
        t_cue, t_order, t_inv = st.tabs(["CUE 存檔", "訂檔（送出訂檔時）", "🧾 發票申請"])
        with t_cue:
            st.caption(f"動作：{'新建（存檔時給編號）' if as_new else '更新紀錄 #' + str(linked['rid'])}｜"
                       f"狀態：{cs.status_of(final)}｜本次異動：{'；'.join(final['history'][-1].get('changes', []))}")
            st.html(rp.cue2_html(cs.ragic_fields(final, RAGIC_MAP, extra_fields), files=att,
                                 serial="" if as_new else str(linked.get("serial") or ""),
                                 action="新建" if as_new else "更新"))
        with t_order:
            if od.get("orders"):
                _ragic_preview(od["orders"], od.get("signback") or ((prev or {}).get("review") or {}).get("signback"),
                               od.get("materials"), link={"產業別": (final.get("customer") or {}).get("產業別", "")})
            else:
                st.caption("尚無訂檔內容（請先帶入客戶）。")
        with t_inv:
            _invoice_preview(final, od.get("orders"), od.get("signback") or ((prev or {}).get("review") or {}).get("signback"))

    has_sign = bool(od["signback"] or ((prev or {}).get("review") or {}).get("signback"))
    block = ([] if live else ["乾跑模式"]) + ([] if booking_enabled() else ["訂檔寫入未開放（RAGIC_BOOKING_ENABLED）"]) \
        + ([] if can_book() else [BOOK_DENIED]) + od["missing"] + ([] if has_sign else ["客戶回簽檔"])
    if save_block:   # 呼叫端指定的存檔必填（如簡易模式的請款月份、付款兌現日）
        st.warning("存檔前請先在上方「客戶名稱／業務／產品／付款／甲乙方」填寫：" + "、".join(save_block))
        block = list(save_block) + block
    _g = final.get("gift") or {}
    if _g.get("status") in ("待核准", "退回"):   # 第二階段 2-5：加贈未核准不能送出訂檔
        block = block + [f"加贈回饋 {_g.get('pct')}% " + ("待主管核准（先存檔，主管核准後再送出）" if _g["status"] == "待核准" else "主管未核准")]
    if booking and not block:   # 其他都齊了才出現核對清單，避免出 CUE 階段頁面太長
        block = order_confirm(final, od, key_prefix, dirty=dirty or not linked,
                              version=f"v{pv}" if linked and not as_new else "這次存檔的新版本",
                              prev_sign=((prev or {}).get("review") or {}).get("signback", ""))
    b2 = st.container()
    do_save = save_slot.button("💾 存檔到 Ragic", key=f"{key_prefix}_btn", type="primary",
                        disabled=not live or bool(save_block))
    if not booking:
        b2.caption("此類 CUE 尚不支援從這裡送出訂檔，請先在 Ragic 手動建立訂檔。")
        block = ["不支援送出訂檔"]
    if booking and not can_book():
        b2.info("📨 客戶回簽後，由客服到「📁 CUE 管理」送出訂檔與發票申請。")
    do_book = booking and can_book() and b2.button("📨 存檔並" + ("送出更新訂檔" if booked_before else "送出訂檔（成交）"),
                        key=f"{key_prefix}_submit", disabled=bool(block),
                        help=("尚缺：" + "、".join(block)) if block else
                        "以上面的 CUE號 建立各波訂檔（已訂檔則更新原訂檔），算成交。")
    if block and booking and can_book():   # 宜歆 10/27 #13：按鈕變灰只在滑鼠提示寫原因，看不到 → 直接列出
        b2.caption("⚠️ 還不能送出，尚缺：" + "、".join(block))
    if linked and is_reviewer() and (lsnap.get("gift") or {}).get("status") == "待核准" and not dirty:
        with st.expander("🎁 主管核准：加贈回饋申請", expanded=True):
            if render_gift_review_box(lsnap, lambda new: _save_snapshot_only(linked, new, legacy_details), key_prefix):
                st.rerun()
    if not (do_save or do_book):
        return

    if as_new:
        final["save_no"] = _new_save_no(u)
        final["owner"] = {"name": u["name"], "email": u.get("email", ""), "code": my_code(u)}
    url, key = _ragic_conn()
    files_d, up = _upload_dict(files, style)
    save_rid = None if as_new else linked["rid"]
    fail_msg = ""
    if save_rid:
        import save_guard
        clash = save_guard.conflict(url, key, save_rid, lsnap)
        if clash:
            st.error(clash + "。")
            return
    if do_book:
        res = _book(final, od, files_d, rid=save_rid)
        if not res.get("ok"):
            if not res.get("orders"):
                st.error(f"送出訂檔失敗：{res.get('error')}")
                return
            # 部分波段已建立：記進快照，修正後重送只補沒完成的（不重建、不重申請 CUE號）
            final["booking"] = book_record(final, res, u["name"], ok=False)
            fail_msg = (f"⚠️ 送出訂檔未完成：{res.get('error')}。已建立的訂檔已記錄，"
                        "修正後再按送出不會重複建立。")
        else:
            cs.mark_booked(final, u["name"], od["params"], book_record(final, res, u["name"], ok=True))
            final["history"][-1]["changes"] += res.get("summary") or []
            if res.get("warning"):
                fail_msg = (f"✅ 已送出訂檔：CUE號 {res.get('cue_id', '')}。"
                            f"⚠️ 提醒：{res['warning']}（訂檔已在 Ragic，不用刪）")
        if od["signback"]:
            final["review"]["signback"] = od["signback"].name
            up[SIGNBACK_FIELD] = (od["signback"].name, od["signback"].getvalue(), "application/octet-stream")
        elif (prev or {}).get("review", {}).get("signback"):
            final["review"]["signback"] = prev["review"]["signback"]
    fields = cs.ragic_fields(final, RAGIC_MAP, extra_fields)
    fields[RAGIC_MAP["details"]] = cs.details_text(final, legacy_details)
    with st.spinner("存檔中…"):
        res = cue2.save_record(url, key, fields, up, rid=save_rid)
    if not res.ok:
        extra = f"（訂檔已建立：CUE號 {final['booking'].get('cue_id')}，請記下並通知系統管理員）" if do_book else ""
        st.error(f"存檔失敗：{res.error}{extra}")
        return
    st.session_state[SS_RECORD] = {"rid": res.rid, "serial": res.serial, "mode": snap.get("mode"), "snap": final}
    st.session_state[f"{key_prefix}_dl_files"] = files_d   # 存檔時產生的檔案直接給下載用，免再按「產生下載檔」
    st.session_state[msg_key] = fail_msg or (f"✅ 已存檔 {reg.display_no(final)}（v{final['version']}）"
                                             + (f"，已送出訂檔：CUE號 {final['booking'].get('cue_id')}"
                                                if do_book else "，可下載"))
    st.session_state[msg_key] += _notify_gift_request(final, prev)
    if do_book and final.get("invoice_apply"):
        st.session_state[msg_key + "_inv"] = final["invoice_apply"]
    all_saved.clear()
    st.cache_data.clear()
    st.rerun()


def _notify_gift_request(final, prev):
    """主管 11/27：業務的加贈申請（新的或 % 改了）存檔後 Email 通知主管。回傳附在存檔訊息後的文字。"""
    g, pg = final.get("gift") or {}, (prev or {}).get("gift") or {}
    if g.get("status") != "待核准" or (pg.get("status") == "待核准" and pg.get("pct") == g.get("pct")):
        return ""
    try:
        import cue_registry as reg
        import mail_notify as mn
        subj, body = mn.gift_request_mail(final, reg.display_no(final), _secret("APP_URL", ""))
        ok, msg = mn.send(_secret, subj, body)
    except Exception as e:  # noqa: BLE001  通知失敗不影響存檔
        ok, msg = False, str(e)
    return f"；🎁 {msg}" if ok else f"；🎁 加贈申請未寄出通知（{msg}），請自行通知主管核准"


def oc_current(snap):
    from ragic_booking import order_from_cue as oc
    return oc.current_cue(snap).get("cue_id", "")


def datetime_now():
    from datetime import datetime
    return datetime.now().strftime("%Y-%m-%d %H:%M")


def _book(snap, od, files_d, rid=None, signback_bytes=None, serial=""):
    """申請 CUE號＋建立各波訂檔（已訂檔過則更新原訂檔）。附件＝本 CUE Excel＋客戶回簽檔。"""
    import os
    import tempfile

    from ragic_booking import cue2
    from ragic_booking import fields as rf
    from ragic_booking import order_from_cue as oc

    p = od["params"]
    if not oc.current_cue(snap).get("cue_id"):
        return {"ok": False, "error": "尚未申請 CUE號（請先申請，或輸入已申請的 CUE號）"}
    orders = _orders(snap, p, (current_user() or {}).get("name", "") or reg_owner_name(snap))
    url, key = _ragic_conn()
    with st.spinner("申請 CUE號、建立／更新訂檔中…"), tempfile.TemporaryDirectory() as td:
        att = {}
        if files_d.get("xlsx"):
            path = os.path.join(td, files_d["xlsx"][0])
            with open(path, "wb") as f:
                f.write(files_d["xlsx"][1])
            att[rf.OrderF.訂檔CUE表] = path
        sb_name, sb_data = None, None
        if od.get("signback"):
            sb_name, sb_data = od["signback"].name, od["signback"].getvalue()
        elif rid:   # 沿用上次附在 cue/2 的回簽檔
            val = (cue2.get_record(url, key, rid) or {}).get(SIGNBACK_FIELD)
            val = val[0] if isinstance(val, list) and val else val
            if val:
                sb_name, sb_data = val.split("@", 1)[-1], cue2.download_file(url, key, val)
        if sb_data:
            path = os.path.join(td, sb_name)
            with open(path, "wb") as f:
                f.write(sb_data)
            att[rf.OrderF.客戶回簽檔] = path
        for n, m in enumerate(od.get("materials") or [], 1):   # 列號與 build_orders 的 素材明細 同序
            for fkey, up in zip(rf.material_file_keys(n), (m.get("音檔"), m.get("文案"))):
                if up:
                    mdir = os.path.join(td, f"m{n}")
                    os.makedirs(mdir, exist_ok=True)
                    path = os.path.join(mdir, up.name)
                    with open(path, "wb") as f:
                        f.write(up.getvalue())
                    att[fkey] = path
        applicant = (current_user() or {}).get("name", "") or reg_owner_name(snap)   # 實際送出的人（客服代送時不是存檔的業務）
        if test_mode():
            from ragic_booking import test_log
            for d in orders:
                d.需求說明 = test_log.mark_need(d.需求說明)
        change = None
        from ragic_booking import order_change as ch
        if ch.active(snap):   # 已訂檔後的異動：逐波判斷直接更新或走異動申請單（spec §6）
            res = _change(snap, orders, od, att, applicant)
            change = res.get("changes")
        elif snap.get("booking"):   # 第一次送到一半，補送沒完成的
            res = oc.update_booking(snap, orders, booking=snap["booking"], attachments={"all": att}, applicant=applicant)
        else:
            res = oc.submit_booking(snap, orders, applicant=applicant, attachments={"all": att}, serial=serial)
        if res.get("ok") and invoice_enabled():   # 訂檔全部完成才送發票；失敗不影響訂檔，可單獨重送
            res["invoice_apply"] = _apply_invoices(dict(snap, booking={"orders": res.get("orders") or []},
                                                        order_changes=change or []), p.get("公司") or "",
                                                   {"cue": att.get(rf.OrderF.訂檔CUE表), "sign": att.get(rf.OrderF.客戶回簽檔)})
    if test_mode():
        _log_test_orders(res)
    return res


def _change(snap, orders, od, att, applicant):
    """異動送出：先建過期波段的異動申請單，再更新其餘訂檔。單子先建，失敗時訂檔還沒動，可以整個重送。"""
    from ragic_booking import fields as rf
    from ragic_booking import order_change as ch
    from ragic_booking import order_from_cue as oc
    bk = snap["booking"]
    keep = {"cue_id": bk.get("cue_id", ""), "orders": bk["orders"], "partial": False, "changes": snap.get("order_changes") or [], "summary": []}
    try:
        items = ch.plan(snap, orders)
    except Exception as e:  # noqa: BLE001
        return dict(keep, ok=False, error=str(e))
    manual = {x["wave"] for x in items if x["route"] == ch.FORM} if not change_enabled() else set(od.get("manual") or ())
    sent = ch.send_forms(snap, orders, items, applicant=applicant, manual=manual, at=datetime_now(),
                         files={"cue": att.get(rf.OrderF.訂檔CUE表), "sign": att.get(rf.OrderF.客戶回簽檔)})
    keep["changes"] = sent["changes"]
    if sent["error"]:
        return dict(keep, ok=False, error=sent["error"] + "。原訂檔都還沒更新，可以重送")
    old_sign = {} if od.get("signback") else {rf.OrderF.客戶回簽檔}      # 沒有新回簽就不重傳舊的
    has_new = any(x["route"] == ch.NEW for x in items)
    files = {k: v for k, v in att.items() if has_new or k not in old_sign}
    dropped = ch.dropped(snap, orders)
    bk = dict(bk, orders=[o for o in bk["orders"] if int(o["wave"]) <= len(orders)]
              + [o for o in bk.get("dropped") or [] if int(o["wave"]) <= len(orders)])
    res = oc.update_booking(snap, orders, booking=bk, attachments={"all": files}, applicant=applicant,
                            skip={x["wave"] for x in items if x["route"] in (ch.FORM, ch.SAME)})
    lines = [(f"第 {x['wave']} 波 " if len(items) > 1 else "") + f"{k}：{a or '空白'} → {b or '空白'}".replace("\n", "／")
             for x in items for k, a, b in x["diff"]]
    return dict(res, partial=False, changes=sent["changes"], dropped=dropped, summary=lines)


SS_SENT_N = "_od_n"     # 訂檔資料區的世代：送出訂檔、開啟另一份 CUE 就換新 key，才不會沿用上一份填的收款日、退佣、回簽檔


def od_prefix(key_prefix):
    n = st.session_state.get(SS_SENT_N, 0)
    return f"{key_prefix}_g{n}" if n else key_prefix


def book_record(final, res, user_name, *, ok):
    """把送訂檔結果記進快照（存檔面板與 CUE 管理共用）。失敗也要記，重送才不會重建。"""
    bk = {"cue_id": res.get("cue_id") or oc_current(final), "orders": res.get("orders") or [], "at": datetime_now(), "by": user_name}
    if res.get("dropped"):
        bk["dropped"] = res["dropped"]
    if not ok and res.get("partial", True):
        bk["partial"] = True
    if res.get("changes"):
        final["order_changes"] = res["changes"]
    if ok:
        st.session_state[SS_SENT_N] = st.session_state.get(SS_SENT_N, 0) + 1
    if ok and res.get("invoice_apply"):
        final["invoice_apply"] = res["invoice_apply"]
    return bk


def change_enabled():
    """過了執行結束日的異動，是否由系統建立「訂檔異動申請單」（正式表單，真 Ragic 實測前預設關閉）。"""
    return booking_enabled() and str(_secret("RAGIC_CHANGE_ENABLED", "")).strip().lower() in ("1", "true", "yes")


def _apply_invoices(snap, company, files):
    """建立發票申請單；已建過的（異動後）改為同步更新。"""
    from ragic_booking import invoice_change as ic
    from ragic_booking import test_log
    try:
        return ic.sync(snap, applicant=(current_user() or {}).get("name", "") or reg_owner_name(snap), files=files,
                            order_company=company, remark_mark=test_log.TEST_MARK if test_mode() else "", at=datetime_now())
    except Exception as e:  # noqa: BLE001  訂檔已建立，發票出錯不能讓整個流程中斷（會漏記訂檔）
        return {"forms": (snap.get("invoice_apply") or {}).get("forms") or [], "error": f"程式錯誤 {e}", "at": datetime_now(), "by": ""}


def show_invoice_msgs(key):
    """送出訂檔後（下一輪畫面）顯示發票申請結果；失敗用紅框，不混在訂檔成功的綠框裡。"""
    from ragic_booking import invoice_apply as ia
    ap = st.session_state.pop(key, None)
    for kind, text in ia.messages(ap):
        getattr(st, kind)(text)
    if (ap or {}).get("error"):
        st.caption("重送：到「📁 CUE 管理」選這份 CUE，按「🧾 送出發票申請」。")


def _invoice_refresh(snap, company, key_prefix, saver):
    """🔄 與 Ragic 同步：有人在 Ragic 刪單、送簽、開立後，更新這裡的紀錄（只讀 Ragic，不改 Ragic）。"""
    mk = f"{key_prefix}_inv_refresh_msg"
    for kind, text in st.session_state.pop(mk, []):
        getattr(st, kind)(text)
    at = (snap.get("invoice_apply") or {}).get("synced")
    clicked = st.button("🔄 與 Ragic 同步", key=f"{key_prefix}_inv_refresh", disabled=not write_enabled(),
                        help="讀取 Ragic 目前的狀態：刪除、簽核、退回、是否已開立。只更新這裡的紀錄，不會改 Ragic。")
    st.caption(f"上次同步 {at}" if at else "下面是送出當時的狀態；在 Ragic 刪除、送簽或開立後，按上面按鈕更新。")
    if not clicked:
        return
    from ragic_booking import invoice_refresh, test_log
    try:
        with st.spinner("讀取 Ragic 中…"):
            ap, msgs = invoice_refresh.refresh(snap, order_company=company, at=datetime_now(),
                                               remark_mark=test_log.TEST_MARK if test_mode() else "")
    except Exception as e:  # noqa: BLE001
        st.error(f"讀取 Ragic 失敗，紀錄沒有變動：{e}")
        return
    r = saver(lambda s: s.__setitem__("invoice_apply", ap))
    if not r.ok:
        st.error(f"同步結果存檔失敗：{r.error}")
        return
    st.session_state[mk] = msgs
    st.rerun()


def render_invoice_apply(snap, key_prefix, saver, load_files):
    """已訂檔的 CUE：發票申請單狀態；沒完成的可單獨重送（不重建訂檔）。load_files()＝{"cue": (檔名, bytes), "sign": ...}。"""
    import os
    import tempfile

    from ragic_booking import invoice_apply as ia
    if not snap.get("booking") or (snap["booking"] or {}).get("partial"):
        return
    st.markdown("#### 🧾 發票申請單")
    company = ((snap.get("review") or {}).get("params") or {}).get("公司") or ""
    _invoice_refresh(snap, company, key_prefix, saver)
    ap = snap.get("invoice_apply") or {}
    old = ia.stale(snap, company)
    import cue_store as cs
    wait = ia.waiting(snap, company)
    for kind, text in ia.messages(dict(ap, error="" if old else ap.get("error"), wait=0 if old else wait)):
        getattr(st, kind)(text)
    if old:      # 改過 CUE 還沒送異動是正常步驟，不用紅框；訂檔送完發票卻沒跟上才是錯誤
        (st.error if cs.status_of(snap) == cs.BOOKED else st.info)(old + (f"（{ap['error']}）" if ap.get("error") else "") + "。")
    if old and not (invoice_enabled() and cs.status_of(snap) == cs.BOOKED):   # 訂檔已更新、只剩發票沒同步成功 → 往下可重送
        return
    n = ia.pending(snap, company) - wait
    if not n and not old:
        if not ap.get("forms") and not wait:
            st.caption("這份沒有要開的發票（金額為 0）。")
        return
    if not invoice_enabled():
        st.caption(f"系統沒有開放建立發票申請單，請到 Ragic 申請（{n} 張）。")
        return
    block = ([] if write_enabled() else ["乾跑模式"]) + ([] if can_book() else [BOOK_DENIED]) + ia.missing(snap, company) \
        + (["CUE 有異動還沒更新訂檔"] if cs.status_of(snap) != cs.BOOKED else [])
    if block:
        st.caption("⚠️ 還不能送發票申請，尚缺：" + "、".join(block))
    if not st.button("🧾 更新發票申請單" if old else f"🧾 送出發票申請（還有 {n} 張）", key=f"{key_prefix}_inv_send", disabled=bool(block),
                     help="只建立發票申請單，不會重建訂檔；已建好的不會重複。"):
        return
    with st.spinner("建立發票申請單中…"), tempfile.TemporaryDirectory() as td:
        paths = {}
        for k, got in (load_files() or {}).items():
            if got and got[1]:
                os.makedirs(os.path.join(td, k), exist_ok=True)
                paths[k] = os.path.join(td, k, os.path.basename(got[0]))
                with open(paths[k], "wb") as f:
                    f.write(got[1])
        ap = _apply_invoices(snap, company, paths)
    r = saver(lambda s: s.__setitem__("invoice_apply", ap))
    if not r.ok:   # 沒記到也不會重複：下次重送會先查 Ragic，內容相同就沿用
        st.error(f"發票申請已送出，但回寫存檔失敗：{r.error}。請再按一次，已建立的不會重複。")
        return
    st.rerun()


def _log_test_orders(res):
    """測試期：把這次建立的訂檔單號回填到 cue/6 該 CUE號 那列；失敗只加提醒，不影響訂檔結果。"""
    from ragic_booking import fields as rf
    from ragic_booking import test_log
    from ragic_booking import write as rw
    rids = [o.get("rid") for o in res.get("orders") or [] if o.get("rid") and o.get("action") != "更新"]
    if not res.get("cue_id") or not rids:
        return
    try:
        nos = [str((rw.read_record(rf.FORM_ORDER, rid) or {}).get("訂檔單號") or f"#{rid}") for rid in rids]
        lg = test_log.log_orders(res["cue_id"], nos)
        err = "" if lg.ok else lg.error
    except Exception as e:  # noqa: BLE001
        err = str(e)
    _test_month_count.clear()
    if err:
        res["warning"] = "；".join(x for x in (res.get("warning"), f"測試紀錄表回填訂檔單號失敗：{err}") if x)


def reg_owner_name(snap):
    return ((snap or {}).get("owner") or {}).get("name", "")


STATUS_LABEL = {"已訂檔－有異動未送審": "已訂檔－有異動，還沒送出"}   # 顯示用；快照裡的值不變


def _status_line(snap):
    import cue_registry as reg
    import cue_store as cs
    stt = cs.status_of(snap)
    rv = snap.get("review") or {}
    bk = snap.get("booking") or {}
    o = reg.owner_of(snap)
    extra = [x for x in (reg.display_no(snap), o.get("name") and f"存檔人 {o['name']}") if x]
    if bk.get("cue_id"):
        extra.append(f"CUE號 {bk['cue_id']}")
    if snap.get("ops"):
        extra.append(f"🎁 營運加贈（{snap['ops'].get('by', '')}）")
    au = snap.get("audit") or {}
    if stt == cs.REJECTED and (au.get("reason") or rv.get("reason")):
        extra.append(f"退回原因：{au.get('reason') or rv['reason']}（{au.get('by') or rv.get('reviewed_by', '')}）")
    msg = f"狀態：**{STATUS_LABEL.get(stt, stt)}**" + ("｜" + "｜".join(extra) if extra else "")
    (st.error if stt == cs.REJECTED else st.info)(msg)


def _save_snapshot_only(linked, snap, legacy_details):
    """只更新 cue/2 的快照（不動其他欄位與附件），主管核准加贈用。"""
    import cue_store as cs
    from config import RAGIC_MAP
    from ragic_booking import cue2
    import save_guard
    url, key = _ragic_conn()
    clash = save_guard.conflict(url, key, linked["rid"], linked.get("snap"))
    if clash:
        return cue2.SaveResult(False, error=clash)
    res = cue2.save_record(url, key, {RAGIC_MAP["details"]: cs.details_text(snap, legacy_details)}, rid=linked["rid"])
    if res.ok:
        st.session_state[SS_RECORD] = dict(linked, snap=snap)
        all_saved.clear()
        st.cache_data.clear()
    return res


def render_gift_review_box(snap, save, key_prefix):
    """第二階段 2-5：主管核准／退回業務的加贈回饋申請。save(新快照) → 寫回 Ragic 的結果。成功回傳 True。"""
    import gift_review as gr
    g = gr.gift_of(snap)
    st.markdown(f"**{g.get('by', '')}** 申請加贈回饋 **{g.get('pct')}%**（{g.get('at', '')}）"
                + (f"　理由：{g['reason']}" if g.get("reason") else ""))
    st.caption("核准後業務從「我的 CUE」重新開啟這份，即可下載正式版、送出訂檔；退回時業務會看到原因。加贈列的分配內容請開啟 CUE 檢視。")
    reason = st.text_input("退回原因（退回時必填）", key=f"{key_prefix}_gift_reason")
    c1, c2 = st.columns(2)
    ok = c1.button("✅ 核准加贈", key=f"{key_prefix}_gift_ok", type="primary", disabled=not write_enabled())
    no = c2.button("↩️ 退回加贈", key=f"{key_prefix}_gift_no", disabled=not write_enabled() or not reason.strip())
    if not (ok or no):
        return False
    u = current_user() or {}
    res = save(gr.mark_gift_reviewed(json_copy(snap), u.get("name", ""), ok, reason="" if ok else reason.strip()))
    if not res.ok:
        st.error(f"寫入失敗：{res.error}")
        return False
    return True


def _auto_order(snap):
    """不能送訂檔的人（業務）：不顯示訂檔欄位，只用自動帶入的值組出訂檔供預覽。"""
    import invoice_info as ii
    from ragic_booking import order_from_cue as oc
    cust, inv = snap.get("customer") or {}, ii.input_of(snap)
    p = {"公司": oc.default_company(snap), "類別": oc.default_category(snap), "發票開立日": ii.order_dates(snap, inv),
         "客戶類別": cust.get("類別") or "", "客服": list(cust.get("客服") or []), "現折": ii.order_disc(inv),
         "退佣": oc.pct(cust.get("退佣")) or "0"}
    return {"params": p, "missing": [], "signback": None, "materials": [],
            "orders": _orders(snap, p, (current_user() or {}).get("name", ""))}


def _order_lines(orders):
    def n(v):
        try:
            return int(float(v or 0))
        except (TypeError, ValueError):
            return 0
    for i, d in enumerate(orders, 1):
        st.caption(f"第 {i} 波｜{d.執行開始日期}～{d.執行結束日期}｜" + "；".join(
            f"{r.get('平台細項', '')}{(' ' + str(r['秒數']) + '秒') if r.get('秒數') else ''} "
            f"{n(r.get('平台檔數')):,}檔 ${n(r.get('實收金額未稅')):,}" for r in d.收入明細))


INCOME_COLS = ["類別", "業績年月", "平台細項", "平台檔數", "秒數", "製作成本", "配音員費用", "實收金額未稅", "其他成本", "公司"]
PLATFORM_DETAILS = ["全家企頻", "新鮮視", "家樂福企頻", "健康視", "家樂福手推車", "廣播", "其他", "製作收入"]   # 訂檔表實際值
_NUM_COLS = ("平台檔數", "秒數", "製作成本", "配音員費用", "實收金額未稅", "其他成本")


@st.cache_data(ttl=3600, show_spinner=False)
def _order_opts(field_name):
    try:
        return rf.order_field_options(field_name)
    except Exception:  # noqa: BLE001
        return []


def _clean_income(records):
    """data_editor 回傳 → 乾淨的收入列（NaN→空、整數不帶 .0、整列空白略過）。"""
    import math
    out = []
    for r in records:
        row = {}
        for c in INCOME_COLS:
            v = r.get(c)
            if v is None or (isinstance(v, float) and math.isnan(v)):
                v = ""
            if c in _NUM_COLS and v != "":
                try:
                    f = float(v)
                    v = int(f) if f.is_integer() else f
                except (TypeError, ValueError):
                    pass
            row[c] = v
        if any(str(row[c]).strip() for c in INCOME_COLS if c not in ("類別", "公司", "業績年月")):
            out.append(row)
    return out


def _income_editor(base_orders, key_prefix):
    """逐波收入子表編輯（cueupload 同做法：data_editor 動態增列）。CUE 或 ② 的類別／公司改了就重設成新預填。
    回傳逐波的收入列清單。"""
    import hashlib
    import json

    import pandas as pd
    from ragic_booking import order_from_cue as oc
    tabs = st.tabs([f"第{i + 1}波" for i in range(len(base_orders))]) if len(base_orders) > 1 else [st.container()]
    out = []
    for i, (d, tab) in enumerate(zip(base_orders, tabs)):
        base = [{c: ("" if r.get(c) is None else r.get(c, "")) for c in INCOME_COLS} for r in d.收入明細]
        sig = hashlib.md5(json.dumps(base, ensure_ascii=False, default=str).encode()).hexdigest()[:8]
        df = pd.DataFrame(base, columns=INCOME_COLS)
        for c in _NUM_COLS:
            df[c] = pd.to_numeric(df[c].replace("", None), errors="coerce")
        for c in ("類別", "業績年月", "平台細項", "公司"):
            df[c] = df[c].astype(str)
        with tab:
            ed = st.data_editor(
                df, num_rows="dynamic", hide_index=True, key=f"{key_prefix}_od_inc_{i}_{sig}", width="stretch",
                column_config={
                    "類別": st.column_config.SelectboxColumn("類別*", options=oc.INCOME_CATEGORIES),
                    "業績年月": st.column_config.TextColumn("業績年月*", help="yyyy/MM/dd（Ragic 顯示成 yyyy/MM）"),
                    "平台細項": st.column_config.SelectboxColumn("平台細項*", options=PLATFORM_DETAILS),
                    "平台檔數": st.column_config.NumberColumn("平台檔數*", step=1, format="%d"),
                    "秒數": st.column_config.NumberColumn("秒數*", step=1, format="%d"),
                    "製作成本": st.column_config.NumberColumn("製作成本", step=1, format="%d"),
                    "配音員費用": st.column_config.NumberColumn("配音員費用", step=1, format="%d"),
                    "實收金額未稅": st.column_config.NumberColumn("實收金額(未稅)*", step=1, format="%d"),
                    "其他成本": st.column_config.NumberColumn("其他成本", step=1, format="%d"),
                    "公司": st.column_config.SelectboxColumn("公司", options=COMPANY_OPTIONS),
                })
        rows = _clean_income(ed.to_dict("records"))
        out.append(rows)
        tot = sum(int(float(r.get("平台檔數") or 0)) for r in rows if r.get("平台細項") != oc.PROD_LABEL)
        st.caption(f"{'第' + str(i + 1) + '波 ' if len(base_orders) > 1 else ''}{len(rows)} 列｜"
                   f"平台檔數合計 {tot:,}（＝主表 CUE表總檔數；平台、CUE表秒數也依此表）")
    return out


def _invoice_preview(snap, orders, signback):
    """仿 Ragic 發票申請單，讓送出的人再核對一次開立日、金額、抬頭與備註。"""
    import invoice_info as ii
    import invoice_preview as ip
    gaps = ii.missing(snap, ii.input_of(snap))
    if gaps:
        st.warning("還缺：" + "、".join(x.removeprefix("發票資訊：") for x in gaps))
    st.caption("要改請到上方的發票欄位。" + ("送出訂檔後，系統會照這裡建立發票申請單（0 元的不建）。" if invoice_enabled()
               else "系統目前不會建立發票申請單，請照舊在 Ragic 申請，可對照這裡填。"))
    st.html(ip.invoice_html(snap, orders, applicant=(current_user() or {}).get("name", ""),
                            sign=getattr(signback, "name", signback) or ""))


def order_confirm(snap, od, key_prefix, *, version, prev_sign="", dirty=False):
    """送出前核對清單；回傳還沒勾時的缺項清單。"""
    import order_check
    rws = order_check.rows(snap, od, version=version, sender=(current_user() or {}).get("name", ""),
                           sign=getattr(od.get("signback"), "name", "") or prev_sign or "", dirty=dirty)
    block = []
    from ragic_booking import order_change as ch
    if ch.active(snap):
        import change_ui
        block = change_ui.render(snap, od, key_prefix, can_form=change_enabled())
    return block + ([] if order_check.confirm(rws, key_prefix) else ["勾選「我已核對以上內容」"])


def _ragic_preview(orders, signback, materials, link=None):
    """仿 Ragic 表單畫出每一波會寫入的內容。link：連動欄的預期值（如產業別，取自客戶主檔）。"""
    import ragic_order_preview as rp
    sign_name = getattr(signback, "name", signback) or ""
    mats = [{"廣告篇名": m.get("廣告篇名", ""), "音檔": getattr(m.get("音檔"), "name", ""),
             "文案": getattr(m.get("文案"), "name", "")} for m in materials or []]
    tabs = st.tabs([f"第{d.波段}波" for d in orders]) if len(orders) > 1 else [st.container()]
    for d, tab in zip(orders, tabs):
        with tab:
            st.html(rp.order_html(d, attachments={"cue": "（存檔時產生的 CUE Excel）", "sign": sign_name},
                                  materials=mats, total_waves=len(orders), link=link))


# =============================================================================
# ① 這次的客戶（關卡）＋ 🆕 開新的 CUE（宜歆 10/29 #7；spec docs/specs/客戶先確認與開新CUE.md）
# =============================================================================
SS_CUST_OK = "_cust_ok"            # 本張 CUE 已過客戶關卡（選了先做 CUE／先手填，或載入舊排程）
SS_NEW_CUE = "_new_cue_pending"    # 下次執行一開頭清空表單
CUST_CHOICES = ["Ragic 既有客戶", "新客戶", "先做 CUE，客戶之後再帶入"]
# 開新的 CUE 時保留：登入身分、主管模式與其設定、代理商解鎖、目前製作模式與格式
NEW_CUE_KEEP = {SS_USER, SS_PENDING, "is_supervisor", "agency_unlocked", "allow_sales_excel_download",
                "allow_sales_pdf_download", "allow_sales_excel_download_ui", "allow_sales_pdf_download_ui",
                "ragic_url", "ragic_key", "cue_mode", "temp_format_type", "agency_sub_mode", "_landed"}


def customer_ok():
    ss = st.session_state
    return bool(ss.get(SS_CUST_OK) or ss.get(SS_CUSTOMER) or ss.get(SS_RECORD))


def customer_gate(targets, key_prefix="cust"):
    """表單前先選這次的客戶；回傳 True＝可顯示表單。已過關卡時顯示原本的帶入／新增客戶區塊。"""
    if customer_ok():
        c1, c2 = st.columns(2)
        with c1:
            customer_picker(targets, key_prefix)
            if not st.session_state.get(SS_CUSTOMER) and not st.session_state.get(SS_RECORD):   # 放欄內，不改變頁面元件順序
                st.caption("👤 客戶：手填（尚未帶入 Ragic 客戶；送出訂檔前在上方或訂檔區帶入即可）")
        with c2:
            render_new_customer()
        return True
    st.markdown("#### ① 這次的客戶")
    choice = st.radio("這次的客戶是？", CUST_CHOICES, index=None, key=f"{key_prefix}_gate", horizontal=True)
    if choice is None:
        st.info("請先選這次的客戶（之後訂檔要用 Ragic 客戶編號）。")
        return False
    if choice == CUST_CHOICES[0]:
        customer_picker(targets, key_prefix, expanded=True)   # 帶入後 SS_CUSTOMER 有值即放行
        return False
    if choice == CUST_CHOICES[1]:
        render_new_customer(expanded=True)
        st.caption("新增完成後改選「Ragic 既有客戶」搜尋帶入；或先手填客戶名稱，訂檔前再建。")
        if st.button("先手填，訂檔前再建", key=f"{key_prefix}_gate_later"):
            st.session_state[SS_CUST_OK] = True
            st.rerun()
        return False
    st.session_state[SS_CUST_OK] = True
    st.rerun()


def request_new_cue():
    st.session_state[SS_NEW_CUE] = True
    st.rerun()


def apply_new_cue_reset():
    """在畫任何元件之前呼叫：有待清空的要求就清掉保留清單以外的所有 session（欄位回預設、客戶關卡重來）。"""
    if not st.session_state.pop(SS_NEW_CUE, False):
        return False
    for k in list(st.session_state.keys()):
        if k not in NEW_CUE_KEEP:
            del st.session_state[k]
    return True


def render_new_cue_button():
    """標題旁的 🆕 開新的 CUE；有未存檔的修改先確認。"""
    if st.session_state.get("_new_cue_confirm"):
        st.warning("目前內容還沒存檔，確定清空？")
        a, b = st.columns(2)
        if a.button("清空", key="new_cue_yes", type="primary"):
            request_new_cue()
        if b.button("取消", key="new_cue_no"):
            st.session_state.pop("_new_cue_confirm", None)
            st.rerun()
        return
    if st.button("🆕 開新的 CUE", key="new_cue_btn", help="清空所有欄位重新排一張（保留登入、主管模式）"):
        if st.session_state.get("_cue_dirty"):
            st.session_state["_new_cue_confirm"] = True
            st.rerun()
        request_new_cue()


def clear_loaded():
    """解除與 Ragic 存檔的關聯，並清掉讀回時設定的覆寫值。"""
    for k in (SS_RECORD, "_simple_restore", "_cue_dirty"):
        st.session_state.pop(k, None)


def _rec_label(rec, snap):
    from config import RAGIC_FIELD_SERIAL, RAGIC_MAP
    h = snap.get("header", {})
    last = (snap.get("history") or [{}])[-1]
    return (f"#{rec.get(RAGIC_FIELD_SERIAL) or rec['_ragicId']} {h.get('client') or rec.get(RAGIC_MAP['client'], '')}"
            f" {h.get('product') or ''}｜{snap.get('mode')}｜v{snap.get('version')}｜{snap.get('status') or '草稿'}"
            f"｜{last.get('by', '')} {last.get('at', '')}")


@st.cache_data(ttl=60, show_spinner=False)
def _list_saved(url, key, keyword):
    import cue_store as cs
    from ragic_booking import cue2
    out = []
    for rec in cue2.list_records(url, key, keyword=keyword, limit=200):
        snap = cs.parse_snapshot(cue2.details_of(rec))
        if snap:
            out.append((rec, snap))
    return out


def render_my_cues_sidebar():
    """側欄「📂 我的 CUE」：列出有快照的存檔，開啟後還原到對應模式繼續編輯。"""
    st.subheader("📂 我的 CUE")
    u = current_user()
    if not u:
        st.caption("以 Ragic 帳號登入後可查詢、開啟存檔。")
        return
    rec = st.session_state.get(SS_RECORD)
    if rec:
        st.caption(f"編輯中：#{rec.get('serial') or rec['rid']}（{rec.get('mode')} v{(rec.get('snap') or {}).get('version')}）")
        if st.session_state.get("_cue_dirty"):
            st.warning("⚠️ 有尚未存檔的修改")
    kw = st.text_input("關鍵字（客戶、產品、Cue號，可留白）", key="mycue_kw")
    mine = st.checkbox("只看我存過的", value=not is_service(), key="mycue_mine")
    url, key = _ragic_conn()
    if not (url and key):
        st.caption("尚未設定 Ragic 連線。")
        return
    try:
        items = _list_saved(url, key, kw.strip())
    except Exception as e:  # noqa: BLE001
        st.error(f"讀取 Ragic 失敗：{e}")
        return
    if mine:
        items = [(r, s) for r, s in items if any(h.get("by") == u["name"] for h in s.get("history", []))]
    if not items:
        st.caption("沒有符合的存檔（只列出新版程式存的 CUE）。")
        return
    by = {str(r["_ragicId"]): (r, s) for r, s in items}      # 記紀錄編號不記第幾筆：別人新存一份時，選的那份才不會跑掉
    r, s = by[st.selectbox("存檔", list(by), format_func=lambda k: _rec_label(*by[k]), key="mycue_pick")]
    with st.expander("異動紀錄", expanded=False):
        for h in reversed(s.get("history", [])):
            st.caption(f"v{h['v']}｜{h['at']}｜{h['by']}：" + "；".join(h.get("changes", [])))
    if st.button("📂 開啟這份 CUE", key="mycue_open", type="primary"):
        open_record(r, s)


def open_record(rec, snap):
    """把存檔還原到對應製作模式。一般CUE／代理商自訂沿用原本的還原（[EXT]／[AGENCY_EXT]），
    其他模式用快照 restore（設定 session 值，並清掉會由 restore 重算的動態欄位）。"""
    import cue_store as cs
    from config import RAGIC_FIELD_SERIAL
    mode = snap.get("mode")
    nav = MODE_NAV.get(mode)
    if not nav:
        st.error(f"無法開啟：未知的製作模式 {mode}")
        return
    clear_loaded()
    st.session_state.pop("_od_open", None)
    st.session_state[SS_SENT_N] = st.session_state.get(SS_SENT_N, 0) + 1
    import invoice_ui
    invoice_ui.request_load(snap)
    restore = cs.from_jsonable(snap.get("restore") or {})
    if mode == "一般CUE":
        from ragic_api import restore_state_from_ragic
        restore_state_from_ragic(rec)
    elif mode == "代理商CUE":
        from agency_ui import _restore_agency_state
        _restore_agency_state(rec)
    for prefix in restore.pop("_clear_prefixes", []):
        for k in [k for k in list(st.session_state.keys()) if str(k).startswith(prefix)]:
            del st.session_state[k]
    for k, v in restore.items():
        st.session_state[k] = v
    if snap.get("customer"):
        st.session_state[SS_CUSTOMER] = cs.from_jsonable(snap["customer"])
    # 「製作模式」選單可能已在本次執行畫出（例如從 CUE 管理頁開啟），改由下一次執行在畫選單前套用
    st.session_state[NAV_KEY] = nav[0]
    h = snap.get("header") or {}
    if mode == "一般CUE" and (h.get("barter") or h.get("format") == "元朗" or st.session_state.get("is_barter_contract")):
        st.session_state[NAV_KEY] = "交換專案CUE"   # 12-16：交換合約的一般CUE 存檔開在「交換專案CUE」
        if h.get("format") in ("元朗", "東吳", "聲活", "鉑霖"):
            st.session_state["barter_format"] = h["format"]
    if mode == "健康視CUE" and h.get("barter"):
        st.session_state[NAV_KEY] = "交換專案CUE"
        st.session_state["barter_kind"] = "只有全民健康視"
    if nav[1]:
        st.session_state["agency_sub_mode"] = nav[1]
    st.session_state[SS_RECORD] = {"rid": rec["_ragicId"], "serial": str(rec.get(RAGIC_FIELD_SERIAL) or ""),
                                   "mode": mode, "snap": snap}
    st.rerun()


# =============================================================================
# 第 4 期：訂檔資料（送審時一起送出）
# =============================================================================
COMPANY_OPTIONS = ["東吳", "聲活", "鉑霖", "錄音室", "聲活(采藝)"]   # 訂檔表實際使用值


@st.cache_data(ttl=3600, show_spinner=False)
def _notify_defaults():
    return rf.notify_defaults()


def _order_extra(p):
    """送出參數 → build_orders 的訂檔補充欄位。"""
    return {"客戶類別": p.get("客戶類別", ""), "客服": p.get("客服") or None, "播證名稱": p.get("播證名稱") or None,
            "需求說明": p.get("需求說明", ""), "notify": _notify_defaults(),
            "現折": p.get("現折"), "退佣": p.get("退佣"), "文案": p.get("文案") or None, "素材走法": p.get("素材走法", ""),
            "素材": [{"廣告篇名": n} for n in p.get("素材") or []],
            "收入": p.get("收入") or None, "電台": p.get("電台") or None}


def _orders(snap, p, applicant):
    """送出參數 → 各波 OrderDraft（帶目前的 CUE號 摘要）。"""
    from ragic_booking import order_from_cue as oc
    fmt = lambda d: d.strftime("%Y/%m/%d") if d else ""   # noqa: E731
    return oc.build_orders(snap, applicant=applicant, company=p.get("公司", ""), category=p.get("類別", "商品"),
                           收款日期=fmt(p.get("收款日期")), 發票開立日=p.get("發票開立日") or "",
                           cue_apply=oc.current_cue(snap), **_order_extra(p))


def _order_customer(snap, key_prefix, last, bind_session, more):
    """客戶：沒帶客戶時就地搜尋；連動欄（客戶類別、付款條件…）只顯示。客服主檔有就自動帶（放 more 收合區），沒有才要填。
    回傳 (客戶類別, 客服)。"""
    cust = snap.get("customer") or {}
    if cust.get("編號"):
        more.caption(f"✅ {cust['編號']} {cust.get('名稱', '')}｜業務 {cust.get('業務') or '—'}｜主管 {cust.get('主管') or '—'}")
    else:
        st.caption("⚠️ 還沒帶入 Ragic 客戶，直接在這裡搜尋（等同頁面最上方「🔎 從 Ragic 帶入客戶」）。")
        q = st.text_input("輸入統一編號、客戶名稱或客戶編號", key=f"{key_prefix}_od_cust_q",
                          on_change=lambda: st.session_state.__setitem__("_od_open", True))   # 正在填訂檔：重整後保持展開
        if q.strip():
            try:
                found = _search(q.strip())
            except Exception as e:  # noqa: BLE001
                found = None
                st.error(f"查詢 Ragic 失敗：{e}")
            if found:
                idx = st.selectbox(f"找到 {len(found)} 筆", range(len(found)), format_func=lambda i: _cust_label(found[i]),
                                   key=f"{key_prefix}_od_cust_pick")
                if st.button("帶入這個客戶", key=f"{key_prefix}_od_cust_apply", type="primary"):
                    st.session_state[f"{key_prefix}_od_cust_val"] = found[idx]
                    if bind_session:
                        st.session_state[SS_CUSTOMER] = found[idx]
                        st.session_state[SS_CUST_FILL] = found[idx]
                    st.rerun()
            elif found is not None:
                st.info("查無此客戶，請到頁面最上方「➕ 新增客戶到 Ragic」。")
    cat = cust.get("類別") or ""
    if cust.get("編號"):
        more.caption(f"客戶類別：{cat or '⚠️ 主檔空白'}｜付款條件：{cust.get('付款條件') or '—'}｜"
                     f"產業別：{cust.get('產業別') or '—'}｜統編：{cust.get('統編') or '—'}（Ragic 依客戶編號帶入，要改請改客戶主檔）")
        if not cat:
            st.warning(f"客戶主檔 {cust['編號']} 的「客戶類別」空白：請到 Ragic 客戶表補上（直客／廣代…），再重新帶入客戶。")
    base = list(cust.get("客服") or [])
    dcs = list(last.get("客服") or base)
    opts = list(dict.fromkeys(dcs + base + _options("客服")))
    cserv = (more if dcs else st).multiselect("客服（可多選）", opts, default=dcs, key=f"{key_prefix}_od_cs", accept_new_options=True)
    return cat, cserv


def _material_inputs(key_prefix, update=False):
    """素材子表（選填，一支一列）：音檔可多選、篇名預設檔名、文案檔選填；素材後補可只寫篇名。
    回傳 [{"廣告篇名", "音檔": UploadedFile|None, "文案": UploadedFile|None}]（列序＝送出的子表列號）。"""
    st.caption("素材（選填，可多支；還沒拿到素材可先不放，之後再送出更新" + ("，本次放的會往下新增列）" if update else "）"))
    auds = st.file_uploader("素材音檔（可多選，一檔一列）", accept_multiple_files=True, key=f"{key_prefix}_od_aud") or []
    rows = []
    for i, f in enumerate(auds):
        c1, c2 = st.columns([3, 2])
        stem = os.path.splitext(f.name)[0]
        name = c1.text_input(f"第{i + 1}支 廣告篇名", value=stem, key=f"{key_prefix}_od_aud_name_{i}").strip() or stem
        cp = c2.file_uploader(f"第{i + 1}支 文案（選填）", key=f"{key_prefix}_od_aud_cp_{i}")
        rows.append({"廣告篇名": name, "音檔": f, "文案": cp})
    names = st.text_area("素材還沒到？先寫篇名（一行一支，選填；寫進需求說明，音檔到了再送出更新）",
                         key=f"{key_prefix}_od_mat_names", height=68)
    # Ragic 素材子表沒有音檔的列會被丟掉（10-22 實測 852），只有篇名的改寫進需求說明
    rows += [{"廣告篇名": x.strip(), "音檔": None, "文案": None, "後補": True} for x in names.splitlines() if x.strip()]
    return rows


def _sign_box(snap, key_prefix, prev_review):
    st.markdown("**② 客戶回簽檔**（必附）")
    no_cust = not (snap.get("customer") or {}).get("編號")
    sign = st.file_uploader("客戶回簽檔（送出必附）", type=["pdf", "jpg", "jpeg", "png"], key=f"{key_prefix}_od_sign",
                            disabled=no_cust, label_visibility="collapsed",
                            help="客戶回簽後的 CUE（PDF 或照片）；已送出過可不重傳，沿用上次的檔案。")
    if no_cust:
        st.caption("⚠️ 請先在下方帶入 Ragic 客戶，才能上傳回簽檔。")
    if (prev_review or {}).get("signback") and not sign:
        st.caption(f"已附客戶回簽檔：{prev_review['signback']}")
    return sign


def _cue_box(snap, key_prefix, cue_saver, serial=""):
    """⓪ CUE號：先申請（或沿用已申請的）CUE號，再送出訂檔（spec docs/specs/訂檔流程_兩段式.md）。
    cue_saver(fn)：把 fn(快照副本) 改過的快照寫回 cue/2，回傳有 ok／error 的結果；None＝尚未存檔或有未存修改。"""
    from ragic_booking import order_from_cue as oc
    st.markdown("**① CUE號**（必填）")
    ca = oc.current_cue(snap)
    if ca.get("cue_id"):
        info = "｜".join(f"{k} {ca[k]}" for k in ("客戶名稱", "產品名稱", "業務", "主管") if ca.get(k))
        st.success(f"✅ CUE號 **{ca['cue_id']}**" + (f"｜{info}（Ragic 申請表讀回，訂檔以此為準）" if info else ""))
        if oc.cue_mismatch(snap):
            st.error(oc.cue_mismatch(snap))
        if cue_saver and not snap.get("booking") and st.button("放棄這個 CUE號（改申請新的）", key=f"{key_prefix}_cue_drop",
                                                              disabled=not write_enabled(),
                                                              help="只解除這份 CUE 與該 CUE號 的關聯；Ragic 申請表的紀錄請自己刪除。"):
            _cue_save(cue_saver, lambda s: s.pop("cue_apply", None), f"已放棄 CUE號 {ca['cue_id']}，請到 Ragic 申請表刪除該筆。")
        return
    if not cue_saver:
        st.caption("先按「💾 存檔到 Ragic」（且沒有未存的修改），才能申請 CUE號。")
        return
    cust = snap.get("customer") or {}
    miss = oc.missing(snap, [])["CUE號申請"]
    if not write_enabled() or not booking_enabled():
        miss = miss + ["訂檔寫入未開放"]
    if not can_book():
        miss = [BOOK_DENIED] + miss
    if test_mode():
        try:
            n = _test_month_count()
            st.caption(f"🧪 測試期：本月程式已申請 {n}／{test_limit()} 個 CUE號（記在 Ragic「CUE系統訂檔測試」）")
            if n >= test_limit():
                miss = [f"本月測試 CUE號已達 {test_limit()} 筆上限"] + miss
        except Exception as e:  # noqa: BLE001
            miss = [f"讀不到測試紀錄表（{e}）"] + miss
    c1, c2 = st.columns([1, 2])
    if miss:   # 按鈕變灰時直接列原因（同送出訂檔鈕，宜歆 10/27 #13；業務測試訂檔前補上）
        st.caption("⚠️ 還不能申請 CUE號，尚缺：" + "、".join(miss))
    if c1.button("🎫 申請 CUE號", key=f"{key_prefix}_cue_apply", type="primary", disabled=bool(miss),
                 help=("尚缺：" + "、".join(m.split("（")[0] for m in miss)) if miss else
                 f"以客戶 {cust.get('編號', '')} 向 Ragic「新增CUE號申請表」申請；申請完才送出訂檔。"):
        applicant = (current_user() or {}).get("name", "") or reg_owner_name(snap)   # 實際送出的人（客服代送時不是存檔的業務）
        if test_mode():   # 按下時再查一次最新數字（畫面上的數字有 60 秒快取）
            from ragic_booking import test_log
            try:
                over = test_log.quota_block(test_limit())
            except Exception as e:  # noqa: BLE001
                over = f"讀不到測試紀錄表，先不申請（{e}）"
            if over:
                st.error(over)
                return
        with st.spinner("申請 CUE號中…"):
            r = oc.apply_cue(snap, applicant=applicant, serial=serial)
        if not r["ok"]:
            st.error(f"CUE號申請失敗：{r['error']}")
            return
        warn = r["warning"]
        if test_mode():
            lg = test_log.log_cue(r["cue_apply"]["cue_id"])
            _test_month_count.clear()
            if not lg.ok:
                warn = "；".join(x for x in (warn, f"測試紀錄表寫入失敗：{lg.error}，請通知系統管理員") if x)
        _cue_save(cue_saver, lambda s: s.__setitem__("cue_apply", r["cue_apply"]),
                  f"✅ 已申請 CUE號 {r['cue_apply']['cue_id']}" + (f"（{warn}）" if warn else ""))
    with c2.popover("已在 Ragic 申請過 CUE號？"):
        cid = st.text_input("輸入 CUE號（如 1151108）", key=f"{key_prefix}_cue_exist")
        if st.button("沿用這個 CUE號", key=f"{key_prefix}_cue_use", disabled=not cid.strip() or not write_enabled(),
                     help=None if write_enabled() else "乾跑模式：尚未開放寫入 Ragic"):
            r = oc.use_existing_cue(snap, cid.strip())
            if not r["ok"]:
                st.error(r["error"])
                return
            _cue_save(cue_saver, lambda s: s.__setitem__("cue_apply", r["cue_apply"]), f"✅ 已沿用 CUE號 {cid.strip()}")


def _cue_save(cue_saver, fn, msg):
    res = cue_saver(fn)
    if not res.ok:
        st.error(f"CUE號已處理，但寫回存檔失敗：{res.error}（請記下 CUE號並通知系統管理員）")
        return
    st.session_state["_cue_msg"] = msg
    st.session_state["_od_open"] = True   # 正在處理訂檔：重整後「🧾 訂檔資料」保持展開
    st.rerun()


def render_order_preview(snap, key_prefix, prev_review=None, update=False, bind_session=True, cue_saver=None, serial=""):
    """訂檔資料（宜歆 10/21：缺欄要能就地補、寫清楚去哪填；spec docs/specs/訂檔資料補齊.md）。
    只攤開沒有預設值的必填欄；其餘收在「✏️ 修改自動帶入的資料」。
    在這裡帶入的客戶會寫進 snap["customer"]（呼叫端送出時用同一份 snap）。
    回傳 {"params", "missing", "signback"} 供「送出訂檔」使用；欄位預設帶上次送出的值。"""
    import cue_store as cs
    from datetime import date as _date
    key_prefix = od_prefix(key_prefix)

    from ragic_booking import order_from_cue as oc
    last = cs.from_jsonable((prev_review or {}).get("params") or {})
    picked = None if bind_session else st.session_state.get(f"{key_prefix}_od_cust_val")   # 編輯模式改走 SS_CUSTOMER
    if picked and not (snap.get("customer") or {}).get("編號"):
        snap["customer"] = cs.to_jsonable(picked)
    out = {"params": {}, "missing": [], "signback": None}
    import invoice_info as ii
    title = "🧾 訂檔資料（送出即更新原訂檔）" if update else ("🧾 訂檔資料（送出即建立訂檔＝成交）" if not bind_session else
                                                         "🧾 訂檔資料（客戶回簽後再展開填；送出即建立訂檔＝成交）")
    if st.session_state.get("_cue_msg"):
        st.info(st.session_state.pop("_cue_msg"))
    # 出 CUE 階段預設收合（Danny 12-23）；CUE 管理本來就是要送訂檔，直接攤開；剛申請完 CUE號 也保持展開
    box = st.expander(title, expanded=bool(st.session_state.get("_od_open"))) if bind_session else st.container(border=True)
    with box:
        u = current_user() or {}
        # 畫面只留必填、預覽、核對（Danny 12-24）：有預設值的欄位都收進 more；沒有預設的才放在外面要人填。
        # 放哪裡只看「預設值」不看目前填的內容，免得填到一半欄位跳走。
        # 先畫上傳欄：申請 CUE號 會中途 rerun，上傳欄若還沒畫到，已選的檔會被清掉。
        c_cue, c_sign = st.columns(2, gap="large")
        with c_sign:
            sign = _sign_box(snap, key_prefix, prev_review)
        with c_cue:
            _cue_box(snap, key_prefix, cue_saver, serial=serial)
        need = st.container()
        more = st.expander("✏️ 修改自動帶入的資料（公司、收款日期、退佣、播證、收入、素材…；一般不用動）", expanded=False)
        place = lambda ok: more if ok else need   # noqa: E731
        with need:
            ccat, cserv = _order_customer(snap, key_prefix, last, bind_session, more)
        if not bind_session:   # CUE 管理：發票欄位業務都填好了就收起來；缺的、或正在處理異動時才攤開
            import invoice_ui
            from ragic_booking import order_change as ch
            _inp = ii.input_of(snap)
            done = not ii.missing(snap, _inp) and all(ii.order_dates(snap, _inp)) and not ch.active(snap)
            with place(done):
                invoice_ui.render(snap, prefix=f"adminv{(snap.get('save_no') or '')}{snap.get('version', 0)}")
        inv = ii.input_of(snap)
        inv_dates = ii.order_dates(snap, inv)

        c1, c2, c3, c4 = more.columns(4)
        opts = [""] + COMPANY_OPTIONS
        dflt = last.get("公司") or oc.default_company(snap)
        company = (c1 if dflt else need).selectbox("公司", opts, index=opts.index(dflt) if dflt in opts else 0, key=f"{key_prefix}_od_company")
        cats = oc.INCOME_CATEGORIES
        dcat2 = last.get("類別") if last.get("類別") in cats else oc.default_category(snap)
        category = c2.selectbox("收入類別", cats, index=cats.index(dcat2), key=f"{key_prefix}_od_cat",
                                help="預設：公家機關客戶＝公家、統一相關＝統一、其餘商品；交換合約請改「交換」。")
        pays = oc.wave_pay_dates(snap)
        pay = (c3 if last.get("收款日期") or (pays and all(pays)) else need).date_input(
            "收款日期" + ("（空白＝付款兌現日）" if any(pays) else ""), value=last.get("收款日期"), key=f"{key_prefix}_od_pay",
            help="填了就各波都用這天；空白則各波用 CUE 上的付款兌現日。打完日期請按 Enter 或點選日曆。")
        cust = snap.get("customer") or {}
        disc = ii.order_disc(inv)
        rebate = c4.text_input("退佣（小數，20% 填 0.2）", value=str(last.get("退佣") or oc.pct(cust.get("退佣")) or "0"),
                               key=f"{key_prefix}_od_rebate", help="訂檔必填；預設帶客戶主檔的退佣%。")

        waves = snap.get("waves", [])
        cert_default = oc.default_cert_name(snap)
        last_cert = last.get("播證名稱")
        same = True
        with place(cert_default or last_cert):
            if len(waves) > 1:
                same = st.checkbox("各波播證名稱相同", value=not isinstance(last_cert, list), key=f"{key_prefix}_od_cert_same")
            if same:
                cert = st.text_input("電台播證開立名稱", value=last_cert if isinstance(last_cert, str) else "",
                                     placeholder=cert_default or "廣告主-產品", key=f"{key_prefix}_od_cert",
                                     help=f"留空＝{cert_default or '（客戶名稱、產品都空白，請填寫）'}；廣代案寫廣告主，不是代理商。"
                                     ).strip()
            else:
                cert = []
                for i, _w in enumerate(waves):
                    lv = last_cert[i] if isinstance(last_cert, list) and i < len(last_cert) else ""
                    cert.append(st.text_input(f"第{i + 1}波 電台播證開立名稱", value=lv, placeholder=cert_default,
                                              key=f"{key_prefix}_od_cert_{i}").strip())

        with more:
            fmt = lambda d: d.strftime("%Y/%m/%d") if d else ""   # noqa: E731
            st.markdown("**訂檔收入相關資訊**（照 CUE 預填；可改格、可加列，例如廣播、其他）")
            base = oc.build_orders(snap, applicant=u.get("name", ""), company=company, category=category,
                                   收款日期=fmt(pay), 發票開立日=inv_dates)
            income = _income_editor(base, key_prefix)
            stations = []
            if any(r.get("平台細項") == "廣播" for rows in income for r in rows):
                stations = st.multiselect("電台（平台有廣播才需要）", _order_opts("電台"), key=f"{key_prefix}_od_station",
                                          accept_new_options=True)
            st.markdown("**素材及需求**")
            materials = _material_inputs(key_prefix, update)
            has_audio = any(m.get("音檔") for m in materials)
            need_def = f"{_date.today():%m/%d} " + ("更新 CUE 表" if update else "提供訂檔CUE表+回簽") + (
                f"及素材{sum(1 for m in materials if m.get('音檔'))}支" if has_audio else ("" if update else "，素材後補"))
            note = st.text_input("需求或狀況說明（新增一列；可留白）", value=need_def, key=f"{key_prefix}_od_need",
                                 help="寫進訂檔「需求或狀況說明」子表；更新訂檔時是往下加一列，不會蓋掉營運寫的。")
            m1, m2 = st.columns(2)
            n_audio = sum(1 for m in materials if m.get("音檔"))
            auto_note = oc.default_material_note(n_audio)
            mat = m1.text_input("素材走法（選填）", value=str(last.get("素材走法") or ""), key=f"{key_prefix}_od_mat",
                                placeholder=auto_note or "例：單支素材無走法／兩支素材平均輪播",
                                help="留空＝依素材支數自動（1 支＝單支素材無走法、多支＝N支素材平均輪播）。")
            mat = mat.strip() or auto_note
            cw_def = list(last.get("文案") or ["無"])
            cw = m2.multiselect("文案人員", list(dict.fromkeys(["無"] + cw_def)), default=cw_def, key=f"{key_prefix}_od_cw",
                                accept_new_options=True, help="有請文案寫稿就選／輸入文案人員，沒有就是「無」。")
        later = [m["廣告篇名"] for m in materials if m.get("後補")]
        if later and note.strip():
            note = f"{note.strip()}（素材後補：{'、'.join(later)}）"
        materials = [m for m in materials if not m.get("後補")]
        params = {"公司": company, "類別": category, "收款日期": pay, "發票開立日": inv_dates,
                  "客戶類別": ccat, "客服": cserv, "播證名稱": cert, "需求說明": note.strip(),
                  "現折": disc.strip(), "退佣": rebate.strip(), "文案": [x for x in cw if x] or ["無"],
                  "素材走法": mat.strip(), "素材": [m["廣告篇名"] for m in materials if not m.get("後補")],
                  "收入": income, "電台": stations}
        orders = _orders(snap, params, u.get("name", ""))
        if orders:
            more.caption(f"通知（依平台自動）：{orders[0].通知部門}｜{'、'.join(orders[0].通知個人)}")
        _order_lines(orders)
        if not bind_session and st.toggle("👀 預覽送出 Ragic 畫面", key=f"{key_prefix}_od_preview"):   # 編輯模式的預覽在下方
            _ragic_preview(orders, sign or (prev_review or {}).get("signback"), materials,
                           link={"產業別": (snap.get("customer") or {}).get("產業別", "")})
            st.markdown("**🧾 發票申請**")
            _invoice_preview(snap, orders, sign or (prev_review or {}).get("signback"))
        miss = oc.missing(snap, orders)
        inv_blank = []
        if invoice_enabled() and orders:
            from ragic_booking import invoice_apply as ia
            inv_blank = ia.blanks(snap, orders[0].公司)
        missing = list(dict.fromkeys(miss["CUE號申請"] + miss["訂檔"] + ii.missing(snap, inv) + inv_blank))
        gap = ii.order_gap(snap, orders, inv)
        if gap:
            st.warning("⚠️ " + gap)
        out = {"params": params, "missing": missing, "signback": sign, "materials": materials, "orders": orders}
    return out

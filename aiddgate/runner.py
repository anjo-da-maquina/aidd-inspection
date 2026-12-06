"""実機検品: 確定設計書→実機。Playwrightで適合・操作を検証。3値(合格/不合格/判定不能)で返す。"""
from __future__ import annotations
import os, shutil, socket, sqlite3, subprocess, sys, tempfile, time
from pathlib import Path
from urllib.parse import urljoin, urlparse
from .models import Finding, PASS, FAIL, UND
from . import testgen, controls


def _free_port():
    s = socket.socket(); s.bind(("127.0.0.1", 0)); p = s.getsockname()[1]; s.close(); return p


def start_app(app_path: str, bug: str = "", db_path: str | None = None):
    port = _free_port()
    env = dict(os.environ, BUG=bug)
    if db_path: env["DB_PATH"] = db_path
    proc = subprocess.Popen([sys.executable, app_path, str(port)], env=env)
    for _ in range(50):
        try:
            socket.create_connection(("127.0.0.1", port), 0.2).close(); break
        except OSError:
            time.sleep(0.1)
    return proc, f"http://127.0.0.1:{port}"


def _login(page, base, design):
    ls = next(s for s in design["screens"] if s.get("is_login"))
    acc = design["test_accounts"][0]
    page.goto(base + ls["path"])
    for it in ls.get("items", []):
        page.fill(it["selector"], acc[it["account_field"]])
    page.click(ls["actions"][0]["selector"])
    page.wait_for_load_state()


def _visible_err(page, sel):
    el = page.query_selector(sel)
    return (el.inner_text().strip() if el else "")


def run(design: dict, base: str, shots_dir: str | None = None, db_path: str | None = None,
        baseline_dir: str | None = None, update_baseline: bool = False) -> list[Finding]:
    from playwright.sync_api import sync_playwright
    cases = testgen.generate(design, with_screenshots=bool(baseline_dir))
    global _CFG
    _CFG = {"db": db_path, "baseline": baseline_dir, "update": update_baseline, "shots": shots_dir}
    snap = None
    if db_path and not Path(db_path).exists():
        try:  # DBを遅延作成するアプリ: 一度アクセスして初期化してから初期状態を保存する
            import urllib.request
            for sc in design.get("screens", []):
                try: urllib.request.urlopen(base + sc["path"], timeout=10).read()
                except Exception: pass
        except Exception:
            pass
    if db_path and Path(db_path).exists():
        snap = db_path + ".snapshot"; shutil.copy(db_path, snap)
    F: list[Finding] = []
    if shots_dir: Path(shots_dir).mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        try:
            br = p.chromium.launch(channel="chrome")
        except Exception:
            br = p.chromium.launch()
        for c in cases:
            if snap: shutil.copy(snap, db_path)      # ケースごとにDBを初期状態へ戻す
            ctx = br.new_context(); page = ctx.new_page()
            errs, bad = [], []
            page.on("pageerror", lambda e: errs.append(str(e)))
            page.on("console", lambda m: errs.append(m.text) if m.type == "error" else None)
            page.on("response", lambda r: bad.append(f"{r.status} {r.url}") if r.status >= 400 else None)
            refs = [c["element"]] + c["requirements"]
            try:
                s = c.get("screen")
                if s and s.get("requires_login") and c["kind"] != "redirect_anon":
                    _login(page, base, design)
                F.append(_exec(c, page, base, s, errs, bad, refs, design))
            except Exception as ex:
                F.append(Finding(c["id"], UND, f"実行中に例外(判定不能): {type(ex).__name__}: {str(ex)[:160]}", refs))
            if shots_dir and F[-1].verdict != PASS:
                try: page.screenshot(path=str(Path(shots_dir) / (c["id"].replace(":", "_").replace("/", "_") + ".png")))
                except Exception: pass
            ctx.close()
        br.close()
    return F


_CFG: dict = {}


def _q(sql):
    con = sqlite3.connect(_CFG["db"]); 
    try: return [list(r) for r in con.execute(sql).fetchall()]
    finally: con.close()


def _reach(page, base, design, items, s):
    """画面に到達する。flow_from があれば、元画面に有効値を入れて申請して到達する。"""
    if s.get("flow_from"):
        src = next(x for x in design["screens"] if x["id"] == s["flow_from"])
        _reach(page, base, design, items, src)                      # 多段の経路(SCR-001→002→003)も辿る
        fill_valid(page, src, items)
        subs = [a for a in src.get("actions", []) if a.get("kind") == "submit_ok"]
        sub = next((a for a in subs if a.get("goto") == s["path"]), subs[0] if subs else None)   # 行き先がこの画面の操作を選ぶ
        page.click(sub["selector"]); page.wait_for_load_state()
        return None
    return page.goto(base + s["path"])


def _items(design):
    return {it["id"]: it for sc in design["screens"] for it in sc.get("items", []) or []}


def _pre_for(it):
    vw = it.get("visible_when")
    return [(vw["item"], vw["equals"])] if vw else []


def fill_valid(page, s, items, design_vals=None, pre=None):
    pre = pre or []
    for iid, v in pre:
        controls.set_value(page, items[iid], v)
    done = {iid for iid, _ in pre}
    for it in s.get("items", []):
        if it["id"] in done: continue
        if it.get("visible_when") and not controls.visible(page, it["selector"]): continue
        v = (design_vals or {}).get(it["selector"], it.get("sample_valid"))
        if v is None: continue
        controls.set_value(page, it, v)


def _submit_action(s):
    return next((a for a in s["actions"] if a.get("kind") == "submit_ok"), None)


def _urlpath(page):
    from urllib.parse import urlparse
    return urlparse(page.url).path


def _submit_ok(page, s, base):
    sub = _submit_action(s)
    page.click(sub["selector"]); page.wait_for_load_state()
    return sub


def _exec(c, page, base, s, errs, bad, refs, design) -> Finding:
    k, cid = c["kind"], c["id"]
    items = _items(design)
    R = lambda ok, good, badmsg: Finding(cid, PASS if ok else FAIL, good if ok else badmsg, refs)
    if k == "db_initial":
        t = c["table"]; cols = ", ".join(t["columns"])
        got = _q(f"SELECT {cols} FROM {t['name']} ORDER BY {t.get('order_by', 'rowid')}")
        if "initial_rows" not in t: return Finding(cid, UND, "設計に初期データ(initial_rows)が無いため照合できない(空なら [] と明記が必要)", refs)
        exp = [[x for x in r] for r in t["initial_rows"]]
        return R(got == exp, "DBの初期データが設計通り", f"DB初期データが設計と不一致(設計:{exp} 実際:{got})")
    if k == "open":
        r = _reach(page, base, design, items, s)
        st = r.status if r else 200
        ok = st < 400 and s["name"] in page.inner_text("h1") and page.url.split("?")[0].endswith(s["path"])
        return R(ok, "画面が開き見出しが設計の画面名と一致", f"画面が開かない/見出し不一致(status {st}, 設計:{s['name']}, URL:{page.url})")
    if k == "redirect_anon":
        page.goto(base + s["path"]); ok = _urlpath(page).endswith(c["to"])
        return R(ok, "未ログインで想定先へ遷移", f"未ログインで {c['to']} に遷移せず(実際: {page.url})")
    if k not in ("db_initial",):
        _reach(page, base, design, items, s) if s else None
    if k == "item_attrs":
        it = c["item"]; el = page.query_selector(it["selector"]); miss = []
        if not el: return Finding(cid, FAIL, f"項目が存在しない {it['selector']}", refs)
        lsel = it.get("label_selector") or f"label[for='{el.get_attribute('id')}']"
        lab = page.query_selector(lsel); got = lab.inner_text().strip() if lab else None
        if got != it["label"]: miss.append(f"ラベル(設計:{it['label']} 実際:{got})")
        if "type" in it:
            at = el.get_attribute("type") or ("text" if el.evaluate("e=>e.tagName") == "INPUT" else None)   # HTML既定: input既定はtext
            if at != it["type"]: miss.append(f"type(設計:{it['type']} 実際:{at})")
        if it.get("required") and el.get_attribute("required") is None: miss.append("required属性なし")
        if "max_length" in it and el.get_attribute("maxlength") != str(it["max_length"]): miss.append(f"maxlength(設計:{it['max_length']} 実際:{el.get_attribute('maxlength')})")
        return Finding(cid, FAIL if miss else PASS, "設計との不一致: " + "; ".join(miss) if miss else "ラベル・型・必須・桁数が設計通り", refs)
    if k == "initial_value":
        it = c["item"]; got = controls.get_value(page, it); exp = it["initial"]
        if controls.ctl(it) == "checkbox_group": exp = sorted(exp)
        return R(got == exp, f"初期値が設計通り({exp!r})", f"初期値が設計と不一致(設計:{exp!r} 実際:{got!r})")
    if k == "options_exact":
        it = c["item"]; got = controls.option_list(page, it); exp = controls.design_options(it)
        return R(got == exp, "選択肢(値・表示・順序)が設計通り", f"選択肢が設計と不一致(設計:{exp} 実際:{got})")
    if k == "option_each":
        it, o = c["item"], c["opt"]
        pre = _pre_for(it) + [(it["id"], o["value"])]
        fill_valid(page, s, items, pre=pre)
        if controls.get_value(page, it) != o["value"]: return Finding(cid, FAIL, f"選択肢 {o['value']} を選べない", refs)
        sub = _submit_ok(page, s, base)
        ok = _urlpath(page).endswith(sub["goto"])
        return R(ok, f"選択肢 {o.get('label', o['value'])} で申請が通る", f"設計上有効な選択肢 {o['value']} で申請できない(URL:{page.url})")
    if k == "radio_exclusive":
        it = c["item"]; bad_ = []
        for o in it["options"]:
            controls.set_value(page, it, o["value"])
            checked = [x["value"] for x in it["options"] if page.is_checked(x["selector"])]
            if checked != [o["value"]]: bad_.append(f"{o['value']}選択時の選択状態={checked}")
        return R(not bad_, "ラジオは常に1つだけ選択される", "; ".join(bad_))
    if k == "group_multi":
        it = c["item"]; allv = [o["value"] for o in it["options"]]
        controls.set_value(page, it, allv); a = controls.get_value(page, it)
        controls.set_value(page, it, allv[:1]); b = controls.get_value(page, it)
        ok = a == sorted(allv) and b == sorted(allv[:1])
        fill_valid(page, s, items, pre=[(it["id"], allv)]); sub = _submit_ok(page, s, base)
        ok = ok and _urlpath(page).endswith(sub["goto"])
        return R(ok, "複数選択・解除ができ、全選択でも申請が通る", f"複数選択の挙動が設計と不一致(全選択:{a} 1つ:{b} URL:{page.url})")
    if k == "visible_toggle":
        it = c["item"]; vw = it["visible_when"]; ctrl = items[vw["item"]]
        init_vis = (ctrl["initial"] == vw["equals"])
        v0 = controls.visible(page, it["selector"])
        controls.set_value(page, ctrl, vw["equals"]); v1 = controls.visible(page, it["selector"])
        controls.set_value(page, ctrl, ctrl["initial"]); v2 = controls.visible(page, it["selector"])
        ok = (v0, v1, v2) == (init_vis, True, init_vis)
        return R(ok, "表示/非表示が条件通りに切り替わる", f"表示切替が設計と不一致(初期表示:{v0} 条件成立時:{v1} 戻した時:{v2} / 設計の初期表示:{init_vis})")
    if k == "enabled_toggle":
        a = c["action"]; ew = a["enabled_when"]; ctrl = items[ew["item"]]
        e0 = controls.enabled(page, a["selector"])
        controls.set_value(page, ctrl, ew["value"]); e1 = controls.enabled(page, a["selector"])
        controls.set_value(page, ctrl, ctrl["initial"]); e2 = controls.enabled(page, a["selector"])
        ok = (e0, e1, e2) == (False, True, False)
        return R(ok, "活性/非活性が条件通りに切り替わる", f"活性状態が設計と不一致(初期:{e0} 条件成立:{e1} 戻した:{e2} / 設計:False,True,False)")
    if k == "input_control":
        it = c["item"]; page.fill(it["selector"], ""); page.click(it["selector"]); page.keyboard.type("abc")
        got = page.input_value(it["selector"])
        return R(got == "", "数字以外は入力できない", f"数字以外が入力できてしまう(入力後の値:{got!r})")
    if k == "boundary_ok":
        it, bk = c["item"], c["bound"]
        if it.get("boundary_exempt"):   # 設計が理由つきで自動の境界検査を免除。合格にはせず判定不能のまま(代替の検査は設計側のケースで見る)
            return Finding(cid, UND, f"自動の境界検査は設計により免除(理由:{it['boundary_exempt']})。代替の検査は設計側の論理ケースで確認すること", refs)
        val = "あ" * it["max_length"] if bk == "max_length" else str(it[bk])
        fill_valid(page, s, items, pre=_pre_for(it)); controls.set_value(page, it, val)
        sub = _submit_ok(page, s, base)
        got = _visible_err(page, it["error_selector"]) if it.get("error_selector") else ""
        ok = _urlpath(page).endswith(sub["goto"]) and not got
        return R(ok, f"境界値({bk}={len(val) if bk=='max_length' else val})が受理された", f"設計上有効な境界値({bk})が拒否された(エラー:{got!r} URL:{page.url})")
    if k == "validation":
        it, v = c["item"], c["v"]; w = v["when"]
        pre = _pre_for(it) + [(g["item"], g["value"]) for g in v.get("given", [])]
        fill_valid(page, s, items, pre=pre)
        defaults = {"empty": "", "unselected": "", "too_long": "あ" * (it.get("max_length", 0) + 1),
                    "below_min": str(it.get("min", 1) - 1), "above_max": str(it.get("max", 0) + 1), "not_integer": "1.5"}
        val = v["value"] if "value" in v else defaults[w]
        if controls.ctl(it) in ("text", "number", "combobox", "textarea"):
            page.evaluate("([s,v])=>{const e=document.querySelector(s);e.removeAttribute('maxlength');e.value=v}", [it["selector"], val])
        else:
            controls.set_value(page, it, val)
        sub = _submit_action(s); page.click(sub["selector"]); page.wait_for_load_state()
        got = _visible_err(page, it["error_selector"]); ok = got == v["message"]
        return R(ok, "エラーメッセージが設計通り", f"エラーメッセージ不一致(設計:{v['message']!r} 実際:{got!r})")
    if k == "action":
        a = c["action"]
        for sql in a.get("given_db", []):           # 事前に必要なDB状態を投入する
            con_ = sqlite3.connect(_CFG["db"]); con_.execute(sql); con_.commit(); con_.close()
        if a.get("kind") == "navigate":
            page.click(a["selector"]); page.wait_for_load_state(); ok = _urlpath(page).endswith(a["goto"])
            return R(ok, "遷移先が設計通り", f"遷移先不一致(設計:{a['goto']} 実際:{page.url})")
        if a.get("kind") == "submit_ok":
            fill_valid(page, s, items, design_vals=a.get("input"))
            page.click(a["selector"]); page.wait_for_load_state()
            ok = _urlpath(page).endswith(a["goto"]) and all(t in page.inner_text("body") for t in a.get("expect_text", []))
            return R(ok, "登録後の遷移・表示が設計通り", f"登録後の遷移/表示が設計と不一致(実際:{page.url})")
        if a.get("kind") == "back":
            page.click(a["selector"]); page.wait_for_load_state(); ok = urlparse(page.url).path == a["goto"]
            return R(ok, "戻る操作の遷移先が設計通り", f"戻る操作の遷移先が不一致(設計:{a['goto']} 実際:{page.url})")
        if a.get("kind") == "login_fail":
            for it in s["items"]: page.fill(it["selector"], "wrong")
            page.click(a["selector"]); page.wait_for_load_state(); got = _visible_err(page, a["error_selector"])
            return R(got == a["message"], "ログイン失敗メッセージが設計通り", f"不一致(設計:{a['message']!r} 実際:{got!r})")
        if a.get("kind") == "login_ok":
            _login(page, base, design); ok = _urlpath(page).endswith(a["goto"])
            return R(ok, "ログイン成功後の遷移が設計通り", f"遷移不一致(実際:{page.url})")
        return Finding(cid, UND, f"未対応のaction種別 {a.get('kind')}(検証していない)", refs)
    if k == "label_assoc":
        it = c["item"]; sel = it["selector"]
        for iid, v in _pre_for(it): controls.set_value(page, items[iid], v)
        cid_ = page.get_attribute(sel, "id")
        lab = page.query_selector(f"label[for='{cid_}']")
        if not lab: return Finding(cid, FAIL, "ラベルが項目に紐づいていない(label[for]なし)", refs)
        if it.get("control") == "checkbox":
            b = page.is_checked(sel); lab.click(); ok = page.is_checked(sel) != b
        else:
            page.evaluate("document.activeElement && document.activeElement.blur()"); lab.click()
            ok = page.evaluate("document.activeElement.id") == cid_
        return R(ok, "ラベル操作で項目が操作対象になる", "ラベルをクリックしても項目にフォーカス/切替が起きない")
    if k == "initial_focus":
        got = page.evaluate("document.activeElement.id"); exp = s["initial_focus"].lstrip("#")
        return R(got == exp, f"初期フォーカスが設計通り(#{exp})", f"初期フォーカスが設計と不一致(設計:#{exp} 実際:#{got})")
    if k == "tab_order":
        order = [x.lstrip("#") for x in s["tab_order"]]
        page.evaluate("()=>{const a=document.createElement('span');a.tabIndex=0;a.id='__start';document.body.prepend(a);a.focus()}")
        got, prev = [], "__start"
        for _ in order:
            for _try in range(8):                      # date入力など、1項目内で複数回止まる部品は同一項目として数える
                page.keyboard.press("Tab"); cur = page.evaluate("document.activeElement.id")
                if cur != prev: break
            got.append(cur); prev = cur
        return R(got == order, f"Tab移動順が設計通り{order}", f"Tab移動順が設計と不一致(設計:{order} 実際:{got})")
    if k == "error_focus":
        it, v = c["item"], c["v"]
        fill_valid(page, s, items, pre=_pre_for(it) + [(g["item"], g["value"]) for g in v.get("given", [])])
        defaults = {"empty": "", "unselected": ""}
        val = v["value"] if "value" in v else defaults.get(v["when"], "")
        if controls.ctl(it) in ("text", "number", "combobox", "textarea"):
            page.evaluate("([s,v])=>{const e=document.querySelector(s);e.value=v}", [it["selector"], val])
        else:
            controls.set_value(page, it, val)
        page.click(_submit_action(s)["selector"]); page.wait_for_load_state()
        got = page.evaluate("document.activeElement.id"); exp = it["selector"].lstrip("#")
        return R(got == exp, "エラー発生時に該当項目へフォーカスが移る", f"エラー時のフォーカスが設計と不一致(設計:#{exp} 実際:#{got})")
    if k == "key":
        ky = c["key"]; ex = ky["expect"]
        if ky.get("fill_valid"): fill_valid(page, s, items)
        if "type" in ky: page.fill(ky["target"], ky["type"])
        page.focus(ky["target"]); page.keyboard.press(ky["key"]); page.wait_for_timeout(300); page.wait_for_load_state()
        if "goto" in ex: ok, info = _urlpath(page).endswith(ex["goto"]), page.url
        elif ex.get("stay"): ok, info = page.url.split("?")[0].endswith(s["path"]), page.url
        else: ok, info = page.input_value(ky["target"]) == "", page.input_value(ky["target"])
        return R(ok, f"キー {ky['key']} の挙動が設計通り", f"キー {ky['key']} の挙動が設計と不一致(期待:{ex} 実際:{info})")
    if k == "buttons_complete":
        found = page.eval_on_selector_all("button, input[type=submit], input[type=button]", "els=>els.map(e=>e.id?'#'+e.id:e.outerHTML.slice(0,40))")
        declared = {b["selector"] for b in s["buttons"]}
        extra = [x for x in found if x not in declared]; missing = [x for x in declared if not page.query_selector(x)]
        return R(not extra and not missing, "画面上のボタンが設計と完全一致", f"ボタンが設計と不一致(設計に無いボタン:{extra} 画面に無いボタン:{missing})")
    if k == "button":
        b = c["button"]; ex = b["expect"]; el = page.query_selector(b["selector"])
        if not el: return Finding(cid, FAIL, f"ボタンが存在しない {b['selector']}", refs)
        lab = (el.inner_text() or el.get_attribute("value") or "").strip()
        if lab != b["label"]: return Finding(cid, FAIL, f"ボタン表示が設計と不一致(設計:{b['label']} 実際:{lab})", refs)
        if ex.get("disabled"): return R(el.is_disabled(), "ボタンが非活性(設計通り)", "ボタンが活性になっている(設計は非活性)")
        before = page.url
        if ex.get("needs_valid"): fill_valid(page, s, items)
        page.click(b["selector"]); page.wait_for_load_state()
        if "goto" in ex: ok = urlparse(page.url).path == ex["goto"]; info = page.url
        else: ok = page.url == before or page.url.split("?")[0] == before.split("?")[0]; info = page.url
        return R(ok, f"ボタン『{b['label']}』の挙動が設計通り", f"ボタン『{b['label']}』の遷移が設計と不一致(期待:{ex} 実際:{info})")
    if k == "table_initial":
        t = c["table"]; sel = t["selector"]
        heads = page.eval_on_selector_all(sel + " thead th", "els=>els.map(e=>e.textContent.trim())")
        rows = page.eval_on_selector_all(sel + " tbody tr", "rs=>rs.map(r=>[...r.cells].map(c=>c.textContent.trim()))")
        exp_rows = [[str(x) for x in r] for r in t["initial_rows"]]
        ok = heads == t["columns"] and rows == exp_rows
        if ok and t.get("sort"):
            col = t["columns"].index(t["sort"]["column"]); vals = [r[col] for r in rows]
            ok = vals == sorted(vals, reverse=t["sort"].get("order") == "desc")
        return R(ok, "テーブルの列見出し・初期表示行・並び順が設計通り", f"テーブル初期表示が設計と不一致(見出し 設計:{t['columns']} 実際:{heads} / 行 設計:{exp_rows} 実際:{rows})")
    if k == "logic":
        lc = c["lc"]; sub = _submit_action(s)
        for sql in lc.get("given_db", []):          # 事前に必要なDB状態(既存予約など)を投入する
            con_ = sqlite3.connect(_CFG["db"]); con_.execute(sql); con_.commit(); con_.close()
        fill_valid(page, s, items, pre=[(g["item"], g["value"]) for g in lc["given"]])
        page.click(sub["selector"]); page.wait_for_load_state()
        ex = lc["expect"]
        if ex == "ok":
            ok = _urlpath(page).endswith(sub["goto"]); info = page.url
            th = lc.get("then")
            if ok and th:
                rows = page.eval_on_selector_all(th["selector"] + " tbody tr", "rs=>rs.map(r=>[...r.cells].map(c=>c.textContent.trim()))")
                exp = [[str(x) for x in r] for r in th["rows"]]
                if rows != exp: return Finding(cid, FAIL, f"受理後の画面表示が設計と不一致(設計:{exp} 実際:{rows})", refs)
            da_ = lc.get("db_after")
            if ok and da_:
                got_db = _q(da_["query"])
                if got_db != [list(r) for r in da_["rows"]]:
                    return Finding(cid, FAIL, f"受理後のDBが設計と不一致(設計:{da_['rows']} 実際:{got_db})", refs)
            return R(ok, "論理条件(受理されるべき入力)が受理された", f"受理されるべき入力が拒否された/遷移しない(URL:{info})")
        got = _visible_err(page, ex["error_selector"])
        if _urlpath(page).endswith(sub["goto"]): return Finding(cid, FAIL, f"拒否されるべき入力で登録/遷移してしまった(URL:{page.url})", refs)
        da = lc.get("db_after")
        if da:
            got_db = _q(da["query"])
            if got_db != [list(r) for r in da["rows"]] and got_db != [tuple(r) for r in da["rows"]]:
                return Finding(cid, FAIL, f"拒否されるべき入力なのにDBが変化した(設計:{da['rows']} 実際:{got_db})", refs)
        return R(got == ex["message"], "論理条件(拒否されるべき入力)が設計通り拒否された、登録されず画面に留まった", f"拒否されるべき入力のエラーが設計と不一致(設計:{ex['message']!r} 実際:{got!r} URL:{page.url})")
    if k == "displays":
        bad_ = []
        for d_ in s["displays"]:
            exp = str(items[d_["from_item"]]["sample_valid"]); got = page.inner_text(d_["selector"]).strip()
            if got != exp: bad_.append(f"{d_['selector']} 設計:{exp} 実際:{got}")
        return R(not bad_, "確認画面に入力値が正しく表示される", "; ".join(bad_))
    if k == "back_restore":
        a = c["action"]; src = next(x for x in design["screens"] if x["id"] == a["restores"])
        page.click(a["selector"]); page.wait_for_load_state()
        bad_ = []
        for it in src["items"]:
            if it.get("sample_valid") is None or (it.get("visible_when") and not controls.visible(page, it["selector"])): continue
            got, exp = controls.get_value(page, it), it["sample_valid"]
            if controls.ctl(it) == "checkbox_group": exp = sorted(exp)
            if str(got) != str(exp): bad_.append(f"{it['id']} 設計:{exp!r} 実際:{got!r}")
        return R(page.url.split("?")[0].endswith(a["goto"]) and not bad_, "戻ると遷移前の入力値が復元される", f"戻ったときの状態が設計と不一致(URL:{page.url} {bad_})")
    if k == "db_effect":
        a = c["action"]; de = a["db_effect"]
        before = _q(de["query"]); 
        if before != de["before"]: return Finding(cid, FAIL, f"操作前のDB値が設計と不一致(設計:{de['before']} 実際:{before})", refs)
        fill_valid(page, s, items, design_vals=a.get("input")); page.click(a["selector"]); page.wait_for_load_state()
        after = _q(de["query"])
        return R(after == de["after"], "操作後のDBの値が設計通り", f"操作後のDB値が設計と不一致(設計:{de['after']} 実際:{after} URL:{page.url})")
    if k == "screenshot":
        sid = s["id"]; png = page.screenshot(full_page=True)
        shots = _CFG.get("shots")
        if shots:
            d_ = Path(shots) / "screens"; d_.mkdir(parents=True, exist_ok=True); (d_ / f"{sid}.png").write_bytes(png)
        bl = Path(_CFG["baseline"]) / f"{sid}.png"
        if _CFG.get("update"):
            bl.parent.mkdir(parents=True, exist_ok=True); bl.write_bytes(png)
            return Finding(cid, UND, "ベースラインを更新した(比較は未実施)", refs)
        if not bl.exists(): return Finding(cid, UND, "ベースライン未作成のため比較できない(--update-baseline で作成)", refs)
        same = bl.read_bytes() == png
        if not same:
            try:
                import io
                from PIL import Image, ImageChops
                a_, b_ = Image.open(io.BytesIO(png)).convert("RGB"), Image.open(bl).convert("RGB")
                same = a_.size == b_.size and ImageChops.difference(a_, b_).getbbox() is None
            except Exception: pass
        return R(same, "スクリーンショットがベースラインと一致", "スクリーンショットがベースラインと不一致(見た目が変わった)")
    if k == "dead_links":
        hrefs = [a.get_attribute("href") for a in page.query_selector_all("a[href]")]
        designed = {a.get("goto") for a in s.get("actions", []) if a.get("goto")} | {t for t in s.get("allowed_links", [])}
        probs = []
        for h in hrefs:
            r = page.request.get(urljoin(base, h))
            if r.status >= 400: probs.append(f"デッドリンク {h} ({r.status})")
            if h not in designed: probs.append(f"設計に無いリンク {h}")
        return R(not probs, "リンクは全て生きており設計に存在", "; ".join(probs))
    if k == "health":
        page.reload(); page.wait_for_load_state(); issues = errs + bad
        return R(not issues, "コンソールエラー・HTTPエラーなし", "; ".join(issues[:3]))
    return Finding(cid, UND, f"未知のケース種別 {k}", refs)

"""部品種別ごとの操作・状態取得。control: text(既定)/number/select/combobox/radio/checkbox/checkbox_group/textarea"""
from __future__ import annotations


def ctl(it): return it.get("control", "text")


def visible(page, sel):
    el = page.query_selector(sel)
    return bool(el and el.is_visible())


def enabled(page, sel):
    return page.is_enabled(sel)


def set_value(page, it, v):
    c = ctl(it)
    if c == "select":
        try:
            page.select_option(it["selector"], value=v, timeout=2000)
        except Exception:
            # 選択肢に無い値(改ざん入力の再現): DOMに一時的な選択肢を足して選ぶ
            page.eval_on_selector(it["selector"], "(e,v)=>{const o=document.createElement('option');o.value=v;o.text=v;e.add(o);}", v)
            page.select_option(it["selector"], value=v, timeout=2000)
    elif c == "radio":
        page.check(next(o["selector"] for o in it["options"] if o["value"] == v))
    elif c == "checkbox_group":
        for o in it["options"]:
            page.set_checked(o["selector"], o["value"] in (v or []))
    elif c == "checkbox":
        page.set_checked(it["selector"], bool(v))
    else:
        page.fill(it["selector"], str(v))


def get_value(page, it):
    c = ctl(it)
    if c == "select":
        return page.eval_on_selector(it["selector"], "e=>e.value")
    if c == "radio":
        return next((o["value"] for o in it["options"] if page.is_checked(o["selector"])), None)
    if c == "checkbox_group":
        return sorted(o["value"] for o in it["options"] if page.is_checked(o["selector"]))
    if c == "checkbox":
        return page.is_checked(it["selector"])
    return page.input_value(it["selector"])


def option_list(page, it):
    """実画面の選択肢を [[value,label],...] で返す。"""
    c = ctl(it)
    if c == "select":
        return page.eval_on_selector_all(it["selector"] + " option", "els=>els.map(e=>[e.value,e.textContent.trim()])")
    if c == "combobox":
        return page.eval_on_selector_all(it["datalist_selector"] + " option", "els=>els.map(e=>[e.value,e.value])")
    out = []
    for o in it["options"]:
        lab = page.query_selector(f"label[for='{o['selector'].lstrip('#')}']")
        out.append([page.get_attribute(o["selector"], "value"), lab.inner_text().strip() if lab else None])
    return out


def design_options(it):
    return [[o["value"], o.get("label", o["value"])] for o in it["options"]]

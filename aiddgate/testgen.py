"""設計書→テストケースを決定論的に生成(LLM不使用)。各ケースは設計要素IDと要求IDを持つ。"""
from __future__ import annotations


def _ctx(screen):
    return {"screen": screen["id"], "path": screen["path"]}


def generate(design: dict, with_screenshots: bool = False) -> list[dict]:
    cases: list[dict] = []
    login = next((s for s in design["screens"] if s.get("is_login")), None)

    def add(cid, kind, el, src, **kw):
        cases.append({"id": cid, "kind": kind, "element": el, "requirements": src, **kw})

    for s in design["screens"]:
        sid, src = s["id"], s.get("source", [])
        add(f"{sid}:open", "open", sid, src, screen=s)
        for r in s.get("rules", []) or []:
            if r["kind"] == "redirect_if_anonymous":
                add(f"{r['id']}", "redirect_anon", r["id"], r["source"], screen=s, to=r["to"])
        for it in s.get("items", []) or []:
            add(f"{it['id']}:exists", "item_attrs", it["id"], it["source"], screen=s, item=it)
            c = it.get("control", "text")
            if "initial" in it:
                add(f"{it['id']}:initial", "initial_value", it["id"], it["source"], screen=s, item=it)
            if c in ("select", "combobox", "radio", "checkbox_group"):
                add(f"{it['id']}:options", "options_exact", it["id"], it["source"], screen=s, item=it)
            if c in ("select", "radio"):
                for o in it["options"]:
                    if o["value"] != "":
                        add(f"{it['id']}:select_{o['value']}", "option_each", it["id"], it["source"], screen=s, item=it, opt=o)
            if c == "radio":
                add(f"{it['id']}:exclusive", "radio_exclusive", it["id"], it["source"], screen=s, item=it)
            if c == "checkbox_group":
                add(f"{it['id']}:multi", "group_multi", it["id"], it["source"], screen=s, item=it)
            if it.get("visible_when"):
                add(f"{it['id']}:visibility", "visible_toggle", it["id"], it["source"], screen=s, item=it)
            if c in ("text", "number", "select", "combobox", "textarea", "checkbox") and not it.get("label_selector"):
                add(f"{it['id']}:label_assoc", "label_assoc", it["id"], it["source"], screen=s, item=it)
            if s.get("error_focus") and it.get("validations"):
                add(f"{it['id']}:error_focus", "error_focus", it["id"], it["source"], screen=s, item=it, v=it["validations"][0])
            if it.get("input_control") == "numeric_only":
                add(f"{it['id']}:input_control", "input_control", it["id"], it["source"], screen=s, item=it)
            for bk in ("max_length", "min", "max"):
                if bk in it:
                    add(f"{it['id']}:boundary_ok_{bk}", "boundary_ok", it["id"], it["source"], screen=s, item=it, bound=bk)
            for v in it.get("validations", []) or []:
                add(f"{it['id']}:{v.get('name', v['when'])}", "validation", it["id"], it["source"], screen=s, item=it, v=v)
        for a in s.get("actions", []) or []:
            add(f"{a['id']}", "action", a["id"], a["source"], screen=s, action=a)
            if a.get("db_effect"):
                add(f"{a['id']}:db_effect", "db_effect", a["id"], a["source"], screen=s, action=a)
            if a.get("kind") == "back":
                add(f"{a['id']}:restore", "back_restore", a["id"], a["source"], screen=s, action=a)
            if a.get("enabled_when"):
                add(f"{a['id']}:enabled", "enabled_toggle", a["id"], a["source"], screen=s, action=a)
        for t in s.get("tables", []) or []:
            add(f"{t['id']}:initial", "table_initial", t["id"], t["source"], screen=s, table=t)
        for lg in s.get("logic_rules", []) or []:
            for i, lc in enumerate(lg["cases"], 1):
                add(f"{lg['id']}:{lc.get('name', i)}", "logic", lg["id"], lg["source"], screen=s, lc=lc)
        for ky in s.get("keys", []) or []:
            add(ky["id"], "key", ky["id"], ky["source"], screen=s, key=ky)
        if s.get("buttons"):
            add(f"{sid}:buttons_complete", "buttons_complete", sid, src, screen=s)
            for b in s["buttons"]:
                add(b["id"], "button", b["id"], b["source"], screen=s, button=b)
        if s.get("initial_focus"):
            add(f"{sid}:initial_focus", "initial_focus", sid, src, screen=s)
        if s.get("tab_order"):
            add(f"{sid}:tab_order", "tab_order", sid, src, screen=s)
        if s.get("displays"):
            add(f"{sid}:displays", "displays", sid, src, screen=s)
        if with_screenshots:
            add(f"{sid}:screenshot", "screenshot", sid, src, screen=s)
        add(f"{sid}:links", "dead_links", sid, src, screen=s)
        add(f"{sid}:health", "health", sid, src, screen=s)
    for t in (design.get("database") or {}).get("tables", []):
        add(f"{t['id']}:db_initial", "db_initial", t["id"], t["source"], table=t)
    return cases

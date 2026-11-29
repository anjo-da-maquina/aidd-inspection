from __future__ import annotations
import re
import yaml


def load_yaml(path):
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f)


def norm(s: str) -> str:
    return re.sub(r"\s+", "", s or "")


def _dump(d: dict) -> str:
    return yaml.safe_dump(d, allow_unicode=True, sort_keys=False)


CHILD_KINDS = (("item", "items"), ("action", "actions"), ("rule", "rules"), ("table", "tables"),
               ("logic", "logic_rules"), ("key", "keys"), ("button", "buttons"))


def flatten(design: dict) -> dict:
    """設計書を要素ID→{kind,data,text,screen} に平坦化する。textは引用検証に使う。"""
    out, dups = {}, []
    child_keys = {k for _, k in CHILD_KINDS}

    def add(kind, data, screen):
        eid = data.get("id")
        if eid in out:
            dups.append(eid)
        shallow = {k: v for k, v in data.items() if k not in child_keys}
        out[eid] = {"kind": kind, "data": shallow, "text": _dump(shallow), "screen": screen}

    for s in design.get("screens", []):
        add("screen", s, s["id"])
        for kind, key in CHILD_KINDS:
            for e in s.get(key, []) or []:
                add(kind, e, s["id"])
    for t in (design.get("database") or {}).get("tables", []):
        add("db", t, None)
    out["__dups__"] = dups
    return out

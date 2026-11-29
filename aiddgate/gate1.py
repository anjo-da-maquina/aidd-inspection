"""設計審査: 要望 → 設計書。『頼んだ通りの設計か』。"""
from __future__ import annotations
import json
import re
from pathlib import Path
from .models import Finding, PASS, FAIL, UND
from .design import load_yaml, flatten, norm


def _judge_tasks(reqs, links, flat):
    tasks = []
    for r in reqs:
        eids = links.get(r["id"], [])
        if not eids:
            continue
        tasks.append({
            "requirement": {"id": r["id"], "text": r["text"]},
            "linked_elements": [{"id": e, "text": flat[e]["text"]} for e in eids],
            "instruction": (
                "要求の文面と、紐づいた設計要素の全てを突き合わせ判定せよ。verdictは consistent / inconsistent / unclear。"
                "reviewed_elementsに見た要素IDを全て列挙。要求を超える勝手な追加はunsupported_elementsに列挙。"
                "evidenceの各項に element, quote_req(要求文からの逐語引用), quote_design(その要素の逐語引用)を必ず付ける。"
                "引用が逐語でない判定は無効になる。確信が持てなければ unclear とせよ(consistentに丸めない)。"),
        })
    return tasks


def run(dir_: str, out_dir: str | None = None):
    d = Path(dir_)
    reqs = load_yaml(d / "requirements.yaml")["requirements"]
    design = load_yaml(d / "design.yaml")
    flat = flatten(design)
    dups = flat.pop("__dups__")
    rmap = {r["id"]: r for r in reqs}
    F: list[Finding] = []

    # G1-00 構造
    for x in dups:
        F.append(Finding("G1-00", FAIL, "設計要素IDが重複している。", [x]))
    # 要素→要求
    links: dict[str, list[str]] = {}
    for eid, e in flat.items():
        src = e["data"].get("source") or []
        if not src:
            F.append(Finding("G1-01", FAIL, "根拠の要求IDが無い設計要素(勝手な追加)。", [eid]))
        for rid in src:
            if rid not in rmap:
                F.append(Finding("G1-01", FAIL, f"存在しない要求ID {rid} を根拠にしている(架空の根拠)。", [eid, rid]))
            else:
                links.setdefault(rid, []).append(eid)

    pv0 = load_yaml(d / "provenance.yaml") if (d / "provenance.yaml").exists() else None
    # G1-02/03 網羅・曖昧
    in_scope = []
    for r in reqs:
        rid = r["id"]
        res = r.get("resolution")
        if res and pv0 and str(res.get("by", "")).strip() == str(pv0.get("designer", "")).strip():
            F.append(Finding("G1-03", UND, "曖昧な要求の解釈を設計者自身が確定している(人間の確認ではない)。", [rid]))
            continue
        if r.get("ambiguous") and not res:
            F.append(Finding("G1-03", UND, "曖昧な要求で、人間の解釈確認(resolution)が無い。", [rid] + links.get(rid, [])))
            continue
        if r.get("ambiguous") and res.get("status") == "out_of_scope":
            if not res.get("by"):
                F.append(Finding("G1-03", UND, "対象外とされたが、確認した人(by)が無い。", [rid]))
            else:
                F.append(Finding("G1-02", PASS, f"人間({res['by']})が対象外と確認済み。", [rid]))
            continue
        in_scope.append(r)
        if not links.get(rid):
            F.append(Finding("G1-02", FAIL, "設計書に対応が無い(漏れ)。", [rid], r["text"]))

    # G1-04 数値の食い違い候補(双方向)
    def nums(rid): return set(re.findall(r"\d+", norm(rmap[rid]["text"]))) if rid in rmap else set()
    for eid, e in flat.items():
        allowed = set().union(*[nums(r) for r in e["data"].get("source", [])]) if e["data"].get("source") else set()
        for k in ("max_length", "min", "max"):
            if k in e["data"] and str(e["data"][k]) not in allowed:
                F.append(Finding("G1-04", UND, f"{k}={e['data'][k]} が根拠の要求文の数値{sorted(allowed)}に無い(歪み候補)。", [eid]))
    for r in in_scope:
        for n in sorted(nums(r["id"])):
            if links.get(r["id"]) and not any(re.search(rf"(?<!\d){n}(?!\d)", flat[e]["text"]) for e in links[r["id"]]):
                F.append(Finding("G1-04", UND, f"要求文の数値{n}が紐づく設計要素に現れない(欠落候補)。", [r["id"]]))

    # G1-05 意味判定(LLM/人間の判定を、逐語引用の検証つきで受理)
    tasks = _judge_tasks(in_scope, links, flat)
    if out_dir:
        Path(out_dir).mkdir(parents=True, exist_ok=True)
        (Path(out_dir) / "judge_tasks.json").write_text(json.dumps(tasks, ensure_ascii=False, indent=2), encoding="utf-8")
    jpath = d / "judgments.json"
    judgments = {j["requirement"]: j for j in json.loads(jpath.read_text(encoding="utf-8"))} if jpath.exists() else {}
    for t in tasks:
        rid = t["requirement"]["id"]
        j = judgments.get(rid)
        if not j:
            F.append(Finding("G1-05", UND, "意味判定が未実施。", [rid]))
            continue
        linked = links[rid]
        ev_ok = True
        for ev in j.get("evidence", []):
            if ev.get("element") not in linked or norm(ev.get("quote_req", "")) == "" \
               or norm(ev["quote_req"]) not in norm(rmap[rid]["text"]) \
               or norm(ev.get("quote_design", "")) == "" \
               or norm(ev["quote_design"]) not in norm(flat[ev["element"]]["text"]):
                ev_ok = False
        if not j.get("evidence") or not ev_ok:
            F.append(Finding("G1-05", UND, "判定の引用が逐語で検証できない(判定を無効とする)。", [rid]))
            continue
        if set(j.get("reviewed_elements", [])) != set(linked):
            F.append(Finding("G1-05", UND, "紐づく設計要素を全て確認していない判定。", [rid]))
            continue
        extra = [e for e in j.get("unsupported_elements", []) if e in linked]
        if extra:
            F.append(Finding("G1-05", FAIL, "要求を超える設計要素(勝手な追加)。", [rid] + extra))
        if j["verdict"] == "inconsistent":
            F.append(Finding("G1-05", FAIL, "要求と設計が食い違う(歪み)。" + j.get("reason", ""), [rid] + [e["element"] for e in j["evidence"]]))
        elif j["verdict"] == "unclear":
            F.append(Finding("G1-05", UND, "判定者が不明と回答。", [rid]))
        elif j["verdict"] == "consistent" and not extra:
            F.append(Finding("G1-05", PASS, "要求と設計が一致(引用検証済み)。", [rid]))
    # G1-06 判定の独立性(作った主体と判定した主体が同一なら自己判定。合格にしない)
    pv_path = d / "provenance.yaml"
    pv = load_yaml(pv_path) if pv_path.exists() else None
    if not pv or not pv.get("designer") or not pv.get("judge"):
        F.append(Finding("G1-06", UND, "provenance.yaml が無い/designer・judgeが未記入で、判定の独立性を確認できない。"))
    elif str(pv["designer"]).strip() == str(pv["judge"]).strip():
        F.append(Finding("G1-06", UND, f"設計書を作った主体と判定した主体が同一({pv['designer']})。自己判定のため独立性なし。"))
    else:
        F.append(Finding("G1-06", PASS, f"設計者({pv['designer']})と判定者({pv['judge']})が別主体(自己申告)。"))
    return F, tasks

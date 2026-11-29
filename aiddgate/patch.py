"""パッチ系: 適用前後の実機検品結果を比較する。
- 退行: 前は合格だったのに後は合格でない(申告なし)→ 不合格
- 非宣言の画面変更: スクリーンショットが変わったのに申告が無い → 不合格
- 申告済みの変更: 設計書の更新が必要 → 判定不能(合格に丸めない)
- 修正: 前は不合格→後は合格(情報)"""
from __future__ import annotations
import json
from pathlib import Path
from .models import Finding, PASS, FAIL, UND
from .design import load_yaml


def _load(d):
    return {f["check"]: f for f in json.loads((Path(d) / "gate2.json").read_text(encoding="utf-8"))}


def compare(before_dir, after_dir, declared_path=None) -> list[Finding]:
    b, a = _load(before_dir), _load(after_dir)
    decl = (load_yaml(declared_path) or {}).get("changes", []) if declared_path else []
    declared = {c["element"] for c in decl}

    def is_declared(f): return any(r in declared for r in f["refs"][:1]) or f["check"].split(":")[0] in declared
    out: list[Finding] = []
    decl_screens = declared | {e.split(".")[0] for e in declared if e.startswith("SCR-")}
    for cid, fa in a.items():
        if cid.endswith(":screenshot"): continue      # 画像の差は下で画像ファイル同士を比較する
        fb = b.get(cid)
        if fb is None:
            out.append(Finding("PATCH-new", UND, "パッチ後に新しく現れた検査(前に無い)。", [cid])); continue
        if fb["verdict"] == fa["verdict"]: continue
        if fb["verdict"] == FAIL and fa["verdict"] == PASS:
            out.append(Finding("PATCH-fixed", PASS, "パッチで不合格が解消した。", [cid])); continue
        if is_declared(fa):
            out.append(Finding("PATCH-declared", UND, f"申告済みの変更により挙動が変わった。設計書の更新が必要。{fa['message']}", [cid]))
        else:
            out.append(Finding("PATCH-regression", FAIL, f"申告の無い変更で退行({fb['verdict']}→{fa['verdict']})。{fa['message']}", [cid]))
    for cid in b:
        if cid not in a and not cid.endswith(":screenshot"): out.append(Finding("PATCH-removed", UND, "パッチ後に消えた検査。", [cid]))
    sb, sa = Path(before_dir) / "shots" / "screens", Path(after_dir) / "shots" / "screens"
    if sb.exists() and sa.exists():
        for png in sorted(sa.glob("*.png")):
            ref = sb / png.name
            if ref.exists() and ref.read_bytes() != png.read_bytes():
                sid = png.stem
                if sid in decl_screens: out.append(Finding("PATCH-visual", UND, "申告済みの画面変更(見た目が変わった)。設計書/基準画像の更新が必要。", [sid]))
                else: out.append(Finding("PATCH-visual", FAIL, "申告の無い画面の見た目の変化。", [sid]))
    if not any(f.check == "PATCH-regression" or f.check == "PATCH-visual" for f in out) and not out:
        out.append(Finding("PATCH-none", PASS, "前後で検査結果に差が無い。", []))
    return out

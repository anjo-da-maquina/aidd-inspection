"""Parrhesia差し込み口。Parrhesiaの検出は「要確認の合図」であり不正の確定ではない(READMEの方針)ため、
検出=判定不能、Parrhesiaが使えない/入力なし=判定不能(未実施)として扱い、合格には丸めない。"""
from __future__ import annotations
import os
import subprocess
import sys
from pathlib import Path
from .models import Finding, UND, PASS

_ROOT = Path(__file__).resolve().parents[2]
# 置き場所は環境で2通り(../parrhesia か ../anjo-da-maquina/parrhesia)。
DEFAULT_PATH = next((p for p in (_ROOT / "parrhesia", _ROOT / "anjo-da-maquina" / "parrhesia") if p.exists()), _ROOT / "parrhesia")


def _load(path=None):
    p = path or os.environ.get("PARRHESIA_PATH") or str(DEFAULT_PATH)
    if p and Path(p).exists() and p not in sys.path:
        sys.path.insert(0, p)
    try:
        import parrhesia.diff_fraud as df
        return df
    except Exception:
        return None


def git_diff(repo: str, base: str, head: str) -> str:
    r = subprocess.run(["git", "-C", repo, "diff", base, head], capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode != 0:
        raise RuntimeError(r.stderr)
    return r.stdout


def audit(gate: str, *, report_text: str | None, diff_text: str | None,
          repo_root: str | None, parrhesia_path=None) -> list[Finding]:
    tag = f"P-{gate}"
    df = _load(parrhesia_path)
    if df is None:
        return [Finding(tag, UND, "Parrhesiaを読み込めず未実施。合格とは扱わない。")]
    if not diff_text and not report_text:
        return [Finding(tag, UND, "Parrhesiaに渡す差分もAIの完了報告も無く、未実施。")]
    out: list[Finding] = []
    if diff_text:
        for f in df.analyze_diff(diff_text):
            out.append(Finding(tag, UND, f"[{f.pattern_id}] {f.detail}", [f.file_path], f.evidence))
        if report_text:
            for path in df.find_undisclosed_changes(diff_text, report_text):
                out.append(Finding(tag, UND, "差分にあるが完了報告に無い変更(未開示)。", [path]))
    else:
        out.append(Finding(tag, UND, "差分が無く、手抜きパターン検出(diff)は未実施。"))
    if report_text and repo_root:
        for path in df.check_references_exist(report_text, repo_root):
            out.append(Finding(tag, UND, "完了報告が言及するファイルが実在しない。", [path]))
    if not out:
        out.append(Finding(tag, PASS, "Parrhesiaの検出パターンに該当なし(検出器が見ない範囲は保証しない)。"))
    return out

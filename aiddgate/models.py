from __future__ import annotations
from dataclasses import dataclass, field, asdict
from typing import List

PASS = "合格"
FAIL = "不合格"
UND = "判定不能"   # 確認できなかった。合格に丸めない。


@dataclass
class Finding:
    check: str
    verdict: str
    message: str
    refs: List[str] = field(default_factory=list)   # 要求ID・設計要素ID
    evidence: str = ""


def overall(findings: List[Finding]) -> str:
    """1件でも不合格なら不合格。判定不能が残れば判定不能。何も検査していなければ判定不能。"""
    if not findings:
        return UND
    vs = {f.verdict for f in findings}
    if FAIL in vs:
        return FAIL
    if UND in vs:
        return UND
    return PASS


def to_dicts(findings: List[Finding]):
    return [asdict(f) for f in findings]

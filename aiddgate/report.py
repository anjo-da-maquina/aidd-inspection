from __future__ import annotations
import json
from .models import Finding, overall, to_dicts, PASS, FAIL, UND


def render(title: str, findings: list[Finding]) -> str:
    cnt = {v: sum(f.verdict == v for f in findings) for v in (PASS, FAIL, UND)}
    lines = [f"# {title}", "", f"**総合判定: {overall(findings)}**  (合格 {cnt[PASS]} / 不合格 {cnt[FAIL]} / 判定不能 {cnt[UND]})", ""]
    for v in (FAIL, UND):
        rows = [f for f in findings if f.verdict == v]
        if rows:
            lines += [f"## {v}", ""]
            lines += [f"- [{f.check}] {f.message}  `{', '.join(f.refs)}`" for f in rows]
            lines.append("")
    return "\n".join(lines)


def save(path: str, title: str, findings: list[Finding]):
    open(path, "w", encoding="utf-8").write(render(title, findings))
    open(path.rsplit(".", 1)[0] + ".json", "w", encoding="utf-8").write(json.dumps(to_dicts(findings), ensure_ascii=False, indent=2))

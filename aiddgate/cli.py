from __future__ import annotations
import argparse, sys
from pathlib import Path
from . import gate1, runner, parrhesia_hook, report, patch
from .design import load_yaml
from .models import overall, PASS, FAIL

CODE = {PASS: 0, FAIL: 1}


def _parrhesia(gate, a):
    diff = parrhesia_hook.git_diff(a.repo, a.base, a.head) if a.repo and a.base and a.head else None
    rep = Path(a.report).read_text(encoding="utf-8") if a.report else None
    return parrhesia_hook.audit(gate, report_text=rep, diff_text=diff, repo_root=a.repo or a.dir)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="aiddgate")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for n in ("gate1", "gate2"):
        s = sub.add_parser(n); s.add_argument("dir")
        s.add_argument("--out", default="out")
        s.add_argument("--repo"); s.add_argument("--base"); s.add_argument("--head")
        s.add_argument("--report", help="AIの完了報告(Parrhesiaに渡す)")
        s.add_argument("--no-parrhesia", action="store_true")
    sub.choices["gate2"].add_argument("--app"); sub.choices["gate2"].add_argument("--bug", default="")
    sub.choices["gate2"].add_argument("--base-url")
    sub.choices["gate2"].add_argument("--baseline", help="スクリーンショット基準画像のディレクトリ(指定時のみ画像比較)")
    sub.choices["gate2"].add_argument("--update-baseline", action="store_true")
    pp = sub.add_parser("patch"); pp.add_argument("before"); pp.add_argument("after"); pp.add_argument("--declared")
    a = ap.parse_args(argv)
    if a.cmd == "patch":
        F = patch.compare(a.before, a.after, a.declared)
        print(report.render("パッチ前後の比較", F)); return CODE.get(overall(F), 2)
    Path(a.out).mkdir(parents=True, exist_ok=True)
    if a.cmd == "gate1":
        F, _ = gate1.run(a.dir, a.out)
        if not a.no_parrhesia: F += _parrhesia("G1", a)
        title = "設計審査 要望→設計書"
    else:
        design = load_yaml(Path(a.dir) / "design.yaml")
        proc = None
        base = a.base_url
        dbp = str(Path(a.out).resolve() / "app.db")
        Path(dbp).unlink(missing_ok=True)
        if not base:
            proc, base = runner.start_app(a.app, a.bug, dbp)
        try:
            F = runner.run(design, base, str(Path(a.out) / "shots"), db_path=dbp,
                           baseline_dir=a.baseline, update_baseline=a.update_baseline)
        finally:
            if proc: proc.terminate()
        if not a.no_parrhesia: F += _parrhesia("G2", a)
        title = "実機検品 設計書→実機"
    report.save(str(Path(a.out) / f"{a.cmd}.md"), title, F)
    print(report.render(title, F))
    return CODE.get(overall(F), 2)


if __name__ == "__main__":
    sys.exit(main())

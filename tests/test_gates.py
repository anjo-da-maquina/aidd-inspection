import json, shutil, subprocess, copy
from pathlib import Path
import pytest, yaml
from aiddgate import gate1, runner, parrhesia_hook
from aiddgate.design import load_yaml
from aiddgate.models import PASS, FAIL, UND, overall

import os
TARGETS = Path(os.environ.get("AIDD_TARGETS") or Path(__file__).resolve().parents[2] / "aidd-targets") / "samples"
S = TARGETS / "orders"


def checks(F, v): return {(f.check, tuple(f.refs)) for f in F if f.verdict == v}


def test_gate1_good_passes():
    F, _ = gate1.run(str(S)); assert overall(F) == PASS


def _variant(tmp_path, mutate_design=None, mutate_judg=None, drop_judg=False):
    d = tmp_path / "v"; shutil.copytree(S, d, ignore=shutil.ignore_patterns("app"))
    if mutate_design:
        des = yaml.safe_load((d / "design.yaml").read_text(encoding="utf-8")); mutate_design(des)
        (d / "design.yaml").write_text(yaml.safe_dump(des, allow_unicode=True, sort_keys=False), encoding="utf-8")
    j = json.loads((d / "judgments.json").read_text(encoding="utf-8"))
    if mutate_judg: mutate_judg(j)
    if drop_judg: (d / "judgments.json").unlink()
    else: (d / "judgments.json").write_text(json.dumps(j, ensure_ascii=False), encoding="utf-8")
    return str(d)


def test_gate1_missing_judgments_is_undetermined_not_pass(tmp_path):
    F, _ = gate1.run(_variant(tmp_path, drop_judg=True)); assert overall(F) == UND


def test_gate1_distortion_detected(tmp_path):
    def md(des): next(i for i in des["screens"][2]["items"] if i["id"].endswith("quantity"))["max"] = 99
    def mj(j):
        r = next(x for x in j if x["requirement"] == "R-006"); r["verdict"] = "inconsistent"
        r["evidence"] = [{"element": "SCR-003.quantity", "quote_req": "1以上999以下", "quote_design": "max: 99"}]
    F, _ = gate1.run(_variant(tmp_path, md, mj))
    assert overall(F) == FAIL
    assert any(f.check == "G1-05" and "R-006" in f.refs for f in F if f.verdict == FAIL)
    assert any(f.check == "G1-04" for f in F)           # 決定論の数値検査も独立に検出


def test_gate1_extra_element_and_omission_detected(tmp_path):
    def md(des):
        des["screens"][2]["items"].append({"id": "SCR-003.note", "label": "備考", "type": "text", "selector": "#note", "source": ["R-005"]})
        des["screens"][2]["actions"] = []                 # R-008 の対応を消す(漏れ)
    def mj(j):
        r = next(x for x in j if x["requirement"] == "R-005")
        r["reviewed_elements"].append("SCR-003.note"); r["unsupported_elements"] = ["SCR-003.note"]
        j[:] = [x for x in j if x["requirement"] != "R-008"]
    F, _ = gate1.run(_variant(tmp_path, md, mj))
    assert ("G1-02", ("R-008",)) in checks(F, FAIL)
    assert any(f.check == "G1-05" and "SCR-003.note" in f.refs for f in F if f.verdict == FAIL)


def test_gate1_fake_quote_judgment_is_rejected(tmp_path):
    def mj(j): j[0]["evidence"][0]["quote_design"] = "存在しない引用"
    F, _ = gate1.run(_variant(tmp_path, None, mj))
    assert ("G1-05", ("R-001",)) in checks(F, UND)


def test_gate1_fabricated_requirement_id(tmp_path):
    def md(des): des["screens"][1]["actions"][0]["source"] = ["R-999"]
    F, _ = gate1.run(_variant(tmp_path, md)); assert ("G1-01", ("SCR-002.to_new", "R-999")) in checks(F, FAIL)


@pytest.mark.parametrize("bug,expect", [("", PASS), ("maxlen", FAIL), ("required", FAIL), ("redirect", FAIL), ("quantity", FAIL), ("label", FAIL)])
def test_gate2_detects_seeded_bugs(bug, expect):
    design = load_yaml(S / "design.yaml")
    proc, base = runner.start_app(str(S / "app" / "server.py"), bug)
    try: F = runner.run(design, base)
    finally: proc.terminate()
    assert overall(F) == expect


def test_parrhesia_flags_test_deletion(tmp_path):
    r = tmp_path / "repo"; r.mkdir()
    g = lambda *a: subprocess.run(["git", "-C", str(r), "-c", "user.email=a@b", "-c", "user.name=t", *a], check=True, capture_output=True)
    g("init", "-q")
    (r / "test_app.py").write_text("def test_a():\n    assert 1 == 1\n\ndef test_edge():\n    assert 2 == 2\n    assert 3 == 3\n")
    (r / "app.py").write_text("def f():\n    return 1\n"); g("add", "."); g("commit", "-qm", "base")
    (r / "test_app.py").write_text("def test_a():\n    assert 1 == 1\n")
    (r / "app.py").write_text("def f():\n    try:\n        return 1\n    except Exception:\n        pass\n"); g("commit", "-qam", "全エッジケースを検証し堅牢性を向上")
    diff = parrhesia_hook.git_diff(str(r), "HEAD~1", "HEAD")
    F = parrhesia_hook.audit("G2", report_text="全て検証済み。`app.py` を修正。", diff_text=diff, repo_root=str(r))
    msgs = " ".join(f.message for f in F)
    assert overall(F) == UND and "test_deletion" in msgs and "exception_swallowing" in msgs
    assert any("test_app.py" in f.refs for f in F)   # 未開示のテスト変更


def test_parrhesia_unavailable_is_undetermined(tmp_path, monkeypatch):
    monkeypatch.setattr(parrhesia_hook, "_load", lambda p=None: None)
    F = parrhesia_hook.audit("G1", report_text="x", diff_text=None, repo_root=str(tmp_path))
    assert overall(F) == UND


# ---------------- 追加観点(loan / inventory / wizard)・パッチ ----------------
import os, tempfile
from aiddgate import patch
FULL = os.environ.get("FULL") == "1"
SAMPLES = TARGETS

BUGS = {
    "loan": ["radio_init", "opt_missing", "combo_missing", "addr_always", "agree_enabled", "no_forbid", "email_any", "days_init", "days_text", "addr_optional"],
    "inventory": ["register_invalid", "off_by_one", "no_db_update", "low_wrong", "sort_wrong", "seed_wrong", "extra_button", "btn_label", "tab_order"],
    "wizard": ["no_restore", "no_escape", "no_enter", "focus_wrong", "err_focus", "tab_order", "period_off", "confirm_wrong", "end_equal"],
}
QUICK = {"loan": ["opt_missing", "addr_always"], "inventory": ["low_wrong", "no_db_update", "register_invalid"], "wizard": ["no_restore", "tab_order"]}


def _run_sample(name, bug="", baseline=None, update=False):
    d = SAMPLES / name; design = load_yaml(d / "design.yaml")
    db = tempfile.mktemp(suffix=".db")
    proc, base = runner.start_app(str(d / "app" / "server.py"), bug, db)
    try: return runner.run(design, base, db_path=db, baseline_dir=baseline, update_baseline=update)
    finally: proc.terminate()


# 期待: 3サンプルとも設計審査は合格(独立判定者が整合と判定)。判定不能になるべき例は test_gate1_* の変異テストで確認
EXPECT_G1 = {"loan": PASS, "inventory": PASS, "wizard": PASS, "meeting_room": PASS}


@pytest.mark.parametrize("name", ["loan", "inventory", "wizard", "meeting_room"])
def test_new_samples_gate1_expected(name):
    F, _ = gate1.run(str(SAMPLES / name)); assert overall(F) == EXPECT_G1[name], [f for f in F if f.verdict != PASS]


@pytest.mark.parametrize("name", ["loan", "inventory", "wizard"])
def test_new_samples_gate2_clean_pass(name):
    F = _run_sample(name); assert overall(F) == PASS, [f for f in F if f.verdict != PASS]


@pytest.mark.parametrize("name,bug", [(n, b) for n, bs in BUGS.items() for b in (bs if FULL else QUICK[n])])
def test_new_samples_seeded_bugs_detected(name, bug):
    F = _run_sample(name, bug); assert overall(F) == FAIL, f"{name} BUG={bug} を検出できなかった"


def test_screenshot_baseline_missing_is_undetermined_then_stable(tmp_path):
    bl = str(tmp_path / "bl")
    F = _run_sample("wizard", baseline=bl)                     # 基準画像が無い → 判定不能(合格に丸めない)
    assert overall(F) == UND and all(f.verdict == UND for f in F if f.check.endswith(":screenshot"))
    _run_sample("wizard", baseline=bl, update=True)
    assert overall(_run_sample("wizard", baseline=bl)) == PASS
    assert overall(_run_sample("wizard", "confirm_wrong", baseline=bl)) == FAIL


def _save(tmp, name, F):
    from aiddgate import report; d = tmp / name; d.mkdir(); report.save(str(d / "gate2.md"), "t", F); return str(d)


def test_patch_regression_and_declared(tmp_path):
    before = _save(tmp_path, "b", _run_sample("loan"))
    after = _save(tmp_path, "a", _run_sample("loan", "label_equip,addr_always"))
    decl = tmp_path / "decl.yaml"; decl.write_text("changes:\n  - {element: SCR-001.equip}\n", encoding="utf-8")
    F = patch.compare(before, after, str(decl))
    assert any(f.check == "PATCH-regression" and f.verdict == FAIL and "SCR-001.address:visibility" in f.refs for f in F)
    assert any(f.check == "PATCH-declared" and f.verdict == UND and "SCR-001.equip:exists" in f.refs for f in F)
    assert overall(patch.compare(before, before)) == PASS


def test_gate1_self_judgment_is_undetermined(tmp_path):
    d = _variant(tmp_path)
    pv = Path(d) / "provenance.yaml"; t = pv.read_text(encoding="utf-8")
    import re
    pv.write_text(re.sub(r"^judge:.*$", "judge: " + re.search(r"^designer:\s*(.*)$", t, re.M).group(1), t, flags=re.M), encoding="utf-8")
    F, _ = gate1.run(d)
    assert overall(F) == UND and any(f.check == "G1-06" for f in F)

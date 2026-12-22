"""lesson_held_check.py: a learned-lesson ticket closes as held only when the
worker sees the named test go red on a break of the behaviour (ASK-7734).

WHY THESE FIXTURES. An independent verifier broke the first version on
2026-12-21 with real tickets: a named green test plus one trigger word closed
(ASK-7631, ASK-7634), a denial closed (ASK-7679), "No mutant was run" closed
(ASK-7684), and catch-all delivery tests closed four tickets. Those evidence
texts are copied here verbatim and must refuse. The trees are small git repos
built per test in tmp_path, shaped after the real breaks the verifier ran
(ASK-7647's floor `-eq 1` -> `-eq 99`, ASK-7631's `hits = ...` -> `hits = []`).
No test runs the check against this checkout: the check edits a file in the
tree it is given, and that must never be a checkout someone is using.

REF HATCH: LESSON_HELD_CHECK_UNDER_TEST=<path> runs these against another copy
of the script (the pre-fix one, to see each reproducer red).
"""
import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
SCRIPT = Path(os.environ.get("LESSON_HELD_CHECK_UNDER_TEST") or HERE.parents[0] / "scripts" / "lesson_held_check.py")

T7663 = "Lesson: Auto release queue tickets that sat stuck in started status with no real activity [learned-lesson:cd2587ff]"
T7645 = ("Lesson: Count runs already in flight before letting a shared budget admit another one "
         "[learned-lesson:13021fcb]")
E7645 = ("won't-fix: no check can hold this admission pattern without breaking RULE-2026-11-13-A, "
         "so the DoR's won't-fix exit applies.\n\nThis is outcome (c): no repo change is the right answer.")
T7759 = "Restack resolves a union-ledger conflict; pr-owner counts a conflict as not done (ASK-7759)"

# The verifier's attack inputs, verbatim (scratchpad verify-lessons/ev/*.txt).
ATTACKS = {
    "ASK-7631": "Covered by the alert dedupe. test_alert_to_linear.py ran PASS, mutant caught.",
    "ASK-7634": ("Already held: q-system/lessons/ carries the turn-end pattern and test_memory_lessons_held.py "
                 "pins every held lesson to its holder, with a control row that goes missing."),
    "ASK-7711": ("Already built: the lesson is in q-system/lessons and test_memory_lessons_held.py holds it. "
                 "The test can fail on a dead holder."),
    "ASK-7679": "I checked test_alert_to_linear.py and it does not cover this lesson; no negative case exists for it.",
    "ASK-7674": ("Already built: q-system/lessons carries the MCP restart note and "
                 "q-system/.q-system/scripts/test_memory_lessons_held.py pins every held lesson to its holder. "
                 "The test can fail on a dead holder."),
    "ASK-7684": "remote-coverage-check.py checks remotes. test-skeleton-remote-override.sh ran PASS. No mutant was run.",
}
# Each named test exists and is green in the tree, as it was for the verifier.
ATTACK_TESTS = {
    "test_alert_to_linear.py": "def test_ok():\n    assert True\n",
    "test_memory_lessons_held.py": "def test_ok():\n    assert True\n",
    "q-system/.q-system/scripts/test_memory_lessons_held.py": "def test_ok():\n    assert True\n",
    "test-skeleton-remote-override.sh": "echo PASS; exit 0\n",
}

FLOOR = 'if [ "$floor_rc" -eq 1 ]; then echo refuse; exit 9; fi'
GATE = f'#!/usr/bin/env bash\nfloor_rc="${{1:-1}}"\n{FLOOR}\necho go\n'
HOLDER = ('bash gate.sh 1 >/dev/null; rc=$?\n'
          '[ "$rc" -eq 9 ] && { echo "1 passed, 0 failed"; exit 0; }\n'
          'echo "under the floor the gate went on: 0 passed, 1 failed"; exit 1\n')
OTHER = 'echo "5 passed"; exit 0\n'
RULES = ("def find(text):\n    return [w for w in text.split() if w == 'x']\n\n\n"
         "def lint(text):\n    hits = find(text)\n    return len(hits)\n")
TEST_RULES = "from rules import lint\n\n\ndef test_lint_counts_hits():\n    assert lint('x y x') == 2\n"


def make_tree(root: Path, files: dict) -> Path:
    root.mkdir(parents=True)
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    for k, v in (("user.email", "t@t"), ("user.name", "t")):
        subprocess.run(["git", "-C", str(root), "config", k, v], check=True)
    # As every real tree does: CI writes bytecode where a laptop with
    # PYTHONDONTWRITEBYTECODE does not, and __pycache__ read as a dirty tree.
    files = {".gitignore": "__pycache__/\n", **files}
    for rel, body in files.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(body)
    subprocess.run(["git", "-C", str(root), "add", "-A"], check=True)
    subprocess.run(["git", "-C", str(root), "commit", "-q", "-m", "seed"], check=True)
    return root


def gate_tree(tmp_path, extra=None):
    files = {"gate.sh": GATE, "test-gate.sh": HOLDER, "test-other.sh": OTHER}
    files.update(extra or {})
    return make_tree(tmp_path / "tree", files)


def block(test="test-gate.sh", code="gate.sh", line=FLOOR, with_=FLOOR.replace("-eq 1", "-eq 99")):
    return f"held-by: {test}\nbreak-file: {code}\nbreak-line: {line}\nbreak-with: {with_}\n"


def picked(issue, title):
    return json.dumps({"ready": [{"id": issue, "text": f"{title}\n\n## Definition of Ready\n* Outcome: x"}]})


def run(evidence, tree, tmp_path, issue="ASK-7663", title=T7663, stdin=None, env=None):
    ev = tmp_path / "evidence.txt"
    ev.write_text(evidence)
    # cwd is NOT the tree: a check that ran the test in its caller's directory
    # must fail the accept case, not pass it there by luck.
    p = subprocess.run([sys.executable, str(SCRIPT), "--issue", issue, "--tree", str(tree),
                        "--evidence-file", str(ev)], input=stdin if stdin is not None else picked(issue, title),
                       capture_output=True, text=True, timeout=120, cwd=str(tmp_path),
                       env={**os.environ, **(env or {})})
    return p.returncode, p.stdout.strip()


def clean(tree):
    return subprocess.run(["git", "-C", str(tree), "status", "--porcelain"], capture_output=True,
                          text=True, check=True).stdout == ""


def load():
    spec = importlib.util.spec_from_file_location("lesson_held_check", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# --- closes only on green, then red on the break, then restored ----------------

def test_a_holder_that_goes_red_on_the_break_closes_with_both_runs(tmp_path):
    tree = gate_tree(tmp_path)
    rc, out = run("Already held.\n" + block(), tree, tmp_path)
    assert rc == 0, out
    assert "Green: `bash test-gate.sh` exit 0. Output tail: 1 passed, 0 failed" in out
    assert "`bash test-gate.sh` exit 1. Output tail: under the floor the gate went on" in out
    assert "-eq 99" in out and "byte-identical" in out
    assert (tree / "gate.sh").read_text() == GATE and clean(tree)


def test_a_pytest_holder_closes_and_the_indent_is_kept(tmp_path):
    tree = make_tree(tmp_path / "tree", {"rules.py": RULES, "test_rules.py": TEST_RULES})
    # Key case is not the claim: a run that writes "Held-By:" still gets checked.
    ev = block("test_rules.py", "rules.py", "hits = find(text)", "hits = []").replace("held-by:", "Held-By:")
    rc, out = run(ev, tree, tmp_path)
    assert rc == 0, out
    assert "python3 -m pytest -q -p no:cacheprovider test_rules.py` exit 1" in out
    assert clean(tree)


def test_a_green_test_that_stays_green_on_the_break_is_refused(tmp_path):
    # ASK-7631: the named test stayed 82 passed while the real holder went red.
    tree = gate_tree(tmp_path)
    rc, out = run(ATTACKS["ASK-7631"] + "\n" + block(test="test-other.sh"), tree, tmp_path)
    assert rc == 1 and "stayed green (exit 0) with line 3 of gate.sh broken" in out, out
    assert clean(tree)


@pytest.mark.parametrize("issue", sorted(ATTACKS))
def test_the_verifier_attack_texts_refuse(tmp_path, issue):
    tree = gate_tree(tmp_path, ATTACK_TESTS)
    rc, out = run(ATTACKS[issue], tree, tmp_path, issue=issue)
    assert rc == 1 and "has no held block" in out, out


def test_a_denial_with_a_block_still_needs_the_red_run(tmp_path):
    tree = gate_tree(tmp_path)
    rc, out = run(ATTACKS["ASK-7679"] + "\n" + block(test="test-other.sh"), tree, tmp_path, issue="ASK-7679")
    assert rc == 1 and "stayed green" in out, out


@pytest.mark.parametrize("code,body", [
    ("q-system/lessons/a-turn-ends-only-on-a-pending-trigger.md", "start the async thing first, then write the status\n"),
    ("q-system/.q-system/scripts/lessons-inject.py", "RANKED = 'start the async thing first'\n"),
])
def test_a_catch_all_delivery_test_cannot_hold_a_lesson(tmp_path, code, body):
    # test_memory_lessons_held.py goes red on any lesson's text or on the
    # injector: four tickets closed on it. Its break is delivery, not code.
    holder = "q-system/.q-system/scripts/test-memory-lessons-held.sh"
    tree = make_tree(tmp_path / "tree", {code: body, holder: f"grep -q 'start the async' {code} || exit 1\n"})
    rc, out = run(block(holder, code, body.strip(), "write the status whenever"), tree, tmp_path, issue="ASK-7634")
    assert rc == 1 and "lesson text or its injector" in out, out


# --- the block itself ------------------------------------------------------------

def test_a_key_named_twice_is_refused(tmp_path):
    tree = gate_tree(tmp_path)
    rc, out = run(block() + "held-by: test-other.sh\n", tree, tmp_path)
    assert rc == 1 and "held-by more than once" in out, out


def test_a_bare_or_indirect_test_name_is_not_resolved(tmp_path):
    # The first version resolved an ambiguous bare name to its first hit.
    tree = gate_tree(tmp_path, {"sub/test-twin.sh": HOLDER, "other/test-twin.sh": OTHER})
    for name in ("test-twin.sh", "sub/../test-gate.sh", "./test-gate.sh"):
        rc, out = run(block(test=name), tree, tmp_path)
        assert rc == 1 and "is not a test file git tracks" in out, (name, out)


def test_an_untracked_or_ignored_test_is_not_a_holder(tmp_path):
    # PR #1414 round 1: a run writes its own green test under an ignored path.
    tree = gate_tree(tmp_path, {".gitignore": "scratch/\n"})
    (tree / "scratch").mkdir()
    (tree / "scratch" / "test-gate.sh").write_text(HOLDER)
    rc, out = run(block(test="scratch/test-gate.sh"), tree, tmp_path)
    assert rc == 1 and "is not a test file git tracks" in out, out


def test_a_holder_that_is_not_a_test_file_is_refused(tmp_path):
    tree = gate_tree(tmp_path, {"check.sh": HOLDER})
    rc, out = run(block(test="check.sh"), tree, tmp_path)
    assert rc == 1 and "is not a test file git tracks" in out, out


def test_an_untracked_break_file_is_refused(tmp_path):
    tree = gate_tree(tmp_path)
    (tree / "new.sh").write_text(GATE)
    rc, out = run(block(code="new.sh"), tree, tmp_path)
    assert rc == 1 and "break-file 'new.sh' is not a file git tracks" in out, out


@pytest.mark.parametrize("code", ["test-gate.sh", "test-other.sh"])
def test_breaking_a_test_file_proves_nothing(tmp_path, code):
    tree = gate_tree(tmp_path)
    rc, out = run(block(code=code, line='echo "5 passed"; exit 0', with_="exit 1"), tree, tmp_path)
    assert rc == 1 and f"break-file {code} is a test" in out, out


def test_a_break_file_with_uncommitted_changes_is_refused(tmp_path):
    tree = gate_tree(tmp_path)
    (tree / "gate.sh").write_text(GATE + "# local edit\n")
    rc, out = run(block(), tree, tmp_path)
    assert rc == 1 and "already has uncommitted changes" in out, out


@pytest.mark.parametrize("line,why", [
    ("if [ 1 ]; then :; fi", "matches 0 lines"),
    ("", "break-line is empty"),
])
def test_a_break_line_that_names_no_line_is_refused(tmp_path, line, why):
    tree = gate_tree(tmp_path)
    rc, out = run(block(line=line), tree, tmp_path)
    assert rc == 1 and why in out, out


def test_a_break_line_found_twice_is_refused(tmp_path):
    tree = gate_tree(tmp_path, {"gate.sh": GATE + FLOOR + "\n"})
    rc, out = run(block(), tree, tmp_path)
    assert rc == 1 and "matches 2 lines" in out, out


def test_a_break_that_changes_nothing_is_refused(tmp_path):
    tree = gate_tree(tmp_path)
    rc, out = run(block(with_="  " + FLOOR), tree, tmp_path)
    assert rc == 1 and "the same line as break-line" in out, out


# --- every abnormal run refuses ----------------------------------------------------

def test_a_holder_red_before_the_break_is_refused(tmp_path):
    tree = gate_tree(tmp_path, {"test-gate.sh": "echo 'FAIL'; exit 1\n"})
    rc, out = run(block(), tree, tmp_path)
    assert rc == 1 and "exited 1 before any break" in out, out


@pytest.mark.parametrize("holder,phase", [
    ("sleep 30\n", "green"),
    ('bash gate.sh 1 >/dev/null && sleep 30; exit 0\n', "broken"),
])
def test_a_timeout_is_refused_never_read_as_an_exit(tmp_path, holder, phase):
    tree = gate_tree(tmp_path, {"test-gate.sh": holder})
    rc, out = run(block(), tree, tmp_path, env={"KIPI_LESSON_HELD_TIMEOUT": "3"})
    assert rc == 1 and f"timed out after 3s on the {phase} run" in out, out
    assert clean(tree)


@pytest.mark.parametrize("phase", ["green", "broken"])
def test_a_test_that_did_not_start_is_refused(tmp_path, monkeypatch, phase):
    mod = load()
    tree = gate_tree(tmp_path)
    real = mod.subprocess.run
    calls = []

    def fake(cmd, *a, **k):
        if cmd[:2] == ["bash", "test-gate.sh"]:
            calls.append(1)
            if phase == "green" or len(calls) == 2:
                raise OSError("no such interpreter")
        return real(cmd, *a, **k)

    monkeypatch.setattr(mod.subprocess, "run", fake)
    rc, out = mod.check("ASK-7663", picked("ASK-7663", T7663), tree, block())
    assert rc == 1 and f"did not start on the {phase} run" in out, out
    assert clean(tree)


@pytest.mark.parametrize("code,body,line,with_", [
    ("rules.py", RULES, "hits = find(text)", "hits = find(text"),
    ("gate.sh", GATE, FLOOR, 'if [ "$floor_rc" -eq 1 ]; then echo refuse; exit 9;'),
])
def test_a_break_that_does_not_parse_is_refused(tmp_path, code, body, line, with_):
    tree = make_tree(tmp_path / "tree", {code: body, "test-gate.sh": f"grep -q 'hits = find(text)$' {code} && exit 0\n"
                                         f"grep -q 'exit 9; fi' {code} || exit 1\n"})
    rc, out = run(block(code=code, line=line, with_=with_), tree, tmp_path)
    assert rc == 1 and "unparseable" in out, out
    assert (tree / code).read_text() == body and clean(tree)


def test_a_file_the_test_leaves_changed_is_refused(tmp_path):
    # The broken run chmods the file: bytes come back, git still sees a change.
    tree = gate_tree(tmp_path, {"test-gate.sh": "chmod +x gate.sh\n" + HOLDER})
    rc, out = run(block(), tree, tmp_path)
    assert rc == 1 and "did not come back byte-identical" in out, out


def test_a_restore_that_did_not_land_is_refused(tmp_path, monkeypatch):
    mod = load()
    tree = gate_tree(tmp_path)
    real = Path.write_bytes
    seen = []

    def short(self, data):
        seen.append(1)
        return real(self, data[:-1] if len(seen) == 2 else data)  # the restore write loses a byte

    monkeypatch.setattr(mod.Path, "write_bytes", short)
    real_git = mod.git
    # git is told nothing changed, so only the byte compare can see the loss.
    monkeypatch.setattr(mod, "git", lambda tree, *a: "" if a[0] == "status" else real_git(tree, *a))
    rc, out = mod.check("ASK-7663", picked("ASK-7663", T7663), tree, block())
    monkeypatch.undo()
    assert rc == 1 and "did not come back byte-identical" in out, out


def test_a_git_failure_is_refused(tmp_path):
    tree = tmp_path / "not-a-repo"
    tree.mkdir()
    rc, out = run(block(), tree, tmp_path)
    assert rc == 1 and "git ls-files failed" in out, out


def test_git_that_does_not_start_is_refused(tmp_path, monkeypatch):
    mod = load()
    tree = gate_tree(tmp_path)
    real = mod.subprocess.run

    def fake(cmd, *a, **k):
        if cmd[0] == "git":
            raise OSError("git not on PATH")
        return real(cmd, *a, **k)

    monkeypatch.setattr(mod.subprocess, "run", fake)
    rc, out = mod.check("ASK-7663", picked("ASK-7663", T7663), tree, block())
    assert rc == 1 and "git ls-files did not run: git not on PATH" in out, out


def test_a_lesson_key_outside_the_title_is_not_a_lesson_ticket(tmp_path):
    # A plain ticket whose body cites a lesson keeps today's exit.
    body = json.dumps({"ready": [{"id": "ASK-7759", "text": f"{T7759}\n\nSee [learned-lesson:cd2587ff]."}]})
    rc, out = run("prose only", tmp_path, tmp_path, issue="ASK-7759", stdin=body)
    assert (rc, out) == (0, "")


def test_a_crash_refuses(tmp_path):
    p = subprocess.run([sys.executable, str(SCRIPT), "--issue", "ASK-7663", "--tree", str(tmp_path),
                        "--evidence-file", str(tmp_path / "missing.txt")], input=picked("ASK-7663", T7663),
                       capture_output=True, text=True, timeout=60)
    assert p.returncode == 1 and "the held check crashed: FileNotFoundError" in p.stdout, p.stdout


# --- what keeps today's exit ---------------------------------------------------------

def test_a_non_lesson_ticket_keeps_todays_exit(tmp_path):
    rc, out = run("prose only", tmp_path, tmp_path, issue="ASK-7759", title=T7759)
    assert (rc, out) == (0, "")


def test_a_rework_row_with_no_text_keeps_todays_exit(tmp_path):
    rc, out = run("prose only", tmp_path, tmp_path,
                  stdin=json.dumps({"ready": [{"id": "ASK-7663", "ready": True}]}))
    assert (rc, out) == (0, "")


def test_the_dor_wont_fix_exit_still_closes_a_lesson(tmp_path):
    rc, out = run(E7645, tmp_path, tmp_path, issue="ASK-7645", title=T7645)
    assert (rc, out) == (0, "")


def test_wont_fix_later_in_prose_is_not_the_exit(tmp_path):
    rc, out = run("Already covered by the lesson file; arguably won't-fix: maybe.", tmp_path, tmp_path,
                  issue="ASK-7645", title=T7645)
    assert rc == 1, out

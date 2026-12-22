"""lesson_held_check.py: a learned-lesson ticket closes as held only on a test
the worker re-runs (ASK-7734).

Fixtures are real: the ticket titles are copied from Linear, and the evidence
strings are the ones posted on those tickets in PR #1406's by-hand batch
(ASK-7663 held by test-worker-state-round-trip.sh with a STARTED_STALE_HOURS
mutant; ASK-7644 closed on "PASS 0 failed" with no negative named). The tree
is this checkout, so the accept case runs the real test it names.
"""
import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
SCRIPT = REPO / ".q-system" / "scripts" / "lesson_held_check.py"
TREE = REPO.parent

T7663 = "Lesson: Auto release queue tickets that sat stuck in started status with no real activity [learned-lesson:cd2587ff]"
E7663 = ("linear-sync.py started_hold_reason handles the 24h started window, the 6h quiet window, no claim, "
         "no marker and no PR, then requeues. test-worker-state-round-trip.sh (with a STARTED_STALE_HOURS "
         "mutant) ran PASS.")
T7644 = ("Lesson: Give cleanup or cap jobs a lane marker so they skip tickets someone is actively wor... "
         "[learned-lesson:fff25d2f]")
E7644 = "cap-ladder.py:1141-1149 reads the lane_marker. test_cap_ladder.py case_lane_marker ran: PASS 0 failed."
T7734 = ("Lesson: Batching a large ticket into about 4 big PRs instead of many small ones cut its rev... "
         "[learned-lesson:7495409e]")
T7645 = ("Lesson: Count runs already in flight before letting a shared budget admit another one "
         "[learned-lesson:13021fcb]")
# The first lines of the real ASK-7645 closeout, 2026-12-22 03:36 UTC.
E7645 = ("won't-fix: no check can hold this admission pattern without breaking RULE-2026-11-13-A, "
         "so the DoR's won't-fix exit applies.\n\nThis is outcome (c): no repo change is the right answer.")
T7759 = "Restack resolves a union-ledger conflict; pr-owner counts a conflict as not done (ASK-7759)"


def picked(issue, title):
    return json.dumps({"ready": [{"id": issue, "text": f"{title}\n\n## Definition of Ready\n* Outcome: x"}]})


def run(issue, title, evidence, tree=TREE, tmp=None, stdin=None):
    ev = tmp / "evidence.txt"
    ev.write_text(evidence)
    p = subprocess.run([sys.executable, str(SCRIPT), "--issue", issue, "--tree", str(tree),
                        "--evidence-file", str(ev)], input=stdin if stdin is not None else picked(issue, title),
                       capture_output=True, text=True, timeout=400)
    return p.returncode, p.stdout.strip()


def test_held_lesson_closes_on_the_test_the_worker_reran(tmp_path):
    rc, out = run("ASK-7663", T7663, E7663, tmp=tmp_path)
    assert rc == 0, out
    assert "bash q-system/.q-system/scripts/test/test-worker-state-round-trip.sh` exit 0" in out
    assert "STARTED_STALE_HOURS" in out


def test_prose_only_evidence_never_closes_a_lesson(tmp_path):
    rc, out = run("ASK-7734", T7734, "The lesson file q-system/lessons/x.md already covers this; nothing to build.",
                  tmp=tmp_path)
    assert rc == 1 and "names none" in out, out


def test_a_named_test_with_no_negative_case_is_refused(tmp_path):
    rc, out = run("ASK-7644", T7644, E7644, tmp=tmp_path)
    assert rc == 1 and "no negative case or mutant" in out, out
    assert "test_cap_ladder.py" in out  # the bare name resolved to the tracked file


def test_a_red_test_is_refused(tmp_path):
    tree = tmp_path / "tree"
    tree.mkdir()
    subprocess.run(["git", "init", "-q", str(tree)], check=True)
    (tree / "test-worker-state-round-trip.sh").write_text("echo 'FAIL STARTED_STALE_HOURS'; exit 1\n")
    subprocess.run(["git", "-C", str(tree), "add", "-A"], check=True)
    rc, out = run("ASK-7663", T7663, E7663, tree=tree, tmp=tmp_path)
    assert rc == 1 and "exited 1" in out, out


def test_a_non_lesson_ticket_keeps_todays_exit(tmp_path):
    rc, out = run("ASK-7759", T7759, "prose only", tmp=tmp_path)
    assert (rc, out) == (0, "")


def test_a_rework_row_with_no_text_keeps_todays_exit(tmp_path):
    rc, out = run("ASK-7663", T7663, "prose only", tmp=tmp_path,
                  stdin=json.dumps({"ready": [{"id": "ASK-7663", "ready": True}]}))
    assert (rc, out) == (0, "")


def test_the_dor_wont_fix_exit_still_closes_a_lesson(tmp_path):
    rc, out = run("ASK-7645", T7645, E7645, tmp=tmp_path)
    assert (rc, out) == (0, "")


def test_wont_fix_later_in_prose_is_not_the_exit(tmp_path):
    rc, out = run("ASK-7645", T7645, "Already covered by the lesson file; arguably won't-fix: maybe.", tmp=tmp_path)
    assert rc == 1, out


def test_an_untracked_or_ignored_test_is_not_a_holder(tmp_path):
    # PR #1414 round 1: a run writes its own green test under an ignored path.
    tree = tmp_path / "tree"
    (tree / "scratch").mkdir(parents=True)
    subprocess.run(["git", "init", "-q", str(tree)], check=True)
    (tree / ".gitignore").write_text("scratch/\n")
    subprocess.run(["git", "-C", str(tree), "add", ".gitignore"], check=True)
    (tree / "scratch" / "test-worker-state-round-trip.sh").write_text("echo ok; exit 0\n")
    ev = E7663.replace("test-worker-state-round-trip.sh", "scratch/test-worker-state-round-trip.sh")
    rc, out = run("ASK-7663", T7663, ev, tree=tree, tmp=tmp_path)
    assert rc == 1 and "names none" in out, out

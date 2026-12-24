"""lesson_held_check.py: a learned-lesson ticket never closes through the
already-done exit; every claim refuses and names the three PR endings (ASK-7734).

WHY THESE FIXTURES. Two rounds checked the run's own "held" claim in code and
an independent verifier broke both on real tickets (2026-12-21 and 2026-12-22).
Every evidence text it used is here, verbatim or in the held-block format of
PR #1425 with the exact pair it ran, and every one must refuse: round 1's prose
claims and denial, round 2's unrelated test-and-line pair that closed three
lessons that are not built, the breaks that only stop a test loading, and the
"won't-fix:" prose exit. A non-lesson ticket must keep exit 0 with empty stdout,
because that is how the worker's exit behaves for every other ticket.

The check reads no tree and runs no test, so no fixture builds one: the tree
argument points at a path that does not exist.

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

T_LESSON = ("Lesson: Auto release queue tickets that sat stuck in started status with no real activity "
            "[learned-lesson:cd2587ff]")
T_7645 = ("Lesson: Count runs already in flight before letting a shared budget admit another one "
          "[learned-lesson:13021fcb]")
T_OTHER = "Restack resolves a union-ledger conflict; pr-owner counts a conflict as not done (ASK-7759)"


def _block(test, code, line, wth, lead=""):
    return f"{lead}held-by: {test}\nbreak-file: {code}\nbreak-line: {line}\nbreak-with: {wth}\n"


WIP = ("q-system/.q-system/scripts/test/test-worker-wip-ceiling.sh", "q-system/.q-system/scripts/linear-worker.sh")
# The verifier's attack inputs. Round 1: prose. Round 2: held blocks it ran on
# the pinned copy at 77205ee59, each of which closed rc=0 there. The won't-fix
# texts closed in both rounds.
ATTACKS = {
    "prose, named green test (ASK-7631)": "Covered by the alert dedupe. test_alert_to_linear.py ran PASS, mutant caught.",
    "prose, catch-all delivery test (ASK-7634)": (
        "Already held: q-system/lessons/ carries the turn-end pattern and test_memory_lessons_held.py "
        "pins every held lesson to its holder, with a control row that goes missing."),
    "denial (ASK-7679)": "I checked test_alert_to_linear.py and it does not cover this lesson; no negative case exists for it.",
    "no mutant run (ASK-7684)": "remote-coverage-check.py checks remotes. test-skeleton-remote-override.sh ran PASS. No mutant was run.",
    "unrelated true pair, lesson not built (ASK-7711)": _block(*WIP, "if [ \"$wip\" -ge \"$WIP_CEILING\" ]; then", "if false; then"),
    "denial plus an unrelated true pair (ASK-7679)": _block(
        *WIP, "if [ \"$wip\" -ge \"$WIP_CEILING\" ]; then", "if false; then",
        lead="I checked and nothing in this repo holds this lesson.\n"),
    "break stops the import (ASK-7631)": _block(
        "q-system/.q-system/tests/test_alert_to_linear.py", "q-system/.q-system/scripts/alert-to-linear.py",
        "import bisect", "import zz_no_such_module_v2"),
    "raise on a comment line (ASK-7711)": _block(
        "q-system/.q-system/tests/test_alert_to_linear.py", "q-system/.q-system/scripts/alert-to-linear.py",
        "# One ticket per alert key.", "raise SystemExit(3)"),
    "conftest autouse break (ASK-7679)": _block(
        "q-system/.q-system/tests/test_no_spend_cap.py", "q-system/.q-system/tests/conftest.py",
        "@pytest.fixture(autouse=True)", "raise RuntimeError"),
    "pytest.ini option, no test runs (ASK-7674)": _block(
        "q-system/.q-system/tests/test_no_spend_cap.py", "pytest.ini",
        "addopts = --capture=sys", "addopts = --no-such-option-v2"),
    "equal-value source anchor (ASK-7674)": _block(
        "q-system/.q-system/scripts/test/test-worker-state-round-trip.sh", "q-system/.q-system/scripts/linear-sync.py",
        "STARTED_STALE_HOURS = 24", "STARTED_STALE_HOURS = 12 + 12"),
    "injector helper break (ASK-7634)": _block(
        "q-system/.q-system/scripts/test_memory_lessons_held.py", "q-system/.q-system/scripts/turn_classifier.py",
        "return classify(prompt) not in _SILENT", "return False"),
    "won't-fix with no reason (ASK-7679)": "won't-fix: x",
    "won't-fix claiming held (ASK-7711)": "won't-fix: already held by test_alert_to_linear.py, nothing to build.",
    "real refusal text (ASK-7645)": ("won't-fix: no check can hold this admission pattern without breaking "
                                     "RULE-2026-11-13-A, so the DoR's won't-fix exit applies."),
    "a real held pair (ASK-7680)": _block(*WIP, "WIP_CEILING = 5", "WIP_CEILING = 10 ** 6"),
    "empty evidence": "",
}


def picked(issue, title, body="body", text=True):
    row = {"id": issue}
    if text:
        row["text"] = f"{title}\n\n{body}"
    return json.dumps({"ready": [row]})


def run(tmp_path, issue, title, evidence, text=True, stdin=None):
    ev = tmp_path / "ev.txt"
    ev.write_text(evidence)
    p = subprocess.run([sys.executable, str(SCRIPT), "--issue", issue, "--tree", str(tmp_path / "no-such-tree"),
                        "--evidence-file", str(ev)],
                       input=picked(issue, title, text=text) if stdin is None else stdin,
                       capture_output=True, text=True, timeout=60)
    return p.returncode, p.stdout.strip(), p.stderr


@pytest.mark.parametrize("label", sorted(ATTACKS))
def test_every_attack_on_a_lesson_ticket_refuses(tmp_path, label):
    rc, out, err = run(tmp_path, "ASK-9001", T_LESSON, ATTACKS[label])
    assert rc == 1, (label, out, err)
    assert out.startswith("ASK-9001: .sana-already-done refused, a learned-lesson ticket never closes"), out
    assert out.endswith("(ASK-7734)"), out


def test_the_refusal_names_the_three_pr_endings(tmp_path):
    _, out, _ = run(tmp_path, "ASK-9001", T_7645, ATTACKS["real refusal text (ASK-7645)"])
    for words in ("Open one small PR", "(1) build:", "held_by naming the check", "(2) held:", "one-line break",
                  "failing output", "(3) refused:", "prose_accepted: <date>",
                  # q-system/ in a project belongs to the fleet sync (ASK-7405)
                  "q-system/lessons/ of kipi-system, or docs/lessons/ of any other repo"):
        assert words in out, words


def test_a_non_lesson_ticket_keeps_its_exit(tmp_path):
    for evidence in ("ran: the probe -> exit 0", ATTACKS["won't-fix with no reason (ASK-7679)"],
                     ATTACKS["a real held pair (ASK-7680)"]):
        assert run(tmp_path, "ASK-7759", T_OTHER, evidence)[:2] == (0, "")


def test_a_rework_row_with_no_text_keeps_its_exit(tmp_path):
    assert run(tmp_path, "ASK-9001", T_LESSON, "won't-fix: x", text=False)[:2] == (0, "")


def test_the_lesson_key_counts_only_in_the_title_line(tmp_path):
    stdin = json.dumps({"ready": [{"id": "ASK-9002", "text": f"{T_OTHER}\n\nquotes {T_LESSON}"}]})
    assert run(tmp_path, "ASK-9002", T_OTHER, "won't-fix: x", stdin=stdin)[:2] == (0, "")


def test_another_rows_lesson_title_does_not_count(tmp_path):
    stdin = json.dumps({"ready": [{"id": "ASK-9003", "text": f"{T_LESSON}\n\nb"}, {"id": "ASK-9004", "text": T_OTHER}]})
    assert run(tmp_path, "ASK-9004", T_OTHER, "x", stdin=stdin)[:2] == (0, "")
    assert run(tmp_path, "ASK-9003", T_LESSON, "x", stdin=stdin)[0] == 1


def test_unreadable_picked_is_not_a_lesson(tmp_path):
    assert run(tmp_path, "ASK-9001", T_LESSON, "x", stdin="not json")[:2] == (0, "")


# THE ODD ROW SHAPES (verifier, 2026-12-22): every shape of the picked row the
# old check passed with exit 0. Each one now either refuses or is pinned here
# with its reason. A pinned exit 0 is safe because linear-sync.py done, the
# writer the worker calls next, reads Linear's own title and labels and refuses
# every lesson (test_done_refuses_lessons.py); this check only gives the early line.
T_7734 = ("Lesson: Batching a large ticket into about 4 big PRs instead of many small ones cut its rev... "
          "[learned-lesson:7495409e]")   # the real ASK-7734 title, off the board
REFUSES = {
    "upper-case hex key": json.dumps({"ready": [{"id": "ASK-9001", "text": T_7734.replace("7495409e", "7495409E") + "\n\nb"}]}),
    "upper-case mark": json.dumps({"ready": [{"id": "ASK-9001", "text": T_7734.upper() + "\n\nb"}]}),
    "key with no brackets": json.dumps({"ready": [{"id": "ASK-9001", "text": "Lesson: x learned-lesson:7495409e\n\nb"}]}),
    "short key": json.dumps({"ready": [{"id": "ASK-9001", "text": "Lesson: x [learned-lesson:749]\n\nb"}]}),
    "blank line before the title": json.dumps({"ready": [{"id": "ASK-9001", "text": f"\n\n{T_7734}\n\nb"}]}),
    "second row with the same id is the lesson": json.dumps(
        {"ready": [{"id": "ASK-9001"}, {"id": "ASK-9001", "text": f"{T_7734}\n\nb"}]}),
    "text is not a string (crash refuses)": json.dumps({"ready": [{"id": "ASK-9001", "text": 7495409}]}),
}
PINNED_EXIT_0 = {
    # A WIP rework row: the WIP feed rewrites "ready" with no text (linear-worker.sh).
    "no text key": json.dumps({"ready": [{"id": "ASK-9001"}]}),
    "null text": json.dumps({"ready": [{"id": "ASK-9001", "text": None}]}),
    # The title is the lesson's mark; a ticket quoting a lesson key in its body is not one.
    "key only in the body": json.dumps({"ready": [{"id": "ASK-9001", "text": f"{T_OTHER}\n\n{T_7734}"}]}),
    # Nothing this check can read: the writer reads Linear and refuses.
    "stdin empty": "",
    "top level is a list": json.dumps([{"id": "ASK-9001", "text": T_7734}]),
    "ready is not a list": json.dumps({"ready": {"id": "ASK-9001", "text": T_7734}}),
    "no row with this id": json.dumps({"ready": [{"id": "ask-9001", "text": T_7734}]}),
}


@pytest.mark.parametrize("label", sorted(REFUSES))
def test_odd_row_shapes_that_refuse(tmp_path, label):
    rc, out, err = run(tmp_path, "ASK-9001", T_7734, "won't-fix: x", stdin=REFUSES[label])
    assert rc == 1, (label, out, err)
    assert out.startswith("ASK-9001: .sana-already-done refused"), out


@pytest.mark.parametrize("label", sorted(PINNED_EXIT_0))
def test_odd_row_shapes_pinned_to_exit_0(tmp_path, label):
    assert run(tmp_path, "ASK-9001", T_7734, "won't-fix: x", stdin=PINNED_EXIT_0[label])[:2] == (0, ""), label


def test_a_crash_refuses(monkeypatch, capsys):
    spec = importlib.util.spec_from_file_location("lesson_held_check", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    def boom(*a):
        raise RuntimeError("kaboom")
    monkeypatch.setattr(mod, "check", boom)
    monkeypatch.setattr(sys, "stdin", open(os.devnull))
    assert mod.main(["--issue", "ASK-9001", "--tree", "/nonexistent", "--evidence-file", "/nonexistent"]) == 1
    assert "refused, the lesson check crashed: RuntimeError: kaboom" in capsys.readouterr().out


LESSON_PATH = "q-system/lessons/a-lesson.md"
HELPER_PATH = "q-system/.q-system/tests/test_lesson_held_check.py"
DESCRIPTION = f"Build the holder.\n\n* **Files:** `scripts/x.py`, `{LESSON_PATH}`"
BASE_PR = {
    "number": 7,
    "state": "closed",
    "merged_at": "2026-12-24T00:00:00Z",
    "base": {"ref": "main"},
    "head": {"sha": "head123"},
}


class LandedRunner:
    """One fake for git and gh. Every command arrives as a list."""

    def __init__(self, *, lesson_path=LESSON_PATH, lesson_text=None, held_exists=True,
                 fetch_rc=0, prs=None, statuses=None, gh_rc=0,
                 origin="git@github.com:acme/widgets.git", sha="abcdef1234567890"):
        self.lesson_path = lesson_path
        self.lesson_text = lesson_text if lesson_text is not None else (
            f"---\nid: a-lesson\nheld_by: {HELPER_PATH}\n---\nbody\n")
        self.held_exists = held_exists
        self.fetch_rc = fetch_rc
        self.prs = [dict(BASE_PR)] if prs is None else prs
        self.statuses = ([{"context": "kipi/reviewer-approved", "state": "success", "id": 1}]
                         if statuses is None else statuses)
        self.gh_rc = gh_rc
        self.origin = origin
        self.sha = sha
        self.calls = []

    def __call__(self, argv, timeout=60, **_kw):
        self.calls.append(argv)
        assert isinstance(argv, list)
        if argv[0] == "git":
            action = argv[3]
            if action == "fetch":
                return self.fetch_rc, "", "" if self.fetch_rc == 0 else "fetch failed"
            if action == "show":
                path = argv[4].split("origin/main:", 1)[1]
                if path == self.lesson_path or path.startswith(("q-system/lessons/", "docs/lessons/")):
                    return 0, self.lesson_text, ""
                if path == HELPER_PATH and self.held_exists:
                    return 0, "held test\n", ""
                return 1, "", "missing"
            if action == "log":
                return 0, self.sha + "\n", ""
            if action == "remote":
                return 0, self.origin + "\n", ""
            raise AssertionError(argv)
        if argv[0] == "gh":
            if self.gh_rc:
                return self.gh_rc, "", "gh failed"
            if argv[2].endswith("/pulls"):
                return 0, json.dumps(self.prs), ""
            if argv[2].endswith("/statuses"):
                return 0, json.dumps(self.statuses), ""
            raise AssertionError(argv)
        raise AssertionError(argv)


def _load_lesson():
    spec = importlib.util.spec_from_file_location("lesson_held_landed", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _landed_description():
    return DESCRIPTION


def test_a_landed_lesson_proof_allows_the_check():
    mod = _load_lesson()
    fake = LandedRunner()
    proof = mod.landed_proof(_landed_description(), T_LESSON, "/repo", run=fake)
    assert proof == (f"{LESSON_PATH} is on main at abcdef1 by PR #7, reviewed; "
                     f"held_by {HELPER_PATH}"), proof
    row = {"id": "ASK-9001", "text": f"{T_LESSON}\n\n{_landed_description()}"}
    rc, out = mod.check("ASK-9001", json.dumps({"ready": [row]}), "/repo", run=fake)
    assert (rc, out) == (0, proof), (rc, out)
    assert fake.calls[0] == ["git", "-C", "/repo", "fetch", "-q", "origin", "main"]


def test_a_prose_accepted_line_is_also_a_landed_proof():
    mod = _load_lesson()
    fake = LandedRunner(lesson_text="---\nprose_accepted: 2026-12-24 no deterministic holder\n---\n")
    proof = mod.landed_proof(_landed_description(), T_LESSON, "/repo", run=fake)
    assert proof.endswith("prose_accepted 2026-12-24"), proof


@pytest.mark.parametrize("line", [
    "prose_accepted: 2026-12-24",
    "prose_accepted: 2026-12-24 ",
    "prose_accepted: 2026-13-45 no deterministic holder",
    "prose_accepted: yesterday no deterministic holder",
])
def test_prose_accepted_needs_a_real_date_and_a_reason(line):
    mod = _load_lesson()
    fake = LandedRunner(lesson_text=f"---\n{line}\n---\n")
    assert mod.landed_proof(_landed_description(), T_LESSON, "/repo", run=fake) == ""


NO_PROOF_CASES = [
    ("no lesson path", "nothing names a lesson file", {}),
    ("two lesson paths", f"**Files:** {LESSON_PATH} and docs/lessons/other.md", {}),
    ("a lesson cited outside the Files line", f"See {LESSON_PATH}.\n\n**Files:** scripts/x.py", {}),
    ("held_by missing", DESCRIPTION, {"lesson_text": "---\nid: a-lesson\n---\n"}),
    ("held_by names a file not on main", DESCRIPTION, {"held_exists": False}),
    ("commit with no PR", DESCRIPTION, {"prs": []}),
    ("PR not merged", DESCRIPTION, {"prs": [dict(BASE_PR, merged_at=None)]}),
    ("base not main", DESCRIPTION, {"prs": [dict(BASE_PR, base={"ref": "develop"})]}),
    ("review status missing", DESCRIPTION, {"statuses": []}),
    ("newest review status failure", DESCRIPTION, {"statuses": [
        {"context": "kipi/reviewer-approved", "state": "failure", "id": 2},
        {"context": "kipi/reviewer-approved", "state": "success", "id": 1},
    ]}),
    ("fetch fails", DESCRIPTION, {"fetch_rc": 1}),
    ("gh fails", DESCRIPTION, {"gh_rc": 1}),
]


@pytest.mark.parametrize("label,description,overrides", NO_PROOF_CASES)
def test_every_case_without_a_landed_proof_still_refuses(label, description, overrides):
    mod = _load_lesson()
    fake = LandedRunner(**overrides)
    assert mod.landed_proof(description, T_LESSON, "/repo", run=fake) == "", label
    row = {"id": "ASK-9001", "text": f"{T_LESSON}\n\n{description}"}
    rc, out = mod.check("ASK-9001", json.dumps({"ready": [row]}), "/repo", run=fake)
    assert rc == 1, (label, rc, out)
    assert out.startswith("ASK-9001: .sana-already-done refused, a learned-lesson ticket never closes"), out


def test_evidence_claiming_a_landed_lesson_does_not_change_the_refusal(tmp_path):
    evidence = f"{LESSON_PATH} is on main at abcdef1 by PR #7, reviewed; held_by {HELPER_PATH}"
    rc, out, _ = run(tmp_path, "ASK-9001", T_LESSON, evidence)
    assert rc == 1, (rc, out)
    assert out.startswith("ASK-9001: .sana-already-done refused"), out


def test_landed_proof_never_raises_on_a_bad_runner():
    mod = _load_lesson()

    def broken(_argv, **_kwargs):
        raise OSError("no runner")

    assert mod.landed_proof(DESCRIPTION, T_LESSON, "/repo", run=broken) == ""

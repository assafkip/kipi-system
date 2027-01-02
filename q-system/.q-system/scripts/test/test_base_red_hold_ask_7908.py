"""A commit refused by a pytest test that is red on clean main is held, not charged (ASK-7908).

Drives the real converge.sh with a fake worker and a fake gh, the way
linear-worker.sh leaves a refused build: the refusal output in
$STATE_DIR/refusals/<issue>.out, the edits on a parentless commit under
refs/kipi/refused/<issue>/ (ASK-7872), and the attempt already bumped.
Everything runs in tmp_path; no live worker, GitHub, Linear or Slack.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[4]
SCRIPTS = ROOT / "q-system/.q-system/scripts"
CONV = SCRIPTS / "converge.sh"
LEDGER = SCRIPTS / "attempts-ledger.py"
STEP0 = SCRIPTS / "ticket_step0.py"
LIB = SCRIPTS / "no-pr-reason-lib.sh"

RED = "def test_red():\n    assert False\n"
GREEN = "def test_green():\n    pass\n"


def put(root: Path, files: dict) -> None:
    for rel, text in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)


def git(cwd: Path, *args: str) -> str:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    return subprocess.run(
        ["git", "-C", str(cwd), "-c", "user.name=t", "-c", "user.email=t@t", *args],
        check=True, capture_output=True, text=True, env=env,
    ).stdout.strip()


def ledger_run(path: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(LEDGER), str(path), *args],
                          capture_output=True, text=True)


def count(path: Path, issue: str) -> int:
    try:
        return json.loads(path.read_text()).get(issue, {}).get("count", 0)
    except (OSError, ValueError):
        return 0


def base_red_module():
    sys.path.insert(0, str(SCRIPTS))
    import base_red
    return base_red


class Rig:
    def __init__(self, tmp: Path):
        self.tmp = tmp
        self.state = tmp / "state"
        self.state.mkdir()
        self.attempts = self.state / "linear-worker-attempts.json"
        self.base_red = self.state / "base-red.json"
        self.pages = tmp / "pages"
        self.pages.write_text("")
        self.pr = tmp / "pr"
        self.pr.write_text("")
        self.sha = tmp / "sha"
        self.sha.write_text("")

        self.seed = tmp / "seed"
        self.seed.mkdir()
        put(self.seed, {"tests/test_red.py": RED, "tests/test_green.py": GREEN})
        git(self.seed, "init", "-q", "-b", "main")
        git(self.seed, "add", "-A")
        git(self.seed, "commit", "-qm", "seed")
        self.repo = tmp / "repo"
        subprocess.run(["git", "clone", "-q", str(self.seed), str(self.repo)],
                       check=True, capture_output=True, text=True)

        self.bin = tmp / "bin"
        self.bin.mkdir()
        self._executable("gh", """#!/usr/bin/env bash
case "${1:-} ${2:-}" in
  "pr list") cat "$FAKE_PR_FILE" 2>/dev/null ;;
  "pr view") cat "$FAKE_SHA_FILE" 2>/dev/null ;;
esac
exit 0
""")
        self._executable("pagesink", '#!/usr/bin/env bash\nprintf \'%s\\n\' "$*" >> "$FAKE_PAGES"\n')
        self._executable("worker", """#!/usr/bin/env bash
STATE_DIR="$KIPI_STATE_DIR"; ISSUE="$ISSUE_UNDER_TEST"
# A later dispatch of a ticket step 0 holds: the worker skips before it edits,
# bumps or writes this round's refusal (ASK-7908). The hold itself is asserted
# through ticket_step0.py by the test.
case "${BR_SKIP:-0}" in
  1) exit 0 ;;
  bump) python3 "$REAL_LEDGER" "$KIPI_STATE_DIR/linear-worker-attempts.json" bump-attempt "$ISSUE" "worker bumped despite hold"; exit 0 ;;
esac
. "$REAL_LIB"
git -C "$BR_REPO" branch -f "sana/$(printf '%s' "$ISSUE" | tr 'A-Z' 'a-z')" main >/dev/null 2>&1
case "${BR_EDIT:-other}" in
  test) printf '\n# build edit\n' >> "$BR_REPO/tests/test_red.py" ;;
  *) echo x > "$BR_REPO/built.py" ;;
esac
git -C "$BR_REPO" add -A
BASE="$(git -C "$BR_REPO" rev-parse HEAD)"
SNAP="$(git -C "$BR_REPO" write-tree)"
SNAP="$(git -C "$BR_REPO" -c user.name=t -c user.email=t@t commit-tree "$SNAP" -m "$ISSUE: edits of a refused commit, built on $BASE")"
git -C "$BR_REPO" update-ref "refs/kipi/refused/$ISSUE/20261224T190000Z" "$SNAP"
git -C "$BR_REPO" read-tree --reset -u HEAD
WHY="$(commit_refused_why "$(cat "$BR_REFUSAL_FILE")")"
python3 "$REAL_LEDGER" "$KIPI_STATE_DIR/linear-worker-attempts.json" bump-attempt "$ISSUE" "$WHY"
""")

    def _executable(self, name: str, text: str) -> None:
        p = self.bin / name
        p.write_text(text)
        p.chmod(0o755)

    def move_main(self, files: dict) -> None:
        put(self.seed, files)
        git(self.seed, "add", "-A")
        git(self.seed, "commit", "-qm", "main moves")
        git(self.repo, "fetch", "-q", "origin")

    def run(self, issue: str, test: str = "test_red", edit: str = "other",
            extra_refusal: str = "", failed: list | None = None,
            refusal_text: str | None = None, skip: bool | str = False) -> subprocess.CompletedProcess:
        if refusal_text is None:
            names = failed or [test]
            refusal = "\n".join(f"FAILED tests/{name}.py::{name}" for name in names)
            refusal += "\n🥊 pytest: Tests red. (1.17 seconds)"
            if extra_refusal:
                refusal += "\n" + extra_refusal
        else:
            refusal = refusal_text
        refusal_file = self.tmp / f"refusal-{issue}.txt"
        refusal_file.write_text(refusal)
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        env.update({
            "PATH": f"{self.bin}:{env['PATH']}",
            "KIPI_STATE_DIR": str(self.state),
            "KIPI_BASE_RED_LEDGER": str(self.base_red),
            "KIPI_CONVERGE_WORKER": str(self.bin / "worker"),
            "KIPI_NOTIFY": str(self.bin / "pagesink"),
            "KIPI_TARGET_REPO": str(self.repo),
            "KIPI_VERIFY_PYTHON": sys.executable,
            "ISSUE_UNDER_TEST": issue,
            "BR_REPO": str(self.repo),
            "BR_TEST": test,
            "BR_EDIT": edit,
            "BR_REFUSAL_FILE": str(refusal_file),
            "BR_SKIP": "1" if skip is True else (str(skip) if skip else "0"),
            "REAL_LIB": str(LIB),
            "REAL_LEDGER": str(LEDGER),
            "FAKE_PR_FILE": str(self.pr),
            "FAKE_SHA_FILE": str(self.sha),
            "FAKE_PAGES": str(self.pages),
        })
        return subprocess.run(["bash", str(CONV), "--issue", issue, "--max-rounds", "1"],
                              capture_output=True, text=True, env=env, timeout=180)

    def held(self, issue: str) -> bool:
        try:
            return issue in json.loads(self.base_red.read_text()).get("held", {})
        except (OSError, ValueError):
            return False

    def step0(self, issue: str) -> subprocess.CompletedProcess:
        env = dict(os.environ, KIPI_STATE_DIR=str(self.state),
                   KIPI_BASE_RED_LEDGER=str(self.base_red))
        return subprocess.run([sys.executable, str(STEP0), "--issue", issue],
                              input="Fix the weather reply", capture_output=True,
                              text=True, env=env, timeout=120)


@pytest.fixture
def rig(tmp_path: Path) -> Rig:
    return Rig(tmp_path)


def test_red_on_clean_main_is_held_and_refunded(rig: Rig) -> None:
    issue = "ASK-T8141"
    p = rig.run(issue)
    assert p.returncode == 7, p.stdout + p.stderr
    assert "Reason [base-red]" in p.stdout, p.stdout
    assert count(rig.attempts, issue) == 0
    assert rig.held(issue)
    assert len(rig.pages.read_text().splitlines()) == 1
    assert (rig.state / "refusals" / f"{issue}.out").is_file()

    # The real producer shape (ASK-7872): a parentless commit on a ref, no stash.
    ref = git(rig.repo, "for-each-ref", "--format=%(refname)", f"refs/kipi/refused/{issue}/")
    assert ref == f"refs/kipi/refused/{issue}/20261224T190000Z", ref
    assert git(rig.repo, "stash", "list") == ""
    changed, kept = base_red_module().changed_files(rig.repo, issue)
    assert changed == {"built.py"}, changed
    assert kept == ref

    step = rig.step0(issue)
    assert step.returncode == 4, step.stdout + step.stderr
    assert json.loads(step.stdout)["decision"] == "hold"


def test_a_later_dispatch_of_a_held_ticket_is_not_charged_or_paged(rig: Rig) -> None:
    issue = "ASK-T8151"
    first = rig.run(issue)
    assert "Reason [base-red]" in first.stdout, first.stdout
    assert count(rig.attempts, issue) == 0
    assert len(rig.pages.read_text().splitlines()) == 1

    # The next dispatch: step 0 skips the worker (no edit, bump or refusal file),
    # so converge has to read the hold itself, not this round's refusal.
    step = rig.step0(issue)
    assert step.returncode == 4, step.stdout + step.stderr
    for _ in range(3):
        again = rig.run(issue, skip=True)
        assert again.returncode == 7, again.stdout + again.stderr
        assert "Reason [base-red]" in again.stdout, again.stdout
        assert count(rig.attempts, issue) == 0
        assert len(rig.pages.read_text().splitlines()) == 1


def test_a_held_worker_that_still_bumped_is_refunded(rig: Rig) -> None:
    issue = "ASK-T8153"
    first = rig.run(issue)
    assert "Reason [base-red]" in first.stdout, first.stdout
    assert count(rig.attempts, issue) == 0
    # A worker that bumped before the hold was visible still leaves no charge.
    again = rig.run(issue, skip="bump")
    assert again.returncode == 7, again.stdout + again.stderr
    assert "Reason [base-red]" in again.stdout, again.stdout
    assert count(rig.attempts, issue) == 0
    assert len(rig.pages.read_text().splitlines()) == 1


def test_refusal_message_names_the_full_refused_ref(rig: Rig) -> None:
    issue = "ASK-T8150"
    p = rig.run(issue)
    assert "Reason [base-red]" in p.stdout, p.stdout
    ref = git(rig.repo, "for-each-ref", "--format=%(refname)", f"refs/kipi/refused/{issue}/")
    assert ref, p.stdout
    assert f"its build is kept at {ref}" in p.stdout, p.stdout


def test_green_on_clean_main_keeps_the_charge(rig: Rig) -> None:
    issue = "ASK-T8142"
    p = rig.run(issue, test="test_green")
    assert p.returncode == 7, p.stdout + p.stderr
    assert "Reason [commit-refused]" in p.stdout, p.stdout
    assert count(rig.attempts, issue) == 1
    assert not rig.held(issue)


def test_a_build_editing_the_red_test_keeps_the_charge(rig: Rig) -> None:
    issue = "ASK-T8143"
    p = rig.run(issue, edit="test")
    assert p.returncode == 7, p.stdout + p.stderr
    assert "Reason [commit-refused]" in p.stdout, p.stdout
    assert count(rig.attempts, issue) == 1


def test_a_non_pytest_refusal_is_never_replayed(rig: Rig) -> None:
    issue = "ASK-T8144"
    p = rig.run(issue, extra_refusal="🥊 gitleaks: a secret (0.1 seconds)")
    assert p.returncode == 7, p.stdout + p.stderr
    assert "Reason [commit-refused]" in p.stdout, p.stdout
    assert count(rig.attempts, issue) == 1


def test_a_colon_free_non_pytest_check_is_not_replayed(rig: Rig) -> None:
    mod = base_red_module()
    suite = ("  pytest:tests                 FAILED\n"
             "      FAILED tests/test_red.py::test_red - assert False\n")
    check = "  mcp-denylist-namespaces     FAILED\n"
    # The failed check's own line is enough, even without a summary.
    assert mod.parse_refusal(suite + check + "🥊 verify: refused (1.00 seconds)\n") is None
    # So is the verify.sh summary when the check's own line is absent.
    summary = ("🥊 verify: refused (1.00 seconds)\n"
               "verify.sh FAILED (2/3): mcp-denylist-namespaces pytest:tests (1 selected)\n")
    assert mod.parse_refusal(suite + summary) is None

    issue = "ASK-T8152"
    text = suite + check + summary
    p = rig.run(issue, refusal_text=text)
    assert p.returncode == 7, p.stdout + p.stderr
    assert "Reason [commit-refused]" in p.stdout, p.stdout
    assert count(rig.attempts, issue) == 1
    assert not rig.held(issue)


def test_a_collection_error_in_another_suite_keeps_the_charge(rig: Rig) -> None:
    issue = "ASK-T8154"
    text = ("  pytest:tests                 FAILED\n"
            "      FAILED test_red.py::test_red - assert False\n"
            "  pytest:q-system/.q-system/tests (mac_only only) FAILED\n"
            "      ERROR q-system/.q-system/tests/test_broken.py - ImportError: boom\n"
            "      ---- tail of the run ----\n"
            "      E   ImportError: boom\n"
            "🥊 verify: refused (1.00 seconds)\n"
            "verify.sh FAILED (2/3): pytest:tests pytest:q-system/.q-system/tests (mac_only only)\n")
    p = rig.run(issue, refusal_text=text)
    assert p.returncode == 7, p.stdout + p.stderr
    assert "Reason [commit-refused]" in p.stdout, p.stdout
    assert count(rig.attempts, issue) == 1
    assert not rig.held(issue)


def test_a_collection_error_in_the_same_root_run_keeps_the_charge(rig: Rig) -> None:
    issue = "ASK-T8155"
    text = ("FAILED tests/test_red.py::test_red - assert False\n"
            "ERROR tests/test_broken.py - ImportError: boom\n"
            "🥊 pytest: Tests red. (1.17 seconds)\n")
    p = rig.run(issue, refusal_text=text)
    assert p.returncode == 7, p.stdout + p.stderr
    assert "Reason [commit-refused]" in p.stdout, p.stdout
    assert count(rig.attempts, issue) == 1
    assert not rig.held(issue)


def test_a_failed_suite_with_no_replayable_failure_is_not_base_red() -> None:
    mod = base_red_module()
    text = ("  pytest:tests                 FAILED\n"
            "      FAILED tests/test_red.py::test_red - assert False\n"
            "  pytest:q-system/.q-system/tests (mac_only only) FAILED\n"
            "      no tests ran\n"
            "🥊 verify: refused (1.00 seconds)\n"
            "verify.sh FAILED (2/3): pytest:tests pytest:q-system/.q-system/tests (mac_only only)\n")
    assert mod.parse_refusal(text) is None


def test_padded_suite_labels_and_selected_counts_are_read() -> None:
    mod = base_red_module()
    for suite_line in (
        "  pytest:tests                 FAILED",
        "  pytest:tests (1 selected)        FAILED",
    ):
        text = (f"{suite_line}\n"
                "FAILED tests/test_red.py::test_red - assert False\n"
                "🥊 verify: refused (1.00 seconds)\n"
                "verify.sh FAILED (1/1): pytest:tests (1 selected)\n")
        groups = mod.parse_refusal(text)
        assert groups and groups[0]["failed"] == ["tests/test_red.py::test_red"], (suite_line, groups)
        assert groups[0]["suite"] == "tests", groups


def test_mac_only_suite_label_is_held_and_refunded(rig: Rig) -> None:
    rig.move_main({"q-system/.q-system/tests/test_mac_base_red.py": RED})
    issue = "ASK-T8149"
    text = ("  pytest:q-system/.q-system/tests (mac_only only) FAILED\n"
            "      FAILED test_mac_base_red.py::test_red - assert False\n"
            "🥊 verify: refused (1.00 seconds)\n"
            "verify.sh FAILED (1/1): pytest:q-system/.q-system/tests (mac_only only)\n")
    p = rig.run(issue, refusal_text=text)
    assert p.returncode == 7, p.stdout + p.stderr
    assert "Reason [base-red]" in p.stdout, p.stdout
    assert count(rig.attempts, issue) == 0
    assert rig.held(issue)


def test_file_valued_suite_replays_from_repo_root(rig: Rig, monkeypatch) -> None:
    rig.move_main({"test_fleet_unblock.py": RED})
    monkeypatch.setenv("KIPI_BASE_RED_LEDGER", str(rig.base_red))
    monkeypatch.setenv("KIPI_VERIFY_PYTHON", sys.executable)
    mod = base_red_module()
    text = ("  pytest:test_fleet_unblock.py FAILED\n"
            "FAILED test_fleet_unblock.py::test_red - assert False\n"
            "🥊 verify: refused (1.00 seconds)\n"
            "verify.sh FAILED (1/1): pytest:test_fleet_unblock.py\n")
    groups = mod.parse_refusal(text)
    assert groups and [g["suite"] for g in groups] == ["."], groups
    ok, files = mod.red_on_main(rig.repo, groups[0])
    assert ok and files == ["test_fleet_unblock.py"], (ok, files)

    # A caller may have committed its build on the branch rather than a refused ref.
    git(rig.repo, "switch", "-qc", "sana/ask-tfile")
    (rig.repo / "built.py").write_text("x\n")
    git(rig.repo, "add", "-A")
    git(rig.repo, "commit", "-qm", "build")
    rc, line = mod.refusal("ASK-TFILE", str(rig.repo), text)
    assert rc == mod.NEW, line
    assert "test_fleet_unblock.py::test_red" in line, line
    assert "test_fleet_unblock.py/test_fleet_unblock.py" not in line, line


def test_hold_uses_a_distinct_exit_and_worker_does_not_claim_a_label(rig: Rig, monkeypatch) -> None:
    monkeypatch.setenv("KIPI_BASE_RED_LEDGER", str(rig.base_red))
    mod = base_red_module()
    head = git(rig.repo, "rev-parse", "origin/main")
    key = "repo|tests|tests/test_red.py::test_red"
    with mod.ledger() as d:
        d["tests"][key] = {
            "repo": str(rig.repo), "suite": "tests",
            "failed": ["tests/test_red.py::test_red"], "files": ["tests/test_red.py"],
            "head": head, "checked_at": time.time(),
        }
        d["held"]["ASK-HOLD"] = {"tests": [key], "at": time.time(), "kept": ""}

    step = rig.step0("ASK-HOLD")
    assert step.returncode == 4, step.stdout + step.stderr
    assert json.loads(step.stdout)["decision"] == "hold"

    worker = (SCRIPTS / "linear-worker.sh").read_text()
    marker = 'if [ "$STEP0_RC" = "3" ] || [ "$STEP0_RC" = "4" ]; then'
    assert marker in worker
    block = worker.split(marker, 1)[1].split("continue", 1)[0]
    hold = [line for line in block.splitlines() if "held at step 0" in line]
    assert len(hold) == 1, block
    assert "base_red.py" in hold[0] and "no label written" in hold[0], hold[0]
    assert "already built" not in hold[0], hold[0]


def test_a_known_red_test_pages_once(rig: Rig) -> None:
    first = rig.run("ASK-T8145")
    assert "Reason [base-red]" in first.stdout, first.stdout
    second = rig.run("ASK-T8146")
    assert "Reason [base-red]" in second.stdout, second.stdout
    assert count(rig.attempts, "ASK-T8146") == 0
    assert len(rig.pages.read_text().splitlines()) == 1


def test_a_hold_needs_every_test_it_was_made_on_to_stay_red(rig: Rig, monkeypatch) -> None:
    rig.move_main({
        "tests/test_red.py": RED,
        "tests/test_red2.py": "def test_red2():\n    assert False\n",
    })
    issue = "ASK-T8148"
    p = rig.run(issue, failed=["test_red", "test_red2"])
    assert "Reason [base-red]" in p.stdout, p.stdout

    monkeypatch.setenv("KIPI_BASE_RED_LEDGER", str(rig.base_red))
    sys.path.insert(0, str(SCRIPTS))
    import base_red
    assert "HELD" in base_red.held_line(issue)

    rig.move_main({"tests/test_red.py": "def test_red():\n    pass\n"})
    assert base_red.held_line(issue) == ""


def test_a_flaky_test_must_be_red_twice(rig: Rig) -> None:
    marker = rig.tmp / "ran"
    rig.move_main({"tests/test_red.py": (
        "from pathlib import Path\n"
        f"p = Path({str(marker)!r})\n"
        "def test_red():\n"
        "    seen = p.exists()\n"
        "    p.write_text('ran')\n"
        "    assert seen\n"
    )})
    issue = "ASK-T8147"
    p = rig.run(issue)
    assert p.returncode == 7, p.stdout + p.stderr
    assert "Reason [commit-refused]" in p.stdout, p.stdout
    assert count(rig.attempts, issue) == 1


def test_a_file_suite_with_no_replayable_failure_keeps_the_charge(rig: Rig) -> None:
    rig.move_main({"test_red.py": RED, "test_empty.py": RED})
    issue = "ASK-T8156"
    text = ("  pytest:test_red.py           FAILED\n"
            "      FAILED test_red.py::test_red - assert False\n"
            "      FAILED test_red.py::test_red - assert False\n"
            "  pytest:test_empty.py         FAILED\n"
            "      no tests ran in 0.00s\n"
            "verify.sh FAILED (2/4): pytest:test_red.py pytest:test_empty.py\n"
            "🥊 verify: refused (1.00 seconds)\n")
    p = rig.run(issue, refusal_text=text)
    assert p.returncode == 7, p.stdout + p.stderr
    assert "Reason [commit-refused]" in p.stdout, p.stdout
    assert count(rig.attempts, issue) == 1
    assert not rig.held(issue)


def test_an_application_error_line_does_not_disable_base_red(rig: Rig) -> None:
    issue = "ASK-T8157"
    text = ("  pytest:tests                 FAILED\n"
            "      ERROR ordinary application diagnostic\n"
            "      FAILED test_red.py::test_red - assert False\n"
            "                  print(\"ERROR ordinary application diagnostic\")\n"
            "      ERROR ordinary application diagnostic\n"
            "      FAILED test_red.py::test_red - assert False\n"
            "verify.sh FAILED (1/3): pytest:tests\n"
            "🥊 verify: refused (1.00 seconds)\n")
    p = rig.run(issue, refusal_text=text)
    assert p.returncode == 7, p.stdout + p.stderr
    assert "Reason [base-red]" in p.stdout, p.stdout
    assert count(rig.attempts, issue) == 0
    assert rig.held(issue)


def test_root_pytest_fallback_is_held_and_refunded(rig: Rig) -> None:
    issue = "ASK-T8158"
    text = ("  pytest                       FAILED\n"
            "      FAILED tests/test_red.py::test_red - assert False\n"
            "verify.sh FAILED (1/3): pytest\n"
            "🥊 verify: refused (1.00 seconds)\n")
    p = rig.run(issue, refusal_text=text)
    assert p.returncode == 7, p.stdout + p.stderr
    assert "Reason [base-red]" in p.stdout, p.stdout
    assert count(rig.attempts, issue) == 0
    assert rig.held(issue)


def test_refund_only_moves_down_and_an_empty_path_is_noop(rig: Rig) -> None:
    path = rig.tmp / "attempts.json"
    path.write_text(json.dumps({"ASK-R": {"count": 2}}))
    assert ledger_run(path, "refund-attempt", "ASK-R", "1").returncode == 0
    assert count(path, "ASK-R") == 1
    assert ledger_run(path, "refund-attempt", "ASK-R", "2").returncode == 0
    assert count(path, "ASK-R") == 1

    empty = subprocess.run(
        [sys.executable, str(LEDGER), str(rig.tmp), "refund-attempt", "ASK-1", "1"],
        capture_output=True, text=True)
    assert empty.returncode == 0, empty.stderr
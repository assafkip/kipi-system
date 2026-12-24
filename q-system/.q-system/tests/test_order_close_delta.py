"""order-close-delta.py: an approval survives the commit that closes the work order, and no other.

ASK-4947. The close needs the approval, so it always lands after it. PR 1503 and PR 1573 each paid a
review round for that commit. The commit under test is made by the real `issue_runner.py close`, and
the question is asked the way the reviewer asks it: approval_carry_paths in pr-verdict-lib.sh.
"""
import importlib.util
import json
import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
SCRIPTS = ROOT / "q-system/.q-system/scripts"


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


run = _load("_run_receipt_fixtures", ROOT / "plugins/kipi-dsse/scripts/test_run_receipt.py")
delta = _load("_order_close_delta", SCRIPTS / "order-close-delta.py")
ORDER = ".prd-os/issues/probe-1.md"


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), "-c", "user.email=t@t.co", "-c", "user.name=t", *args],
                          capture_output=True, text=True, check=True).stdout.strip()


def carry(repo, base, approved, head="HEAD"):
    head = git(repo, "rev-parse", head)
    out = subprocess.run(
        ["bash", "-c", '. "$1"; approval_carry_paths "$2" "$3" "$4" "$5"', "x",
         str(SCRIPTS / "pr-verdict-lib.sh"), str(repo), base, approved, head],
        capture_output=True, text=True)
    return out.stdout.strip()


@pytest.fixture(scope="module")
def closed(tmp_path_factory):
    """(repo, base, approved): HEAD is the runner's own close, committed on the approved commit."""
    repo, *_ = run._world(tmp_path_factory.mktemp("close"), merged=False)
    base = git(repo, "rev-list", "--max-parents=0", "HEAD")
    (repo / "README.md").write_text("the change\n")
    git(repo, "commit", "-qam", "the change")
    approved = git(repo, "rev-parse", "HEAD")
    run._ready(repo)
    r = run._issue(repo, "close")
    assert r.returncode == 0, r.stdout + r.stderr
    git(repo, "add", "-f", ORDER, json.loads(r.stdout)["receipt"], ".prd-os/gates.d")
    git(repo, "commit", "-qm", "close the order")
    git(repo, "branch", "closed")
    return repo, base, approved


@pytest.fixture
def at_close(closed):
    repo, base, approved = closed
    git(repo, "checkout", "-q", "-f", "-B", "case", "closed")
    return repo, base, approved


def test_the_runners_close_keeps_the_approval(at_close):
    repo, base, approved = at_close
    changed = git(repo, "diff", approved, "HEAD", "--", ORDER)
    assert "+status: closed" in changed and "+## Amendments" in changed and "+- [x]" in changed
    assert carry(repo, base, approved) == "carry"


def _added(repo, folder):
    return next(p for p in git(repo, "diff", "--name-only", "closed~1", "closed").splitlines() if folder in p)


def _receipt(repo):
    return _added(repo, "receipts.d")


def _gate(repo, **changes):
    p = repo / _added(repo, "gates.d")
    p.write_text(json.dumps({**json.loads(p.read_text()), **changes}) + "\n")


def _amend(repo, path, change):
    p = repo / path
    p.write_text(change(p.read_text()))


CASES = {
    "a code line in the close commit": (
        lambda r: _amend(r, "README.md", lambda t: t + "one more\n"), "README.md is not part of a close"),
    "a new file": (
        lambda r: (r / "extra.py").write_text("x = 1\n"), "extra.py is not part of a close"),
    "a wider scope": (
        lambda r: _amend(r, ORDER, lambda t: t.replace("  - README.md\n", "  - any.py\n", 1)),
        "of the order file changed"),
    "another run step": (
        lambda r: _amend(r, ORDER, lambda t: re.sub(r"(?m)^run_step: .*$", 'run_step: "true"', t, count=1)),
        "of the order file changed"),
    "a scope line added": (
        lambda r: _amend(r, ORDER, lambda t: t.replace("  - README.md\n", "  - README.md\n  - any.py\n", 1)),
        "of the order file changed"),
    "text after the order that is no amendment": (
        lambda r: _amend(r, ORDER, lambda t: t.replace("\n## Amendments\n", "\n## Free text\n", 1)),
        "not an amendment record"),
    "the status left open": (
        lambda r: _amend(r, ORDER, lambda t: t.replace("status: closed", "status: in-progress", 1)),
        "did not go from in-progress to closed"),
    "a receipt for another order": (
        lambda r: _amend(r, _receipt(r), lambda t: t.replace('"probe-1"', '"probe-2"')), "does not close probe-1"),
    "a receipt for another commit": (
        lambda r: _amend(r, _receipt(r), lambda t: re.sub(r'"commit_sha": "[0-9a-f]+"', f'"commit_sha": "{"a" * 40}"', t)),
        "another commit than the approved one"),
    "a gate with another command": (
        lambda r: _gate(r, command="python3 any.py"), "a command the order does not name"),
    "a gate of another order": (
        lambda r: _gate(r, issue_id="probe-2"), "a command the order does not name"),
    "no receipt": (lambda r: (r / _receipt(r)).unlink(), "0 receipts, not one"),
    "notes of another order": (
        lambda r: _note(r, "other-9-standard-r1.md"), "other-9-standard-r1.md is not part of a close"),
}


def _note(repo, name):
    p = repo / ".prd-os/reviews" / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("## Verdict: APPROVE\n")


@pytest.mark.parametrize("case", sorted(CASES))
def test_anything_beside_the_close_is_read_again(at_close, case):
    repo, base, approved = at_close
    change, why = CASES[case]
    change(repo)
    git(repo, "add", "-A", "-f", "README.md", ".prd-os", *(["extra.py"] if (repo / "extra.py").exists() else []))
    git(repo, "commit", "-q", "--amend", "--no-edit")
    out = carry(repo, base, approved)
    assert out.startswith("no: the push changes the PR's own diff") and why in out, out


def test_the_orders_own_review_note_may_come_along(at_close):
    repo, base, approved = at_close
    _note(repo, "probe-1-standard-r1.md")
    git(repo, "add", "-f", ".prd-os/reviews")
    git(repo, "commit", "-q", "--amend", "--no-edit")
    assert carry(repo, base, approved) == "carry"


def _close_over_a_note(repo, approved, change):
    """The approved commit already holds a note, as after an earlier review, and the close changes it."""
    git(repo, "checkout", "-q", "-f", "-B", "case", approved)
    _note(repo, "probe-1-standard-r1.md")
    git(repo, "add", "-f", ".prd-os/reviews")
    git(repo, "commit", "-q", "-m", "an earlier review")
    noted = git(repo, "rev-parse", "HEAD").strip()
    git(repo, "checkout", "closed", "--", ".")
    _amend(repo, _receipt(repo), lambda t: t.replace(approved, noted))
    change(repo / ".prd-os/reviews/probe-1-standard-r1.md")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "close")
    return noted, git(repo, "diff", "--name-status", noted, "HEAD", "--", ".prd-os/reviews").split("\t")[0]


def test_a_note_that_a_later_review_wrote_over_may_come_along(at_close):
    repo, base, approved = at_close
    noted, moved = _close_over_a_note(repo, approved, lambda p: p.write_text("## Verdict: APPROVE, round 6\n"))
    assert (moved, carry(repo, base, noted)) == ("M", "carry")


def test_a_note_that_is_gone_is_read_again(at_close):
    repo, base, approved = at_close
    noted, moved = _close_over_a_note(repo, approved, lambda p: p.unlink())
    assert moved == "D" and "r1.md is not part of a close" in carry(repo, base, noted)


def test_a_second_commit_after_the_close_is_read_again(at_close):
    repo, base, approved = at_close
    _amend(repo, "README.md", lambda t: t + "later\n")
    git(repo, "commit", "-qam", "later")
    assert carry(repo, base, approved).startswith("no: ")


def test_the_receipt_name_is_the_carry_scripts_name():
    shell = (SCRIPTS / "receipt-carry-approval.sh").read_text()
    theirs = re.search(r"(?m)^RECEIPT_FRAGMENT_RE='(.*)'$", shell).group(1)
    assert theirs == delta.FRAGMENT_RE.pattern

"""order-close-delta.py: an approval survives the commit that closes the work order, and no other.

ASK-4947. The close needs the approval, so it always lands after it. PR 1503 and PR 1573 each paid a
review round for that commit. The commit under test is made by the real `issue_runner.py close`, and
the question is asked the way the reviewer asks it: approval_carry_paths in pr-verdict-lib.sh.
"""
import importlib.util
import json
import os
import re
import subprocess
import time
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
    "no receipt": (lambda r: (r / _receipt(r)).unlink(), "0 close rows in 0 receipts"),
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


FINDINGS = ".prd-os/findings/issue/probe-1-findings.jsonl"


def _finding_row(**changes):
    row = {"id": "finding-1", "issue_id": "probe-1", "source": "claude-adversarial", "severity": "minor",
           "disposition": "accepted", "body": "x", "affected_path": "README.md", "out_of_scope": False,
           "created_at": "2026-12-24T12:23:24Z"}
    return json.dumps({**row, **changes}) + "\n"


def _put_findings(repo, path, text):
    p = repo / path
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)
    git(repo, "add", "-f", path)
    return p


def _close_over_findings(repo, approved, change):
    """The approved commit holds one finding, and the close changes the file."""
    git(repo, "checkout", "-q", "-f", "-B", "case", approved)
    p = _put_findings(repo, FINDINGS, _finding_row())
    git(repo, "commit", "-q", "-m", "an earlier review")
    noted = git(repo, "rev-parse", "HEAD").strip()
    git(repo, "checkout", "closed", "--", ".")
    _amend(repo, _receipt(repo), lambda t: t.replace(approved, noted))
    change(p)
    git(repo, "add", "-A")
    if p.exists():
        git(repo, "add", "-f", FINDINGS)
    git(repo, "commit", "-q", "-m", "close")
    return noted


def test_the_findings_file_may_come_along_with_the_close(at_close):
    repo, base, approved = at_close
    _put_findings(repo, FINDINGS, _finding_row())
    git(repo, "commit", "-q", "--amend", "--no-edit")
    assert carry(repo, base, approved) == "carry"


def test_findings_added_at_the_end_keep_the_approval(at_close):
    repo, base, approved = at_close
    noted = _close_over_findings(
        repo, approved, lambda p: p.write_text(p.read_text() + _finding_row(id="finding-2")))
    assert carry(repo, base, noted) == "carry"


FINDING_REFUSALS = {
    "the old row's disposition is changed": (
        lambda p: p.write_text(p.read_text().replace('"disposition": "accepted"', '"disposition": "rejected"')),
        "changed a finding that was there"),
    "the old row is removed and another put in its place": (
        lambda p: p.write_text(_finding_row(id="finding-2")), "changed a finding that was there"),
    "a row is put in front of the old one": (
        lambda p: p.write_text(_finding_row(id="finding-2") + p.read_text()),
        "changed a finding that was there"),
    "an added row has issue_id probe-2": (
        lambda p: p.write_text(p.read_text() + _finding_row(issue_id="probe-2")),
        "got a line that is no finding of probe-1"),
    "an added row is no finding the writer would take": (
        lambda p: p.write_text(p.read_text() + '{"id": "finding-2", "issue_id": "probe-1", "body": "x"}\n'),
        "got a line that is no finding of probe-1"),
    "an added line is no JSON": (
        lambda p: p.write_text(p.read_text() + "import os\n"),
        "got a line that is no finding of probe-1"),
    "an added line is JSON but no object": (
        lambda p: p.write_text(p.read_text() + "[1]\n"),
        "got a line that is no finding of probe-1"),
    "the file is deleted": (lambda p: p.unlink(), "is not part of a close"),
}


@pytest.mark.parametrize("case", sorted(FINDING_REFUSALS))
def test_only_new_findings_of_the_order_may_come_along(at_close, case):
    repo, base, approved = at_close
    change, why = FINDING_REFUSALS[case]
    noted = _close_over_findings(repo, approved, change)
    out = carry(repo, base, noted)
    assert out.startswith("no: ") and why in out, out


def test_the_findings_file_of_another_order_is_read_again(at_close):
    repo, base, approved = at_close
    path = ".prd-os/findings/issue/other-9-findings.jsonl"
    _put_findings(repo, path, _finding_row(issue_id="other-9"))
    git(repo, "commit", "-q", "--amend", "--no-edit")
    out = carry(repo, base, approved)
    assert out.startswith("no: ") and f"{path} is not part of a close" in out, out


def _two_closes(repo, approved, beside=None):
    """One approved commit with two open orders, then each one's close in a commit of its own (PR 1702)."""
    git(repo, "checkout", "-q", "-f", "-B", "case", approved)
    other = ".prd-os/issues/probe-2.md"
    (repo / other).write_text((repo / ORDER).read_text().replace("probe-1", "probe-2"))
    git(repo, "add", "-f", other)
    git(repo, "commit", "-q", "-m", "a second order")
    read = git(repo, "rev-parse", "HEAD")
    git(repo, "checkout", "closed", "--", ".")
    first = repo / _receipt(repo)
    _amend(repo, _receipt(repo), lambda t: t.replace(approved, read))
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "close the first")
    one = git(repo, "rev-parse", "HEAD")
    _amend(repo, other, lambda t: t.replace("status: in-progress", "status: closed", 1))
    second = first.with_name(first.name.replace(first.name[-22:-6], "f" * 16))
    second.write_text(first.read_text().replace(read, one).replace('"probe-1"', '"probe-2"'))
    if beside:
        _amend(repo, "README.md", lambda t: t + beside)
    git(repo, "add", "-f", other, str(second.relative_to(repo)), "README.md")
    git(repo, "commit", "-q", "-m", "close the second")
    return read


def test_two_orders_closed_one_after_the_other_keep_the_approval(at_close):
    repo, base, approved = at_close
    assert carry(repo, base, _two_closes(repo, approved)) == "carry"


def test_one_more_line_in_the_second_close_is_read_again(at_close):
    repo, base, approved = at_close
    assert carry(repo, base, _two_closes(repo, approved, "one more\n")).startswith("no: ")


# THE ORDERS THAT EXIST. PR 1595 was refused three times, each time on an order these tests did not
# know: reopened, in progress since before the rule, reviewed twice (rca-ask4947-pr1595-three-refusals).
# So one order lives a real life here, by the real runner, and all three readers of a close are asked
# about each of its closes: the merge gate, the carry rule and CI's ledger check.
imp = _load("_import_fixtures", ROOT / "plugins/kipi-dsse/scripts/test_import_review.py")
gate = _load("_spec_merge_gate", SCRIPTS / "spec-merge-gate.py")
ledger = _load("_receipts_ledger_check", SCRIPTS / "receipts-ledger-check.py")
CLOSES = ("reviewed, amended, reviewed again", "the reopen row lands with the close",
          "read while it still said closed")


@pytest.fixture(scope="module")
def life(tmp_path_factory):
    """(repo, base, {name: (approved, close)}) of one order that was closed three times."""
    tmp = tmp_path_factory.mktemp("life")
    repo, *_ = run._world(tmp, merged=False)

    def ok(*args, env=None):
        r = run._issue(repo, *args, env_extra=env)
        assert r.returncode == 0, (args, r.stdout + r.stderr)
        return r

    def commit(text, *paths):
        git(repo, "add", "-f", *(paths or (".",)))
        git(repo, "commit", "-qm", text)
        return git(repo, "rev-parse", "HEAD")

    def change(text):
        (repo / "README.md").write_text(text + "\n")
        return commit(text, "README.md")

    def review(text):
        sha = git(repo, "rev-parse", "HEAD")
        body = f"## Verdict: APPROVE\n\n{text}. Findings: 0 (blocker 0, major 0, minor 0, nit 0).\n"
        seen = imp._verdict(sha, "success", body, desc="APPROVE")
        ok("verify")
        r = imp._import(repo, imp._env(tmp, {"head": sha, **seen}, "FINDINGS:\nEND FINDINGS\n"))
        assert r.returncode == 0, r.stdout + r.stderr

    def close(text):
        ok("triage")
        spec = repo / ORDER
        spec.write_text(spec.read_text().replace("- [ ]", "- [x]"))
        ok("close")
        return commit(text, ".prd-os")

    def reopen(why):
        ok("reopen", "probe-1", "--reason", why)
        # The rows count whole seconds, and a tie reads as reopened last. A real close needs minutes;
        # GitHub's machine did both in one second at 1ece4ca10.
        time.sleep(1.1)

    base, closes = git(repo, "rev-list", "--max-parents=0", "HEAD"), {}
    change("the change")
    review("first round")
    commit("the first round's notes", ".prd-os")
    ok("amend", "--reason", "a repair after the review")
    approved = change("the repair")
    review("second round")
    closes[CLOSES[0]] = (approved, close("the first close"))

    change("a second repair")
    reopen("CI was red")
    approved = commit("back in progress, and the reopen row is forgotten", ORDER)
    review("third round")
    closes[CLOSES[1]] = (approved, close("the second close"))

    approved = change("a third repair")
    reopen("CI was red again")
    review("fourth round")
    closes[CLOSES[2]] = (approved, close("the third close"))
    return repo, base, closes


def _shape(repo, approved, close):
    """How the close moved the review notes, how many receipts it holds, and what the reader saw."""
    moved = {line.split("\t")[0] for line in
             git(repo, "diff", "--name-status", approved, close, "--", ".prd-os/reviews").splitlines()}
    receipts = git(repo, "diff", "--name-only", "--diff-filter=A", approved, close, "--", ".prd-os/receipts.d")
    return moved, len(receipts.splitlines()), gate.spec_status(git(repo, "show", f"{approved}:{ORDER}"))


def _fake_gh(repo, base, head):
    """The gate's five reads, answered from the scratch repo."""
    def gh(args, _cwd, _until=None):
        if args[:2] == ["pr", "view"]:
            return json.dumps({"number": 7, "headRefOid": head, "headRefName": "x", "title": "probe-1",
                               "body": "", "baseRefName": base})
        path = next(a for a in args if a.startswith("repos/"))
        if "/files" in path:
            names = {"A": "added", "M": "modified", "D": "removed"}
            rows = [line.split("\t") for line in
                    git(repo, "diff", "--name-status", "--no-renames", base, head).splitlines()]
            return "".join(f"{names[s]}\t{f}\n" for s, f in rows)
        where, ref = path.split("/contents/")[1].split("?ref=")
        if where.rstrip("/") == ".prd-os/issues":
            return "probe-1.md\n"
        try:
            return git(repo, "show", f"{ref}:{where}") + "\n"
        except subprocess.CalledProcessError:
            raise FileNotFoundError(where)
    return gh


@pytest.mark.parametrize("name", CLOSES)
def test_all_three_readers_take_each_close_of_a_real_order(life, name, monkeypatch):
    repo, base, closes = life
    approved, close = closes[name]
    want = {CLOSES[0]: ({"M"}, 1, "in-progress"), CLOSES[1]: ({"M"}, 2, "in-progress"),
            CLOSES[2]: ({"M"}, 2, "closed")}
    assert _shape(repo, approved, close) == want[name]
    assert carry(repo, base, approved, close) == "carry"
    monkeypatch.setattr(gate, "gh", _fake_gh(repo, base, close))
    assert gate.check("7", str(repo)) == (0, "")
    for path in git(repo, "diff", "--name-only", approved, close, "--", ".prd-os/receipts.d").splitlines():
        assert ledger.check_record(1, json.loads(git(repo, "show", f"{close}:{path}")), path) == []


def _reopen_row(repo):
    rows = git(repo, "diff", "--name-only", "HEAD~1", "HEAD", "--", ".prd-os/receipts.d").splitlines()
    return next(p for p in rows if "reopened_at" in json.loads((repo / p).read_text()))


def _closed_at(repo):
    rows = git(repo, "diff", "--name-only", "HEAD~1", "HEAD", "--", ".prd-os/receipts.d").splitlines()
    return next(r["closed_at"] for r in (json.loads((repo / p).read_text()) for p in rows) if "closed_at" in r)


def _set(repo, **changes):
    p = repo / _reopen_row(repo)
    p.write_text(json.dumps({**json.loads(p.read_text()), **changes}) + "\n")


REOPENED = {
    "no reopen row, and the order said closed all the time": (
        lambda r: (r / _reopen_row(r)).unlink(), "did not go from in-progress to closed"),
    "reopened after the close": (
        lambda r: _set(r, reopened_at="2999-01-01T00:00:00Z"), "probe-1 was reopened after that close"),
    "reopened in the same second as the close": (
        lambda r: _set(r, reopened_at=_closed_at(r)), "probe-1 was reopened after that close"),
    "a reopen row of another order": (lambda r: _set(r, issue_id="probe-2"), "does not close probe-1"),
    "a second row that is no reopen": (lambda r: _set(r, reopened_at=""), "not one close and its reopens"),
    "a second close row": (lambda r: _set(r, closed_at="2026-01-01T00:00:00Z"), "not one close and its reopens"),
}


@pytest.mark.parametrize("case", sorted(REOPENED))
def test_a_reopened_order_carries_only_on_its_own_rows(life, case):
    repo, base, closes = life
    approved, close = closes[CLOSES[2]]
    git(repo, "checkout", "-q", "-f", "-B", "case", close)
    change, why = REOPENED[case]
    change(repo)
    git(repo, "add", "-A", "-f", ".prd-os")
    git(repo, "commit", "-q", "--amend", "--no-edit")
    out = carry(repo, base, approved)
    assert out.startswith("no: ") and why in out, out


def test_a_second_commit_after_the_close_is_read_again(at_close):
    repo, base, approved = at_close
    _amend(repo, "README.md", lambda t: t + "later\n")
    git(repo, "commit", "-qam", "later")
    assert carry(repo, base, approved).startswith("no: ")


def _with_main(repo, base, approved, order, theirs, change):
    """A push with the close and a merge of main in it. `theirs` is main's own commit, `change` is what
    the merge commit holds on top of it, "" for nothing. Returns git's answer to the merge."""
    git(repo, "checkout", "-q", "-f", "-B", "main-moved", base)
    for path, text in theirs.items():
        (repo / path).write_text(text)
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "another PR lands")
    git(repo, "checkout", "-q", "-f", "-B", "case", "closed" if order == "close, main" else approved)
    merge = subprocess.run(["git", "-C", str(repo), "merge", "-q", "--no-ff", "--no-commit", "main-moved"], capture_output=True)
    if change:
        (repo / "README.md").write_text(change)
        git(repo, "add", "-A")
    git(repo, "commit", "-qm", "take main in")
    if order == "main, close":
        taken = git(repo, "rev-parse", "HEAD")
        git(repo, "checkout", "closed", "--", *git(repo, "diff", "--name-only", approved, "closed").splitlines())
        row = repo / _receipt(repo)
        row.write_text(json.dumps({**json.loads(row.read_text()), "commit_sha": taken}) + "\n")
        git(repo, "add", "-A", "-f", ".prd-os")
        git(repo, "commit", "-qm", "close the order")
    return merge.returncode


ORDERS = ["main, close", "close, main"]


@pytest.mark.parametrize("order", ORDERS)
def test_a_merge_of_main_next_to_the_close_keeps_the_approval(at_close, order):
    """PR 1667, 2026-12-24: read, main taken in, closed. main's own files counted as part of the close,
    and the close cost a review round."""
    repo, base, approved = at_close
    assert _with_main(repo, base, approved, order, {"other.txt": "from main\n"}, "") == 0
    assert carry(repo, "main-moved", approved) == "carry"


UNREAD = {
    "a conflict resolved by hand": ({"README.md": "main's text\n"}, "the change and main's text\n", 1),
    "one more line in the merge commit": ({"other.txt": "from main\n"}, "the change\nand one more\n", 0),
}


@pytest.mark.parametrize("order", ORDERS)
@pytest.mark.parametrize("case", sorted(UNREAD))
def test_a_merge_with_something_unread_in_it_is_read_again(at_close, order, case):
    repo, base, approved = at_close
    theirs, change, conflict = UNREAD[case]
    assert _with_main(repo, base, approved, order, theirs, change) == conflict
    assert carry(repo, "main-moved", approved).startswith("no: ")


@pytest.mark.parametrize("order", ORDERS)
def test_a_merge_of_a_branch_that_is_not_on_main_is_read_again(at_close, order):
    repo, base, approved = at_close
    assert _with_main(repo, base, approved, order, {"other.txt": "never landed\n"}, "") == 0
    assert carry(repo, base, approved).startswith("no: ")


def _hold(repo, tmp, base, seat, first="", then='risk_hold "$HEAD"', **env):
    """`then` for a HIGH change that claude-opus-5 approved. `seat`: the second reader's record."""
    (tmp / "codex").mkdir()
    first = {"head_sha": first or seat["head_sha"], "usable": True, "verdict": "APPROVE", "reviewed_by": "claude-opus-5"}
    for folder, row in ((tmp, first), (tmp / "codex", {"usable": True, "verdict": "APPROVE", **seat})):
        (folder / "o_r__pr-7.verdict.json").write_text(json.dumps(row))
    r = subprocess.run(
        ["bash", "-c", '. "$SCRIPT_DIR/repo-slug-lib.sh"; . "$SCRIPT_DIR/pr-verdict-lib.sh"; . "$SCRIPT_DIR/review-risk-lib.sh"\n'
         '_risk_paths() { echo "${RISK_PATH:-automation/x.plist}"; }\nREVIEW_SLUG=o/r PR=7; ' + then],
        capture_output=True, text=True,
        env={**{k: v for k, v in os.environ.items() if k.startswith("PYTHON")},   # the verify sees review-tier.py run
             "PATH": os.environ["PATH"], "HOME": str(tmp), "KIPI_LIVE_RECEIPTS": "/dev/null", "SCRIPT_DIR": str(SCRIPTS),
             "OUT_DIR": str(tmp), "REVIEW_REPO": str(repo), "_cr_base_ref": base, "HEAD": git(repo, "rev-parse", "HEAD"), **env})
    return r.returncode, r.stdout + r.stderr


KIMI = "bedrock:us.moonshotai.kimi-k3.1"


@pytest.mark.parametrize("order", ORDERS)
def test_the_second_readers_approval_lifts_the_hold_after_a_merge_and_a_close(at_close, tmp_path, order):
    repo, base, approved = at_close
    _with_main(repo, base, approved, order, {"other.txt": "from main\n"}, "")
    rc, said = _hold(repo, tmp_path, "main-moved", {"head_sha": approved, "reviewed_by": KIMI})
    assert rc == 0 and f"second seat {KIMI} approved {approved[:8]}, carried to " in said, said


HELD = {
    "a reader of the same maker": ({"reviewed_by": "claude-opus-5-5"}, ""),
    "a reader nobody knows": ({"reviewed_by": "local:other"}, ""),
    "a reader who refused": ({"verdict": "REQUEST CHANGES"}, ""),
    "a merge with one more line": ({}, "the change\nand one more\n"),
}


@pytest.mark.parametrize("case", sorted(HELD))
def test_the_hold_stays_without_a_second_approval_that_carries(at_close, tmp_path, case):
    repo, base, approved = at_close
    seat, change = HELD[case]
    _with_main(repo, base, approved, "main, close", {"other.txt": "from main\n"}, change)
    rc, said = _hold(repo, tmp_path, "main-moved", {"head_sha": approved, "reviewed_by": KIMI, **seat})
    assert rc == 1 and "risk hold on" in said, said


def _reviewer(repo, tmp, base, approved, seat, before="", **env):
    """The carry block of pr-review-agent.sh itself, on a head whose old gate says success."""
    agent = (SCRIPTS / "pr-review-agent.sh").read_text()
    block = re.search(r'(?ms)^CARRY_FROM=""\n.*?^fi\n(?=# ONE DELTA READ PAST)', agent).group(0)
    _with_main(repo, base, approved, "main, close", {"other.txt": "from main\n"}, "")
    git(repo, "update-ref", "refs/remotes/origin/main", "main-moved")
    stubs = ('gh() { echo main; }\napproval_carry_live() { echo carry; }\npost_reviewer_status() { echo "carried to $1"; }\n'
             'VERDICT_DIR=$OUT_DIR FULL=0 REVIEW_BASE_ARG= REOPEN_OF= HEAD_SHA=$HEAD POST=1 KIPI_GH_REPO_ARGS= STATUS_REPO_PATH=o/r\n')
    return _hold(repo, tmp, "", {"head_sha": approved, "reviewed_by": KIMI, **seat}, approved, stubs + before + block + 'echo "a model reads"',
                 **{"KIPI_REVIEW_LOCAL_DIFF_NO_FETCH": "1", "STATUS_CONTEXT": "kipi/reviewer-approved", **env})[1]


# On a head that carries, no reader may still owe an answer: a late one finds a record of another head and is
# dropped (PR 1686, rounds 1 and 2). So with anything but two approvals the new head is read like any other.
NOT_BOTH = {
    "no answer yet": {"head_sha": "", "usable": False, "verdict": ""},
    "a refusal": {"verdict": "REQUEST CHANGES"},
    "a dead seat": {"usable": False, "verdict": ""},
}


def test_a_high_risk_approval_moves_when_both_readers_approved(at_close, tmp_path):
    repo, base, approved = at_close
    said = _reviewer(repo, tmp_path, base, approved, {})
    assert "carried to " + git(repo, "rev-parse", "HEAD") in said and KIMI in said and "a model reads" not in said, said


@pytest.mark.parametrize("case", sorted(NOT_BOTH))
def test_a_high_risk_approval_stays_when_one_answer_is_missing(at_close, tmp_path, case):
    repo, base, approved = at_close
    said = _reviewer(repo, tmp_path, base, approved, NOT_BOTH[case])
    assert "a model reads" in said and "carried to " not in said, said


def test_a_live_check_does_not_move_an_approval(at_close, tmp_path):
    """The receipt lifts the hold, but the second reader may still run then."""
    repo, base, approved = at_close
    row = """printf '{"ticket": "ASK-1", "runtime": "%s", "verdict": "PASS"}' "$HEAD" > "$KIPI_LIVE_RECEIPTS"\n"""
    live = {"KIPI_LIVE_RECEIPTS": str(tmp_path / "live.jsonl"), "ISSUE": "ASK-1"}
    said = _reviewer(repo, tmp_path, base, approved, NOT_BOTH["no answer yet"], row + 'risk_hold "$HEAD"\n', **live)
    assert "live PASS receipt for ASK-1" in said and "a model reads" in said and "carried to " not in said, said


def test_a_low_risk_approval_moves_with_one_reader(at_close, tmp_path):
    repo, base, approved = at_close
    said = _reviewer(repo, tmp_path, base, approved, NOT_BOTH["no answer yet"], RISK_PATH="notes.txt")
    assert "carried to " in said and "a model reads" not in said, said


def test_the_receipt_name_is_the_carry_scripts_name():
    shell = (SCRIPTS / "receipt-carry-approval.sh").read_text()
    theirs = re.search(r"(?m)^RECEIPT_FRAGMENT_RE='(.*)'$", shell).group(1)
    assert theirs == delta.FRAGMENT_RE.pattern


# A LEGACY LEDGER CAN BE THE CLOSE'S ONE RECEIPT (PR #1750, codex). In a repo whose .gitignore
# ignores fragments, ledger_fragments.append_line writes the close row to the tracked
# .prd-os/receipts.jsonl instead. The carry must take that append, and only that append.
@pytest.fixture(scope="module")
def legacy_closed(tmp_path_factory):
    repo, *_ = run._world(tmp_path_factory.mktemp("legacy-close"), merged=False)
    base = git(repo, "rev-list", "--max-parents=0", "HEAD")
    (repo / "README.md").write_text("the change\n")
    git(repo, "commit", "-qam", "the change")
    (repo / ".gitignore").write_text("*.jsonl\n!.prd-os/receipts.jsonl\n")
    ledger = repo / ".prd-os/receipts.jsonl"
    ledger.write_text(json.dumps({"issue_id": "old", "closed_at": "2026-01-01T00:00:00Z",
                                  "commit_sha": "0" * 40}) + "\n")
    git(repo, "add", ".gitignore")
    git(repo, "add", "-f", ".prd-os/receipts.jsonl")
    git(repo, "commit", "-qm", "track the legacy receipt ledger")
    approved = git(repo, "rev-parse", "HEAD")
    run._ready(repo)
    r = run._issue(repo, "close")
    assert r.returncode == 0, r.stdout + r.stderr
    receipt = json.loads(r.stdout)["receipt"]
    assert receipt == ".prd-os/receipts.jsonl", receipt
    git(repo, "add", "-f", ORDER, receipt, ".prd-os/gates.d")
    git(repo, "commit", "-qm", "close the order")
    return repo, base, approved, git(repo, "rev-parse", "HEAD")


@pytest.fixture
def at_legacy(legacy_closed):
    repo, base, approved, close = legacy_closed
    git(repo, "checkout", "-q", "-f", "-B", "legacy-case", close)
    return repo, base, approved, close


def test_a_close_row_appended_to_the_legacy_ledger_keeps_the_approval(at_legacy):
    repo, base, approved, close = at_legacy
    changed = git(repo, "diff", "--name-status", "--no-renames", approved, close).splitlines()
    assert "M\t.prd-os/receipts.jsonl" in changed, changed
    assert carry(repo, base, approved, close) == "carry"


def test_an_empty_tracked_ledger_takes_the_first_close_row(tmp_path):
    repo = tmp_path / "empty-ledger"
    repo.mkdir()
    (repo / ".prd-os").mkdir()
    ledger = repo / ".prd-os/receipts.jsonl"
    ledger.write_text("")
    git(repo, "init", "-q")
    git(repo, "add", "-f", ".prd-os/receipts.jsonl")
    git(repo, "commit", "-qm", "an empty legacy ledger")
    approved = git(repo, "rev-parse", "HEAD")
    row = {"issue_id": "probe-1", "closed_at": "2026-01-02T00:00:00Z", "commit_sha": approved}
    ledger.write_text(json.dumps(row) + "\n")
    git(repo, "add", "-f", ".prd-os/receipts.jsonl")
    git(repo, "commit", "-qm", "the first close row")
    head = git(repo, "rev-parse", "HEAD")
    assert delta.legacy_rows(repo, approved, head, ".prd-os/receipts.jsonl") == [row]


def test_a_new_legacy_ledger_is_not_a_close_receipt(at_close):
    """The fallback writer only appends to a ledger git already tracks, so an added one is not
    the close's receipt."""
    repo, base, approved = at_close
    frag = repo / _receipt(repo)
    row = json.loads(frag.read_text())
    frag.unlink()
    (repo / ".prd-os/receipts.jsonl").write_text(json.dumps(row) + "\n")
    git(repo, "add", "-A", "-f", ".prd-os")
    git(repo, "commit", "-q", "--amend", "--no-edit")
    out = carry(repo, base, approved)
    assert out.startswith("no: ") and ".prd-os/receipts.jsonl is not part of a close" in out, out


def _legacy_refusal(repo, base, approved, change, why):
    ledger = repo / ".prd-os/receipts.jsonl"
    ledger.write_text(change(ledger.read_text()))
    git(repo, "add", "-f", ".prd-os/receipts.jsonl")
    git(repo, "commit", "-q", "--amend", "--no-edit")
    out = carry(repo, base, approved)
    assert out.startswith("no: ") and why in out, out


LEGACY_REFUSALS = {
    "an old row changed": (
        lambda t: t.replace('"issue_id": "old"', '"issue_id": "other"', 1),
        "changed a receipt that was there"),
    "an old row removed": (lambda t: "".join(t.splitlines(True)[1:]), "changed a receipt that was there"),
    "a row put in front": (
        lambda t: json.dumps({"issue_id": "old", "closed_at": "2026-01-02T00:00:00Z"}) + "\n" + t,
        "changed a receipt that was there"),
    "an extra row for another order": (
        lambda t: t + json.dumps({"issue_id": "probe-2", "closed_at": "2026-01-02T00:00:00Z",
                                  "commit_sha": "1" * 40}) + "\n",
        "does not close probe-1"),
    "a second close row": (
        lambda t: t + json.dumps({"issue_id": "probe-1", "closed_at": "2026-01-02T00:00:00Z",
                                  "commit_sha": "1" * 40}) + "\n",
        "not one close and its reopens"),
    "an appended line is no JSON": (lambda t: t + "import os\n", "no receipt"),
    "a row with no newline at the end": (
        lambda t: t + json.dumps({"issue_id": "probe-1", "closed_at": "2026-01-02T00:00:00Z",
                                  "commit_sha": "1" * 40}),
        "has a line that is no receipt"),
}


@pytest.mark.parametrize("case", sorted(LEGACY_REFUSALS))
def test_only_the_close_row_may_be_appended_to_the_legacy_ledger(at_legacy, case):
    repo, base, approved, _close = at_legacy
    change, why = LEGACY_REFUSALS[case]
    _legacy_refusal(repo, base, approved, change, why)
